"""Reconcile Toronto Parking Authority reports against the corresponding decisions."""

from functools import cache
from importlib import resources
import tomllib

from toronto_bids.extract import EXTRACTOR_VERSION, cached_contracts
from toronto_bids.sources.reviewed import remove_orphan
from toronto_bids.store.db import RETRYABLE_PDF


def _url(year, doc):
    return f"https://www.toronto.ca/legdocs/mmis/{year}/pa/bgrd/backgroundfile-{doc}.pdf"


@cache
def _delegations():
    source = resources.files("toronto_bids.data").joinpath("tpa_delegations.toml")
    pairs = {}
    for pair in tomllib.loads(source.read_text(encoding="utf-8"))["delegations"]:
        for role in ("summary", "memo"):
            doc, digest = pair[role]
            pair[role] = (_url(pair["year"], doc), digest)
            pairs[pair[role]] = pair
    return pairs


@cache
def _decisions():
    source = resources.files("toronto_bids.data").joinpath("tpa_decisions.toml")
    data = tomllib.loads(source.read_text(encoding="utf-8"))
    by_document = {}
    for doc, appendix in data["appendices"].items():
        year, digest = data["documents"][doc]
        appendix["key"] = (_url(year, doc), digest)
    for decision in data["decisions"]:
        if "confirmed_by" in decision:
            doc = decision["confirmed_by"]
            year, digest = data["documents"][str(doc)]
            decision["confirmation"] = (_url(year, doc), digest)
        if "appendix" in decision:
            decision["appendix"] = data["appendices"][str(decision["appendix"])]
        for claim in [decision["report"], *decision.get("repeats", []), *decision.get("other_categories", [])]:
            doc = claim["document"]
            year, digest = data["documents"][str(doc)]
            claim["key"] = (_url(year, doc), digest)
            by_document.setdefault(claim["key"], []).append((decision, claim))
    return by_document


@cache
def scanned_appendices():
    """These exact image-only PDFs have reviewed tables without an extraction."""
    return {decision["appendix"]["key"] for claims in _decisions().values()
            for decision, _ in claims if decision.get("appendix", {}).get("scan_only")}


@cache
def _related_reports():
    """Reports sharing a summary, delegation memo, decision or earlier proposal."""
    groups = []
    for key, pair in _delegations().items():
        if key == pair["summary"]:
            groups.append({key[0], pair["memo"][0]})
    for claims in _decisions().values():
        for decision, claim in claims:
            if "appendix" in decision:
                groups.append({claim["key"][0], decision["appendix"]["key"][0]})
            if "confirmation" in decision:
                groups.append({claim["key"][0], decision["confirmation"][0]})
            if claim is decision["report"] and decision.get("repeats"):
                groups.append({claim["key"][0], *(other["key"][0] for other in decision["repeats"])})
    # One package can contain several decisions. Keep the entire connected
    # set together, including each decision's otherwise separate attachments.
    merged = []
    for group in groups:
        for existing in merged.copy():
            if group & existing:
                group.update(existing)
                merged.remove(existing)
        merged.append(group)
    return merged


def pending_groups(conn, buyer_id, rows):
    """Wait for replacements before recalculating facts supported by a group of reports."""
    ready = {row["url"] for row in rows}
    ready.update(url for url, digest in scanned_appendices() if _held(conn, (url, digest)))
    pending = {r[0] for r in conn.execute(
        f"SELECT url FROM background_pdf WHERE kind='agency_board' AND url LIKE '%/pa/%' AND {RETRYABLE_PDF}"
    )} - ready
    groups = [group for group in _related_reports() if group & pending]
    if not groups:
        return set()
    # A first import or a partial archive with no results may still use a
    # standalone report. Only a previously populated group needs protection.
    retained = {r[0] for r in conn.execute(
        """SELECT report_url FROM agency_bid WHERE buyer_id=? AND source='tpa_board'
           UNION SELECT COALESCE(staff_report_url,report_url) FROM agency_award
           WHERE buyer_id=? AND source='tpa_board'""",
        (buyer_id, buyer_id),
    )}
    return {url for group in groups if group & retained for url in group}


def _cached(conn, key):
    row = conn.execute(
        "SELECT bp.url, ec.result_json FROM background_pdf bp JOIN extraction_cache ec ON ec.sha256=bp.sha256 "
        "WHERE bp.url=? AND bp.sha256=? AND bp.kind='agency_board' AND bp.http_status IS NULL "
        "AND ec.extractor_version=?", (*key, EXTRACTOR_VERSION),
    ).fetchone()
    return cached_contracts(row) if row else []


def _recipients(contract):
    return [[a.get("supplier_name"), a.get("amount_raw") or ""] for a in contract.get("awards", [])]


def _offers(contract):
    return [[b.get("supplier_name"), b.get("amount_raw") or "", b.get("status")]
            for b in contract.get("bids", [])]


def _matches(item, summary, memo):
    if (summary.get("bids") or memo.get("reference") != item.get("memo_ref")
            or summary.get("reference") not in (None, memo.get("reference"))):
        return False
    if "summary_roster" in item:
        return _recipients(summary) == item["summary_roster"] and _recipients(memo) == item["memo_roster"]
    return (
        _recipients(summary) == [[item["name"], item["total"]]]
        and _recipients(memo) == [[item.get("memo_name", item["name"]), item.get("memo_amount", item["total"])]]
    )


def _planning_extension(pair, item, memo, summaries):
    """The memorandum requests a renewal. Its date alone cannot confirm it."""
    plan = pair["planning"]
    summary = summaries[item["index"] - 1] if len(summaries) == pair["items"][-1]["index"] else {}
    confirmed = (summary.get("title") == plan["summary_scope"]
                 and summary.get("decision_date") == plan["date"] and _matches(item, summary, memo))
    for award in memo["awards"]:
        name = award["supplier_name"]
        award["supplier_name"] = item["planning_roster"].get(name, name)
    if memo.get("title") != plan["memo_scope"] or memo.get("decision_date") != plan["date"]:
        return
    _roster_memberships(memo, plan["categories"])
    if confirmed:
        memo["award_report_url"] = pair["summary"][0]
        for award in memo["awards"]:
            award["value_confidential"] = True
    else:
        memo["decision_date"] = None


def _matched_fee(item, memo):
    return (memo.get("title") == item["memo_scope"] and memo.get("reference") == item.get("memo_ref")
            and memo.get("decision_date") == item["date"] and _offers(memo) == item.get("offers", [])
            and _recipients(memo) == [[item["name"], item.get("memo_amount", item["total"])]]
            and memo["awards"][0].get("contingency_raw") == item["contingency"])


def _review_fee(item, memo, summary, is_summary):
    """A signed memo separates the fee or approved increase from the reported ceiling."""
    if is_summary:
        if (summary.get("title") != item["summary_scope"] or summary.get("decision_date") != item["date"]
                or summary.get("reference") or summary.get("bids")
                or _recipients(summary) != [[item["name"], item["total"]]]):
            return
        if _matched_fee(item, memo):
            summary["awards"] = []
            return
        if item.get("memo_day"):
            # The summary labels this the memo date, not a separate award day.
            summary["decision_date"] = None
        if "summary_increase" in item:
            summary["awards"][0]["amount_raw"] = item["summary_increase"]
    elif _matched_fee(item, memo):
        memo["awards"][0]["amount_raw"] = item["approved"]
        if "header" in item:
            for bid in memo["bids"]:
                bid.update(price_header=item["header"], amount_basis="plus_HST")


def _review_delegations(conn, key, contracts):
    pair = _delegations().get(key)
    if not pair:
        return
    # Only modify the current document. Both passes compare against the unchanged cache.
    is_summary = key == pair["summary"]
    summaries = contracts if is_summary else _cached(conn, pair["summary"])
    memos = _cached(conn, pair["memo"]) if is_summary else contracts
    # These reviewed pairs have one memo per summary row, through the last index.
    if len(contracts) != pair["items"][-1]["index"]:
        return
    for item in pair["items"]:
        index = item["index"] - 1
        if item.get("reviewed_pair"):
            # The decision register checks both full entries, including the attachment's scope.
            continue
        if "contingency" in item:
            memo = memos[index] if len(memos) == len(contracts) else {}
            summary = summaries[index] if len(summaries) == len(contracts) else {}
            _review_fee(item, memo, summary, is_summary)
            continue
        # The planning extension's pooled budget and the scanned names can each
        # be checked against their own page, even on a partial archive.
        if "planning_roster" in item:
            current = contracts[index]
            roster = item["summary_roster" if is_summary else "memo_roster"]
            if current.get("bids") or current.get("reference") or _recipients(current) != roster:
                continue
            if is_summary:
                current["awards"] = []
            else:
                _planning_extension(pair, item, current, summaries)
            continue
        if len(summaries) != len(memos):
            continue
        summary, memo = summaries[index], memos[index]
        if not _matches(item, summary, memo):
            continue
        if "original_ref" in item and memo.get("bids"):
            continue
        if is_summary:
            if "amendment" in item:
                # The summary records both the original cost and the newly authorised increase.
                summary["awards"][0]["amount_raw"] = item["amendment"]
                summary["reference"] = item.get("original_ref", item["memo_ref"])
                summary["decision_date"] = item.get("amendment_date")
                summary.pop("award_date", None)
            else:
                summary["awards"] = []  # Preserve the later report-URL ordinals.
        elif "original_ref" in item:
            # EV change orders repeat the original price under a purchase order.
            memo["awards"] = []
        else:
            if "date" in item:
                memo["decision_date"] = item["date"]
            if item.get("summary_award"):
                # The update reports a contract value that differs from the tender price.
                memo["awards"] = summary["awards"]
                memo["award_report_url"] = pair["summary"][0]
            if "approved" in item:
                memo["awards"][0]["amount_raw"] = item["approved"]
            if "tender" in item:
                memo["reference"] = item["tender"]


def _matched_claim(claim, contracts):
    index = claim.get("index", 1) - 1
    if index >= len(contracts) or ("index" not in claim and len(contracts) != 1):
        return None
    contract = contracts[index]
    if "count" in claim and len(contracts) != claim["count"]:
        return None
    if "scope" in claim and contract.get("title") != claim["scope"]:
        return None
    if "date" in claim and contract.get("decision_date") != claim["date"]:
        return None
    for field in ("invited_to_tender", "declared_submissions", "posted_date", "closed_date"):
        if field in claim and contract.get(field) != claim[field]:
            return None
    bids = contract.get("bids", [])
    if (contract.get("reference") != claim.get("reference")
            or _recipients(contract) != claim["awards"] or len(bids) != claim["bids"]):
        return None
    if "contingency" in claim and contract["awards"][0].get("contingency_raw") != claim["contingency"]:
        return None
    if "names" in claim and [b.get("supplier_name") for b in bids] != claim["names"]:
        return None
    if "offers" in claim and _offers(contract) != claim["offers"]:
        return None
    return contract


def _ev_submissions(conn, decision, claim, contract):
    """PA12.10 distinguishes four base sites from optional car park 508."""
    primary = decision["report"]
    first = next(c for c in decision["repeats"] if c["document"] == 250779)
    has_first = _matched_claim(first, _cached(conn, first["key"]))
    if claim is not primary:
        # WSP's February recommendation for Precise was superseded. Both
        # consultant letters included the optional site in their totals.
        contract["awards"] = []
        if _matched_claim(primary, _cached(conn, primary["key"])) or (claim is not first and has_first):
            contract["bids"] = []
        else:
            for bid in contract["bids"]:
                bid["result_stage"] = "Including optional car park 508"
        return

    for bid in contract["bids"]:
        bid["result_stage"] = "Base bid excluding optional car park 508"
        if has_first and bid["supplier_name"] in ("Bevcon Construction and Paving Ltd.", "Canada Construction Ltd."):
            # WSP pp. 1–2 identifies two failed technical submissions.
            bid["status"] = "non_compliant"


def _held(conn, key):
    return conn.execute(
        "SELECT 1 FROM background_pdf WHERE url=? AND sha256=? AND kind='agency_board' AND http_status IS NULL",
        key,
    ).fetchone() is not None


def _add_submissions(conn, decision, contract):
    """Supply named submissions only with the checked table or probity report."""
    title = decision.get("title", decision["report"].get("scope"))
    if (contract.get("bids") or contract.get("title") != title
            or contract.get("posted_date") != decision["report"].get("posted_date")
            or contract.get("closed_date") != decision["report"].get("closed_date")):
        return False
    if appendix := decision.get("appendix"):
        key = appendix["key"]
        if not _held(conn, key):
            return False
        cached = _cached(conn, key)
        if appendix.get("scan_only"):
            if cached:
                return False
        elif not _matched_claim(appendix, cached):
            return False
        contract["bid_report_url"] = key[0]
    if "issued" in decision:
        contract.update(posted_date=decision["issued"], closed_date=decision.get("closed"))
    contract["bids"] = _reviewed_bids(decision, decision["submissions"])
    if "award_lots" in decision:
        for award, lot in zip(contract["awards"], decision["award_lots"], strict=True):
            award["lot"] = lot
    return True


def _reviewed_bids(decision, submissions):
    return [
        dict(supplier_name=name, status=status, result_stage=decision["stage"],
             amount_raw=price or None, amount_basis=decision.get("basis", "plus_HST") if price else None,
             price_header=(lot[1] if len(lot) > 1 else decision["header"]) if price else None,
             lot=lot[0] if lot else None)
        for name, price, status, *lot in submissions
    ]


def _parking_group(conn, primary, contract):
    """PA20.9 p. 3 identifies Property Group 3. The attachment scores two firms in this group."""
    contract["awards"] = []  # Both totals are City awards.
    parking = _matched_claim(primary, _cached(conn, primary["key"]))
    if not parking:
        contract["bids"] = []
        return
    contract["reference"] = parking["reference"]
    contract["title"] = parking.get("title")
    contract["bids"] = [
        dict(bid, lot="Property Group 3", result_stage="Group evaluation including TPA facilities")
        for bid in contract["bids"]
        if bid["supplier_name"] in ("Ainsworth Inc.", "Standard Mechanical Systems Ltd")
    ]


def _price_columns(contract, decision, stage):
    """Split only the exact two-column strings matched against the published fee tables."""
    contract["bids"] = [
        dict(bid, amount_raw=entry.split(" (", 1)[0], lot=label, price_header=f"Bid Price - {label}",
             result_stage=stage)
        for bid in contract["bids"]
        for label, entry in zip(decision["price_columns"], bid["amount_raw"].split("; "), strict=True)
    ]


def _equipment_options(conn, decision, claim, contract):
    """The 2016 supply agreement and the two tables of finalist prices are distinct evidence."""
    memo, table = decision["repeats"]
    contract["awards"] = []  # The memo's five-year price is a bid for an evaluation quantity.
    if claim is memo:
        if _matched_claim(table, _cached(conn, table["key"])):
            contract["bids"] = []
            return
        # The memo itself also prints both warranty options on p. 3.
        for bid, (name, prices, _) in zip(contract["bids"], table["offers"], strict=True):
            bid["amount_raw"] = prices
            if bid["supplier_name"] == "80 Technologies":
                bid["supplier_name"] = name
    elif _matched_claim(memo, _cached(conn, memo["key"])):
        for bid in contract["bids"]:
            bid["amount_basis"] = "plus_HST"
    contract["reference"] = decision["reference"]
    contract["title"] = "RFP for Bike Share Toronto Program"
    _price_columns(contract, decision, decision["stage"])


def _vent_repairs(contract, decision):
    """PA16.9 separates Sense's earlier engagement from the five construction offers."""
    bids = contract["bids"].copy()
    for bid in bids:
        bid.update(result_stage="Total including optional items", price_header="Total Price (A+B)")
    for lot, header, *prices in decision["components"]:
        for bid, amount in zip(bids, prices, strict=True):
            contract["bids"].append(dict(bid, amount_raw=amount, price_header=header, lot=lot,
                                         result_stage="Components of evaluated price"))
    contract["posted_date"] = decision["issued"]
    _apply_approval(contract, decision)
    # PA16.9 authorized both portions plus a separate $500,000 contingency.
    contract["awards"][0].update(amount_raw=bids[0]["amount_raw"], lot="Base scope and provisional items")
    engagement = decision["engagement"]
    return dict(reference=decision["report"]["key"][0], title=engagement["title"],
                decision_date=engagement["date"], awards=[dict(supplier_name=engagement["name"])])


def _construction_prices(contract, decision):
    """PA10.3, Attachment 4. Form A covers only the unoccupied option."""
    bids = contract["bids"].copy()
    stage = "Construction tender comparison"
    for bid, occupied in zip(bids, decision["occupied"], strict=True):
        bid.update(lot="Construction - unoccupied building", result_stage=stage, amount_basis="plus_HST",
                   price_header="Unoccupied Building Amount")
        contract["bids"].append(dict(bid, lot="Construction - occupied building",
                                     price_header="Occupied Building Amount", amount_raw=occupied))
    for label, price in decision["discrepancies"]:
        contract["bids"].append(dict(bids[0], lot=label, price_header=label, amount_raw=price,
                                     result_stage="Discrepant amount recorded by consultant"))
    for group, header in (("tender_a", "Tender A Unoccupied"), ("costs", "Cost")):
        for lot, *prices in decision[group]:
            for bid, price in zip(bids[:2], prices, strict=True):
                if price:
                    contract["bids"].append(dict(bid, lot=lot, amount_raw=price, price_header=header,
                                                 result_stage="Form A comparison by item"))


def _optional_prices(contract, decision):
    """Keep the three published columns even where their arithmetic disagrees."""
    lots = ("Base bid", "Optional items", "Total")
    bids = []
    for bid, prices in zip(contract["bids"], decision["price_rows"], strict=True):
        stage = "Evaluated scope and options" if prices[1] else "Base bid, optional pricing incomplete"
        for lot, header, price in zip(lots, decision["headers"], prices, strict=True):
            if price:
                bids.append(dict(bid, lot=lot, amount_raw=price, price_header=header,
                                 amount_basis="plus_HST", result_stage=stage))
    contract["bids"] = bids
    # The first row is the named awardee, and the approved ceiling also covers contingency.
    contract["awards"][0].update(amount_raw=decision["price_rows"][0][2], lot="Base scope and optional items")


def _term_prices(contract, decision):
    """The published evaluations, individual terms and site fees overlap."""
    priced = [bid for bid in contract["bids"] if bid.get("amount_raw")]
    for bid in priced:
        bid.update(amount_basis=decision.get("basis"), price_header=decision["total_header"],
                   result_stage="Evaluated contract total")
    for lot, header, *prices in decision["terms"]:
        for bid, price in zip(priced, prices, strict=True):
            contract["bids"].append(dict(bid, amount_raw=price, lot=lot, price_header=header,
                                         result_stage=decision.get("term_stage", "Evaluated price by period")))
    # PA2.2 p. 4. Vertical Motion expressly gave no price for car park 1.
    for group, stage in (("active", "active"), ("after_warranty", "after warranty")):
        for park, *prices in decision.get(group, []):
            for bid, price in zip(priced, prices, strict=True):
                contract["bids"].append(dict(
                    bid, lot=f"Car park {park}", amount_raw=price or None,
                    status=bid["status"] if price else "no_bid", amount_basis="plus_HST" if price else None,
                    price_header="Bid Prices (Monthly)" if price else None, result_stage=f"Monthly site price ({stage})",
                ))


def _preferred_report(conn, decision, current):
    """Use the first matching account, even when only later updates are available."""
    for claim in (decision["report"], *decision.get("repeats", [])):
        if claim is current:
            return True
        if _matched_claim(claim, _cached(conn, claim["key"])):
            return False


def _apply_approval(contract, decision):
    if "date" in decision:
        contract["decision_date"] = decision["date"]
    if "item" in decision:
        contract["award_report_url"] = f"https://secure.toronto.ca/council/agenda-item.do?item={decision['item']}"


def _roster_memberships(contract, categories):
    """Each membership is unpriced. Retain the published confidentiality flag."""
    awards = {award["supplier_name"]: award for award in contract["awards"]}
    contract["awards"] = [
        dict(awards[name], lot=category["lot"])
        for category in categories for name in category["selected"]
    ]


def _marketing(conn, decision, claim, contract):
    """The 2022 roster recurs in an amendment and an increase of the shared ceiling."""
    if not _preferred_report(conn, decision, claim):
        contract["awards"] = []
        return
    if decision.get("requires_approval"):
        # PA32.6 excludes confidential terms. Its later recap names the amendment that survived.
        if not _held(conn, decision["confirmation"]):
            contract["awards"] = []
            return
    else:
        _roster_memberships(contract, decision["categories"])
        if claim is not decision["report"]:
            # Each recap identifies the original selection and adoption date.
            _apply_approval(contract, decision)
            return
        if contract.get("bids"):
            # PA28.9 pp. 4–5. A firm's grade can differ between service categories.
            contract["bids"] = [
                dict(supplier_name=name, lot=category["lot"], status=status, result_stage=stage)
                for category in decision["categories"]
                for group, status, stage in (
                    ("selected", "compliant", "Passed category evaluation"),
                    ("eliminated", "compliant", "Passed category evaluation, eliminated on hourly fees"),
                    ("failed", "non_compliant", "Failed category evaluation"),
                )
                for name in category.get(group, [])
            ]
        else:
            # PA17.6 p. 6 names only the proposed members, not every applicant.
            contract["bids"] = [
                dict(supplier_name=a["supplier_name"], lot=a["lot"], status="not_stated",
                     result_stage="Selected RFP proposal") for a in contract["awards"]
            ]
    _apply_approval(contract, decision)


def _qualification_categories(conn, pairs, contracts):
    """All four category tables belong to one published RFPQ."""
    if not all(_matched_claim(claim, contracts) for _, claim in pairs):
        return
    decision = pairs[0][0]
    closing = decision["appendix"]
    has_deadline = _held(conn, closing["key"]) and not any(c.get("closed_date") for c in contracts)
    for _, claim in pairs:
        contract = contracts[claim["index"] - 1]
        contract["title"] = decision["title"]
        if has_deadline:
            contract["closed_date"] = closing["closed"]
        for bid in contract["bids"]:
            grade = "Passed" if bid["status"] == "compliant" else "Failed"
            bid.update(lot=claim["lot"], result_stage=f"{grade} RFPQ category evaluation")
        for award in contract["awards"]:
            award["lot"] = claim["lot"]
        # PA5.7 was received, reopened and adopted at the same meeting.
        _apply_approval(contract, decision)


def _equipment_purchase(conn, decision, claim, contract):
    """CP221's revised ceiling includes the original approved purchase."""
    memo = decision["report"]
    summary, = decision["repeats"]
    if claim is summary:
        # The RFPQ is the arrangement used for this later purchase.
        # A standalone summary supports only the final total.
        contract["reference"] = None
        if _matched_claim(memo, _cached(conn, memo["key"])):
            contract["awards"] = []
        return [contract]

    winner, = contract["awards"]
    winner["amount_raw"] = decision["original"]
    contract.update(reference=memo["key"][0], title=decision["title"], decision_date=decision["original_date"])
    contract["bids"] = [
        dict(supplier_name=winner["supplier_name"], amount_raw=amount, price_header=header,
             amount_basis=basis or None, lot=label, result_stage="CP221 equipment quotes", status="not_stated")
        for label, amount, header, basis in decision["quotes"]
    ]
    if not _matched_claim(summary, _cached(conn, summary["key"])):
        return [contract]
    # Both facts share the exact report URL as their native reference, even
    # when the second contract would otherwise change fallback numbering.
    amendment = dict(contract, bids=[], awards=[dict(winner, amount_raw=decision["increase"])],
                     award_report_url=summary["key"][0], decision_date=summary["date"])
    return [contract, amendment]


def _safety_contracts(conn, decision, claim, contract):
    """Separate the initial RFP from development and implementation extensions."""
    development = decision["report"]
    implementation, prior_summary, later_summary = decision["repeats"]
    if claim is later_summary:
        contract["decision_date"] = None  # Only the signed instrument supplies the date.
        return []
    if claim is prior_summary:
        return []

    name = contract["awards"][0]["supplier_name"]
    original = dict(reference=development["reference"], title=decision["title"],
                    awards=[dict(supplier_name=name, amount_raw=decision["original_total"])])
    if claim is development:
        # 259262 pp. 15–16 names the original winner and shows six proposals.
        # Only the later cost table establishes the approved amount.
        if _matched_claim(implementation, _cached(conn, implementation["key"])):
            original["award_report_url"] = implementation["key"][0]
        else:
            original["awards"][0]["amount_raw"] = None
        original.update(posted_date=contract.pop("posted_date"), closed_date=contract.pop("closed_date"),
                        bids=contract["bids"])
        for bid in original["bids"]:
            bid.update(result_stage="Phase 1 and 2 competitive proposals", price_header="Price Schedule 1",
                       amount_basis="net_of_taxes")
        contract["reference"] = None  # Keep the original memo ordinal for the direct extension.
        contract["bids"] = [
            dict(supplier_name=name, amount_raw=contract["awards"][0]["amount_raw"], amount_basis="net_of_taxes",
                 status="compliant", result_stage="Phase 3 development proposal")
        ]
        return [original]

    contract["reference"] = decision["implementation_proposal"]
    contract["awards"][0]["amount_raw"] = decision["increase"]
    contract["bids"] = [dict(supplier_name=name, status="not_stated", result_stage="Phase 3 implementation proposal")]
    if _cached(conn, development["key"]):
        return []
    # A standalone later memo reports both prior approvals including contingency,
    # but contains neither the earlier price table nor the development proposal.
    if _matched_claim(prior_summary, _cached(conn, prior_summary["key"])):
        return [original]
    previous = dict(reference=f"{claim['key'][0]}#{claim['index']}", title=development["scope"],
                    decision_date=prior_summary["date"],
                    awards=[dict(supplier_name=name, amount_raw=prior_summary["awards"][0][1])])
    return [original, previous]


def _reviewed_reference(decision):
    """Use the report ordinal for an unnumbered item in a multi-entry memo."""
    claim = decision["report"]
    url = claim["key"][0]
    fallback = f"{url}#{claim['index']}" if "index" in claim else url
    return decision.get("reference") or claim.get("reference") or fallback


def _agreement_reference(decision):
    """A later renewal can identify an earlier approval under the original agreement."""
    if decision.get("amends"):
        (decision, _), = _decisions()[decision["confirmation"]]
    return _reviewed_reference(decision)


def _prior_reference(decision, prior):
    return _agreement_reference(decision) if "lot" in prior else prior.get("reference")


def _prior_awards(decision, contract):
    for prior in decision.get("prior_awards", []):
        award = dict(supplier_name=prior["name"], amount_raw=prior.get("amount"), lot=prior.get("lot"))
        yield dict(reference=_prior_reference(decision, prior), title=prior.get("title", contract.get("title")),
                   decision_date=prior["date"], awards=[award])


def review_contracts(row, contracts, conn):
    """Keep the cache intact while deriving only the reviewed supplier claims."""
    key = (row["url"], row["sha256"])
    _review_delegations(conn, key, contracts)
    pairs = _decisions().get(key, [])
    if pairs and "other_categories" in pairs[0][0]:
        _qualification_categories(conn, pairs, contracts)
        return contracts
    extra = []
    for decision, claim in pairs:
        contract = _matched_claim(claim, contracts)
        if not contract:
            continue
        if "agreement_lots" in decision:
            # A single supplier can receive separate purchase and service agreements.
            primary = decision["report"]
            if claim is primary:
                _apply_approval(contract, decision)
                award, = contract["awards"]
                contract["awards"] = [dict(award, lot=lot, amount_raw=amount or None)
                                      for _, amount, lot in _reviewed_awards(decision, claim)]
            elif _matched_claim(primary, _cached(conn, primary["key"])):
                contract["awards"] = []
            else:
                _apply_approval(contract, dict(item=claim["earlier_item"], date=claim["earlier_date"]))
            continue
        if decision.get("memo_day") or claim.get("memo_day"):
            # A memo can repeat an earlier approval or document work already completed.
            contract["decision_date"] = None
            contract.pop("award_date", None)
        if "award_scope" in decision and claim is decision["report"]:
            contract["awards"][0]["lot"] = decision["award_scope"]
        if decision.get("amends"):
            _apply_approval(contract, decision)
            tender_key = decision["confirmation"]
            (related, original), = _decisions()[tender_key]
            if tender := _matched_claim(original, _cached(conn, tender_key)):
                contract.update(reference=related.get("reference") or original.get("reference") or tender_key[0],
                                title=related.get("contract_title") or tender.get("title"))
                extra.extend(_prior_awards(decision, contract))
            if decision.get("term_conflict"):
                contract["awards"][0]["amount_raw"] = None
            continue
        if "engagement" in decision:
            extra.append(_vent_repairs(contract, decision))
            continue
        if "implementation_proposal" in decision:
            extra.extend(_safety_contracts(conn, decision, claim, contract))
            continue
        if "quotes" in decision:
            return _equipment_purchase(conn, decision, claim, contract)
        if "categories" in decision or decision.get("requires_approval"):
            _marketing(conn, decision, claim, contract)
            continue
        if decision.get("single_proposal"):
            # Each account expressly identifies the successful RFP proponent.
            # One contract can appear in progress updates and presentations.
            if _preferred_report(conn, decision, claim):
                award, = contract["awards"]
                contract["bids"] = [dict(supplier_name=award["supplier_name"], status="not_stated",
                                         result_stage="Successful RFP proposal")]
            else:
                contract["awards"] = []
                contract["bids"] = []
            continue
        if decision.get("other_buyer") or decision.get("preliminary"):
            # No selection by TPA appears in this report.
            contract["bids"] = []
            contract["awards"] = []
            continue
        if claim["document"] == 289567:
            _parking_group(conn, decision["report"], contract)
            continue
        if claim["document"] in (145360, 145361):
            _equipment_options(conn, decision, claim, contract)
            continue
        if claim["document"] == 141506:
            _price_columns(contract, decision, "Evaluated fee components")
        if claim["document"] == 145369 and claim["index"] == 2:
            contract["title"] = "RFP for Bike Share Toronto Program"
        # A recap can quote the full ceiling even when it mentions only one supplier.
        if decision.get("shared"):
            for award in contract["awards"]:
                award["amount_raw"] = None
        if decision.get("withheld"):
            # PA8.9 referred the recommendation back. The May closing dates also disagree.
            contract["awards"] = []
            contract["closed_date"] = None
        if claim.get("bid_only"):
            # Solucore quotes a possible monthly price and only recommends the supplier.
            contract["awards"] = []
            for bid in contract.get("bids", []):
                if bid.get("amount_raw"):
                    bid.update(result_stage="Monthly total", price_header="Total Potential Price")
        if claim["document"] in (150454, 150494):
            # PA16.7 as adopted superseded the recommendation for Platinum.
            # The exact offer list above pins its position in both documents.
            contract["awards"] = []
            contract["bids"][0]["status"] = "withdrawn"
        primary = decision["report"]
        if primary["document"] == 250773 and primary["index"] == 1:
            _ev_submissions(conn, decision, claim, contract)
            if claim is not primary:
                continue
        if claim is not primary:
            if _matched_claim(primary, _cached(conn, primary["key"])):
                contract["awards"] = []
                if claim["document"] == 150494:
                    # The supplementary table revised four prices/statuses. Only the
                    # consultant records the late delivery and the explicit no-bid.
                    contract["reference"] = primary["reference"]
                    contract["bids"] = [
                        b for b in contract["bids"] if b["supplier_name"] in ("HN Construction", "SST Group")
                    ]
                else:
                    contract["bids"] = []
            elif "submissions" in claim:
                # CP36's earlier memo identifies the quotation but only the revision prices it.
                _add_submissions(conn, dict(claim, report=claim), contract)
            continue
        if "memo_only" in decision:
            summary, = decision["repeats"]
            if _matched_claim(summary, _cached(conn, summary["key"])):
                contract.update(decision_date=summary["date"], award_report_url=summary["key"][0])
            elif decision["memo_only"] == "proposal":
                contract["awards"] = []
            else:
                contract["decision_date"] = None
                contract.pop("award_date", None)
        if "submissions" in decision and not _add_submissions(conn, decision, contract):
            # The Board action stands independently of the proposed agreement.
            if "item" in decision:
                _apply_approval(contract, decision)
            continue
        if "contract_title" in decision:
            contract["title"] = decision["contract_title"]
        if "verified_bids" in decision:
            contract["bids"] = _reviewed_bids(decision, decision["verified_bids"])
        if "technical_failures" in decision:
            for bid in contract["bids"]:
                if bid["supplier_name"] in decision["technical_failures"]:
                    bid.update(status="non_compliant", result_stage="Passed Phase 1, failed Phase 2 technical evaluation")
        if claim["document"] == 244080 and claim["index"] == 1:
            # PA8.10 identifies the first-ranked Precise offer as the lowest compliant tender.
            contract["bids"][0]["status"] = "compliant"
        if claim["document"] == 289558:
            # The three exact price strings above contain five evaluated lots each.
            contract["bids"] = [
                dict(bid, lot=lot, amount_raw=price, price_header="Summary of Evaluated Bid Prices",
                     result_stage="Evaluated bids by facility")
                for bid in contract["bids"]
                for offer in bid["amount_raw"].split("; ")
                for lot, price in [offer.rsplit(" ", 1)]
            ]
        if claim["document"] == 113801:
            # Only the attached bid comparison sheet prints the project number.
            contract["bids"][0].update(amount_basis="plus_HST", price_header="Amount")
            sheet, = decision["repeats"]
            if not _matched_claim(sheet, _cached(conn, sheet["key"])):
                _apply_approval(contract, decision)
                continue
        if claim["document"] == 166810:
            for bid in contract["bids"]:
                if bid.get("amount_raw"):
                    bid.update(price_header="Eighteen Month Bid Price", result_stage="Stage 2 evaluation")
        if claim["document"] == 168988:
            contract["bids"][0]["result_stage"] = "Citywide RFQ for electrical and security installations"
        if claim["document"] == 170948:
            # The N/A entry gives the winner of the other package, without a bid here.
            contract["bids"] = [b for b in contract["bids"] if b.get("amount_raw")]
        if "components" in decision:
            # Both schedules identify only the first bidder. The exact ordered
            # offer list must match before attaching the tendered amounts.
            for offer in contract["bids"]:
                offer["price_header"] = decision["total_header"]
            first = contract["bids"][0]
            contract["bids"].extend(
                dict(first, lot=lot, amount_raw=price, amount_basis=None, price_header=decision["component_header"],
                     result_stage=decision["component_stage"])
                for lot, price in decision["components"]
            )
        if "tender_a" in decision:
            _construction_prices(contract, decision)
        if "price_rows" in decision:
            _optional_prices(contract, decision)
        elif claim["document"] in (234561, 236450, 245877):
            header = "Base Bid (A)" if claim["document"] == 245877 else "Bid Price (excl HST)"
            for bid in contract["bids"]:
                bid.update(amount_basis="plus_HST", price_header=header)
            if claim["document"] == 245877:
                contract["bids"][0]["result_stage"] = "Base price, CP26 cost clarification unanswered"
        if "terms" in decision:
            _term_prices(contract, decision)
        if "no_bid" in decision:
            contract["bids"].append(dict(supplier_name=decision["no_bid"], status="no_bid",
                                         result_stage="Did Not Submit"))
        extra.extend(_prior_awards(decision, contract))
        if "reference" in decision:
            contract["reference"] = decision["reference"]
        _apply_approval(contract, decision)
        if "approved" in decision:
            contract["awards"][0]["amount_raw"] = decision["approved"]
        if "supplier" in decision:
            contract["awards"][0]["supplier_name"] = decision["supplier"]
        if "increase" in decision:
            # A change reports the incumbent's prior price, with no new tender.
            contract["awards"][0]["amount_raw"] = decision["increase"]
            contract["bids"] = []
        if claim["document"] == 172444:
            # PA27.6 approves Eurotech for the parking portfolio. Table 2 is citywide.
            for bid in contract["bids"]:
                bid["result_stage"] = "Citywide RFP submissions across all portfolios"
                if bid.get("supplier_name"):
                    bid["supplier_name"] = bid["supplier_name"].rstrip("*")
        if claim["document"] == 250773:
            for bid in contract["bids"]:
                if bid.get("amount_raw"):
                    bid.update(amount_basis="plus_HST", price_header="Bid Price (Excl HST)")
                if claim["index"] in (2, 3):
                    bid["result_stage"] = "Revised bid after post-tender addendum"
                # The evaluation letter on p. 1 of 250781 identifies this late tender.
                if claim["index"] == 2 and bid.get("supplier_name") == "Energy Network Services Inc":
                    bid["status"] = "disqualified"
    # Do not change the claim counts or numbering while checking a multi-entry report.
    return contracts + extra


def _retire_equipment(conn, buyer_id, decision, claim, current, contracts):
    """Keep changed raw records, retiring only the former CP221 derivations."""
    url = current[0]
    name, amount = claim["awards"][0]
    approvals = [(claim["date"], amount, url, None)]
    if claim is decision["report"]:
        conn.executemany(
            """DELETE FROM agency_bid WHERE buyer_id=? AND source='tpa_board'
               AND native_ref=? AND report_url=? AND bidder_name_raw=?
               AND lot=? AND bid_price=? AND price_header=? AND result_stage='CP221 equipment quotes'""",
            [(buyer_id, url, url, name, label, price, header) for label, price, header, _ in decision["quotes"]],
        )
        summary, = decision["repeats"]
        approvals = [(decision["original_date"], decision["original"], url, None),
                     (summary["date"], decision["increase"], summary["key"][0], url)]
    if not contracts:
        conn.executemany(
            """DELETE FROM agency_award WHERE buyer_id=? AND source='tpa_board'
               AND native_ref=? AND supplier_name_raw=? AND lot IS NULL AND award_date=?
               AND award_amount=? AND report_url=? AND staff_report_url IS ?""",
            [(buyer_id, url, name, *approval) for approval in approvals],
        )
    remove_orphan(conn, buyer_id, "tpa_board", url, *current)


def _award_receipts(decision, claim):
    """The dates and sources a supplemental award can carry, including a partial replay."""
    url = claim["key"][0]
    if "memo_only" in decision:
        summary, = decision["repeats"]
        yield summary["key"][0], summary["date"], url
        if decision["memo_only"] == "undated":
            yield url, None, None
        return
    if decision.get("memo_day"):
        yield url, None, None
        return
    award_report = {}
    _apply_approval(award_report, decision)
    yield award_report.get("award_report_url", url), decision.get("date", claim.get("date")), (
        url if "item" in decision else None
    )


def _reviewed_awards(decision, claim):
    awards = claim["awards"]
    if "agreement_lots" in decision:
        (name, _), = awards
        for lot, amount in decision["agreement_lots"]:
            yield name, amount, lot
        return
    lots = decision.get("award_lots", [decision.get("award_scope")] * len(awards))
    for (name, amount), lot in zip(awards, lots, strict=True):
        yield name, None if decision.get("term_conflict") else amount, lot


def _clean_submissions(conn, buyer_id):
    """Withdraw exact supplemental facts on an empty replay, even when the general sweep cannot run."""
    rows = conn.execute(
        """SELECT bp.url, bp.sha256 FROM background_pdf bp JOIN extraction_cache ec ON ec.sha256=bp.sha256
           WHERE bp.kind='agency_board' AND bp.url LIKE '%/pa/%' AND bp.http_status IS NULL
           AND ec.extractor_version=?""", (EXTRACTOR_VERSION,),
    ).fetchall()
    pending = pending_groups(conn, buyer_id, rows)
    ready = {r["url"]: r["sha256"] for r in rows if r["url"] not in pending}
    supplements = {"submissions", "verified_bids", "prior_awards", "agreement_lots", "approved", "memo_day", "amends"}
    originals = {d["confirmation"] for pairs in _decisions().values() for d, _ in pairs if d.get("amends")}
    for key, claims in _decisions().items():
        url = key[0]
        scans = [(d, c) for d, c in claims
                 if (c is d["report"] and (key in originals or supplements.intersection(d))) or "quotes" in d]
        scans.extend((dict(c, report=c), c) for _, c in claims if "submissions" in c)
        if not scans or url not in ready:
            continue
        current = (url, ready[url])
        contracts = _cached(conn, current)
        for decision, claim in scans:
            checked = _matched_claim(claim, contracts) if key == current else None
            if "quotes" in decision:
                if not checked:
                    _retire_equipment(conn, buyer_id, decision, claim, current, contracts)
                continue
            if not checked:
                for index, prior in enumerate(decision.get("prior_awards", []), claim.get("count", 1) + 1):
                    # Single-entry reports without a printed number use the ordinary report ordinal.
                    prior_ref = _prior_reference(decision, prior) or f"{url}#{index}"
                    if not contracts:
                        conn.execute(
                            """DELETE FROM agency_award WHERE buyer_id=? AND source='tpa_board' AND native_ref=?
                               AND report_url=? AND staff_report_url IS NULL AND lot IS ? AND award_date=?
                               AND supplier_name_raw=? AND award_amount IS ?""",
                            (buyer_id, prior_ref, url, prior.get("lot"), prior["date"], prior["name"],
                             prior.get("amount")),
                        )
                    remove_orphan(conn, buyer_id, "tpa_board", prior_ref, *current)
            if "submissions" not in decision and contracts:
                continue
            ref = _reviewed_reference(decision)
            if checked and _add_submissions(conn, decision, checked):
                # Some older databases saw the later amendment before the original consulting tender.
                if "previous_title" in decision:
                    conn.execute(
                        """UPDATE agency_solicitation SET title=?
                           WHERE buyer_id=? AND source='tpa_board' AND native_ref=? AND title=?""",
                        (decision["title"], buyer_id, ref, decision["previous_title"]),
                    )
                continue
            report = decision["appendix"]["key"][0] if "appendix" in decision else url
            submissions = decision.get("submissions", decision.get("verified_bids", []))
            conn.executemany(
                """DELETE FROM agency_bid WHERE buyer_id=? AND source='tpa_board' AND native_ref=?
                   AND report_url=? AND result_stage=? AND bidder_name_raw=? AND bid_price IS ?
                   AND status=? AND lot IS ?""",
                [(buyer_id, ref, report, bid["result_stage"], bid["supplier_name"], bid["amount_raw"],
                  bid["status"], bid["lot"]) for bid in _reviewed_bids(decision, submissions)],
            )
            if not contracts and claim["awards"]:
                # A renewal can have arrived on its own or after the original.
                refs = {ref, _agreement_reference(decision)}
                conn.executemany(
                    """DELETE FROM agency_award WHERE buyer_id=? AND source='tpa_board' AND native_ref=?
                       AND report_url=? AND award_date IS ? AND supplier_name_raw=? AND award_amount IS ?
                       AND staff_report_url IS ? AND lot IS ?""",
                    [(buyer_id, key_ref, report, day, name, decision.get("approved", amount) or None, staff, lot)
                     for key_ref in refs
                     for report, day, staff in _award_receipts(decision, claim)
                     for name, amount, lot in _reviewed_awards(decision, claim)],
                )
                for key_ref in refs - {ref}:
                    remove_orphan(conn, buyer_id, "tpa_board", key_ref, *current)
            remove_orphan(conn, buyer_id, "tpa_board", ref, *current)


def clean_solicitations(conn, buyer_id):
    """Retire unused report keys after the scoped bid and award rebuild."""
    _clean_submissions(conn, buyer_id)
    for key, claims in _decisions().items():
        for decision, claim in claims:
            if "contract_title" in decision and claim is decision["report"]:
                # Older imports can have the title of only one scope of a shared project.
                if _matched_claim(claim, _cached(conn, key)):
                    conn.execute(
                        """UPDATE agency_solicitation AS s SET title=?
                           WHERE buyer_id=? AND source='tpa_board' AND native_ref=? AND title=?
                           AND EXISTS (SELECT 1 FROM agency_award a WHERE s.buyer_id=a.buyer_id
                                       AND s.source=a.source AND s.native_ref=a.native_ref
                                       AND a.report_url=? AND a.lot=?)""",
                        (decision["contract_title"], buyer_id, _reviewed_reference(decision), claim["scope"], key[0],
                         decision["award_scope"]),
                    )
            if "engagement" in decision:
                remove_orphan(conn, buyer_id, "tpa_board", key[0], *key)
                if _matched_claim(claim, _cached(conn, key)):
                    # Only the earlier process-initiation date is superseded by the RFT issue.
                    conn.execute(
                        """UPDATE agency_solicitation AS s SET posted_date=?
                           WHERE buyer_id=? AND source='tpa_board' AND native_ref=? AND posted_date=?
                           AND EXISTS (SELECT 1 FROM agency_bid b WHERE s.buyer_id=b.buyer_id AND s.source=b.source
                                       AND s.native_ref=b.native_ref AND b.report_url=? AND b.lot='Base bid')""",
                        (decision["issued"], buyer_id, claim["reference"], claim["posted_date"], key[0]),
                    )
            if "implementation_proposal" in decision:
                remove_orphan(conn, buyer_id, "tpa_board", f"{key[0]}#{claim['index']}", *key)
                if claim is decision["report"] and _matched_claim(claim, _cached(conn, key)):
                    conn.execute(
                        """UPDATE agency_solicitation AS s SET title=?
                           WHERE buyer_id=? AND source='tpa_board' AND native_ref=? AND title=?
                           AND EXISTS (SELECT 1 FROM agency_bid b WHERE b.buyer_id=s.buyer_id
                                       AND b.source=s.source AND b.native_ref=s.native_ref AND b.report_url=?
                                       AND b.result_stage='Phase 1 and 2 competitive proposals')""",
                        (decision["title"], buyer_id, claim["reference"], claim["scope"], key[0]),
                    )
            if "quotes" in decision:
                # A standalone summary can precede the memorandum.
                remove_orphan(conn, buyer_id, "tpa_board", key[0], *key)
            if "other_categories" in decision and claim is decision["report"]:
                # A single category or later purchase can reach the database first.
                titles = [c["scope"] for _, c in claims]
                if _held(conn, decision["confirmation"]):
                    titles.extend(c["scope"] for _, c in _decisions()[decision["confirmation"]]
                                  if c.get("reference") == claim["reference"])
                conn.executemany(
                    """UPDATE agency_solicitation AS s SET title=?
                       WHERE buyer_id=? AND source='tpa_board' AND native_ref=? AND title=?
                       AND EXISTS (SELECT 1 FROM agency_bid b WHERE b.buyer_id=s.buyer_id
                                   AND b.source=s.source AND b.native_ref=s.native_ref
                                   AND b.report_url=? AND b.lot=?)""",
                    [(decision["title"], buyer_id, claim["reference"], title, key[0], claim["lot"])
                     for title in titles],
                )
            if claim["document"] == 250773 and claim["index"] == 1:
                # A previous partial replay may have used the consultant's
                # five-site title before the four-site Board table arrived.
                primary = _matched_claim(claim, _cached(conn, key))
                if primary and primary.get("title"):
                    for letter in decision["repeats"]:
                        previous = _matched_claim(letter, _cached(conn, letter["key"]))
                        if previous and previous.get("title"):
                            conn.execute(
                                """UPDATE agency_solicitation SET title=?
                                   WHERE buyer_id=? AND source='tpa_board' AND native_ref=? AND title=?""",
                                (primary["title"], buyer_id, claim["reference"], previous["title"]),
                            )
            proposal = claim is decision["report"] and decision.get("memo_only") == "proposal"
            if (claim is decision["report"] and "reference" not in decision and not proposal
                    and not decision.get("other_buyer") and not decision.get("requires_approval")
                    and not decision.get("amends") and not decision.get("preliminary")):
                continue
            ref = claim.get("reference")
            fallback = f"{key[0]}#{claim['index']}" if "index" in claim else key[0]
            original = ref.upper() if ref else fallback
            remove_orphan(conn, buyer_id, "tpa_board", original, *key)
            referred = decision.get("withheld", False) or claim.get("bid_only", False)
            if (referred or proposal or claim["document"] in (150454, 150494, 250779, 250780)) and _matched_claim(
                claim, _cached(conn, key)
            ):
                # Upserts preserve existing values on NULL. Limit corrections to
                # these exact bids without an award, including partial archives.
                conn.execute(
                    """UPDATE agency_solicitation AS s SET status=NULL,
                       closing_date=CASE WHEN ? AND closing_date IN ('2019-05-22','2019-05-24')
                                         THEN NULL ELSE closing_date END
                       WHERE buyer_id=? AND source='tpa_board' AND native_ref IN (?, ?)
                       AND (status IS NULL OR status='awarded')
                       AND EXISTS (SELECT 1 FROM agency_bid b WHERE b.buyer_id=s.buyer_id
                                   AND b.native_ref=s.native_ref AND b.source=s.source AND b.report_url=?)
                       AND NOT EXISTS (SELECT 1 FROM agency_award a WHERE a.buyer_id=s.buyer_id
                                       AND a.native_ref=s.native_ref)""",
                    (referred, buyer_id, original, decision.get("reference", original), key[0]),
                )
    for key, pair in _delegations().items():
        if key != pair["summary"]:
            continue
        for item in pair["items"]:
            remove_orphan(conn, buyer_id, "tpa_board", f"{key[0]}#{item['index']}", *key)
            if "tender" in item or "original_ref" in item:
                remove_orphan(conn, buyer_id, "tpa_board", item["memo_ref"], *pair["memo"])

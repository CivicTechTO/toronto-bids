"""TCHC Board approvals, committee recommendations and evaluated submissions."""

from collections import defaultdict
from decimal import Decimal
from importlib import resources
import tomllib

from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.linking.agency_portal import reviewed_links
from toronto_bids.linking.agency_reference import normalize_agency_reference
from toronto_bids.sources import tchc_awards
from toronto_bids.sources.reviewed import retire_empty_alias


BASE = "https://torontohousing.ca/sites/default/files/"
EVIDENCE = tomllib.loads(resources.files("toronto_bids.data").joinpath("tchc_decisions.toml").read_text("utf-8"))
_DECISIONS = defaultdict(list)
_COMBINED = defaultdict(list)
_CHECKED = {}
_TABLES = {}
_pest_path, _pest_digest, *_ = EVIDENCE["pest"]["report"]
_PEST = BASE + _pest_path, _pest_digest
_CHECKED[_PEST[0]] = _PEST[1]


def _purchase_reports(records):
    """Index every approved change, including multiple changes in a single PAC return."""
    purchases, recaps = {}, defaultdict(dict)
    for purchase in records:
        path, digest, *_ = purchase["report"]
        key = BASE + path, digest
        if key in purchases:
            raise ValueError(f"Duplicate TCHC purchase at {path}")
        purchases[key] = purchase
        changes = set()
        for pac in purchase.get("pac", []):
            other, sha, slot, *_ = pac["report"]
            entries = recaps[BASE + other, sha]
            if slot in entries or pac.get("previous") in changes:
                raise ValueError(f"Duplicate TCHC recap at {other} slot {slot}")
            entries[slot] = purchase, pac
            changes.add(pac.get("previous"))
    return purchases, recaps


_PURCHASES, _PAC_RECAPS = _purchase_reports(EVIDENCE["purchase"].values())
_CHECKED.update({url: digest for url, digest in (*_PURCHASES, *_PAC_RECAPS)})
_SUBMISSIONS = {(BASE + s["report"][0], s["report"][1]): s for s in EVIDENCE["submission"]}
for decision in EVIDENCE["decision"]:
    for report in decision["reports"]:
        _DECISIONS[BASE + report[0], report[1]].append((decision, report))
        if len(report) == 6:
            _CHECKED[BASE + report[0]] = report[1]
for entry in EVIDENCE["combined"]:
    report = entry["report"]
    _COMBINED[BASE + report[0], report[1]].append(entry)
    _CHECKED[BASE + report[0]] = report[1]
for table in EVIDENCE["table"]:
    for report in [table["report"], *table["other"]]:
        _TABLES[BASE + report[0], report[1]] = table, report


def _contract(contracts, report):
    _, _, position, ref, date, *_ = report
    if 1 <= position <= len(contracts):
        contract = contracts[position - 1]
        if contract.get("reference") == (ref or None) and contract.get("decision_date") == (date or None):
            return contract
    raise RuntimeError(f"Changed TCHC report for {ref} at position {position}")


def _bids(contract):
    return [[bid["supplier_name"], bid.get("amount_raw") or "", bid.get("status")] for bid in contract.get("bids", [])]


def _submissions(contract, evidence):
    """Add only the submitters explicitly identified in this report's evaluation."""
    names = evidence["bidders"]
    cached_names = evidence.get("cached_names", {})
    amounts = evidence.get("cached_amounts", [evidence.get("cached_amount")] * len(names))
    expected = [(cached_names.get(name, name), value) for name, value in zip(names, amounts, strict=True)]
    observed = [(a["supplier_name"], a.get("amount_raw")) for a in contract.get("awards", [])]
    if (observed != expected or _bids(contract) != evidence.get("existing", [])
            or contract.get("declared_submissions") != evidence.get("submissions")
            or ("passed" in evidence and contract.get("declared_compliant") != evidence["passed"])
            or contract.get("solicitation_type") != evidence["kind"]
            or contract.get("stage") != "single_stage"
            or contract.get("prequalified") or contract.get("invited_to_tender")):
        raise RuntimeError(f"Changed TCHC submission evidence for {contract['reference']}")
    # Preserve SNL Techlink's withdrawal on 22034 alongside its replacement.
    stage = evidence.get("result_stage", "Named submission")
    return contract.get("bids", []) + [dict(supplier_name=name, status="not_stated", result_stage=stage)
                                        for name in names]


def _expected(awards, check):
    if "amount" in check:
        return [[name, check["amount"]] for name, _ in awards]
    return check.get("observed", awards)


def _reference(contract):
    try:
        return normalize_agency_reference("toronto-community-housing", contract.get("reference"))
    except ValueError:
        return None


def _checked_contract(contracts, report, awards):
    """Check the raw PAC row or individual report before removing any repeated total."""
    contract = _contract(contracts, report)
    check = report[5]
    expected = _expected(awards, check)
    ref = _reference(contract)
    observed = [[a.get("supplier_name"), a.get("amount_raw") or ""] for a in contract.get("awards", [])]
    bids = [[name, amount if check.get("priced") else check.get("bid_price", ""), check["bid_status"]]
            for name, amount in expected if "bid_status" in check]
    if (len(contracts) != check.get("count", 1) or observed != expected or _bids(contract) != bids
            or contract.get("declared_submissions") != check.get("received")
            or contract.get("declared_compliant") != check.get("passed")
            or contract.get("solicitation_type") != check["kind"]
            or contract.get("stage") != "single_stage"
            or contract.get("prequalified") or contract.get("invited_to_tender")
            or ("title" in check and contract.get("title") != check["title"])
            or (ref and sum(_reference(c) == ref for c in contracts) != 1)):
        raise RuntimeError(f"Changed TCHC purchase evidence for {report[3]}")
    if check.get("priced"):
        # The reported figure covers multiple suppliers or includes a contingency.
        return dict(contract, bids=[dict(supplier_name=name, status=status) for name, _, status in bids])
    return contract


def _superseded(decision, report, available):
    """Do not replace one half of a purchase while its previous keys are protected."""
    for other in decision["reports"]:
        if other == report:
            continue
        path, digest, *_ = other
        if available(BASE + path, digest, cached_only=True):
            continue
        cached = _expected(decision["awards"], other[5])
        if any(available(BASE + path, digest, award=(name, amount or None))
               for name, amount in cached + decision["awards"]):
            raise RuntimeError(f"Pending TCHC purchase evidence for {decision['ref']}")
    primary = decision["reports"][0]
    return report != primary and available(BASE + primary[0], primary[1], cached_only=True)


def _table(contract, table, report, available):
    ref = table["ref"]
    primary = table["report"]
    expected = table["bids"] if report == primary else [report[5:]]
    if _bids(contract) != expected or contract.get("declared_submissions") != len(table["bids"]):
        raise RuntimeError(f"Changed TCHC submission table for {ref}")
    if report != primary and available(BASE + primary[0], primary[1], cached_only=True):
        return []

    # The PAC reports name selected vendors in particular groups. Their
    # contract values cannot replace the confidential submissions in 23059.
    if ref == "RFP 23059":
        return [dict(supplier_name=name, status=status, result_stage="Fire services evaluation")
                for name, _, status in expected]
    header = "Replacement Service only" if ref == "RFP 21094" else "PM Service only"
    bids = []
    for name, price, _ in expected:
        # The Board report adds a demand allowance to Firenza's price. The
        # maintenance-only bid is independently stated in committee Table 1.
        if report != primary and ref == "RFP 21096":
            bids.append(dict(supplier_name=name, status="compliant", result_stage="Qualified submission"))
        elif price:
            bids.append(dict(supplier_name=name, amount_raw=price, price_header=header,
                             status="compliant", result_stage="Stage 3 pricing"))
        else:
            bids.append(dict(supplier_name=name, status="non_compliant",
                             result_stage="Stage 2 rated criteria (below 70 points)"))
    return bids


def _decision(contract, decision, report, available):
    ref, primary = decision["ref"], decision["reports"][0]
    expected = decision["awards"]
    # The two earlier committee rosters omit legal suffixes for two firms each.
    abbreviated = "short_names" in decision and report != primary
    if abbreviated:
        expected = [[name.split(" (")[0] if name.split(" (")[0] in decision["short_names"] else name, amount]
                    for name, amount in expected]
    if ref == "RFP 19267" and report != decision["reports"][-1]:
        expected = [[name, decision["shared"]] for name, _ in expected]
    observed = [[a["supplier_name"], a.get("amount_raw") or ""] for a in contract.get("awards", [])]
    if len(report) == 6:
        # These reports were already checked against their individual observations.
        if not report[3]:
            # The earlier BIFAC recommendation has no extracted reference.
            # The later capital register confirms the common Board identity.
            contract = dict(contract, reference=ref)
        if "title" in decision:
            contract = dict(contract, title=decision["title"])
        if "change" in decision:
            # Each voted increase has its own report number. The original
            # RFP stays on the underlying award and in the change title.
            contract = dict(contract, reference=decision["change"])
        if _superseded(decision, report, available):
            return dict(contract, awards=[])
    elif observed != expected:
        raise RuntimeError(f"Changed TCHC award or supplier list for {ref}")

    awards = [dict(supplier_name=name, amount_raw=amount or None) for name, amount in decision["awards"]]
    result = dict(contract, awards=awards)
    if "submissions" in decision:
        # The reports name proponents that passed the evaluation.
        existing = _bids(contract)
        if (contract.get("declared_submissions") != decision["submissions"]
                or existing and existing != [[name, "", "compliant"] for name, _ in expected]):
            raise RuntimeError(f"Changed TCHC evaluated roster for {ref}")
        if abbreviated and available(BASE + primary[0], primary[1], cached_only=True):
            return dict(result, awards=[], bids=[])
        stage = decision.get("result_stage", "Evaluated main roster")
        result["bids"] = [dict(supplier_name=a["supplier_name"], status="compliant", result_stage=stage)
                          for a in awards]
    if decision.get("hold") == "approval":
        # A recommendation without a recorded approval supports no award.
        return dict(result, awards=[])
    if decision.get("hold") == "date":
        # Both Enform tables agree on the site and value, but disagree on the date.
        return dict(result, decision_date=None, award_date=None)
    date = decision["date"].isoformat()
    file = (decision.get("confirmation") or EVIDENCE["minutes"][date])[0]
    return dict(result, decision_date=date, award_report_url=BASE + file + f"#page={decision['page']}")


def _pac_claim(purchase, pac):
    """The PAC row identifies either an earlier change or the current approval."""
    if "previous" in pac:
        _, _, amount, lot = purchase["previous"][pac["previous"] - 1]
        return amount, lot, pac["report"][4], BASE + pac["report"][0] + f"#page={pac['page']}"
    day, page = purchase["approved"]
    return purchase["observed"][0][0], None, day, BASE + EVIDENCE["minutes"][day][0] + f"#page={page}"


def _pac_recap(purchase, pac, contracts, available):
    report = pac["report"]
    path, digest, ref, *_ = purchase["report"]
    amount, lot, day, authority = _pac_claim(purchase, pac)
    observed = [[report[5]["supplier"], amount]]
    contract = _checked_contract(contracts, report, observed)
    names = {report[5]["supplier"], purchase["supplier"]}
    if sum(a.get("supplier_name") in names and a.get("amount_raw") == amount
           for c in contracts for a in c.get("awards", [])) != 1:
        raise RuntimeError(f"Repeated TCHC purchase evidence for {ref}")
    if available(BASE + path, digest, cached_only=True):
        return dict(contract, awards=[])
    if available(BASE + path, digest, award=(purchase["supplier"], amount)):
        raise RuntimeError(f"Pending TCHC purchase evidence for {ref}")
    return dict(contract, reference=ref, title=purchase.get("title", purchase["observed"][0][1]),
                decision_date=day, award_report_url=authority,
                awards=[dict(supplier_name=purchase["supplier"], amount_raw=amount, lot=lot)])


def _approved_sites(purchase):
    """An adopted change may price each site separately. Replace its one aggregate."""
    day, _ = purchase["approved"]
    aggregate, = purchase["observed"]
    sites = purchase["approved_sites"]
    total = sum(Decimal(amount[1:].replace(",", "")) for _, _, amount in sites)
    if (len(sites) < 2 or len({lot for _, lot, _ in sites}) != len(sites)
            or any(not lot or page < 1 for page, lot, _ in sites)
            or f"${total:,.2f}" != aggregate[0]):
        raise RuntimeError(f"Changed TCHC site allocations for {purchase['ref']}")
    minutes = BASE + EVIDENCE["minutes"][day][0]
    return [
        dict(reference=purchase["ref"], title=purchase["title"], decision_date=day,
             award_report_url=minutes + f"#page={page}",
             awards=[dict(supplier_name=purchase["supplier"], amount_raw=amount, lot=lot)])
        for page, lot, amount in sites
    ]


def _purchase(purchase, original, result, available):
    """A change request and the earlier purchases it lists have separate outcomes."""
    path, _, ref, date, kind = purchase["report"]
    url = BASE + path
    supplier = purchase["supplier"]
    observed = purchase["observed"]
    if len(original) != len(observed):
        raise RuntimeError(f"Changed TCHC purchase count at {url}")
    for contract, (amount, title) in zip(original, observed, strict=True):
        awards = [(a.get("supplier_name"), a.get("amount_raw")) for a in contract.get("awards", [])]
        if (contract.get("reference") != (ref or None) or contract.get("decision_date") != (date or None)
                or contract.get("title") != title or contract.get("solicitation_type") != kind
                or contract.get("stage") != "single_stage" or contract.get("bids")
                or contract.get("declared_submissions") is not None or contract.get("declared_compliant") is not None
                or contract.get("prequalified") or contract.get("invited_to_tender") or awards != [(supplier, amount)]):
            raise RuntimeError(f"Changed TCHC purchase evidence at {url}")

    ref = purchase.get("ref", ref)
    if "approved_sites" in purchase:
        result = _approved_sites(purchase)
    elif "approved" in purchase:
        day, page = purchase["approved"]
        minutes = BASE + EVIDENCE["minutes"][day][0] + f"#page={page}"
        result = [dict(c, reference=ref or None, decision_date=day, award_report_url=minutes) for c in result]
        if "approved_lot" in purchase:
            current, = result
            award, = current["awards"]
            current["awards"] = [dict(award, lot=purchase["approved_lot"])]
    elif "deferred" in purchase or "pulled" in purchase:
        result = []
    # Some reports already supply the adopted vote for the current increase.
    # A dated history row has its own approval day, never the committee report date.
    title = purchase.get("title", observed[0][1])
    earlier = {}
    for pac in purchase.get("pac", []):
        report = pac["report"]
        path, digest = BASE + report[0], report[1]
        price, _, approval, authority = _pac_claim(purchase, pac)
        if "previous" in pac:
            earlier[pac["previous"]] = approval, authority
        if not available(path, digest, cached_only=True) and any(
            available(path, digest, award=(name, price)) for name in (supplier, report[5]["supplier"])
        ):
            raise RuntimeError(f"Pending TCHC purchase evidence for {ref}")
    for i, (page, day, amount, lot, *other) in enumerate(purchase.get("previous", []), 1):
        report_url = url + f"#page={page}"
        if day in purchase.get("votes", {}):
            report_url = purchase["votes"][day][0]
        if i in earlier:
            day, report_url = earlier[i]
        result.append(dict(
            reference=other[0] if other else ref, title=lot if other else title, decision_date=day or None,
            award_report_url=report_url,
            awards=[dict(supplier_name=supplier, amount_raw=amount, lot=lot)],
        ))
    if "register" in purchase:
        register = purchase["register"]
        lots = register["lots"]
        if len({lot for lot, _, _ in lots}) != len(lots) or not lots:
            raise RuntimeError(f"Changed TCHC original allocations for {ref}")
        result.append(dict(
            reference=ref, title=title,
            award_report_url=tchc_awards.url(register["year"]) + f"#page={register['page']}",
            awards=[dict(supplier_name=firm, amount_raw=value, lot=lot) for lot, firm, value in lots],
        ))
    if "annual" in purchase:
        # Hilditch's expense was deferred. Only the executed contract register
        # confirms the later increase, in whole dollars and without a vote date.
        year, page, amount, lot = purchase["annual"]
        result.append(dict(
            reference=ref, title=title, award_report_url=tchc_awards.url(year) + f"#page={page}",
            awards=[dict(supplier_name=supplier, amount_raw=amount, lot=lot)],
        ))
    return result


def _retire_heading(conn, buyer_id, url, digest, title, *, ref=None):
    if conn.execute(
        """SELECT 1 FROM background_pdf b JOIN extraction_cache e USING(sha256)
           WHERE b.url=? AND b.sha256=? AND b.kind='agency_board' AND b.http_status IS NULL
             AND e.extractor_version=?""", (url, digest, EXTRACTOR_VERSION),
    ).fetchone():
        retire_empty_alias(conn, buyer_id, "tchc_board", ref or url, title)


def cleanup_purchases(conn, buyer_id):
    """Retire only reviewed fallback headings and correct the reviewed proposal titles."""
    for (url, digest), entries in _DECISIONS.items():
        for decision, report in entries:
            if "original" in decision:
                # Earlier releases took the title of the 2022 increase for the entire RFP.
                (supplier, amount), = decision["awards"]
                conn.execute("""
                    UPDATE agency_solicitation AS s SET title=?
                    WHERE buyer_id=? AND source='tchc_board' AND native_ref=? AND title=? AND portal_url IS NULL
                      AND EXISTS (SELECT 1 FROM agency_award a
                                  JOIN background_pdf b ON b.url=a.staff_report_url
                                  JOIN extraction_cache e ON e.sha256=b.sha256
                                  WHERE a.buyer_id=s.buyer_id AND a.native_ref=s.native_ref AND a.source=s.source
                                    AND a.supplier_name_raw=? AND a.award_amount=? AND a.award_date=?
                                    AND b.http_status IS NULL AND b.kind='agency_board' AND e.extractor_version=?)
                """, (decision["title"], buyer_id, decision["ref"], report[5]["title"], supplier, amount,
                      decision["date"].isoformat(), EXTRACTOR_VERSION))
            elif not report[3]:
                _retire_heading(conn, buyer_id, url, digest, report[5]["title"])
            elif decision.get("hold") == "approval" and len(report) == 6 and "title" in report[5]:
                _retire_heading(conn, buyer_id, url, digest, report[5]["title"], ref=report[3])
    for (url, digest), entries in _PAC_RECAPS.items():
        for slot, (_, pac) in entries.items():
            _retire_heading(conn, buyer_id, url, digest, pac["report"][5]["title"], ref=url + f"#{slot}")
    linked = {(p["report_url"], p["sha256"], p["native_ref"], p["alternate_title"]): p["portal_url"]
              for p in reviewed_links("tchc_board")}
    for (url, digest), purchase in _PURCHASES.items():
        old = purchase["observed"][0][1]
        ref = purchase.get("ref") or _reference({"reference": purchase["report"][2]})
        if (not ref and ("deferred" in purchase or "pulled" in purchase)
                or not purchase["report"][2] and purchase.get("ref")):
            # Retire a URL fallback only after a verified withdrawal or reassignment.
            _retire_heading(conn, buyer_id, url, digest, old)
        if "title" in purchase:
            portal = linked.get((url, digest, ref, purchase["title"]))
            conn.executemany(
                """UPDATE agency_solicitation AS s SET title=?
                   WHERE buyer_id=? AND source='tchc_board' AND native_ref=? AND title=?
                     AND (portal_url IS NULL OR portal_url=?)
                     AND EXISTS (SELECT 1 FROM agency_award a
                                 WHERE a.buyer_id=s.buyer_id AND a.native_ref=s.native_ref AND a.source=s.source
                                   AND a.supplier_name_raw=? AND a.staff_report_url=?)""",
                [(purchase["title"], buyer_id, ref, title, portal, purchase["supplier"], url)
                 for title in [old, *purchase.get("prior_titles", [])]],
            )


def _pest_rosters(contracts):
    """The annual tables name the firms. The later program report dates their approvals."""
    pest = EVIDENCE["pest"]
    _checked_contract(contracts, pest["report"], [])
    result = []
    seen = set()
    for item in pest["rosters"]:
        ref, day, names = item["ref"], item["date"], item["suppliers"]
        if (ref in seen or not names or not item["lot"]
                or len({n.strip().casefold() for n in names if n.strip()}) != len(names)):
            raise RuntimeError(f"Changed TCHC pest roster for {ref}")
        seen.add(ref)
        url = tchc_awards.url(str(day.year)) + f"#page={item['page']}"
        result.append(dict(
            reference=ref, title=item["title"], decision_date=day.isoformat(), award_report_url=url,
            awards=[dict(supplier_name=name, lot=item["lot"]) for name in names],
        ))
    return result


def review_contracts(row, contracts, available):
    """Validate each role against the original input slots."""
    key = row["url"], row["sha256"]
    if row["url"] in _CHECKED and _CHECKED[row["url"]] != row["sha256"]:
        raise RuntimeError(f"Reviewed TCHC report changed at {row['url']}")
    if key == _PEST:
        return _pest_rosters(contracts)
    if not any(key in group for group in (_TABLES, _DECISIONS, _SUBMISSIONS, _COMBINED, _PURCHASES, _PAC_RECAPS)):
        return contracts
    result = contracts.copy()
    for decision, report in _DECISIONS.get(key, ()):
        contract = (_checked_contract(contracts, report, decision["awards"])
                    if len(report) == 6 else _contract(contracts, report))
        result[report[2] - 1] = _decision(contract, decision, report, available)
        if "earlier" in decision and report == decision["reports"][0]:
            # The new alarm tender gives the exact price for its predecessor.
            # Its one current bidder and its award date belong only to the new call.
            earlier = decision["earlier"]
            result.append(dict(
                reference=earlier["ref"], title=earlier["title"],
                award_report_url=row["url"] + f"#page={earlier['page']}",
                awards=[dict(supplier_name=earlier["supplier"], amount_raw=earlier["amount"], lot=earlier["lot"])],
            ))
    for entry in _COMBINED.get(key, ()):
        report = entry["report"]
        contract = _checked_contract(contracts, report, entry["observed"])
        awards = [dict(supplier_name=name) for name, _ in entry["observed"]]
        result[report[2] - 1] = dict(contract, awards=awards)
    if key in _TABLES:
        table, report = _TABLES[key]
        bids = _table(_contract(contracts, report), table, report, available)
        index = report[2] - 1
        result[index] = dict(result[index], bids=bids)
    if key in _SUBMISSIONS:
        evidence = _SUBMISSIONS[key]
        report = evidence["report"]
        if len(contracts) != 1:
            raise RuntimeError(f"Changed TCHC contract count for {report[3]}")
        bids = _submissions(_contract(contracts, report), evidence)
        result[0] = dict(result[0], bids=bids)
    for slot, (purchase, pac) in _PAC_RECAPS.get(key, {}).items():
        result[slot - 1] = _pac_recap(purchase, pac, contracts, available)
    if key in _PURCHASES:
        return _purchase(_PURCHASES[key], contracts, result, available)
    return result

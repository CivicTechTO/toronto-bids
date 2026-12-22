"""Toronto Public Library approvals and amendments checked against Board records."""

from importlib import resources
import tomllib

from toronto_bids.extract import cached_contracts
from toronto_bids.linking.agency_reference import normalize_agency_reference
from toronto_bids.sources import tpl_archives, tpl_history
from toronto_bids.sources.reviewed import remove_orphan, retire_empty_alias

_CDN = "https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/"
_REPORTS = tomllib.loads(
    resources.files("toronto_bids.data").joinpath("tpl_review.toml").read_text(encoding="utf-8")
)
_KEYS = {(_CDN + doc["path"], doc["sha256"]): key for key, doc in _REPORTS.items()}


def _original(key, rows):
    doc = _REPORTS[key]
    for row in rows:
        if row["url"] == _CDN + doc["path"]:
            if row["sha256"] != doc["sha256"]:
                raise RuntimeError(f"Reviewed TPL report changed at {row['url']}")
            contracts = cached_contracts(row)
            if len(contracts) != 1:
                raise RuntimeError(f"Ambiguous TPL original at {row['url']}")
            return contracts[0]
    return None


def _reference(key, rows):
    original = _original(key, rows)
    if original:
        ref = normalize_agency_reference("toronto-public-library", original.get("reference"))
        if ref:
            return ref
    # The documented original report URL is also the normal single-contract fallback.
    return _CDN + _REPORTS[key]["path"]


def _decision(contract, claim, rows):
    awards = contract.get("awards", [])
    if "awards" in claim:
        if [[a.get("supplier_name"), a.get("amount_raw")] for a in awards] != claim["awards"]:
            raise RuntimeError("Reviewed TPL award list changed")
    else:
        supplier, *amount = claim["award"]
        expected = amount[0] if amount else None
        if (len(awards) != 1 or awards[0].get("supplier_name") != supplier
                or awards[0].get("amount_raw") not in (expected, claim.get("approved", expected))):
            raise RuntimeError(f"Reviewed TPL award changed for {supplier}")
    result = contract.copy()
    if "ref" in claim:
        result["reference"] = claim["ref"]
    elif "original" in claim:
        result["reference"] = _reference(claim["original"], rows)
    elif "amends" in claim:
        # A later decision cannot supply the original call's title, dates or bidders.
        # Keep it on its own report until the exact earlier competition is present.
        key = claim["amends"]
        doc = _REPORTS[key]
        if contract.get("reference") or contract.get("bids"):
            raise RuntimeError(f"Unexpected TPL amendment to {key}")
        original = _original(key, rows)
        if original is not None:
            if original.get("reference") != doc.get("reference") or not original.get("awards"):
                raise RuntimeError(f"Conflicting original TPL award for {key}")
            result.update(reference=original.get("reference") or _CDN + doc["path"],
                          title=original.get("title"), posted_date=original.get("posted_date"),
                          closed_date=original.get("closed_date"))
    if "approved" in claim:
        result["awards"] = [dict(awards[0], amount_raw=claim["approved"])]
    if "minutes" in claim:
        result["decision_date"] = claim["date"].isoformat()
        result["award_report_url"] = _CDN + claim["minutes"]
    elif claim.get("delegated"):
        # The cited date belongs to the original award. The revision was within staff authority.
        result.update(decision_date=None, award_date=None)
    return result


def _submissions(doc, contracts):
    """Fill one empty list only where the report explicitly identifies the bidders."""
    if len(contracts) != 1:
        raise RuntimeError(f"Ambiguous TPL competition in {doc['path']}")
    contract = contracts[0].copy()
    awards = contract.get("awards", [])
    if (contract.get("reference") != doc.get("reference")
            or contract.get("solicitation_type") != doc["call"]
            or contract.get("declared_submissions") != doc.get("declared")
            or ("compliant" in doc and contract.get("declared_compliant") != doc["compliant"])
            or (awards and [a.get("supplier_name") for a in awards] != doc["submitters"])):
        raise RuntimeError(f"Conflicting TPL submission evidence in {doc['path']}")
    if "deferred" in doc and awards:
        # The Board deferred both the construction tender and the architect amendment.
        if (contract.get("decision_date") != doc["deferred"].isoformat()
                or awards[0].get("amount_raw") != doc.get("deferred_amount", doc.get("tender"))):
            raise RuntimeError("Conflicting Pleasant View award")
        contract["awards"] = []
    if not contract.get("bids"):
        stage = "Tender submissions" if doc["call"] == "RFT" else f"{doc['call']} evaluation"
        contract["bids"] = [
            dict(supplier_name=name, result_stage=doc.get("stage", stage),
                 status=doc.get("status", "not_stated" if doc["call"] == "RFP" else "compliant"))
            for name in doc["submitters"]
        ]
        if "tender" in doc:
            [bid] = contract["bids"]
            bid.update(amount_raw=doc["tender"], amount_basis="plus_HST")
        if "scored_lots" in doc:
            contract["bids"] = [
                dict(bid, lot=lot) for bid in contract["bids"]
                for lot in doc["scored_lots"][bid["supplier_name"]]
            ]
    return contract


def _prior_commitments(doc, raw, reviewed):
    """Separate earlier commitments from an increase approved in the same report."""
    [claim] = doc["claims"]
    if (len(raw) != 1 or raw[0].get("bids") or raw[0].get("reference") != doc.get("reference")
            or raw[0].get("posted_date") or raw[0].get("closed_date") not in (None, doc.get("submitted"))
            or any(raw[0].get(key) not in (None, claim["date"].isoformat()) for key in ("decision_date", "award_date"))
            or any(a.get("value_confidential") for a in raw[0]["awards"])):
        raise RuntimeError(f"Conflicting TPL commitment history in {doc['path']}")
    url = _CDN + doc["path"]
    [change] = reviewed
    [current] = change["awards"]
    header = dict(reference=change.get("reference") or url, title=change.get("title"),
                  posted_date=change.get("posted_date"), closed_date=None if "submitted" in doc else change.get("closed_date"))
    awards = [dict(current, lot=claim["lot"])]
    if "option" in claim:
        option = claim["option"]
        awards.append(dict(current, lot=option["lot"], amount_raw=option["amount"]))
    result = []
    for earlier in claim["prior"]:
        # Only the initial competition establishes submissions. The later vote
        # cannot supply a day for a delegated award or the preceding renewal.
        prior = dict(supplier_name=current["supplier_name"], amount_raw=earlier["amount"], lot=earlier["lot"])
        result.append(dict(**header, bids=[] if result else change.get("bids", []), awards=[prior],
                           decision_date=earlier["date"].isoformat() if "date" in earlier else None))
    result.append(dict(change, **header, bids=[], awards=awards))
    if "consultant" in doc:
        title, name = doc["consultant"]
        result.append(dict(reference=url + "#2", title=title, awards=[dict(supplier_name=name, amount_raw=None)]))
    return result


def _security_roster(doc, contracts):
    """The initial appointments and the later shared increase carry no individual prices."""
    initial = _submissions(doc, contracts)
    awards = initial.get("awards") or []
    if (not awards or contracts[0].get("bids")
            or any(initial.get(key) for key in ("posted_date", "closed_date", "award_date", "decision_date"))
            or any(a.get("value_confidential") or a.get("amount_raw") is not None for a in awards)):
        raise RuntimeError("Conflicting TPL physical security roster")
    initial.update(reference=_CDN + doc["path"], awards=[dict(a, lot=doc["initial"]) for a in awards])
    increase = dict(initial, bids=[], awards=[dict(a, lot=doc["increase"]) for a in awards],
                    decision_date=doc["date"].isoformat(), award_report_url=_CDN + doc["minutes"])
    return [initial, increase]


def _bid_prices(doc, contracts):
    """Apply the reviewed tax or award distinction only to the exact named amount."""
    if len(contracts) != 1 or contracts[0].get("reference") != doc.get("reference"):
        return
    contract = contracts[0]
    for bid in contract.get("bids", []):
        pair = [bid["supplier_name"], bid.get("amount_raw")]
        if pair in doc.get("excluding_hst", []):
            bid["amount_basis"] = "plus_HST"
        elif pair == doc.get("award_only"):
            # The report names the bidder but quotes only a commitment or estimate.
            bid.update(amount_raw=None, amount_basis=None, price_header=None)


def _branch_tenders(doc, contracts):
    """Replace only the complete reviewed set of supplier observations with its branch prices."""
    if len(contracts) != 1 or not contracts[0].get("awards"):
        return
    contract = contracts[0]
    expected = doc["claims"][0]["awards"] if "claims" in doc else doc["excluding_hst"]
    # A named submission recovered from an empty list has no cached price.
    expected_bids = [[name, None] for name in doc["submitters"]] if "submitters" in doc else expected
    awards = contract["awards"]
    bids = contract.get("bids", [])
    branches = doc["branch_prices"]
    if (contract.get("reference") != doc.get("reference") or contract.get("solicitation_type") != "RFT"
            or contract.get("declared_submissions") != doc.get("declared")
            or contract.get("declared_compliant") != doc["compliant"]
            or [[a.get("supplier_name"), a.get("amount_raw")] for a in awards] != expected
            or [[b.get("supplier_name"), b.get("amount_raw")] for b in bids] != expected_bids
            or any(b.get("status") != "compliant" for b in bids)
            or set(branches) != {name for name, _ in expected}):
        raise RuntimeError(f"Conflicting TPL branch schedule in {doc['path']}")
    if "minutes" in doc:
        # The vote adopts these contractor totals. A partial cache containing
        # prices alone can support the tax basis but no award or decision date.
        contract.update(decision_date=doc["date"].isoformat(), award_report_url=_CDN + doc["minutes"])
    contract["bids"] = [
        dict(supplier_name=name, lot=branch, amount_raw=price, amount_basis="plus_HST",
             status="compliant", result_stage="Lowest compliant bid by branch")
        for name, entries in branches.items() for branch, price in entries
    ]
    if "combined_award" in doc:
        [award] = awards
        contract["awards"] = [dict(award, amount_raw=doc["combined_award"])]
    else:
        contract["awards"] = [
            dict(award, lot=branch, amount_raw=price)
            for award in awards for branch, price in branches[award["supplier_name"]]
        ]


def _furniture(key, contracts, rows):
    """The two OECM dealers share a ceiling. Neither has an individual award value."""
    original = _REPORTS["cassidy_furniture"]
    suppliers = original["suppliers"]
    claims = _REPORTS[key]["claims"]
    if len(contracts) != len(claims) or any(
        c.get("bids") or normalize_agency_reference("toronto-public-library", c.get("reference"))
        or c.get("decision_date") not in (None, claims[-1]["date"].isoformat()) for c in contracts
    ):
        raise RuntimeError("Unexpected TPL furniture contract, decision or bid")

    def shared(claim, ref):
        return dict(reference=ref, title=claim["title"], decision_date=claim["date"].isoformat(),
                    award_report_url=_CDN + claim["minutes"],
                    awards=[{"supplier_name": name, "amount_raw": None} for name in suppliers])

    combined, limit = claims[-1]["award"]
    awards = contracts[-1].get("awards", [])
    names = [a.get("supplier_name") for a in awards]
    combined_claim = names == [combined] and awards[0].get("amount_raw") == limit
    separate_claims = (len(names) == len(suppliers) and set(names) == set(suppliers)
                       and all(a.get("amount_raw") in (None, limit) for a in awards))
    if not (combined_claim or separate_claims):
        raise RuntimeError("Conflicting TPL furniture recipients or limit")

    first = shared(original["claims"][0], _CDN + original["path"])
    if key == "cassidy_furniture":
        return [first]
    # The award key excludes the date. Keep the report's second decision on
    # its own reference so neither unpriced supplier overwrites the 2023 row.
    result = [_decision(contracts[0], claims[0], rows), shared(claims[1], _CDN + _REPORTS[key]["path"] + "#2")]
    if _original("cassidy_furniture", rows) is None:
        # The 2025 report explicitly records the earlier approval on page 3.
        result.append(first)
    return result


def _agreements(doc, contracts, rows):
    """Apply the carried amount, scope and term to the reviewed commitment only."""
    agreements = doc["agreements"]
    if len(contracts) != len(agreements):
        raise RuntimeError(f"Ambiguous TPL commitments in {doc['path']}")
    previous = None
    if "previous" in doc:
        # The second report explicitly identifies both earlier streetscape
        # changes. Without that pair, retain this report's own numbered keys.
        earlier = _REPORTS[doc["previous"]]
        previous = next((row for row in rows if row["url"] == _CDN + earlier["path"]), None)
        if previous and previous["sha256"] != earlier["sha256"]:
            raise RuntimeError(f"Reviewed TPL report changed at {previous['url']}")
        if previous:
            prior = cached_contracts(previous)
            if len(prior) != len(agreements):
                raise RuntimeError("Ambiguous earlier TPL streetscape commitments")
    decisions = []
    for i, (contract, claim) in enumerate(zip(contracts, agreements)):
        if (contract.get("bids") or contract.get("reference") != doc.get("reference")
                or contract.get("posted_date") or contract.get("closed_date")
                or any(contract.get(k) not in (None, doc["date"].isoformat()) for k in ("decision_date", "award_date"))
                or any(a.get("value_confidential") for a in contract.get("awards", []))):
            raise RuntimeError(f"Unexpected TPL competition or decision in {doc['path']}")
        reviewed = _decision(contract, dict(claim, date=doc["date"], minutes=doc["minutes"]), rows)
        if doc.get("deferred_commitment"):
            continue
        if previous:
            reviewed.update(reference=f"{previous['url']}#{i + 1}", title=prior[i].get("title"))
        if "title" in doc:
            reviewed["title"] = doc["title"]
        if "suppliers" in doc:
            # The motion names the three OECM dealers but assigns no shares.
            reviewed["awards"] = [dict(supplier_name=name, amount_raw=None) for name in doc["suppliers"]]
        elif "lot" in claim:
            [award] = reviewed["awards"]
            reviewed["awards"] = [dict(award, lot=claim["lot"])]
            if "additional" in claim:
                amendment = claim["additional"]
                reviewed["awards"].append(dict(award, lot=amendment["lot"], amount_raw=amendment["amount"]))
        decisions.append(reviewed)
    return decisions


def _agreement_headings(conn, buyer_id, doc):
    """Retire an obsolete proposal or scope and update source-specific titles on upgrade."""
    url = _CDN + doc["path"]
    for number, claim in enumerate(doc["agreements"], 1):
        if "prior_title" not in claim:
            continue
        if "title" not in doc:
            ref = f"{url}#{number}" if len(doc["agreements"]) > 1 else url
            retire_empty_alias(conn, buyer_id, "tpl_board", ref, claim["prior_title"])
            continue
        # Keep unrelated or edited titles. Older releases showed only 2020
        # on the provincial agreement and omitted the shared technology cap.
        conn.execute("""
            UPDATE agency_solicitation AS s SET title=?
            WHERE buyer_id=? AND source='tpl_board' AND native_ref=? AND title=?
              AND EXISTS (SELECT 1 FROM agency_award a
                          WHERE a.buyer_id=s.buyer_id AND a.source=s.source AND a.native_ref=s.native_ref
                            AND a.staff_report_url=? AND a.report_url=? AND a.award_date=?)
        """, (doc["title"], buyer_id, doc.get("reference", url), claim["prior_title"],
              url, _CDN + doc["minutes"], doc["date"].isoformat()))


def review_contracts(row, contracts, *, rows, conn=None):
    key = _KEYS.get((row["url"], row["sha256"]))
    if key is None:
        if conn is not None and (archived := tpl_archives.reviewed_contracts(conn, row, contracts)) is not None:
            return archived
        return tpl_history.review_contracts(conn, row, contracts) if conn is not None else contracts
    if key in ("cassidy_furniture", "furniture"):
        return _furniture(key, contracts, rows)
    doc = _REPORTS[key]
    if "agreements" in doc:
        return _agreements(doc, contracts, rows)
    if key == "physical_security":
        return _security_roster(doc, contracts)
    result = [_submissions(doc, contracts)] if "submitters" in doc else contracts.copy()
    for i, claim in enumerate(doc.get("claims", [])):
        if i >= len(contracts):
            raise RuntimeError(f"Missing reviewed TPL award at {row['url']}")
        if "amends" in claim and len(contracts) != 1:
            raise RuntimeError(f"Ambiguous TPL amendment at {row['url']}")
        result[i] = _decision(result[i], claim, rows)
        if "continues" in claim:
            # Sanderson refers to the recess award by branch, amount and
            # month. The earlier staff report alone gives the tender number.
            if (len(contracts) != 1 or contracts[i].get("bids") or contracts[i].get("reference")
                    or contracts[i].get("posted_date") or contracts[i].get("closed_date")):
                raise RuntimeError(f"Unexpected TPL amendment in {doc['path']}")
            if conn is not None and (original := tpl_archives._original(conn, claim)):
                _, header = original
                result[i].update(reference=header["ref"], title=header["title"],
                                 posted_date=header.get("issued"), closed_date=header.get("closed"))
        if "prior" in claim:
            return _prior_commitments(doc, contracts, result)

    if key == "nycl":
        # The 2017 report recaps the first phase and separately awards the second.
        original = _original("nycl_phase_one", rows)
        if original and original.get("awards"):
            result[1] = {}
    elif key == "nycl_phase_one" and contracts:
        original = _original(key, rows)
        if original.get("awards"):
            claim = _REPORTS["nycl"]["claims"][1]
            supplier = original["awards"][0].get("supplier_name")
            amount = original["awards"][0].get("amount_raw")
            bids = original.get("bids", [])
            names = {"Diamond and Schmitt Architects Inc.", "Diamond Schmitt Architects Inc.",
                     "Diamond Schmitt Architects"}
            if (len(original["awards"]) != 1 or supplier not in names
                    or original.get("reference") not in (None, claim["ref"])
                    or amount not in ("$828,500", claim["approved"], doc["components"])
                    or (bids and (len(bids) != 1 or bids[0].get("supplier_name") != supplier
                                  or bids[0].get("amount_raw")))):
                raise RuntimeError("Conflicting TPL 061-2014 award or submission")
            result[0] = dict(
                contracts[0], reference=claim["ref"], decision_date=claim["date"].isoformat(),
                award_report_url=_CDN + claim["minutes"],
                awards=[dict(original["awards"][0], amount_raw=claim["approved"])],
                bids=[dict(supplier_name=supplier, status="not_stated",
                           result_stage="RFP evaluation, Phase 2 interview")],
            )
    elif key == "campbell_architect" and not result[0].get("bids"):
        # The report names the highest-scoring proponent but gives a percentage-based fee.
        result[0]["bids"] = [{"supplier_name": "LGA Architectural Partners Ltd.",
                             "result_stage": "RFP evaluation", "status": "not_stated"}]
    elif key in ("fire", "fire_increase"):
        # The joint RFP identifies Eurotech for the Library portfolio. Its other
        # proponents are documented at City level across several portfolios.
        result[0].update(posted_date="2021-05-20", closed_date="2021-07-16")
        if any(bid.get("supplier_name") != "Eurotech Safety Inc." or bid.get("amount_raw")
               for bid in result[0].get("bids", [])):
            raise RuntimeError("Conflicting TPL portfolio bids for DOC2991939737")
        if key == "fire_increase" and _original("fire", rows):
            result[0]["bids"] = []
        else:
            result[0]["bids"] = [{"supplier_name": "Eurotech Safety Inc.", "status": "compliant",
                                  "result_stage": "Joint RFP, Toronto Public Library portfolio"}]
    elif "excluding_hst" in doc or "award_only" in doc:
        _bid_prices(doc, result)
    elif key == "pleasant_architect_june" and not contracts[0].get("bids"):
        # Both amendment reports name the same 2022 proposal. Prefer the
        # report accompanying the adopted amendment when both are present.
        if _original("pleasant_architect_october", rows):
            result[0]["bids"] = []
    elif key == "pleasant_architect_october":
        # The two reports differ in title capitalization. Keep the earlier
        # call's title on a fresh projection as well as an upgrade.
        june = _original("pleasant_architect_june", rows)
        if june and june.get("title"):
            result[0]["title"] = june["title"]
    elif key == "grounds" and contracts:
        result[0] = dict(result[0], bids=[
            bid for bid in result[0].get("bids", [])
            if bid.get("supplier_name") != "Unnamed proponent (incomplete proposal)"
        ])
    if "branch_prices" in doc:
        _branch_tenders(doc, result)
    return result


def _furniture_titles(conn, buyer_id):
    # Upserts preserve older titles, including a 2025 term once attached to
    # the 2023 reference. Show each shared limit once, on its own decision.
    later = _REPORTS["furniture"]
    for key, suffix in (("cassidy_furniture", ""), ("furniture", "#2")):
        doc = _REPORTS[key]
        claim = doc["claims"][-1]
        conn.execute("""
            UPDATE agency_solicitation AS s SET title=?
            WHERE buyer_id=? AND source='tpl_board' AND native_ref=?
              AND EXISTS (SELECT 1 FROM agency_award a JOIN background_pdf p ON p.url=a.staff_report_url
                          WHERE a.buyer_id=s.buyer_id
                          AND a.native_ref=s.native_ref AND a.source=s.source AND a.award_amount IS NULL
                          AND a.report_url=? AND a.award_date=? AND p.http_status IS NULL
                          AND ((p.url=? AND p.sha256=?) OR (p.url=? AND p.sha256=?)))
        """, (claim["title"], buyer_id, _CDN + doc["path"] + suffix,
              _CDN + claim["minutes"], claim["date"].isoformat(),
              _CDN + doc["path"], doc["sha256"], _CDN + later["path"], later["sha256"]))


def _deferred_status(conn, buyer_id, first, replacement=None):
    # Only a reissued construction tender confirms cancellation. Deferral
    # of an amendment never cancels the underlying architect competition.
    conn.execute("""
        UPDATE agency_solicitation AS s SET status=CASE WHEN EXISTS (
            SELECT 1 FROM background_pdf WHERE url=? AND sha256=? AND http_status IS NULL
        ) THEN 'cancelled' END
        WHERE buyer_id=? AND source='tpl_board' AND native_ref=?
          AND (status IS NULL OR status IN ('awarded','cancelled'))
          AND NOT EXISTS (SELECT 1 FROM agency_award WHERE buyer_id=s.buyer_id AND native_ref=s.native_ref)
          AND EXISTS (SELECT 1 FROM agency_bid b JOIN background_pdf p ON b.report_url=p.url
                      WHERE b.buyer_id=s.buyer_id AND b.source=s.source AND b.native_ref=s.native_ref
                        AND b.bidder_name_raw=? AND p.url=? AND p.sha256=? AND p.http_status IS NULL)
    """, (_CDN + replacement["path"] if replacement else None, replacement["sha256"] if replacement else None,
          buyer_id, first["reference"],
          first["submitters"][0], _CDN + first["path"], first["sha256"]))


def cleanup_solicitations(conn, buyer_id, *, rows):
    """Correct reviewed titles and statuses and retire linked report fallbacks."""
    tpl_history.cleanup_approvals(conn, buyer_id)
    tpl_archives.cleanup(conn, buyer_id)
    _furniture_titles(conn, buyer_id)
    _deferred_status(conn, buyer_id, _REPORTS["pleasant_original"], _REPORTS["pleasant_reissue"])
    _deferred_status(conn, buyer_id, _REPORTS["pleasant_architect_june"])
    active = {(row["url"], row["sha256"]) for row in rows}
    for doc in _REPORTS.values():
        if "agreements" in doc:
            if (_CDN + doc["path"], doc["sha256"]) in active:
                _agreement_headings(conn, buyer_id, doc)
            continue
        url = _CDN + doc["path"]
        if "issued_month" in doc or "submitted" in doc:
            # Remove only the unsupported placeholder or receipt day from a
            # call still sourced from this PDF. Keep independently known days.
            posted = doc["issued_month"] + "-01" if "issued_month" in doc else None
            received = doc.get("submitted")
            ref = normalize_agency_reference("toronto-public-library", doc.get("reference")) or url
            conn.execute("""
                UPDATE agency_solicitation AS s
                SET posted_date=NULLIF(posted_date,?), closing_date=NULLIF(closing_date,?)
                WHERE buyer_id=? AND source='tpl_board' AND native_ref=?
                  AND (posted_date=? OR closing_date=?)
                  AND EXISTS (
                      SELECT 1 FROM background_pdf p WHERE p.url=? AND p.sha256=? AND p.http_status IS NULL
                      AND (EXISTS (SELECT 1 FROM agency_bid b WHERE b.report_url=p.url
                                   AND b.buyer_id=s.buyer_id AND b.source=s.source AND b.native_ref=s.native_ref)
                        OR EXISTS (SELECT 1 FROM agency_award a WHERE COALESCE(a.staff_report_url,a.report_url)=p.url
                                   AND a.buyer_id=s.buyer_id AND a.source=s.source AND a.native_ref=s.native_ref))
                  )
            """, (posted, received, buyer_id, ref, posted, received, url, doc["sha256"]))
        claims = doc.get("claims", [])
        for index, claim in enumerate(claims, start=1):
            if claim.keys() & {"ref", "original", "amends", "continues"}:
                ref = url if len(claims) == 1 else f"{url}#{index}"
                remove_orphan(conn, buyer_id, "tpl_board", ref, url, doc["sha256"])

"""Named submissions established by evaluation sections of Police Board reports."""

from functools import cache
from importlib import resources
import tomllib


_UPLOADS = "https://tpsb.ca/wp-content/uploads/"


@cache
def _reports():
    source = resources.files("toronto_bids.data").joinpath("tpsb_submissions.toml")
    data = tomllib.loads(source.read_text(encoding="utf-8"))
    indexed = {}
    for number, item in data["reports"].items():
        url = _UPLOADS + item["path"]
        parent = item["path"].split("#")[0]
        names = item["names"]
        if url in indexed or not names or len(set(names)) != len(names) or len(names) > item["submissions"]:
            raise ValueError(f"Ambiguous Police submission review for {number}")
        if "second_lot" in item and (len(names) != 1 or not item.get("lot") or item["lot"] == item["second_lot"]):
            raise ValueError(f"Ambiguous Police lot review for {number}")
        indexed[url] = dict(item, number=number, parent=_UPLOADS + parent, digest=data["packages"][parent])
    return indexed


def _current(conn, row, item):
    return row["sha256"] == item["sha256"] and conn.execute("""
        SELECT 1 FROM background_pdf report JOIN background_pdf parent ON parent.url=?
        WHERE report.url=? AND report.sha256=? AND parent.sha256=?
          AND report.kind='agency_board' AND parent.kind='agency_board'
          AND report.http_status IS NULL AND parent.http_status IS NULL
    """, (item["parent"], row["url"], item["sha256"], item["digest"])).fetchone() is not None


def matches_report(item, contracts):
    if len(contracts) != 1:
        return False
    [contract] = contracts
    awards = contract.get("awards", [])
    cached_date = None if item.get("missing_date") else item.get("cached_date", item["date"])
    return (
        contract.get("reference") == item.get("reference", item["number"])
        and contract.get("solicitation_type") == item["call_type"]
        and contract.get("title") == item["title"]
        and contract.get("posted_date") == item.get("posted")
        and contract.get("closed_date") == item["closed"]
        and contract.get("decision_date") == cached_date
        and contract.get("declared_submissions") == item["submissions"]
        and contract.get("declared_compliant") == item.get("compliant")
        and contract.get("documents_taken") == item.get("downloads")
        and (contract.get("prequalified") or []) == (item["names"] if item.get("prequalified") else [])
        and not contract.get("award_date")
        and not contract.get("award_report_url")
        and not contract.get("bids")
        and [a.get("supplier_name") for a in awards] == item["names"]
        and all(a.get("amount_raw") == item.get("amount")
                and a.get("contingency_raw") == item.get("contingency")
                and not a.get("value_confidential") and not a.get("lot") for a in awards)
    )


def original_decision(minute, ref, title, supplier):
    """Return the submission record only for an exact, unique cited award."""
    matches = [
        item for item in _reports().values()
        if item["minute"] == minute and item.get("reference", item["number"]) == ref
        and item["title"] == title and item["names"] == [supplier]
    ]
    return matches[0] if len(matches) == 1 else None


def review_contracts(row, contracts, conn):
    """Use the checked vote for the award and the staff report for the named submissions."""
    url = row["url"]
    item = _reports().get(url)
    if not item:
        return contracts

    vote = f"{item['parent']}#page={item['vote']}"
    if not _current(conn, row, item):
        # A new partial archive can retain its original extraction. A review
        # already in use needs rechecking before a different source replaces it.
        if conn.execute("""
            SELECT 1 FROM agency_award a JOIN buyer b ON b.id=a.buyer_id
            WHERE b.slug='toronto-police-service' AND a.source='tpsb_board'
              AND a.staff_report_url=? AND a.report_url=?
        """, (url, vote)).fetchone():
            raise RuntimeError(f"Missing or changed Police submission evidence at {url}")
        return contracts
    if not matches_report(item, contracts):
        raise RuntimeError(f"Changed Police submission record at {url}")

    [contract] = contracts
    # A MERX result uses its notice URL. The printed number can also differ
    # from the Board's. Check both for duplicate bids without linking the calls.
    existing = conn.execute("""
        SELECT a.source, a.native_ref, a.report_url, a.bidder_name_raw, a.bid_price, a.status, a.result_stage, a.lot
        FROM agency_bid a JOIN buyer b ON b.id=a.buyer_id
        WHERE b.slug='toronto-police-service'
          AND (a.native_ref IN (?, ?, ?, ?) OR a.report_url=?)
    """, (item["number"], contract["reference"], item.get("notice"), item.get("notice_reference"), url))
    # One notice reports a single unscoped result while the evaluation
    # independently identifies the compliant bid on each of its two parts.
    lots = (item["lot"], item["second_lot"]) if "second_lot" in item else (None,)
    reviewed = {
        ("tpsb_board", contract["reference"], url, name, None, item["status"], item["stage"], lot)
        for name in item["names"] for lot in lots
    }
    if "second_lot" in item:
        reviewed.add(("merx", item["notice"], item["notice_result"], item["notice_bidder"],
                      None, None, "Bid Results", None))
    if any(tuple(bid) not in reviewed for bid in existing):
        raise RuntimeError(f"Overlapping Police submission record at {url}")

    contract.update(decision_date=item["date"], award_report_url=vote)
    contract["bids"] = [
        dict(supplier_name=name, status=item["status"], result_stage=item["stage"], lot=lots[0])
        for name in item["names"]
    ]
    if "second_lot" in item:
        # P2024-1212-7.0 only covers Part 1. The report confirms a separate
        # Part 2 award below the approval threshold, without a price or date.
        [bid] = contract["bids"]
        lot = item["second_lot"]
        contracts.append(dict(reference=contract["reference"], title=contract["title"],
                              bids=[dict(bid, lot=lot)], awards=[dict(supplier_name=bid["supplier_name"], lot=lot)]))
    for award in contract["awards"]:
        if "approved_amount" in item:
            award["amount_raw"] = item["approved_amount"]
        if "lot" in item:
            award["lot"] = item["lot"]
    return contracts

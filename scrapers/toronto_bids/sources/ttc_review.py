"""Independent TTC approvals for previously withheld historical staff recommendations."""

from importlib import resources
from pathlib import Path
import tomllib

from toronto_bids.linking.agency_portal import apply_reviewed_links
from toronto_bids.models import AgencyAward
from toronto_bids.sources import ttc_minutes
from toronto_bids.sources.reviewed import missing_rows, verify_pdf
from toronto_bids.store import db

BOARD = "https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/"


def meetings():
    data = resources.files("toronto_bids.data").joinpath("ttc_history.toml")
    return tomllib.loads(data.read_text(encoding="utf-8"))


def documents(review):
    """The exact public PDF URLs, hashes and archive roles for staging and review."""
    for meeting in review.values():
        yield BOARD + meeting["minutes"], meeting["sha256"], "ttc_archive_minutes"
        for item in meeting["items"]:
            yield BOARD + item["report"], item["sha256"], "ttc_board"


def import_history(conn, data_dir):
    """Match already-held bids to reviewed decisions. The caller owns the transaction."""
    review = meetings()
    directory = Path(data_dir) / "agencies/ttc_history/documents"
    for url, digest, kind in documents(review):
        verify_pdf(directory / (digest + ".pdf"), digest)
        if not conn.execute(
            "SELECT 1 FROM background_pdf WHERE url=? AND sha256=? AND kind=? AND http_status IS NULL",
            (url, digest, kind),
        ).fetchone():
            raise ValueError(f"Missing or conflicting TTC document at {url}")

    decisions = (
        (item.get("reference", BOARD + item["report"]), BOARD + item["report"],
         date, BOARD + meeting["minutes"], item["awards"])
        for date, meeting in review.items() for item in meeting["items"]
    )
    result = _import_decisions(conn, decisions)
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-transit-commission'").fetchone()
    linked = apply_reviewed_links(conn, buyer[0], "ttc_board")
    if linked:
        result["portal_links"] = linked
    return result


def import_minutes(conn, data_dir):
    """Verify the earlier inline minutes separately from the PDF collection."""
    directory = Path(data_dir) / "agencies/ttc_history"
    review = ttc_minutes.meetings()
    return _import_decisions(conn, ttc_minutes.decisions(conn, directory, review),
                             corrections=ttc_minutes.corrections(conn, directory, review))


def _import_decisions(conn, decisions, *, corrections=None, changes=None):
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-transit-commission'").fetchone()
    if not buyer:
        raise ValueError("The TTC buyer is missing")
    ttc = buyer[0]
    additions, statuses, links, rescinded = [], [], [], []
    for ref, report, date, minutes, awards in decisions:
        held = conn.execute("""
            SELECT DISTINCT s.status, b.report_url
            FROM agency_solicitation s JOIN agency_bid b USING (buyer_id, native_ref)
            WHERE s.buyer_id=? AND s.native_ref=? AND s.source='ttc_board' AND b.source='ttc_board'
        """, (ttc, ref))
        linked = list(map(tuple, held))
        if linked not in ([(None, report)], [("awarded", report)]):
            raise ValueError(f"Missing or conflicting TTC procurement {ref}")
        # Older imports have only the minutes URL. Match every other claim,
        # including source and decision date, before filling any missing links.
        legacy = {(name, amount): row_id for row_id, name, amount in conn.execute("""
            SELECT id, supplier_name_raw, award_amount FROM agency_award
            WHERE buyer_id=? AND native_ref=? AND source='ttc_board' AND staff_report_url IS NULL
        """, (ttc, ref))}
        rows = [AgencyAward(
            ttc, ref, name, amount or None, award_date=date, report_url=minutes, source="ttc_board",
            staff_report_url=None if (name, amount or None) in legacy else report,
            lot=lot[0] if lot else None,
        ) for name, amount, *lot in awards]
        if changes and ref in changes:
            amendment = changes.pop(ref)
            if (amendment.buyer_id, amendment.native_ref, amendment.staff_report_url) != (ttc, ref, report):
                raise ValueError(f"Mismatched TTC amendment for {ref}")
            rows.append(amendment)
        obsolete = None
        if corrections and (report, date) in corrections:
            old, new, revised, later, vote = corrections.pop((report, date))
            obsolete, = [row for row in rows if (row.supplier_name_raw, row.award_amount) == old]
            rows.append(AgencyAward(ttc, ref, *new, award_date=later, report_url=vote,
                                    source="ttc_board", staff_report_url=revised))
            legacy.pop(old, None)
        # Validate the complete prior record, including any rescinded line,
        # against both decisions before retiring the obsolete authorization.
        missing = missing_rows(
            conn, "agency_award", rows, "buyer_id=? AND native_ref=?", (ttc, ref),
        )
        additions.extend(row for row in missing if row is not obsolete)
        if obsolete and obsolete not in missing:
            rescinded.append((ttc, ref, date, minutes, obsolete.supplier_name_raw, obsolete.award_amount))
        links.extend((report, row_id) for row_id in legacy.values())
        if linked[0][0] is None:
            statuses.append((ttc, ref))

    if changes:
        raise ValueError("Unmatched TTC amendment")
    if corrections:
        raise ValueError("Unmatched TTC correction")
    conn.executemany("""
        DELETE FROM agency_award WHERE buyer_id=? AND native_ref=? AND award_date=? AND report_url=?
        AND source='ttc_board' AND supplier_name_raw=? AND award_amount=?
    """, rescinded)
    for row in additions:
        db.upsert_row(conn, row, overwrite=False)
    conn.executemany("UPDATE agency_award SET staff_report_url=? WHERE id=? AND staff_report_url IS NULL", links)
    conn.executemany(
        "UPDATE agency_solicitation SET status='awarded' WHERE buyer_id=? AND native_ref=? AND status IS NULL",
        statuses,
    )
    return {"agency_award": len(additions)}

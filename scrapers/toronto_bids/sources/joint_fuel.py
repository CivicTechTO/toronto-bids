"""Replay the reviewed 2019 City/TTC joint fuel competition (#164, #382)."""

from pathlib import Path

from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf, Bid
from toronto_bids.sources.committee_awards import _pdftotext
from toronto_bids.sources.reviewed import missing_rows, verify_pdf
from toronto_bids.store import db

CITY_REPORT = "https://www.toronto.ca/legdocs/mmis/2019/gl/bgrd/backgroundfile-139305.pdf"
_TTC = ("https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/"
        "Board/2019/November_12/Reports/")
TTC_REPORT = (_TTC + "5_Supply_of_Diesel_Fuel.pdf?rev=2f3d66d2896b496d9ea5040f534f605c"
              "&hash=B137653EE6C37D6FAAC4A13DF8F6C655")
TTC_DECISION = (_TTC + "Decisions/5_Supply_of_Diesel_Fuel_Decision.pdf?rev=3df1dbe124fb45f88f66de5e526b3ac4"
                "&hash=7632DAF295D8D8F522FF4780AB5E6EC1")
REPORTS = {
    CITY_REPORT: ("city_bulk", "6e3f8619aa559b047cfa0becfd0dcee66e53494ed2a9a868d3fcd13c2589d175"),
    TTC_REPORT: ("ttc_archive_report", "544b9777ff458389e2bd09a80c08ed7c7af952ce59cee80d1f6e55d2bccdf9dc"),
    TTC_DECISION: ("ttc_archive_decision", "bc7baf14686c128eefd8dea582c6e834d6f29ea7749f4a5739f6d31b0a8c58aa"),
}
_DOC, _CALL = "6907190145", "6907-19-0145"
# City report p. 7 and TTC report p. 5 independently list all four initial proposals.
_WINNER = "Canada Clean Fuels Inc."
_BIDDERS = (_WINNER, "Mansfield of Canada, ULC", "Suncor Energy Products Partnership", "4Refuel Canada LP")


def _check_city_record(conn):
    # See docs/research/issue-164-bid-coverage.md for the seven-division reconciliation.
    if not conn.execute("""
        SELECT 1 FROM solicitation WHERE document_number=? AND source='odata'
        AND odata_id='315265ee-34e3-4fff-97de-cc4d1e41331d' AND division='Fleet Services'
        AND issue_date='2019-05-15' AND submission_deadline='2019-06-21'
    """, (_DOC,)).fetchone():
        raise ValueError("City fuel solicitation differs from the reviewed record")
    awards = conn.execute("""
        SELECT supplier_name_raw, award_date, award_amount_numeric FROM award
        WHERE document_number=? AND source='odata' ORDER BY award_amount_numeric
    """, (_DOC,))
    amounts = (16811.67, 28019, 131427.33, 219955.93, 452742.62, 1467774, 79200834.70)
    if list(map(tuple, awards)) != [(_WINNER, "2020-01-01", value) for value in amounts]:
        raise ValueError("City fuel award lines differ from the reviewed record")


def _new_reports(conn, root):
    for url, (kind, digest) in REPORTS.items():
        folder = "documents/city_bulk" if url == CITY_REPORT else "agencies/ttc_history/documents"
        path = root / folder / (digest + ".pdf")
        verify_pdf(path, digest)
        doc = _DOC if url == CITY_REPORT else None
        existing = conn.execute(
            "SELECT kind, sha256, document_number, reference, http_status "
            "FROM background_pdf WHERE url=?", (url,)
        ).fetchone()
        if existing:
            if tuple(existing) != (kind, digest, doc, None, None):
                raise ValueError(f"Conflicting fuel report in the archive at {url}")
            continue
        yield BackgroundPdf(url=url, kind=kind, sha256=digest, document_number=doc,
                            local_path=str(path), text=_pdftotext(path))


def import_joint_fuel(conn, data_dir):
    """Verify all sources before inserting missing rows. The caller owns the transaction."""
    _check_city_record(conn)
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-transit-commission'").fetchone()
    if not buyer:
        raise ValueError("The TTC buyer is missing")
    ttc = buyer[0]
    additions = list(_new_reports(conn, Path(data_dir)))
    # TTC's Nov 12 decision authorizes an initial five-year tax-inclusive ceiling.
    # The optional two years require a separate exercise of delegated authority.
    reviewed = {
        "bid": [Bid(name, document_number=_DOC, source="city_bulk") for name in _BIDDERS],
        "agency_solicitation": [AgencySolicitation(
            ttc, _CALL, title="Supply of Diesel Fuel", status="awarded",
            posted_date="2019-05-15", closing_date="2019-06-21", source="ttc_board",
        )],
        "agency_bid": [AgencyBid(ttc, _CALL, name, report_url=TTC_REPORT, result_stage="Board report",
                                 source="ttc_board") for name in _BIDDERS],
        "agency_award": [AgencyAward(
            ttc, _CALL, _WINNER, award_amount="$632,000,000", award_date="2019-11-12",
            report_url=TTC_DECISION, source="ttc_board",
        )],
    }
    counts = {}
    for table, rows in reviewed.items():
        # Refuse incompatible rows instead of silently overwriting or duplicating them.
        where, params = ("document_number=?", (_DOC,)) if table == "bid" else (
            "buyer_id=? AND native_ref=?", (ttc, _CALL)
        )
        missing = missing_rows(conn, table, rows, where, params)
        additions.extend(missing)
        counts[table] = len(missing)
    for row in additions:
        db.upsert_row(conn, row, overwrite=False)
    return counts

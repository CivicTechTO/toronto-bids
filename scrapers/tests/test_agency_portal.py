import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.linking.agency_portal import apply_reviewed_links, reviewed_links
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf, PortalListing
from toronto_bids.store import db


@pytest.mark.parametrize("number", ["0000248205", "0000208196", "0000296147", "0000269703", "879565045"])
def test_parking_notices_preserve_both_project_numbers_and_source_dates(conn, number):
    buyer = seed_buyers(conn)["toronto-parking-authority"]
    link, = (pair for pair in reviewed_links("tpa_board") if pair["portal_url"].endswith("/" + number))
    board = link["native_ref"]
    notice = link["portal_url"]
    title = "Safety Management System Consulting Services" if number == "0000269703" else link["title"]
    posted = "2023-05-23" if number == "0000248205" else link["posted_date"]
    for row in (
        PortalListing(buyer, notice, link["portal_ref"], link["portal_title"], posted_date=link["portal_posted_date"],
                      closing_date=link["closing_date"], source="merx"),
        AgencySolicitation(buyer, board, title, posted_date=posted, closing_date=link["closing_date"],
                           source="tpa_board"),
        BackgroundPdf(link["report_url"], kind="agency_board", sha256=link["sha256"]),
        AgencyAward(buyer, board, "Winner", source="tpa_board", report_url=link["report_url"]),
    ):
        db.upsert_row(conn, row, overwrite=False)

    for table, field, value in [
        ("portal_listing", "posted_date", "2023-05-23"),
        ("agency_solicitation", "posted_date", "2023-05-24"),
        ("agency_solicitation", "closing_date", "2024-06-15"),
        ("portal_listing", "title", "Different project"),
        ("background_pdf", "sha256", "replacement"),
    ]:
        original = conn.execute(f"SELECT {field} FROM {table}").fetchone()[0]
        conn.execute(f"UPDATE {table} SET {field}=?", (value,))
        assert apply_reviewed_links(conn, buyer, "tpa_board") == 0
        conn.execute(f"UPDATE {table} SET {field}=?", (original,))
    db.upsert_row(conn, PortalListing(buyer, "https://example.org/another", link["portal_ref"],
                                     "Possible repost", source="merx"), overwrite=False)
    assert apply_reviewed_links(conn, buyer, "tpa_board") == 0
    conn.execute("DELETE FROM portal_listing WHERE portal_url='https://example.org/another'")
    assert apply_reviewed_links(conn, buyer, "tpa_board") == 1
    assert apply_reviewed_links(conn, buyer, "tpa_board") == 0
    assert tuple(conn.execute("SELECT native_ref,posted_date,portal_url FROM agency_solicitation").fetchone()) == (
        board, posted, notice)
    assert tuple(conn.execute("SELECT native_ref,posted_date FROM portal_listing").fetchone()) == (
        link["portal_ref"], link["portal_posted_date"])


@pytest.mark.parametrize("number,alias", [("0000248205", "FM 2023-04"), ("0000208196", "5000-255")])
def test_another_parking_notice_printing_the_board_reference_requires_review(conn, number, alias):
    buyer = seed_buyers(conn)["toronto-parking-authority"]
    link, = (pair for pair in reviewed_links("tpa_board") if pair["portal_url"].endswith("/" + number))
    for row in (
        PortalListing(buyer, link["portal_url"], link["portal_ref"], link["portal_title"],
                      posted_date=link["portal_posted_date"], closing_date=link["closing_date"], source="merx"),
        PortalListing(buyer, "https://example.org/competing", alias, source="merx"),
        AgencySolicitation(buyer, link["native_ref"], link["title"], posted_date=link["posted_date"],
                           closing_date=link["closing_date"], source="tpa_board"),
        BackgroundPdf(link["report_url"], kind="agency_board", sha256=link["sha256"]),
        AgencyBid(buyer, link["native_ref"], "Firm", source="tpa_board", report_url=link["report_url"]),
    ):
        db.upsert_row(conn, row, overwrite=False)
    assert apply_reviewed_links(conn, buyer, "tpa_board") == 0


@pytest.mark.parametrize("closing,receipt,linked", [
    (None, "missing", 1), ("2023-06-14", "exact", 1), ("2023-06-14", "missing", 0),
    ("2023-06-14", "changed", 0), ("2023-06-15", "exact", 0),
])
def test_parking_roster_closing_date_requires_the_matching_request(conn, closing, receipt, linked):
    buyer = seed_buyers(conn)["toronto-parking-authority"]
    link, = (v for v in reviewed_links("tpa_board") if v["native_ref"] == "PS2023-03")
    for item in (
        PortalListing(buyer, link["portal_url"], "PS2023-03", link["portal_title"],
                      closing_date="2023-06-14", source="merx"),
        AgencySolicitation(buyer, "PS2023-03", "Parking Access Revenue Control Systems - Vendor of Record",
                           closing_date=closing, source="tpa_board"),
        BackgroundPdf(link["report_url"], kind="agency_board", sha256=link["sha256"]),
        AgencyBid(buyer, "PS2023-03", "Firm", source="tpa_board", report_url=link["report_url"]),
    ):
        db.upsert_row(conn, item, overwrite=False)
    if receipt != "missing":
        sha = "4f253ea8895c8097fa3c08acdeaff67894b1e2b452a3a715cdd0baf721e4d4ab"
        url = "https://www.toronto.ca/legdocs/mmis/2023/pa/bgrd/backgroundfile-238121.pdf"
        db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=sha if receipt == "exact" else "changed"),
                      overwrite=False)
    assert apply_reviewed_links(conn, buyer, "tpa_board") == linked
    assert conn.execute("SELECT closing_date FROM agency_solicitation").fetchone()[0] == closing

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.linking.agency_portal import apply_reviewed_links, reviewed_links
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf, PortalListing
from toronto_bids.store import db


_PORTAL = "https://explace.bonfirehub.ca/opportunities/63685"
_REPORT = "https://www.toronto.ca/legdocs/mmis/2023/ep/bgrd/backgroundfile-236830.pdf"
_TITLE = "Industry Building Roof Replacement and Mid-Arch Snow Shed Structure Upgrades"
_REF = "EP102-2023"


@pytest.fixture
def buyer(conn):
    buyer_id = seed_buyers(conn)["exhibition-place"]
    for row in (
        PortalListing(buyer_id, _PORTAL, "RFT " + _REF, _TITLE,
                      closing_date="2023-03-22T16:00:00+00:00", source="bonfire"),
        AgencySolicitation(buyer_id, _REF, _TITLE, closing_date="2023-03-22", source="ep_board"),
        BackgroundPdf(_REPORT, kind="agency_board",
                      sha256="ab67c30d7b5d402942888f4f4197f1d89fadda3f527150d28b3467a156a17d41"),
        AgencyAward(buyer_id, _REF, "Firm", source="ep_board",
                    report_url="https://example.org/minutes", staff_report_url=_REPORT),
    ):
        db.upsert_row(conn, row, overwrite=False)
    conn.commit()
    return buyer_id


def test_reviewed_link_uses_the_staff_report_and_preserves_raw_references(conn, buyer):
    assert apply_reviewed_links(conn, buyer, "ep_board") == 1
    assert apply_reviewed_links(conn, buyer, "ep_board") == 0
    assert tuple(conn.execute(
        "SELECT s.native_ref, p.native_ref, s.portal_url FROM agency_solicitation s "
        "JOIN portal_listing p USING(buyer_id, portal_url)"
    ).fetchone()) == (_REF, "RFT " + _REF, _PORTAL)
    conn.rollback()
    assert conn.execute("SELECT portal_url FROM agency_solicitation").fetchone()[0] is None


def test_bid_report_alone_can_confirm_a_competition_without_an_award(conn, buyer):
    conn.execute("DELETE FROM agency_award")
    db.upsert_row(conn, AgencyBid(buyer, _REF, "Bidder", report_url=_REPORT, source="ep_board"), overwrite=False)
    assert apply_reviewed_links(conn, buyer, "ep_board") == 1
    assert not conn.execute("SELECT * FROM agency_award").fetchone()


@pytest.mark.parametrize("change", [None, "terminated_only", "wrong_date", "repost"])
def test_albion_hills_uses_only_the_october_reissue(conn, change):
    buyer = seed_buyers(conn)["trca"]
    ref = "10039863"
    link, = (r for r in reviewed_links("trca_board") if r["native_ref"] == ref)
    for record in (
        PortalListing(buyer, link["other_notice_url"], ref, link["portal_title"].upper(),
                      posted_date="2023-08-28T14:00:00+00:00", closing_date="2023-09-22T16:00:00+00:00",
                      status="Terminated", source="bids_tenders"),
        AgencySolicitation(buyer, ref, "Albion Hills Conservation Park Electrical Upgrades, Phase I",
                           posted_date="2023-10-24", closing_date="2023-11-13", source="trca_board"),
        BackgroundPdf(link["report_url"], kind="agency_board", sha256=link["sha256"]),
        AgencyBid(buyer, ref, "Bidder", report_url=link["report_url"], source="trca_board"),
    ):
        db.upsert_row(conn, record, overwrite=False)
    if change != "terminated_only":
        db.upsert_row(conn, PortalListing(
            buyer, link["portal_url"], ref, link["portal_title"], posted_date="2023-10-24T16:00:00+00:00",
            closing_date="2023-09-22T16:00:00+00:00" if change == "wrong_date" else "2023-11-13T17:00:00+00:00",
            status="Awarded", source="bids_tenders",
        ), overwrite=False)
    if change == "repost":
        db.upsert_row(conn, PortalListing(buyer, "https://example.org/third", ref, link["portal_title"],
                                          source="bids_tenders"), overwrite=False)
    apply_reviewed_links(conn, buyer, "trca_board")
    actual, = conn.execute("SELECT portal_url FROM agency_solicitation").fetchone()
    assert actual == (None if change else link["portal_url"])


@pytest.mark.parametrize("source", ["ep_board", "manual"])
def test_existing_claim_to_a_notice_blocks_a_second_automatic_link(conn, buyer, source):
    db.upsert_row(conn, AgencySolicitation(buyer, "OTHER", "Other project", portal_url=_PORTAL, source=source),
                  overwrite=False)
    assert apply_reviewed_links(conn, buyer, "ep_board") == 0
    assert list(map(tuple, conn.execute(
        "SELECT native_ref,portal_url FROM agency_solicitation WHERE portal_url IS NOT NULL"
    ))) == [("OTHER", _PORTAL)]


def test_police_minutes_slice_requires_its_original_public_meeting_package(conn):
    buyer = seed_buyers(conn)["toronto-police-service"]
    notice = next(d for d in reviewed_links("tpsb_board") if d["native_ref"] == "#1398675-20")
    parent = notice["report_url"].split("#")[0]
    for row in (
        PortalListing(buyer, notice["portal_url"], notice["portal_ref"], notice["portal_title"],
                      closing_date=notice["portal_closing_date"], source="merx"),
        AgencySolicitation(buyer, notice["native_ref"], notice["title"], source="tpsb_board"),
        BackgroundPdf(notice["report_url"], kind="agency_board", sha256=notice["sha256"]),
        AgencyAward(buyer, notice["native_ref"], "Firm", source="tpsb_board", report_url=notice["report_url"]),
    ):
        db.upsert_row(conn, row, overwrite=False)
    assert apply_reviewed_links(conn, buyer, "tpsb_board") == 0
    db.upsert_row(conn, BackgroundPdf(parent, kind="agency_board", sha256="pending"), overwrite=False)
    assert apply_reviewed_links(conn, buyer, "tpsb_board") == 0
    conn.execute("UPDATE background_pdf SET sha256=?,http_status=404 WHERE url=?", (notice["parent_sha256"], parent))
    assert apply_reviewed_links(conn, buyer, "tpsb_board") == 0
    conn.execute("UPDATE background_pdf SET http_status=NULL WHERE url=?", (parent,))
    assert apply_reviewed_links(conn, buyer, "tpsb_board") == 1


def test_reposted_competition_with_different_rfx_prefix_blocks_new_links_only(conn, buyer):
    url = "https://example.org/reposted"
    db.upsert_row(conn, PortalListing(buyer, url, "EP102-2023", source="bonfire"), overwrite=False)
    assert apply_reviewed_links(conn, buyer, "ep_board") == 0
    assert conn.execute("SELECT portal_url FROM agency_solicitation").fetchone()[0] is None
    conn.execute("DELETE FROM portal_listing WHERE portal_url=?", (url,))
    assert apply_reviewed_links(conn, buyer, "ep_board") == 1
    db.upsert_row(conn, PortalListing(buyer, url, "ep102-2023", source="bonfire"), overwrite=False)
    assert apply_reviewed_links(conn, buyer, "ep_board") == 0
    assert conn.execute("SELECT portal_url FROM agency_solicitation").fetchone()[0] == _PORTAL


@pytest.mark.parametrize("notice,duplicate", [
    ("RFP #2023-01", "RFP 2023-01"),
    ("EXP 2025-09", "EXP2025-09"),
    ("EXP2026-02", "RFP EXP 2026 – 02"),
    ("EP 109-2026", "EP109-2026"),
])
def test_exhibition_place_reposts_block_matching_without_rewriting_the_notice(conn, notice, duplicate):
    buyer = seed_buyers(conn)["exhibition-place"]
    record = next(r for r in reviewed_links("ep_board") if r["portal_ref"] == notice)
    for row in (
        PortalListing(buyer, record["portal_url"], notice, record["portal_title"],
                      closing_date=record["portal_closing_date"], source="bonfire"),
        AgencySolicitation(buyer, record["native_ref"], record["title"],
                           closing_date=record["closing_date"], source="ep_board"),
        AgencyBid(buyer, record["native_ref"], "Firm", report_url=record["report_url"], source="ep_board"),
        BackgroundPdf(record["report_url"], kind="agency_board", sha256=record["sha256"]),
        PortalListing(buyer, "https://example.org/repost", duplicate, source="bonfire"),
    ):
        db.upsert_row(conn, row, overwrite=False)
    assert apply_reviewed_links(conn, buyer, "ep_board") == 0
    conn.execute("DELETE FROM portal_listing WHERE portal_url='https://example.org/repost'")
    assert apply_reviewed_links(conn, buyer, "ep_board") == 1
    assert conn.execute("SELECT native_ref FROM portal_listing").fetchone()[0] == notice


@pytest.mark.parametrize("change", [
    "UPDATE portal_listing SET native_ref='EP102-2023'",
    "UPDATE portal_listing SET title='Another contract'",
    "UPDATE portal_listing SET source='merx'",
    "UPDATE portal_listing SET buyer_label='Another buyer'",
    "UPDATE portal_listing SET closing_date='2023-03-22T18:00:00+00:00'",
    "UPDATE portal_listing SET portal_url='https://example.org/reissue'",
    "UPDATE portal_listing SET buyer_id=(SELECT id FROM buyer WHERE slug='trca')",
    "UPDATE agency_solicitation SET title='Another phase'",
    "UPDATE agency_solicitation SET closing_date=NULL",
    "UPDATE agency_solicitation SET source='other'",
    "UPDATE agency_solicitation SET portal_url='https://example.org/existing-link'",
    "UPDATE background_pdf SET sha256='replacement'",
    "UPDATE background_pdf SET http_status=404",
    "UPDATE agency_award SET staff_report_url='https://example.org/different.pdf'",
    "UPDATE agency_award SET native_ref='OTHER'",
    "DELETE FROM agency_award",
    "INSERT INTO portal_listing(buyer_id, native_ref, portal_url) "
    "SELECT buyer_id, native_ref, 'https://example.org/second' FROM portal_listing",
])
def test_number_alone_never_overrides_missing_or_conflicting_evidence(conn, buyer, change):
    conn.execute(change)
    before = conn.total_changes
    assert apply_reviewed_links(conn, buyer, "ep_board") == 0
    assert conn.total_changes == before


def test_reused_zoo_number_needs_the_right_project_and_both_reviewed_urls(conn):
    zoo = seed_buyers(conn)["toronto-zoo"]
    pair = [d for d in reviewed_links("zoo_board") if d["portal_ref"] == "RFT-56"]
    assert {d["native_ref"] for d in pair} == {"RFT 56", "RFT-56"}
    for d in pair:
        ref = d["native_ref"]
        for record in (
            PortalListing(zoo, d["portal_url"], d["portal_ref"], d["portal_title"],
                          closing_date=d["portal_closing_date"], source="bids_tenders"),
            BackgroundPdf(d["report_url"], kind="agency_board", sha256=d["sha256"]),
            AgencySolicitation(zoo, ref, d["title"], source="zoo_board"),
            AgencyAward(zoo, ref, "Contractor", report_url=d["report_url"], source="zoo_board"),
        ):
            db.upsert_row(conn, record, overwrite=False)
    db.upsert_row(conn, PortalListing(zoo, "https://example.org/third", "RFT-56"), overwrite=False)
    assert apply_reviewed_links(conn, zoo, "zoo_board") == 0
    conn.execute("DELETE FROM portal_listing WHERE portal_url='https://example.org/third'")
    assert apply_reviewed_links(conn, zoo, "zoo_board") == 2
    titles = dict(conn.execute(
        "SELECT s.native_ref, p.title FROM agency_solicitation s JOIN portal_listing p USING(buyer_id, portal_url)"
    ))
    assert "ROOF REPLACEMENT" in titles["RFT-56"]
    assert "PARKING LOT 2" in titles["RFT 56"]


@pytest.mark.parametrize("older_heading", [True, False])
def test_north_york_architect_original_requires_its_own_verified_evidence(conn, older_heading):
    buyer = seed_buyers(conn)["toronto-public-library"]
    ref = "TPL 061-2014"
    link, = (item for item in reviewed_links("tpl_board") if item["native_ref"] == ref)
    original = "https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/14-53.pdf"
    title = "Architectural services for the North York Central Library capital project"
    for row in (
        PortalListing(buyer, link["portal_url"], ref, link["portal_title"],
                      closing_date=link["portal_closing_date"], source="bonfire"),
        AgencySolicitation(buyer, ref, link["title"] if older_heading else title, source="tpl_board"),
        BackgroundPdf(original, kind="agency_board", sha256="changed"),
        BackgroundPdf(link["report_url"], kind="agency_board", sha256=link["sha256"]),
        AgencyAward(buyer, ref, "Diamond and Schmitt Architects Inc.", source="tpl_board",
                    report_url="https://example.org/minutes", staff_report_url=original),
    ):
        db.upsert_row(conn, row, overwrite=False)
    assert apply_reviewed_links(conn, buyer, "tpl_board") == 0
    conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?",
                 ("aa834c45fcb132f26c4c1ee75ac4d12fadf4d619f2ab8509ee8ba7bab504cd63", original))
    assert apply_reviewed_links(conn, buyer, "tpl_board") == 1
    assert conn.execute("SELECT portal_url FROM agency_solicitation").fetchone()[0] == link["portal_url"]
    assert apply_reviewed_links(conn, buyer, "tpl_board") == 0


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


@pytest.mark.parametrize("notice,ref,day", [
    ("28523", "TPL 134-2019", "2020-01-23"),
    ("50996", "154-22-TPL-RFT", "2022-04-08"),
    ("105300", "126-26-TPL-RFP", "2026-06-19"),
    ("31709", "TPL 005-2020", None),
])
def test_library_notices_need_verified_stage_title_and_closing_timestamp(conn, notice, ref, day):
    buyer = seed_buyers(conn)["toronto-public-library"]
    url = "https://torontopubliclibrary.bonfirehub.ca/opportunities/" + notice
    link, = [r for r in reviewed_links("tpl_board") if r["portal_url"] == url]
    assert link["portal_ref"] == ref and link["board_date"] == day
    key = link["native_ref"]
    assert key == ("TPL RFP 005-2020" if day is None else link["report_url"])
    for row in (
        PortalListing(buyer, url, ref, link["portal_title"], closing_date=link["portal_closing_date"], source="bonfire"),
        AgencySolicitation(buyer, key, link["title"], closing_date=day, source="tpl_board"),
        AgencyAward(buyer, key, "Recipient", report_url=link["report_url"], source="tpl_board"),
        BackgroundPdf(link["report_url"], kind="agency_board", sha256=link["sha256"]),
    ):
        db.upsert_row(conn, row, overwrite=False)
    # Another listing with the Board's reference or the same subject and
    # deadline makes an otherwise exact match unsafe.
    duplicate_ref = key if day is None else "another RFSQ"
    conn.execute("SAVEPOINT duplicate")
    db.upsert_row(conn, PortalListing(buyer, url + "-other", duplicate_ref, link["portal_title"],
                                      closing_date=link["portal_closing_date"], source="bonfire"), overwrite=False)
    assert apply_reviewed_links(conn, buyer, "tpl_board") == 0
    conn.execute("ROLLBACK TO duplicate")
    conn.execute("RELEASE duplicate")
    for statement in (
        "UPDATE portal_listing SET title='different stage'",
        "UPDATE portal_listing SET closing_date=substr(closing_date,1,10)",
        "UPDATE agency_solicitation SET title='other subject'",
        "UPDATE background_pdf SET sha256='new'",
    ):
        conn.execute("SAVEPOINT mismatch")
        conn.execute(statement)
        assert apply_reviewed_links(conn, buyer, "tpl_board") == 0
        conn.execute("ROLLBACK TO mismatch")
        conn.execute("RELEASE mismatch")
    assert apply_reviewed_links(conn, buyer, "tpl_board") == 1
    assert apply_reviewed_links(conn, buyer, "tpl_board") == 0
    assert tuple(conn.execute("SELECT native_ref, portal_url, closing_date FROM agency_solicitation").fetchone()) == (
        key, url, day,
    )


@pytest.mark.parametrize("change", [
    None, "first_missing", "first_closing", "first_reused", "first_title", "final_title",
    "third_notice", "earlier_only", "late_close", "staff_hash",
])
def test_ttc_card_processing_links_only_the_reviewed_final_window(conn, change):
    buyer = seed_buyers(conn)["toronto-transit-commission"]
    link, = [l for l in reviewed_links("ttc_board") if l.get("title_ref") == "P04PN14917"]
    ref = link["native_ref"]
    assert ref == link["report_url"]
    def row(record):
        db.upsert_row(conn, record, overwrite=False)

    start, end = link["other_notice_url"], link["portal_url"]
    title = "P04PN14917 - PAYMENT CARD PROCESSING"
    if change != "first_missing":
        row(PortalListing(buyer, start, title="Different" if change == "first_title" else title,
                          posted_date="2015-02-11", closing_date="2015-03-04" if change == "first_closing"
                          else "2015-03-05", source="merx"))
    if change == "first_reused":
        row(AgencySolicitation(buyer, "Other", "Another call", portal_url=start, source="ttc_board"))
    if change == "third_notice":
        row(PortalListing(buyer, start + "0", title="P04-PN-14917", source="merx"))
    if change != "earlier_only":
        row(PortalListing(buyer, end, title="Different" if change == "final_title" else title,
                          posted_date="2015-03-26", closing_date="2015-04-07", source="merx"))
    row(AgencySolicitation(buyer, ref, "Payment Card Processing", "awarded", "2015-02-11",
                           "2015-04-08" if change == "late_close" else "2015-04-07", source="ttc_board"))
    row(BackgroundPdf(ref, kind="ttc_archive_report", sha256="bad" if change == "staff_hash" else link["sha256"]))
    row(AgencyBid(buyer, ref, "Moneris Solutions Inc.", report_url=ref, source="ttc_board"))
    assert apply_reviewed_links(conn, buyer, "ttc_board") == int(change is None)
    assert apply_reviewed_links(conn, buyer, "ttc_board") == 0
    record = conn.execute("SELECT portal_url,posted_date FROM agency_solicitation WHERE native_ref=?", (ref,)).fetchone()
    assert tuple(record) == (end if change is None else None, "2015-02-11")


@pytest.mark.parametrize("change", [None, "same_project", "wrong_project", "board_date", "different_close"])
def test_leslie_track_notice_requires_both_codes_without_moving_portal_dates(conn, change):
    buyer = seed_buyers(conn)["toronto-transit-commission"]
    link, = [l for l in reviewed_links("ttc_board") if l["native_ref"] == "ABYS1-1"]
    title = "ABYS1-1 - T14PM12867 - ASHBRIDGES BAY MAINTENANCE AND STORAGE FACILITY – LESLIE STREET CONNECTION TR"
    if change == "same_project":
        db.upsert_row(conn, PortalListing(buyer, "other", title="ABYS1–1 T14PM12868", source="merx"), overwrite=False)
    for row in (
        PortalListing(buyer, link["portal_url"], source="merx", posted_date="2012-12-17",
                      title=title.replace("ABYS1-1", "WM1-1") if change == "wrong_project" else title,
                      closing_date="2013-02-06" if change == "different_close" else "2013-02-05"),
        BackgroundPdf(link["report_url"], kind="ttc_board", sha256=link["sha256"]),
        AgencySolicitation(buyer, "ABYS1-1", link["title"], source="ttc_board",
                           posted_date="2012-12-24" if change == "board_date" else None),
        AgencyBid(buyer, "ABYS1-1", "Pomerleau", report_url=link["report_url"], source="ttc_board"),
    ):
        db.upsert_row(conn, row, overwrite=False)
    assert apply_reviewed_links(conn, buyer, "ttc_board") == int(change is None)
    assert apply_reviewed_links(conn, buyer, "ttc_board") == 0
    entry, = conn.execute("SELECT * FROM agency_solicitation").fetchall()
    assert entry["portal_url"] == (link["portal_url"] if change is None else None)
    assert entry["posted_date"] == ("2012-12-24" if change == "board_date" else None)
    assert entry["closing_date"] is None


@pytest.mark.parametrize("style", ["ABYS 1-1", "ABYS1 1", "ABYS-1-1", "ABYS1–1"])
def test_leslie_repost_blocks_a_new_link_even_with_a_different_purchasing_code(conn, style):
    buyer, _ = _ttc_windows(conn, "T14PM12867")
    db.upsert_row(conn, PortalListing(buyer, "other", title=style + " - T14PM12868", source="merx"),
                  overwrite=False)
    assert apply_reviewed_links(conn, buyer, "ttc_board") == 0
    assert conn.execute("SELECT portal_url FROM agency_solicitation").fetchone()[0] is None


def _ttc_windows(conn, code):
    buyer = seed_buyers(conn)["toronto-transit-commission"]
    link, = [l for l in reviewed_links("ttc_board") if l.get("title_ref") == code]
    ref, report = link["native_ref"], link["report_url"]
    for row in (
        PortalListing(buyer, link["portal_url"], title=link["portal_title"], source="merx",
                      posted_date=link["portal_posted_date"], closing_date=link["closing_date"]),
        AgencySolicitation(buyer, ref, link["title"], posted_date=link["posted_date"],
                           closing_date=link["board_date"], source="ttc_board"),
        BackgroundPdf(report, kind=link.get("kind", "ttc_board"), sha256=link["sha256"]),
        AgencyBid(buyer, ref, "Bidder", report_url=report, source="ttc_board"),
    ):
        db.upsert_row(conn, row, overwrite=False)
    if code == "P04PN14917":
        db.upsert_row(conn, PortalListing(
            buyer, link["other_notice_url"], title=link["portal_title"], source="merx",
            posted_date="2015-02-11", closing_date="2015-03-05",
        ), overwrite=False)
    return buyer, link


@pytest.mark.parametrize(("code", "change"), [
    ("P04PN14917", "first"), ("P04PN14917", "missing"), ("P04PN14917", "reassigned"),
    ("P04PN14917", "final"), ("T14PM12867", "final"), ("T14PM12867", "report"),
    ("T14PM12867", "repost"),
])
def test_changed_ttc_notice_is_flagged_without_replacing_the_held_link(conn, code, change):
    buyer, link = _ttc_windows(conn, code)
    assert apply_reviewed_links(conn, buyer, "ttc_board") == 1
    ref = link["native_ref"]
    before = tuple(conn.execute("SELECT * FROM agency_solicitation WHERE native_ref=?", (ref,)).fetchone())
    if change == "missing":
        conn.execute("DELETE FROM portal_listing WHERE portal_url=?", (link["other_notice_url"],))
    elif change == "reassigned":
        db.upsert_row(conn, AgencySolicitation(buyer, "other", portal_url=link["other_notice_url"],
                                              source="ttc_board"), overwrite=False)
    elif change == "report":
        conn.execute("UPDATE background_pdf SET sha256='changed'")
    elif change == "repost":
        db.upsert_row(conn, PortalListing(buyer, "new", title="ABYS 1-1 track", source="merx"),
                      overwrite=False)
    else:
        url = link["other_notice_url"] if change == "first" else link["portal_url"]
        conn.execute("UPDATE portal_listing SET closing_date='2026-12-31' WHERE portal_url=?", (url,))
    with pytest.raises(ValueError, match="TTC notice"):
        apply_reviewed_links(conn, buyer, "ttc_board")
    assert before == tuple(conn.execute("SELECT * FROM agency_solicitation WHERE native_ref=?", (ref,)).fetchone())

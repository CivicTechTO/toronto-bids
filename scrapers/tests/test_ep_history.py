"""Historical Exhibition Place approvals and original calls are distinct from later reissues."""

import hashlib
import json
import sqlite3

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, Award, BackgroundPdf, Bid, PortalListing
from toronto_bids.sources import ep_history
from toronto_bids.store import db


@pytest.fixture
def archive(conn, tmp_path, monkeypatch):
    seed_buyers(conn)
    folder = tmp_path / "agencies/ep"
    folder.mkdir(parents=True)
    for doc, (url, _) in ep_history.REPORTS.items():
        pdf = b"%PDF-" + url.encode()
        digest = hashlib.sha256(pdf).hexdigest()
        (folder / (digest + ".pdf")).write_bytes(pdf)
        monkeypatch.setitem(ep_history.REPORTS, doc, (url, digest))
    return tmp_path


def test_decision_histories_preserve_published_recipients_without_later_terms(conn, archive):
    ep_history.import_history(conn, archive)
    rows = list(conn.execute("""
        SELECT a.*, s.title, s.posted_date, s.closing_date, s.portal_url
        FROM agency_award a JOIN agency_solicitation s USING (buyer_id, native_ref)
        WHERE a.source='ep_history' AND s.source=a.source
    """))
    by_name = {r["supplier_name_raw"]: r for r in rows}
    kleenway, impact = by_name["Kleenway"], by_name["Impact Cleaning Services"]
    prior = "https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-131329.pdf#page=2"
    assert kleenway["native_ref"] == impact["native_ref"] == prior
    assert kleenway["award_date"] == impact["award_date"] == "2015-04-24"
    assert by_name["Corflex Partitions Inc."]["award_date"] == "2015-04-24"
    assert by_name["CEE"]["award_date"] == "2013-10-25"
    assert by_name["Troy Life and Fire Safety Ltd"]["award_date"] == "2017-07-27"
    assert by_name["Hardware Agencies"]["native_ref"] != by_name["Troy Life and Fire Safety Ltd"]["native_ref"]
    assert by_name["Rona Inc."]["award_date"] == "2015-10-23"
    assert by_name["Battista"]["award_date"] is None
    for row in rows:
        if row["supplier_name_raw"] not in (
            "NORR Limited", "Troy Life and Fire Safety Ltd", "Bird Mechanical Ltd.", "Aquafor Beech Ltd.",
            "METSCO Energy Solutions Inc.", "Triumph Aluminum and Sheet Metal Inc.", "Brown Daniels Associates Ltd.",
            "Tennant Sales & Service Company Canada", "Stingray Architects Inc.",
        ):
            assert row["award_amount"] is row["award_amount_numeric"] is None
        assert row["portal_url"] is None
        assert not row["value_confidential"]
    bids = list(conn.execute("SELECT * FROM agency_bid WHERE native_ref=?", (prior,)))
    assert len(bids) == 12
    assert {b["bidder_name_raw"] for b in bids} == {
        "Kleenway Services Inc.", "Impact Cleaning Services Ltd.", "Eco Living Cleaners Inc.",
    }
    assert all("Item-19-Housekeeping.pdf#page=2" in b["report_url"] for b in bids)


def test_bandshell_only_proposal_is_the_selected_tenant_without_supplier_spending(conn, archive):
    ep_history.import_history(conn, archive)
    bid, = conn.execute("SELECT * FROM agency_bid WHERE native_ref LIKE '%backgroundfile-259485.pdf#page=3'")
    ref = "https://www.toronto.ca/legdocs/mmis/2025/ep/bgrd/backgroundfile-259485.pdf#page=3"
    assert bid["native_ref"] == bid["report_url"] == ref
    assert bid["bidder_name_raw"] == "1475530 Ontario Inc."
    assert bid["bid_price"] is bid["bid_price_numeric"] is None
    assert "2002" in bid["result_stage"] and "restaurant" in bid["result_stage"]
    award, = conn.execute("SELECT * FROM agency_award WHERE native_ref=?", (ref,))
    assert award["supplier_name_raw"] == bid["bidder_name_raw"]
    assert award["award_date"] == "2003-04-25"
    assert award["award_amount"] is award["award_amount_numeric"] is None


def test_consultants_only_have_bids_for_verified_competitions(conn, archive):
    ep_history.import_history(conn, archive)
    scopes = {name: (date, title) for name, date, title in conn.execute("""
        SELECT a.supplier_name_raw, a.award_date, s.title
        FROM agency_award a JOIN agency_solicitation s USING (buyer_id, native_ref)
        WHERE a.source='ep_history' AND s.portal_url IS NULL
    """)}
    assert scopes["HLT Advisory Inc"] == (None, "Economic impact study of 2023 events")
    assert scopes["fsSTRATEGY"] == ("2012-05-25", "Consulting for the food and beverage services RFP")
    assert scopes["NORR Limited"] == ("2018-01-30", "Pedestrian connection site plan application")
    assert scopes["Odgers Berndston"] == (None, "CEO recruitment assistance")
    assert scopes["WSP Canada Inc."] == ("2015-04-24", "Grounds-wide parking study funded by MLSE")
    assert scopes["WSP"] == (None, "Traffic management plan for TFC matches at BMO Field")
    assert list(conn.execute("""
        SELECT * FROM agency_bid WHERE bidder_name_raw IN (
            'HLT Advisory Inc','fsSTRATEGY','NORR Limited','Odgers Berndston','WSP'
        )
    """)) == []


@pytest.fixture
def originals(conn, archive):
    buyer = seed_buyers(conn)["exhibition-place"]
    for number, ref, title, closed in [
        ("82793", "EP109-2024", "Renovations to Security Office", "2024-08-14"),
        ("102694", "EP103-2026", "Parking Lot CP853 Rehabilitation", "2026-03-10"),
    ]:
        url = "https://explace.bonfirehub.ca/opportunities/" + number
        db.upsert_row(conn, PortalListing(buyer, url, ref, title, "Cancelled", closing_date=closed + "T16:00:00+00:00",
                                         source="bonfire", result_notice="no_public_award"), overwrite=False)
    return archive


def test_only_verified_original_notices_identify_the_two_unsuccessful_tenders(conn, originals):
    notices = list(conn.execute("SELECT * FROM portal_listing"))
    assert ep_history.import_history(conn, originals) == dict(agency_solicitation=65, agency_bid=300, agency_award=51)
    cancelled = list(conn.execute("""
        SELECT s.native_ref, s.posted_date, s.closing_date
        FROM agency_solicitation s JOIN portal_listing p USING (buyer_id, portal_url, native_ref)
        LEFT JOIN agency_bid b ON b.buyer_id=s.buyer_id AND b.native_ref=s.native_ref
        LEFT JOIN agency_award a ON a.buyer_id=s.buyer_id AND a.native_ref=s.native_ref
        WHERE s.source='ep_history' AND s.status='cancelled' AND a.id IS NULL AND b.id IS NULL
        ORDER BY s.closing_date
    """))
    assert list(map(tuple, cancelled)) == [
        ("EP109-2024", "2024-07-25", "2024-08-14"),
        ("EP103-2026", "2026-02-12", "2026-03-10"),
    ]
    assert list(conn.execute("SELECT * FROM portal_listing")) == notices
    before = conn.total_changes
    assert ep_history.import_history(conn, originals) == dict(agency_solicitation=0, agency_bid=0, agency_award=0)
    assert conn.total_changes == before


@pytest.mark.parametrize("change", [
    "missing_pdf", "wrong_pdf", "prior_item", "prior_link", "receipt", "new_status", "other_buyer_document",
    "bid", "altered_price", "other_key", "same_study", "unrelated_reference", "old_notice_link", "cancelled_award",
])
def test_changed_evidence_or_conflicting_observations_stop_the_whole_import(conn, originals, change):
    buyer = seed_buyers(conn)["exhibition-place"]
    url, digest = ep_history.REPORTS[248231]
    ref = url + "#page=2"
    if change == "missing_pdf":
        _, other = ep_history.REPORTS[249268]
        (originals / "agencies/ep" / (other + ".pdf")).unlink()
    elif change == "wrong_pdf":
        (originals / "agencies/ep" / (digest + ".pdf")).write_bytes(b"different")
    else:
        conflicts = {
            "prior_item": AgencyAward(buyer, "2017.EP5.18", "Hardware Agencies", source="ep_board"),
            "prior_link": AgencyAward(buyer, "OLD", "R. Galati Contracting Ltd.", source="ep_board",
                                      report_url="https://secure.toronto.ca/council/agenda-item.do?item=2018.EP15.19"),
            "receipt": BackgroundPdf(url, kind="agency_board", sha256="different"),
            "new_status": BackgroundPdf(url, kind="agency_board", sha256=digest),
            "other_buyer_document": BackgroundPdf(url, kind="agency_board", sha256=digest, reference="2024.ZB1"),
            "bid": AgencyBid(buyer, ref, "HLT Advisory Inc", source="ep_board"),
            "altered_price": AgencyAward(buyer, ref, "HLT Advisory Inc", "$1,000", source="ep_history"),
            "other_key": AgencyAward(buyer, "OTHER", "HLT Advisory Inc", report_url=ref, source="ep_board"),
            "same_study": AgencyAward(buyer, "EXP 2023-16", "HLT Advisory", report_url=url + "#page=7",
                                      source="ep_board"),
            "unrelated_reference": AgencyBid(buyer, "OTHER", "Different supplier", source="ep_history"),
            "old_notice_link": AgencySolicitation(buyer, "EXP 2023-16", portal_url=ref, source="ep_board"),
            "cancelled_award": AgencyAward(buyer, "RFT No. ep109-2024", "BDA Inc.", source="ep_board"),
        }
        db.upsert_row(conn, conflicts[change], overwrite=False)
        if change == "new_status":
            conn.execute("UPDATE background_pdf SET http_status=410 WHERE url=?", (url,))
    before = conn.total_changes
    with pytest.raises((ValueError, FileNotFoundError)):
        ep_history.import_history(conn, originals)
    assert conn.total_changes == before


@pytest.mark.parametrize("change", [
    "status", "title", "deadline", "issue", "issuer", "duplicate", "same_day", "claimed", "missing",
])
def test_ambiguous_or_withdrawn_notice_cannot_reassign_a_cancelled_round(conn, originals, change):
    buyer = seed_buyers(conn)["exhibition-place"]
    if change == "status":
        conn.execute("UPDATE portal_listing SET status='Awarded' WHERE native_ref='EP103-2026'")
    elif change == "title":
        conn.execute("UPDATE portal_listing SET title='Another project' WHERE native_ref='EP109-2024'")
    elif change == "deadline":
        conn.execute("UPDATE portal_listing SET closing_date='2024-08-14T12:00:00' WHERE native_ref='EP109-2024'")
    elif change == "issue":
        conn.execute("UPDATE portal_listing SET posted_date='2024-09-09' WHERE native_ref='EP109-2024'")
    elif change == "issuer":
        conn.execute("UPDATE portal_listing SET buyer_label='Different agency' WHERE native_ref='EP103-2026'")
    elif change in ("duplicate", "same_day"):
        ref = "RFT EP 109–2024" if change == "duplicate" else "EP999-2024"
        close = "2024-08-13" if change == "duplicate" else "2024-08-14"
        db.upsert_row(conn, PortalListing(buyer, "https://example.org/repost", ref, closing_date=close,
                                         source="bonfire"), overwrite=False)
    elif change == "claimed":
        url = "https://explace.bonfirehub.ca/opportunities/82793"
        db.upsert_row(conn, AgencySolicitation(buyer, "EP110-2024", portal_url=url, source="ep_board"),
                      overwrite=False)
    else:
        ep_history.import_history(conn, originals)
        conn.execute("DELETE FROM portal_listing WHERE native_ref='EP103-2026'")
    before = conn.total_changes
    with pytest.raises(ValueError, match="Conflicting"):
        ep_history.import_history(conn, originals)
    assert conn.total_changes == before


def test_absent_original_notices_and_unrelated_ambiguous_references_do_not_imply_cancellations(conn, archive):
    buyer = seed_buyers(conn)["exhibition-place"]
    db.upsert_row(conn, PortalListing(buyer, "https://example.org/other", "EP115-2025 and EP116-2025",
                                     source="bonfire"), overwrite=False)
    assert ep_history.import_history(conn, archive) == dict(agency_solicitation=63, agency_bid=300, agency_award=51)
    assert not list(conn.execute("""
        SELECT * FROM agency_solicitation WHERE status='cancelled' AND portal_url IS NOT NULL
    """))


@pytest.mark.parametrize("history_first", [False, True])
def test_same_report_and_supplier_preserve_both_terms_in_either_order(conn, originals, history_first):
    url, digest = ep_history.REPORTS[124442]
    db.upsert_row(conn, BackgroundPdf(url, reference="2019.EP1", kind="agency_board", sha256=digest),
                  overwrite=False)
    vendor = "Corflex Partitions Inc."
    later = {"title": "Hufcor partition walls", "decision_date": "2019-02-19",
             "awards": [{"supplier_name": vendor, "amount_raw": "annual cost of $66,000.00 as required"}],
             "bids": [{"supplier_name": vendor}]}
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": [later]}))
    cache = list(conn.execute("SELECT * FROM extraction_cache"))
    if history_first:
        ep_history.import_history(conn, originals)
    backfill_from_extraction(conn, "ep")
    if not history_first:
        ep_history.import_history(conn, originals)
    build_supplier_dimension(conn)
    query = """SELECT id, native_ref, award_date, award_amount, supplier_id
               FROM agency_award WHERE supplier_name_raw=? ORDER BY award_date"""
    prior, current = conn.execute(query, (vendor,))
    assert tuple(prior)[1:4] == (url + "#page=2", "2015-04-24", None)
    assert tuple(current)[1:4] == (url, "2019-02-19", "annual cost of $66,000.00 as required")
    assert prior["supplier_id"] == current["supplier_id"] and current["supplier_id"] is not None
    assert ep_history.import_history(conn, originals) == dict(agency_solicitation=0, agency_bid=0, agency_award=0)
    backfill_from_extraction(conn, "ep")
    assert list(conn.execute(query, (vendor,))) == [prior, current]
    assert list(conn.execute("SELECT * FROM extraction_cache")) == cache
    assert list(map(tuple, conn.execute("""
        SELECT native_ref,count(*) FROM agency_bid WHERE bidder_name_raw=? GROUP BY native_ref ORDER BY native_ref
    """, (vendor,)))) == [(url, 1), (url + "#page=2", 4)]


def test_unrelated_project_closing_on_the_same_day_is_not_a_competing_match(conn, originals):
    buyer = seed_buyers(conn)["exhibition-place"]
    db.upsert_row(conn, PortalListing(buyer, "https://example.org/plumbing", "EP999-2024",
                                     "Plumbing repairs to the food building", closing_date="2024-08-14",
                                     source="bonfire"), overwrite=False)
    assert ep_history.import_history(conn, originals) == dict(agency_solicitation=65, agency_bid=300, agency_award=51)


def test_original_service_quotes_separate_periods_tax_and_actual_acceptance(conn, archive):
    ep_history.import_history(conn, archive)
    rows = list(conn.execute("""
        SELECT bidder_name_raw, bid_price, status, lot, hst_basis, report_url
        FROM agency_bid WHERE native_ref LIKE '%backgroundfile-131378.pdf#page=2'
        ORDER BY bidder_name_raw,lot
    """))
    assert len(rows) == 8
    assert {(r["bidder_name_raw"], r["status"]) for r in rows} == {
        ("Modern Niagara HVAC Services", "non_compliant"), ("Johnson Controls L.P.", "not_stated"),
    }
    assert [(r["lot"], r["bid_price"]) for r in rows[:4]] == [
        ("Initial term", "$ 101,708.69"), ("Option year 1", "$104,556.55"),
        ("Option year 2", "$107,489.85"), ("Option year 3", "$110,511.14"),
    ]
    assert all(r["hst_basis"] == "excluding" and "Item-9-Automation" in r["report_url"] for r in rows)
    assert conn.execute("""
        SELECT count(*) FROM agency_bid WHERE bidder_name_raw='Furcon Environmental Inc.'
    """).fetchone()[0] == 1
    assert tuple(conn.execute("""
        SELECT bid_price, hst_basis FROM agency_bid WHERE bidder_name_raw='De Courcy Steel Ltd.'
    """).fetchone()) == ("$26,264.70", "including")
    rates = conn.execute("""
        SELECT bid_price, bid_price_numeric FROM agency_bid
        WHERE bidder_name_raw='2122654 Ontario Inc.' AND native_ref LIKE '%165307.pdf#page=2' ORDER BY lot
    """)
    assert list(map(tuple, rates)) == [(f"${n}.00 per hour", None) for n in (103, 105, 107, 109)]


def test_history_uses_vote_dates_and_keeps_limits_separate_from_bids(conn, archive):
    ep_history.import_history(conn, archive)
    selection = conn.execute("""
        SELECT a.native_ref, s.title, a.supplier_name_raw, a.award_date, a.award_amount,
               a.award_amount_numeric, a.report_url, a.staff_report_url
        FROM agency_award a JOIN agency_solicitation s USING (buyer_id,native_ref)
        WHERE a.source='ep_history' AND a.native_ref LIKE '%backgroundfile-%'
    """)
    by_name = {a["supplier_name_raw"]: a for a in selection}
    norr = by_name["NORR Limited"]
    assert norr["award_amount_numeric"] == 186515 and norr["report_url"].endswith("item=2018.EP8.3")
    assert "111591.pdf" in norr["staff_report_url"]
    assert by_name["Hardware Agencies"]["award_amount"] is None
    assert by_name["Troy Life and Fire Safety Ltd"]["award_amount_numeric"] == 105716
    assert conn.execute("""
        SELECT bid_price FROM agency_bid WHERE bidder_name_raw='Troy Life & Fire Safety Ltd.' AND lot='Initial term'
    """).fetchone()[0] == "$119,006.00"
    assert by_name["WSP Canada Inc."]["award_amount"] is None
    assert by_name["WSP Canada Inc."]["award_date"] == "2015-04-24"
    assert by_name["Kleenway"]["award_date"] == by_name["Impact Cleaning Services"]["award_date"] == "2015-04-24"
    assert by_name["Mobile Business Communications Ltd."]["award_date"] == "2016-03-24"
    assert by_name["Dafco Filtration Group"]["award_date"] == "2016-03-24"
    for name in ("Mister Chemical", "Five Star"):
        assert by_name[name]["award_date"] == "2015-12-04"
        assert "November" not in by_name[name]["title"]
    assert conn.execute("""
        SELECT count(*) FROM agency_bid WHERE native_ref LIKE '%backgroundfile-133691.pdf#page=2' AND bid_price IS NULL
    """).fetchone()[0] == 5
    assert not list(conn.execute("SELECT * FROM agency_bid WHERE bidder_name_raw='WSP'"))


def test_old_history_upgrades_in_place_and_preserves_supplier_ids(conn, archive):
    buyer = seed_buyers(conn)["exhibition-place"]
    key = ep_history.REPORTS[124442][0] + "#page=2"
    db.upsert_row(conn, AgencySolicitation(
        buyer, key, "Partition wall systems maintenance and repair", "awarded", source="ep_history",
    ), overwrite=False)
    db.upsert_row(conn, AgencyAward(
        buyer, key, "Corflex Partitions Inc.", award_date="2015-03-06", report_url=key, source="ep_history",
    ), overwrite=False)
    build_supplier_dimension(conn)
    query = """SELECT s.id, a.id, a.supplier_id, s.posted_date, s.closing_date, a.award_date
               FROM agency_award a JOIN agency_solicitation s USING (buyer_id, native_ref) WHERE s.native_ref=?"""
    initial, = conn.execute(query, (key,))
    assert initial[2] is not None
    ep_history.import_history(conn, archive)
    current, = conn.execute(query, (key,))
    assert tuple(current) == tuple(initial[:3]) + ("2015-01-11", "2015-02-11", "2015-04-24")
    before = conn.total_changes
    ep_history.import_history(conn, archive)
    assert conn.total_changes == before


def test_earlier_terms_and_city_overlap_do_not_create_additional_awards(conn, archive):
    ep_history.import_history(conn, archive)
    row, = conn.execute("""
        SELECT supplier_name_raw,award_date,award_amount FROM agency_award WHERE supplier_name_raw='BG Distribution'
    """)
    assert tuple(row) == ("BG Distribution", "2013-05-24", None)
    for date, count in [("2015-11-25", 3), ("2016-02-26", 9), ("2013-08-22", 2)]:
        row, = conn.execute("""
            SELECT count(DISTINCT b.bidder_name_raw), count(a.id)
            FROM agency_solicitation s JOIN agency_bid b USING(buyer_id,native_ref)
            LEFT JOIN agency_award a USING(buyer_id,native_ref)
            WHERE s.closing_date=? AND s.source='ep_history'
        """, (date,))
        assert tuple(row) == (count, 0)
    fire, = conn.execute("""
        SELECT b.bid_price,a.supplier_name_raw,a.award_date,a.award_amount
        FROM agency_bid b JOIN agency_award a USING(buyer_id,native_ref)
        WHERE b.bidder_name_raw='Siemens Canada Ltd.'
    """)
    assert tuple(fire) == ("$137,343.63", "Siemens Canada Ltd.", "2015-03-06", None)


@pytest.mark.parametrize("change", [
    "staff", "minutes", "pending", "other item", "other key", "city number", "city reference",
    "same bidder", "agency number", "old award", "old heading", "another price",
])
def test_schedule_conflicts_fail_before_prior_dates_or_rows_change(conn, originals, change):
    buyer = seed_buyers(conn)["exhibition-place"]
    ref = ep_history.REPORTS[124442][0] + "#page=2"
    db.upsert_row(conn, AgencyAward(
        buyer, ref, "Corflex Partitions Inc.", report_url=ref,
        award_date="2015-03-06", source="ep_history",
    ), overwrite=False)
    db.upsert_row(conn, AgencySolicitation(
        buyer, ref, "Partition wall systems maintenance and repair", "awarded", source="ep_history",
    ), overwrite=False)
    folder = originals / "agencies/ep"
    url, digest = ep_history.REPORTS["sprinklers"]
    if change == "staff":
        (folder / (digest + ".pdf")).unlink()
    elif change == "minutes":
        (folder / (ep_history.REPORTS["2015-04-24"][1] + ".pdf")).write_bytes(b"%PDF-revised")
    elif change in ("pending", "other item"):
        db.upsert_row(conn, BackgroundPdf(
            url, reference="2017.EP5.19" if change == "pending" else "2017.EP5.20",
            kind="agency_board", sha256=digest,
        ), overwrite=False)
        if change == "pending":
            conn.execute("UPDATE background_pdf SET http_status=503 WHERE url=?", (url,))
    elif change == "other key":
        db.upsert_row(conn, AgencyAward(
            buyer, "OTHER", "Troy", staff_report_url=url + "#page=2", source="ep_board",
        ), overwrite=False)
    elif change == "city number":
        db.upsert_row(conn, Bid("R Galati Contracting Ltd", document_number="5003155081"), overwrite=False)
    elif change == "city reference":
        db.upsert_row(conn, Bid("2122654 Ontario Inc.", reference="RFQ 3907-17-5034"), overwrite=False)
    elif change == "same bidder":
        db.upsert_row(conn, AgencySolicitation(
            buyer, "OTHER", closing_date="2015-02-11", source="ep_board",
        ), overwrite=False)
        db.upsert_row(conn, AgencyBid(buyer, "OTHER", "CORFLEX PARTITIONS INC.", source="ep_board"), overwrite=False)
    elif change == "agency number":
        db.upsert_row(conn, AgencyBid(buyer, "RFQ 3808-17-0221", "Troy", source="ep_board"), overwrite=False)
    elif change == "old award":
        conn.execute("UPDATE agency_award SET award_date='2015-03-12'")
    elif change == "old heading":
        conn.execute("UPDATE agency_solicitation SET closing_date='2015-02-13'")
    else:
        db.upsert_row(conn, AgencyBid(
            buyer, ref, "Corflex Partitions Inc.", "$1", source="ep_history", lot="Initial term",
        ), overwrite=False)
    before = conn.total_changes
    with pytest.raises((ValueError, FileNotFoundError)):
        ep_history.import_history(conn, originals)
    assert conn.total_changes == before


def test_replay_checks_all_originals_and_restores_only_the_missing_price(conn, originals):
    ep_history.import_history(conn, originals)
    original = list(conn.execute("SELECT * FROM agency_award ORDER BY id"))
    conn.execute("DELETE FROM agency_bid WHERE bidder_name_raw='Benson Lock' AND lot='Option year 3'")
    assert ep_history.import_history(conn, originals) == dict(agency_solicitation=0, agency_bid=1, agency_award=0)
    assert conn.execute("""
        SELECT bid_price FROM agency_bid WHERE bidder_name_raw='Benson Lock' AND lot='Option year 3'
    """).fetchone()[0] == "$143,217.78"
    path = originals / "agencies/ep" / (ep_history.REPORTS["locksmith"][1] + ".pdf")
    path.unlink()
    before = conn.total_changes
    with pytest.raises(FileNotFoundError):
        ep_history.import_history(conn, originals)
    assert conn.total_changes == before
    assert list(conn.execute("SELECT * FROM agency_award ORDER BY id")) == original


def test_original_attachments_are_registered_separately_without_replacing_existing_board_proof(conn, archive):
    root = archive / "agencies/ep"
    url, digest = ep_history.REPORTS["sprinklers"]
    db.upsert_row(conn, BackgroundPdf(
        url, reference="2017.EP5", kind="agency_board", sha256=digest, text="Existing Board corpus",
    ), overwrite=False)
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, '{"contracts":[]}')
    held = list(conn.execute("SELECT * FROM background_pdf"))
    cache = list(conn.execute("SELECT * FROM extraction_cache"))
    ep_history.import_history(conn, archive)
    assert list(conn.execute("SELECT * FROM background_pdf WHERE kind='agency_board'")) == held
    query = "SELECT * FROM background_pdf WHERE kind='ep_history' ORDER BY url"
    added = list(conn.execute(query))
    assert {r["url"]: (r["sha256"], r["local_path"]) for r in added} == {
        source: (sha, str(root / (sha + ".pdf"))) for doc, (source, sha) in ep_history.REPORTS.items()
        if isinstance(doc, str) and source != url
    }
    assert not list(conn.execute("""
        SELECT a.staff_report_url FROM agency_award a LEFT JOIN background_pdf p ON p.url=a.staff_report_url
        WHERE a.staff_report_url IS NOT NULL AND (p.sha256 IS NULL OR p.http_status IS NOT NULL)
    """))
    assert all(r["text"] is None and r["document_number"] is None for r in added)
    missing = added[0]
    conn.execute("DELETE FROM background_pdf WHERE id=?", (missing["id"],))
    before = conn.total_changes
    assert not any(ep_history.import_history(conn, archive).values())
    assert conn.total_changes - before == 1
    restored = list(conn.execute(query))
    assert restored[1:] == added[1:] and restored[0]["sha256"] == missing["sha256"]
    before = conn.total_changes
    ep_history.import_history(conn, archive)
    assert conn.total_changes == before
    assert list(conn.execute("SELECT * FROM extraction_cache")) == cache


@pytest.mark.parametrize("change", [
    "http_status=404", "sha256='different'", "kind='ep_results'", "reference='2017.EP5.20'",
    "document_number='3808170221'",
])
def test_history_document_cannot_change_after_import(conn, archive, change):
    ep_history.import_history(conn, archive)
    conn.execute(f"UPDATE background_pdf SET {change} WHERE url=?", (ep_history.REPORTS["sprinklers"][0],))
    conn.execute("DELETE FROM agency_bid WHERE bidder_name_raw='Benson Lock'")
    before = conn.total_changes
    with pytest.raises(ValueError, match="Conflicting Exhibition Place report"):
        ep_history.import_history(conn, archive)
    assert conn.total_changes == before


def test_schedule_write_failure_rolls_back_documents_and_rows_inside_callers_transaction(conn, archive):
    buyer = seed_buyers(conn)["exhibition-place"]
    db.upsert_row(conn, AgencySolicitation(buyer, "OTHER", source="ep_board"), overwrite=False)
    conn.execute("""
        CREATE TEMP TRIGGER reject_award BEFORE INSERT ON agency_award
        WHEN new.source='ep_history' BEGIN SELECT RAISE(ABORT,'rejected history'); END
    """)
    with pytest.raises(sqlite3.IntegrityError, match="rejected history"):
        ep_history.import_history(conn, archive)
    assert conn.in_transaction
    assert not list(conn.execute("SELECT * FROM background_pdf"))
    assert not list(conn.execute("SELECT * FROM agency_bid"))
    assert not list(conn.execute("SELECT * FROM agency_award"))
    row, = conn.execute("SELECT native_ref FROM agency_solicitation")
    assert row[0] == "OTHER"


def test_chiller_tender_is_separate_from_the_city_sewer_work_and_later_chiller_round(conn, archive):
    buyer = seed_buyers(conn)["exhibition-place"]
    db.upsert_row(conn, AgencyBid(
        buyer, "EP101-2020", "Bird Mechanical Ltd.", "$1,611,868.00", source="ep_board",
    ), overwrite=False)
    sewer = Bid("Clean Water Works Inc.", bid_price="$   8,170,990.45", reference="2016.BD92.4",
                source="bid_award_panel")
    db.upsert_row(conn, sewer, overwrite=False)
    conn.execute("INSERT INTO solicitation_link VALUES ('2016.BD92.4','1692016000','council_pre_ariba')")
    db.upsert_row(conn, Award("1692016000", "Clean Water Works Inc.", "7230965.00"), overwrite=False)
    before = list(conn.execute("SELECT * FROM bid"))
    ep_history.import_history(conn, archive)
    call, = conn.execute("SELECT * FROM agency_solicitation WHERE native_ref='169-2016'")
    assert call["posted_date"] == "2016-07-21" and call["closing_date"] is None
    assert "chiller" in call["title"] and call["portal_url"] is None
    assert list(map(tuple, conn.execute("""
        SELECT bidder_name_raw,bid_price,bid_price_numeric,hst_basis FROM agency_bid
        WHERE native_ref='169-2016' ORDER BY bid_price_numeric
    """))) == [
        ("Bird Mechanical Ltd.", "2,199,789.00", 2199789, "excluding"),
        ("W.S. Nicholls Construction Inc.", "2,394,400.00", 2394400, "excluding"),
        ("Superior Boiler Works & Welding Ltd.", "2,521,375.00", 2521375, "excluding"),
    ]
    winner, = conn.execute("SELECT * FROM agency_award WHERE native_ref='169-2016'")
    assert winner["supplier_name_raw"] == "Bird Mechanical Ltd."
    assert winner["award_date"] == "2016-09-30" and winner["award_amount_numeric"] == 2199789
    assert winner["staff_report_url"] == ep_history.REPORTS["chiller-2016"][0]
    assert winner["report_url"] == ep_history.REPORTS["2016-09-30"][0] + "#page=4"
    assert list(conn.execute("SELECT * FROM bid")) == before
    assert conn.execute("""
        SELECT bid_price_numeric FROM agency_bid WHERE native_ref='EP101-2020'
    """).fetchone()[0] == 1611868


def test_approved_values_remain_distinct_from_evaluated_proposals_and_technical_exclusions(conn, archive):
    ep_history.import_history(conn, archive)
    prices = conn.execute("""
        SELECT b.bidder_name_raw,b.bid_price_numeric,a.award_amount_numeric,a.award_date
        FROM agency_bid b JOIN agency_award a USING(buyer_id,native_ref)
        WHERE b.bidder_name_raw=a.supplier_name_raw AND a.award_date IN ('2016-06-10','2016-09-30','2014-04-11')
          AND b.native_ref<>'169-2016' ORDER BY a.award_date
    """)
    assert list(map(tuple, prices)) == [
        ("Tennant Sales & Service Company Canada", 154436.43, 154436.43, "2014-04-11"),
        ("Aquafor Beech Ltd.", 85473.5, 85473, "2016-06-10"),
        ("METSCO Energy Solutions Inc.", None, 35450, "2016-09-30"),
    ]
    proposals = list(conn.execute("SELECT * FROM agency_bid WHERE native_ref=?", (
        ep_history.REPORTS["voltage-study"][0],
    )))
    assert len(proposals) == 8 and all(row["bid_price"] is None for row in proposals)
    assert sum(row["bidder_name_raw"] == "M&E Engineering Ltd." for row in proposals) == 1
    below = list(conn.execute("SELECT * FROM agency_bid WHERE result_stage LIKE '%technical%' AND source='ep_history'"))
    assert len(below) == 7
    assert all(r["status"] == "not_stated" and r["bid_price"] is None for r in below)
    assert any(r["bidder_name_raw"] == "CF Crozier and Associates Inc." for r in below)
    prior, = conn.execute("""
        SELECT b.bid_price,a.award_amount_numeric,a.award_date,a.report_url
        FROM agency_bid b JOIN agency_award a USING(buyer_id,native_ref) WHERE b.bidder_name_raw='Stingray Architects'
    """)
    assert tuple(prior) == (None, 118592, "2012-04-26", ep_history.REPORTS["washroom-design"][0] + "#page=2")


def test_tender_openings_and_city_awards_are_not_copied_into_board_bids(conn, archive):
    ep_history.import_history(conn, archive)
    for key, count in {
        "guards-2012": 5, "13-076-37612": 6, "9117-13-7065": 3, "13-076-37613-B": 6,
        "13-090-39017": 3, "232-2014": 2, "233-2014": 5, "15-076-57615": 7, "16-091-69107": 16,
    }.items():
        ref = ep_history.REPORTS[key][0] if key == "guards-2012" else key
        bids = list(conn.execute("SELECT * FROM agency_bid WHERE native_ref=?", (ref,)))
        assert len(bids) == count
        assert not list(conn.execute("SELECT * FROM agency_award WHERE native_ref=?", (ref,)))
        if key not in ("guards-2012", "9117-13-7065"):
            call, = conn.execute("SELECT * FROM agency_solicitation WHERE native_ref=?", (ref,))
            assert call["posted_date"] and call["closing_date"] is None
            assert all(row["hst_basis"] == "excluding" for row in bids)
    fire = list(conn.execute("SELECT * FROM agency_bid WHERE native_ref='233-2014' ORDER BY bid_price_numeric"))
    assert fire[0]["bid_price_numeric"] == 1781660 and fire[0]["report_url"].endswith("#page=2")
    assert fire[-1]["bid_price_numeric"] == 3025418.52
    assert all(row["report_url"].endswith("#page=3") for row in fire[1:])
    assert fire[3]["status"] == "non_compliant"
    assert conn.execute("""
        SELECT bid_price_numeric FROM agency_bid
        WHERE native_ref='15-076-57615' AND bidder_name_raw='Smith and Long Limited'
    """).fetchone()[0] == 615000


def test_separate_lots_retain_their_own_prices_sources_and_approvals(conn, archive):
    ep_history.import_history(conn, archive)
    salons = list(conn.execute("""
        SELECT * FROM agency_bid WHERE native_ref='14-096-49615-1-AB' ORDER BY lot,bid_price_numeric
    """))
    assert len(salons) == 7
    assert salons[0]["bid_price"] is salons[0]["lot"] is None
    assert "unopened" in salons[0]["result_stage"] and salons[0]["status"] == "non_compliant"
    assert [(r["lot"], r["bid_price_numeric"]) for r in salons[1:]] == [
        ("Salon 106", 206235), ("Salon 106", 234000.82), ("Salon 106", 280540),
        ("Salon 110", 208970), ("Salon 110", 218560.82), ("Salon 110", 265000),
    ]
    assert salons[1]["bidder_name_raw"] == "Brown Daniels Associates Ltd."
    assert salons[4]["bidder_name_raw"] == "Drown Daniels Associates Ltd"
    extra, = conn.execute("SELECT * FROM agency_award WHERE native_ref='14-096-49615-1-AB'")
    assert extra["lot"] == "Salon 106" and extra["award_amount_numeric"] == 206235
    assert extra["staff_report_url"] == ep_history.REPORTS["salon-106"][0]
    assert extra["report_url"] == ep_history.REPORTS["2015-03-06"][0] + "#page=2"
    assert extra["award_date"] == "2015-03-06"
    roofs = list(conn.execute("SELECT * FROM agency_bid WHERE native_ref='310-2014'"))
    assert len(roofs) == 9
    rejected, = [r for r in roofs if r["status"] == "non_compliant"]
    assert rejected["bid_price"] == "$764,00.00" and rejected["bid_price_numeric"] is None
    assert {r["lot"]: r["bid_price_numeric"] for r in roofs if r["bidder_name_raw"].startswith("Triumph")} == {
        "Base roof work": 425770, "Additional roofs": 25800,
    }
    roof, = conn.execute("SELECT * FROM agency_award WHERE native_ref='310-2014'")
    assert roof["award_amount_numeric"] == 451570 and roof["award_date"] == "2014-12-01"


def test_signage_calls_separate_the_cancelled_schedule_and_single_no_bid_year(conn, archive):
    ep_history.import_history(conn, archive)
    original = ep_history.REPORTS["signs-2014"][0] + "#page=2"
    cancelled, = conn.execute("SELECT * FROM agency_solicitation WHERE native_ref=?", (original,))
    assert cancelled["status"] == "cancelled" and cancelled["portal_url"] is None
    assert cancelled["posted_date"] == "2014-10-01" and cancelled["closing_date"] == "2014-10-16"
    for table in ("agency_award", "agency_bid"):
        assert not list(conn.execute(f"SELECT * FROM {table} WHERE native_ref=?", (original,)))
    for year, n, approved in [(2008, 24, "2008-12-12"), (2010, 20, "2010-11-25"), (2014, 36, "2015-02-06")]:
        ref = ep_history.REPORTS[f"signs-{year}"][0]
        terms = list(conn.execute("SELECT * FROM agency_bid WHERE native_ref=?", (ref,)))
        assert len(terms) == n and all(r["price_header"] == r["lot"] for r in terms)
        award, = conn.execute("SELECT * FROM agency_award WHERE native_ref=?", (ref,))
        assert award["award_date"] == approved and award["award_amount"] is None
    assert list(map(tuple, conn.execute("""
        SELECT lot,bid_price_numeric,status FROM agency_bid WHERE bidder_name_raw='Owl-Light Digital' ORDER BY lot
    """))) == [("2009", 131771, "not_stated"), ("2010", None, "no_bid")]


@pytest.mark.parametrize("change", [
    "missing confirmation", "changed minutes", "other extension", "same contract", "city number",
    "bid alias", "other opening key", "stale price", "linked city bid", "city award", "printed number",
])
def test_capital_evidence_requires_complete_receipts_and_unique_calls(conn, archive, change):
    buyer = seed_buyers(conn)["exhibition-place"]
    if change in ("missing confirmation", "changed minutes"):
        key = "capital-year-end-2015" if change == "missing confirmation" else "2016-09-30"
        path = archive / "agencies/ep" / (ep_history.REPORTS[key][1] + ".pdf")
        if change == "missing confirmation":
            path.unlink()
        else:
            ep_history.import_history(conn, archive)
            path.write_bytes(b"%PDF-vote altered")
    elif change == "other extension":
        db.upsert_row(conn, AgencyAward(
            buyer, "OTHER", "Brown Daniels", staff_report_url=ep_history.REPORTS["salon-106"][0],
        ), overwrite=False)
    elif change == "same contract":
        db.upsert_row(conn, AgencyAward(
            buyer, "Contract No. 16-076-67606", "Bird Mechanical Ltd.", source="ep_board",
        ), overwrite=False)
    elif change == "city number":
        db.upsert_row(conn, Bid("ONIT Construction Inc.", document_number="1012016000"), overwrite=False)
    elif change == "bid alias":
        db.upsert_row(conn, AgencyBid(buyer, "Tender Call No. 233-2014", "Plan Group"), overwrite=False)
    elif change == "linked city bid":
        conn.execute("INSERT INTO solicitation_link VALUES ('2016.BD1.1','1012016000','council_pre_ariba')")
        db.upsert_row(conn, Bid("ONIT Construction Inc.", reference="2016.BD1.1"), overwrite=False)
    elif change == "city award":
        db.upsert_row(conn, Award("1692016000", "Bird Mechanical Ltd.", "2199789.00"), overwrite=False)
    elif change == "printed number":
        db.upsert_row(conn, Bid("Citycore Construction", reference="Contract No. 14-096-49615-1-AB"), overwrite=False)
    elif change == "other opening key":
        db.upsert_row(conn, AgencySolicitation(buyer, "OTHER", closing_date="2014-03-19"), overwrite=False)
        db.upsert_row(conn, AgencyBid(buyer, "OTHER", "Citycore Construction"), overwrite=False)
    else:
        ep_history.import_history(conn, archive)
        conn.execute("UPDATE agency_bid SET bid_price='$2' WHERE lot='Salon 106'")
    before = conn.total_changes
    with pytest.raises((ValueError, FileNotFoundError)):
        ep_history.import_history(conn, archive)
    assert conn.total_changes == before

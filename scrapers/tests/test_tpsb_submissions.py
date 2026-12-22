"""Reconcile submissions and votes with already extracted Police awards."""

from importlib import resources
import json
import tomllib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.linking.agency_portal import reviewed_links
from toronto_bids.models import AgencyAward, AgencyBid, BackgroundPdf, PortalListing
from toronto_bids.store import db


_UPLOADS = "https://tpsb.ca/wp-content/uploads/"
_DATA = tomllib.loads(resources.files("toronto_bids.data").joinpath("tpsb_submissions.toml").read_text())
_REPORTS = _DATA["reports"]


def _rows(conn, sql, params=()):
    return list(map(tuple, conn.execute(sql, params)))


@pytest.fixture
def held(conn):
    buyer = seed_buyers(conn)["toronto-police-service"]
    for path, digest in _DATA["packages"].items():
        db.upsert_row(conn, BackgroundPdf(_UPLOADS + path, kind="agency_board", sha256=digest), overwrite=False)
    for number, item in _REPORTS.items():
        db.upsert_row(conn, BackgroundPdf(
            _UPLOADS + item["path"], kind="agency_board", sha256=item["sha256"],
        ), overwrite=False)
        record = dict(
            reference=item.get("reference", number), title=item["title"],
            solicitation_type=item["call_type"], posted_date=item.get("posted"), closed_date=item["closed"],
            decision_date=None if item.get("missing_date") else item.get("cached_date", item["date"]),
            declared_submissions=item["submissions"], declared_compliant=item.get("compliant"),
            documents_taken=item.get("downloads"),
            prequalified=item["names"] if item.get("prequalified") else [], bids=[],
            awards=[dict(supplier_name=name, amount_raw=item.get("amount"),
                         contingency_raw=item.get("contingency")) for name in item["names"]],
        )
        db.mark_extracted(conn, item["sha256"], EXTRACTOR_VERSION, json.dumps({"contracts": [record]}))
    return buyer


def test_rebuild_names_only_explicit_submissions_without_copying_prices(conn, held):
    cache = _rows(conn, "SELECT sha256, result_json FROM extraction_cache ORDER BY sha256")
    for _ in range(2):
        stats = backfill_from_extraction(conn, "tpsb")
        assert (stats["docs_processed"], stats["bids_written"], stats["awards_written"]) == (15, 18, 18)
        assert _rows(conn, """
            SELECT b.native_ref, b.bidder_name_raw FROM agency_bid b
            JOIN agency_award a ON a.native_ref=b.native_ref AND a.supplier_name_raw=b.bidder_name_raw
            WHERE b.report_url=a.staff_report_url AND a.report_url!=b.report_url AND b.lot IS NULL
              AND b.bid_price IS NULL AND b.result_stage IS NOT NULL
            ORDER BY b.native_ref,b.bidder_name_raw
        """) == [
            ("10000519-26", "BDA Inc."),
            ("10000519-26", "H.N. Construction Limited"),
            ("10000519-26", "PAC Building Group"),
            ("1387630-20", "Mega Technical Holdings Ltd."),
            ("1515373-22", "POI Business Interiors L.P."),
            ("1565172-22", "SEB Administrative Services Inc."),
            ("1591155-23", "Paladin Technologies Inc."),
            ("1697431-24", "Vipond Inc."),
            ("1838982-25", "Ventin Group Ltd."),
            ("R.F.P. # 1360105-21", "Forrest Green Solutions Ltd."),
            ("R.F.P. # 2022-01", "Paladin Technologies Inc."),
            ("R.F.P. #1293307-19", "Paladin Technologies"),
            ("R.F.P. #1701164-24", "NEC Corporation of America"),
            ("R.F.Q. #1391553-20", "Kerr Industries Limited"),
            ("R.F.S. # 1468901-21", "Slalom Consulting"),
            ("RFQ #1159509", "Weldexperts"),
        ]
        assert _rows(conn, "SELECT sha256, result_json FROM extraction_cache ORDER BY sha256") == cache


def test_prequalification_has_a_vote_and_no_allocation_of_the_shared_ceiling(conn, held):
    backfill_from_extraction(conn, "tpsb")
    assert _rows(conn, """
        SELECT award_date, count(*), count(award_amount), count(lot) FROM agency_award
        WHERE native_ref='10000519-26' AND report_url LIKE '%July-23-2026_.pdf#page=5'
        GROUP BY award_date
    """) == [("2026-07-23", 3, 0, 3)]
    assert _rows(conn, """
        SELECT status, count(*) FROM agency_bid WHERE native_ref='10000519-26' GROUP BY status
    """) == [("compliant", 3)]


def test_initial_amounts_exclude_extension_estimates_and_provisional_services(conn, held):
    backfill_from_extraction(conn, "tpsb")
    assert _rows(conn, """
        SELECT native_ref,award_amount_numeric FROM agency_award
        WHERE award_amount_numeric IS NOT NULL ORDER BY native_ref
    """) == [
        ("1565172-22", 1700000),
        ("R.F.P. #1293307-19", 8000000),
        ("R.F.Q. #1391553-20", 2039000),
        ("R.F.S. # 1468901-21", 1258290),
        ("RFQ #1159509", 582515),
    ]
    assert _rows(conn, """
        SELECT native_ref FROM agency_award WHERE lot LIKE '%optional%'
        AND award_amount LIKE '%over the%' ORDER BY native_ref
    """) == [
        ("1387630-20",), ("1515373-22",), ("1591155-23",), ("1697431-24",), ("1702810 – 24",),
        ("1838982-25",), ("R.F.P. # 2022-01",), ("R.F.P. #1701164-24",),
    ]
    assert _rows(conn, """
        SELECT award_date, lot FROM agency_award WHERE native_ref='R.F.S. # 1468901-21'
          AND report_url LIKE '%23public_minutes_may2.pdf#page=13'
    """) == [("2022-05-02", "Initial year excluding the provisional $300,000")]
    assert _rows(conn, """
        SELECT award_date FROM agency_award WHERE native_ref='RFQ #1159509'
          AND report_url LIKE '%aeminutes_feb24_public.pdf#page=159'
    """) == [("2016-02-24",)]


def test_vote_corrects_the_report_date_without_merging_the_other_2022_01_call(conn, held):
    notice = _REPORTS["2022-01"]["notice"]
    db.upsert_row(conn, AgencyAward(
        held, notice, "Bosch Building Technologies Inc. | Paladin Technologies Inc.",
        "$4.07", award_date="2022-07-01", source="merx",
    ), overwrite=False)
    db.upsert_row(conn, AgencyBid(held, "RFPQ# 2022-01", "Unrelated bidder", source="merx"), overwrite=False)
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        assert _rows(conn, """
            SELECT award_date, award_amount FROM agency_award WHERE native_ref='R.F.P. # 2022-01'
              AND report_url LIKE '%20public_meeting_minutes_july27.pdf#page=13'
              AND staff_report_url LIKE '%20public_meeting_minutes_july27.pdf#page=236'
        """) == [("2022-07-27", "$4.07 Million (M) excluding taxes, over the five year period")]
        assert _rows(conn, "SELECT award_date, award_amount FROM agency_award WHERE native_ref=?", (notice,)) == [
            ("2022-07-01", "$4.07"),
        ]
        assert _rows(conn, """
            SELECT native_ref, bidder_name_raw FROM agency_bid WHERE native_ref LIKE '%2022-01' ORDER BY native_ref
        """) == [("R.F.P. # 2022-01", "Paladin Technologies Inc."), ("RFPQ# 2022-01", "Unrelated bidder")]


def test_disputed_reference_check_number_preserves_fee_and_does_not_link_merx(conn, held):
    item = _REPORTS["1360105-21"]
    db.upsert_row(conn, PortalListing(
        held, item["notice"], "136905-21", "Police Reference Check Online Solution",
        posted_date="2021-10-27", closing_date="2021-12-20", source="merx",
    ), overwrite=False)
    backfill_from_extraction(conn, "tpsb")
    assert _rows(conn, """
        SELECT a.award_amount, a.award_amount_numeric, s.portal_url FROM agency_award a
        JOIN agency_solicitation s USING (buyer_id, native_ref)
        WHERE a.native_ref='R.F.P. # 1360105-21' AND a.lot LIKE '%$7.50%'
    """) == [("$5.95 per check (excluding HST)", None, None)]


def test_existing_portal_links_and_separate_merx_award_survive(conn, held):
    notices = {item["notice"] for item in _REPORTS.values() if "notice" in item}
    expected = set()
    for link in reviewed_links("tpsb_board"):
        if link["portal_url"] in notices:
            expected.add((link["native_ref"], link["portal_url"]))
            db.upsert_row(conn, PortalListing(
                held, link["portal_url"], link["portal_ref"], link["portal_title"],
                closing_date=link["portal_closing_date"], source="merx",
            ), overwrite=False)
    assert len(expected) == 7
    db.upsert_row(conn, AgencyAward(
        held, _REPORTS["1515373-22"]["notice"], "POI BUSINESS INTERIORS",
        "$5,000,000.00", award_date="2023-04-28", source="merx",
    ), overwrite=False)
    original = _rows(conn, "SELECT * FROM agency_award WHERE source='merx'")
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        assert set(_rows(conn, """
            SELECT native_ref,portal_url FROM agency_solicitation WHERE portal_url IS NOT NULL
        """)) == expected
        assert _rows(conn, "SELECT * FROM agency_award WHERE source='merx'") == original


@pytest.mark.parametrize("number, field, value", [
    ("1565172-22", "reference", "OTHER"),
    ("1565172-22", "title", "Other contract"),
    ("1565172-22", "closed_date", "2022-11-01"),
    ("1565172-22", "declared_submissions", 1),
    ("1565172-22", "decision_date", None),
    ("1565172-22", "bids", [{"supplier_name": "Another proponent"}]),
    ("1565172-22", "awards", [{"supplier_name": "SEB Administrative Services Inc.", "amount_raw": "$1"}]),
    ("1565172-22", "awards", [{"supplier_name": "Another vendor", "amount_raw": "$2.6M over the five year term"}]),
    ("2022-01", "reference", "RFPQ# 2022-01"),
    ("2022-01", "reference", "2022-01"),
    ("2022-01", "solicitation_type", "RFPQ"),
    ("2022-01", "decision_date", "2022-06-22"),
    ("1360105-21", "reference", "136905-21"),
    ("1159509", "reference", "1159509-15"),
    ("1159509", "posted_date", "2015-10-13"),
    ("1468901-21", "awards", [{"supplier_name": "Slalom Consulting", "amount_raw": "$1,258,290"}]),
    ("1838982-25", "documents_taken", 7),
])
def test_changed_record_with_original_digest_stops_before_writes(conn, held, number, field, value):
    digest = _REPORTS[number]["sha256"]
    record = json.loads(_rows(conn, "SELECT result_json FROM extraction_cache WHERE sha256=?", (digest,))[0][0])
    record["contracts"][0][field] = value
    conn.execute("UPDATE extraction_cache SET result_json=? WHERE sha256=?", (json.dumps(record), digest))
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="Changed Police submission"):
        backfill_from_extraction(conn, "tpsb")
    assert conn.total_changes == before


def test_missing_package_preserves_original_extraction_then_replacement_is_detected(conn, held):
    parent = _UPLOADS + _REPORTS["1565172-22"]["path"].split("#")[0]
    conn.execute("UPDATE background_pdf SET http_status=404 WHERE url=?", (parent,))
    backfill_from_extraction(conn, "tpsb")
    assert not _rows(conn, "SELECT 1 FROM agency_bid WHERE native_ref='1565172-22'")
    assert _rows(conn, "SELECT award_amount FROM agency_award WHERE native_ref='1565172-22'") == [
        ("$2.6M over the five year term",),
    ]
    conn.execute("UPDATE background_pdf SET http_status=NULL WHERE url=?", (parent,))
    backfill_from_extraction(conn, "tpsb")
    conn.execute("UPDATE background_pdf SET sha256='replaced' WHERE url=?", (parent,))
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="Police submission"):
        backfill_from_extraction(conn, "tpsb")
    assert conn.total_changes == before
    assert _rows(conn, "SELECT count(*) FROM agency_bid") == [(18,)]


def test_pending_slice_preserves_verified_bids_until_an_extracted_replacement(conn, held):
    backfill_from_extraction(conn, "tpsb")
    url = _UPLOADS + _REPORTS["10000519-26"]["path"]
    before = _rows(conn, "SELECT * FROM agency_bid WHERE report_url=? ORDER BY id", (url,))
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (url,))
    backfill_from_extraction(conn, "tpsb")
    assert _rows(conn, "SELECT * FROM agency_bid WHERE report_url=? ORDER BY id", (url,)) == before
    db.mark_extracted(conn, "pending", EXTRACTOR_VERSION, '{"contracts": []}')
    changes = conn.total_changes
    with pytest.raises(RuntimeError, match="Police submission"):
        backfill_from_extraction(conn, "tpsb")
    assert conn.total_changes == changes


def test_prequalification_requires_both_unchanged_roster_and_approval(conn, held):
    digest = _REPORTS["10000519-26"]["sha256"]
    record = json.loads(_rows(conn, "SELECT result_json FROM extraction_cache WHERE sha256=?", (digest,))[0][0])
    record["contracts"][0]["prequalified"].pop()
    conn.execute("UPDATE extraction_cache SET result_json=? WHERE sha256=?", (json.dumps(record), digest))
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="Changed Police submission"):
        backfill_from_extraction(conn, "tpsb")
    assert conn.total_changes == before


@pytest.mark.parametrize("reference", [
    _REPORTS["1515373-22"]["notice"], _REPORTS["2022-01"]["notice"],
    _REPORTS["1159509"]["notice"], _REPORTS["1360105-21"]["notice"],
    "1159509-15", "136905-21", "1360105-21", "1838982-25", "1468901-21",
])
def test_other_source_submission_prevents_a_duplicate(conn, held, reference):
    db.upsert_row(conn, AgencyBid(held, reference, "Existing bidder", source="merx"), overwrite=False)
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="Overlapping Police submission"):
        backfill_from_extraction(conn, "tpsb")
    assert conn.total_changes == before


@pytest.mark.parametrize("column, value", [
    ("native_ref", "OTHER"), ("report_url", None), ("bidder_name_raw", "Another supplier"),
    ("bid_price", "$4.07"), ("status", "non_compliant"), ("result_stage", "Shortlisted"),
])
def test_conflicting_board_bid_is_retained(conn, held, column, value):
    backfill_from_extraction(conn, "tpsb")
    conn.execute(f"UPDATE agency_bid SET {column}=? WHERE native_ref='R.F.P. # 2022-01'", (value,))
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="Overlapping Police submission"):
        backfill_from_extraction(conn, "tpsb")
    assert conn.total_changes == before


def test_cargo_pants_preserve_lotless_merx_and_the_two_distinct_awards(conn, held):
    item = _REPORTS["1702810-24"]
    ref = item["reference"]
    db.upsert_row(conn, AgencyBid(held, item["notice"], item["notice_bidder"], source="merx",
                                 result_stage="Bid Results", report_url=item["notice_result"]), overwrite=False)
    original = _rows(conn, "SELECT * FROM agency_bid WHERE source='merx'")
    report = _UPLOADS + item["path"]
    vote = report.split("#")[0] + "#page=12"
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        assert _rows(conn, "SELECT * FROM agency_bid WHERE source='merx'") == original
        assert _rows(conn, """
            SELECT lot,bidder_name_raw,status,bid_price FROM agency_bid
            WHERE native_ref=? AND report_url=? ORDER BY lot
        """, (ref, report)) == [
            (lot, "The Uniform Experts North America Inc.", "compliant", None)
            for lot in (item["lot"], item["second_lot"])
        ]
        assert _rows(conn, """
            SELECT lot,award_amount,award_date,report_url,staff_report_url FROM agency_award
            WHERE native_ref=? ORDER BY lot
        """, (ref,)) == [
            (item["lot"], item["amount"], "2024-12-12", vote, report),
            (item["second_lot"], None, None, report, None),
        ]
        assert _rows(conn, "SELECT count(*) FROM agency_solicitation WHERE native_ref=?", (ref,)) == [(1,)]


@pytest.mark.parametrize("changed", ["lot", "bidder_name_raw", "report_url", "bid_price"])
def test_unrecognized_cargo_pants_portal_evidence_preserves_board_records(conn, held, changed):
    item = _REPORTS["1702810-24"]
    backfill_from_extraction(conn, "tpsb")
    db.upsert_row(conn, AgencyBid(held, item["notice"], item["notice_bidder"], source="merx",
                                 result_stage="Bid Results", report_url=item["notice_result"]), overwrite=False)
    conn.execute(f"UPDATE agency_bid SET {changed}='changed' WHERE source='merx'")
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="Overlapping Police submission"):
        backfill_from_extraction(conn, "tpsb")
    assert conn.total_changes == before


@pytest.mark.parametrize("original", ["complete", "missing", "changed"])
def test_audio_visual_increase_needs_the_exact_original_decision(conn, held, original):
    package = _UPLOADS + "2026/04/Public-Minutes-December-10-2025.pdf"
    url = package + "#page=42"
    db.upsert_row(conn, BackgroundPdf(
        package, kind="agency_board", sha256="206c78f83fc492f76ccc1b3619b7e28bce6a6de721bb48792b7333d401998495",
    ), overwrite=False)
    digest = "6f5b949ea81c91037254198fdd893eb86d856db750f28c021c1c91b0f11741d3"
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": [dict(
        title="Contract increase for audio visual (A/V) hardware, software, installation, maintenance and services",
        awards=[dict(supplier_name="Paladin Technologies Inc.", amount_raw="$5.83 Million (M), from $4.07M to $9.9M")],
    )]}))
    parent = _UPLOADS + _REPORTS["2022-01"]["path"].split("#")[0]
    if original == "missing":
        conn.execute("DELETE FROM background_pdf WHERE url=?", (parent,))
    elif original == "changed":
        conn.execute("UPDATE background_pdf SET sha256='other' WHERE url=?", (parent,))
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        rows = _rows(conn, """
            SELECT award_date,award_amount_numeric,report_url FROM agency_award WHERE staff_report_url=?
        """, (url,))
        if original == "complete":
            assert rows == [("2025-12-10", 5830000, package + "#page=4")]
            assert _rows(conn, """
                SELECT count(*),count(DISTINCT lot) FROM agency_award WHERE native_ref='R.F.P. # 2022-01'
            """) == [(2, 2)]
            assert _rows(conn, """
                SELECT posted_date,closing_date,portal_url FROM agency_solicitation WHERE native_ref='R.F.P. # 2022-01'
            """) == [("2022-01-14", "2022-03-02", None)]
        else:
            assert rows == []
            assert _rows(conn, "SELECT award_date FROM agency_award WHERE native_ref=?", (url,)) == [(None,)]

    if original == "complete":
        first = _UPLOADS + _REPORTS["2022-01"]["path"]
        conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (first,))
        backfill_from_extraction(conn, "tpsb")
        assert _rows(conn, """
            SELECT award_date FROM agency_award WHERE native_ref='R.F.P. # 2022-01' ORDER BY award_date
        """) == [("2022-07-27",), ("2025-12-10",)]
        db.mark_extracted(conn, "pending", EXTRACTOR_VERSION, '{"contracts": []}')
        before = conn.total_changes
        with pytest.raises(RuntimeError, match="Police"):
            backfill_from_extraction(conn, "tpsb")
        assert conn.total_changes == before

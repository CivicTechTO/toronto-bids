"""Exercise the TRCA reference corrections through the normal offline backfill."""

import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.models import AgencyAward, AgencySolicitation, BackgroundPdf
from toronto_bids.sources import trca_aliases as review, trca_office
from toronto_bids.store import db


def _url(number):
    return review.DOCUMENTS[number]["url"]


def _fixture(number):
    slots = {}
    for key, spec in review.CLAIMS.items():
        if spec["document"] != number:
            continue
        raw = {k: v for k, v in spec.items() if k not in ("slot", "document", "repeated_table", "applications")}
        source = review.CLAIMS[spec.get("repeated_table", key)]
        for role in ("bids", "awards"):
            raw[role] = [{"supplier_name": a[0], "amount_raw": a[1] if len(a) > 1 else None}
                         for a in source.get(role, [])]
        if "applications" in source:
            raw["prequalified"] = source["applications"]
        slots[spec["slot"]] = raw
    # Three PDFs also include independently reviewed office project items.
    if number in (6636, 12377, 14223):
        for slot, ref, supplier, date, amount in trca_office._claims(number):
            slots[slot] = {"reference": ref, "decision_date": date,
                           "awards": [{"supplier_name": supplier, "amount_raw": amount}]}
    if number == 20757:
        # The next item is a separate, approved sign production roster.
        slots[4] = {"reference": "10044658", "awards": [
            {"supplier_name": name, "amount_raw": "$395,000"}
            for name in ("Icon Digital Productions Inc", "ARC Document Solutions Canada", "Everest Signs")
        ]}
    return [slots.get(i, {}) for i in range(1, max(slots, default=0) + 1)]


def _stage(conn, *numbers):
    for number in numbers:
        digest = review.DOCUMENTS[number]["sha256"]
        db.upsert_row(conn, BackgroundPdf(_url(number), kind="agency_board", sha256=digest), overwrite=False)
        if contracts := _fixture(number):
            db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))


def _old(conn, buyer, ref, key, **fields):
    row = AgencySolicitation(buyer, ref, review.CLAIMS[key]["title"], source="trca_board", **fields)
    db.upsert_row(conn, row, overwrite=False)


def _refs(conn):
    return {r["native_ref"]: r for r in conn.execute("SELECT * FROM agency_solicitation")}


def test_eoi_only_archive_keeps_the_no_response_call_without_suppliers(conn):
    buyer = seed_buyers(conn)["trca"]
    _stage(conn, 6329)
    for attempt in range(2):
        if attempt:
            _old(conn, buyer, "REQUEST FOR EXPRESSIONS OF INTEREST", "eoi")
        stats = backfill_from_extraction(conn, "trca")
        assert stats["docs_processed"] == 1
        assert stats["bids_written"] == stats["awards_written"] == 0
        assert set(_refs(conn)) == {_url(6329) + "#3"}
        call = _refs(conn)[_url(6329) + "#3"]
        assert call["title"] == "Request for Expressions of Interest – Alternative uses for the Etobicoke Field Studies Centre"
        assert call["closing_date"] == "2020-09-04" and call["status"] is None
        assert call["posted_date"] is call["portal_url"] is None
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()
    assert not conn.execute("SELECT * FROM agency_award").fetchall()


@pytest.mark.parametrize("change", ["digest", "url", "count", "slot"])
def test_changed_eoi_never_replaces_the_old_heading(conn, change):
    buyer = seed_buyers(conn)["trca"]
    old = "REQUEST FOR EXPRESSIONS OF INTEREST"
    _old(conn, buyer, old, "eoi")
    contracts = _fixture(6329)
    if change == "count":
        contracts[2]["declared_submissions"] = 1
    if change == "slot":
        contracts.insert(0, {})
    digest = "f" * 64 if change == "digest" else review.DOCUMENTS[6329]["sha256"]
    url = _url(6329) + ("0" if change == "url" else "")
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    backfill_from_extraction(conn, "trca")
    assert set(_refs(conn)) == {old}


def test_trail_applications_and_tenders_replay_as_two_stages(conn):
    buyer = seed_buyers(conn)["trca"]
    _stage(conn, 6530, 6825, 7020, 7608)
    _old(conn, buyer, "RFPQ", "qualification")
    _old(conn, buyer, "10033680", "trail_minutes", posted_date="2020-07-23", closing_date="2020-12-21")
    before = dict(conn.execute("SELECT sha256, result_json FROM extraction_cache"))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        calls = _refs(conn)
        assert set(calls) == {_url(6530), "10033680", "10035248"}
        assert calls[_url(6530)]["title"].startswith("RFPQ – General contractor")
        assert [(calls[k]["posted_date"], calls[k]["closing_date"]) for k in (_url(6530), "10033680")] == [
            ("2020-07-23", "2020-08-06"), ("2020-11-25", "2020-12-21")]
        bids = conn.execute("SELECT * FROM agency_bid WHERE report_url=?", (_url(6825),)).fetchall()
        first = [b for b in bids if b["result_stage"] == "prequalification"]
        second = [b for b in bids if b["result_stage"] == "tender"]
        assert len(first) == 7 and len(second) == 6
        assert all(b["native_ref"] == _url(6530) and b["bid_price"] is None for b in first)
        assert all(b["native_ref"] == "10033680" and b["bid_price"] for b in second)
        assert [b["result_stage"] for b in bids if b["bidder_name_raw"] == "Clearway Construction Inc."] == [
            "prequalification"]
        assert [tuple(r) for r in conn.execute(
            "SELECT award_date,award_amount FROM agency_award WHERE native_ref='10033680'"
        )] == [("2021-02-03", "$ 2,147,591")]
        assert before == dict(conn.execute("SELECT sha256, result_json FROM extraction_cache"))


def test_partial_trail_archive_preserves_recap_and_needs_both_stages_for_new_bidders(conn):
    buyer = seed_buyers(conn)["trca"]
    _stage(conn, 7608)
    _old(conn, buyer, "RFPQ", "qualification", portal_url="existing")
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT report_url FROM agency_award").fetchone()[0] == _url(7608)
    _stage(conn, 6825)
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT COUNT(*) FROM agency_bid").fetchone()[0] == 6
    _stage(conn, 6530)
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT COUNT(*) FROM agency_bid").fetchone()[0] == 13
    assert _refs(conn)["RFPQ"]["portal_url"] == "existing"


def test_provincial_arrangements_and_next_item_trucks_stay_distinct(conn):
    buyer = seed_buyers(conn)["trca"]
    _stage(conn, 19420, 19429, 19465, 19466, 19544)
    _old(conn, buyer, "TENDER 15492", "propane_committee")
    _old(conn, buyer, "PROVINCE OF ONTARIO VOR TENDER 15492", "propane_motion")
    old = ("ADOPTION OF PROVINCIAL VENDOR OF RECORD ARRANGEMENT TENDER 15492 "
           "FOR SUPPLY AND DELIVERY OF BULK PROPANE RFP No. 10043769")
    db.upsert_row(conn, AgencySolicitation(buyer, "10042722", old, "awarded", source="trca_board"), overwrite=False)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert set(_refs(conn)) == {"10042722-01"}
        bids = conn.execute("SELECT * FROM agency_bid").fetchall()
        assert {b["bid_price_numeric"] for b in bids} == {309026.25, 323501, 598341}
        assert len(bids) == 3
        assert all(b["report_url"] == _url(19429) and b["hst_basis"] == "excluding" for b in bids)
        assert [tuple(r) for r in conn.execute(
            "SELECT supplier_name_raw, award_date, award_amount, report_url FROM agency_award"
        )] == [("Fines Ford Lincoln Sales and Service Ltd", "2025-10-24", "$309,026.25", _url(19544))]
    conn.execute("DELETE FROM background_pdf WHERE url IN (?,?)", (_url(19544), _url(19429)))
    backfill_from_extraction(conn, "trca")
    assert _refs(conn)["10042722-01"]["status"] is None
    assert not conn.execute("SELECT * FROM agency_award").fetchone()
    assert [r[0] for r in conn.execute("SELECT report_url FROM agency_bid")] == [_url(19466)] * 3


def test_partial_provincial_archive_never_removes_independent_or_linked_claims(conn):
    buyer = seed_buyers(conn)["trca"]
    _stage(conn, 19420, 19465, 20757)
    _old(conn, buyer, "20997", "fleet_motion")
    _old(conn, buyer, "TENDER 15492", "propane_committee", portal_url="existing")
    _old(conn, buyer, "PROVINCE OF ONTARIO VOR TENDER 15492", "propane_motion")
    backfill_from_extraction(conn, "trca")
    assert set(_refs(conn)) == {"20997", "TENDER 15492", "PROVINCE OF ONTARIO VOR TENDER 15492", "10044658"}
    _stage(conn, 19544, 20707)
    db.upsert_row(conn, AgencyAward(buyer, "20997", "Independent", source="trca_history"), overwrite=False)
    backfill_from_extraction(conn, "trca")
    assert set(_refs(conn)) == {"20997", "TENDER 15492", "10042722-01", "10044658"}
    assert _refs(conn)["TENDER 15492"]["portal_url"] == "existing"
    conn.execute("DELETE FROM agency_award WHERE source='trca_history' AND native_ref='20997'")
    backfill_from_extraction(conn, "trca")
    assert set(_refs(conn)) == {"TENDER 15492", "10042722-01", "10044658"}
    assert conn.execute("SELECT COUNT(*) FROM agency_award WHERE native_ref='10044658'").fetchone()[0] == 3


def test_corroborated_shared_costs_keep_unpriced_suppliers_and_retire_recaps(conn):
    buyer = seed_buyers(conn)["trca"]
    _stage(conn, 7129, 8105, 8549, 12376, 12377, 14223, 14998, 16646)
    for key in ("subscriptions", "it_2021", "it_2022", "fence"):
        _old(conn, buyer, review._prior_ref(key), key)
    _old(conn, buyer, "10034756", "it_extension")
    _old(conn, buyer, "10036565", "fence_extension")
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert _refs(conn)["10034756"]["title"] == "IT Research and Analysis Services"
        assert _refs(conn)["10036565"]["title"] == "Rental of Construction Fencing 2022"
        assert set(_refs(conn)) == {"10034756", "10036565", _url(14223) + "#38"}
        assert not conn.execute("SELECT * FROM agency_bid").fetchone()
        for ref, doc, expected in (
            ("10034756", 7129, {"Info-Tech Research Group", "Forrester Research Ltd.", "Gartner Canada Co."}),
            ("10036565", 12376, {"Modu‐Loc Fence Rentals", "Safeguard Perimeter Solutions"}),
        ):
            awards = conn.execute("SELECT * FROM agency_award WHERE native_ref=?", (ref,)).fetchall()
            assert {a["supplier_name_raw"] for a in awards} == expected
            assert all(a["award_amount"] is a["award_date"] is None and a["report_url"] == _url(doc)
                       for a in awards)


def test_uncorroborated_rosters_stay_at_their_report_slots_without_individual_prices(conn):
    seed_buyers(conn)
    _stage(conn, 7129, 8105, 12376, 14998)
    backfill_from_extraction(conn, "trca")
    assert set(_refs(conn)) == {_url(7129) + "#49", _url(12376) + "#9"}
    amounts = [r[0] for r in conn.execute("SELECT award_amount FROM agency_award")]
    assert amounts == [None] * 5
    _stage(conn, 16697)
    backfill_from_extraction(conn, "trca")
    assert set(_refs(conn)) == {_url(7129) + "#49", "10036565"}


def test_exact_generic_keys_require_a_live_replacement_and_preserve_neighbours(conn):
    buyer = seed_buyers(conn)["trca"]
    for ref, key in (("unknown", "unionville_minutes"), ("not stated", "investment"), ("RFP", "planning")):
        _old(conn, buyer, ref, key)
    _stage(conn, 4831, 5460, 6636, 12377, 14223)
    backfill_from_extraction(conn, "trca")
    assert {"unknown", "RFP", _url(4831) + "#2", _url(14223) + "#38"} <= set(_refs(conn))
    # Without the original approval, prefer the schedule that retains cents.
    assert _url(12377) + "#45" not in _refs(conn)
    assert [tuple(r) for r in conn.execute(
        "SELECT native_ref,award_amount_numeric FROM agency_award WHERE supplier_name_raw LIKE '%Burnside%'"
    )] == [(_url(14223) + "#38", 185516.04)]
    assert "not stated" not in _refs(conn)
    assert conn.execute("SELECT supplier_name_raw FROM agency_award WHERE native_ref=?",
                        (_url(5460) + "#11",)).fetchone()[0] == "KPMG"
    _stage(conn, 4637, 6826, 5944, 6091)
    backfill_from_extraction(conn, "trca")
    assert not {"unknown", "RFP", _url(4831) + "#2", _url(12377) + "#45", _url(14223) + "#38"} & set(_refs(conn))
    assert _refs(conn)["10034683"]["status"] is None
    assert conn.execute("SELECT supplier_name_raw FROM agency_award WHERE native_ref=?",
                        (_url(4637),)).fetchone()[0] == "Valdor Engineering Ltd."
    assert [tuple(r) for r in conn.execute(
        "SELECT native_ref,award_amount FROM agency_award WHERE supplier_name_raw LIKE '%Burnside%'"
    )] == [("10035248", "$185,516.04")]
    assert conn.execute("SELECT COUNT(*) FROM agency_bid WHERE native_ref='10035248'").fetchone()[0] == 5


def _facts(conn):
    return [
        {tuple(r) for r in conn.execute("SELECT native_ref," + columns + " FROM " + table)}
        for table, columns in (
            ("agency_solicitation", "title,status,posted_date,closing_date"),
            ("agency_bid", "bidder_name_raw,bid_price,report_url,result_stage,status"),
            ("agency_award", "supplier_name_raw,award_amount,report_url,award_date"),
        )
    ]


@pytest.mark.parametrize("pending", [
    4637, 6530, 6825, 6826, 7020, 7129, 8105, 8549, 12376, 12377, 14223, 14998, 19429, 19466,
])
def test_pending_primary_or_corroboration_keeps_the_same_reviewed_facts(conn, pending):
    seed_buyers(conn)
    _stage(conn, *review.DOCUMENTS)
    backfill_from_extraction(conn, "trca")
    before = _facts(conn)
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (_url(pending),))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert _facts(conn) == before


def test_pending_report_without_a_matching_prior_claim_needs_the_fallback(conn):
    buyer = seed_buyers(conn)["trca"]
    _stage(conn, 4637, 4831, 7129, 8105, 8549, 14223, 19429, 19466)
    for number in (4637, 14223, 19429):
        conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (_url(number),))
    db.upsert_row(conn, AgencyAward(buyer, _url(4637), "Unrelated", source="trca_board",
                                    report_url=_url(4637)), overwrite=False)
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT report_url FROM agency_award WHERE supplier_name_raw='Valdor Engineering Ltd.'"
                        ).fetchone()[0] == _url(4831)
    assert _url(7129) + "#49" in _refs(conn) and "10034756" not in _refs(conn)
    assert [r[0] for r in conn.execute("SELECT report_url FROM agency_bid")] == [_url(19466)] * 3


def test_pending_truck_vote_withdraws_only_that_award(conn):
    buyer = seed_buyers(conn)["trca"]
    _stage(conn, 19429, 19544)
    backfill_from_extraction(conn, "trca")
    assert _refs(conn)["10042722-01"]["status"] == "awarded"
    db.upsert_row(conn, AgencyAward(buyer, "OTHER", "Unrelated", source="trca_board",
                                    report_url=_url(19544)), overwrite=False)
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (_url(19544),))
    backfill_from_extraction(conn, "trca")
    assert _refs(conn)["10042722-01"]["status"] is None
    assert conn.execute("SELECT COUNT(*) FROM agency_bid").fetchone()[0] == 3
    assert [r[0] for r in conn.execute("SELECT native_ref FROM agency_award")] == ["OTHER"]

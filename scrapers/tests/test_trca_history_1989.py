"""The 1989 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(198156)
EXECUTIVE = review._url(198157)
OPENING = review._url(198162)
NEXT_AUTHORITY = review._url(211887)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_1989.toml"
    data = review._minute_books(filename)
    root = tmp_path / "agencies" / "trca_history"
    root.mkdir(parents=True)
    for doc, entry in data["documents"].items():
        body = f"%PDF-1.5\n{doc}".encode()
        entry["sha256"] = hashlib.sha256(body).hexdigest()
        (root / (entry["sha256"] + ".pdf")).write_bytes(body)
    monkeypatch.setattr(review, "_minute_books", {filename: data}.__getitem__)
    return tmp_path


def _call(conn, ref):
    return conn.execute("SELECT * FROM agency_solicitation WHERE native_ref=?", (ref,)).fetchone()


def _bids(conn, ref):
    return list(conn.execute("SELECT * FROM agency_bid WHERE native_ref=? ORDER BY id", (ref,)))


def _awards(conn, ref):
    return list(conn.execute("SELECT * FROM agency_award WHERE native_ref=? ORDER BY lot", (ref,)))


def test_1989_maintenance_retender_keeps_opening_prices_and_revised_totals(conn, books):
    review.import_year(conn, books, year=1989)
    ref = AUTHORITY + "#page=31"
    rows = _bids(conn, ref)
    assert Counter(b["report_url"] for b in rows) == {OPENING: 6, EXECUTIVE: 4}
    assert [b["bid_price"] for b in rows if b["bidder_name_raw"] == "Frank Duck Construction"] == [
        "190,149.", "$193,429",
    ]
    assert [(b["bidder_name_raw"], b["bid_price"]) for b in rows
            if b["bidder_name_raw"].startswith("J.W.")] == [
        ("J.W. Greeen Construction", "145,000."), ("J.W. Green Const.Mgt.Ltd.", "157,600"),
    ]
    award, = _awards(conn, ref)
    assert "funding" in award["lot"] and award["report_url"] == AUTHORITY
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Frank Duck Construction", "$193,429", "1989-03-31",
    )


def test_1989_waterfront_monitoring_excludes_no_bids_and_blank_entries(conn, books):
    review.import_year(conn, books, year=1989)
    assert [(b["bidder_name_raw"], b["bid_price"]) for b in _bids(conn, "RMS89-02")] == [
        ("Beak Consultants", "$54,034.80"), ("McLaren Plansearch Ltd.", "$42,864.00"),
    ]
    award, = _awards(conn, "RMS89-02")
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "MacLaren Plansearch Incorporated", "$42,864.00", "1989-04-28",
    )


def test_1989_bellamy_armour_preserves_the_ton_and_tonne_rates(conn, books):
    review.import_year(conn, books, year=1989)
    rows = _bids(conn, "ED-04-89")
    assert Counter(b["price_header"] for b in rows) == {
        "Unit price per ton": 1, "Unit price per tonne": 4, "Total": 5,
    }
    assert [b["bid_price"] for b in rows if b["bidder_name_raw"] == "United Aggregates Ltd."] == [
        "20.05", "88,380.40",
    ]
    assert not _bids(conn, "ED89-04")
    award, = _awards(conn, "ED-04-89")
    assert award["award_amount"] == "$83,760.00" and award["supplier_name_raw"] == "Nelson Aggregates Company"


def test_1989_bulldozer_quotes_include_both_hourly_rates_and_estimated_totals(conn, books):
    review.import_year(conn, books, year=1989)
    rows = _bids(conn, "ED89-10")
    assert len(rows) == 10 and all(b["report_url"] == OPENING for b in rows)
    assert [b["bid_price"] for b in rows if b["bidder_name_raw"] == "Hallahan Excavating Inc."] == [
        "44.50", "44,500.",
    ]
    award, = _awards(conn, "ED89-10")
    assert award["supplier_name_raw"] == "L. Hallahan Excavating Inc."
    assert "$44.50" in award["lot"] and award["award_date"] == "1989-04-28"


def test_1989_stone_records_the_joint_schedule_and_each_budget_once(conn, books):
    review.import_year(conn, books, year=1989)
    refs = ["ED89-06", "ED89-07", "ED89-08"]
    assert [len(_bids(conn, ref)) for ref in refs] == [13, 12, 0]
    assert all("ED89-07" in b["lot"] and "ED89-08" in b["lot"] for b in _bids(conn, refs[1]))
    assert all(key in _call(conn, refs[2])["title"] for key in refs[:2])
    awards = [a for ref in refs for a in _awards(conn, ref)]
    assert [a["award_amount"] for a in awards] == ["$120,000", "$70,000"]
    assert all(all(key in a["lot"] for key in refs) for a in awards)
    assert "$18.20" in awards[0]["lot"] and "$15.50" in awards[1]["lot"]
    assert all(a["award_date"] == "1989-05-19" for a in awards)


def test_1989_marine_drive_gravel_keeps_the_lower_unselected_price(conn, books):
    review.import_year(conn, books, year=1989)
    rows = _bids(conn, "ED89-09")
    assert Counter(b["lot"] for b in rows) == {"Tandem": 7, "Trailer": 6}
    assert [b["bid_price"] for b in rows if b["bidder_name_raw"] == "Harler Sand & Gravel Ltd."] == [
        "5.70", "5.70.",
    ]
    winner, = [b for b in rows if b["status"] == "compliant"]
    assert winner["lot"] == "Trailer" and winner["bid_price"] == "5.75"
    award, = _awards(conn, "ED89-09")
    assert award["supplier_name_raw"] == winner["bidder_name_raw"] == "Condor Aggregates"
    assert award["award_amount"] == "$49,450"


def test_1989_van_and_pickup_use_the_actual_opening_sheets(conn, books):
    review.import_year(conn, books, year=1989)
    van, = _bids(conn, "FOD89-33")
    assert van["bidder_name_raw"] == "Northtown Ford Sales" and van["bid_price"] == "$18,337.87"
    rows = _bids(conn, "FOD89-34")
    assert [(b["bid_price"], b["lot"]) for b in rows[:2]] == [
        ("$17,757.37", "MTRCA colours"), ("$15,813.37", "Similar colour"),
    ]
    assert rows[3]["bidder_name_raw"] == "Westowne Mazda" and rows[3]["status"] == "non_compliant"
    assert all(b["status"] == "compliant" for b in rows[:3])
    first, = _awards(conn, "FOD89-33")
    second, = _awards(conn, "FOD89-34")
    assert first["award_date"] is second["award_date"] is None
    assert second["supplier_name_raw"] == "Islington Nissan" and second["award_amount"] == "$14,591.70"


def test_1989_washroom_buildings_keep_separate_prices_and_authority_decisions(conn, books):
    review.import_year(conn, books, year=1989)
    for page, supplier, amount in (
        (94, "Ron Wilson Construction Limited", "$139,200"),
        (95, "Jenkins Alan Associates Limited", "$105,548"),
    ):
        ref = AUTHORITY + f"#page={page}"
        rows = _bids(conn, ref)
        assert len(rows) == 4 and all(b["report_url"] == OPENING for b in rows)
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount"]) == (supplier, amount)
        assert award["report_url"] == AUTHORITY and award["award_date"] == "1989-07-28"
    assert [b["bid_price_numeric"] for b in rows[:2]] == [105550, 105548]


def test_1989_dixie_and_rotary_park_referrals_do_not_identify_awards(conn, books):
    review.import_year(conn, books, year=1989)
    for ref, first, last in (
        ("ED89-11", "$19.84", "18.40"),
        ("ED89-03", "$22,193.00", "22,890.00"),
        ("ED89-12", "$16,830.00", "18,009.53"),
    ):
        rows = _bids(conn, ref)
        assert len(rows) == 4 and all(b["report_url"] == OPENING for b in rows)
        assert rows[0]["bid_price"] == first and rows[-1]["bid_price"] == last
        assert not _awards(conn, ref)
    assert {b["price_header"] for b in _bids(conn, "ED89-11")} == {"Unit price per tonne"}
    east = _bids(conn, "ED89-02")
    assert len(east) == 5 and east[1]["bidder_name_raw"] == "D. Crupi & Sons Ltd.pany"
    award, = _awards(conn, "ED89-02")
    assert (award["supplier_name_raw"], award["award_date"], award["award_amount"]) == (
        "D. Crupi and Sons Limited", "1989-09-15", "$45,765",
    )


def test_1989_report_seven_distinguishes_february_votes_from_staff_awards(conn, books):
    review.import_year(conn, books, year=1989)
    for suffix, bidders in ((1, 4), (4, 3), (5, 3), (6, 3), (7, 3), (8, 5), (11, 7), (14, 5)):
        ref = f"FOD90-{suffix:02}"
        rows = _bids(conn, ref)
        assert len(rows) == bidders and all(b["report_url"] == OPENING for b in rows)
        assert all(b["status"] == "not_stated" for b in rows)
        award, = _awards(conn, ref)
        assert award["award_date"] is None and award["report_url"] == EXECUTIVE
    assert _bids(conn, "FOD90-07")[-1]["bid_price"] == "9,969.08"
    assert _awards(conn, "FOD90-07")[0]["award_amount"] == "$9,969.68"
    assert _bids(conn, "FOD90-14")[-1]["bid_price"] == "20,557.80 + lic."
    assert _awards(conn, "FOD90-14")[0]["lot"] == "Plus licence"
    for suffix, count, amount in ((3, 3, 37673.92), (10, 10, 60309.76), (12, 5, 32353.84)):
        ref = f"FOD90-{suffix:02}"
        rows = _bids(conn, ref)
        assert len(rows) == count and [b["status"] for b in rows].count("compliant") == 1
        award, = _awards(conn, ref)
        assert award["award_date"] == "1990-02-09" and award["award_amount_numeric"] == amount


def test_1989_workboat_records_both_noncompliant_offers_and_winning_bid(conn, books):
    review.import_year(conn, books, year=1989)
    rows = _bids(conn, "FOD90-17")
    assert [b["status"] for b in rows] == ["non_compliant", "non_compliant", "compliant"]
    assert rows[0]["bid_price"] == "81,000.00 + tax" and rows[0]["bid_price_numeric"] is None
    award, = _awards(conn, "FOD90-17")
    assert (award["supplier_name_raw"], award["award_amount_numeric"], award["award_date"]) == (
        "Hike Metal Products Ltd.", 83020.56, "1990-02-09",
    )


def test_1989_report_eight_traces_dump_truck_to_the_next_executive_book(conn, books):
    review.import_year(conn, books, year=1989)
    rows = _bids(conn, "FOD90-02")
    assert len(rows) == 3 and rows[2]["bidder_name_raw"] == "Pine Tree Lincoln Mercury"
    assert rows[2]["report_url"] == OPENING and rows[2]["status"] == "compliant"
    award, = _awards(conn, "FOD90-02")
    assert award["report_url"] == review._url(211890)
    assert (award["supplier_name_raw"], award["award_amount_numeric"], award["award_date"]) == (
        "Pine Tree Mercury Sales", 30265.26, "1990-03-09",
    )


def test_1989_equipment_keeps_the_only_named_reply_and_two_tractor_options(conn, books):
    review.import_year(conn, books, year=1989)
    ref = EXECUTIVE + "#page=16"
    bid, = _bids(conn, ref)
    assert bid["bidder_name_raw"] == "Sartor & Susin" and bid["bid_price"] is None
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "Sartor & Susin Limited" and award["award_amount"] is None
    rows = _bids(conn, "FOD89-27")
    assert len(rows) == 6 and rows[0]["status"] == "non_compliant"
    assert all(b["status"] == "compliant" for b in rows[1:])
    assert [(b["lot"], b["bid_price"]) for b in rows if b["bidder_name_raw"] == "Don Vallance Equipment"] == [
        ("#1", "22,518.00"), ("#2", "26,271.00"),
    ]
    award, = _awards(conn, "FOD89-27")
    assert (award["supplier_name_raw"], award["award_amount_numeric"], award["award_date"]) == (
        "Nobleton Farm Service Ltd.", 21546, "1989-03-10",
    )


def test_1989_amenity_study_is_one_team_and_one_conditional_share(conn, books):
    review.import_year(conn, books, year=1989)
    ref = AUTHORITY + "#page=76"
    bid, = _bids(conn, ref)
    assert bid["report_url"] == EXECUTIVE and bid["bid_price"] is None
    assert bid["bidder_name_raw"] == "Philip Weinstein team"
    award, = _awards(conn, ref)
    assert award["report_url"] == AUTHORITY and award["award_date"] == "1989-06-23"
    assert award["supplier_name_raw"].startswith("Philip Weinstein and Associates, Brad Johnson")
    assert award["supplier_name_raw"].endswith("Stephen Chait Consultants Ltd.")
    assert "Humber Bay East Park" in award["lot"] and award["award_amount_numeric"] == 50000


def test_1989_only_named_study_proposals_count_and_ceilings_stay_on_the_decisions(conn, books):
    review.import_year(conn, books, year=1989)
    for page, name, cap in ((98, "Harman and Associates", 51500), (192, "Walker Wright Young Associates Ltd.", 17500)):
        ref = EXECUTIVE + f"#page={page}"
        bid, = _bids(conn, ref)
        assert bid["bidder_name_raw"] == name and bid["bid_price"] is None
        award, = _awards(conn, ref)
        assert award["supplier_name_raw"] == name and award["award_amount_numeric"] == cap


def test_1989_bluffers_final_documents_keep_their_1991_decision(conn, books):
    review.import_year(conn, books, year=1989)
    ref = EXECUTIVE + "#page=99"
    rows = _bids(conn, ref)
    assert [b["bid_price_numeric"] for b in rows] == [28935, 50150, 61000]
    assert all(b["report_url"] == EXECUTIVE for b in rows)
    original, follow_up = sorted(_awards(conn, ref), key=lambda a: a["award_date"])
    assert (original["supplier_name_raw"], original["award_amount"], original["award_date"]) == (
        "Moon-Matz & Associates Ltd.", "$28,935", "1989-07-07",
    )
    assert original["report_url"] == EXECUTIVE and follow_up["report_url"] == review._url(211754)
    assert "Bluffers Park" in follow_up["lot"]
    assert (follow_up["supplier_name_raw"], follow_up["award_amount"], follow_up["award_date"]) == (
        "Moon-Matz Limited", "$7,000", "1991-03-08",
    )


def test_1989_carmel_and_sylvan_studies_preserve_the_printed_amounts(conn, books):
    review.import_year(conn, books, year=1989)
    carmel, sylvan = [EXECUTIVE + f"#page={p}" for p in (100, 101)]
    assert [b["bid_price_numeric"] for b in _bids(conn, carmel)] == [19995, 24600, 28450]
    assert [b["bid_price_numeric"] for b in _bids(conn, sylvan)] == [14121, 21275, 22940]
    assert _awards(conn, carmel)[0]["award_amount"] == "$19,955"
    assert _awards(conn, sylvan)[0]["award_amount"] == "$14,121"


def test_1989_eastern_beaches_retains_three_options_and_four_totals(conn, books):
    review.import_year(conn, books, year=1989)
    ref = EXECUTIVE + "#page=134"
    rows = _bids(conn, ref)
    assert len(rows) == 11 and sum(b["lot"] == "Base" for b in rows) == 4
    assert [b["bid_price"] for b in rows if b["lot"] == "Total"] == [
        "$34,400.00", "$35,000.00", "$35,000.00", "$35,000.00.",
    ]
    assert [(b["lot"], b["bid_price"]) for b in rows if b["lot"].startswith("Optional")] == [
        ("Optional additional drawing", "$650.00"),
        ("Optional additional workshop", "$3,000.00"),
        ("Optional additional workshop", "$5,000.00"),
    ]
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "Sandwell Swan Wooster Inc."
    assert award["award_amount_numeric"] == 34400 and award["award_date"] == "1989-08-25"


def test_1989_reviewers_select_the_hydrology_and_paving_suppliers_above_low_offer(conn, books):
    review.import_year(conn, books, year=1989)
    ref = EXECUTIVE + "#page=149"
    assert [b["bid_price"] for b in _bids(conn, ref)] == ["$97,000.00", "87,000.00", "117,500.00", "113,000.00."]
    assert _awards(conn, ref)[0]["award_amount_numeric"] == 97000
    wetland = EXECUTIVE + "#page=150"
    assert [b["bid_price_numeric"] for b in _bids(conn, wetland)] == [12975, 14198, 18800]
    assert _awards(conn, wetland)[0]["award_amount_numeric"] == 12975
    paving = _bids(conn, "FOD89-38")
    assert [b["bid_price"] for b in paving] == ["$16,560.", "17,770."]
    assert all(b["status"] == "not_stated" for b in paving)
    award, = _awards(conn, "FOD89-38")
    assert (award["supplier_name_raw"], award["award_amount_numeric"]) == ("Mancuso Paving Limited", 17770)


def test_1989_grey_abbey_studies_keep_the_two_design_lots(conn, books):
    review.import_year(conn, books, year=1989)
    ref = AUTHORITY + "#page=75"
    rows = _bids(conn, ref)
    assert Counter(b["lot"] for b in rows) == {"Coastal design": 4, "Geotechnical design": 3}
    assert all(b["report_url"] == EXECUTIVE for b in rows)
    assert rows[0]["bidder_name_raw"] == "Atria Engineering Hydraulics Inc."
    assert rows[-1]["bid_price_numeric"] == 81700
    awards = _awards(conn, ref)
    assert [(a["supplier_name_raw"], a["award_amount_numeric"]) for a in awards] == [
        ("Atria Engineering Hydraulics Ltd.", 16080), ("Terraprobe Limited", 28320),
    ]
    assert all(a["report_url"] == AUTHORITY and a["award_date"] == "1989-06-23" for a in awards)


def test_1989_accounting_separates_the_issued_rfi_and_three_rfp_responses(conn, books):
    review.import_year(conn, books, year=1989)
    rfi = EXECUTIVE + "#page=206"
    assert _call(conn, rfi)["posted_date"] == "1989-05-12" and _call(conn, rfi)["closing_date"] is None
    assert not _bids(conn, rfi) and not _awards(conn, rfi)
    ref = AUTHORITY + "#page=152"
    assert _call(conn, ref)["posted_date"] == "1989-08-18" and _call(conn, ref)["closing_date"] is None
    rows = _bids(conn, ref)
    assert Counter(b["bidder_name_raw"] for b in rows) == {
        "Bull Hn Information Systems": 2, "Chassels/NCR": 2, "STM Systems Corporation": 2,
    }
    assert [b["bid_price_numeric"] for b in rows if b["lot"] == "Acquisition"] == [133722, 148000, 455161]
    assert [b["bid_price_numeric"] for b in rows if "maintenance" in b["lot"]] == [13950, 11602, 43382]
    assert all(b["report_url"] == EXECUTIVE for b in rows)
    award, = _awards(conn, ref)
    assert award["award_date"] == "1989-12-08" and award["report_url"] == AUTHORITY
    assert "references" in award["lot"]
    assert (award["supplier_name_raw"], award["award_amount_numeric"]) == ("Chassels Computer Systems Inc.", 160000)


def test_1989_banking_includes_the_late_proposal_and_keeps_service_periods_separate(conn, books):
    review.import_year(conn, books, year=1989)
    ref = NEXT_AUTHORITY + "#page=12"
    call = _call(conn, ref)
    assert (call["posted_date"], call["closing_date"]) == ("1989-12-04", "1989-12-21")
    rows = _bids(conn, ref)
    assert [(b["bid_price"], b["status"]) for b in rows] == [
        ("$1,220", "non_compliant"), ("$750.", "compliant"), ("$9,000.", "compliant"),
    ]
    assert rows[0]["bidder_name_raw"] == "The National Bank of Canada"
    assert [b["lot"] for b in rows] == ["Monthly service charges"] * 2 + ["Annual service charges"]
    assert all(b["report_url"] == EXECUTIVE for b in rows)
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "The Royal Bank of Canada" and award["award_amount"] is None
    assert award["report_url"] == NEXT_AUTHORITY and award["award_date"] == "1990-02-23"


def test_1989_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-1989"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 45, "agency_bid": 212, "agency_award": 42}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 212 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 177
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 168
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 6


@pytest.mark.parametrize("doc", ["198162", "198156", "198157", "211754", "211887", "211890"])
def test_1989_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_1989.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=1989)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

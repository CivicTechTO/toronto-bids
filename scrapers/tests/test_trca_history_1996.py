"""The 1996 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(211820)
EXECUTIVE = review._url(211822)
OPENING = review._url(211838)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_1996.toml"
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


def test_1996_facilities_openings_omit_non_quotes_and_leave_referrals_open(conn, books):
    review.import_year(conn, books, year=1996)
    for ref, prices in (
        ("FOD96-08", ["$60,018.50", "$58,765.00", "$67,199.10", "$58,234.85", "$61,033.64", "$69,213.90"]),
        ("FOD96-09", ["$40,968.07", "$34,429.85", "$33,637.50"]),
        ("FOD96-12", ["$27,579.30", "$27,456.25"]),
    ):
        bids = _bids(conn, ref)
        assert [b["bid_price"] for b in bids] == prices
        assert all(b["report_url"] == OPENING and b["status"] == "not_stated" for b in bids)
        assert _call(conn, ref)["closing_date"] is None
        assert not _awards(conn, ref)
    syrup, = _bids(conn, "FOD96-20")
    assert (syrup["bidder_name_raw"], syrup["bid_price"], syrup["status"]) == (
        "Robinson Maple Products", "$36,900", "compliant",
    )
    award, = _awards(conn, "FOD96-20")
    assert (award["award_amount"], award["award_date"], award["report_url"]) == (
        "$36,900.00", "1996-06-14", EXECUTIVE,
    )


def test_1996_mill_painting_distinguishes_prices_by_warranty(conn, books):
    review.import_year(conn, books, year=1996)
    offers = _bids(conn, "FOD96-17")
    assert [b["bid_price"] for b in offers] == [
        "$7,500.00", "$14,800.00", "$14,410.76", "$16,692.00", "$69,015.00",
    ]
    assert len({b["bidder_name_raw"] for b in offers}) == 4
    assert [b["lot"] for b in offers[:2]] == ["5-year warranty", "10-year warranty"]
    award, = _awards(conn, "FOD96-17")
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Artistic Design Decorators Ltd.", "$14,800", "1996-05-10",
    )


def test_1996_heavy_rental_keeps_reviewed_rates_once(conn, books):
    review.import_year(conn, books, year=1996)
    rates = _bids(conn, "ES96-05")
    assert len(rates) == 45 and len({b["lot"] for b in rates}) == 12
    assert all(b["report_url"] == EXECUTIVE and b["price_header"] == "Rate per hour" for b in rates)
    assert Counter(b["bidder_name_raw"] for b in rates) == {
        "Sartor & Susin": 12, "Canadian Conduit": 12, "Elirpa Construction": 10,
        "J. McLaughlin Inc.": 5, "Meco Demolition": 3, "Brock Construction": 3,
    }
    assert [b["bid_price"] for b in rates if b["bidder_name_raw"] == "Canadian Conduit"] == [
        "$106.95", "$69.90", "$157.90", "$239.90", "$85.30", "$98.20",
        "$112.65", "$157.75", "$100.25", "$148.80", "$108.20", "$158.70",
    ]
    result, = _awards(conn, "ES96-05")
    assert (result["supplier_name_raw"], result["award_amount"], result["award_date"]) == (
        "Sartor and Susin Limited", None, "1996-05-10",
    )


def test_1996_records_tender_has_five_prices_and_one_original_reference(conn, books):
    review.import_year(conn, books, year=1996)
    bids = _bids(conn, "MIS-01/96")
    assert [b["bid_price"] for b in bids] == [
        "$54,100.00", "$27,600.00", "$28,043.90", "$50,112.00", "$26,431.43",
    ]
    assert all(b["report_url"] == OPENING for b in bids)
    assert bids[-1]["bidder_name_raw"] == "Zasio Enterprises Inc."
    assert _call(conn, "IS-01/96") is None
    award, = _awards(conn, "MIS-01/96")
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Microdea Inc.", "$27,600", "1996-05-10",
    )


def test_1996_brick_works_keeps_price_revisions_and_first_phase_approvals(conn, books):
    review.import_year(conn, books, year=1996)
    for ref, count, revised, supplier, price in (
        ("ES96-06", 9, ["$518,233", "$429,227"], "Canadian Building Restoration", "$374,460"),
        ("ES96-07", 2, ["$162,313", "$173,050"], "Greenspoon Bros. Ltd.", "$113,208"),
        ("ES96-10", 4, ["$476,300"], "M & G Steel Ltd.", "$348,800"),
    ):
        bids = _bids(conn, ref)
        assert len(bids) == count + len(revised)
        assert all(b["report_url"] == OPENING for b in bids[:count])
        assert all(b["result_stage"] == "Tender opening" for b in bids[:count])
        assert [b["bid_price"] for b in bids[count:]] == revised
        assert all(b["report_url"] == EXECUTIVE for b in bids[count:])
        assert all(b["result_stage"] == "Revised quotation" for b in bids[count:])
        award, = _awards(conn, ref)
        assert (award["lot"], award["supplier_name_raw"], award["award_amount"]) == (
            "First phase", supplier, price,
        )
        assert (award["award_date"], award["report_url"]) == ("1996-05-31", AUTHORITY)
    masonry = _bids(conn, "ES96-06")
    assert [b["bid_price"] for b in masonry if b["lot"] == "Cleaning"] == [
        "$62,586", "$210,000", "$212,492.76",
    ]
    demolition = _bids(conn, "ES96-07")
    assert [b["bidder_name_raw"] for b in demolition] == [
        "Greenspoon Demolitian", "Vic Priestley Demolition", "Greenspoon Bros.", "Vic Priestly Demolition",
    ]
    assert not any(b["status"] == "disqualified" for b in _bids(conn, "ES96-10"))


def test_1996_scaffolding_periods_and_elevator_approval(conn, books):
    review.import_year(conn, books, year=1996)
    ref = EXECUTIVE + "#page=162"
    bids = _bids(conn, ref)
    assert [b["bid_price"] for b in bids] == ["$92,620", "$116,054", "$277,122", "$90,497", "$290,986"]
    assert [b["lot"] for b in bids] == ["1 month", "1 month", "3 months", "1 month", "6 months"]
    scaffold, = _awards(conn, ref)
    assert (scaffold["award_amount"], scaffold["award_date"], scaffold["lot"]) == (
        "$71,924", "1996-05-31", "First phase",
    )
    elevator = _bids(conn, "ES96-11")
    assert [b["bid_price"] for b in elevator] == ["$38,800", "$36,300", "$34,000", "$39,842"]
    assert [b["status"] for b in elevator] == ["not_stated", "not_stated", "compliant", "not_stated"]
    otis, = _awards(conn, "ES96-11")
    assert (otis["supplier_name_raw"], otis["award_amount"], otis["award_date"]) == (
        "Otis Elevator", "$34,000.00", "1996-05-10",
    )


def test_1996_east_point_retains_nine_tenders_beyond_the_four_reviewed_prices(conn, books):
    review.import_year(conn, books, year=1996)
    bids = _bids(conn, "ES96-03")
    assert [b["bid_price"] for b in bids] == [
        "$248,049.54", "$140,442.21", "$120,278.28", "$162,438.84", "$125,171.60",
        "$450,746.93", "$165,975.10", "$161,284.82", "$170,210.25",
    ]
    assert all(b["report_url"] == OPENING and b["status"] == "compliant" for b in bids)
    award, = _awards(conn, "ES96-03")
    assert (award["supplier_name_raw"], award["award_amount"]) == ("Drainstar Contracting Limited", "$120,278.28")
    assert (award["award_date"], award["report_url"]) == ("1996-07-26", AUTHORITY)


def test_1996_may_building_reports_keep_quoted_and_authorized_scopes(conn, books):
    review.import_year(conn, books, year=1996)
    electric = EXECUTIVE + "#page=209"
    roofing = EXECUTIVE + "#page=211"
    forming = EXECUTIVE + "#page=222"
    assert [b["bid_price"] for b in _bids(conn, electric)] == ["$435,450", "$427,300", "$433,490", "$370,000"]
    assert [b["bid_price"] for b in _bids(conn, roofing)] == [
        "$268,685.00", "$274,790.00", "$238,096.00", "$280,551.00",
    ]
    for ref, price in ((electric, "$370,000"), (roofing, "$225,977")):
        award, = _awards(conn, ref)
        assert (award["award_amount"], award["award_date"], award["report_url"]) == (
            price, "1996-06-28", AUTHORITY,
        )
    assert [(b["bid_price"], b["status"]) for b in _bids(conn, forming)] == [
        ("$48,960", "not_stated"), ("$45,312", "disqualified"),
    ]
    concrete, = _awards(conn, forming)
    assert (concrete["award_amount"], concrete["award_date"], concrete["report_url"]) == (
        "$48,960", "1996-06-14", EXECUTIVE,
    )


def test_1996_wood_windows_and_site_services_are_distinct_despite_the_reused_number(conn, books):
    review.import_year(conn, books, year=1996)
    windows = _bids(conn, "ES96-16")
    assert [b["bid_price"] for b in windows] == ["$105,476", "$142,980", "$100,959"]
    assert all(b["result_stage"] == "Revised quotation" for b in windows)
    window, = _awards(conn, "ES96-16")
    assert (window["supplier_name_raw"], window["award_amount"], window["award_date"]) == (
        "WindowCraft", "$112,959", "1996-08-30",
    )
    ref = EXECUTIVE + "#page=336"
    site = _bids(conn, ref)
    assert [b["bid_price"] for b in site] == [
        "$164,020", "$122,500", "$124,474", "$213,900", "$167,640", "$166,800", "$65,182.00", "$88,200.00",
    ]
    assert [b["result_stage"] for b in site] == ["Tender opening"] * 6 + ["Revised quotation"] * 2
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Bess-Con Construction", "$65,182.00", "1996-10-11",
    )
    assert award["report_url"] == EXECUTIVE and award["lot"] == "Post-tender addendum"


def test_1996_metals_mechanical_and_drywall_keep_opening_evidence(conn, books):
    review.import_year(conn, books, year=1996)
    metals = _bids(conn, "ES96-17")
    assert len(metals) == 5 and metals[4]["bid_price"] == "$104,882"
    assert [b["status"] for b in metals[:2]] == ["compliant", "non_compliant"]
    railing, = _awards(conn, "ES96-17")
    assert (railing["award_amount"], railing["award_date"]) == ("$75,000", "1996-08-16")
    mechanical = _bids(conn, "ES96-18")
    assert [b["bid_price"] for b in mechanical] == ["$256,700", "$461,200", "$388,000", "$322,850"]
    assert mechanical[-1]["bidder_name_raw"] == "S.I. Gutman Ink"
    adelt, = _awards(conn, "ES96-18")
    assert (adelt["award_amount"], adelt["award_date"]) == ("$256,700", "1996-08-30")
    ref = EXECUTIVE + "#page=466"
    drywall = _bids(conn, ref)
    assert [b["bid_price"] for b in drywall if b["status"] == "disqualified"] == ["$68,890", "$70,787"]
    assert all(b["report_url"] == OPENING for b in metals + mechanical + drywall)
    presot, = _awards(conn, ref)
    assert (presot["award_amount"], presot["award_date"]) == ("$65,990.00", "1996-10-11")


def test_1996_brick_works_paving_and_forming_use_separate_reports(conn, books):
    review.import_year(conn, books, year=1996)
    paving = EXECUTIVE + "#page=408"
    forming = EXECUTIVE + "#page=409"
    assert [b["bid_price"] for b in _bids(conn, paving)] == [
        "$36,315", "$65,365", "$53,800", "$62,759",
    ]
    assert [b["bid_price"] for b in _bids(conn, forming)] == ["$103,899", "$67,100", "$58,525"]
    for ref, firm, total in (
        (paving, "Alex Landscaping Limited", "$36,315.00"),
        (forming, "Somerville Construction", "$58,525"),
    ):
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
            firm, total, "1996-09-06",
        )


def test_1996_east_point_quotations_preserve_the_pre_correction_amount(conn, books):
    review.import_year(conn, books, year=1996)
    ref = EXECUTIVE + "#page=410"
    bids = _bids(conn, ref)
    assert [b["bid_price"] for b in bids] == [
        "$74,474.14", "$77,269.52", "$84,968.70", "$89,773.00", "$99,893.06", "$144,518.20",
    ]
    assert bids[2]["bidder_name_raw"] == "Anpro Excavating and Grading"
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Anpro Excavating and Grading Limited", "$68,116.20", "1996-09-06",
    )


def test_1996_waterfront_monitoring_keeps_five_lab_prices(conn, books):
    review.import_year(conn, books, year=1996)
    bids = _bids(conn, "RS 96-LAB")
    assert [b["bid_price"] for b in bids] == [
        "$52,339.05", "$52,136.82", "$45,132.60", "$40,198.83", "$35,257.57",
    ]
    assert bids[-1]["status"] == "compliant"
    award, = _awards(conn, "RS 96-LAB")
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Philip Analytical Services Corporation", "$35,257.57", "1996-09-06",
    )


def test_1996_off_site_sewer_and_water_has_a_separate_contract(conn, books):
    review.import_year(conn, books, year=1996)
    ref = EXECUTIVE + "#page=584"
    bids = _bids(conn, ref)
    assert [b["bid_price"] for b in bids] == ["$225,254.00", "$164,532.50", "$288,180.00", "$247,677.00"]
    assert all(b["report_url"] == EXECUTIVE for b in bids)
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Drainstar Contracting Ltd.", "$199,532.50", "1996-12-20",
    )
    assert award["report_url"] == AUTHORITY


def test_1996_quarry_unit_prices_keep_the_nine_contracts_separate(conn, books):
    review.import_year(conn, books, year=1996)
    schedule = {
        19: ["$17.68", "$15.85", "$23.33"],
        20: ["$26.00", "$35.50"],
        21: ["$17.68", "$13.50", "$22.04"],
        22: ["$26.00", "$34.00"],
        23: ["$17.68", "$13.50", "$16.68", "$22.04"],
        24: ["$26.00", "$34.00"],
        25: ["$26.00", "$38.50", "$28.36", "$45.40"],
        26: ["$14.56", "$12.60", "$15.08", "$17.86"],
        27: ["$26.00", "$33.75"],
    }
    for number, prices in schedule.items():
        rows = _bids(conn, f"ES96-{number}")
        assert [row["bid_price"] for row in rows] == prices
        assert all(row["report_url"] == EXECUTIVE for row in rows)
    assert _bids(conn, "ES96-25")[-1]["bidder_name_raw"] == "UPPER CANADA STONE CO."
    assert _bids(conn, "ES96-26")[-1]["bidder_name_raw"] == "UNITED AGGREGATES"
    assert not _awards(conn, "ES96-25") and not _awards(conn, "ES96-26")


def test_1996_quarry_totals_follow_authority_and_executive_decisions(conn, books):
    review.import_year(conn, books, year=1996)
    decisions = {
        19: "$23,775.00", 20: "$104,000.00", 21: "$47,250.00", 22: "$130,000.00",
        23: "$32,400.00", 24: "$33,800.00", 27: "$78,000.00",
    }
    for number, total in decisions.items():
        award, = _awards(conn, f"ES96-{number}")
        assert award["award_amount"] == total
        assert award["report_url"] == (AUTHORITY if number <= 22 else EXECUTIVE)
        assert award["award_date"] == ("1996-09-27" if number <= 22 else "1996-09-06")


def test_1996_soil_rates_and_approved_totals_keep_distinct_names(conn, books):
    review.import_year(conn, books, year=1996)
    for ref, bidder, rate, supplier, total in (
        (
            "ES96-33", "Active Excavating and Grading Limited", "$32",
            "Active Excavating and Contracting (1985) Limited", "$43,200",
        ),
        ("ES96-30", "Laidlaw Waste Systems Limited", "$34.00", "Laidlaw Waste Systems Limited", "$44,200"),
    ):
        bid, = _bids(conn, ref)
        assert (bid["bidder_name_raw"], bid["bid_price"]) == (bidder, rate)
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
            supplier, total, "1996-10-11",
        )
    assert [b["bid_price"] for b in _bids(conn, "ES96-28")] == ["$86,978.31", "$67,945.00", "$58,181.25"]
    bridge, = _awards(conn, "ES96-28")
    assert (bridge["supplier_name_raw"], bridge["award_amount"]) == ("Somerville Construction", "$58,181.25")


def test_1996_coastal_options_and_highland_mapping_proposals(conn, books):
    review.import_year(conn, books, year=1996)
    mapping = EXECUTIVE + "#page=469"
    coast = EXECUTIVE + "#page=471"
    assert [b["bid_price"] for b in _bids(conn, mapping)] == ["$57,750.", "$43,250.", "$44,500."]
    highland, = _awards(conn, mapping)
    assert (highland["supplier_name_raw"], highland["award_amount"]) == (
        "Marshall Macklin Monaghan Ltd.", "$43,250.00",
    )
    rows = _bids(conn, coast)
    assert [b["bid_price"] for b in rows] == ["$21,400", "$28,526", "$22,721", "$27,097"]
    assert [b["lot"] for b in rows[2:]] == ["Option 1", "Option 2"]
    assert all(b["bidder_name_raw"] == "W.F. Baird & Associates" for b in rows[2:])
    assert rows[2]["status"] == "compliant"
    award, = _awards(conn, coast)
    assert (award["lot"], award["award_amount"], award["award_date"]) == ("Option 2", "$27,096.98", "1996-10-11")


def test_1996_pottery_road_field_and_armourstone_have_separate_ceilings(conn, books):
    review.import_year(conn, books, year=1996)
    ref = EXECUTIVE + "#page=525"
    rows = _bids(conn, ref)
    assert [b["bid_price"] for b in rows] == ["$26.00", "$29.85", "$31.00", "$32.00", "$36.40"]
    assert len({b["lot"] for b in rows}) == 2
    awards = _awards(conn, ref)
    assert [(a["supplier_name_raw"], a["award_amount"]) for a in awards] == [
        ("Nelson Aggregates", "$31,000"), ("J.C. Rock Limited", "$31,200."),
    ]
    assert all(a["report_url"] == AUTHORITY and a["award_date"] == "1996-11-22" for a in awards)


def test_1996_sand_delivery_rates_are_only_the_four_returned_quotes(conn, books):
    review.import_year(conn, books, year=1996)
    ref = EXECUTIVE + "#page=647"
    rows = _bids(conn, ref)
    assert [b["bid_price"] for b in rows] == [
        "10.75", "6.90", "7.25", "7.81", "10.75", "6.90", "6.75", "7.31", "8.35", "5.40", "6.25", "6.31",
    ]
    assert len({b["bidder_name_raw"] for b in rows}) == 4
    award, = _awards(conn, ref)
    assert (award["lot"], award["award_amount"], award["award_date"]) == ("By trailer", "$69,336", "1996-12-13")


def test_1996_quarry_boardwalk_uses_february_1997_vote_and_invalid_bid(conn, books):
    review.import_year(conn, books, year=1996)
    ref = EXECUTIVE + "#page=755"
    rows = _bids(conn, ref)
    assert [b["bid_price"] for b in rows] == ["$257,547", "$104,750", "$155,899", "$214,056"]
    assert (rows[1]["bidder_name_raw"], rows[1]["status"]) == ("All Railings", "non_compliant")
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Hobden Construction Company Ltd.", "$155,899", "1997-02-21",
    )
    assert award["report_url"] == AUTHORITY


def test_1996_mural_distinguishes_eoi_deadline_from_later_designs(conn, books):
    review.import_year(conn, books, year=1996)
    eoi = EXECUTIVE + "#page=23"
    design = EXECUTIVE + "#page=22"
    assert _call(conn, eoi)["closing_date"] == "1995-11-17"
    assert not _bids(conn, eoi) and not _awards(conn, eoi)
    assert _call(conn, design)["closing_date"] is None
    rows = _bids(conn, design)
    assert [b["bidder_name_raw"] for b in rows] == [
        "Mr. Sady Jorge Ducros", "Mr. Ian Leventhal", "Mr. Phil Richards", "Mr. Phillip Woolf",
    ]
    assert all(b["bid_price"] is None and b["result_stage"] == "Proposal submissions" for b in rows)
    award, = _awards(conn, design)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Mr. Sady Jorge Ducros", None, "1996-03-08",
    )


def test_1996_roadside_ditches_and_east_point_design_use_returned_proposals(conn, books):
    review.import_year(conn, books, year=1996)
    ditches = EXECUTIVE + "#page=24"
    design = EXECUTIVE + "#page=26"
    offers = _bids(conn, ditches)
    assert [b["bid_price"] for b in offers] == ["$20,000", "19,998", "19,997", "19,902", "19,650", "19,490"]
    assert offers[1]["bidder_name_raw"] == "Donald G. Weatherbe Associates Inc. and Totten Sims Hubicki Associates"
    assert [b["bid_price"] for b in _bids(conn, design)] == ["$7,383", "$9,202", "$10,181", "$20,330"]
    for ref, firm, price in (
        (ditches, "J. F. Sabourin and Associates Inc.", "$19,490"),
        (design, "Totten Sims Hubicki Associates", "$7,383"),
    ):
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
            firm, price, "1996-03-08",
        )


def test_1996_office_baskets_and_paper_stock_rates_have_no_contract_totals(conn, books):
    review.import_year(conn, books, year=1996)
    office = EXECUTIVE + "#page=715"
    paper = EXECUTIVE + "#page=714"
    assert [b["bid_price"] for b in _bids(conn, office)] == ["25.72", "35.19", "32.04", "34.68"]
    rows = _bids(conn, paper)
    assert len(rows) == 39
    assert [(b["bidder_name_raw"], b["bid_price"]) for b in rows[:4]] == [
        ("Graphic Papers", "6.10"), ("Unisource Ltd.", "6.65"), ("Buntin Reid", "6.10"), ("Coast Papers", "6.20"),
    ]
    assert len({b["lot"] for b in rows}) == 16
    assert [b["bid_price"] for b in rows[-3:]] == ["12.87", "12.20", "12.38"]
    assert "Exact" in rows[-3]["lot"]
    for ref, firm in ((office, "Basics Office Products"), (paper, "Graphics Paper")):
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
            firm, None, "1997-01-10",
        )


def test_1996_swamp_records_initial_and_promotional_per_unit_prices(conn, books):
    review.import_year(conn, books, year=1996)
    ref = EXECUTIVE + "#page=20"
    rows = _bids(conn, ref)
    assert [(b["bid_price"], b["result_stage"]) for b in rows] == [
        ("$11,892", "Quotation submissions"), ("$9,046", "Revised quotation"),
    ]
    assert all(b["bidder_name_raw"] == "Hoskin Scientific Limited" for b in rows)
    assert rows[0]["status"] == "compliant"
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Hoskin Scientific Limited", "$41,615.52", "1996-03-08",
    )


def test_1996_wilket_creek_three_teams_at_the_limit(conn, books):
    review.import_year(conn, books, year=1996)
    ref = EXECUTIVE + "#page=542"
    rows = _bids(conn, ref)
    assert [b["bid_price"] for b in rows] == ["$30,000"] * 3
    assert rows[0]["bidder_name_raw"] == "Dillon Consulting Limited and Greenland Engineering Group"
    assert rows[1]["bidder_name_raw"] == "Harrington and Hoyle Ltd."
    assert "Todhunter Schollen & Associates Limited" in rows[2]["bidder_name_raw"]
    award, = _awards(conn, ref)
    assert "Beak International Limited" in award["supplier_name_raw"]
    assert (award["award_amount"], award["award_date"], award["report_url"]) == (
        "$30,000", "1996-11-08", EXECUTIVE,
    )


def test_1996_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-1996"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 51, "agency_bid": 282, "agency_award": 46}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 282 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 275
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 190
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 3


@pytest.mark.parametrize("doc", ["211838", "211820", "211822"])
def test_1996_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_1996.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=1996)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

"""The 1995 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(212003)
EXECUTIVE = review._url(212000)
OPENING = review._url(212008)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_1995.toml"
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


def test_1995_claremont_replacement_uses_four_prices_and_may_vote(conn, books):
    review.import_year(conn, books, year=1995)
    ref = "FOD95-10"
    bids = _bids(conn, ref)
    assert [b["bid_price"] for b in bids] == ["$79,372.60", "$71,705.30", "$99,710.00", "$166,750.00"]
    assert all(b["report_url"] == OPENING and b["result_stage"] == "Tender opening" for b in bids)
    assert _call(conn, ref)["closing_date"] is None
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "J. Barry Smith and Son", "$71,705.30", "1995-05-12",
    )
    assert award["report_url"] == EXECUTIVE


def test_1995_bruces_mill_retender_keeps_three_prices_and_no_second_award(conn, books):
    review.import_year(conn, books, year=1995)
    ref = "FOD95-09A"
    rows = _bids(conn, ref)
    assert [(b["bidder_name_raw"], b["bid_price"]) for b in rows] == [
        ("Braunstein Braunstein", "$130,294.71"),
        ("Rutherford Contracting Ltd.", "$99,878.08"),
        ("Ron Wilson Construction Ltd.", "$73,443.00"),
    ]
    assert [b["status"] for b in rows] == ["not_stated", "not_stated", "non_compliant"]
    assert not _awards(conn, ref)


def test_1995_equipment_uses_the_visible_rates_instead_of_six_unpriced_receipts(conn, books):
    review.import_year(conn, books, year=1995)
    ref = "ES-95-01"
    bids = _bids(conn, ref)
    assert len(bids) == 40
    assert len({b["bidder_name_raw"] for b in bids}) == 6
    assert len({b["lot"] for b in bids}) == 12
    assert all(b["report_url"] == EXECUTIVE for b in bids)
    assert [b["bid_price"] for b in bids if "45 kW" in b["lot"]] == [
        "42.50", "55.00", "48.00", "67.00", "52.50", "43.00",
    ]
    assert [b["bid_price"] for b in bids if "24,000 kg" in b["lot"]] == [
        "41.00", "46.00", "45.00", "45.00", "45.00", "40.00",
    ]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Sartor and Susin Limited", None, "1995-04-28",
    )
    assert award["report_url"] == AUTHORITY


def test_1995_laboratory_and_boyd_preserve_opening_names_and_amounts(conn, books):
    review.import_year(conn, books, year=1995)
    lab = _bids(conn, "RS95-1")
    assert [b["bid_price"] for b in lab] == [
        "$46,140.54", "$51,523.71", "$48,949.29", "$42,730.45", "$54,025.37",
    ]
    assert lab[3]["bidder_name_raw"] == "Ortech International"
    service, = _awards(conn, "RS95-1")
    assert (service["supplier_name_raw"], service["award_amount"], service["award_date"]) == (
        "Ortech Laboratories", "$42,730.45", "1995-06-09",
    )
    boyd = _bids(conn, "FOD95-28")
    assert [b["bid_price"] for b in boyd] == [
        "$88,316.00", "$106,069.10", "$81,679.00", "$104,899.75", "$111,332.98",
    ]
    assert boyd[2]["status"] == "compliant"
    system, = _awards(conn, "FOD95-28")
    assert (system["supplier_name_raw"], system["award_amount"], system["award_date"]) == (
        "J. Barry Smith and Son", "$81,679.10", "1995-06-23",
    )


def test_1995_coatsworth_preserves_one_public_tender_and_struck_quotation_price(conn, books):
    review.import_year(conn, books, year=1995)
    ref = "ES95-02"
    public, direct = _bids(conn, ref)
    assert (public["bidder_name_raw"], public["bid_price"], public["report_url"]) == (
        "Canadian Dredge and Dock Inc.", "$228,166.80", OPENING,
    )
    assert (direct["bidder_name_raw"], direct["bid_price"], direct["report_url"]) == (
        "Toronto Harbour Commissioners", None, AUTHORITY,
    )
    assert (public["result_stage"], direct["result_stage"]) == ("Tender opening", "Quotation submissions")
    awards = _awards(conn, ref)
    assert [(a["lot"], a["award_amount"]) for a in awards] == [
        ("Disposal", "$58,000"), ("Dredging", "$100,000"),
    ]
    assert all(a["supplier_name_raw"] == "Toronto Harbour Commissioners" for a in awards)
    assert all(a["award_date"] == "1995-06-23" for a in awards)


def test_1995_chimney_and_bartley_smith_bridge_have_one_decision_each(conn, books):
    review.import_year(conn, books, year=1995)
    assert [b["bid_price"] for b in _bids(conn, "RS95-02")] == [
        "$260,450.00", "$260,300.00", "$171,300.00", "$248,000.00",
    ]
    chimney, = _awards(conn, "RS95-02")
    assert (chimney["supplier_name_raw"], chimney["award_amount"], chimney["award_date"]) == (
        "Ontario Restoration Limited", "$171,300", "1995-07-28",
    )
    assert [b["bid_price"] for b in _bids(conn, "WM-01")] == [
        "$77,033.25", "$56,040.00", "$81,760.00", "$63,000.00", "$64,650.00",
    ]
    bridge, = _awards(conn, "WM-01")
    assert (bridge["supplier_name_raw"], bridge["award_amount"], bridge["award_date"]) == (
        "Maple Engineering & Construction Canada Ltd.", "$56,040.00", "1995-08-11",
    )
    assert (chimney["report_url"], bridge["report_url"]) == (AUTHORITY, EXECUTIVE)


def test_1995_centre_island_seawall_distinguishes_its_correction(conn, books):
    review.import_year(conn, books, year=1995)
    ref = "ES95-16"
    bids = _bids(conn, ref)
    assert [b["bid_price"] for b in bids] == [
        "$157,787.55", "$194,485.34", "$181,546.90", "$306,533.60", "$168,255.40",
    ]
    assert all(b["report_url"] == OPENING for b in bids)
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Advanced Construction Techniques Ltd.", "$157,895.62", "1995-08-25",
    )
    assert award["report_url"] == AUTHORITY


def test_1995_smith_park_paving_keeps_all_openings_before_arithmetic_review(conn, books):
    review.import_year(conn, books, year=1995)
    ref = "ES95-06"
    rows = _bids(conn, ref)
    assert len(rows) == 22
    assert all(row["report_url"] == OPENING for row in rows)
    assert [row["bid_price"] for row in rows] == [
        "94,162.35", "124,747.13", "102,622.90", "97,958.50", "110,173.89", "78,763.50",
        "84,213.28", "97,493.05", "114,468.60", "108,498.00", "103,574.93", "145,137.48",
        "86,529.30", "101,378.22", "94,445.52", "105,930.00", "116,853.63", "134,354.55",
        "96,725.14", "96,646.41", "91,157.22", "119,478.88",
    ]
    assert rows[5]["bidder_name_raw"] == "Fermar Paving Ltd."
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Fermar Paving Limited", "$84,113.50", "1995-09-08",
    )


def test_1995_sylvan_and_kingsbury_have_separate_rates_but_one_combined_total(conn, books):
    review.import_year(conn, books, year=1995)
    for ref in ("ES95-20", "ES95-21"):
        rows = _bids(conn, ref)
        assert [b["bid_price"] for b in rows] == ["$23.56", "$15.60", "$21.00", "$21.50"]
        assert [b["lot"] for b in rows] == ["Armour stone", "Rip rap", "Rip rap", "Rip rap"]
        assert len({b["bidder_name_raw"] for b in rows}) == 3
    award, = _awards(conn, "ES95-20") + _awards(conn, "ES95-21")
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "J. C. Rock Ltd.", "$110,715.04", "1995-09-22",
    )
    assert award["lot"] == "Combined total for ES95-20 and ES95-21"
    assert award["report_url"] == AUTHORITY


def test_1995_smith_platform_options_exclude_the_staff_estimate(conn, books):
    review.import_year(conn, books, year=1995)
    ref = "ES95-19"
    rows = _bids(conn, ref)
    assert len(rows) == 18 and len({b["bidder_name_raw"] for b in rows}) == 6
    assert [b["bid_price"] for b in rows if "METCO" in b["bidder_name_raw"]] == [
        "$119,757.50", "$92,250.00", "$102,637.50",
    ]
    assert [b["bid_price"] for b in rows if b["lot"] == "Option C"] == [
        "$97,363.61", "$78,231.87", "$84,459.00", "$102,637.50", "$136,396.00", "$71,926.36",
    ]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["lot"]) == (
        "Somerville Construction", "$71,926.36", "Option C",
    )
    assert award["award_date"] == "1995-10-13"


def test_1995_albion_hills_paving_and_electrical_materials(conn, books):
    review.import_year(conn, books, year=1995)
    paving = _bids(conn, "FOD95-38")
    assert [b["bid_price"] for b in paving] == [
        "$116,947.79", "$95,542.00", "$93,538.60", "$75,770.00", "$94,094.41",
    ]
    materials = _bids(conn, "FOD95-44")
    assert [b["bid_price"] for b in materials] == ["$35,700.97", "$38,603.84", "$38,758.92", "$55,842.07"]
    assert paving[3]["status"] == materials[0]["status"] == "compliant"
    assert all(b["report_url"] == EXECUTIVE for b in materials)
    for ref, firm, total in (
        ("FOD95-38", "Mopal Construction Limited", "$75,770.00"),
        ("FOD95-44", "Ideal Supply Company Limited", "$35,700.97"),
    ):
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
            firm, total, "1995-10-13",
        )


def test_1995_indian_line_building_components_and_option_inclusive_approval(conn, books):
    review.import_year(conn, books, year=1995)
    ref = "FOD95-47"
    rows = _bids(conn, ref)
    assert len(rows) == 8 and len({b["bidder_name_raw"] for b in rows}) == 4
    assert [b["bid_price"] for b in rows if b["lot"] == "Building"] == [
        "$23,411.00", "$28,738.50", "$29,361.80", "$30,264.55",
    ]
    assert [b["bid_price"] for b in rows if b["lot"] == "Counters and slotwalls"] == [
        "$6,670.00", "$6,640.49", "$6,831.00", "$6,260.60",
    ]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Provincial Partitions Inc.", "$30,081.00", "1995-11-10",
    )


def test_1995_office_basket_prices_are_the_comparison_used_for_approval(conn, books):
    review.import_year(conn, books, year=1995)
    ref = "FA96/01"
    rows = _bids(conn, ref)
    assert [b["bid_price"] for b in rows] == ["36.04", "34.88", "40.22", "40.71"]
    assert rows[1]["status"] == "compliant"
    assert all(b["report_url"] == EXECUTIVE for b in rows)
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_date"]) == ("Corporate Express Canada", "1996-02-09")
    assert award["award_amount"] is None


def test_1995_paper_opening_and_subsequent_prices_per_thousand(conn, books):
    review.import_year(conn, books, year=1995)
    ref = "FA96/02"
    rows = _bids(conn, ref)
    initial = [b for b in rows if b["report_url"] == OPENING]
    assert [b["bid_price"] for b in initial] == ["$9.25", "$9.52", "$8.85", "$10.10"]
    assert all(b["result_stage"] == "Tender opening" for b in initial)
    revised = [b for b in rows if b["report_url"] == EXECUTIVE]
    assert len(revised) == 46 and all(b["result_stage"] == "Revised quotation" for b in revised)
    assert [b["bid_price"] for b in revised if b["lot"] == "50% recycled white, 8½ × 11, USA"] == [
        "8.00", "7.95",
    ]
    assert all("Circa Select" not in b["lot"] for b in rows)
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_date"]) == ("Coast Paper", "1996-02-09")
    assert award["award_amount"] is None


def test_1995_brickworks_only_the_three_bidders_per_building(conn, books):
    review.import_year(conn, books, year=1995)
    ref = EXECUTIVE + "#page=378"
    rows = _bids(conn, ref)
    assert len(rows) == 6 and len({b["bidder_name_raw"] for b in rows}) == 3
    assert [b["bid_price"] for b in rows if b["lot"] == "Building 13"] == ["$50,250", "$51,300", "$67,944"]
    awards = _awards(conn, ref)
    assert {(a["lot"], a["supplier_name_raw"], a["award_amount"]) for a in awards} == {
        ("Building 8", "J. D. Strachan Construction Limited", "$45,300"),
        ("Building 13", "Maxim Group General Contracting Limited", "$50,250"),
    }
    assert all(a["award_date"] == "1995-10-13" for a in awards)


def test_1995_bruce_creek_keeps_joint_proposals_together(conn, books):
    review.import_year(conn, books, year=1995)
    ref = EXECUTIVE + "#page=388"
    rows = _bids(conn, ref)
    assert [b["bid_price"] for b in rows] == ["$13,482.00", "$14,000.00", "$14,873.00", "$14,997.00", "$15,000.00"]
    assert all(b["result_stage"] == "Proposal submissions" for b in rows)
    award, = _awards(conn, ref)
    assert "Beak Consultants Limited" in award["supplier_name_raw"]
    assert (award["award_amount"], award["award_date"]) == ("$13,482.00", "1995-10-13")


def test_1995_architect_proposals_and_later_funding_contingent_continuation(conn, books):
    review.import_year(conn, books, year=1995)
    ref = EXECUTIVE + "#page=41"
    bids = _bids(conn, ref)
    assert [b["bid_price"] for b in bids] == ["$22,800.00", "$24,500.00", "$25,000.00"]
    assert all(b["status"] == "compliant" and b["report_url"] == EXECUTIVE for b in bids)
    original, continuation = _awards(conn, ref)
    assert (original["award_date"], original["award_amount"], original["report_url"]) == (
        "1995-04-07", "$24,500.00", EXECUTIVE,
    )
    assert (continuation["award_date"], continuation["award_amount"], continuation["report_url"]) == (
        "1996-12-13", "$95,000", review._url(211822),
    )
    assert continuation["lot"] == "1997–98 restoration services cap, subject to funding"
    assert original["supplier_name_raw"].startswith("Philip ")
    assert continuation["supplier_name_raw"].startswith("Phillip ")


def test_1995_six_advertising_strategies_and_one_reservation_system_response(conn, books):
    review.import_year(conn, books, year=1995)
    marketing = EXECUTIVE + "#page=44"
    rows = _bids(conn, marketing)
    assert len(rows) == 6 and all(b["bid_price"] is None for b in rows)
    award, = _awards(conn, marketing)
    assert (award["supplier_name_raw"], award["award_amount"]) == ("Calexis Corporation", "$100,000")
    software = EXECUTIVE + "#page=86"
    bidder, = _bids(conn, software)
    assert (bidder["bidder_name_raw"], bidder["bid_price"]) == ("Chassels Computer Systems Inc.", "$10,000")
    approval, = _awards(conn, software)
    assert (approval["award_amount"], approval["award_date"]) == ("$10,000", "1995-05-12")


def test_1995_smith_design_and_signage_proposals(conn, books):
    review.import_year(conn, books, year=1995)
    for page, prices, ceiling in (
        (85, ["$4,900.", "$7,175.", "$7,510."], "$6,100"),
        (90, ["$8,375.00", "$13,600.00", "$27,850.00"], "$8,375"),
    ):
        ref = EXECUTIVE + f"#page={page}"
        rows = _bids(conn, ref)
        assert [b["bid_price"] for b in rows] == prices
        assert all(b["result_stage"] == "Proposal submissions" for b in rows)
        award, = _awards(conn, ref)
        assert (award["award_amount"], award["award_date"]) == (ceiling, "1995-05-12")


def test_1995_lakeshore_master_plan_uses_three_team_estimates(conn, books):
    review.import_year(conn, books, year=1995)
    ref = EXECUTIVE + "#page=6"
    assert _call(conn, ref)["closing_date"] == "1995-02-20"
    assert [b["bid_price"] for b in _bids(conn, ref)] == ["$218,000", "$173,775", "$224,250"]
    award, = _awards(conn, ref)
    assert (award["award_amount"], award["award_date"], award["report_url"]) == (
        "$173,775", "1995-03-31", AUTHORITY,
    )


def test_1995_eleven_shoreline_letters_five_selected_and_four_proposal_teams(conn, books):
    review.import_year(conn, books, year=1995)
    letters = EXECUTIVE + "#page=113"
    assert (_call(conn, letters)["posted_date"], _call(conn, letters)["closing_date"]) == (
        "1995-04-06", "1995-04-18",
    )
    assert Counter(b["result_stage"] for b in _bids(conn, letters)) == {
        "Expression of interest": 6, "Expression of interest shortlisted": 5,
    }
    assert not _awards(conn, letters)
    proposals = EXECUTIVE + "#page=112"
    rows = _bids(conn, proposals)
    assert [b["bidder_name_raw"] for b in rows] == [
        "Atria Engineering Hydraulics Inc.", "Fenco MacLaren Inc.",
        "Marshall Macklin Monaghan Limited", "Baird and Associates Ltd.",
    ]
    assert all(b["bid_price"] is None for b in rows)
    award, = _awards(conn, proposals)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Fenco MacLaren Inc.", "$150,000", "1995-06-23",
    )


def test_1995_wetland_and_springbank_quotes_exclude_fenco_decline(conn, books):
    review.import_year(conn, books, year=1995)
    for page, prices, ceiling in (
        (180, ["5,765.00", "12,500.00", "14,750.00", "7,512.00", "7,641.56"], "$5,765"),
        (182, ["$11,235", "$18,468", "$24,770"], "$11,235"),
    ):
        ref = EXECUTIVE + f"#page={page}"
        assert [b["bid_price"] for b in _bids(conn, ref)] == prices
        assert _call(conn, ref)["closing_date"] is None
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
            "Terraprobe Limited", ceiling, "1995-07-14",
        )


def test_1995_don_and_humber_studies_retain_quoted_prices(conn, books):
    review.import_year(conn, books, year=1995)
    for page, prices, firm, ceiling in (
        (220, ["$9,108.00", "$9,345.00", "$9,600.00", "$9,980.00", "$10,000.00", "$10,000.00"],
         "Ecological Services for Planning Inc.", "$10,000.00"),
        (222, ["$44,405.00", "$51,360.00", "$53,395.14"], "Aquafor Beech Ltd.", "$44,405.00"),
        (223, ["$14,860", "$7,500", "$8,350"], "Marshall Macklin Monaghan Limited", "$7,500"),
    ):
        ref = EXECUTIVE + f"#page={page}"
        assert [b["bid_price"] for b in _bids(conn, ref)] == prices
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
            firm, ceiling, "1995-08-11",
        )
    assert all(b["result_stage"] == "Revised quotation" for b in _bids(conn, EXECUTIVE + "#page=223"))


def test_1995_one_communications_response_after_three_preliminary_discussions(conn, books):
    review.import_year(conn, books, year=1995)
    ref = EXECUTIVE + "#page=229"
    row, = _bids(conn, ref)
    assert (row["bidder_name_raw"], row["bid_price"]) == ("Barbara McConnell, McConnell Weaver", None)
    award, = _awards(conn, ref)
    assert (award["award_amount"], award["award_date"]) == ("$8,000", "1995-08-11")


def test_1995_parkview_and_don_design_prices_and_gst_inclusive_approvals(conn, books):
    review.import_year(conn, books, year=1995)
    park = AUTHORITY + "#page=142"
    river = EXECUTIVE + "#page=459"
    assert [b["bid_price"] for b in _bids(conn, park)] == ["$21,000.00", "$38,000.00", "$49,894.00"]
    assert [b["bid_price"] for b in _bids(conn, river)] == [
        "$18,732.00", "$22,650.00", "$24,935.00", "$27,000.00",
    ]
    assert _bids(conn, river)[0]["status"] == "not_stated"
    first, = _awards(conn, park)
    second, = _awards(conn, river)
    assert (first["award_amount"], first["award_date"]) == ("$22,470.00", "1995-09-22")
    assert (second["award_amount"], second["award_date"]) == ("$24,235.50", "1995-11-10")


def test_1995_banking_fees_exclude_interest_and_investment_authorizations(conn, books):
    review.import_year(conn, books, year=1995)
    ref = EXECUTIVE + "#page=301"
    call = _call(conn, ref)
    assert (call["posted_date"], call["closing_date"]) == ("1995-07-10", "1995-08-02")
    rows = _bids(conn, ref)
    assert [b["bid_price"] for b in rows] == ["$37,087", "$55,254", "$56,430"]
    assert all(b["status"] == "compliant" and b["price_header"] == "Evaluated five-year fees" for b in rows)
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Royal Bank of Canada", None, "1995-09-22",
    )
    assert award["report_url"] == AUTHORITY


def test_1995_audit_expressions_and_actual_fee_submissions(conn, books):
    review.import_year(conn, books, year=1995)
    finance = review._url(212006)
    letters = finance + "#page=135"
    proposed = AUTHORITY + "#page=200"
    early, later = _bids(conn, letters), _bids(conn, proposed)
    assert len(early) == len(later) == 6
    assert all(b["result_stage"] == "Expression of interest shortlisted" for b in early)
    assert all(b["result_stage"] == "Fee proposals" for b in later)
    assert early[4]["bidder_name_raw"] == "Arthur Anderson"
    assert later[4]["bidder_name_raw"] == "Arthur Andersen"
    assert all(b["bid_price"] is None for b in early + later)
    assert not _awards(conn, letters)
    award, = _awards(conn, proposed)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "KPMG Peat Marwick Thorne", None, "1995-10-27",
    )


def test_1995_humber_writing_records_only_the_three_named_design_teams(conn, books):
    review.import_year(conn, books, year=1995)
    ref = EXECUTIVE + "#page=556"
    rows = _bids(conn, ref)
    assert [b["bid_price"] for b in rows] == ["$35,000", "$31,051.40", "$35,000"]
    assert all(b["status"] == "compliant" for b in rows)
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Communicating and Eric Mills", None, "1996-01-12",
    )


def test_1995_brickworks_construction_management_four_proposals_and_one_decline(conn, books):
    review.import_year(conn, books, year=1995)
    ref = EXECUTIVE + "#page=581"
    assert _call(conn, ref)["closing_date"] is None
    assert [b["bid_price"] for b in _bids(conn, ref)] == ["$106,000", "$177,000", "$194,100", "$252,000"]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Vanbots Construction Corporation", "$106,000", "1996-02-23",
    )
    assert award["report_url"] == AUTHORITY


def test_1995_black_creek_contract_approval_has_no_fixed_contract_total(conn, books):
    review.import_year(conn, books, year=1995)
    ref = EXECUTIVE + "#page=597"
    rows = _bids(conn, ref)
    assert [b["status"] for b in rows] == ["compliant", "non_compliant", "non_compliant", "compliant"]
    assert [b["bid_price"] for b in rows] == ["$46,000", None, None, None]
    assert rows[0]["price_header"] == "Development fee (plus GST and commissions)"
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Arts and Communications Counselors", None, "1996-02-23",
    )
    assert award["report_url"] == AUTHORITY


def test_1995_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-1995"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 42, "agency_bid": 291, "agency_award": 41}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 291 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 250
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 192
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 5


@pytest.mark.parametrize("doc", ["212008", "212003", "212000", "212006", "211822"])
def test_1995_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_1995.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=1995)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

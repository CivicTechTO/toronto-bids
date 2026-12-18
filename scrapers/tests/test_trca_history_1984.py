"""The 1984 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

EXECUTIVE = review._url(198135)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_1984.toml"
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


def test_1984_february_bag_quotes_and_cafeteria_door_decision(conn, books):
    review.import_year(conn, books, year=1984)
    bags = _bids(conn, "CLM84-02")
    assert [b["bid_price_numeric"] for b in bags] == [2809.43, 2868.08, 2889.40, 3003.06]
    assert all(b["result_stage"] == "Quotation submissions" and b["hst_basis"] is None for b in bags)
    accepted, = _awards(conn, "CLM84-02")
    assert accepted["supplier_name_raw"] == "Fenton Company" and accepted["award_amount_numeric"] == 2809.43
    ref = EXECUTIVE + "#page=12"
    doors = _bids(conn, ref)
    assert [b["bid_price_numeric"] for b in doors] == [4476, 4495, 5000, 5000]
    assert doors[0]["bidder_name_raw"] == "W.G. Woods Sales"
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "W.G. Wood Sales" and award["award_amount"] is None
    assert award["award_date"] == accepted["award_date"] == "1984-02-22"


def test_1984_diesel_tractor_models_and_structural_timber(conn, books):
    review.import_year(conn, books, year=1984)
    tractors = _bids(conn, "CLM84-03")
    assert len(tractors) == 8 and len({b["bidder_name_raw"] for b in tractors}) == 7
    assert [(b["lot"], b["bid_price_numeric"]) for b in tractors[-2:]] == [("MF250", 36273), ("MF270", 38948)]
    award, = _awards(conn, "CLM84-03")
    assert award["supplier_name_raw"] == "Westmetro Ford Sales Ltd." and award["award_amount_numeric"] == 31614.22
    ref = EXECUTIVE + "#page=125&search=Timber"
    timber = _bids(conn, ref)
    assert [b["bid_price_numeric"] for b in timber] == [9229.77, 9410.14, 9659.19, 10708.68, 11173.73]
    assert all(b["hst_basis"] is None for b in timber)
    order, = _awards(conn, ref)
    assert order["supplier_name_raw"] == "Argo Lumber" and order["award_date"] == award["award_date"] == "1984-03-07"


def test_1984_two_detection_systems_and_two_prices_from_adams(conn, books):
    review.import_year(conn, books, year=1984)
    albion = EXECUTIVE + "#page=125&search=Pyrotronics"
    assert Counter(b["lot"] for b in _bids(conn, albion)) == {"Supply": 5, "Installation": 5}
    assert [(a["lot"], a["supplier_name_raw"], a["award_amount_numeric"]) for a in _awards(conn, albion)] == [
        ("Installation", "Momm Electric", 3200), ("Supply", "Integrated Protection Inc.", 4255),
    ]
    claremont = EXECUTIVE + "#page=126&search=Claremont"
    rows = _bids(conn, claremont)
    assert len(rows) == 5
    assert [b["bid_price_numeric"] for b in rows if b["bidder_name_raw"] == "Adams Electric"] == [7900, 9350]
    decision, = _awards(conn, claremont)
    assert decision["supplier_name_raw"] == "Adams Electric" and decision["award_amount_numeric"] == 7900


def test_1984_albion_floor_carpet_and_delivery_requirement(conn, books):
    review.import_year(conn, books, year=1984)
    for page, price in (("126&search=Floor", 2745), ("127", 3890)):
        ref = EXECUTIVE + "#page=" + page
        assert len(_bids(conn, ref)) == 3
        award, = _awards(conn, ref)
        assert award["supplier_name_raw"] == "Keefe Brothers" and award["award_amount_numeric"] == price
    tables = EXECUTIVE + "#page=126&search=Tables"
    rows = _bids(conn, tables)
    assert len(rows) == 3 and rows[0]["status"] == "non_compliant"
    assert rows[0]["bidder_name_raw"] == "Canada Chair" and rows[0]["bid_price_numeric"] == 1176
    order, = _awards(conn, tables)
    assert order["supplier_name_raw"] == "Artistic Restaurant Equipment Ltd."
    assert order["award_amount_numeric"] == 1191.60


def test_1984_bulldozer_award_uses_hourly_rate(conn, books):
    review.import_year(conn, books, year=1984)
    ref = EXECUTIVE + "#page=136"
    rows = _bids(conn, ref)
    assert len(rows) == 18 and all(b["result_stage"] == "Tender opening" for b in rows)
    assert rows[0]["bidder_name_raw"] == "R.C. Contracting Inc." and rows[0]["bid_price"] == "$24.00/hr."
    assert [b["bid_price"] for b in rows if b["bidder_name_raw"] == "Michael Bros. Excavating"] == [
        "$44.66/hr.", "$69,990.",
    ]
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "R.C. Contracting Ltd."
    assert award["award_amount"] == "$24.00 per hour" and award["award_amount_numeric"] is None


def test_1984_march_vehicle_licences_and_out_of_spec_sedans(conn, books):
    review.import_year(conn, books, year=1984)
    for number, count, extras, total, term in (
        ("04", 7, 2, 33570.65, "Including licences"),
        ("05", 5, 3, 10358.67, "Plus licence"),
        ("06", 6, 4, 12614.38, "Including licences"),
        ("07", 5, 2, 45205.36, "Plus licences"),
    ):
        ref = f"CLM84-{number}"
        rows = _bids(conn, ref)
        assert len(rows) == count and sum("+ Licence" in (b["bid_price"] or "") for b in rows) == extras
        award, = _awards(conn, ref)
        assert award["award_amount_numeric"] == total and award["lot"] == term
        assert award["award_date"] == "1984-03-21"
    woodbridge = _bids(conn, "CLM84-07")[-1]
    assert woodbridge["bidder_name_raw"] == "Woodbridge Motors Limited"
    assert woodbridge["bid_price"] is None and woodbridge["status"] == "non_compliant"


def test_1984_grounds_equipment_and_glen_haffy_fencing(conn, books):
    review.import_year(conn, books, year=1984)
    for ref, count, total in (("CLM84-09", 3, 4768.99), ("CLM84-10", 2, 7249.25), ("CLM84-11", 3, 3042.01)):
        rows = _bids(conn, ref)
        assert len(rows) == count and all(b["hst_basis"] is None for b in rows)
        award, = _awards(conn, ref)
        assert award["supplier_name_raw"] == "Duke Lawn Equipment" and award["award_amount_numeric"] == total
    fence = _bids(conn, "CLM84-12")
    assert len(fence) == 4 and all(b["bid_price"].endswith(" + PST") for b in fence)
    award, = _awards(conn, "CLM84-12")
    assert award["supplier_name_raw"] == "Bramalea Fence Ltd." and award["award_amount_numeric"] == 2637.87


def test_1984_paper_grades_steel_and_mattress_fire_condition(conn, books):
    review.import_year(conn, books, year=1984)
    assert Counter(b["lot"] for b in _bids(conn, "CLM84-08")) == {"One ply": 2, "Two ply": 3}
    paper, = _awards(conn, "CLM84-08")
    assert "one-ply" in paper["lot"] and paper["award_amount_numeric"] == 8800.75
    steel = EXECUTIVE + "#page=141&search=Steel"
    assert [b["bid_price_numeric"] for b in _bids(conn, steel)] == [1360, 1685.35, 2632.50, 2821.28]
    mattress = EXECUTIVE + "#page=141&search=Mattresses"
    assert [b["bid_price_numeric"] for b in _bids(conn, mattress)] == [53.3, 66, 2345.20, 2904]
    accepted, = _awards(conn, mattress)
    assert accepted["supplier_name_raw"] == "Eaton's Contract Division" and "fire safety" in accepted["lot"]
    assert accepted["award_amount_numeric"] == 2345.20


def test_1984_cold_creek_targets_and_ammunition_authorized_in_two_lots(conn, books):
    review.import_year(conn, books, year=1984)
    quotes = _bids(conn, "CLM84-13")
    assert Counter(b["bidder_name_raw"] for b in quotes) == {
        "Searle's Targets Ltd.": 5, "Hallam Sporting Goods Ltd.": 4,
    }
    assert [b["bid_price_numeric"] for b in quotes if b["lot"] == "Ammunition total"] == [15350, 16086]
    assert [(a["lot"], a["award_amount_numeric"]) for a in _awards(conn, "CLM84-13")] == [
        ("Ammunition", 15350), ("Clay birds", 12360),
    ]
    assert [b["bid_price_numeric"] for b in _bids(conn, "CLM84-19")] == [2169.96, 2302.34]


def test_1984_two_lighting_competitions_and_the_farm_storage_comparison(conn, books):
    review.import_year(conn, books, year=1984)
    for page, count, firm, amount, date in (
        (154, 5, "Guild Electric Limited", 7300, "1984-04-18"),
        (155, 3, "Gord Wilder Construction", 13200, "1984-04-18"),
        (282, 4, "Pearl & Russell Limited", 23947, "1984-05-30"),
    ):
        ref = f"{EXECUTIVE}#page={page}"
        assert len(_bids(conn, ref)) == count
        award, = _awards(conn, ref)
        assert award["supplier_name_raw"] == firm and award["award_amount_numeric"] == amount
        assert award["award_date"] == date
    first = _bids(conn, EXECUTIVE + "#page=282")[0]
    assert first["bid_price_numeric"] == 10531 and "transformer" in first["lot"]
    assert first["result_stage"] == "Tender opening"


def test_1984_environmental_monitoring_and_later_additional_studies(conn, books):
    review.import_year(conn, books, year=1984)
    ref = EXECUTIVE + "#page=178"
    rows = _bids(conn, ref)
    assert len(rows) == 6 and all(b["result_stage"] == "Proposal submissions" for b in rows)
    assert rows[0]["bid_price_numeric"] == 39853 and rows[-1]["bid_price_numeric"] == 72526
    decisions = sorted(_awards(conn, ref), key=lambda a: a["award_date"])
    assert [(a["award_date"], a["award_amount_numeric"]) for a in decisions] == [
        ("1984-05-02", 39853), ("1984-10-03", 8200),
    ]
    assert "Ministry approval" in decisions[-1]["lot"]


def test_1984_may_truck_and_mower_alternatives(conn, books):
    review.import_year(conn, books, year=1984)
    truck = _bids(conn, "CLM84-14")
    assert len(truck) == 5 and all(b["bid_price"].endswith(" + PST + Licence") for b in truck)
    quote, = _awards(conn, "CLM84-14")
    assert quote["award_amount_numeric"] == 36225 and "PST" in quote["lot"]
    diesel = _bids(conn, "CLM84-15")
    assert len(diesel) == 4 and diesel[0]["bidder_name_raw"] == diesel[1]["bidder_name_raw"]
    assert [b["bid_price_numeric"] for b in diesel] == [12305, 12733, 13000.50, 13967.01]
    mower, = _awards(conn, "CLM84-15")
    assert mower["award_amount_numeric"] == 12305 and "Cushman" in mower["lot"]
    assert len(_bids(conn, "CLM84-17")) == 6
    gas, = _awards(conn, "CLM84-17")
    assert gas["supplier_name_raw"] == "Southam's Lawn Mower Service" and gas["award_amount_numeric"] == 3190.74


def test_1984_bolton_fence_and_don_river_engineering(conn, books):
    review.import_year(conn, books, year=1984)
    fence = EXECUTIVE + "#page=354&search=Bolton"
    assert [b["bid_price"] for b in _bids(conn, fence)] == ["$4,614.00 tax included", "$5,780.00 tax included"]
    order, = _awards(conn, fence)
    assert order["supplier_name_raw"] == "Roma Fence Ltd." and order["award_amount"] is None
    don = EXECUTIVE + "#page=354&search=Bayview"
    proposals = _bids(conn, don)
    assert [b["bid_price_numeric"] for b in proposals] == [28777, 23250, 19365]
    assert proposals[-1]["bidder_name_raw"] == "Cumming Cockburn Ltd."
    study, = _awards(conn, don)
    assert study["supplier_name_raw"] == "Cumming Cockburn & Associates Ltd."
    assert study["award_date"] == order["award_date"] == "1984-06-27"


def test_1984_stone_per_tonne_and_awards_exclude_wider_project_budgets(conn, books):
    review.import_year(conn, books, year=1984)
    bluff = EXECUTIVE + "#page=357"
    first = _bids(conn, bluff)
    assert [b["bid_price_numeric"] for b in first] == [14, 15.95, 17.20, 12.50, 13.65, 17.20, 11.30]
    assert "tandem" in first[-1]["lot"] and all(b["price_header"] == "Price per tonne" for b in first)
    assert [(a["supplier_name_raw"], a["award_amount_numeric"]) for a in _awards(conn, bluff)] == [
        ("Canada Crushed Stone", 50400), ("Nelson Aggregates", 16950),
    ]
    south = EXECUTIVE + "#page=396&search=Marine"
    assert [b["bid_price_numeric"] for b in _bids(conn, south)] == [13.78, 16.53, 16.86, 17.25, 13, 12.50]
    assert [(a["supplier_name_raw"], a["award_amount_numeric"]) for a in _awards(conn, south)] == [
        ("Dufferin Aggregates", 110240), ("Canada Crushed Stone", 55000),
    ]


def test_1984_goodwood_distinguishes_contract_administration_from_six_construction_changes(conn, books):
    review.import_year(conn, books, year=1984)
    engineering = EXECUTIVE + "#page=395"
    assert not _bids(conn, engineering)
    fees = sorted(_awards(conn, engineering), key=lambda a: a["award_date"])
    assert [(a["award_date"], a["award_amount_numeric"]) for a in fees] == [
        ("1984-07-18", 31900), ("1985-01-09", 6550),
    ]
    assert fees[1]["supplier_name_raw"] == "Chisholm Fleming and Associates Limited"
    ref = EXECUTIVE + "#page=470"
    rows = _bids(conn, ref)
    assert [b["bid_price_numeric"] for b in rows] == [
        148261, 148767, 153153, 154000, 159400, 175520, 175850, 186549, 199390,
    ]
    assert all(b["result_stage"] == "Tender opening" for b in rows)
    base, *changes = _awards(conn, ref)
    assert base["award_date"] == "1984-08-22" and base["award_amount_numeric"] == 148261
    assert base["supplier_name_raw"] == "Hadovic Construction Ltd."
    assert all(a["supplier_name_raw"] == base["supplier_name_raw"] for a in changes)
    assert all(a["award_date"] == "1984-12-12" for a in changes)
    assert [a["award_amount_numeric"] for a in changes] == [680, 1412, 949.31, 3831.55, None, 256]
    assert changes[4]["award_amount"] == "$800.00 (credit)" and "hydro seeding" in changes[4]["lot"]


def test_1984_swimming_curtain_excludes_dealers_unable_to_quote(conn, books):
    review.import_year(conn, books, year=1984)
    ref = EXECUTIVE + "#page=471"
    assert [b["bid_price_numeric"] for b in _bids(conn, ref)] == [5523.84, 9029.97]
    order, = _awards(conn, ref)
    assert order["supplier_name_raw"] == "Soper's Engineered Fabric Products"
    assert order["award_amount_numeric"] == 5523.84


def test_1984_equipment_schedule_keeps_total_rates_and_two_as_needed_selections(conn, books):
    review.import_year(conn, books, year=1984)
    ref = EXECUTIVE + "#page=8"
    rates = _bids(conn, ref)
    assert len(rates) == 108 and len({b["bidder_name_raw"] for b in rates}) == 9
    assert [b["bid_price_numeric"] for b in rates[:9]] == [50, 42, 44, 40, 48, 75, 36, 32, 50]
    assert rates[40]["bid_price"] == "$80.00 plus dumping"
    assert rates[-11]["bid_price"] == "3 x hrly rate"
    assert all("without operator" in b["price_header"] for b in rates[-10:])
    assert [b["bid_price_numeric"] for b in rates[-10:]] == [17.5, 17.5, 40, 15, 15, 17.5, 20, 17.5, 20, 25]
    selections = _awards(conn, ref)
    assert sorted(a["supplier_name_raw"] for a in selections) == [
        "Mark O'Connor Disposal Limited", "Sartor & Susin Limited",
    ]
    assert all(a["award_date"] == "1984-02-22" and a["award_amount"] is None for a in selections)


def test_1984_ski_equipment_keeps_unit_prices_and_four_matching_lot_totals(conn, books):
    review.import_year(conn, books, year=1984)
    ref = "CLM84-28"
    rates = _bids(conn, ref)
    assert len(rates) == 25
    assert [b["bid_price_numeric"] for b in rates[:9]] == [39, 42.75, 39, 28, 24.75, 28.05, 2286, 2435.5, 2286.6]
    assert rates[0]["bidder_name_raw"] == "KARHU-TITAL LTD."
    assert rates[0]["price_header"] == "Price per pair" and rates[6]["price_header"] == "Total"
    approved = _awards(conn, ref)
    assert [(a["supplier_name_raw"], a["award_amount_numeric"]) for a in approved] == [
        ("KARHU-TITAN LTD.", 275), ("BIC INC.", 2909.50), ("VIKSKI CANADA LTD.", 655.25), ("KARHU-TITAN LTD.", 2286),
    ]
    assert all(a["award_date"] == "1984-09-05" for a in approved)
    assert sum(a["award_amount_numeric"] for a in approved) == 6125.75


def test_1984_tree_spade_and_davies_hall(conn, books):
    review.import_year(conn, books, year=1984)
    tractor = "CLM84-26"
    assert [b["bid_price_numeric"] for b in _bids(conn, tractor)] == [76005.59, 80159.05, 88810]
    award, = _awards(conn, tractor)
    assert award["supplier_name_raw"] == "Merv Sharpe Equipment Ltd." and award["award_amount_numeric"] == 76005.59
    roof = EXECUTIVE + "#page=490"
    assert [b["bid_price_numeric"] for b in _bids(conn, roof)] == [5175, 5206, 6115, 9784]
    roof_award, = _awards(conn, roof)
    assert roof_award["award_amount_numeric"] == 5175
    assert roof_award["award_date"] == award["award_date"] == "1984-10-03"


def test_1984_paving_keeps_humber_change_and_separate_corrected_ajax_quote(conn, books):
    review.import_year(conn, books, year=1984)
    west = EXECUTIVE + "#page=493"
    assert not _bids(conn, west)
    base, change = sorted(_awards(conn, west), key=lambda a: a["award_date"])
    assert base["award_date"] == "1984-10-03" and base["award_amount_numeric"] == 40520
    assert change["award_date"] == "1984-10-31" and change["award_amount"] is None
    assert all(x in change["lot"] for x in ("$7,772.00", "credit $1,113.00", "$47,179.00"))
    ajax = EXECUTIVE + "#page=675"
    assert [b["bid_price_numeric"] for b in _bids(conn, ajax)] == [26746.25, 27800, 29071, 33275]
    award, = _awards(conn, ajax)
    assert award["award_date"] == "1984-10-17" and award["award_amount_numeric"] == 26745
    assert award["supplier_name_raw"] == base["supplier_name_raw"] == change["supplier_name_raw"]


def test_1984_claireville_separates_two_changes_from_hydro_blocks_and_septic(conn, books):
    review.import_year(conn, books, year=1984)
    assert [b["bid_price_numeric"] for b in _bids(conn, "CLM84-24")] == [92300, 106400]
    base, first, second = sorted(_awards(conn, "CLM84-24"), key=lambda a: (a["award_date"], a["lot"]))
    assert base["award_date"] == "1984-10-31" and base["award_amount_numeric"] == 92300
    assert base["supplier_name_raw"] == first["supplier_name_raw"] == second["supplier_name_raw"]
    assert first["award_date"] == second["award_date"] == "1984-12-12"
    assert first["award_amount_numeric"] == 1260.16 and "foundation" in first["lot"]
    assert second["award_amount_numeric"] == 700 and "hand dryers" in second["lot"]
    assert [b["bid_price_numeric"] for b in _bids(conn, "CLM84-35")] == [8250, 9435]
    blocks = _bids(conn, "CLM84-36")
    assert len(blocks) == 20
    assert [b["bid_price_numeric"] for b in blocks[::2]] == [
        2401, 507, 870, 1814.50, 2516, 630, 489.90, 9228.40, 150, 9378.40,
    ]
    assert [b["bid_price_numeric"] for b in blocks[17::2]] == [2000, 11228.40]
    assert all(b["hst_basis"] is None for b in blocks)
    order, = _awards(conn, "CLM84-36")
    assert order["award_amount_numeric"] == 9378.40 and "Provincial Sales Tax" in order["lot"]
    assert not _bids(conn, "CLM84-37")
    septic, = _awards(conn, "CLM84-37")
    assert septic["award_date"] == "1984-11-14" and septic["award_amount_numeric"] == 7950


def test_1984_computer_omissions_and_tracksetter_package(conn, books):
    review.import_year(conn, books, year=1984)
    ref = EXECUTIVE + "#page=787"
    rows = _bids(conn, ref)
    assert [b["bid_price_numeric"] for b in rows] == [
        10519.08, 8979.35, 9713.65, 9546.89, 9878.15, 9151.80, 9280.02, 9457.64, 10331.56,
    ]
    assert [i for i, b in enumerate(rows) if b["lot"]] == [2, 3, 4, 7]
    assert all(b["status"] == "not_stated" for b in rows)
    order, = _awards(conn, ref)
    assert order["supplier_name_raw"] == "ASAP Computer Products" and order["award_amount_numeric"] == 8979.35
    assert "ceiling" in order["lot"] and order["award_date"] == "1984-11-28"
    assert not _bids(conn, "CLM84-38")
    groomer, = _awards(conn, "CLM84-38")
    assert groomer["supplier_name_raw"] == "Track Vehicle Repair" and groomer["award_amount_numeric"] == 14179.47


def test_1984_bellamy_slope_study_and_geotechnical_addition(conn, books):
    review.import_year(conn, books, year=1984)
    ref = EXECUTIVE + "#page=396&search=Bellamy"
    assert not _bids(conn, ref)
    study, extra = sorted(_awards(conn, ref), key=lambda a: a["award_date"])
    assert study["supplier_name_raw"] == "Cumming-Cockburn & Associates Limited"
    assert study["award_date"] == "1984-07-18" and study["award_amount_numeric"] == 27400
    assert "mapping" in study["lot"]
    assert extra["supplier_name_raw"] == "Cumming-Cockburn & Associates Ltd."
    assert extra["award_date"] == "1984-12-12" and extra["award_amount_numeric"] == 2000


def test_1984_bruces_mill_tied_snowmobile_and_second_price_for_breathing_apparatus(conn, books):
    review.import_year(conn, books, year=1984)
    for ref, prices, supplier, approved in [
        ("CLM84-41", [6381.87, 6381.87], "Central Outboard Marine Equipment", 6381.87),
        ("CLM84-42", [1871.43, 2024.44], "Kristo Foam Industries Inc.", 1871.43),
        ("CLM84-45", [4723.25, 4773.27, 4979.39], "Mine Safety Appliances", 4773.27),
        ("CLM84-46", [7920, 8600, 11815], "Ballantrae Contracting Ltd.", 7920),
    ]:
        rows = _bids(conn, ref)
        assert [b["bid_price_numeric"] for b in rows] == prices
        assert all(b["status"] == "not_stated" and b["hst_basis"] is None for b in rows)
        order, = _awards(conn, ref)
        assert order["supplier_name_raw"] == supplier and order["award_amount_numeric"] == approved
        assert order["award_date"] == "1984-12-12"


def test_1984_cedar_decking_and_woodland_pavilion_glass(conn, books):
    review.import_year(conn, books, year=1984)
    deck = _bids(conn, "CLM84-43")
    assert [b["bid_price_numeric"] for b in deck] == [1.04, 1.1, 1.24, 1.36, 3536, 3740, 4216, 4624]
    assert deck[0]["lot"] != deck[4]["lot"]
    decking, = _awards(conn, "CLM84-43")
    assert decking["supplier_name_raw"] == "Hanford Lumber" and decking["award_amount_numeric"] == 3536
    glass = EXECUTIVE + "#page=798"
    assert [b["bid_price_numeric"] for b in _bids(conn, glass)] == [35200, 35500, 35870, 37946]
    approved, = _awards(conn, glass)
    assert approved["supplier_name_raw"] == "Mississauga Glass & Mirror Ltd."
    assert approved["award_date"] == decking["award_date"] == "1984-12-12"


def test_1984_book_includes_january_1985_vehicle_and_door_orders(conn, books):
    review.import_year(conn, books, year=1984)
    assert not _bids(conn, "CLM84-44")
    tracked, = _awards(conn, "CLM84-44")
    assert tracked["award_amount_numeric"] == 31736.20 and "1971 J-5" in tracked["lot"]
    rows = _bids(conn, "CLM85-01")
    assert [b["bid_price_numeric"] for b in rows] == [72638.02, 75114, 76198.98, 81084.60, 83453.58]
    assert rows[2]["bidder_name_raw"] == rows[3]["bidder_name_raw"] == "Edwards Equipment"
    assert (rows[2]["lot"], rows[3]["lot"]) == ("MF30E", "MF50E")
    tractors, = _awards(conn, "CLM85-01")
    assert tractors["award_amount_numeric"] == 72638.02
    doors = EXECUTIVE + "#page=818"
    assert [b["bid_price_numeric"] for b in _bids(conn, doors)] == [11382, 18714, 4465]
    fire, overhead = _awards(conn, doors)
    assert (fire["award_amount_numeric"], overhead["award_amount_numeric"]) == (4465, 11382)
    assert fire["supplier_name_raw"] == overhead["supplier_name_raw"] == "Amstel Manufacturing Inc."
    assert all(a["award_date"] == "1985-01-23" for a in [tracked, tractors, fire, overhead])


def test_1984_stanwood_uses_decisions_and_keeps_january_geotechnical_work(conn, books):
    review.import_year(conn, books, year=1984)
    ref = EXECUTIVE + "#page=476"
    assert not _bids(conn, ref)
    base, change = sorted(_awards(conn, ref), key=lambda a: a["award_date"])
    assert base["supplier_name_raw"] == "Golder Associates Ltd."
    assert base["award_date"] == "1984-09-05" and base["award_amount_numeric"] == 10000
    assert change["supplier_name_raw"] == "Golder Associates Limited"
    assert change["award_date"] == "1985-01-23" and change["award_amount_numeric"] == 4500
    assert "monitoring" in change["lot"]


def test_1984_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-1984"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 60, "agency_bid": 391, "agency_award": 82}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 391 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 348
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 213
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 1


@pytest.mark.parametrize("doc", ["198135"])
def test_1984_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_1984.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=1984)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

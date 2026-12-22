"""The 1979 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

EXECUTIVE = review._url(212754)
NEXT_EXECUTIVE = review._url(212815)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_1979.toml"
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


def test_1979_humber_east_opening_controls_over_later_progress_reports(conn, books):
    review.import_year(conn, books, year=1979)
    ref = EXECUTIVE + "#page=250"
    tenders = _bids(conn, ref)
    assert len(tenders) == 6
    assert all(t["result_stage"] == "Tender opening" and t["report_url"] == EXECUTIVE for t in tenders)
    assert tenders[0]["bidder_name_raw"] == "M.A. Butt"
    assert tenders[0]["bid_price_numeric"] == 780711
    assert tenders[3]["bidder_name_raw"] == "D.A. Campbell-Disher Farrand"
    assert tenders[-1]["bid_price_numeric"] == 1056724
    award, reduction = sorted(_awards(conn, ref), key=lambda a: a["award_date"])
    assert reduction["award_date"] == "1979-07-11"
    assert reduction["award_amount"] == "Decrease of $16,788.35"
    assert reduction["award_amount_numeric"] is None and "Province" in reduction["lot"]
    assert award["award_date"] == "1979-06-13" and award["award_amount_numeric"] == 780711
    assert _call(conn, ref)["closing_date"] is None


def test_1979_duffin_creek_original_and_four_decisions_cover_six_extra_orders(conn, books):
    review.import_year(conn, books, year=1979)
    ref = EXECUTIVE + "#page=282"
    tenders = _bids(conn, ref)
    assert len(tenders) == 7 and "W.C.-61" in _call(conn, ref)["title"]
    assert tenders[0]["bid_price_numeric"] == 540090 and tenders[0]["status"] == "not_stated"
    assert tenders[1]["bid_price_numeric"] == 548480 and tenders[1]["status"] == "compliant"
    assert tenders[-1]["bid_price_numeric"] == 730625.12
    rows = sorted(_awards(conn, ref), key=lambda a: a["award_date"])
    assert {a["supplier_name_raw"] for a in rows} == {"Disher-Farrand Limited"}
    assert [(a["award_date"], a["award_amount_numeric"], a["report_url"]) for a in rows] == [
        ("1979-07-11", 526468, EXECUTIVE),
        ("1979-10-24", 11000, EXECUTIVE),
        ("1979-12-19", 16309.22, EXECUTIVE),
        ("1980-02-13", 13732.33, NEXT_EXECUTIVE),
        ("1980-09-10", 2653.54, NEXT_EXECUTIVE),
    ]
    assert "3, 4 and 5" in rows[3]["lot"]


def test_1979_canyon_construction_and_construction_engineering_are_distinct(conn, books):
    review.import_year(conn, books, year=1979)
    ref = EXECUTIVE + "#page=362"
    tenders = _bids(conn, ref)
    assert len(tenders) == 7 and all(b["result_stage"] == "Tender opening" for b in tenders)
    assert tenders[5]["bidder_name_raw"] == "Gazzola Construction Limited"
    assert tenders[5]["bid_price_numeric"] == 131201.85
    first, extra = sorted(_awards(conn, ref), key=lambda a: a["award_date"])
    assert first["supplier_name_raw"] == extra["supplier_name_raw"] == "Gazzola Paving Limited"
    assert first["award_date"] == "1979-09-05" and first["award_amount_numeric"] == 131201.85
    assert extra["award_date"] == "1979-12-19" and extra["award_amount_numeric"] == 3685.68
    study = EXECUTIVE + "#page=371&search=Chisholm"
    proposal, = _bids(conn, study)
    assert proposal["result_stage"] == "Proposal submissions" and proposal["bid_price"] is None
    supervision, = _awards(conn, study)
    assert supervision["supplier_name_raw"] == "Chisholm, Fleming and Associates"
    assert supervision["award_amount_numeric"] == 19800 and "Estimated" in supervision["lot"]


def test_1979_bluffers_park_keeps_two_tender_lists_separate(conn, books):
    review.import_year(conn, books, year=1979)
    cases = [
        (99, 6, 339872, "1979-03-28", 199900),
        (243, 7, 275000, "1979-06-13", 171288),
    ]
    for page, count, high, date, low in cases:
        ref = EXECUTIVE + f"#page={page}"
        bids = _bids(conn, ref)
        assert len(bids) == count and all(b["result_stage"] == "Tender submissions" for b in bids)
        assert bids[-1]["bid_price_numeric"] == high
        award, = _awards(conn, ref)
        assert award["award_date"] == date and "Ministry" in award["lot"]
        assert award["supplier_name_raw"] == "Disher Farrand Limited"
        assert bids[0]["bid_price_numeric"] == low == award["award_amount_numeric"]
    fence = EXECUTIVE + "#page=243&search=Fence"
    bids = _bids(conn, fence)
    assert [b["bid_price_numeric"] for b in bids] == [12499, 11254, 11372, 12803]
    assert all(b["result_stage"] == "Quotation submissions" for b in bids)
    assert _awards(conn, fence)[0]["supplier_name_raw"] == "Roma Fence Limited"


def test_1979_registers_keep_the_range_and_suitability_choice(conn, books):
    review.import_year(conn, books, year=1979)
    ref = EXECUTIVE + "#page=244"
    bids = _bids(conn, ref)
    assert len(bids) == 5 and sum(b["lot"] == "Two units" for b in bids) == 2
    ibm, = [b for b in bids if b["bidder_name_raw"] == "I.B.M."]
    assert ibm["bid_price"] == "$4,000 - $6,000" and ibm["bid_price_numeric"] is None
    assert ibm["lot"] == "One unit"
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "Sweda Sales Register Systems"
    assert award["award_amount_numeric"] == 2840 and "Two" in award["lot"]


def test_1979_kortright_counts_one_reply_each_and_keeps_printing_fees(conn, books):
    review.import_year(conn, books, year=1979)
    paving, = _bids(conn, "79-32")
    assert paving["bid_price_numeric"] == 13 and "square yard" in paving["price_header"]
    paving_order, = _awards(conn, "79-32")
    assert paving_order["award_amount_numeric"] == 9100 and "Estimated" in paving_order["lot"]
    steps, = _bids(conn, "79-33")
    assert steps["bidder_name_raw"] == "Leslie L. Solty & Sons Limited"
    assert steps["bid_price_numeric"] == 2800
    printing = EXECUTIVE + "#page=245"
    assert len(_bids(conn, printing)) == 3
    assert {a["award_amount_numeric"] for a in _awards(conn, printing)} == {1490, 175}


def test_1979_and_1980_machine_rentals_use_only_the_named_quotations(conn, books):
    review.import_year(conn, books, year=1979)
    for page, date, name in [(12, "1979-02-14", "Mark O'Connor"), (673, "1980-01-23", "Mark O'Conoor")]:
        ref = EXECUTIVE + f"#page={page}"
        offers = _bids(conn, ref)
        assert [b["bidder_name_raw"] for b in offers] == ["Sartor & Susin Limited", name]
        assert all(b["bid_price"] is None for b in offers)
        orders = _awards(conn, ref)
        assert {a["supplier_name_raw"] for a in orders} == {"Sartor & Susin Limited", name}
        assert all(a["award_amount"] is None and a["award_date"] == date for a in orders)


def test_1979_vehicle_trade_ins_keep_actual_responses_and_lowest_proper_quote(conn, books):
    review.import_year(conn, books, year=1979)
    cases = [
        ("79-02", 5, 4655.65, 5874.38),
        ("79-03", 5, 6026.98, 7560.70),
        ("79-04", 6, 7791.44, 12344.26),
        ("79-05", 6, 31726.87, 42270.80),
        ("79-06", 7, 4040.18, 7720.05),
        ("79-11", 5, 22982.65, 28034),
    ]
    for ref, count, amount, high in cases:
        bids = _bids(conn, ref)
        assert len(bids) == count and bids[-1]["bid_price_numeric"] == high
        assert all("taxes" in b["price_header"] for b in bids)
        award, = _awards(conn, ref)
        assert award["award_amount_numeric"] == amount
    wagons = _bids(conn, "79-03")
    assert wagons[0]["bid_price_numeric"] == 5251.64 and wagons[0]["status"] == "not_stated"
    assert wagons[1]["status"] == "compliant"
    assert _awards(conn, "79-03")[0]["supplier_name_raw"] == "Eric Matson Motors Limited"


def test_1979_pickup_rentals_preserve_the_excess_mileage_discrepancy(conn, books):
    review.import_year(conn, books, year=1979)
    bids = _bids(conn, "79-07")
    assert [b["bid_price_numeric"] for b in bids] == [395, 440, 370, 280, 295]
    assert "6¢ a mile" in bids[-1]["price_header"]
    awards = _awards(conn, "79-07")
    assert {a["award_amount"] for a in awards} == {"$280.00/month", "$295.00/month"}
    assert all("12¢ a mile" in a["lot"] and a["award_amount_numeric"] is None for a in awards)


def test_1979_paper_and_fire_equipment_keep_unit_prices_and_one_order_each(conn, books):
    review.import_year(conn, books, year=1979)
    for ref, lots, suppliers, firm, amount in [
        ("79-14", 4, 3, "G.H. Wood", 6500.30),
        ("79-17", 3, 2, "Dyer & Miller Brothers Limited", 4233.81),
    ]:
        bids = _bids(conn, ref)
        assert len(bids) == lots * suppliers and len({b["lot"] for b in bids}) == lots
        award, = _awards(conn, ref)
        assert award["supplier_name_raw"] == firm and award["award_amount_numeric"] == amount
    assert [b["bid_price_numeric"] for b in _bids(conn, "79-14")[:4]] == [31.45, 32.41, 14.74, 20.55]


def test_1979_conservation_area_equipment_preserves_hourly_rates_and_float_move(conn, books):
    review.import_year(conn, books, year=1979)
    rates = _bids(conn, "79-12")
    assert len(rates) == 17
    extra, = [b for b in rates if b["lot"] == "Float move"]
    assert extra["bid_price"] == "$60.00 to $90.00 each" and extra["bid_price_numeric"] is None
    assert extra["bidder_name_raw"] == "AMBLER-COURTNEY"
    assert [b["bid_price_numeric"] for b in rates if b["lot"] == "TD 15 dozer"] == [34.5]
    assert [b["bid_price_numeric"] for b in rates if b["lot"] == "Motor scraper"] == [46, 48, 45]
    orders = _awards(conn, "79-12")
    assert len(orders) == 6 and all(a["award_amount_numeric"] is None for a in orders)
    assert {a["supplier_name_raw"] for a in orders} == {"Herbert M. Davis Construction Limited"}


def test_1979_picnic_material_and_frames_have_separate_numbers_and_price_units(conn, books):
    review.import_year(conn, books, year=1979)
    assert [b["bid_price_numeric"] for b in _bids(conn, "79-01")] == [1802.74, 1814.29, 1914.25, 1980.30]
    assert [b["bid_price_numeric"] for b in _bids(conn, "79-01A")] == [52.97, 60.68, 78.11]
    assert _awards(conn, "79-01")[0]["award_amount_numeric"] == 1802.74
    assert _awards(conn, "79-01A")[0]["award_amount"] == "$52.97 each"


def test_1979_canoe_trailer_has_only_a_purchase_while_saws_and_spade_have_quotes(conn, books):
    review.import_year(conn, books, year=1979)
    assert _bids(conn, "79-19") == []
    assert _awards(conn, "79-19")[0]["award_amount_numeric"] == 650
    for ref, name, value in [
        ("79-15", "Outdoor Power Equipment", 1853.19),
        ("79-18", "Vermeer of Canada Limited", 6678.27),
    ]:
        offer, = _bids(conn, ref)
        assert offer["bidder_name_raw"] == name and offer["bid_price_numeric"] == value


def test_1979_lake_st_george_septic_phases_exclude_three_nonbids(conn, books):
    review.import_year(conn, books, year=1979)
    for page, amounts, winner, date in [
        (126, [10289, 10200, 9320], "Harry Smith", "1979-04-11"),
        (620, [4500, 4760], "Burns Septic Tank Company Limited", "1979-12-05"),
    ]:
        ref = EXECUTIVE + f"#page={page}"
        assert [b["bid_price_numeric"] for b in _bids(conn, ref)] == amounts
        award, = _awards(conn, ref)
        assert award["supplier_name_raw"] == winner and award["award_date"] == date
        assert award["award_amount_numeric"] == min(amounts)


def test_1979_fencing_waterline_and_kortright_paving_use_the_printed_units(conn, books):
    review.import_year(conn, books, year=1979)
    assert len(_bids(conn, "79-13")) == 4
    assert _awards(conn, "79-13")[0]["award_amount_numeric"] == 5124.16
    pipe = _bids(conn, "79-22")
    assert len(pipe) == 4
    assert {b["bidder_name_raw"] for b in pipe} == {"Jack Gilbert & Sons", "Harry Smith & Sons"}
    assert {b["bid_price"] for b in pipe} == {"70¢", "$3.60", "$2,240.00", "$11,520.00"}
    assert _awards(conn, "79-22")[0]["award_amount_numeric"] == 2240
    for ref, unit, amounts, total in [
        ("79-20", "square yard", [14, 19], 2450),
        ("79-21", "square foot", [1.43, 1.05], 1700),
    ]:
        prices = _bids(conn, ref)
        assert all(unit in b["price_header"] for b in prices)
        assert [b["bid_price_numeric"] for b in prices] == amounts
        assert _awards(conn, ref)[0]["award_amount_numeric"] == total


def test_1979_mower_tickets_and_hydro_orders_match_their_own_comparisons(conn, books):
    review.import_year(conn, books, year=1979)
    for ref, supplier, amount in [
        ("79-26", "Nobleton Farm Service", 1842.54),
        ("79-27", "Britannia Printers Limited", 1352.91),
        ("79-30", "Bolton Power Line Limited", 1795),
    ]:
        prices = _bids(conn, ref)
        assert len(prices) == 4
        award, = _awards(conn, ref)
        assert prices[0]["bidder_name_raw"] == supplier == award["supplier_name_raw"]
        assert prices[0]["bid_price_numeric"] == amount == award["award_amount_numeric"]


def test_1979_black_creek_keeps_two_competitions_and_the_1980_reprint(conn, books):
    review.import_year(conn, books, year=1979)
    first, later = _bids(conn, "79-1(I&E)"), _bids(conn, "80-1")
    assert len(first) == 32 and len(later) == 25
    incomplete = {b["bidder_name_raw"] for b in first + later if b["status"] == "non_compliant"}
    assert incomplete == {
        "Gaylord Lithographing Ltd.", "Decal Industries Inc.", "Efmac Printing & Graphic Services Limited"
    }
    assert all((b["bid_price"] is None) == (b["status"] == "non_compliant") for b in first + later)
    assert first[29]["bid_price_numeric"] == 6414.65
    assert later[23]["bid_price_numeric"] == 8441.68
    award, = _awards(conn, "79-1(I&E)")
    assert award["award_amount_numeric"] == 3094 and award["award_date"] == "1979-05-16"
    run, reprint = sorted(_awards(conn, "80-1"), key=lambda a: a["award_date"])
    assert run["award_date"] == "1980-01-23" and run["award_amount_numeric"] == 3171.37
    assert run["report_url"] == EXECUTIVE and run["supplier_name_raw"] == "Graphic Realm Limited"
    assert reprint["award_date"] == "1980-10-01" and reprint["award_amount_numeric"] == 1458.50
    assert reprint["report_url"] == NEXT_EXECUTIVE and reprint["supplier_name_raw"] == "Graphic Realm"


def test_1979_trail_stone_rates_and_later_quantity_share_the_may_quotation(conn, books):
    review.import_year(conn, books, year=1979)
    ref = EXECUTIVE + "#page=193&search=Indusmin"
    prices = _bids(conn, ref)
    assert Counter(b["bidder_name_raw"] for b in prices) == {"Indusmin": 8, "Nelson": 9}
    assert len({b["lot"] for b in prices}) == 10
    orders = _awards(conn, ref)
    assert len(orders) == 9 and all(a["award_amount_numeric"] is None for a in orders)
    initial = [a for a in orders if a["award_date"] == "1979-05-16"]
    assert len(initial) == 8 and all("600 tons" in a["lot"] for a in initial)
    later, = [a for a in orders if a["award_date"] == "1979-08-15"]
    assert "1,000 tons" in later["lot"] and later["award_amount"] is None
    assert later["supplier_name_raw"] == "Indusmin Limited"


def test_1979_dormitory_drainage_and_finishes_preserve_partial_prices(conn, books):
    review.import_year(conn, books, year=1979)
    drain = EXECUTIVE + "#page=192"
    assert _bids(conn, drain) == []
    assert _awards(conn, drain)[0]["award_amount_numeric"] == 1430
    floors = EXECUTIVE + "#page=193&search=Flooring"
    bids = _bids(conn, floors)
    assert len(bids) == 4
    assert [b["bid_price_numeric"] for b in bids if b["lot"] == "Wall"] == [980]
    assert {a["award_amount_numeric"] for a in _awards(conn, floors)} == {980, 2200}
    for suffix, price in [
        ("331&search=Carpeting", 1963.55), ("331&search=Bunk", 1967.60), ("337", 1018.61)
    ]:
        ref = EXECUTIVE + "#page=" + suffix
        assert len(_bids(conn, ref)) == 3
        assert _awards(conn, ref)[0]["award_amount_numeric"] == price


def test_1979_kitchen_setup_and_utensils_are_separate_contracts(conn, books):
    review.import_year(conn, books, year=1979)
    for page, amount, date in [(255, 13658, "1979-06-27"), (365, 1594.29, "1979-09-05")]:
        ref = EXECUTIVE + f"#page={page}"
        prices = _bids(conn, ref)
        assert len(prices) == 3
        award, = _awards(conn, ref)
        assert award["supplier_name_raw"] == "J & F Distributors"
        assert award["award_date"] == date and award["award_amount_numeric"] == amount
        if page == 255:
            assert "7 days" in prices[1]["price_header"] and "7 days" in award["lot"]


def test_1979_texaco_net_fuel_prices_exclude_posted_rates_and_discounts(conn, books):
    review.import_year(conn, books, year=1979)
    rates = _bids(conn, "79-31")
    assert [b["bid_price"] for b in rates] == ["$0.549", "$0.589", "$0.598"]
    assert all("Net" in b["price_header"] for b in rates)
    orders = _awards(conn, "79-31")
    assert len(orders) == 3 and all("posted" in a["lot"] for a in orders)
    assert all("per gallon" in a["award_amount"] and a["award_amount_numeric"] is None for a in orders)


def test_1979_cross_country_ski_awards_are_seven_rates_without_the_pooled_total(conn, books):
    review.import_year(conn, books, year=1979)
    prices = _bids(conn, "79/34")
    assert len(prices) == 23 and len({b["bidder_name_raw"] for b in prices}) == 8
    assert len([b for b in prices if b["bid_price_numeric"] == 5.95]) == 2
    orders = _awards(conn, "79/34")
    assert Counter(a["supplier_name_raw"] for a in orders) == {
        "F. Badeau Ltee": 3, "John E. Neimi": 3, "Ruko of Canada": 1
    }
    assert all(a["award_amount_numeric"] is None and "pair" in a["award_amount"] for a in orders)


def test_1979_three_summer_comparisons_exclude_the_thor_dash_and_invitations(conn, books):
    review.import_year(conn, books, year=1979)
    for ref, count, price in [
        (EXECUTIVE + "#page=293", 3, 2015.05),
        ("79-38", 3, 3195),
        ("79-43", 4, 4470.14),
    ]:
        bids = _bids(conn, ref)
        assert len(bids) == count and all(b["bidder_name_raw"] != "Thor Powerline" for b in bids)
        assert _awards(conn, ref)[0]["award_amount_numeric"] == price


def test_1979_albion_hills_switched_to_in_house_construction_before_contract(conn, books):
    review.import_year(conn, books, year=1979)
    assert [b["bid_price_numeric"] for b in _bids(conn, "79-37")] == [33415, 34640]
    assert not _awards(conn, "79-37")
    assert len(_bids(conn, "79-49")) == 9 and len(_bids(conn, "79-52")) == 2
    materials = _awards(conn, "79-49")
    assert {(a["supplier_name_raw"], a["award_amount_numeric"]) for a in materials} == {
        ("Custom Lumber", 2520.93), ("Custom Lumber", 927.56), ("Card Building Supplies Limited", 1200)
    }
    assert all(a["award_date"] == "1979-10-04" for a in materials)
    assert _awards(conn, "79-52")[0]["award_amount_numeric"] == 1759.80


def test_1979_gravel_keeps_the_october_quotes_and_only_the_november_award(conn, books):
    review.import_year(conn, books, year=1979)
    prices = _bids(conn, "79-46")
    assert [b["bid_price_numeric"] for b in prices] == [3.4, 2, 3.2, 2.2, 4.7, 3.45]
    orders = _awards(conn, "79-46")
    assert [a["award_amount"] for a in orders] == ["$3.20 per ton", "$2.20 per ton"]
    assert all(a["supplier_name_raw"] == "Lee Sand and Gravel Limited" for a in orders)
    assert all(a["award_date"] == "1979-11-14" and a["award_amount_numeric"] is None for a in orders)


def test_1979_pond_rates_keep_the_tie_and_different_delivery_terms(conn, books):
    review.import_year(conn, books, year=1979)
    fabric = EXECUTIVE + "#page=336&search=Cloth"
    prices = _bids(conn, fabric)
    assert [b["bid_price"] for b in prices] == ["5.2¢ sq.ft.", "5.2¢ sq.ft."]
    assert "Toronto" in prices[0]["price_header"] and "Milton" in prices[1]["price_header"]
    assert _awards(conn, fabric)[0]["supplier_name_raw"] == "Bay Mills Limited"
    stone = EXECUTIVE + "#page=336&search=Stone"
    assert len(_bids(conn, stone)) == 4
    assert _awards(conn, stone)[0]["award_amount"] == "$3.20 per ton"


def test_1979_mill_foundation_omits_authority_materials_from_the_labour_bid(conn, books):
    review.import_year(conn, books, year=1979)
    mill = EXECUTIVE + "#page=377"
    assert [b["bid_price_numeric"] for b in _bids(conn, mill)] == [7800, 50, 500, 5000, 50]
    orders = _awards(conn, mill)
    assert {a["award_amount"] for a in orders} == {"$5,000.00", "$50.00 per square yard"}
    assert all(a["supplier_name_raw"] == "Leo Veijola" for a in orders)


def test_1979_building_quotes_distinguish_shell_and_service_conditions(conn, books):
    review.import_year(conn, books, year=1979)
    for page, offers, price, condition in [
        (381, 2, 40420, "Province"),
        (388, 3, 2640, "P.S.T."),
        (389, 1, 86500, "bond"),
        (553, 3, 2600, None),
    ]:
        ref = EXECUTIVE + f"#page={page}"
        assert len(_bids(conn, ref)) == offers
        award, = _awards(conn, ref)
        assert award["award_amount_numeric"] == price
        if condition:
            assert condition in award["lot"]
    assert len(_bids(conn, "79-51")) == 4
    assert [(a["lot"], a["award_amount_numeric"]) for a in _awards(conn, "79-51")] == [
        ("Albion Hills", 1100), ("Cold Creek", 1800)
    ]


def test_1979_october_equipment_and_cold_creek_list_only_named_bidders(conn, books):
    review.import_year(conn, books, year=1979)
    for ref, count, price in [
        ("79-45", 4, 15782.50), ("79-50", 1, 1393.72), ("79-47", 1, None), ("79-44B", 5, 16857)
    ]:
        assert len(_bids(conn, ref)) == count
        assert _awards(conn, ref)[0]["award_amount_numeric"] == price
    assert _awards(conn, "79-47")[0]["award_amount"] == "$28.00/M"


def test_1979_dormitory_quotes_distinguish_december_fire_work_and_january_interior(conn, books):
    review.import_year(conn, books, year=1979)
    fire = EXECUTIVE + "#page=656"
    assert [b["bid_price_numeric"] for b in _bids(conn, fire)] == [27455.30, 36212]
    award, = _awards(conn, fire)
    assert award["award_amount_numeric"] == 27455.30 and "school boards" in award["lot"]
    lumber = EXECUTIVE + "#page=676"
    quotes = _bids(conn, lumber)
    assert len(quotes) == 20 and len({b["bidder_name_raw"] for b in quotes}) == 5
    assert quotes[1]["bid_price"] == "$0.2035"
    order, = _awards(conn, lumber)
    assert order["supplier_name_raw"] == "Lansing Lumber" and order["award_amount"] is None
    wiring = EXECUTIVE + "#page=677"
    assert len(_bids(conn, wiring)) == 2
    order, = _awards(conn, wiring)
    assert order["award_date"] == "1980-01-23" and order["award_amount_numeric"] == 5366.49
    assert order["report_url"] == EXECUTIVE


def test_1979_january_decisions_use_the_1980_dates_and_printed_totals(conn, books):
    review.import_year(conn, books, year=1979)
    ref = EXECUTIVE + "#page=664"
    assert [b["bid_price_numeric"] for b in _bids(conn, ref)] == [1116.15, 120.75, 1158, 80]
    carpet, = _awards(conn, ref)
    assert carpet["award_date"] == "1980-01-09" and carpet["award_amount_numeric"] == 1236.90
    assert len(_bids(conn, "79-62")) == 4
    assert _awards(conn, "79-62")[0]["award_amount_numeric"] == 3346.29
    assert Counter(b["bidder_name_raw"] for b in _bids(conn, "79-63")) == {
        "Searle Shooting Supplies": 6, "Outdoor Stores": 1, "Cochrane & Dunlop": 4
    }
    order, = _awards(conn, "79-63")
    assert order["award_amount_numeric"] == 12529 and order["award_date"] == "1980-01-23"


def test_1979_flood_damage_studies_keep_their_own_fees_and_later_additions(conn, books):
    review.import_year(conn, books, year=1979)
    study = EXECUTIVE + "#page=125"
    proposal, = _bids(conn, study)
    assert proposal["bid_price_numeric"] == 86100 and proposal["result_stage"] == "Proposal submissions"
    fees = _awards(conn, study)
    assert {(a["award_date"], a["award_amount_numeric"], a["report_url"]) for a in fees} == {
        ("1979-04-11", 86100, EXECUTIVE), ("1980-07-09", 29735, NEXT_EXECUTIVE)
    }
    environment = EXECUTIVE + "#page=191"
    assert _bids(conn, environment) == []
    assert {(a["supplier_name_raw"], a["award_amount_numeric"]) for a in _awards(conn, environment)} == {
        ("Proctor & Redfern Limited", 23000), ("Proctor & Redfern Group", 3000)
    }


def test_1979_two_programme_budgets_leave_consulting_fees_blank(conn, books):
    review.import_year(conn, books, year=1979)
    for page, firm in [(124, "Proctor and Redfern"), (189, "Environmental Applications Group")]:
        ref = EXECUTIVE + f"#page={page}"
        assert not _bids(conn, ref)
        choice, = _awards(conn, ref)
        assert choice["supplier_name_raw"] == firm and choice["award_amount"] is None


def test_1979_geocon_separate_assignments_and_two_scarborough_ceilings(conn, books):
    review.import_year(conn, books, year=1979)
    codeco = EXECUTIVE + "#page=12&search=Codeco"
    assert not _bids(conn, codeco)
    assert _awards(conn, codeco)[0]["award_amount_numeric"] == 8000
    bluffs = EXECUTIVE + "#page=150"
    assert not _bids(conn, bluffs)
    approvals = _awards(conn, bluffs)
    assert {a["award_amount_numeric"] for a in approvals} == {15000, 25000}
    assert all("ceiling" in a["lot"] and "Ministry" in a["lot"] for a in approvals)
    presley = EXECUTIVE + "#page=663"
    assert _bids(conn, presley)[0]["bid_price"] is None
    award, = _awards(conn, presley)
    assert award["award_amount_numeric"] == 3250 and award["award_date"] == "1980-01-09"


def test_1979_bruce_farm_drive_investigation_design_and_monitoring_are_distinct(conn, books):
    review.import_year(conn, books, year=1979)
    for suffix, bids, amount, day in [
        ("149", 1, 7100, "1979-04-25"),
        ("371&search=Bruce", 0, 4750, "1979-09-05"),
        ("393", 1, 4750, "1979-10-04"),
    ]:
        ref = EXECUTIVE + "#page=" + suffix
        assert len(_bids(conn, ref)) == bids
        assert all(b["bid_price"] is None for b in _bids(conn, ref))
        award, = _awards(conn, ref)
        assert award["award_amount_numeric"] == amount and award["award_date"] == day


def test_1979_consulting_approval_can_cover_a_share_of_the_proposed_cost(conn, books):
    review.import_year(conn, books, year=1979)
    ref = EXECUTIVE + "#page=190"
    bid, = _bids(conn, ref)
    assert bid["bid_price_numeric"] == 12000 and "total" in bid["price_header"]
    award, = _awards(conn, ref)
    assert award["award_amount_numeric"] == 4800 and "share" in award["lot"]
    ref = EXECUTIVE + "#page=181"
    assert not _bids(conn, ref)
    per_diem, = _awards(conn, ref)
    assert per_diem["award_amount"] == "$250.00 per day" and "15 days" in per_diem["lot"]


def test_1979_separate_programme_and_supplier_limits(conn, books):
    review.import_year(conn, books, year=1979)
    for suffix, count, amount in [
        ("86", 0, 12900), ("98&search=Motorola", 0, 15000), ("98", 1, 3850),
        ("246", 1, 2979.15), ("270", 0, 3000), ("271&search=Wynford", 0, 4900),
        ("271&search=Weir", 0, 10250), ("335", 0, 4300), ("336", 0, 7000),
        ("370&search=Sweeney", 0, 6500), ("370&search=Fernwood", 0, 4750),
        ("380", 0, 42500), ("553&search=Humber", 1, 75000),
    ]:
        ref = EXECUTIVE + "#page=" + suffix
        assert len(_bids(conn, ref)) == count
        assert _awards(conn, ref)[0]["award_amount_numeric"] == amount
    design = EXECUTIVE + "#page=80"
    bid, = _bids(conn, design)
    assert bid["bid_price"] == "$1,800.00 to $2,400.00" and bid["bid_price_numeric"] is None
    award, = _awards(conn, design)
    assert award["award_amount"] == "$1,800.00–$2,400.00" and award["award_amount_numeric"] is None


def test_1979_management_review_phase_two_appears_only_in_the_proposal(conn, books):
    review.import_year(conn, books, year=1979)
    ref = EXECUTIVE + "#page=328"
    prices = _bids(conn, ref)
    assert [b["bid_price"] for b in prices] == ["$9,000 - $11,000", "$1,000", "$50,000", "$2,000"]
    assert {b["bidder_name_raw"] for b in prices} == {"Hickling-Johnston Limited"}
    orders = _awards(conn, ref)
    assert all("Phase I " in a["lot"] and "Province" in a["lot"] for a in orders)
    assert {a["award_amount_numeric"] for a in orders} == {11000, 1000}


def test_1979_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-1979"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 101, "agency_bid": 403, "agency_award": 142}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    awards = list(conn.execute("SELECT * FROM agency_award ORDER BY id"))
    assert all(b["supplier_id"] and b["hst_basis"] is None for b in bids)
    assert all(a["supplier_id"] for a in awards)
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 295
    assert len({a["native_ref"] for a in awards} - {b["native_ref"] for b in bids}) == 19
    assert {b["native_ref"] for b in bids} - {a["native_ref"] for a in awards} == {"79-37"}
    assert Counter(b["result_stage"] for b in bids) == {
        "Quotation submissions": 357, "Proposal submissions": 13,
        "Tender opening": 20, "Tender submissions": 13,
    }
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 384
    assert sum(b["bid_price"] is None for b in bids) == 11
    assert sum(a["award_amount_numeric"] is not None for a in awards) == 98
    assert sum(a["award_amount"] is None for a in awards) == 8
    assert Counter(a["award_date"][:4] for a in awards) == {"1979": 129, "1980": 13}
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert list(conn.execute("SELECT * FROM agency_award ORDER BY id")) == awards
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 2


@pytest.mark.parametrize("doc", ["212754", "212815"])
def test_1979_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_1979.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=1979)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

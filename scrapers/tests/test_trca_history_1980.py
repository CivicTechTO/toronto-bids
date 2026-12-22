"""The 1980 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

EXECUTIVE = review._url(212815)
OPENING = review._url(212820)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_1980.toml"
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


def test_1980_humber_east_uses_one_register_and_distinguishes_approval(conn, books):
    review.import_year(conn, books, year=1980)
    ref = OPENING + "#page=1"
    prices = _bids(conn, ref)
    assert len(prices) == 19 and all(b["report_url"] == OPENING for b in prices)
    assert [b["status"] for b in prices] == ["compliant"] * 3 + ["not_stated"] * 16
    assert [b["bid_price_numeric"] for b in prices[:3]] == [173925.55, 179446.60, 180060.12]
    assert prices[10]["bid_price"] == "203;719.90" and prices[10]["bid_price_numeric"] is None
    assert prices[-1]["bid_price_numeric"] == 283710 and prices[0]["result_stage"] == "Tender opening"
    assert _call(conn, ref)["closing_date"] is None
    award, = _awards(conn, ref)
    assert award["report_url"] == EXECUTIVE and award["award_date"] == "1980-03-19"
    assert award["supplier_name_raw"] == "Graham Brothers Construction Limited"
    assert award["award_amount_numeric"] == 173925 and "Ontario" in award["lot"]


def test_1980_humber_west_site_servicing_is_a_separate_opening(conn, books):
    review.import_year(conn, books, year=1980)
    ref = OPENING + "#page=2"
    rates = _bids(conn, ref)
    assert [b["bid_price_numeric"] for b in rates] == [198031, 211570.50, 257940, 271796, 290434.02]
    assert all(b["report_url"] == OPENING and b["status"] == "not_stated" for b in rates)
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "Badner Construction Limited"
    assert award["report_url"] == EXECUTIVE and award["award_date"] == "1980-08-06"
    assert award["award_amount_numeric"] == 198031


def test_1980_milne_dam_first_opening_has_no_award_after_retender(conn, books):
    review.import_year(conn, books, year=1980)
    first, second = (EXECUTIVE + "#page=" + page for page in ["348", "361"])
    initial = _bids(conn, first)
    later = _bids(conn, second)
    assert [b["bid_price_numeric"] for b in initial] == [63283, 67727] and not _awards(conn, first)
    assert [b["bid_price_numeric"] for b in later] == [48392, 51303, 63915]
    assert all(b["result_stage"] == "Tender opening" for b in initial + later)
    award, = _awards(conn, second)
    assert initial[1]["bidder_name_raw"] == later[0]["bidder_name_raw"] == award["supplier_name_raw"]
    assert award["award_amount_numeric"] == 48392 and award["award_date"] == "1980-09-10"


def test_1980_indian_line_opening_names_two_incomplete_tenders(conn, books):
    review.import_year(conn, books, year=1980)
    ref = "CLM80-28"
    prices = _bids(conn, ref)
    assert [p["bid_price_numeric"] for p in prices] == [45000, 54600, None, None]
    assert [p["status"] for p in prices] == ["compliant", "not_stated", "non_compliant", "non_compliant"]
    assert all(p["result_stage"] == "Tender opening" and p["report_url"] == EXECUTIVE for p in prices)
    order, = _awards(conn, ref)
    assert order["supplier_name_raw"] == "Holley Electric Limited" and "contingencies" in order["lot"]
    assert order["award_date"] == "1980-10-01" and order["award_amount_numeric"] == 45000


def test_1980_index_separates_walkaround_from_authority_brochure(conn, books):
    review.import_year(conn, books, year=1980)
    for ref, title, date, supplier, costs in [
        ("80-2", "Walkaround", "1980-02-13", "Graphic Production Services", [2183.31, 2519.20, 5648.56]),
        ("80-2(I&E)", "Authority", "1980-08-20", "Graphic Realm",
         [8887.21, 9909, 11436, 12164.51, 12946, 13225, 13843.98, 15530.45]),
        ("80-3(I&E)", "Kortright", "1980-08-20", "Graphic Realm",
         [4490.26, 6101.25, 6693.75, 6905.25, 6974.54, 7076, 7569.29, 7913.35]),
    ]:
        assert title in _call(conn, ref)["title"]
        rows = _bids(conn, ref)
        assert [b["bid_price_numeric"] for b in rows] == costs
        assert all(
            b["report_url"] == EXECUTIVE and b["result_stage"] == "Quotation submissions" for b in rows
        )
        award, = _awards(conn, ref)
        assert award["supplier_name_raw"] == supplier and award["report_url"] == EXECUTIVE
        assert award["award_amount_numeric"] == costs[0] and award["award_date"] == date


def test_1980_watershed_highlights_preserve_bid_and_approval_transposition(conn, books):
    review.import_year(conn, books, year=1980)
    ref = EXECUTIVE + "#page=161&search=Highlights"
    first, second = _bids(conn, ref)
    assert first["bid_price_numeric"] == 6970 and "includes" in first["price_header"]
    assert second["bid_price_numeric"] == 6994 and "plus" in second["price_header"]
    awarded, = _awards(conn, ref)
    assert awarded["supplier_name_raw"] == "Web Offset Publications Limited"
    assert awarded["award_amount_numeric"] == 6790 and awarded["award_date"] == "1980-04-30"
    assert "Plus Federal" in awarded["lot"]


def test_1980_biennial_report_uses_real_january_1981_meeting_date(conn, books):
    review.import_year(conn, books, year=1980)
    ref = "80-5(I&E)"
    prices = _bids(conn, ref)
    assert [p["bid_price_numeric"] for p in prices] == [4898.46, 5125, 5754, 5773.18, 5854.83, 6876, 7820]
    award, = _awards(conn, ref)
    assert award["award_amount_numeric"] == 4898.46 and award["award_date"] == "1981-01-14"
    assert award["supplier_name_raw"] == "Graphic Realm Limited" and "Including Federal" in award["lot"]


def test_1980_paper_matrix_does_not_award_the_three_totals_as_more_lots(conn, books):
    review.import_year(conn, books, year=1980)
    ref = "CLM80-04"
    prices = _bids(conn, ref)
    assert len(prices) == 15 and len({p["lot"] for p in prices}) == 5
    assert [p["bid_price_numeric"] for p in prices if p["lot"] == "Total"] == [7678.50, 8714, 9760]
    orders = _awards(conn, ref)
    assert sorted(o["award_amount_numeric"] for o in orders) == [1085, 1557, 1711.50, 3325]
    assert all(o["supplier_name_raw"] == "Kimberly-Clark Canada Limited" for o in orders)
    assert all(o["award_date"] == "1980-02-13" and "Provincial" in o["lot"] for o in orders)


def test_1980_vehicle_rentals_keep_both_durations_and_bristol_partial(conn, books):
    review.import_year(conn, books, year=1980)
    ref = "CLM80-07"
    rates = _bids(conn, ref)
    assert len(rates) == 17 and all("Monthly" in b["price_header"] for b in rates)
    assert [r["bid_price_numeric"] for r in rates if r["status"] == "non_compliant"] == [515, 515]
    assert rates[0]["bid_price_numeric"] == 304.75 and rates[3]["bid_price_numeric"] == 287.50
    orders = _awards(conn, ref)
    assert len(orders) == 3 and all(o["award_amount_numeric"] is None for o in orders)
    assert all("over 6 months" in o["award_amount"] and "1,920" in o["lot"] for o in orders)
    assert all(o["supplier_name_raw"] == "Somerville Car & Truck Rental Limited" for o in orders)


def test_1980_stream_loaders_and_canoes_keep_floating_and_delivery_terms(conn, books):
    review.import_year(conn, books, year=1980)
    loaders = _bids(conn, "CLM80-05")
    assert [b["bid_price_numeric"] for b in loaders] == [1400, 25, 1500, 21]
    assert "hour" in loaders[1]["price_header"] and "month" in loaders[0]["price_header"]
    hire, = _awards(conn, "CLM80-05")
    assert "$25.00 per hour" in hire["award_amount"] and hire["award_amount_numeric"] is None
    offers = _bids(conn, "CLM80-13")
    assert [b["bid_price_numeric"] for b in offers] == [350, 590, 243.55]
    assert "including delivery" in offers[-1]["price_header"]
    assert "plus delivery" in offers[0]["price_header"]
    canoes, = _awards(conn, "CLM80-13")
    assert canoes["award_amount"] == "$243.55 each" and canoes["award_date"] == "1980-03-05"


def test_1980_pavilion_plants_and_sod_distinguish_missing_incomplete_and_priced(conn, books):
    review.import_year(conn, books, year=1980)
    hood = _bids(conn, "CLM80-14")
    assert [r["bid_price_numeric"] for r in hood] == [4479.77, 5335]
    assert _awards(conn, "CLM80-14")[0]["award_date"] == "1980-03-19"
    ref = EXECUTIVE + "#page=134"
    plants = _bids(conn, ref)
    assert [p["status"] for p in plants] == ["compliant"] * 4 + ["non_compliant"] * 3
    assert plants[5]["bidder_name_raw"] == "Sheridan Nurseries Ltd."
    assert plants[5]["bid_price_numeric"] == 5582.87
    order, = _awards(conn, ref)
    assert order["award_amount_numeric"] == 15973.75 and order["award_date"] == "1980-04-02"
    sod = _bids(conn, "CLM80-10")
    assert [s["bid_price_numeric"] for s in sod] == [0.38, 0.55, 0.56]
    assert "roll" in sod[0]["price_header"] and _awards(conn, "CLM80-10")[0]["award_amount_numeric"] == 1368


def test_1980_boyd_workshop_and_claireville_fence_count_actual_responses(conn, books):
    review.import_year(conn, books, year=1980)
    for ref, count, amount, supplier in [
        ("CLM80-12", 4, 13850, "L.B. Construction"),
        ("CLM80-20", 3, 2085, "Roma Fence Limited"),
    ]:
        assert len(_bids(conn, ref)) == count
        award, = _awards(conn, ref)
        assert award["supplier_name_raw"] == supplier and award["award_amount_numeric"] == amount
        assert award["award_date"] == "1980-04-30"


def test_1980_workshop_well_uses_extended_depth_total_and_printed_name(conn, books):
    review.import_year(conn, books, year=1980)
    ref = EXECUTIVE + "#page=148"
    rates = _bids(conn, ref)
    assert [r["bid_price_numeric"] for r in rates] == [18, 150, 19, 68]
    assert all("per foot" in r["price_header"] for r in rates)
    assert "$77.00" in rates[3]["price_header"]
    award, = _awards(conn, ref)
    assert "135" in award["lot"] and award["supplier_name_raw"] == "Roger Boadway Enteprises Limited"
    assert award["award_date"] == "1980-05-28" and award["award_amount_numeric"] == 2975


def test_1980_fertilizer_and_picnic_table_unit_prices_and_printed_totals(conn, books):
    review.import_year(conn, books, year=1980)
    rates = _bids(conn, "CLM80-17")
    assert [r["bid_price_numeric"] for r in rates] == [184.12, 185, 185.25]
    assert _awards(conn, "CLM80-17")[0]["award_amount_numeric"] == 2209.44
    ref = EXECUTIVE + "#page=148&search=Picnic"
    prices = _bids(conn, ref)
    assert [o["bid_price_numeric"] for o in prices] == [74.50, 65.50]
    assert all(o["result_stage"] == "Proposal submissions" for o in prices)
    orders = _awards(conn, ref)
    assert all(o["award_date"] == "1980-04-16" for o in orders)
    assert {o["supplier_name_raw"]: o["award_amount_numeric"] for o in orders} == {
        "Table Top Furniture": 6745, "Group Seven Sales": 1310,
    }


def test_1980_price_units_for_weed_spray_dust_control_and_sand(conn, books):
    review.import_year(conn, books, year=1980)
    amounts = _bids(conn, "CLM80-22")
    assert [a["bid_price_numeric"] for a in amounts] == [10.25, 11.25, 12.50, 13.10]
    assert all("gallon" in a["price_header"] for a in amounts)
    spray, = _awards(conn, "CLM80-22")
    assert spray["award_date"] == "1980-05-14" and spray["award_amount_numeric"] == 2460
    chloride = _bids(conn, "CLM80-21")
    assert [b["bid_price"] for b in chloride] == [".18¢/gallon", ".349¢/gallon", ".351¢/gallon"]
    assert all(b["bid_price_numeric"] is None for b in chloride)
    assert "Albion Hills" in chloride[1]["lot"] and "Boyd" in chloride[2]["lot"]
    dust, = _awards(conn, "CLM80-21")
    assert dust["award_amount"] == ".18¢/gallon" and dust["award_amount_numeric"] is None
    sand = _bids(conn, "CLM80-32")
    assert [b["bid_price_numeric"] for b in sand] == [7.90, 9.85, 15.25, 20]
    assert "only" in sand[3]["price_header"] and sand[1]["bidder_name_raw"] == "A.J. Chapman Constructon"
    order, = _awards(conn, "CLM80-32")
    assert order["award_amount"] == "$7.90 per ton" and order["award_date"] == "1980-10-29"


def test_1980_septic_systems_and_rainbow_trout_exclude_non_responses(conn, books):
    review.import_year(conn, books, year=1980)
    firm = "Harry Smith & Sons Contracting"
    for ref, date, prices, awarded, name in [
        ("CLM80-27", "1980-09-10", [10680, 13500, 13600, 16062], 10680, firm),
        ("CLM80-31", "1980-10-01", [1350, 1575], 1350, "Springvalley Trout Hatchery Limited"),
        ("CLM80-33", "1980-10-15", [6475, 2600], 2600, firm),
    ]:
        assert [b["bid_price_numeric"] for b in _bids(conn, ref)] == prices
        order, = _awards(conn, ref)
        assert order["supplier_name_raw"] == name and order["award_date"] == date
        assert order["award_amount_numeric"] == awarded
    assert _call(conn, "CLM80-30") is None


def test_1980_trail_stone_keeps_grade_and_delivery_method(conn, books):
    review.import_year(conn, books, year=1980)
    ref = EXECUTIVE + "#page=234"
    rows = _bids(conn, ref)
    assert len(rows) == 12 and len({b["lot"] for b in rows}) == 6
    first = [b["bid_price_numeric"] for b in rows if b["bidder_name_raw"] == "INDUSMIN"]
    assert first == [5.85, 4.90, 5.85, 4.90, 4.85, 3.90]
    orders = _awards(conn, ref)
    assert len(orders) == 6 and all(o["award_amount_numeric"] is None for o in orders)
    assert all(o["award_date"] == "1980-05-28" and o["supplier_name_raw"] == "Indusmin" for o in orders)
    assert {o["lot"] for o in orders} == {b["lot"] for b in rows}


def test_1980_dormitory_insulation_and_drywall_preserve_sizes_and_rates(conn, books):
    review.import_year(conn, books, year=1980)
    for page, supplier, day, rows, units, costs in [
        (16, "Burnell Graham Lumber", "1980-02-13", 6, "per bag", [14.18, 20.36]),
        (121, "Lansing Lumber", "1980-03-19", 12, "per sheet", [3.72, 4.19, 4.81]),
    ]:
        ref = EXECUTIVE + f"#page={page}"
        prices = _bids(conn, ref)
        assert len(prices) == rows and all(units in b["price_header"] for b in prices)
        assert [b["bid_price_numeric"] for b in prices if b["bidder_name_raw"] == supplier] == costs
        orders = _awards(conn, ref)
        assert len(orders) == len(costs)
        assert {o["lot"] for o in orders} == {b["lot"] for b in prices}
        assert all(o["supplier_name_raw"] == supplier and o["award_date"] == day for o in orders)
        assert all(units in o["award_amount"] and o["award_amount_numeric"] is None for o in orders)


def test_1980_dormitory_quotations_keep_nonlowest_selection_and_skip_two_declines(conn, books):
    review.import_year(conn, books, year=1980)
    for key, date, prices, cost in [
        ("145", "1980-04-16", [4100, 4145, 4300], 4100),
        ("161&search=Floors", "1980-04-30", [4600, 5250, 5500], 4600),
        ("187&search=Carpeting", "1980-05-14", [2062.50, 2064, 2762.50], 2064),
        ("187&search=Drapes", "1980-05-14", [1254.82, 1341.21], 1254.82),
        ("187&search=Mattresses", "1980-05-14", [1260, 1881], 1260),
    ]:
        ref = EXECUTIVE + "#page=" + key
        bids = _bids(conn, ref)
        assert [r["bid_price_numeric"] for r in bids] == prices
        awarded, = _awards(conn, ref)
        assert awarded["award_amount_numeric"] == cost and awarded["award_date"] == date
        if "Carpeting" in key:
            assert awarded["supplier_name_raw"] == "The Robert Simpson Company Limited"
            assert all(r["status"] == "not_stated" for r in bids)


def test_1980_fire_retardant_replacement_uses_reviewed_eligibility_and_final_approval(conn, books):
    review.import_year(conn, books, year=1980)
    ref = EXECUTIVE + "#page=246"
    offers = _bids(conn, ref)
    assert [o["bid_price_numeric"] for o in offers] == [3650, 4136, 4300]
    assert [o["status"] for o in offers] == ["non_compliant", "compliant", "not_stated"]
    winner, = _awards(conn, ref)
    assert winner["supplier_name_raw"] == offers[1]["bidder_name_raw"] == "Cam-al Spray Limited"
    assert winner["award_amount_numeric"] == 4136 and winner["award_date"] == "1980-08-06"


def test_1980_kortright_dishwasher_matrix_keeps_table_sizes_and_delivery(conn, books):
    review.import_year(conn, books, year=1980)
    ref = EXECUTIVE + "#page=235&search=Dishwashing"
    prices = _bids(conn, ref)
    assert len(prices) == 17
    assert [p["bid_price_numeric"] for p in prices if p["lot"] == "Total"] == [4418, 4598, 5115, 5421, 7772]
    large, = [p for p in prices if p["lot"] == "Dish tabling, 5 × 6 feet"]
    assert large["bidder_name_raw"] == "J&F DISTRIBUTORS" and large["bid_price_numeric"] == 1440
    assert {p["bid_price_numeric"] for p in prices if p["lot"] == "Delivery"} == {50, 200}
    order, = _awards(conn, ref)
    assert order["award_amount_numeric"] == 4598 and order["supplier_name_raw"] == "J&F Distributors"


def test_1980_kortright_dishes_keep_per_dozen_offers_separate_from_order_ceiling(conn, books):
    review.import_year(conn, books, year=1980)
    ref = EXECUTIVE + "#page=235&search=Dishes"
    prices = _bids(conn, ref)
    assert len(prices) == 29 and len({b["lot"] for b in prices}) == 10
    assert all(
        "per dozen" in p["price_header"] and p["result_stage"] == "Proposal submissions" for p in prices
    )
    assert [p["bid_price_numeric"] for p in prices if p["lot"] == "Soup bowl"] == [30.75, 33.25]
    assert [p["bid_price_numeric"] for p in prices if p["lot"] == "6½-inch plate"] == [17.60, 19.05, 18.97]
    order, = _awards(conn, ref)
    assert order["supplier_name_raw"] == "Royal Doulton" and order["award_amount_numeric"] == 6000
    assert order["award_date"] == "1980-05-28" and "ceiling" in order["lot"]
    oven = EXECUTIVE + "#page=235&search=Microwave"
    assert [b["bid_price_numeric"] for b in _bids(conn, oven)] == [850, 877.40, 915.92]
    assert _awards(conn, oven)[0]["supplier_name_raw"] == "Russel Food"


def test_1980_kortright_residences_keep_timing_constraint_and_one_incomplete_window_quote(conn, books):
    review.import_year(conn, books, year=1980)
    carpet = EXECUTIVE + "#page=320"
    assert [r["bid_price_numeric"] for r in _bids(conn, carpet)] == [3019.41, 3136, 3149]
    selected, = _awards(conn, carpet)
    assert selected["supplier_name_raw"] == "Weaver Floors" and selected["award_amount_numeric"] == 3136
    glassco = EXECUTIVE + "#page=616"
    bids = _bids(conn, glassco)
    assert [r["bid_price_numeric"] for r in bids] == [5900, 6900, None]
    assert bids[2]["bidder_name_raw"] == "Thermo Panoramic Windows" and bids[2]["status"] == "non_compliant"
    windows, = _awards(conn, glassco)
    assert windows["award_amount_numeric"] == 5900 and windows["award_date"] == "1980-12-17"


def test_1980_north_ashbridges_water_hydro_and_sulkara_road_use_separate_prices(conn, books):
    review.import_year(conn, books, year=1980)
    for page, prices, winner, amount, date in [
        ("161&search=Sewer", [12000, 11385, 11046.59, 6980], "Wardet Limited", 6980, "1980-04-30"),
        ("250", [9938, 11000, 16150], "Leslie & Palmer Company Limited", 9938, "1980-06-11"),
    ]:
        ref = EXECUTIVE + "#page=" + page
        assert [r["bid_price_numeric"] for r in _bids(conn, ref)] == prices
        order, = _awards(conn, ref)
        assert order["supplier_name_raw"] == winner and order["award_date"] == date
        assert order["award_amount_numeric"] == amount
    ref = EXECUTIVE + "#page=356&search=Sulkara"
    rows = _bids(conn, ref)
    assert len(rows) == 5
    assert [b["bid_price_numeric"] for b in rows if b["lot"] == "Unit price"] == [3.42, 5.25]
    assert [b["bid_price_numeric"] for b in rows if b["lot"] == "Estimated amount"] == [9576, 12950, 14700]
    order, = _awards(conn, ref)
    assert order["award_amount"] == "$3.42/sqd." and order["award_amount_numeric"] is None


def test_1980_slope_and_wave_studies_preserve_proposals_and_estimates(conn, books):
    review.import_year(conn, books, year=1980)
    studies = [
        (14, "Golder Associates Limited", "Sulkara Court", 6200),
        (119, "Marine Inspection & Engineering Limited", "Grenview Boulevard", 11500),
        (147, "Hydrotechnology Limited", "Scarborough Bluffs", 16000),
        (325, "H.Q. Golder Associates Limited", "Azalea Court", 8500),
        (356, "Peto MacCallum Limited", "Lakeland Drive", 4500),
    ]
    for page, bidder, location, estimate in studies:
        ref = EXECUTIVE + f"#page={page}"
        assert location in _call(conn, ref)["title"]
        proposal, = _bids(conn, ref)
        assert proposal["bidder_name_raw"] == bidder
        assert proposal["result_stage"] == "Proposal submissions"
        assert proposal["bid_price"] is None
        award, = _awards(conn, ref)
        assert "estimate" in award["lot"].lower()
        assert award["award_amount_numeric"] == estimate
    assert _awards(conn, EXECUTIVE + "#page=14")[0]["supplier_name_raw"] == "Golder Associates"


def test_1980_indian_line_design_fee_and_daily_rate_are_distinct(conn, books):
    review.import_year(conn, books, year=1980)
    ref = EXECUTIVE + "#page=120"
    design, = _bids(conn, ref)
    assert design["bidder_name_raw"] == "William Wasserfall"
    assert design["bid_price_numeric"] == 1000
    fee, rate = _awards(conn, ref)
    assert fee["award_amount_numeric"] == 1000
    assert rate["award_amount"] == "$250.00 per diem" and rate["award_amount_numeric"] is None
    assert "six days" in rate["lot"]


def test_1980_engineering_extensions_keep_their_1981_approvals(conn, books):
    review.import_year(conn, books, year=1980)
    cases = [
        (376, "M.M. Dillon Limited", "1980-10-01", 12500, "1981-04-08", 11000, "Parker Avenue"),
        (494, "Peto MacCallum Limited", "1980-10-29", 12000, "1981-11-25", 2200, "Victoria Avenue"),
    ]
    for page, firm, start, initial, date, amount, scope in cases:
        ref = EXECUTIVE + f"#page={page}"
        proposal, = _bids(conn, ref)
        assert proposal["bidder_name_raw"] == firm and proposal["bid_price"] is None
        awards = _awards(conn, ref)
        assert {a["supplier_name_raw"] for a in awards} == {firm}
        assert sorted((a["award_date"], a["award_amount_numeric"], a["report_url"]) for a in awards) == [
            (start, initial, EXECUTIVE),
            (date, amount, review._url(198341)),
        ]
        assert scope in next(a["lot"] for a in awards if a["award_date"] == date)


def test_1980_woods_gordon_has_three_different_assignments(conn, books):
    review.import_year(conn, books, year=1980)
    plan, jobs, market = [EXECUTIVE + f"#page={n}" for n in (88, 270, 603)]
    assert _bids(conn, plan) == []
    evaluation, = _bids(conn, jobs)
    assert evaluation["bidder_name_raw"] == "Woods Gordon Management Consultants"
    assert evaluation["bid_price"] is None
    research, = _bids(conn, market)
    assert research["bidder_name_raw"] == "Woods Gordon"
    assert research["bid_price"] == "$24,000" and "ceiling" in research["price_header"]
    assert [
        (a["award_date"], a["supplier_name_raw"], a["award_amount_numeric"])
        for ref in (plan, jobs, market)
        for a in _awards(conn, ref)
    ] == [
        ("1980-03-05", "Woods, Gordon & Company", 3000),
        ("1980-07-09", "Woods Gordon Management Consultants", 23000),
        ("1980-12-17", "Woods, Gordon", 24000),
    ]


def test_1980_keating_channel_revised_totals_do_not_become_increments(conn, books):
    review.import_year(conn, books, year=1980)
    ref = EXECUTIVE + "#page=535"
    assert _bids(conn, ref) == []
    rows = sorted(_awards(conn, ref), key=lambda a: a["award_date"])
    assert {a["supplier_name_raw"] for a in rows} == {"Acres Consulting Services Limited"}
    assert [(a["award_date"], a["award_amount_numeric"], a["report_url"]) for a in rows] == [
        ("1980-11-12", 200000, EXECUTIVE),
        ("1981-04-08", None, review._url(198341)),
        ("1981-12-09", None, review._url(198341)),
        ("1982-12-08", 25642, review._url(198269)),
    ]
    assert rows[1]["award_amount"] is None and "$275,000" in rows[1]["lot"]
    assert rows[2]["award_amount"] is None and "$333,000" in rows[2]["lot"]
    assert "$358,642" in rows[3]["lot"] and "Toronto Harbour Commissioners" in rows[3]["lot"]


def test_1980_appointments_distinguish_design_from_later_construction(conn, books):
    review.import_year(conn, books, year=1980)
    cases = [
        ("14&search=Postwood", "Parviz Haddad Associates Limited", 2000, "1980-02-13"),
        ("97", "R.V. Anderson Associates Limited", 5500, "1980-03-05"),
        ("376&search=Bolton", "Marshall Macklin Monaghan Limited", 23050, "1980-10-01"),
        ("481", "North-way Gestalt Corporation", 65000, "1980-10-15"),
    ]
    for suffix, firm, amount, date in cases:
        ref = EXECUTIVE + "#page=" + suffix
        assert _bids(conn, ref) == []
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount_numeric"], award["award_date"]) == (
            firm, amount, date
        )
    assert "preliminary" in _call(conn, EXECUTIVE + "#page=376&search=Bolton")["title"]


def test_1980_lower_don_flood_study_excludes_the_project_estimate(conn, books):
    review.import_year(conn, books, year=1980)
    ref = EXECUTIVE + "#page=275"
    assert _bids(conn, ref) == []
    mapping, study = _awards(conn, ref)
    assert mapping["supplier_name_raw"] == "J.D. Barnes Limited"
    assert mapping["award_amount_numeric"] == 6830
    assert "Proctor & Redfern Group" in study["supplier_name_raw"]
    assert study["award_amount"] == "$275.00 a day" and study["award_amount_numeric"] is None
    assert "15 days" in study["lot"]


def test_1980_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-1980"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 62, "agency_bid": 270, "agency_award": 82}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    awards = list(conn.execute("SELECT * FROM agency_award ORDER BY id"))
    assert all(b["supplier_id"] and b["hst_basis"] is None for b in bids)
    assert all(a["supplier_id"] for a in awards)
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 180
    assert len({a["native_ref"] for a in awards} - {b["native_ref"] for b in bids}) == 7
    assert Counter(b["result_stage"] for b in bids) == {
        "Quotation submissions": 196, "Proposal submissions": 41, "Tender opening": 33
    }
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 255
    assert sum(b["bid_price"] is None for b in bids) == 11
    assert sum(a["award_amount_numeric"] is not None for a in awards) == 59
    assert sum(a["award_amount"] is None for a in awards) == 2
    assert Counter(a["award_date"][:4] for a in awards) == {"1980": 76, "1981": 5, "1982": 1}
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert list(conn.execute("SELECT * FROM agency_award ORDER BY id")) == awards
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 5


@pytest.mark.parametrize("doc", ["212820", "212813", "212815", "198341", "198269"])
def test_1980_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_1980.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=1980)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

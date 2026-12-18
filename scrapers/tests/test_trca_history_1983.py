"""The 1983 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

EXECUTIVE = review._url(198219)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_1983.toml"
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


def test_1983_two_tractor_calls_keep_maynard_models_and_incomplete_lower_offer(conn, books):
    review.import_year(conn, books, year=1983)
    first = _bids(conn, "CLM83-01")
    assert [r["bid_price_numeric"] for r in first] == [29564.10, 37034.74, 39138.63, 28890]
    assert [r["bidder_name_raw"] for r in first] == [
        "Westmetro Ford", "Ken Maynard", "Ken Maynard", "Edwards Equipment",
    ]
    assert first[1]["lot"] == "1982 model #1040" and first[2]["lot"] == "1983 model #2150"
    assert first[3]["status"] == "non_compliant" and "seal" in first[3]["lot"]
    second = _bids(conn, "CLM83-02")
    assert [r["bid_price_numeric"] for r in second] == [45123.60, 52754.15, 54213.05, 56496]
    assert second[-1]["lot"] == "MF270" and second[-1]["status"] == "not_stated"
    for ref, amount in [("CLM83-01", 29564.10), ("CLM83-02", 45123.60)]:
        award, = _awards(conn, ref)
        assert award["supplier_name_raw"] == "Westmetro Ford Sales Ltd."
        assert award["award_date"] == "1983-02-16" and award["award_amount_numeric"] == amount
        assert award["report_url"] == EXECUTIVE


def test_1983_cold_creek_keeps_printed_partial_total_and_different_winners(conn, books):
    review.import_year(conn, books, year=1983)
    ref = "CLM83-03"
    rows = _bids(conn, ref)
    assert len(rows) == 13 and all(r["hst_basis"] is None for r in rows)
    assert [r["bid_price_numeric"] for r in rows] == [
        9450, 10215, 13100, 13300, 1320, 1340, 1320, 618, 624, 666.75, 15038, 15264, 1986,
    ]
    assert rows[0]["bidder_name_raw"] == "Lawry Shooting Sports Ltd."
    ammo, clay = _awards(conn, ref)
    assert ammo["supplier_name_raw"] == "Hallam Sporting Goods Ltd." and ammo["award_amount_numeric"] == 15038
    assert clay["supplier_name_raw"] == "Lawry Shooting Sports Inc." and clay["award_amount_numeric"] == 9450


def test_1983_equipment_and_supply_quotes_keep_licences_and_repeated_rows(conn, books):
    review.import_year(conn, books, year=1983)
    for ref, day, count, price in [
        ("CLM83-04", "1983-02-16", 3, 12073.88),
        ("CLM83-07", "1983-02-16", 4, 2896.22),
        ("CLM83-08", "1983-02-16", 3, 12761.89),
        ("CLM83-09", "1983-03-09", 4, 2694.26),
        ("CLM83-10", "1983-03-09", 12, 16478),
        ("CLM83-06A", "1983-03-23", 6, 74940.46),
        ("CLM83-11", "1983-03-23", 5, 1350),
        ("CLM83-12", "1983-03-23", 4, 2925),
    ]:
        rows = _bids(conn, ref)
        assert len(rows) == count and all(b["hst_basis"] is None for b in rows)
        approved, = _awards(conn, ref)
        assert approved["award_date"] == day and approved["award_amount_numeric"] == price
    mowers = _bids(conn, "CLM83-10")
    assert mowers[2]["bidder_name_raw"] == mowers[5]["bidder_name_raw"] == "A.J. Equipment Sales Limited"
    assert mowers[2]["lot"] != mowers[5]["lot"]
    assert mowers[3]["lot"] == "82 model" and mowers[6]["bid_price_numeric"] == 20325.97
    truck = _bids(conn, "CLM83-06A")[1]
    assert truck["bid_price"] == "76,599.16 + licence" and truck["bid_price_numeric"] is None


def test_1983_vehicle_rental_keeps_only_supplier_and_monthly_rates(conn, books):
    review.import_year(conn, books, year=1983)
    rows = _bids(conn, "CLM83-13")
    assert [r["bid_price_numeric"] for r in rows] == [385, 385, 500]
    assert all(r["bidder_name_raw"] == "Sommerville Car & Trucks Limited" for r in rows)
    assert all(r["status"] == "compliant" for r in rows)
    rates = _awards(conn, "CLM83-13")
    assert len(rates) == 3 and all(a["supplier_name_raw"] == "Sommerville Car & Truck Limited" for a in rates)
    assert all(a["award_amount_numeric"] is None and "a month" in a["award_amount"] for a in rates)
    assert all("7% P.S.T." in a["award_amount"] and "$45.00 insurance" in a["award_amount"] for a in rates)


def test_1983_paving_uses_opening_amounts_with_consultant_corrections_and_actual_approvals(conn, books):
    review.import_year(conn, books, year=1983)
    entrance = EXECUTIVE + "#page=172"
    parking = EXECUTIVE + "#page=173"
    road = _bids(conn, entrance)
    ramp = _bids(conn, parking)
    assert len(road) == 13 and len(ramp) == 15
    assert all(b["result_stage"] == "Tender opening" for b in road + ramp)
    assert road[0]["bidder_name_raw"] == "Empire Paving Ltd."
    assert road[0]["bid_price_numeric"] == 53195.20 and "$56,544.30" in road[0]["lot"]
    assert ramp[0]["bid_price_numeric"] == 100446 and ramp[2]["bid_price_numeric"] == 102584.50
    assert "$105,334.50" in ramp[2]["lot"]
    first, = _awards(conn, entrance)
    second, = _awards(conn, parking)
    assert first["supplier_name_raw"] == "Ferpac Paving Inc." and first["award_amount_numeric"] == 54584.60
    assert second["supplier_name_raw"] == "Gazzola Paving Limited" and second["award_amount_numeric"] == 100446.08
    assert all(a["award_date"] == "1983-04-06" and "Ontario" in a["lot"] for a in [first, second])
    assert _call(conn, entrance)["closing_date"] is None


def test_1983_kortright_chairs_and_wind_system_and_village_printing(conn, books):
    review.import_year(conn, books, year=1983)
    seats = EXECUTIVE + "#page=153"
    assert [b["bid_price_numeric"] for b in _bids(conn, seats)] == [111.04, 120.50, 125.38]
    chair, = _awards(conn, seats)
    assert chair["award_amount_numeric"] is None and chair["award_amount"] == "$111.04 per chair"
    wind = EXECUTIVE + "#page=183"
    assert [b["bid_price_numeric"] for b in _bids(conn, wind)] == [1720, 2105, 2156, 2310]
    order, = _awards(conn, wind)
    assert order["award_date"] == "1983-04-20" and order["award_amount_numeric"] == 1720
    ref = "83-5(I&E)"
    assert [b["bid_price_numeric"] for b in _bids(conn, ref)] == [3644.68, 3810.78, 4200, 4385.29, 4828.48]
    print_order, = _awards(conn, ref)
    assert print_order["award_date"] == "1983-05-04" and print_order["award_amount_numeric"] == 3644.68


def test_1983_bolton_phase_two_has_its_own_six_tenders_and_six_changes(conn, books):
    review.import_year(conn, books, year=1983)
    ref = EXECUTIVE + "#page=317"
    rows = _bids(conn, ref)
    assert [b["bid_price_numeric"] for b in rows] == [859099.41, 1007159, 1013280.50, 1026510, 1045080, 1121435]
    assert rows[0]["bidder_name_raw"] == "Sonterlan Construction Corp."
    assert rows[3]["bidder_name_raw"] == "Mardave Construction Ltd."
    award, *changes = _awards(conn, ref)
    assert award["lot"] is None
    assert award["supplier_name_raw"] == "Sonterlan Construction Corporation"
    assert award["award_date"] == "1983-06-15" and award["award_amount_numeric"] == 859099.41
    assert [r["lot"].split(",")[0] for r in changes] == [f"Extra work order {n}" for n in range(1, 7)]
    assert [r["award_date"] for r in changes] == [
        "1983-08-31", "1983-10-05", "1983-10-05", "1984-01-25", "1984-01-25", "1984-01-25",
    ]
    assert [r["award_amount_numeric"] for r in changes] == [None, 747, 12847, 2425.75, 936.60, 945]
    assert changes[0]["award_amount"] is None
    assert all(r["supplier_name_raw"] == award["supplier_name_raw"] for r in changes)
    assert all("Ministry" in r["lot"] and r["report_url"] == EXECUTIVE for r in changes)


def test_1983_bolton_changes_upgrade_in_place_with_the_original_award_key(conn, books, monkeypatch):
    filename = "trca_history_1983.toml"
    ref = EXECUTIVE + "#page=317"
    current = review._minute_books(filename)
    original = dict(current["items"][ref])
    original.pop("lot_awards", None)
    original["award"] = ["Sonterlan Construction Corporation", "$859,099.41"]
    previous = {**current, "items": {**current["items"], ref: original}}
    with monkeypatch.context() as patch:
        patch.setattr(review, "_minute_books", {filename: previous}.__getitem__)
        assert review.import_year(conn, books, year=1983)["agency_award"] == 85
    first, = _awards(conn, ref)
    assert first["lot"] is None
    assert review.import_year(conn, books, year=1983) == {
        "agency_solicitation": 0, "agency_bid": 0, "agency_award": 6,
    }
    preserved, *changes = _awards(conn, ref)
    assert preserved["id"] == first["id"] and preserved["lot"] is None
    assert len(changes) == 6
    assert not any(review.import_year(conn, books, year=1983).values())


def test_1983_flooring_has_four_suppliers_and_a_separate_carpentry_cap(conn, books):
    review.import_year(conn, books, year=1983)
    ref = EXECUTIVE + "#page=284&search=Flooring"
    rows = _bids(conn, ref)
    assert [b["bid_price_numeric"] for b in rows] == [14850, 15360, 15700, 17275]
    assert all("Fairwin" not in b["bidder_name_raw"] for b in rows)
    carpentry, tile = _awards(conn, ref)
    assert carpentry["award_amount_numeric"] == 4510 and "ceiling" in carpentry["lot"]
    assert tile["supplier_name_raw"] == "York Tile" and tile["award_amount_numeric"] == 14850
    assert tile["award_date"] == carpentry["award_date"] == "1983-05-18"


def test_1983_patio_design_and_marketing_survey_lead_to_separate_second_approvals(conn, books):
    review.import_year(conn, books, year=1983)
    for page, topic, dates, amounts in [
        (284, "Patio", ["1983-05-18", "1983-10-19"], [1000, 6250]),
        (300, "Marketing", ["1983-06-15", "1983-08-31"], [6000, 9000]),
    ]:
        ref = EXECUTIVE + f"#page={page}&search={topic}"
        assert not _bids(conn, ref)
        rows = sorted(_awards(conn, ref), key=lambda a: a["award_date"])
        assert [a["award_date"] for a in rows] == dates
        assert [a["award_amount_numeric"] for a in rows] == amounts
        assert rows[0]["lot"] != rows[1]["lot"]


def test_1983_dormitory_two_proposals_and_seven_unpriced_food_quotes(conn, books):
    review.import_year(conn, books, year=1983)
    design = EXECUTIVE + "#page=300&search=Dormitory"
    proposals = _bids(conn, design)
    assert [b["bid_price_numeric"] for b in proposals] == [4300, 7500]
    assert all(b["result_stage"] == "Proposal submissions" for b in proposals)
    architect, = _awards(conn, design)
    assert architect["supplier_name_raw"] == "Stafford-Haensli, Architects"
    assert architect["award_amount_numeric"] == 4300
    food = EXECUTIVE + "#page=302"
    respondents = _bids(conn, food)
    assert len(respondents) == 7 and all(r["bid_price"] is None for r in respondents)
    assert respondents[-1]["bidder_name_raw"] == "The McMichael Canadian Collection"
    assert not _awards(conn, food)


def test_1983_indian_line_and_albion_have_distinct_construction_lots(conn, books):
    review.import_year(conn, books, year=1983)
    for suffix, amounts in [
        ("Residence", [11480, 1775, 849, 1825, 2458, 1147.14]),
        ("Albion", [23515, 2107.20, 1964.68, 1637.46, 5338.59, 1147.14]),
    ]:
        ref = EXECUTIVE + "#page=330&search=" + suffix
        assert not _bids(conn, ref)
        awards = _awards(conn, ref)
        assert sorted(a["award_amount_numeric"] for a in awards) == sorted(amounts)
        assert sum("PST" in a["lot"] for a in awards) == 5
        assert all(a["award_date"] == "1983-06-29" for a in awards)


def test_1983_unlisted_comparisons_do_not_turn_approved_amounts_into_bids(conn, books):
    review.import_year(conn, books, year=1983)
    for ref, amount in [
        (EXECUTIVE + "#page=329&search=Bulldozer", "$25.00 per hour"),
        (EXECUTIVE + "#page=329&search=Monitoring", "$33,854.00"),
        (EXECUTIVE + "#page=330&search=Turning", "$10,800.00"),
        (EXECUTIVE + "#page=331", "$7,540.00"),
        ("CLM83-27", "$6,150.00"),
        ("CLM83-29", "$9,394.87 + Licence"),
    ]:
        assert not _bids(conn, ref)
        order, = _awards(conn, ref)
        assert order["award_amount"] == amount


def test_1983_palgrave_dam_excludes_separate_contingency(conn, books):
    review.import_year(conn, books, year=1983)
    ref = EXECUTIVE + "#page=350"
    assert [r["bid_price_numeric"] for r in _bids(conn, ref)] == [
        38451, 42726, 47592, 50343.90, 52142.10, 52643, 54036, 68251, 85467.80,
    ]
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "Massi Construction Co. Ltd."
    assert award["award_amount_numeric"] == 38451 and award["award_date"] == "1983-08-10"


def test_1983_visitor_centre_preserves_two_openings_cap_and_later_net_approval(conn, books):
    review.import_year(conn, books, year=1983)
    ref = EXECUTIVE + "#page=364"
    rows = _bids(conn, ref)
    assert len(rows) == 13 and all(b["report_url"] == EXECUTIVE for b in rows)
    assert Counter(b["lot"] for b in rows) == {
        "Original opening, August 17": 10, "Revised opening, August 29": 3,
    }
    assert [b["bid_price_numeric"] for b in rows[:3]] == [3856000, 3889356, 4057000]
    assert [b["bid_price_numeric"] for b in rows[-3:]] == [3242339, 3318400, 3436000]
    assert _call(conn, ref)["posted_date"] is None and _call(conn, ref)["closing_date"] is None
    base, addition = sorted(_awards(conn, ref), key=lambda a: a["award_date"])
    assert base["supplier_name_raw"] == addition["supplier_name_raw"] == "Mitchell Construction Limited"
    assert base["report_url"] == EXECUTIVE and addition["report_url"] == review._url(198135)
    assert base["award_date"] == "1983-08-31" and base["award_amount_numeric"] == 3239839
    assert addition["award_date"] == "1984-04-18" and addition["award_amount_numeric"] == 32499.16
    assert "1–36" in addition["lot"] and "net" in addition["lot"]


def test_1983_bluffers_and_fishleigh_paving_use_different_contracts(conn, books):
    review.import_year(conn, books, year=1983)
    first = _bids(conn, "83-01")
    assert len(first) == 10 and all(b["result_stage"] == "Tender opening" for b in first)
    assert first[0]["bid_price_numeric"] == 46420 and first[-1]["bid_price_numeric"] == 73800
    bluffers, = _awards(conn, "83-01")
    assert bluffers["supplier_name_raw"] == "Empire Paving Limited"
    assert bluffers["award_date"] == "1983-08-31" and bluffers["award_amount_numeric"] == 46420
    second = _bids(conn, "83-02")
    assert [b["bid_price_numeric"] for b in second] == [19738, 20995, 24640]
    fishleigh, = _awards(conn, "83-02")
    assert fishleigh["supplier_name_raw"] == "Associated Paving Company Limited"
    assert fishleigh["award_date"] == "1983-10-19" and fishleigh["award_amount_numeric"] == 19738


def test_1983_south_marine_and_fallingbrook_only_approve_per_tonne_rates_by_supplier(conn, books):
    review.import_year(conn, books, year=1983)
    south = _bids(conn, "83-03")
    assert [b["bid_price_numeric"] for b in south] == [
        13, 14.35, 15.15, 16.40, 11.60, 11.30, 12.20, 12, 11.90, 12.75,
    ]
    assert all("trailer" in b["lot"] for b in south[4:8])
    assert all("tandem" in b["lot"] for b in south[-2:])
    brook = _bids(conn, "83-04")
    assert [b["bid_price_numeric"] for b in brook] == [13, 14.35, 15.15, 15.95, 11.32, 12.70, 12]
    assert "trailers only" in brook[-1]["lot"]
    for ref in ("83-03", "83-04"):
        armour, rip = _awards(conn, ref)
        assert armour["supplier_name_raw"] == "Canada Crushed Stone"
        assert rip["supplier_name_raw"] == "Nelson Aggregate Ltd."
        assert armour["award_amount_numeric"] is None and rip["award_amount_numeric"] is None
        assert armour["award_amount"] == "$13.00 a tonne"
    assert "$11.90" in _awards(conn, "83-03")[1]["award_amount"]
    assert _awards(conn, "83-04")[1]["award_amount"] == "$11.32 a tonne"


def test_1983_ski_quotes_keep_four_unit_rate_lots_without_allocating_shared_total(conn, books):
    review.import_year(conn, books, year=1983)
    ref = "CLM83-33"
    rows = _bids(conn, ref)
    assert len(rows) == 18 and len({b["bidder_name_raw"] for b in rows}) == 4
    assert all(b["price_header"] == "Price per pair" for b in rows)
    orders = _awards(conn, ref)
    assert [a["supplier_name_raw"] for a in orders] == [
        "Karhu-Titan Ltd.", "Vikski Canada Ltd.", "Ruko of Canada", "Vikski Canada Ltd.",
    ]
    assert all(a["award_amount_numeric"] is None and "a pair" in a["award_amount"] for a in orders)
    assert "$18.95" in orders[1]["award_amount"] and "$30.00" in orders[-1]["award_amount"]


def test_1983_indian_line_and_albion_installations_and_claireville_service(conn, books):
    review.import_year(conn, books, year=1983)
    for ref, prices, date in [
        ("CLM83-30", [3125, 3634], "1983-08-31"),
        ("CLM83-32", [1416, 1500, 1600], "1983-08-31"),
        (EXECUTIVE + "#page=363&search=Plumbing", [11078, 12223.69, 12500], "1983-08-31"),
        (EXECUTIVE + "#page=363&search=Flooring", [6025, 6500, 6850], "1983-08-31"),
        ("CLM83-34", [5401.36, 5445.18, 6217.98, 7200.03], "1983-09-14"),
        ("CLM83-31", [2475, 2986], "1983-10-05"),
        (EXECUTIVE + "#page=428", [33450, 46500, 49800], "1983-10-05"),
    ]:
        rows = _bids(conn, ref)
        assert [b["bid_price_numeric"] for b in rows] == prices
        assert all(b["hst_basis"] is None for b in rows)
        order, = _awards(conn, ref)
        assert order["award_amount_numeric"] == prices[0] and order["award_date"] == date


def test_1983_furnace_capacity_and_separate_snow_equipment_calls(conn, books):
    review.import_year(conn, books, year=1983)
    heating = _bids(conn, EXECUTIVE + "#page=649")
    assert [(b["lot"], b["bid_price_numeric"]) for b in heating] == [
        ("218,000 BTU unit", 2750), ("180,000 BTU unit", 2975),
    ]
    plow = _bids(conn, "CLM83-40")
    assert [b["bid_price"] for b in plow] == ["$1,995.00 + P.S.T.", "$2,017.00 + P.S.T."]
    assert all(b["bid_price_numeric"] is None for b in plow)
    tractor = EXECUTIVE + "#page=650"
    assert [b["bid_price_numeric"] for b in _bids(conn, tractor)] == [6568, 6663, 7075, 7870]
    order, = _awards(conn, tractor)
    assert order["supplier_name_raw"] == "Snowball Enterprises" and order["award_date"] == "1983-11-16"


def test_1983_november_split_lots_distinguish_incomplete_from_no_reply(conn, books):
    review.import_year(conn, books, year=1983)
    roof = _bids(conn, "CLM83-43")
    assert len(roof) == 6 and all(b["bidder_name_raw"] != "Flemming" for b in roof)
    assert roof[3]["bidder_name_raw"] == "Cadillac Lumber"
    assert roof[3]["status"] == "non_compliant" and roof[3]["bid_price"] is None
    assert [a["award_amount_numeric"] for a in _awards(conn, "CLM83-43")] == [3264.80, 1270]
    laundry = _bids(conn, "CLM83-44")
    assert [b["bid_price_numeric"] for b in laundry] == [3300, 3408, 3720, 1962, 3200, 3040, 5380]
    assert sum(b["status"] == "compliant" for b in laundry) == 2
    assert [(a["supplier_name_raw"], a["award_amount_numeric"]) for a in _awards(conn, "CLM83-44")] == [
        ("Oakdale Kitchens", 1962), ("Same Day Service", 3300),
    ]


def test_1983_december_survey_equipment_and_albion_addition(conn, books):
    review.import_year(conn, books, year=1983)
    survey = EXECUTIVE + "#page=662"
    assert not _bids(conn, survey)
    award, = _awards(conn, survey)
    assert award["supplier_name_raw"] == "Thos. Pocklington Limited" and award["award_amount_numeric"] == 7200
    addition = EXECUTIVE + "#page=663"
    assert [r["bid_price_numeric"] for r in _bids(conn, addition)] == [
        41232, 42487, 46800, 47300, 54700, 58000,
    ]
    contract, = _awards(conn, addition)
    assert contract["award_amount_numeric"] == 41232 and "funding" in contract["lot"]
    assert contract["award_date"] == award["award_date"] == "1983-12-14"


def test_1983_brochure_records_twenty_four_print_quotes(conn, books):
    review.import_year(conn, books, year=1983)
    ref = "83-8(I&E)"
    rows = _bids(conn, ref)
    assert rows[0]["bid_price"] == "$10,725.46" and rows[-1]["bid_price"] == "16,270.00"
    assert [r["bid_price_numeric"] for r in rows] == [
        10725.46, 10846.59, 10875.75, 11044.80, 11164.99, 11503.22,
        11896.26, 12222.82, 12357, 12655, 12701.01, 12906,
        13097.54, 13354, 13410.12, 13412.45, 13615.38, 13680,
        13750, 14240.52, 14656.89, 14900, 15464.38, 16270,
    ]
    order, = _awards(conn, ref)
    assert order["supplier_name_raw"] == "Haughton Graphics Limited"
    assert order["award_amount_numeric"] == 10725.46 and order["award_date"] == "1983-12-14"


def test_1983_furnishings_and_entrance_sign_exclude_na_entries(conn, books):
    review.import_year(conn, books, year=1983)
    rooms = _bids(conn, "CLM83-46")
    assert [r["bid_price_numeric"] for r in rooms] == [958, 1178, 1298, 4359, 4645, 1997, 2240, 1051, 1178]
    assert rooms[0]["bid_price"] == "$958.00" and rooms[1]["bid_price"] == "1,178.00"
    assert len({r["lot"] for r in rooms}) == 4
    assert [a["award_amount_numeric"] for a in _awards(conn, "CLM83-46")] == [1051, 1997, 4359, 958]
    sign, = _bids(conn, "CLM83-48")
    assert sign["bidder_name_raw"] == "Harrison Bros." and sign["bid_price"] == "$1,117.32 (+ P.S.T.)"
    assert sign["bid_price_numeric"] is None
    order, = _awards(conn, "CLM83-48")
    assert order["award_amount_numeric"] == 1117.32 and "Provincial" in order["lot"]


def test_1983_washroom_and_shelter_have_distinct_tax_terms(conn, books):
    review.import_year(conn, books, year=1983)
    rows = _bids(conn, "CLM83-47")
    assert [r["bid_price_numeric"] for r in rows] == [1194.12, 1566.48, 1733.40, 1700, 1903, 2064]
    assert rows[3]["bid_price"] == "$1,700.00" and rows[-1]["bid_price"] == "2,064.00"
    assert all("including" in r["price_header"] for r in rows[:3])
    assert all("excluding" in r["price_header"] for r in rows[3:])
    assert all(r["hst_basis"] is None for r in rows)
    assert sorted(a["award_amount_numeric"] for a in _awards(conn, "CLM83-47")) == [1194.12, 1700]


def test_1983_january_1984_kitchen_approvals_remain_with_original_volume(conn, books):
    review.import_year(conn, books, year=1983)
    for ref, name, amount in [
        ("I&E2/84", "Fairwin Construction Company Limited", 58750),
        ("I&E3/84", "Artistic Restaurant Equipment Limited", 20141),
    ]:
        assert not _bids(conn, ref)
        order, = _awards(conn, ref)
        assert order["supplier_name_raw"] == name and order["award_amount_numeric"] == amount
        assert order["report_url"] == EXECUTIVE and order["award_date"] == "1984-01-25"
        assert "Etobicoke" in order["lot"]


def test_1983_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-1983"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 58, "agency_bid": 281, "agency_award": 91}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 281 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 269
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 237
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 2


@pytest.mark.parametrize("doc", ["198219", "198135"])
def test_1983_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_1983.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=1983)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

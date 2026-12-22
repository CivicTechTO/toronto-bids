"""The 1981 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

EXECUTIVE = review._url(198341)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_1981.toml"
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


def test_1981_bags_and_paper_keep_original_names_and_incomplete_offer(conn, books):
    review.import_year(conn, books, year=1981)
    bags = _bids(conn, "CLM81-02")
    assert [b["bid_price_numeric"] for b in bags] == [4215.26, 4253.46, 4349.13, 4737.52]
    assert bags[0]["bidder_name_raw"] == "Albion Industrial & Const. Hardware"
    winner, = _awards(conn, "CLM81-02")
    assert winner["supplier_name_raw"] == "Albion Industrial & Construction Hardware"
    paper = _bids(conn, "CLM81-04")
    assert [b["bid_price_numeric"] for b in paper] == [8593.16, 10726.75, None]
    assert paper[-1]["bidder_name_raw"] == "MacCallum Manufacturing"
    assert paper[-1]["status"] == "non_compliant" and paper[-1]["bid_price"] is None
    assert all(b["result_stage"] == "Quotation submissions" for b in bags + paper)
    assert all(b["hst_basis"] is None and "7%" in b["price_header"] for b in bags + paper)
    towels, = _awards(conn, "CLM81-04")
    for row, amount in [(winner, 4215.26), (towels, 8593.16)]:
        assert row["award_date"] == "1981-02-18" and row["award_amount_numeric"] == amount


def test_1981_ceiling_omits_two_declines_and_kortright_has_no_comparison(conn, books):
    review.import_year(conn, books, year=1981)
    ceiling = "81-1(I&E)"
    assert [b["bid_price_numeric"] for b in _bids(conn, ceiling)] == [6483, 5762]
    award, = _awards(conn, ceiling)
    assert award["supplier_name_raw"] == "Associated Ceilings" and award["award_amount_numeric"] == 5762
    assert award["award_date"] == "1981-02-18"
    counter = EXECUTIVE + "#page=148"
    assert not _bids(conn, counter)
    store, = _awards(conn, counter)
    assert store["supplier_name_raw"] == "Strobus Limited" and store["award_amount_numeric"] == 5443
    assert store["award_date"] == "1981-03-04"


def test_1981_humber_bay_paving_upgrade_adds_only_the_approved_increment(conn, books, monkeypatch):
    filename = "trca_history_1981.toml"
    ref = EXECUTIVE + "#page=168"
    current = review._minute_books(filename)
    original = dict(current["items"][ref])
    original.pop("change", None)
    earlier = {**current, "items": {**current["items"], ref: original}}
    with monkeypatch.context() as patch:
        patch.setattr(review, "_minute_books", {filename: earlier}.__getitem__)
        review.import_year(conn, books, year=1981)
    base, = _awards(conn, ref)
    added = review.import_year(conn, books, year=1981)
    assert added == {"agency_solicitation": 0, "agency_bid": 0, "agency_award": 1}
    award, change = sorted(_awards(conn, ref), key=lambda row: row["award_date"])
    assert dict(award) == dict(base)
    assert change["supplier_name_raw"] == base["supplier_name_raw"] == "Fermar Paving Limited"
    assert change["award_amount_numeric"] == 12673 and change["award_date"] == "1981-06-10"
    assert "Change order 2" in change["lot"] and "parking" in change["lot"]
    assert not any(review.import_year(conn, books, year=1981).values())


def test_1981_humber_bay_paving_has_only_three_reviewed_as_correct(conn, books):
    review.import_year(conn, books, year=1981)
    ref = EXECUTIVE + "#page=168"
    rows = _bids(conn, ref)
    assert len(rows) == 21 and all(b["result_stage"] == "Tender opening" for b in rows)
    assert [b["bid_price_numeric"] for b in rows[:3]] == [73684, 81980, 84785.5]
    assert [b["status"] for b in rows] == ["compliant"] * 3 + ["not_stated"] * 18
    assert rows[-1]["bid_price_numeric"] == 128855
    assert _call(conn, ref)["closing_date"] is None
    award, change = sorted(_awards(conn, ref), key=lambda row: row["award_date"])
    assert award["supplier_name_raw"] == "Fermar Paving Limited"
    assert award["award_amount_numeric"] == 73684 and award["award_date"] == "1981-03-18"
    assert "approval" in award["lot"] and change["report_url"] == EXECUTIVE


def test_1981_rentals_keep_monthly_terms_and_skip_unquoted_crew_cabs(conn, books):
    review.import_year(conn, books, year=1981)
    key = "CLM-81-09"
    rows = _bids(conn, key)
    assert Counter(b["lot"] for b in rows) == {"Pick-up": 5, "Van": 5, "Crew cab": 3}
    assert [b["bid_price_numeric"] for b in rows if b["lot"] == "Crew cab"] == [431, 550, 395]
    assert all("Monthly" in b["price_header"] for b in rows)
    assert "12¢ per month" in rows[6]["price_header"]
    awards = _awards(conn, key)
    assert sorted(a["award_amount"] for a in awards) == ["$350.00 a month"] * 2 + ["$395.00 a month"]
    for a in awards:
        assert a["supplier_name_raw"] == "Snelgrove Nu-Drive Limited"
        assert a["award_amount_numeric"] is None and "$50.00" in a["lot"] and "2,400" in a["lot"]


def test_1981_black_creek_walkaround_and_brochure_quote_sets(conn, books):
    review.import_year(conn, books, year=1981)
    tabloids = _bids(conn, "81-4(I&E)")
    assert [b["bid_price_numeric"] for b in tabloids] == [2939.08, 3458.08]
    brochures = _bids(conn, "81-2(I&E)")
    assert len(brochures) == 10 and brochures[0]["bid_price_numeric"] == 3965
    assert brochures[8]["bid_price_numeric"] == 8750
    assert brochures[9]["bidder_name_raw"] == "Ford Printing & Packaging Limited"
    assert brochures[9]["bid_price"] is None and brochures[9]["status"] == "non_compliant"
    for ref, name in [("81-4(I&E)", "Front End Graphics"), ("81-2(I&E)", "C.F. Haughton Limited")]:
        row, = _awards(conn, ref)
        assert row["supplier_name_raw"] == name and row["award_date"] == "1981-03-18"


def test_1981_equipment_and_supplies_exclude_blank_cells_and_distinguish_totals(conn, books):
    review.import_year(conn, books, year=1981)
    targets = _bids(conn, "CLM81-05")
    assert len(targets) == 8
    assert sorted(b["bid_price_numeric"] for b in targets) == [220, 330, 441, 2976, 3598, 3750, 4400, 5400]
    award, = _awards(conn, "CLM81-05")
    assert award["award_amount_numeric"] == 11965 and award["award_date"] == "1981-03-04"
    food = _bids(conn, "81-3(I&E)")
    assert [b["bid_price_numeric"] for b in food if b["lot"] == "Total"] == [8618.5, 10715]
    assert Counter(b["bidder_name_raw"] for b in food if b["lot"] != "Total") == {
        "Maynard's John Deere": 6, "Chas. Richards & Sons": 6, "Schomberg Ford": 5,
        "Nobleton Farm Service": 5,
    }
    assert [b["bid_price_numeric"] for b in food if "Corn" in b["lot"]] == [2608.5, 3550, 1715]
    full, = _awards(conn, "81-3(I&E)")
    assert full["supplier_name_raw"] == "Ken Maynard's-John Deere"
    assert full["award_amount_numeric"] == 8618.5 and full["award_date"] == "1981-03-18"


def test_1981_aerial_photography_and_master_plan_are_separate(conn, books):
    review.import_year(conn, books, year=1981)
    plan = EXECUTIVE + "#page=163"
    aerial = EXECUTIVE + "#page=164"
    offer, = _bids(conn, plan)
    assert offer["result_stage"] == "Proposal submissions" and offer["bid_price"] is None
    park, = _awards(conn, plan)
    assert park["award_amount_numeric"] == 18300 and "estimate" in park["lot"].lower()
    assert [b["bid_price_numeric"] for b in _bids(conn, aerial)] == [26250, 17810, 23200]
    award, = _awards(conn, aerial)
    assert award["supplier_name_raw"] == "Kenting Earth Sciences" and award["award_amount_numeric"] == 17810
    assert award["award_date"] == park["award_date"] == "1981-03-18"


def test_1981_bluffers_design_and_raft_comparison_are_different_calls(conn, books):
    review.import_year(conn, books, year=1981)
    design = EXECUTIVE + "#page=191&search=Consulting"
    raft = EXECUTIVE + "#page=191&search=Raft"
    offer, = _bids(conn, design)
    assert offer["bid_price"] is None and offer["bidder_name_raw"] == "D.E. McGregor & Associates Limited"
    assert [b["bid_price_numeric"] for b in _bids(conn, raft)] == [2500, 2900]
    for key, price in [(design, 7000), (raft, 2500)]:
        award, = _awards(conn, key)
        assert award["award_amount_numeric"] == price and award["award_date"] == "1981-04-08"


def test_1981_incomplete_plants_and_parking_ticket_prices(conn, books):
    review.import_year(conn, books, year=1981)
    plants = _bids(conn, "CLM81-15")
    assert [b["bid_price_numeric"] for b in plants] == [14481.4, 14518.2, 1951, 2373.75, 2658.8]
    assert [b["status"] for b in plants] == ["compliant"] + ["non_compliant"] * 4
    tickets = _bids(conn, "CLM81-07")
    assert [b["bid_price_numeric"] for b in tickets] == [1852.08, 2915, 3158.34, 4263.34]
    for ref, name in [
        ("CLM81-15", "Leslie L. Solty & Sons Limited"), ("CLM81-07", "Britannia Printers Limited"),
    ]:
        award, = _awards(conn, ref)
        assert award["supplier_name_raw"] == name and award["award_date"] == "1981-04-29"


def test_1981_distinct_purchase_and_lease_offers_keep_terms_as_printed(conn, books):
    review.import_year(conn, books, year=1981)
    for ref, count, monthly, annual in [
        ("CLM81-11", 10, "233.33", "2,584.00"), ("CLM81-12", 0, "282.75", "2,999.00"),
        ("CLM81-13", 2, "304.50", "3,372.00"), ("CLM81-14", 6, "316.99", "3,512.00"),
    ]:
        offers = _bids(conn, ref)
        assert len(offers) == count
        if offers:
            assert offers[0]["status"] == "compliant" and offers[0]["lot"] == "Leasing cost"
        award, = _awards(conn, ref)
        assert award["supplier_name_raw"] == "Hawman Motors" and award["award_date"] == "1981-05-13"
        assert award["award_amount"] == f"${monthly} a month, or ${annual} a year"
        assert award["award_amount_numeric"] is None and "Three years" in award["lot"]
    sedans = _bids(conn, "CLM81-11")
    assert [b["bid_price"] for b in sedans if b["bidder_name_raw"] == "Yorkview"] == [
        "27,779.40", "711.00 (3 units)",
    ]
    assert sedans[0]["bid_price"] == "$233.33 + O.S.T."
    assert _bids(conn, "CLM81-14")[-1]["bid_price"] == "390.00 a unit"


def test_1981_communications_and_plan_have_distinct_proposals_and_scopes(conn, books):
    review.import_year(conn, books, year=1981)
    voice = EXECUTIVE + "#page=402&search=Voice"
    plan = EXECUTIVE + "#page=402&search=Master"
    for key, prices in [(voice, [5000]), (plan, [1000, 3000])]:
        proposal, = _bids(conn, key)
        assert proposal["result_stage"] == "Proposal submissions" and proposal["bid_price"] is None
        fees = _awards(conn, key)
        assert sorted(f["award_amount_numeric"] for f in fees) == prices
        assert all(f["award_date"] == "1981-05-13" for f in fees)


def test_1981_dust_control_and_topsoil_preserve_unit_rates(conn, books):
    review.import_year(conn, books, year=1981)
    for key, unit, count, value in [
        ("397", "gallon", 1, "$0.21 a gallon"),
        ("407&search=Topsoil", "cubic yard", 3, "$6.00 a cubic yard"),
    ]:
        ref = EXECUTIVE + "#page=" + key
        rows = _bids(conn, ref)
        assert len(rows) == count and all(unit in row["price_header"] for row in rows)
        award, = _awards(conn, ref)
        assert award["award_amount"] == value and award["award_amount_numeric"] is None
        assert award["award_date"] == "1981-05-13"


def test_1981_brampton_fencing_and_waterfront_sampling_use_actual_quoted_prices(conn, books):
    review.import_year(conn, books, year=1981)
    for key, prices, price in [
        ("406", [4230, 4760, 4875, 3660], 3660),
        ("407&search=Analysis", [29899, 35421, 40267.4, 44270], 29899),
    ]:
        ref = EXECUTIVE + "#page=" + key
        assert [b["bid_price_numeric"] for b in _bids(conn, ref)] == prices
        award, = _awards(conn, ref)
        assert award["award_amount_numeric"] == price and award["award_date"] == "1981-05-13"


def test_1981_may_tractors_chain_saws_and_aggregate_skip_declined_limestone(conn, books):
    review.import_year(conn, books, year=1981)
    for ref, prices, status in [
        ("CLM81-16", [18671.50, 20303.25], "compliant"),
        ("CLM81-17", [26921.20, 27381.30], "compliant"),
        ("CLM81-19", [2075, 2238.44], "not_stated"),
        ("CLM81-20", [5.90, 6.10, 6.16, 7.60], "not_stated"),
    ]:
        offers = _bids(conn, ref)
        assert [o["bid_price_numeric"] for o in offers] == prices and offers[0]["status"] == status
        order, = _awards(conn, ref)
        assert order["supplier_name_raw"] == offers[0]["bidder_name_raw"]
        assert order["award_date"] == "1981-05-27"
        if ref == "CLM81-20":
            assert order["award_amount"] == "$5.90 a ton" and order["award_amount_numeric"] is None
        else:
            assert order["award_amount_numeric"] == prices[0]


def test_1981_bluffs_erosion_study_keeps_second_stage_fee_ceiling(conn, books):
    review.import_year(conn, books, year=1981)
    ref = EXECUTIVE + "#page=442"
    offer, = _bids(conn, ref)
    assert offer["result_stage"] == "Proposal submissions" and offer["bid_price"] is None
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "Geocon (1975) Limited"
    assert "Stage II" in _call(conn, ref)["title"] and "ceiling" in award["lot"].lower()
    assert award["award_amount_numeric"] == 190000 and award["award_date"] == "1981-05-27"


def test_1981_glen_haffy_and_kortright_supply_comparisons(conn, books):
    review.import_year(conn, books, year=1981)
    for ref, prices, company in [
        ("CLM81-23", [2000, 2400], "Lyle Young Paints Limited"),
        ("81-5(I&E)", [2200, 2730, 3500], "Winston Paving Limited"),
        ("81-6(I&E)", [4330, 4598], "Sunar Limited"),
    ]:
        assert [b["bid_price_numeric"] for b in _bids(conn, ref)] == prices
        order, = _awards(conn, ref)
        assert order["supplier_name_raw"] == company and order["award_amount_numeric"] == prices[0]
        assert order["award_date"] == "1981-06-10"


def test_1981_three_mowers_and_computer_have_only_accepted_amounts(conn, books):
    review.import_year(conn, books, year=1981)
    for ref, price in [("CLM81-24", 10165), ("CLM81-25", 6848), ("CLM81-26", 4500.26)]:
        assert not _bids(conn, ref)
        order, = _awards(conn, ref)
        assert order["award_date"] == "1981-07-08" and order["award_amount_numeric"] == price
    system = EXECUTIVE + "#page=554"
    order, = _awards(conn, system)
    assert not _bids(conn, system) and order["supplier_name_raw"] == "M.A.I."
    assert order["award_amount_numeric"] == 98000 and order["award_date"] == "1981-08-12"


def test_1981_indian_line_uses_opening_prices_and_approval_dates(conn, books):
    review.import_year(conn, books, year=1981)
    for ref, prices, firm in [
        ("CLM81-28", [154630.30, 158895, 169070, 183290, 201300, 226582], "D. Bourke Construction Limited"),
        ("CLM81-29", [49000, 57600, 59785, 59800, 62244], "Continental Electric Company"),
    ]:
        rows = _bids(conn, ref)
        assert all(b["result_stage"] == "Tender opening" for b in rows)
        assert [b["bid_price_numeric"] for b in rows] == prices
        assert _call(conn, ref)["closing_date"] is None
        award, = _awards(conn, ref)
        assert award["supplier_name_raw"] == firm and award["award_amount_numeric"] == prices[0]
        assert award["award_date"] == "1981-07-22"


def test_1981_boating_federation_bridge_tender_results_and_pump_quote(conn, books):
    review.import_year(conn, books, year=1981)
    ref = EXECUTIVE + "#page=547"
    bids = _bids(conn, ref)
    assert len(bids) == 10 and all(b["result_stage"] == "Tender submissions" for b in bids)
    assert bids[0]["bidder_name_raw"] == "Massi Construction Co. Ltd."
    assert bids[1]["bid_price_numeric"] == 109844.57 and bids[9]["bid_price_numeric"] == 178100
    bridge, = _awards(conn, ref)
    assert bridge["award_date"] == "1981-07-29" and bridge["award_amount_numeric"] == 102424
    pump = EXECUTIVE + "#page=773"
    order, = _awards(conn, pump)
    assert not _bids(conn, pump)
    assert order["award_date"] == "1981-10-14" and order["award_amount_numeric"] == 18000


def test_1981_topographic_tender_preserves_distinct_names_and_extra_work(conn, books):
    review.import_year(conn, books, year=1981)
    ref = EXECUTIVE + "#page=571"
    offers = _bids(conn, ref)
    assert [b["bid_price_numeric"] for b in offers] == [17015, 17064, 21230, 25289.5, 26040]
    assert offers[0]["bidder_name_raw"] == "Northway Survey Corp."
    assert all(b["status"] == "not_stated" for b in offers)
    orders = sorted(_awards(conn, ref), key=lambda r: r["award_date"])
    assert [(a["award_date"], a["award_amount_numeric"]) for a in orders] == [
        ("1981-09-30", 17015), ("1981-12-09", 1081),
    ]
    assert all(a["supplier_name_raw"] == "Northway-Gestalt Corporation" for a in orders)


def test_1981_bluffers_sewer_uses_carried_resolution_and_opening(conn, books):
    review.import_year(conn, books, year=1981)
    ref = EXECUTIVE + "#page=572"
    offers = _bids(conn, ref)
    assert [b["bid_price_numeric"] for b in offers] == [45734, 69861.50, 81800, 82765, 234500]
    assert offers[0]["bidder_name_raw"] == "Silvio Construction Co. Ltd."
    order, = _awards(conn, ref)
    assert order["supplier_name_raw"] == "Silvio Construction Company Limited"
    assert order["award_date"] == "1981-08-12" and order["award_amount_numeric"] == 45734
    workshop, = _awards(conn, EXECUTIVE + "#page=558")
    assert workshop["supplier_name_raw"] == "C.T.M. General Contractors"
    assert workshop["award_date"] == "1981-08-12" and workshop["award_amount_numeric"] == 37565


def test_1981_marie_curtis_initial_tender_separate_purchase_and_retender(conn, books):
    review.import_year(conn, books, year=1981)
    only, = _bids(conn, "4362")
    assert only["bidder_name_raw"] == "M. Mastrangelo Construction Co. Ltd."
    assert only["bid_price_numeric"] == 138471 and not _awards(conn, "4362")
    beams = EXECUTIVE + "#page=559"
    order, = _awards(conn, beams)
    assert not _bids(conn, beams) and order["supplier_name_raw"] == "Pre-Con Company Limited"
    assert order["award_date"] == "1981-08-12" and order["award_amount_numeric"] == 52231
    other = EXECUTIVE + "#page=620"
    offers = _bids(conn, other)
    assert [b["bid_price_numeric"] for b in offers] == [61660, 69055, 92200, 94450]
    assert all(b["result_stage"] == "Tender opening" and b["status"] == "not_stated" for b in offers)
    built, = _awards(conn, other)
    assert built["supplier_name_raw"] == "Ellren Construction"
    assert built["award_date"] == "1981-09-09" and built["award_amount_numeric"] == 61660


def test_1981_parker_avenue_records_four_bids_and_corrected_approval(conn, books):
    review.import_year(conn, books, year=1981)
    ref = EXECUTIVE + "#page=618"
    offers = _bids(conn, ref)
    assert [o["bid_price_numeric"] for o in offers] == [74892.30, 81748, 108073.74, 138430]
    assert [o["status"] for o in offers] == ["compliant"] + ["not_stated"] * 3
    order, = _awards(conn, ref)
    assert order["supplier_name_raw"] == offers[0]["bidder_name_raw"] == "Lou Savini Limited"
    assert order["award_date"] == "1981-09-09" and order["award_amount_numeric"] == 74896.30


def test_1981_late_supplies_keep_each_price_and_exclude_tractor_disposal(conn, books):
    review.import_year(conn, books, year=1981)
    for ref, date, cost in [
        ("CLM81-32", "1981-09-09", 10700), ("CLM81-36", "1981-09-30", 1395),
        ("CLM81-37", "1981-09-30", 2475.31), ("CLM81-44", "1981-12-09", None),
    ]:
        assert not _bids(conn, ref)
        order, = _awards(conn, ref)
        assert order["award_date"] == date and order["award_amount_numeric"] == cost
        if cost is None:
            assert order["award_amount"] == "$2,850.00 each" and "7%" in order["lot"]
    assert _call(conn, "CLM81-38") is None


def test_1981_brochure_price_with_two_commas_stays_as_printed(conn, books):
    review.import_year(conn, books, year=1981)
    ref = "81-7(I&E)"
    offers = _bids(conn, ref)
    assert len(offers) == 10 and offers[4]["bidder_name_raw"] == "Yorkville Press Company Limited"
    assert offers[4]["bid_price"] == "13,520,91" and offers[4]["bid_price_numeric"] is None
    assert offers[0]["bid_price_numeric"] == 10495 and offers[-1]["bid_price_numeric"] == 15625
    order, = _awards(conn, ref)
    assert order["supplier_name_raw"] == "C.F. Haughton Limited"
    assert order["award_amount_numeric"] == 10495 and order["award_date"] == "1981-10-14"


def test_1981_kortright_material_lots_distinct_from_labour_and_mill_study(conn, books):
    review.import_year(conn, books, year=1981)
    materials = _awards(conn, "81-8(I&E)")
    assert {m["supplier_name_raw"]: m["award_amount_numeric"] for m in materials} == {
        "Card Lumber": 5911, "Cadillac Lumber": 2001, "Argo Lumber": 1742,
    }
    labour, = _awards(conn, "81-9(I&E)")
    study, = _awards(conn, EXECUTIVE + "#page=825&search=Mill")
    assert labour["supplier_name_raw"] == "Scioli Construction" and labour["award_amount_numeric"] == 7300
    assert study["award_amount_numeric"] == 2500 and "ceiling" in study["lot"]
    assert all(m["award_date"] == "1981-11-11" for m in [*materials, labour, study])


def test_1981_visitor_centre_study_counts_three_proposals_after_four_interviews(conn, books):
    review.import_year(conn, books, year=1981)
    ref = EXECUTIVE + "#page=175"
    offers = _bids(conn, ref)
    assert [o["bid_price_numeric"] for o in offers] == [21000, 14400, 16500]
    assert all(o["report_url"] == review._url(198354) for o in offers)
    assert all(o["result_stage"] == "Proposal submissions" for o in offers)
    assert all("expenses" in o["price_header"] for o in offers)
    assert offers[1]["bidder_name_raw"] == "DELOITTE, HASKINS & SELLS ASSOCIATES"
    order, = _awards(conn, ref)
    assert order["supplier_name_raw"] == "Deloitte, Haskins & Sells Associates"
    assert order["report_url"] == EXECUTIVE and order["award_date"] == "1981-04-08"
    assert order["award_amount_numeric"] == 14400 and "ceiling" in order["lot"]


def test_1981_only_named_architect_and_subsequent_visitor_centre_extra_work(conn, books):
    review.import_year(conn, books, year=1981)
    ref = EXECUTIVE + "#page=603"
    named, = _bids(conn, ref)
    assert named["report_url"] == review._url(198234)
    assert named["bidder_name_raw"] == "Gordon Cheney Architect"
    assert named["result_stage"] == "Proposal submissions" and named["bid_price"] is None
    choice, extra = sorted(_awards(conn, ref), key=lambda row: row["award_date"])
    assert choice["award_date"] == "1981-10-28" and choice["report_url"] == EXECUTIVE
    assert choice["award_amount"] is None and "funds" in choice["lot"]
    assert extra["award_date"] == "1985-03-08" and extra["report_url"] == review._url(198167)
    assert extra["supplier_name_raw"] == "Gordon Cheney" and extra["award_amount_numeric"] == 15000
    assert "additional work" in extra["lot"]


def test_1981_conservation_area_design_services_exclude_estimated_construction(conn, books):
    review.import_year(conn, books, year=1981)
    ref = EXECUTIVE + "#page=825&search=Design"
    proposal, = _bids(conn, ref)
    assert proposal["report_url"] == EXECUTIVE and proposal["bid_price"] is None
    assert proposal["bidder_name_raw"] == "Gordon Cheney Architect"
    assert "Indian Line" in _call(conn, ref)["title"]
    award, = _awards(conn, ref)
    assert award["award_amount_numeric"] == 15200 and award["award_date"] == "1981-11-11"
    assert "Ontario" in award["lot"]


def test_1981_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-1981"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 60, "agency_bid": 208, "agency_award": 67}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 208 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 192
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 168
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 4


@pytest.mark.parametrize("doc", ["198341", "198354", "198234", "198167"])
def test_1981_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_1981.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=1981)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

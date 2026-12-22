"""The 1982 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

EXECUTIVE = review._url(198269)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_1982.toml"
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


def test_1982_pumps_paper_and_bags_use_quotation_index_and_executive_prices(conn, books):
    review.import_year(conn, books, year=1982)
    for ref, title, values, tax in [
        ("CLM82-01", "pumps", [1708, 1760, 2001.92, 2300, 2700], "Plus"),
        ("CLM82-02", "paper", [10196.57, 11927.77, 12120.64, 14653.06], "Including"),
        ("CLM82-03", "bags", [2563.24, 2858.02, 3330.64, 3407.20, 5226.81], "Including"),
    ]:
        assert title in _call(conn, ref)["title"]
        assert _call(conn, ref.removeprefix("CLM")) is None
        bids = _bids(conn, ref)
        assert [b["bid_price_numeric"] for b in bids] == values
        assert all(b["report_url"] == EXECUTIVE and b["hst_basis"] is None for b in bids)
        assert all(b["result_stage"] == "Quotation submissions" for b in bids)
        order, = _awards(conn, ref)
        assert order["report_url"] == EXECUTIVE and order["award_date"] == "1982-02-17"
        assert order["lot"].startswith(tax) and order["award_amount_numeric"] == values[0]
    assert _bids(conn, "CLM82-01")[-1]["bidder_name_raw"] == "Fred Cowstable Well Drilling"


def test_1982_spring_decisions_without_comparisons_are_awards_only(conn, books):
    review.import_year(conn, books, year=1982)
    for ref, value, date in [
        ("82-2(I&E)", 6998, "1982-03-03"),
        ("82-3(I&E)", 3358.94, "1982-03-03"),
        ("CLM82-04", 16327, "1982-03-17"),
        ("CLM82-05", 5429.16, "1982-04-07"),
        ("CLM82-08", 43514.76, "1982-04-07"),
        ("CLM82-11", 38808.48, "1982-04-07"),
        ("CLM82-15", 15443.29, "1982-04-07"),
        ("CLM82-17", 8022.06, "1982-04-28"),
        ("CLM82-18", 6698.20, "1982-04-28"),
    ]:
        assert not _bids(conn, ref)
        award, = _awards(conn, ref)
        assert award["award_date"] == date and award["award_amount_numeric"] == value
        assert award["report_url"] == EXECUTIVE


def test_1982_vehicle_rates_and_nonstandard_prices_remain_text(conn, books):
    review.import_year(conn, books, year=1982)
    rentals = _awards(conn, "CLM82-07")
    assert len(rentals) == 3
    assert all(r["supplier_name_raw"] == "Somerville Car & Truck Limited" for r in rentals)
    assert [r["award_amount"] for r in rentals] == [
        "$500.00 a month", "$385.00 a month", "$385.00 a month",
    ]
    assert "14 cents" in rentals[0]["lot"] and all("10 cents" in r["lot"] for r in rentals[1:])
    for ref, price in [("CLM82-09", "$20,957.18 + $47.08"), ("CLM82-10", "$22.660.00")]:
        award, = _awards(conn, ref)
        assert award["award_amount"] == price and award["award_amount_numeric"] is None
        assert not _bids(conn, ref)


def test_1982_maintenance_approvals_preserve_per_unit_terms(conn, books):
    review.import_year(conn, books, year=1982)
    for ref, amount, date in [
        ("CLM82-24", "$7,295.00", "1982-05-19"),
        ("CLM82-25", ".2437¢ a gallon", "1982-05-19"),
        (EXECUTIVE + "#page=264", "$1,730.00", "1982-06-16"),
        ("CLM82-27", "$6,575.00", "1982-07-14"),
        ("CLM82-29", "$1,820.61", "1982-07-14"),
    ]:
        assert not _bids(conn, ref)
        order, = _awards(conn, ref)
        assert order["award_amount"] == amount and order["award_date"] == date
    tables = _awards(conn, "CLM82-28")
    assert [o["award_amount"] for o in tables] == ["$78.50/table + PST", "$81.50/table + PST"]
    assert all(o["award_amount_numeric"] is None for o in tables)
    assert "180" in tables[0]["lot"] and "30" in tables[1]["lot"]


def test_1982_marketing_decisions_distinguish_joint_proposal_and_received_submission(conn, books):
    review.import_year(conn, books, year=1982)
    for scope, amount in [("Telidon", 3037.50), ("Posters", 3106)]:
        ref = EXECUTIVE + "#page=254&search=" + scope
        assert not _bids(conn, ref)
        award, = _awards(conn, ref)
        assert award["award_amount_numeric"] == amount and award["award_date"] == "1982-06-02"
    plan = EXECUTIVE + "#page=266&search=Marketing"
    proposal, = _bids(conn, plan)
    assert proposal["bidder_name_raw"] == "Woods Gordon" and proposal["bid_price"] is None
    assert proposal["result_stage"] == "Proposal submissions"
    assert proposal["report_url"] == review._url(198283)
    decision, = _awards(conn, plan)
    assert decision["award_amount_numeric"] == 27000 and "$3,000" in decision["lot"]
    assert decision["award_date"] == "1982-06-16" and decision["report_url"] == EXECUTIVE


def test_1982_bluffers_paving_and_lighting_are_separate_decisions(conn, books):
    review.import_year(conn, books, year=1982)
    paving = EXECUTIVE + "#page=266&search=Paving"
    assert not _bids(conn, paving)
    surface, = _awards(conn, paving)
    assert surface["award_amount_numeric"] == 32994 and surface["award_date"] == "1982-06-16"
    lighting = EXECUTIVE + "#page=365"
    rows = _bids(conn, lighting)
    assert [b["bid_price_numeric"] for b in rows] == [42563, 56985, 75062, 78665, 79750, 95840]
    assert all(b["result_stage"] == "Tender opening" for b in rows)
    award, = _awards(conn, lighting)
    assert award["supplier_name_raw"] == "Ontario Electric Construction Company Limited"
    assert award["award_amount_numeric"] == 42563 and award["award_date"] == "1982-07-14"


def test_1982_dillon_approvals_keep_later_increases_with_their_studies(conn, books):
    review.import_year(conn, books, year=1982)
    for page, topic, date, base, second, added, book in [
        (358, "Mimico", "1982-07-14", 32500, "1983-06-29", 5000, 198219),
        (580, "Boyd", "1982-10-06", 90000, "1984-03-21", 9980, 198135),
    ]:
        ref = EXECUTIVE + f"#page={page}"
        assert topic in _call(conn, ref)["title"] and not _bids(conn, ref)
        rows = sorted(_awards(conn, ref), key=lambda a: a["award_date"])
        assert [(a["award_date"], a["award_amount_numeric"], a["report_url"]) for a in rows] == [
            (date, base, EXECUTIVE), (second, added, review._url(book)),
        ]
        assert all(a["supplier_name_raw"] == "M.M. Dillon Limited" for a in rows)
        assert "Minist" in rows[1]["lot"]


def test_1982_bolton_engineering_costs_are_distinct_from_construction_awards(conn, books):
    review.import_year(conn, books, year=1982)
    design = EXECUTIVE + "#page=19"
    assert not _bids(conn, design)
    estimates = sorted(_awards(conn, design), key=lambda a: a["award_date"])
    assert [(a["award_date"], a["award_amount_numeric"], a["report_url"]) for a in estimates] == [
        ("1982-03-03", 137500, EXECUTIVE), ("1983-05-04", 53500, review._url(198219)),
    ]
    assert all(a["supplier_name_raw"] == "Marshall Macklin Monaghan Ltd." for a in estimates)
    assert all("estimate" in a["lot"] for a in estimates)
    assert "Phase II" in estimates[1]["lot"]


def test_1982_bolton_keeps_seven_phase_one_changes_and_deletion_as_text(conn, books):
    review.import_year(conn, books, year=1982)
    ref = EXECUTIVE + "#page=429"
    bids = _bids(conn, ref)
    assert [b["bid_price_numeric"] for b in bids] == [779460, 1020351.47, 1125856.07]
    assert all(b["status"] == "compliant" and b["result_stage"] == "Tender opening" for b in bids)
    contract, *orders = _awards(conn, ref)
    assert contract["award_date"] == "1982-09-08" and contract["award_amount_numeric"] == 779460
    assert [r["lot"].split(",")[0] for r in orders] == [f"Extra work order {n}" for n in range(1, 8)]
    assert [r["award_amount_numeric"] for r in orders] == [11160, 12645, 1085, 5000, 5740, None, 50260]
    assert [r["award_date"] for r in orders] == [
        "1982-11-10", "1982-11-10", "1983-01-26", "1983-01-26",
        "1983-05-04", "1983-06-15", "1983-06-15",
    ]
    assert orders[5]["award_amount"] == "$50,270.00 (deletion)"
    assert "addition" in orders[6]["lot"] and all("Ministry" in r["lot"] for r in orders)
    assert all(r["report_url"] == EXECUTIVE for r in orders[:4])
    assert all(r["report_url"] == review._url(198219) for r in orders[4:])
    assert all(r["supplier_name_raw"] == "Mardave Construction Limited" for r in [contract, *orders])


def test_1982_mapping_opening_counted_once_and_bluffers_sewer_has_thirteen_tenders(conn, books):
    review.import_year(conn, books, year=1982)
    mapping = EXECUTIVE + "#page=431"
    rows = _bids(conn, mapping)
    assert [b["bid_price_numeric"] for b in rows] == [15189, 28097.70, 31049.41, 32449.14, 39484, 42220.50]
    assert rows[0]["status"] == "compliant" and all(b["status"] == "not_stated" for b in rows[1:])
    assert rows[2]["bidder_name_raw"] == "Marshall, Macklin Monaghan"
    award, = _awards(conn, mapping)
    assert award["award_amount_numeric"] == 15189 and award["award_date"] == "1982-09-08"
    sewer = EXECUTIVE + "#page=596"
    assert [r["bid_price_numeric"] for r in _bids(conn, sewer)] == [
        30900, 33250, 33847, 40502, 41569, 45850, 47510, 47642, 48418, 51896, 57500, 64050, 70449.40,
    ]
    contract, = _awards(conn, sewer)
    assert contract["supplier_name_raw"] == "Silvio Construction Co. Ltd."
    assert contract["award_amount_numeric"] == 30900 and contract["award_date"] == "1982-10-27"


def test_1982_bluffers_circulation_study_has_a_distinct_sediment_analysis(conn, books):
    review.import_year(conn, books, year=1982)
    ref = EXECUTIVE + "#page=379"
    assert not _bids(conn, ref)
    original, extra = sorted(_awards(conn, ref), key=lambda a: a["award_date"])
    assert original["award_amount_numeric"] == 15053.50 and original["award_date"] == "1982-08-18"
    assert extra["award_amount_numeric"] == 1000 and extra["award_date"] == "1982-12-08"
    assert "sediment" in extra["lot"] and original["supplier_name_raw"] == extra["supplier_name_raw"]


def test_1982_albion_river_crossing_materials_and_separate_paving(conn, books):
    review.import_year(conn, books, year=1982)
    crossing = EXECUTIVE + "#page=380"
    assert not _bids(conn, crossing)
    orders = _awards(conn, crossing)
    assert sorted(a["award_amount_numeric"] for a in orders) == [1168, 1480, 1960, 4195, 10862.81, 11800]
    assert sum(a["supplier_name_raw"] == "Dick Construction" for a in orders) == 3
    assert all(a["award_date"] == "1982-08-18" for a in orders)
    for ref, firm, cost in [
        ("CLM82-41", "Graham Bros. Construction", 6300),
        ("CLM82-37A", "Davis Construction Co.", 14175),
        ("CLM82-37B", "Armbro Materials & Construction Ltd.", 14000),
    ]:
        order, = _awards(conn, ref)
        assert order["supplier_name_raw"] == firm and order["award_amount_numeric"] == cost
        assert order["award_date"] == "1982-10-06"


def test_1982_printing_contracts_and_claremont_roofing_keep_meeting_dates(conn, books):
    review.import_year(conn, books, year=1982)
    for ref, price, date in [
        ("82-4(I&E)", 6489.29, "1982-08-18"),
        ("82-5(I&E)", 15968, "1982-09-08"),
        ("82-6(I&E)", 10943.63, "1982-11-24"),
        ("82-7(I&E)", 7986.82, "1982-11-24"),
        ("83-1(I&E)", 2145, "1983-01-12"),
    ]:
        order, = _awards(conn, ref)
        assert order["award_amount_numeric"] == price and order["award_date"] == date
        assert not _bids(conn, ref)
    assert _call(conn, "82-5(I&E)")["posted_date"] is None


def test_1982_ski_equipment_keeps_unit_rates_outside_shared_total(conn, books):
    review.import_year(conn, books, year=1982)
    assert not _bids(conn, "CLM82-34")
    rows = _awards(conn, "CLM82-34")
    assert [r["award_amount"] for r in rows] == ["$5.05/pair", "$18.00/pair", "$6.25/pair", "$45.00/pair"]
    assert all(r["award_amount_numeric"] is None and r["award_date"] == "1982-09-08" for r in rows)
    assert [r["supplier_name_raw"] for r in rows] == ["KARHU-TITAN LTD."] + ["VIKSKI CANADA LTD."] * 3
    for ref, price in [("CLM82-32", 14666.25), ("CLM82-33", 2362.80)]:
        order, = _awards(conn, ref)
        assert order["award_amount_numeric"] == price and order["award_date"] == "1982-09-08"


def test_1982_kortright_groups_quotes_by_project(conn, books):
    review.import_year(conn, books, year=1982)
    building = _awards(conn, EXECUTIVE + "#page=593&search=Land")
    assert {a["supplier_name_raw"]: a["award_amount_numeric"] for a in building} == {
        "Argo Lumber": 2321.90, "United Lumber": 2242.53, "Scioli Carpenters": 6500,
        "Franore Drain & Concrete": 17040,
    }
    storage, = _awards(conn, EXECUTIVE + "#page=593&search=Windmill")
    assert storage["supplier_name_raw"] == "Argo Lumber" and storage["award_amount_numeric"] == 2584.38
    gravel, lumber = _awards(conn, EXECUTIVE + "#page=594")
    assert gravel["award_amount"] == "$5.00/ton" and gravel["award_amount_numeric"] is None
    assert "500 tons" in gravel["lot"] and lumber["award_amount_numeric"] == 5978.08
    assert all(a["award_date"] == "1982-10-27" for a in [storage, gravel, lumber, *building])


def test_1982_playground_uses_explicit_index_correction_and_tree_lifter_retains_46(conn, books):
    review.import_year(conn, books, year=1982)
    for ref, title, supplier, cost, date in [
        ("CLM82-39", "playground", "Children's Playground Inc.", 13250, "1982-12-08"),
        ("CLM82-46", "lifter", "Otto Timm Enterprises Limited", 3662.18, "1982-11-24"),
    ]:
        assert title in _call(conn, ref)["title"]
        award, = _awards(conn, ref)
        assert award["supplier_name_raw"] == supplier and award["award_amount_numeric"] == cost
        assert award["report_url"] == EXECUTIVE and award["award_date"] == date


def test_1982_november_and_december_equipment_and_supplies(conn, books):
    review.import_year(conn, books, year=1982)
    for ref, cost in [
        ("CLM82-26", 7389.48), ("CLM82-35", 1395), ("CLM82-40", 5330.40),
        ("CLM82-44", 2100), (EXECUTIVE + "#page=636", 2294), ("CLM82-48", 5225),
    ]:
        order, = _awards(conn, ref)
        assert order["award_amount_numeric"] == cost
        assert order["award_date"] == ("1982-12-08" if ref == "CLM82-48" else "1982-11-10")
        assert not _bids(conn, ref)


def test_1982_management_proposal_and_successive_food_service_terms(conn, books):
    review.import_year(conn, books, year=1982)
    agreement = EXECUTIVE + "#page=703"
    offer, = _bids(conn, agreement)
    assert offer["bidder_name_raw"] == "Dalmar Foods Limited"
    assert offer["result_stage"] == "Proposal submissions" and offer["bid_price"] is None
    assert _call(conn, agreement)["closing_date"] is None
    terms = sorted(_awards(conn, agreement), key=lambda a: (a["award_date"], a["lot"]))
    assert len(terms) == 6
    assert all(a["supplier_name_raw"] == "Dalmar Foods Limited" for a in terms)
    assert all(a["award_amount_numeric"] is None for a in terms)
    for term, date, fee, book in zip(terms[:4], [
        "1983-01-12", "1983-11-02", "1984-12-12", "1985-11-15",
    ], [
        "6.5% of operating costs", "4.25% of net sales", "3.60% of sales", "3.0% of net sales",
    ], [198269, 198219, 198135, 198167], strict=True):
        assert term["award_date"] == date and term["report_url"] == review._url(book)
        assert fee in term["lot"] and term["award_amount"] is None
    extension, retainer = terms[-2:]
    assert "until" in extension["lot"] and extension["award_amount"] is None
    assert "as required" in retainer["lot"] and retainer["award_amount"] == "$2,200.00 a month"
    for item in (extension, retainer):
        assert item["report_url"] == review._url(202224) and item["award_date"] == "1987-01-30"


def test_1982_final_meeting_keeps_rental_year_as_printed_and_video_quote_separate(conn, books):
    review.import_year(conn, books, year=1982)
    playback = EXECUTIVE + "#page=736&search=Videocassette"
    rental = EXECUTIVE + "#page=736&search=Rental"
    order, = _awards(conn, playback)
    assert order["supplier_name_raw"] == "Applied Electronics" and order["award_amount_numeric"] == 5145
    assert "1982" in _call(conn, rental)["title"]
    firms = _awards(conn, rental)
    assert len(firms) == 2 and {a["supplier_name_raw"] for a in firms} == {
        "Sartor & Susin Limited", "Mark O'Connor Disposal Demolition Ltd.",
    }
    assert not _bids(conn, rental) and not _bids(conn, playback)
    assert all(a["award_amount"] is None and "Ministry" in a["lot"] for a in firms)
    assert all(a["award_date"] == "1983-01-26" for a in [order, *firms])


def test_1982_kortright_concept_plan_keeps_quoted_fee_before_expenses(conn, books):
    review.import_year(conn, books, year=1982)
    plan = EXECUTIVE + "#page=658"
    assert not _bids(conn, plan)
    award, = _awards(conn, plan)
    assert award["supplier_name_raw"] == "The Landplan Collaborative Limited"
    assert award["award_amount_numeric"] == 3975 and "expenses" in award["lot"]
    assert award["award_date"] == "1982-12-08"


def test_1982_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-1982"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 60, "agency_bid": 44, "agency_award": 92}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 44 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 42
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 44
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 7


@pytest.mark.parametrize("doc", ["198259", "198269", "198219", "198135", "198167", "202224", "198283"])
def test_1982_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_1982.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=1982)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

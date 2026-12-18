"""The 1985 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(198184)
EXECUTIVE = review._url(198167)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_1985.toml"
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


def test_1985_lamps_paper_garbage_and_hydro(conn, books):
    review.import_year(conn, books, year=1985)
    for ref, count, name, price in (
        ("CLM85-04", 3, "Robertson Electric", 3918.51),
        ("CLM85-07", 6, "The Fenton Company", 12330.68),
        ("CLM85-09", 5, "Apache Plastics", 3044.79),
        ("CLM85-10", 3, "Mesar Electric Ltd.", 2350),
    ):
        rows = _bids(conn, ref)
        assert len(rows) == count and all(b["result_stage"] == "Quotation submissions" for b in rows)
        assert all(b["report_url"] == EXECUTIVE and b["hst_basis"] is None for b in rows)
        award, = _awards(conn, ref)
        assert award["supplier_name_raw"] == name and award["award_amount_numeric"] == price
        assert award["award_date"] == "1985-02-20"
    assert [b["bid_price_numeric"] for b in _bids(conn, "CLM85-04")] == [3918.51, 4291.47, 8147.54]
    assert _bids(conn, "CLM85-09")[-1]["bid_price_numeric"] == 3579.45


def test_1985_fleet_preserves_crew_cab_commas_and_van_trade(conn, books):
    review.import_year(conn, books, year=1985)
    dump = _bids(conn, "CLM85-05")
    assert len(dump) == 5 and dump[0]["bid_price_numeric"] == 58278.50
    crew = _bids(conn, "CLM85-06")
    assert len(crew) == 5 and crew[0]["bid_price"] == "$14,776,78" and crew[0]["bid_price_numeric"] is None
    award, = _awards(conn, "CLM85-06")
    assert award["award_amount"] == "$14,776.78" and award["award_amount_numeric"] == 14776.78
    assert award["supplier_name_raw"] == "McArthur Ford Sales"
    van = _bids(conn, "CLM85-08")
    assert [b["bid_price_numeric"] for b in van] == [12660.55, 12894.95, 14768.14]
    assert all(b["lot"] == "With trade" for b in van)
    for ref in ("CLM85-05", "CLM85-06", "CLM85-08"):
        award, = _awards(conn, ref)
        assert "licence" in award["lot"] and award["award_date"] == "1985-02-20"


def test_1985_black_creek_millwork_decisions_do_not_list_losing_quotes(conn, books):
    review.import_year(conn, books, year=1985)
    for page, firm, amount in (
        (59, "Fair Line Products Limited", 55150),
        (60, "Mallt Investments Inc. (C.D.A. Industries)", 109563),
    ):
        ref = f"{EXECUTIVE}#page={page}"
        assert not _bids(conn, ref)
        award, = _awards(conn, ref)
        assert award["supplier_name_raw"] == firm and award["award_amount_numeric"] == amount
        assert award["award_date"] == "1985-03-08"


def test_1985_bulldozer_rentals_share_a_page_and_use_separate_rates(conn, books):
    review.import_year(conn, books, year=1985)
    for site, count, rate, total, firm in (
        ("Colonel", 9, 60, 43425, "R.C. Contracting Inc."),
        ("Marine", 7, 62, 47125, "Petrex Contracting Inc."),
    ):
        ref = f"{EXECUTIVE}#page=73&search={site}"
        rows = _bids(conn, ref)
        assert Counter(b["lot"] for b in rows) == {"Hourly rate": count, "Total": count}
        assert [b["bid_price_numeric"] for b in rows
                if b["lot"] == "Hourly rate" and b["bidder_name_raw"].startswith("Harry Hamilton")] == [rate]
        award, = _awards(conn, ref)
        assert award["supplier_name_raw"] == firm and award["award_amount_numeric"] == total
        assert award["award_date"] == "1985-03-26"


def test_1985_heart_lake_preserves_combined_reduction_and_irregular_total(conn, books):
    review.import_year(conn, books, year=1985)
    rows = _bids(conn, "85-2(PS)")
    assert len(rows) == 12 and rows[0]["bidder_name_raw"] == "Jen-Yor onstruction"
    assert [b["bid_price"] for b in rows if b["lot"] == "Total cost"] == ["$61,557.", "$69.900.", "$77,279."]
    assert [b["bid_price"] for b in rows if b["lot"].startswith("Reduction")] == ["$3,000.", "$4,000.", "nil"]
    award, = _awards(conn, "85-2(PS)")
    assert award["supplier_name_raw"] == "Jen-Yor Construction Ltd."
    assert award["award_amount_numeric"] == 61557 and award["award_date"] == "1985-04-12"


def test_1985_nursery_and_fleet_licence_and_delivery_terms(conn, books):
    review.import_year(conn, books, year=1985)
    nursery = _bids(conn, "FOD85-18")
    assert [b["bid_price_numeric"] for b in nursery] == [33170, 35528.73]
    assert nursery[0]["bidder_name_raw"] == "R. and W. Equipment Limited"
    irrigation, = _awards(conn, "FOD85-18")
    assert irrigation["supplier_name_raw"] == "R. & W. Equipment Limited"
    assert irrigation["award_date"] == "1985-05-10"
    van = _bids(conn, "FOD85-31")
    assert len(van) == 3 and all(b["bid_price"].endswith(" + Licence") for b in van)
    truck, = _awards(conn, "FOD85-31")
    assert truck["award_amount_numeric"] == 12867.55 and truck["lot"] == "Plus licence"
    tractor = _bids(conn, "FOD85-39")
    assert len(tractor) == 6 and all(b["hst_basis"] is None for b in tractor)
    assert tractor[0]["bid_price_numeric"] == 12417.35 and tractor[0]["status"] == "not_stated"
    assert tractor[1]["bid_price_numeric"] == 13353.60 and tractor[1]["status"] == "compliant"
    snow, = _awards(conn, "FOD85-39")
    assert snow["supplier_name_raw"] == "West Metro Ford Sales Ltd."
    assert snow["award_amount_numeric"] == 13353.60 and snow["award_date"] == "1985-12-13"


def test_1985_waterfront_monitoring_award_explicitly_awaits_ministry_approval(conn, books):
    review.import_year(conn, books, year=1985)
    ref = EXECUTIVE + "#page=186"
    rows = _bids(conn, ref)
    assert Counter(b["lot"] for b in rows) == {"Chemistry": 5, "Taxonomy": 5}
    assert all(b["result_stage"] == "Proposal submissions" for b in rows)
    assert rows[4]["bidder_name_raw"] == "IEC Beak Consultants Ltd." and rows[4]["bid_price"] == "$28,726."
    assert rows[6]["bidder_name_raw"] == "Environmental Applications Group" and rows[6]["bid_price"] == "$2,820."
    assert not _awards(conn, ref)


def test_1985_south_marine_opening_and_subsequent_authority_approval(conn, books):
    review.import_year(conn, books, year=1985)
    rows = _bids(conn, "WF85-03")
    assert len(rows) == 6 and all(b["result_stage"] == "Tender opening" for b in rows)
    assert all(b["report_url"] == EXECUTIVE for b in rows)
    assert rows[2]["bid_price_numeric"] == 57750 and "half" in rows[2]["lot"]
    assert rows[2]["status"] == "not_stated"
    award, = _awards(conn, "WF85-03")
    assert award["report_url"] == AUTHORITY and award["award_date"] == "1985-06-21"
    assert award["award_amount_numeric"] == 175800 and award["supplier_name_raw"] == "Dufferin Aggregates"


def test_1985_fallingbrook_combined_and_colonel_smith_split_stone_awards(conn, books):
    review.import_year(conn, books, year=1985)
    fall = _bids(conn, "WF85-04")
    assert [b["bid_price_numeric"] for b in fall] == [37950, 37950, 38180, 9100, 9450, 10220]
    combined, = _awards(conn, "WF85-04")
    assert combined["supplier_name_raw"] == "Nelson Aggregates" and combined["award_amount"] == "$47,C50.00"
    assert combined["award_amount_numeric"] is None
    smith = _bids(conn, "WF85-08")
    assert len(smith) == 7 and "15%" in smith[3]["lot"] and smith[3]["bid_price_numeric"] == 13550
    assert [(a["lot"], a["supplier_name_raw"], a["award_amount_numeric"]) for a in _awards(conn, "WF85-08")] == [
        ("Primary armour stone", "Dufferin Aggregates", 85365),
        ("Rip rap stone", "Nelson Aggregates", 36720),
    ]
    for ref in ("WF85-04", "WF85-08"):
        assert all(a["award_date"] == "1985-06-14" and a["report_url"] == EXECUTIVE for a in _awards(conn, ref))


def test_1985_excavation_opening_keeps_equal_prices_and_independent_supplier_spelling(conn, books):
    review.import_year(conn, books, year=1985)
    rows = _bids(conn, "WF85-05")
    assert len(rows) == 14 and rows[0]["bidder_name_raw"] == "York Excavating & Grading Co. Ltd."
    assert [b["bid_price_numeric"] for b in rows[5:7]] == [99570, 99570]
    assert rows[-1]["bid_price_numeric"] == 195020
    award, = _awards(conn, "WF85-05")
    assert award["supplier_name_raw"] == "York Excavating & Grading Company Limited"
    assert award["award_amount_numeric"] == 80950 and award["award_date"] == "1985-06-14"


def test_1985_equipment_schedule_keeps_hourly_rates_and_one_time_charges_separate(conn, books):
    review.import_year(conn, books, year=1985)
    ref = EXECUTIVE + "#page=12"
    rows = _bids(conn, ref)
    assert Counter(b["bidder_name_raw"] for b in rows) == {
        "Mark O'Connor": 21, "MJB Construction": 9, "Salvador": 8, "Vic Priestly": 11,
        "York Excavating and Grading Co.": 12, "Sartor & Susin": 13,
    }
    assert Counter(b["price_header"] for b in rows) == {
        "Hourly rate": 67, "Float moves": 4, "Moving equipment": 2, "Containers": 1,
    }
    assert {b["lot"]: b["bid_price"] for b in rows if b["bidder_name_raw"] == "Mark O'Connor"
            and b["price_header"] != "Hourly rate"} == {
        "Under 15 tons": "$90.00", "Over 15 tons, minimum": "$130.00",
        "Containers, 14 to 50 cubic yards": "$90.00 plus dumping",
    }
    assert [b["bid_price_numeric"] for b in rows if b["price_header"] == "Float moves"] == [150, 200, 120, 95]
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "Sartor & Susin Limited" and award["award_amount"] is None
    assert award["award_date"] == "1985-02-20"


def test_1985_ajax_paths_and_headwater_mapping_are_distinct_approvals(conn, books):
    review.import_year(conn, books, year=1985)
    paths = EXECUTIVE + "#page=409"
    assert [b["bid_price_numeric"] for b in _bids(conn, paths)] == [26778, 37002, 44755.34, 53415]
    award, = _awards(conn, paths)
    assert award["supplier_name_raw"] == "Associated Paving Co. Ltd."
    assert award["award_amount_numeric"] == 26778 and award["award_date"] == "1985-09-27"
    maps = EXECUTIVE + "#page=422"
    assert not _bids(conn, maps)
    consultant, = _awards(conn, maps)
    assert consultant["supplier_name_raw"] == "Paragon Engineering Ltd."
    assert consultant["award_amount_numeric"] == 16100 and "ceiling" in consultant["lot"]


def test_1985_rouge_river_four_proposals_and_one_fee_ceiling(conn, books):
    review.import_year(conn, books, year=1985)
    ref = EXECUTIVE + "#page=423&search=Rouge"
    rows = _bids(conn, ref)
    assert [b["bidder_name_raw"] for b in rows] == [
        "M.M. Dillon Limited", "MacLaren Engineers", "Cosburn Paterson Wardman & Associates Ltd.",
        "Giffels Associates Ltd.",
    ]
    assert all(b["result_stage"] == "Proposal submissions" and b["bid_price"] is None for b in rows)
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == rows[2]["bidder_name_raw"]
    assert award["award_amount_numeric"] == 9500 and "ceiling" in award["lot"]


def test_1985_flood_warning_terminal_quotes_are_per_unit(conn, books):
    review.import_year(conn, books, year=1985)
    ref = EXECUTIVE + "#page=423&search=terminals"
    rows = _bids(conn, ref)
    assert [b["bid_price"] for b in rows] == ["$2,750/unit", "$2,867/unit", "$1,350/unit", "$920/unit"]
    assert rows[-1]["lot"] == "Texas Instruments 707"
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "Data Terminal Mart" and award["award_amount_numeric"] == 36422.80
    assert "37" in award["lot"] and "taxes" in award["lot"] and award["award_date"] == "1985-10-18"


def test_1985_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-1985"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 25, "agency_bid": 214, "agency_award": 25}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 214 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 179
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 107
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 2


@pytest.mark.parametrize("doc", ["198184", "198167"])
def test_1985_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_1985.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=1985)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

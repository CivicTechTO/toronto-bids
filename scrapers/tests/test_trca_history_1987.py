"""The 1987 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(198200)
EXECUTIVE = review._url(198202)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_1987.toml"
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


def test_1987_bulldozer_opening_embedded_in_executive_minutes(conn, books):
    review.import_year(conn, books, year=1987)
    ref = EXECUTIVE + "#page=57"
    rows = _bids(conn, ref)
    assert Counter(b["lot"] for b in rows) == {"Hourly rate": 7, "Estimated total": 7}
    assert rows[0]["bid_price"] == "$36.50/hour" and rows[0]["bid_price_numeric"] is None
    assert rows[1]["bidder_name_raw"] == "R.C. Contracting Inc."
    assert rows[7]["bid_price_numeric"] == 54750 and rows[-1]["bid_price_numeric"] == 112500
    assert all(b["status"] == "not_stated" and b["result_stage"] == "Tender opening" for b in rows)
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "Petrex Contracting Incorporated"
    assert award["award_amount_numeric"] == 54750 and award["award_date"] == "1987-04-03"


def test_1987_quarry_rates_per_site_and_shared_approvals(conn, books):
    review.import_year(conn, books, year=1987)
    awards = []
    for num, count in ((2, 9), (3, 5), (4, 10), (5, 10), (6, 8)):
        ref = f"ED87-{num:02}"
        rows = _bids(conn, ref)
        assert len(rows) == count and all(b["report_url"] == EXECUTIVE for b in rows)
        assert all(b["price_header"] == "Per ton" and b["hst_basis"] is None for b in rows)
        awards.extend(_awards(conn, ref))
    assert "Armour stone" not in {b["lot"] for b in _bids(conn, "ED87-03")}
    assert [b["bid_price"] for b in rows if b["lot"] == "Rip rap, trailers"] == [
        "$15.25", "$13.45", "$14.52", "$14.00",
    ]
    assert [a["award_amount_numeric"] for a in awards] == [180047, 37700, 73975]
    assert all(a["award_date"] == "1987-05-08" and a["report_url"] == AUTHORITY for a in awards)
    assert "ED87-06" in awards[0]["lot"] and "ED87-03" not in awards[0]["lot"]
    assert "ED87-03" in awards[1]["lot"] and "ED87-06" not in awards[1]["lot"]


def test_1987_mapping_has_four_packages_but_three_in_the_award(conn, books):
    review.import_year(conn, books, year=1987)
    rows = _bids(conn, "87-001")
    assert Counter(b["lot"] for b in rows) == {f"Work package {key}": 4 for key in "ABCD"}
    assert [b["bid_price_numeric"] for b in rows if b["bidder_name_raw"] == "Northway Map Technologies Ltd."] == [
        4220, 28675, 36875, 25350,
    ]
    award, = _awards(conn, "87-001")
    assert award["supplier_name_raw"] == "Northway Map Technology Ltd."
    assert award["award_amount_numeric"] == 69770 and award["lot"] == "Work packages A + B + C"
    assert award["award_date"] == "1987-04-24"


def test_1987_special_meeting_vehicle_purchases_keep_distinct_licence_terms(conn, books):
    review.import_year(conn, books, year=1987)
    for ref in ("FOD87-10", "FOD87-12"):
        rows = _bids(conn, ref)
        assert len(rows) == 3 and all(b["report_url"] == EXECUTIVE for b in rows)
        assert _call(conn, ref)["closing_date"] is None
        assert _awards(conn, ref)[0]["award_date"] == "1987-05-08"
    car, = _awards(conn, "FOD87-10")
    truck, = _awards(conn, "FOD87-12")
    assert car["award_amount_numeric"] == 34037.56 and "Including licence" in car["lot"]
    assert truck["award_amount_numeric"] == 8869.23 and "Plus licence" in truck["lot"]


def test_1987_equipment_schedule_prices_nine_replies_not_invitees(conn, books):
    review.import_year(conn, books, year=1987)
    ref = EXECUTIVE + "#page=8"
    rows = _bids(conn, ref)
    assert Counter(b["bidder_name_raw"] for b in rows) == {
        "AURALD ENTERPRISES LIMITED": 24, "JOHN BARRETT GENERAL CONTRACTORS LTD.": 7, "KAY EQUIPMENT": 14,
        "VIC PRIESTLY CONTRACTING LTD.": 10, "MARK O'CONNOR DISPOSAL DEMOLITION LTD.": 20,
        "DON RISK EQUIPMENT LIMITED": 7, "SALVADOR EXCAVATING CONTRACTORS LIMITED": 12,
        "SARTOR & SUSIN LTD.": 14, "YORK EXCAVATING & GRADING CO. LIMITED": 23,
    }
    assert all(b["lot"] and b["report_url"] == EXECUTIVE for b in rows)
    assert Counter(b["price_header"] for b in rows) == {
        "Hourly rate": 122, "Per hour": 1, "Per day": 2, "Float moves": 5, "Each": 1,
    }
    assert [b["bid_price"] for b in rows if b["bid_price_numeric"] is None] == [
        "350.00 Per Day", "450.00 Per Day", "42.00 Per Hour", "300.00 ea.",
    ]
    assert rows[-1]["bid_price_numeric"] == 46
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "Sartor & Susin Limited"
    assert award["award_date"] == "1987-02-27" and award["award_amount"] is None


def test_1987_walkway_award_and_three_reported_vehicle_acquisitions(conn, books):
    review.import_year(conn, books, year=1987)
    paving = _bids(conn, "ED87-07")
    assert len(paving) == 5 and paving[2]["bidder_name_raw"] == "Dorline Construction"
    walkway, = _awards(conn, "ED87-07")
    assert walkway["award_date"] == "1987-05-15" and walkway["award_amount_numeric"] == 39704
    for num, offered, amount in ((11, 2, 12602.81), (14, 3, 15489.76), (18, 1, 19507.19)):
        ref = f"FOD87-{num}"
        assert len(_bids(conn, ref)) == offered
        prior, = _awards(conn, ref)
        assert prior["award_date"] is None and prior["award_amount_numeric"] == amount
    assert len(_bids(conn, "FOD87-13")) == 3
    suburban, = _awards(conn, "FOD87-13")
    assert suburban["supplier_name_raw"] == "Kerr Cadillac Pontiac Buick"
    assert suburban["award_date"] == "1987-07-31" and suburban["award_amount"] is None


def test_1987_syrup_partial_quote_and_mower_and_boat_options(conn, books):
    review.import_year(conn, books, year=1987)
    syrup = _bids(conn, "FOD87-22")
    assert len(syrup) == 3 and syrup[-1]["lot"] == "Four drums only"
    assert syrup[-1]["bid_price_numeric"] == 3923.2
    order, = _awards(conn, "FOD87-22")
    assert order["award_amount_numeric"] == 23672.5 and "$2.785/lb." in order["lot"]
    mowers = _bids(conn, "FOD87-24")
    assert len(mowers) == 5 and [b["lot"] for b in mowers[1:3]] == ["a, Ransome Bobcat", "b, Cushman Frontline"]
    assert _awards(conn, "FOD87-24")[0]["award_amount_numeric"] == 37717.5
    boats = _bids(conn, "FOD87-29")
    assert len(boats) == 5 and {b["bidder_name_raw"] for b in boats} == {"Kriland Marine Sales"}
    assert sum("prior sale" in b["lot"] for b in boats) == 4
    assert all(b["status"] == "not_stated" for b in boats)
    award, = _awards(conn, "FOD87-29")
    assert "19-foot" in award["lot"] and award["award_amount_numeric"] == 20506.55
    assert award["award_date"] == "1987-06-26"


def test_1987_bellamy_materials_and_joint_trailer_order(conn, books):
    review.import_year(conn, books, year=1987)
    rows = _bids(conn, "ED87-10")
    assert Counter(b["lot"] for b in rows) == {
        "Armour stone": 5, "Rip rap, tractor/trailer": 4, "Rip rap, tandem": 1,
        "Limestone, tractor/trailer": 5, "Limestone, tandem": 4,
    }
    assert all(b["price_header"] == "Per ton" for b in rows)
    awards = _awards(conn, "ED87-10")
    assert len(awards) == 5 and all(a["award_date"] == "1987-09-11" for a in awards)
    assert Counter(a["award_amount"] for a in awards) == {None: 2, "$45,000": 1, "$20,500": 1, "$5,250": 1}
    joint, = [a for a in awards if a["award_amount_numeric"] == 45000]
    assert joint["supplier_name_raw"] == "Steetley Aggregates and Wiles Transport"
    assert "equal" in joint["lot"] and "quality" in joint["lot"]


def test_1987_report_ten_uses_authority_reductions_and_executive_quotes(conn, books):
    review.import_year(conn, books, year=1987)
    paving = _bids(conn, "ED87-12")
    assert all(b["report_url"] == AUTHORITY for b in paving)
    assert [b["bid_price"] for b in paving] == [
        "$147,472.00", "$158,990.00", "$184,855.00", "$2,000.00", "$1,990.00", "NIL",
    ]
    assert paving[-1]["bid_price_numeric"] is None and "Reduction" in paving[-1]["price_header"]
    rotary, = _awards(conn, "ED87-12")
    assert rotary["award_amount_numeric"] == 145472 and rotary["report_url"] == AUTHORITY
    barriers, = _awards(conn, "ED87-11")
    assert barriers["award_amount_numeric"] == 33700 and barriers["report_url"] == EXECUTIVE
    gravel = _bids(conn, "ED87-13")
    assert len(gravel) == 13 and gravel[-1]["bid_price"] == "12.00 per ton"
    assert "placement" in gravel[-1]["lot"] and gravel[-1]["bid_price_numeric"] is None
    sunny, = _awards(conn, "ED87-13")
    assert sunny["award_amount"] == "$8.60 per ton" and sunny["award_amount_numeric"] is None
    assert {a["award_date"] for a in (rotary, barriers, sunny)} == {"1987-09-11"}


def test_1987_sand_and_gravel_keep_unit_prices_out_of_totals(conn, books):
    review.import_year(conn, books, year=1987)
    rows = _bids(conn, "ED87-14")
    assert len(rows) == 20 and len({b["lot"] for b in rows}) == 4
    awards = _awards(conn, "ED87-14")
    assert [a["award_amount"] for a in awards] == ["$8.75/ton", "$8.05/ton", "$5.15/ton"]
    assert all(a["award_date"] == "1987-10-09" and a["award_amount_numeric"] is None for a in awards)
    assert Counter(b["lot"] for b in _bids(conn, "ED87-18")) == {"Sand fill": 7, "Granular A gravel": 7}
    sand, = _awards(conn, "ED87-18")
    assert sand["award_amount_numeric"] is None and sand["award_date"] == "1987-10-30"
    assert "$6.15 per ton" in sand["award_amount"] and "$10.25 per ton" in sand["award_amount"]


def test_1987_tractor_options_and_incomplete_dump_truck_bid(conn, books):
    review.import_year(conn, books, year=1987)
    tractors = _bids(conn, "FOD87-36")
    assert len(tractors) == 8 and tractors[5]["bid_price"] == "47,919,48"
    assert tractors[5]["bid_price_numeric"] is None
    assert [b["lot"] for b in tractors[-2:]] == ["#4610", "#5610"]
    tractor, = _awards(conn, "FOD87-36")
    assert tractor["award_amount"] is None and tractor["supplier_name_raw"] == "Merv. Sharpe Equipment Limited"
    trucks = _bids(conn, "FOD87-37")
    assert Counter(b["lot"] for b in trucks) == {"Without trade": 2, "With trade": 4}
    assert [b["bid_price"] for b in trucks if b["status"] == "non_compliant"] == ["21,725.03"]
    truck, = _awards(conn, "FOD87-37")
    assert truck["award_amount_numeric"] == 23762.21 and truck["award_date"] == "1987-11-20"
    assert "trade" in truck["lot"]


def test_1987_gull_control_and_economic_analysis_skip_declines(conn, books):
    review.import_year(conn, books, year=1987)
    gull = EXECUTIVE + "#page=26"
    assert [b["bid_price_numeric"] for b in _bids(conn, gull)] == [21900, 23100, 29750]
    award, = _awards(conn, gull)
    assert award["award_amount_numeric"] == 21900 and award["award_date"] == "1987-03-13"
    study = EXECUTIVE + "#page=116"
    assert [b["bid_price_numeric"] for b in _bids(conn, study)] == [17000, 16000, 64000]
    award, = _awards(conn, study)
    assert award["supplier_name_raw"] == "Laventhol & Horwath"
    assert award["award_amount_numeric"] == 17000 and award["award_date"] == "1987-06-12"


def test_1987_benefits_survey_keeps_ranges_and_one_approved_cap(conn, books):
    review.import_year(conn, books, year=1987)
    ref = EXECUTIVE + "#page=117"
    rows = _bids(conn, ref)
    assert [b["bid_price"] for b in rows] == ["$6,000. to $6,500.", "$9,000. to $11,000."]
    assert all(b["bid_price_numeric"] is None and b["result_stage"] == "Proposal submissions" for b in rows)
    award, = _awards(conn, ref)
    assert award["award_amount_numeric"] == 6500


def test_1987_mapping_inspection_fees_separate_from_mapping_and_scuba(conn, books):
    review.import_year(conn, books, year=1987)
    inspection = EXECUTIVE + "#page=131"
    rows = _bids(conn, inspection)
    assert Counter(b["lot"] for b in rows) == {"Total project fee": 3, "Fee per additional map sheet": 3}
    assert [b["bid_price_numeric"] for b in rows] == [6500, 5300, 7125, 1500, 1500, 1800]
    award, = _awards(conn, inspection)
    assert award["supplier_name_raw"] == "M.I.E. Marine Limited" and award["award_amount_numeric"] == 5300
    scuba = EXECUTIVE + "#page=132"
    assert [b["bid_price_numeric"] for b in _bids(conn, scuba)] == [11700, 12305]
    award, = _awards(conn, scuba)
    assert award["supplier_name_raw"] == "Tarandus & Associates Ltd."
    assert award["award_amount_numeric"] == 12955 and award["award_date"] == "1987-06-26"


def test_1987_waterfront_incomplete_and_cold_creek_requirements(conn, books):
    review.import_year(conn, books, year=1987)
    study = EXECUTIVE + "#page=153"
    rows = _bids(conn, study)
    assert len(rows) == 7
    assert [b["bid_price_numeric"] for b in rows if b["status"] == "non_compliant"] == [29552, 16298, 41160]
    assert rows[2]["status"] == "not_stated"
    award, = _awards(conn, study)
    assert award["award_amount_numeric"] == 27284 and award["award_date"] == "1987-07-10"
    noise = EXECUTIVE + "#page=167"
    assert [b["status"] for b in _bids(conn, noise)] == [
        "non_compliant", "non_compliant", "compliant", "non_compliant",
    ]
    award, = _awards(conn, noise)
    assert award["supplier_name_raw"] == "Barman Swallow and Associates"
    assert award["award_amount_numeric"] == 22527 and award["award_date"] == "1987-07-31"


def test_1987_coatsworth_cut_rates_and_two_beach_contracts(conn, books):
    review.import_year(conn, books, year=1987)
    dredge = EXECUTIVE + "#page=179"
    rows = _bids(conn, dredge)
    assert [b["bid_price"] for b in rows] == [
        "$3,600", "$145/hr.", "$50/hr.", "$3,600", "$125/hr.", "$60/hr.",
    ]
    award, = _awards(conn, dredge)
    assert award["supplier_name_raw"] == "Kay Equipment Ltd." and award["award_date"] == "1987-08-21"
    assert award["award_amount_numeric"] is None and "$3,600.00" in award["award_amount"]
    beach = EXECUTIVE + "#page=180"
    assert [b["bid_price"] for b in _bids(conn, beach)] == ["$5.75/ton", "$6.15/ton", "$6.40/ton", "$7.50/ton"]
    sand, = _awards(conn, beach)
    later, = _awards(conn, "ED87-18")
    assert sand["award_amount"] == "$5.75/ton" and sand["award_date"] < later["award_date"]


def test_1987_guildwood_inventories_and_lower_don(conn, books):
    review.import_year(conn, books, year=1987)
    guildwood = EXECUTIVE + "#page=230&search=Guildwood"
    inventories = EXECUTIVE + "#page=230&search=Inventories"
    lower_don = EXECUTIVE + "#page=231"
    for ref, expected, approved in (
        (guildwood, [31700, 36400, 45100], 31700),
        (inventories, [3883, 4500], 3883),
        (lower_don, [53600, 68500, 97600], 53600),
    ):
        assert [b["bid_price_numeric"] for b in _bids(conn, ref)] == expected
        award, = _awards(conn, ref)
        assert award["award_amount_numeric"] == approved and award["award_date"] == "1987-09-11"


def test_1987_two_slope_studies_choose_different_proposals(conn, books):
    review.import_year(conn, books, year=1987)
    first, second = (EXECUTIVE + f"#page={p}" for p in (253, 254))
    one, two = (_bids(conn, ref) for ref in (first, second))
    assert [b["bidder_name_raw"] for b in one] == [b["bidder_name_raw"] for b in two]
    assert [b["bid_price_numeric"] for b in one] == [38400, 40520, 47150]
    assert [b["bid_price_numeric"] for b in two] == [25800, 25895, 53540]
    fishleigh, = _awards(conn, first)
    marine, = _awards(conn, second)
    assert fishleigh["supplier_name_raw"] == "Terraprobe Limited" and fishleigh["award_amount_numeric"] == 40520
    assert marine["supplier_name_raw"] == "Geocon Limited" and marine["award_amount_numeric"] == 25800
    assert fishleigh["award_date"] == marine["award_date"] == "1987-10-09"


def test_1987_copier_purchase_and_lease_alternatives(conn, books):
    review.import_year(conn, books, year=1987)
    ref = EXECUTIVE + "#page=367"
    rows = _bids(conn, ref)
    assert len(rows) == 9
    assert {b["bidder_name_raw"] for b in rows} == {"Xerox", "Kodak", "Canon"}
    assert [b["bid_price_numeric"] for b in rows if b["bidder_name_raw"] == "Xerox"] == [
        68000, 78111.08, 1895.76,
    ]
    assert [b["bid_price_numeric"] for b in rows if b["bidder_name_raw"] == "Canon"] == [
        61130, 85524.55, 3600,
    ]
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "Xerox Canada Inc."
    assert award["award_amount_numeric"] == 78111.08 and award["award_date"] == "1987-11-20"


def test_1987_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-1987"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 41, "agency_bid": 383, "agency_award": 45}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 383 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 359
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 163
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 2


@pytest.mark.parametrize("doc", ["198200", "198202"])
def test_1987_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_1987.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=1987)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

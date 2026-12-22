"""The 1986 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(202181)
EXECUTIVE = review._url(202224)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_1986.toml"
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


def test_1986_security_quotes_preserve_holidays_and_annual_typo(conn, books):
    review.import_year(conn, books, year=1986)
    rows = _bids(conn, "FOD86-12")
    assert len(rows) == 8 and all(b["result_stage"] == "Tender opening" for b in rows)
    assert rows[0]["bid_price"] == "$7.82 per hour" and rows[0]["bid_price_numeric"] is None
    assert rows[5]["bid_price"] == "$48.000.00" and rows[5]["bid_price_numeric"] is None
    assert rows[-1]["lot"] == "Yearly contract including 9 statutory holidays"
    award, = _awards(conn, "FOD86-12")
    assert award["supplier_name_raw"] == "Barnes Security Services Ltd."
    assert award["award_amount_numeric"] == 47000 and award["award_date"] == "1986-04-04"


def test_1986_bulldozer_rates_are_distinct_from_totals(conn, books):
    review.import_year(conn, books, year=1986)
    rows = _bids(conn, "WF86-02")
    assert Counter(b["lot"] for b in rows) == {"Hourly rate": 9, "Total tender": 9}
    assert [b["bid_price_numeric"] for b in rows[:2]] == [33.90, 36.25]
    assert rows[9]["bidder_name_raw"] == "R. C. Contracting Inc." and rows[9]["bid_price_numeric"] == 50850
    assert rows[-1]["bid_price_numeric"] == 107280
    award, = _awards(conn, "WF86-02")
    assert award["award_amount_numeric"] == 50850 and "$33.90" in award["lot"]
    assert award["award_date"] == "1986-04-04" and award["report_url"] == EXECUTIVE


def test_1986_tractor_awards_and_staff_referrals(conn, books):
    review.import_year(conn, books, year=1986)
    rows = _bids(conn, "FOD86-09")
    assert len(rows) == 7 and rows[0]["bidder_name_raw"] == "Edwards Equipment"
    assert rows[-1]["bid_price_numeric"] == 54249 and all(b["hst_basis"] is None for b in rows)
    award, = _awards(conn, "FOD86-09")
    assert award["supplier_name_raw"] == "Donald A. Edwards Sales Ltd."
    assert award["award_amount_numeric"] == 43816.50
    assert [b["bid_price_numeric"] for b in _bids(conn, "FOD86-16")] == [29639, 30548.50]
    mower, = _awards(conn, "FOD86-16")
    assert mower["award_amount_numeric"] == 29639 and mower["award_date"] == "1986-04-04"
    for ref in ("FOD86-14", "FOD86-15"):
        assert _call(conn, ref) is not None
        assert _bids(conn, ref) == _awards(conn, ref) == []


def test_1986_concept_plan_participants_without_prices(conn, books):
    review.import_year(conn, books, year=1986)
    ref = EXECUTIVE + "#page=160"
    rows = _bids(conn, ref)
    assert [b["bidder_name_raw"] for b in rows] == [
        "E.D.A. Collaborative", "M.M. Dillon", "Hough, Stansbury & Associates Ltd.", "Henry Gotfryd Limited",
    ]
    assert all(b["bid_price"] is None and b["status"] == "compliant" for b in rows)
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "E.D.A. Collaborative Inc." and award["award_amount_numeric"] == 25000


def test_1986_quality_and_delivery_requirements(conn, books):
    review.import_year(conn, books, year=1986)
    paper = _bids(conn, "FOD86-02")
    assert len(paper) == 5 and paper[0]["bid_price_numeric"] == 17634
    assert all(b["hst_basis"] is None and "Provincial Sales Tax" in b["price_header"] for b in paper)
    award, = _awards(conn, "FOD86-02")
    assert award["supplier_name_raw"] == "The Fenton Company" and award["award_amount_numeric"] == 18640
    mowers = _bids(conn, "FOD86-08")
    assert len(mowers) == 6
    assert [b["lot"] for b in mowers if b["bidder_name_raw"] == "Don Vallance Equipment"] == ["Bush Hog", "Mott"]
    award, = _awards(conn, "FOD86-08")
    assert award["supplier_name_raw"] == "Markham Ford Equipment Sales Limited"
    assert award["award_amount_numeric"] == 13141.74 and award["award_date"] == "1986-04-04"


def test_1986_truck_rentals_and_compact_lease(conn, books):
    review.import_year(conn, books, year=1986)
    rows = _bids(conn, "RM86-08")
    assert [b["bid_price"] for b in rows] == [
        "$492.20/month", "$636.65/month", "$529.65/month", "$577.80/month", "$1,417.75/month", "$845.30/month",
    ]
    award, = _awards(conn, "RM86-08")
    assert award["award_amount"] is None and award["award_date"] == "1986-04-18"
    lease = EXECUTIVE + "#page=242"
    rows = _bids(conn, lease)
    assert len(rows) == 6 and rows[0]["bid_price"] == "$299 + Lic."
    assert rows[-1]["lot"] == "Nissan King Cab, with maintenance"
    award, = _awards(conn, lease)
    assert award["award_amount"] == "$296.25/month" and award["award_date"] == "1986-05-30"


def test_1986_waterfront_award_excludes_program_budget(conn, books):
    review.import_year(conn, books, year=1986)
    ref = EXECUTIVE + "#page=243"
    assert [b["bid_price_numeric"] for b in _bids(conn, ref)] == [24684, 28294, 30787, 33863, 37552, 49669]
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "Enviroclean" and award["award_amount_numeric"] == 24684
    assert "subject to" in award["lot"] and award["award_date"] == "1986-05-30"


def test_1986_headland_and_south_marine_use_authority_dates(conn, books):
    review.import_year(conn, books, year=1986)
    headland = _bids(conn, "ED86-09")
    assert [b["bid_price_numeric"] for b in headland] == [288254, 298056, 323113, 437933, 742750.22, 956300]
    assert headland[0]["bidder_name_raw"] == "Canadian Dredge and Dock Inc."
    stone = _bids(conn, "ED86-11")
    assert Counter(b["lot"] for b in stone) == {
        "A, armour stone": 4, "B, rip rap by trailer": 3, "B, rip rap by tandem": 1,
    }
    assert stone[-1]["bid_price"] == "15.98/t" and stone[-1]["bid_price_numeric"] is None
    assert all(b["report_url"] == EXECUTIVE for b in headland + stone)
    first, = _awards(conn, "ED86-09")
    second, = _awards(conn, "ED86-11")
    assert first["report_url"] == second["report_url"] == AUTHORITY
    assert first["award_amount_numeric"] == 288254 and first["award_date"] == "1986-06-13"
    assert second["award_amount_numeric"] == 118725 and second["award_date"] == "1986-07-25"


def test_1986_bellamy_distinguishes_alternate_supplier(conn, books):
    review.import_year(conn, books, year=1986)
    rows = _bids(conn, "ED86-06")
    assert len(rows) == 10 and rows[0]["bid_price"] == "$13.80/Imperial ton"
    assert [b["bid_price_numeric"] for b in rows if b["price_header"] == "Total cost"] == [
        45622.80, 47110.50, 41340, 37950, 39900,
    ]
    award, = _awards(conn, "ED86-06")
    assert award["supplier_name_raw"] == "Nelson Aggregate Company" and award["award_amount_numeric"] == 39900
    assert "Armbro" in award["lot"] and award["award_date"] == "1986-05-30"


def test_1986_mapping_tender_and_inspection(conn, books):
    review.import_year(conn, books, year=1986)
    rows = _bids(conn, "86-001")
    assert Counter(b["lot"] for b in rows) == {f"Work package {key}": 6 for key in "ABC"}
    assert [b["bid_price_numeric"] for b in rows if b["bidder_name_raw"] == "Northway Map Technol. Ltd."] == [
        58473.10, 66004.55, 72587.90,
    ]
    award, = _awards(conn, "86-001")
    assert award["lot"] == "Work package A" and award["award_amount_numeric"] == 58473.10
    inspection = EXECUTIVE + "#page=302"
    assert [b["bid_price_numeric"] for b in _bids(conn, inspection)] == [10000, 10528, 10825]
    award, = _awards(conn, inspection)
    assert award["supplier_name_raw"] == "Paragon Engineering Ltd." and award["award_date"] == "1986-07-18"


def test_1986_kingsbury_studies_and_ajax_walkways(conn, books):
    review.import_year(conn, books, year=1986)
    for page, amounts, name in (
        (256, [2950, 4000, 4700], "Gartner Lee Assoc. Ltd."),
        (257, [5310, 12250, 15000], "Keith Philpott Consulting Limited"),
    ):
        ref = EXECUTIVE + f"#page={page}"
        assert [b["bid_price_numeric"] for b in _bids(conn, ref)] == amounts
        award, = _awards(conn, ref)
        assert award["supplier_name_raw"] == name and award["award_date"] == "1986-06-20"
    assert [b["bid_price_numeric"] for b in _bids(conn, "ED86-08")] == [37952.20, 46286]
    award, = _awards(conn, "ED86-08")
    assert award["award_amount_numeric"] == 37952.20 and award["award_date"] == "1986-06-20"


def test_1986_bluffers_stone_split_by_material(conn, books):
    review.import_year(conn, books, year=1986)
    ref = EXECUTIVE + "#page=258"
    rows = _bids(conn, ref)
    assert Counter(b["lot"] for b in rows) == {
        "Gabion stone, tandem": 5, "Gabion stone, trailer": 5,
        "50mm clear stone, tandem": 6, "50mm clear stone, trailer": 7,
    }
    assert all(b["bid_price_numeric"] is None for b in rows)
    clear, gabion = _awards(conn, ref)
    assert clear["supplier_name_raw"] == "Wiles Transport Company Limited" and clear["award_amount_numeric"] == 21525
    assert gabion["supplier_name_raw"] == "Dufferin Aggregates" and gabion["award_amount_numeric"] == 57304
    assert gabion["award_date"] == clear["award_date"] == "1986-06-20"


def test_1986_filing_quotations_and_office_furnishings(conn, books):
    review.import_year(conn, books, year=1986)
    filing = EXECUTIVE + "#page=259"
    rows = _bids(conn, filing)
    assert len(rows) == 8 and all("federal sales tax" in b["price_header"] for b in rows)
    assert [b["bid_price_numeric"] for b in rows if b["bidder_name_raw"].startswith("POI")] == [25811, 22535.84]
    award, = _awards(conn, filing)
    assert award["award_amount_numeric"] == 22535.84 and award["award_date"] == "1986-06-20"
    furnishings = EXECUTIVE + "#page=308"
    rows = _bids(conn, furnishings)
    assert Counter(b["lot"] for b in rows) == {"Phase I, 1986": 5, "Total project estimate": 4}
    assert [b["bid_price_numeric"] for b in rows if b["bidder_name_raw"] == "POI"] == [56386.89, 217562.40]
    assert [b["bid_price_numeric"] for b in rows if b["bidder_name_raw"] == "HERMAN MILLER"] == [37138.10]
    award, = _awards(conn, furnishings)
    assert award["supplier_name_raw"] == "POI Business Interiors Design Consultants"
    assert award["award_amount"] is None and "Phase I" in award["lot"] and award["award_date"] == "1986-07-18"


def test_1986_ski_equipment_pairs_and_totals(conn, books):
    review.import_year(conn, books, year=1986)
    rows = _bids(conn, "FOD86-27")
    assert [b["bid_price_numeric"] for b in rows] == [24, 27.30, 24, 28.35, 15.40, 15.66, 38474, 43372.35]
    assert all(b["price_header"] == "Price per pair" for b in rows[:6])
    award, = _awards(conn, "FOD86-27")
    assert award["supplier_name_raw"] == "Karhu Titan Ltd." and award["award_amount_numeric"] == 38474


def test_1986_water_resource_equipment_operated_rates(conn, books):
    review.import_year(conn, books, year=1986)
    ref = EXECUTIVE + "#page=10"
    rows = _bids(conn, ref)
    assert len({b["bidder_name_raw"] for b in rows}) == 11
    assert Counter(b["price_header"] for b in rows) == {
        "Hourly rate": 120, "Weekly": 16, "Monthly": 17, "Hourly rate plus operator": 4,
        "Float move": 3, "Flat rate": 1, "Minimum": 1, "Per container": 1,
    }
    assert [b["bid_price"] for b in rows[:3]] == ["189.00", "66.69", "132.30"]
    assert [b["bid_price_numeric"] for b in rows if b["lot"] == "Koehring 866 backhoe"] == [160]
    assert [b["bid_price_numeric"] for b in rows if b["price_header"] == "Float move"] == [200, 135, 105]
    assert [b["bid_price_numeric"] for b in rows if b["lot"].startswith("7 ton Tandem Trailer")] == [300]
    assert rows[-1]["bid_price"] == "$50.00 hr. plus operator $18.00" and rows[-1]["bid_price_numeric"] is None
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "Sartor & Susin Limited"
    assert award["award_amount"] is None and award["award_date"] == "1986-03-07"


def test_1986_gull_control_submissions_only(conn, books):
    review.import_year(conn, books, year=1986)
    ref = EXECUTIVE + "#page=11"
    assert [b["bid_price_numeric"] for b in _bids(conn, ref)] == [26200, 26961, 27000]
    award, = _awards(conn, ref)
    assert award["award_amount_numeric"] == 26200 and award["award_date"] == "1986-03-07"


def test_1986_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-1986"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 26, "agency_bid": 335, "agency_award": 25}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 335 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 279
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 111
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 2


@pytest.mark.parametrize("doc", ["202181", "202224"])
def test_1986_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_1986.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=1986)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

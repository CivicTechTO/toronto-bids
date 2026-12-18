"""The 2007 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(276530)
EXECUTIVE = review._url(276645)
OPENING = review._url(283391)
NEXT_AUTHORITY = review._url(326015)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_2007.toml"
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


def test_2007_paving_used_per_metre_prices_on_different_areas(conn, books):
    review.import_year(conn, books, year=2007)
    ref = f"{EXECUTIVE}#page=299"
    bids = _bids(conn, ref)
    assert Counter(b["lot"] for b in bids) == {"Albion Hills": 14, "Indian Line": 14}
    assert all(b["price_header"] == "Price per square metre" and b["hst_basis"] is None for b in bids)
    fermar = [b for b in bids if b["bidder_name_raw"] == "Fermar Paving Ltd."]
    assert [b["bid_price"] for b in fermar] == ["$9.05", "$9.45"]
    assert all(b["status"] == "non_compliant" for b in fermar)
    assert all(b["status"] == "not_stated" for b in bids if b["bidder_name_raw"] == "Pave-AL Limited")
    awarded = _awards(conn, ref)
    assert [(a["lot"], a["award_amount"]) for a in awarded] == [
        ("Albion Hills", "$64,270.80"), ("Indian Line", "$28,002.80"),
    ]
    assert all(a["award_date"] == "2007-05-04" for a in awarded)


def test_2007_highland_creek_public_ad_and_evaluated_totals(conn, books):
    review.import_year(conn, books, year=2007)
    assert _call(conn, "RSD07-06")["posted_date"] == "2007-04-27"
    bidders = _bids(conn, "RSD07-06")
    assert len(bidders) == 5 and bidders[1]["bid_price"] == "$356,065"
    assert bidders[1]["bidder_name_raw"] == "P.D. Brookes Haulage & Construction Ltd."
    assert all(b["report_url"] == EXECUTIVE for b in bidders)
    award, = _awards(conn, "RSD07-06")
    assert (award["award_amount"], award["award_date"], award["report_url"]) == (
        "$340,000", "2007-06-22", AUTHORITY,
    )


def test_2007_mimico_prices_do_not_imply_other_awards(conn, books):
    review.import_year(conn, books, year=2007)
    assert [b["bid_price"] for b in _bids(conn, "RSD07-07")] == ["$28.93", "$34.84", "$18.82"]
    assert [b["bid_price"] for b in _bids(conn, "RSD07-10")] == ["$28.79", "$31.12", "$26.68", "$33.94"]
    assert not _awards(conn, "RSD07-07") and not _awards(conn, "RSD07-10")
    stone = _bids(conn, "RSD07-09")
    assert all(b["report_url"] == OPENING for b in stone)
    assert (stone[1]["bid_price"], stone[1]["status"]) == ("$51.92", "not_stated")
    award, = _awards(conn, "RSD07-09")
    assert (award["lot"], award["award_amount"]) == ("Per tonne", "$45.94")
    assert award["report_url"] == AUTHORITY


def test_2007_equipment_rates_and_unpriced_extension(conn, books):
    review.import_year(conn, books, year=2007)
    bids = _bids(conn, "RSD07-11")
    assert len(bids) == 49 and len({b["lot"] for b in bids}) == 15
    assert sorted(Counter(b["bidder_name_raw"] for b in bids).values()) == [2, 5, 6, 9, 12, 15]
    assert all(b["result_stage"] == "Tender opening" for b in bids)
    arm, = [b for b in bids if "long arm" in b["lot"]]
    assert (arm["bidder_name_raw"], arm["bid_price"]) == ("Sartor & Susin Ltd.", "$131.25")
    original, extra = _awards(conn, "RSD07-11")
    assert original["award_amount"] is extra["award_amount"] is None
    assert (original["supplier_name_raw"], original["award_date"], original["report_url"]) == (
        "Sartor & Susin Limited", "2007-07-27", AUTHORITY,
    )
    assert (extra["supplier_name_raw"], extra["award_date"], extra["report_url"]) == (
        "Sartor & Susin Ltd.", "2008-06-27", NEXT_AUTHORITY,
    )


def test_2007_benefits_keep_two_unpriced_awards_and_the_accident_rates(conn, books):
    review.import_year(conn, books, year=2007)
    ref = f"{AUTHORITY}#page=67"
    bids = _bids(conn, ref)
    assert len(bids) == 13
    assert all(b["report_url"] == review._url(276594) for b in bids)
    assert not {"Empire Life", "Equitable", "RBC Insurance"} & {b["bidder_name_raw"] for b in bids}
    health = [b for b in bids if b["lot"] == "Health benefits"]
    assert len(health) == 10 and all(b["bid_price"] is None for b in health)
    accident = [b for b in bids if b["lot"] == "Accidental death and dismemberment"]
    assert [b["bid_price_numeric"] for b in accident] == [0.019, 0.018, 0.018]
    assert all(b["price_header"] == "Rate per $1,000 of benefit" for b in accident)
    awards = _awards(conn, ref)
    assert [(a["lot"], a["supplier_name_raw"]) for a in awards] == [
        ("Accidental death and dismemberment", "A/G/American Home"),
        ("Health benefits", "Sun Life Financial"),
    ]
    assert all(a["award_amount"] is None and a["award_date"] == "2007-03-30" for a in awards)


def test_2007_roof_and_dredging_use_complete_prices(conn, books):
    review.import_year(conn, books, year=2007)
    roof = f"{EXECUTIVE}#page=540"
    bids = _bids(conn, roof)
    assert len(bids) == 6 and bids[-1]["bid_price"] == "$348,500"
    assert _awards(conn, roof)[0]["award_amount"] == "$293,300"
    assert [b["bid_price"] for b in _bids(conn, "RSD07-22")] == [
        "$222,950", "$281,225", "$343,500", "$599,535",
    ]
    assert _awards(conn, "RSD07-22")[0]["award_date"] == "2007-08-10"
    assert len(_bids(conn, "RSD07-24")) == 4
    stone, = _awards(conn, "RSD07-24")
    assert (stone["lot"], stone["award_amount"]) == ("Per tonne", "$45.76")


def test_2007_aquatic_playground_and_reduced_bridge_scope(conn, books):
    review.import_year(conn, books, year=2007)
    playground = f"{AUTHORITY}#page=330"
    assert _call(conn, playground)["closing_date"] == "2007-09-06"
    assert len(_bids(conn, playground)) == 5
    assert _bids(conn, playground)[1]["bid_price"] == "$1,409,933.07"
    assert _awards(conn, playground)[0]["award_amount"] == "$1,100,000"
    bids = _bids(conn, "RSD07-39")
    assert len(bids) == 5 and bids[0]["bid_price"] == "$482,275.00"
    assert _call(conn, "RSD07-39")["posted_date"] == "2007-10-22"
    assert _awards(conn, "RSD07-39")[0]["award_amount"] == "$411,108.50"


def test_2007_sherwood_and_food_reach_next_authority_book(conn, books):
    review.import_year(conn, books, year=2007)
    trail = f"{NEXT_AUTHORITY}#page=24"
    assert _call(conn, trail)["closing_date"] == "2008-01-10"
    bids = _bids(conn, trail)
    assert len(bids) == 2 and bids[1]["bid_price"] == "$313,940.00"
    assert bids[1]["bidder_name_raw"] == "R+M Construction Ltd."
    food = f"{NEXT_AUTHORITY}#page=25"
    bidder, = _bids(conn, food)
    assert bidder["bid_price"] is None
    for ref, name in [(trail, "R&M CONSTRUCTION Ltd."), (food, "Sysco Food Services")]:
        award, = _awards(conn, ref)
        assert (award["award_date"], award["supplier_name_raw"]) == ("2008-02-29", name)
        assert award["report_url"] == NEXT_AUTHORITY


def test_2007_stream_gauges_electrical_and_pickups(conn, books):
    review.import_year(conn, books, year=2007)
    gauges = f"{EXECUTIVE}#page=108"
    assert [b["bid_price"] for b in _bids(conn, gauges)] == ["$113,110", "$58,716"]
    assert _awards(conn, gauges)[0]["award_amount"] == "$125,400"
    electric = f"{EXECUTIVE}#page=795"
    assert [b["bid_price"] for b in _bids(conn, electric)] == ["163,900.00", "168,600.00"]
    assert _awards(conn, electric)[0]["award_date"] == "2007-10-12"
    trucks = _bids(conn, "FM2007-08")
    assert len(trucks) == 5
    assert trucks[0]["bidder_name_raw"] == "Brimell Toyota"
    pickup, = _awards(conn, "FM2007-08")
    assert (pickup["supplier_name_raw"], pickup["award_date"]) == ("Brimell Motors Ltd.", "2008-01-18")


@pytest.mark.parametrize(
    ("page", "count", "day", "amount"),
    [
        (112, 3, "2007-02-02", "$16,500.00"),
        (227, 2, "2007-03-28", "$81,603.42"),
        (664, 3, "2007-08-03", "$48,542.31"),
        (667, 3, "2007-08-30", "$17,963"),
        (800, 2, "2007-10-02", "$11,915.00"),
    ],
)
def test_2007_staff_approval_dates_and_original_amounts(conn, books, page, count, day, amount):
    review.import_year(conn, books, year=2007)
    ref = f"{EXECUTIVE}#page={page}"
    assert len(_bids(conn, ref)) == count
    award, = _awards(conn, ref)
    assert (award["award_date"], award["award_amount"]) == (day, amount)


def test_2007_drilling_estimate_was_disqualified(conn, books):
    review.import_year(conn, books, year=2007)
    first, second = _bids(conn, f"{EXECUTIVE}#page=800")
    assert first["price_header"] == "Approximate quotation (plus applicable taxes)"
    assert (second["bid_price"], second["status"]) == ("$8,600.00", "disqualified")


def test_2007_albion_design_base_fee_has_its_own_proposal_and_approval(conn, books):
    review.import_year(conn, books, year=2007)
    ref = f"{EXECUTIVE}#page=1130"
    bid, = _bids(conn, ref)
    award, = _awards(conn, ref)
    assert (bid["bidder_name_raw"], bid["bid_price"]) == ("Montgomery Sisam Architects Ltd.", "$215,193")
    assert bid["lot"] == award["lot"] == "Detailed redesign, base fee"
    assert (award["award_amount"], award["award_date"]) == ("$215,193", "2008-02-29")
    assert (bid["report_url"], award["report_url"]) == (EXECUTIVE, NEXT_AUTHORITY)
    assert "Albion Hills" in _call(conn, ref)["title"]


def test_2007_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-2007"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 23, "agency_bid": 156, "agency_award": 24}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 156 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 145
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 99
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 5


@pytest.mark.parametrize("doc", ["283391", "276530", "276645", "276594", "326015"])
def test_2007_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_2007.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=2007)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

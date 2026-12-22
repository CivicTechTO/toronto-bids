"""The 2008 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(326015)
EXECUTIVE = review._url(326019)
OPENING = review._url(326025)
NEXT_AUTHORITY = review._url(400092)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_2008.toml"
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


def test_2008_tommy_thompson_design_and_following_year_change(conn, books):
    review.import_year(conn, books, year=2008)
    ref = f"{EXECUTIVE}#page=252"
    bids = _bids(conn, ref)
    assert [b["bid_price"] for b in bids] == ["$138,300", "$148,150", "$156,000", "$165,540"]
    assert bids[2]["bidder_name_raw"] == "Brown and Story Architects"
    assert all(b["hst_basis"] is None and b["report_url"] == EXECUTIVE for b in bids)
    assert _call(conn, ref)["closing_date"] is None
    original, extra = _awards(conn, ref)
    assert (original["award_amount"], original["award_date"], original["report_url"]) == (
        "$148,150", "2008-04-11", EXECUTIVE,
    )
    assert (extra["award_amount"], extra["award_date"], extra["report_url"]) == (
        "$77,627.87", "2009-11-27", NEXT_AUTHORITY,
    )
    assert original["supplier_name_raw"] == "Montgomery Sisam"
    assert extra["supplier_name_raw"] == "Montgomery Sisam Architects"


def test_2008_roof_options_keep_missing_cells_and_second_call_distinct(conn, books):
    review.import_year(conn, books, year=2008)
    options = _bids(conn, "RSD08-04")
    assert Counter(b["lot"] for b in options) == {"Option A": 7, "Option A1": 9, "Option B": 6}
    assert all(b["report_url"] == OPENING for b in options)
    assert len({b["bidder_name_raw"] for b in options}) == 9
    assert not _awards(conn, "RSD08-04")
    bids = _bids(conn, "RSD08-14")
    assert Counter(b["report_url"] for b in bids) == {EXECUTIVE: 7, OPENING: 1}
    assert sum(b["bidder_name_raw"] == "All-Bond Roofing" for b in bids) == 1
    assert bids[-1]["bidder_name_raw"] == "Bothwell-Accuarte"
    assert bids[-1]["result_stage"] == "Tender opening"
    assert bids[-1]["bid_price"] == "$347,600.00"
    assert next(b for b in bids if b["bidder_name_raw"] == "Topline Roofing")["status"] == "not_stated"
    award, = _awards(conn, "RSD08-14")
    assert (award["supplier_name_raw"], award["award_date"]) == ("Flynn Canada Ltd.", "2008-06-27")


def test_2008_mimico_boardwalk_and_trail_are_distinct(conn, books):
    review.import_year(conn, books, year=2008)
    assert len(_bids(conn, "RSD08-08")) == 7
    assert _call(conn, "RSD08-08")["posted_date"] == "2008-03-26"
    boardwalk, = _awards(conn, "RSD08-08")
    assert (boardwalk["award_amount"], boardwalk["award_date"]) == ("$348,955", "2008-05-23")
    assert len(_bids(conn, "RSD08-18")) == 13
    trail, = _awards(conn, "RSD08-18")
    assert trail["award_amount"] == "69,775.00"
    assert trail["award_date"] is None
    assert trail["report_url"] == AUTHORITY


def test_2008_port_union_sizes_and_guildwood_columns_are_separate(conn, books):
    review.import_year(conn, books, year=2008)
    small = _bids(conn, "RSD08-11")
    assert len(small) == 6
    assert small[1]["bid_price"] == "$46.10"
    small_award, = _awards(conn, "RSD08-11")
    assert small_award["award_amount"] == "78,370.00"
    assert small_award["award_date"] is None
    assert len(_bids(conn, "RSD08-12")) == 7
    assert len(_bids(conn, "RSD08-13")) == 6
    for number, amount, source in [
        ("12", "$297,000.00", AUTHORITY), ("13", "$104,994.00", EXECUTIVE)
    ]:
        award, = _awards(conn, f"RSD08-{number}")
        assert (award["award_amount"], award["report_url"]) == (amount, source)
    for number, amount in [("29", "90,000.00"), ("33", "22,500.00"), ("34", "22,500.00")]:
        ref = f"RSD08-{number}"
        assert len(_bids(conn, ref)) == 6
        award, = _awards(conn, ref)
        assert (award["award_amount"], award["supplier_name_raw"]) == (amount, "Stonescape Quarry")
        assert award["award_date"] is None
    assert _bids(conn, "RSD08-34")[1]["bid_price"] == "$24,590"


def test_2008_three_bridge_contracts_and_coatsworth(conn, books):
    review.import_year(conn, books, year=2008)
    for number, amount, date in [
        ("21", "$164,016.00", "2008-07-11"), ("22", "89,862.50", None), ("23", "47,030.00", None)
    ]:
        ref = f"RSD08-{number}"
        bids = _bids(conn, ref)
        assert len(bids) == 5
        assert {b["report_url"] for b in bids} == {EXECUTIVE if number == "21" else OPENING}
        award, = _awards(conn, ref)
        assert (award["award_amount"], award["award_date"]) == (amount, date)
    assert _call(conn, "RSD08-19")["posted_date"] == "2008-06-26"
    assert [b["bid_price"] for b in _bids(conn, "RSD08-19")] == [
        "$165,372.50", "$224,150.00", "$453,250.00",
    ]
    assert _call(conn, "RSD08-24") is None


def test_2008_morningside_disqualifications_do_not_extend_to_port_union(conn, books):
    review.import_year(conn, books, year=2008)
    for number, count, price, firm in [
        ("38", 6, "$110,225.00", "Glenn Windrem Trucking"),
        ("39", 7, "$54,540.00", "Dufferin Aggregates"),
    ]:
        ref = f"RSD08-{number}"
        bids = _bids(conn, ref)
        assert len(bids) == count
        assert (bids[0]["bid_price"], bids[0]["status"]) == (price, "disqualified")
        assert bids[1]["status"] == "compliant"
        assert _awards(conn, ref)[0]["supplier_name_raw"] == firm
        assert _call(conn, ref)["posted_date"] == "2008-09-24"
    assert len(_bids(conn, "RSD08-40")) == 5
    assert _awards(conn, "RSD08-40")[0]["award_amount"] == "28,800.00"
    cobbles = _bids(conn, "RSD08-41")
    assert len(cobbles) == 4
    assert (cobbles[-1]["bid_price"], cobbles[-1]["status"]) == ("$162,036.00", "not_stated")
    assert len(_bids(conn, "RSD08-55")) == 5
    assert len(_bids(conn, "RSD08-56")) == 4
    assert _awards(conn, "RSD08-55")[0]["award_date"] == "2009-01-16"
    assert _awards(conn, "RSD08-56")[0]["award_amount"] == "47,124.00"


def test_2008_demolition_and_four_roof_contracts(conn, books):
    review.import_year(conn, books, year=2008)
    demolition = _bids(conn, "22/08")
    assert len(demolition) == 5
    assert demolition[1]["bidder_name_raw"] == "Progreen Demolition L.T.D."
    assert _awards(conn, "22/08")[0]["supplier_name_raw"] == "Lions Group Inc."
    ref = f"{AUTHORITY}#page=611"
    assert Counter(b["lot"] for b in _bids(conn, ref)) == {
        "Roof work": 4, "Masonry": 2, "Carpentry": 3, "Painting": 3,
    }
    assert {a["lot"]: a["award_amount"] for a in _awards(conn, ref)} == {
        "Roof work": "$134,000", "Masonry": "$9,000", "Carpentry": "$44,870", "Painting": "$8,975",
    }


def test_2008_aquatic_budget_and_claireville_reviewed_price(conn, books):
    review.import_year(conn, books, year=2008)
    pool = f"{AUTHORITY}#page=613"
    bids = _bids(conn, pool)
    assert len(bids) == 4
    assert (bids[0]["bid_price"], bids[0]["price_header"]) == ("$856,485.00", "Bid (including GST)")
    assert _call(conn, pool)["closing_date"] == "2008-10-09"
    assert _awards(conn, pool)[0]["award_amount"] == "$775,000.00"
    building = f"{AUTHORITY}#page=681"
    bid, = _bids(conn, building)
    assert _call(conn, building)["closing_date"] == "2008-11-13"
    assert (bid["bid_price"], bid["price_header"]) == ("$198,933.75", "Bid (plus GST)")
    assert bid["report_url"] == AUTHORITY


def test_2008_heart_lake_and_security_approvals_keep_terms_separate(conn, books):
    review.import_year(conn, books, year=2008)
    ref = f"{EXECUTIVE}#page=92"
    assert _call(conn, ref)["closing_date"] == "2008-02-11"
    assert len(_bids(conn, ref)) == 3
    assert _bids(conn, ref)[-1]["bid_price"] == "$188,257.72"
    assert _awards(conn, ref)[0]["award_amount"] == "$130,000"
    ref = f"{AUTHORITY}#page=210"
    bids = _bids(conn, ref)
    assert len(bids) == 4
    assert bids[1]["bid_price"] == "$396,283.20"
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_date"]) == ("Reilly's Security Services", "2008-04-25")
    assert award["award_amount"] is None
    assert award["report_url"] == AUTHORITY


def test_2008_only_named_applicants_and_submitted_proposals(conn, books):
    review.import_year(conn, books, year=2008)
    candidate, = _bids(conn, "RSD08-07")
    assert candidate["bid_price"] is None
    assert candidate["result_stage"] == "Preferred applicant"
    assert _awards(conn, "RSD08-07")[0]["award_amount"] == "$70,500"
    ref = f"{AUTHORITY}#page=624"
    assert _call(conn, ref)["closing_date"] == "2008-09-05"
    bids = _bids(conn, ref)
    assert len(bids) == 5
    assert all(b["bid_price"] is None and b["report_url"] == EXECUTIVE for b in bids)
    assert bids[-1]["bidder_name_raw"] == "The Jonah Group Ltd."
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"]) == ("The Jonah Group Inc.", "$210,000.00")


def test_2008_book_includes_february_2009_trucks(conn, books):
    review.import_year(conn, books, year=2008)
    bids = _bids(conn, "FM2009-04")
    assert len(bids) == 5
    assert all(b["price_header"] == "Quote (plus PST & GST)" for b in bids)
    award, = _awards(conn, "FM2009-04")
    assert (award["award_date"], award["award_amount"]) == ("2009-02-13", "$121,878.00")


@pytest.mark.parametrize(
    ("page", "count", "firm", "amount", "day"),
    [
        (405, 2, "Precision Custom Welding", "$21,790.00", "2008-04-10"),
        (550, 2, "Welda Windows Industries", "$9,939.05", "2008-05-26"),
        (685, 3, "Nova Decor Construction", "$19,750.00", "2008-06-09"),
        (687, 3, "Benaqua Contracting", "$14,300.00", "2008-06-09"),
        (798, 2, "Municipal Health and Safety Association", "$28,500", "2008-07-21"),
        (1330, 2, "Angus GeoSolutions", "$17,900", "2008-12-17"),
        (1411, 3, "Swiss Print International", "$18,869.00", "2009-01-23"),
    ],
)
def test_2008_staff_approval_precedes_receipt(conn, books, page, count, firm, amount, day):
    review.import_year(conn, books, year=2008)
    ref = f"{EXECUTIVE}#page={page}"
    bids = _bids(conn, ref)
    assert len(bids) == count
    assert all(b["result_stage"] == "Quotation submissions" for b in bids)
    assert all(b["status"] == "not_stated" for b in bids)
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (firm, amount, day)
    assert award["award_amount_numeric"] > min(b["bid_price_numeric"] for b in bids)


def test_2008_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-2008"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 37, "agency_bid": 197, "agency_award": 40}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 197 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 191
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 184
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 4


@pytest.mark.parametrize("doc", ["326025", "326015", "326019", "400092"])
def test_2008_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_2008.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=2008)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

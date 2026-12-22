"""The 2010 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(326032)
EXECUTIVE = review._url(326037)
OPENING = review._url(326041)
NEXT_AUTHORITY = review._url(421563)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_2010.toml"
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


def test_2010_dredging_reviewed_totals_and_tax_headers(conn, books):
    review.import_year(conn, books, year=2010)
    for ref, amounts, day, basis in (
        ("RSD10-12", ["$193,720.00", "$307,530.00"], "2010-05-07", None),
        ("RSD10-15", ["$167,990.00", "$208,200.00"], "2010-06-04", "excluding"),
    ):
        bids = _bids(conn, ref)
        assert [b["bid_price"] for b in bids] == amounts
        assert all(b["hst_basis"] == basis and b["report_url"] == EXECUTIVE and b["lot"] is None for b in bids)
        award, = _awards(conn, ref)
        assert (award["award_amount"], award["award_date"]) == (amounts[0], day)
        assert _call(conn, ref)["closing_date"] is None
    assert _bids(conn, "RSD10-12")[0]["price_header"] == "Total (plus GST)"
    assert _call(conn, "RSD10-15")["posted_date"] == "2010-05-11"


def test_2010_petticoat_creek_tax_and_conditional_approval(conn, books):
    review.import_year(conn, books, year=2010)
    key = f"{AUTHORITY}#page=251"
    call = _call(conn, key)
    assert (call["posted_date"], call["closing_date"]) == ("2010-04-28", "2010-05-19")
    bids = _bids(conn, key)
    assert len(bids) == 4 and all("GST" in b["price_header"] and b["hst_basis"] is None for b in bids)
    assert (bids[0]["status"], bids[0]["bid_price"]) == ("disqualified", "$2,653,365.79 *")
    assert bids[0]["bid_price_numeric"] == 2653365.79
    assert bids[1]["bid_price"] == "$2,836,000.00" and bids[1]["status"] == "compliant"
    award, = _awards(conn, key)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Beta and Associates Inc.", "$2,300,000.00", "2010-05-21",
    )


def test_2010_east_don_deadlines_and_reviewed_prices(conn, books):
    review.import_year(conn, books, year=2010)
    marina = _bids(conn, "RSD10-10")
    assert [b["bid_price"] for b in marina] == ["$545,000.00", "$619,372.00", "$707,500.00", "$1,456,500.00"]
    assert all(b["report_url"] == AUTHORITY and b["hst_basis"] == "excluding" for b in marina)
    assert _call(conn, "RSD10-10")["posted_date"] == "2010-05-25"
    assert _call(conn, "RSD10-17")["closing_date"] == "2010-07-08"
    assert [b["bid_price"] for b in _bids(conn, "RSD10-17")] == ["$390,015.00", "$521,067.01", "$510,316.12"]
    paving = "RSD#10-35"
    assert _call(conn, paving)["closing_date"] == "2010-08-31"
    assert len(_bids(conn, paving)) == 4 and _bids(conn, paving)[1]["bid_price"] == "$195,505.03"
    assert _awards(conn, paving)[0]["award_date"] == "2010-09-10"
    creek = f"{AUTHORITY}#page=419"
    assert [b["bid_price"] for b in _bids(conn, creek)] == ["$570,346", "$433,805", "$301,500"]
    assert _awards(conn, creek)[0]["award_amount"] == "$301,500"


def test_2010_port_union_separate_cobble_orders(conn, books):
    review.import_year(conn, books, year=2010)
    for n, size, price, advertised, decided, source in (
        (22, 6, "$199,150.00", "2010-06-21", "2010-07-23", AUTHORITY),
        (30, 4, "$248,500.00", "2010-08-30", "2010-10-29", EXECUTIVE),
        (33, 4, "23,170.00", None, None, OPENING),
    ):
        ref = f"RSD10-{n}"
        assert _call(conn, ref)["posted_date"] == advertised
        bids = _bids(conn, ref)
        assert len(bids) == size and all(b["report_url"] == source and b["lot"] is None for b in bids)
        award, = _awards(conn, ref)
        assert award["award_amount"] == price and award["award_date"] == decided
        assert award["report_url"] == (NEXT_AUTHORITY if n == 33 else AUTHORITY)
    assert _bids(conn, "RSD10-22")[-1]["bidder_name_raw"] == "Larfarge North America Inc."


def test_2010_pool_demolition_withdrawal_and_washroom_no_bids(conn, books):
    review.import_year(conn, books, year=2010)
    demo = f"{AUTHORITY}#page=75"
    bids = _bids(conn, demo)
    assert len(bids) == 11
    assert (bids[0]["bidder_name_raw"], bids[0]["status"], bids[0]["bid_price"]) == (
        "Quantum Murray", "withdrawn", None,
    )
    assert all(b["hst_basis"] is None for b in bids)
    assert _call(conn, demo)["closing_date"] == "2010-02-19"
    assert _awards(conn, demo)[0]["award_amount"] == "$93,700.00"
    washroom = f"{EXECUTIVE}#page=329"
    assert _call(conn, washroom)["closing_date"] == "2010-07-22"
    assert [b["bid_price"] for b in _bids(conn, washroom)] == ["$188,700", "$120,000", "$139,100"]
    award, = _awards(conn, washroom)
    assert (award["award_date"], award["award_amount"]) == ("2010-08-06", "$120,000.00")


def test_2010_consulting_roster_and_bookings_estimates(conn, books):
    review.import_year(conn, books, year=2010)
    strategy = f"{AUTHORITY}#page=110"
    bids = _bids(conn, strategy)
    assert len(bids) == 7
    assert all(b["bid_price"] is None and b["status"] == "compliant" for b in bids)
    assert _awards(conn, strategy)[0]["award_amount"] == "$209,260"
    software = f"{AUTHORITY}#page=247"
    bids = _bids(conn, software)
    assert len(bids) == 10 and len({b["bidder_name_raw"] for b in bids}) == 6
    assert [b["bid_price"] for b in bids if b["bidder_name_raw"] == "Camis"] == ["$75,000", "$49,990"]
    assert [b["bid_price"] for b in bids if b["lot"] == "Estimated annual total"] == ["$90,000", "$151,000"]
    award, = _awards(conn, software)
    assert (award["supplier_name_raw"], award["award_amount"]) == ("Media Mix Interactive", None)


def test_2010_audits_annual_ceilings_are_separate_from_fees(conn, books):
    review.import_year(conn, books, year=2010)
    key = f"{AUTHORITY}#page=576"
    assert _call(conn, key)["closing_date"] == "2010-09-24"
    assert [(a["supplier_name_raw"], a["award_amount"]) for a in _awards(conn, key)] == [
        ("BDO Dunwoody", "$5,000.00"), ("Grant Thornton", "$46,725.00"),
    ]
    bids = _bids(conn, key)
    assert len(bids) == 6 and all(b["hst_basis"] is None for b in bids)
    assert [(b["bidder_name_raw"], b["bid_price"]) for b in bids if b["bid_price"]] == [
        ("Deloitte & Touche", "$42,500"),
    ]
    assert [b["bidder_name_raw"] for b in bids if b["lot"] == "Rouge Park Alliance, 2010"] == [
        "KPMG", "BDO Dunwoody",
    ]


def test_2010_proposal_tables_and_authority_approval(conn, books):
    review.import_year(conn, books, year=2010)
    park = f"{AUTHORITY}#page=257"
    bids = _bids(conn, park)
    assert len(bids) == 6 and all(b["status"] == "compliant" and b["hst_basis"] is None for b in bids)
    assert bids[3]["bid_price"] == "$245,000" and bids[3]["report_url"] == EXECUTIVE
    award, = _awards(conn, park)
    assert (award["award_amount"], award["award_date"], award["report_url"]) == (
        "$240,000", "2010-05-21", AUTHORITY,
    )
    plans = f"{EXECUTIVE}#page=127"
    assert len(_bids(conn, plans)) == 6 and _bids(conn, plans)[1]["bid_price"] == "$118,255"
    assert _awards(conn, plans)[0]["award_date"] == "2010-05-07"
    study = f"{AUTHORITY}#page=514"
    assert [b["bid_price"] for b in _bids(conn, study)] == ["$275,000.00", "$179,870.00", "$239,298.00"]
    assert _awards(conn, study)[0]["award_date"] == "2010-09-17"
    for ref in (park, plans, study):
        assert _call(conn, ref)["closing_date"] is None


def test_2010_team_proposals_with_no_price_table(conn, books):
    review.import_year(conn, books, year=2010)
    for page, n, end, amount in ((207, 6, "2009-12-21", "$140,000.00"), (518, 2, "2010-09-30", "$99,425")):
        ref = f"{EXECUTIVE}#page={page}"
        bids = _bids(conn, ref)
        assert len(bids) == n and all(b["bid_price"] is None for b in bids)
        assert _call(conn, ref)["closing_date"] == end
        assert _awards(conn, ref)[0]["award_amount"] == amount


def test_2010_final_meeting_date_plant_currency_and_dock_contingency(conn, books):
    review.import_year(conn, books, year=2010)
    dock = "RSD10-59"
    plants = f"{EXECUTIVE}#page=596"
    retrofit = f"{EXECUTIVE}#page=591"
    for ref, n, amount in ((dock, 2, "$97,226.00"), (plants, 3, "$70,000.00"), (retrofit, 3, "$149,500.00")):
        assert len(_bids(conn, ref)) == n
        award, = _awards(conn, ref)
        assert (award["award_amount"], award["award_date"]) == (amount, "2011-01-14")
    assert _bids(conn, dock)[0]["bid_price"] == "$102,226.00"
    assert _bids(conn, retrofit)[-1]["bid_price"] == "$138,331.00"
    foreign = _bids(conn, plants)[2]
    assert foreign["status"] == "non_compliant" and foreign["bid_price"].startswith("$29,030.00 US funds")
    assert foreign["bid_price_numeric"] is None and foreign["hst_basis"] is None


def test_2010_cao_rates_keep_units_and_approval_dates(conn, books):
    review.import_year(conn, books, year=2010)
    feed = f"{EXECUTIVE}#page=269"
    bids = _bids(conn, feed)
    assert len(bids) == 6 and len({b["lot"] for b in bids}) == 3
    assert [b["bid_price"] for b in bids if b["bidder_name_raw"] == "Martin Mills Inc."] == [
        "$32.80", "$31.80", "$31.55",
    ]
    assert all(b["hst_basis"] is None for b in bids)
    assert _awards(conn, feed)[0]["award_date"] == "2010-06-02"
    pumping = f"{EXECUTIVE}#page=272"
    bids = _bids(conn, pumping)
    assert [(b["bid_price"], b["lot"]) for b in bids] == [
        ("$400.00", "4,000 gal truck"), ("$600.00", "3,600 gal truck"), ("$305.50", "4,000 gal truck"),
    ]
    assert _awards(conn, pumping)[0]["award_date"] == "2010-06-17"


def test_2010_cao_solar_disqualification_and_snow_terms(conn, books):
    review.import_year(conn, books, year=2010)
    building = f"{EXECUTIVE}#page=571"
    snow = f"{EXECUTIVE}#page=573"
    for ref in (building, snow):
        assert _awards(conn, ref)[0]["award_date"] == "2010-11-12"
    assert _call(conn, building)["closing_date"] == "2010-10-19"
    assert [(b["status"], b["bid_price"]) for b in _bids(conn, building)] == [
        ("disqualified", None), ("not_stated", "$14,850.00"), ("not_stated", "$14,700.00"),
    ]
    bids = _bids(conn, snow)
    assert len(bids) == 5 and bids[3]["bid_price"] == "$14,680.00*"
    assert "five months" in bids[3]["price_header"]
    assert _awards(conn, snow)[0]["award_amount"] == "$12,024.00"


def test_2010_delegated_awards_and_additions(conn, books):
    review.import_year(conn, books, year=2010)
    base = f"{AUTHORITY}#page=253"
    assert not _bids(conn, base)
    award, = _awards(conn, base)
    assert (award["supplier_name_raw"], award["award_date"], award["award_amount"]) == (
        "BLT Construction Services", "2010-05-20", "$75,200.00",
    )
    work = f"{EXECUTIVE}#page=520"
    bids = _bids(conn, work)
    assert len(bids) == 3 and all(b["bid_price"] is None for b in bids)
    assert [(a["award_date"], a["award_amount"]) for a in _awards(conn, work)] == [
        ("2010-04-13", "$98,789.60"), ("2010-11-12", "$36,777.88"),
    ]
    assert not _bids(conn, "RSD10-07")
    original, extra = _awards(conn, "RSD10-07")
    assert original["award_date"] is None and extra["award_date"] is None
    assert (original["award_amount"], extra["award_amount"]) == ("$95,480.30", "$33,046.00")
    assert original["lot"] is None and extra["lot"]


def test_2010_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-2010"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 30, "agency_bid": 124, "agency_award": 33}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 124 and all(b["supplier_id"] for b in bids)
    assert Counter(b["hst_basis"] for b in bids) == {None: 74, "excluding": 50}
    assert sum(b["bid_price"] is not None for b in bids) == 99
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 98
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 115
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 4


@pytest.mark.parametrize("doc", ["326032", "326037", "326041", "421563"])
def test_2010_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_2010.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=2010)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

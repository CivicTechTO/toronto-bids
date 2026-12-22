"""The 2001 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(211727)
EXECUTIVE = review._url(211729)
OPENING = review._url(211739)
NEXT_AUTHORITY = review._url(213034)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_2001.toml"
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


def test_2001_april_vehicle_openings_and_may_decisions_preserve_the_van_alternative(conn, books):
    review.import_year(conn, books, year=2001)
    trucks = _bids(conn, "ES2001-08")
    assert [b["bid_price"] for b in trucks] == ["43,005.40", "44,042.70", "42,820.25", "43,461.95"]
    assert all(b["report_url"] == OPENING for b in trucks)
    truck, = _awards(conn, "ES2001-08")
    assert (truck["supplier_name_raw"], truck["award_date"], truck["report_url"]) == (
        "Northtown Ford Sales Ltd.", "2001-05-25", AUTHORITY,
    )
    vans = _bids(conn, "ES2001-09")
    assert len(vans) == 9
    assert {(b["lot"], b["bid_price"], b["report_url"]) for b in vans if "Woodland" in b["bidder_name_raw"]} == {
        ("LS", "$31,779.10", EXECUTIVE), ("Other", "29,080.05", OPENING),
    }
    van, = _awards(conn, "ES2001-09")
    assert (van["supplier_name_raw"], van["award_amount"]) == ("North York Chevrolet Oldsmobile Ltd.", "$30,655.55")
    compact = _bids(conn, "ES2001-10")
    assert [b["bid_price"] for b in compact] == ["$21,383.10", "$22,009.85", "$22,418.10", "$24,712.50"]
    assert _awards(conn, "ES2001-10")[0]["supplier_name_raw"] == "ARI Financial Services Inc."


def test_2001_vehicle_reviews_keep_the_chassis_rejections_and_2002_vote(conn, books):
    review.import_year(conn, books, year=2001)
    for number, size in ((12, 2), (13, 3)):
        ref = f"ES2001-{number}"
        assert _call(conn, f"ES01-{number}") is None
        assert len(_bids(conn, ref)) == size
        award, = _awards(conn, ref)
        assert (award["report_url"], award["award_date"]) == (EXECUTIVE, "2001-10-12")
    assert len(_bids(conn, "ES2001-32")) == 5
    assert _awards(conn, "ES2001-32")[0]["award_date"] == "2001-12-07"
    chassis = _bids(conn, "ES2001-33")
    assert [b["bid_price"] for b in chassis] == ["$167,727.50", "$159,102.50", "$157,538.50"]
    assert [b["status"] for b in chassis] == ["not_stated", "non_compliant", "non_compliant"]
    assert all(b["report_url"] == EXECUTIVE for b in chassis)
    award, = _awards(conn, "ES2001-33")
    assert (award["report_url"], award["award_date"], award["award_amount"]) == (
        NEXT_AUTHORITY, "2002-01-25", "$167,727.50",
    )


def test_2001_laboratory_totals_and_equipment_decisions_have_their_own_dates(conn, books):
    review.import_year(conn, books, year=2001)
    lab = _bids(conn, "ES01-15")
    assert [b["bid_price"] for b in lab] == ["$51,467.00", "$60,615.50", "$70,593.25", "$72,546.00"]
    assert all(b["report_url"] == EXECUTIVE for b in lab)
    award, = _awards(conn, "ES01-15")
    assert (award["report_url"], award["award_amount"], award["award_date"]) == (
        AUTHORITY, "$51,467", "2001-05-25",
    )
    lawn = _bids(conn, "ES01-16")
    assert [b["bid_price"] for b in lawn] == ["$54,625.00", "$54,658.35"]
    mower, = _awards(conn, "ES01-16")
    assert (mower["report_url"], mower["award_date"]) == (EXECUTIVE, "2001-06-08")


def test_2001_modular_office_and_maple_comparisons_keep_taxes_and_delivery(conn, books):
    review.import_year(conn, books, year=2001)
    modular = f"{AUTHORITY}#page=144"
    offices = _bids(conn, modular)
    assert [b["bid_price"] for b in offices] == ["$110,860.00", "$108,269.00", "$113,217.50", "$182,257.75"]
    assert all("Eldale" not in b["bidder_name_raw"] for b in offices)
    assert _awards(conn, modular)[0]["award_amount"] == "$110,860.00"
    assert _call(conn, "CA01-01") is None
    assert [b["bid_price"] for b in _bids(conn, "CA01-001")] == ["$74,103.50", "$75,189.15"]
    syrup, = _awards(conn, "CA01-001")
    assert (syrup["award_amount"], syrup["award_date"]) == ("$74,100.00", "2001-10-12")


def test_2001_black_creek_uses_bonded_totals_and_filters_declined_invitations(conn, books):
    review.import_year(conn, books, year=2001)
    site = _bids(conn, "ES01-01")
    assert len(site) == 14 and all(b["report_url"] == AUTHORITY for b in site)
    assert site[-2]["bid_price"] == "$270,882.43" and "bond" in site[-2]["price_header"]
    assert _awards(conn, "ES01-01")[0]["award_amount"] == "$270,882.43"
    repairs = _bids(conn, "ES01-03")
    assert [b["bid_price"] for b in repairs] == ["$242,000.00", "$255,300.00", "$274,000.00", "$316,590.40"]
    assert _awards(conn, "ES01-03")[0]["award_date"] == "2001-02-23"
    barn = _bids(conn, "ES01-30")
    assert [b["bid_price"] for b in barn] == ["$112,300.00", "$140,000.00"]
    assert all(b["report_url"] == EXECUTIVE for b in barn)
    decision, = _awards(conn, "ES01-30")
    assert (decision["report_url"], decision["award_date"], decision["award_amount"]) == (
        AUTHORITY, "2001-11-23", "$112,300",
    )


def test_2001_paper_attachment_distinguishes_graphic_unit_pricing_from_annual_award(conn, books):
    review.import_year(conn, books, year=2001)
    paper = "F&BD2001-01"
    prices = _bids(conn, paper)
    assert len(prices) == 42 and len({b["lot"] for b in prices}) == 16
    assert Counter(b["bidder_name_raw"] for b in prices) == {"Graphic": 13, "Buntin Reid": 14, "Coast": 15}
    assert [b["bid_price"] for b in prices[:3]] == ["6.10", "6.65", "7.25"]
    assert all("1,000" in b["price_header"] for b in prices[:3])
    assert [(b["bidder_name_raw"], b["bid_price"]) for b in prices if "cougar" in b["price_header"]] == [
        ("Coast", "15.25"),
    ]
    decision, = _awards(conn, paper)
    assert (decision["supplier_name_raw"], decision["award_date"], decision["award_amount"]) == (
        "Graphic Resources", "2002-01-18", None,
    )


def test_2001_copier_uses_the_quoted_monthly_lease_and_retains_the_other_models(conn, books):
    review.import_year(conn, books, year=2001)
    copier = f"{EXECUTIVE}#page=201"
    models = _bids(conn, copier)
    assert len(models) == 7 and len({b["bidder_name_raw"] for b in models}) == 6
    assert [(b["lot"], b["bid_price"]) for b in models if b["bidder_name_raw"] == "Ricoh Canada"] == [
        ("Aficio 850", "$1766"), ("Aficio 1050", None),
    ]
    assert sum(b["bid_price"] is not None for b in models) == 1
    lease, = _awards(conn, copier)
    assert (lease["lot"], lease["award_amount"]) == ("Aficio 850 – per month for 36 months", "$1766")


def test_2001_claremont_room_groups_have_one_combined_award(conn, books):
    review.import_year(conn, books, year=2001)
    ref = f"{EXECUTIVE}#page=301"
    bids = _bids(conn, ref)
    assert Counter(b["lot"] for b in bids) == {"Rooms B, C, D & E": 4, "Rooms F, G & H": 3}
    assert [b["bid_price"] for b in bids if "Five Star" in b["bidder_name_raw"]] == ["$34,000"]
    assert [b["bid_price"] for b in bids if "Benvenuto" in b["bidder_name_raw"]] == ["$23,800", "$15,900"]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "M. F. O. Repairs and Renovations Ltd.", "$43,900", "2001-07-06",
    )


def test_2001_arsenal_lands_monitoring_and_turnkey_remediation_are_separate_calls(conn, books):
    review.import_year(conn, books, year=2001)
    monitoring = f"{EXECUTIVE}#page=350"
    costs = _bids(conn, monitoring)
    assert len(costs) == 6 and all("projected" in b["price_header"] for b in costs)
    assert [b["bid_price"] for b in costs] == [
        "$46,150.00", "$64,915.79", "$68,326.00", "$47,647.00", "$42,750.00", "$32,465.00",
    ]
    assert _awards(conn, monitoring)[0]["award_amount"] == "$32,465"
    cleanup = f"{AUTHORITY}#page=171"
    assert _call(conn, cleanup)["closing_date"] == "2001-09-12"
    quotes = _bids(conn, cleanup)
    assert [b["bid_price"] for b in quotes] == ["$129,589.50", "$127,824.00", "$169,000.00"]
    assert "adjusted" in quotes[0]["price_header"]
    assert quotes[2]["bidder_name_raw"] == "ESG International - MacViro Consultants"
    award, = _awards(conn, cleanup)
    assert (award["supplier_name_raw"], award["award_date"]) == ("CRA Contractors Ltd.", "2001-09-28")


def test_2001_watershed_ceiling_and_kortright_amendment_preserve_their_scope(conn, books):
    review.import_year(conn, books, year=2001)
    monitoring = f"{EXECUTIVE}#page=352"
    assert [b["bid_price"] for b in _bids(conn, monitoring)] == ["$39,997", "$40,000"]
    assert _awards(conn, monitoring)[0]["award_amount"] == "$40,000"
    kortright = f"{EXECUTIVE}#page=356"
    assert [b["bid_price"] for b in _bids(conn, kortright)] == ["$55,000", "$40,000", "$30,000"]
    assert [(a["lot"], a["award_amount"], a["award_date"]) for a in _awards(conn, kortright)] == [
        (None, "$55,000", "2001-07-27"), ("Business plan study", "$20,000", "2001-10-12"),
    ]


def test_2001_shoreline_design_fees_preserve_the_prime_firms_and_the_guild_approval(conn, books):
    review.import_year(conn, books, year=2001)
    highland = f"{EXECUTIVE}#page=33"
    creek = f"{EXECUTIVE}#page=35"
    assert [b["bid_price"] for b in _bids(conn, highland)] == ["$36,390.70", "$41,088.00", "$86,229.16"]
    assert [b["bid_price"] for b in _bids(conn, creek)] == ["$15,515.00", "$23,433.00", "$90,830.16"]
    assert _awards(conn, creek)[0]["award_date"] == "2001-03-02"
    bonar = f"{EXECUTIVE}#page=194"
    assert len(_bids(conn, bonar)) == 4
    assert _awards(conn, bonar)[0]["award_amount"] == "$7,850.00"
    guild = f"{EXECUTIVE}#page=570"
    primes = _bids(conn, guild)
    assert len(primes) == 4 and all("Terraprobe" not in b["bidder_name_raw"] for b in primes)
    assert primes[0]["bid_price"] == "$64,879.00"
    approval, = _awards(conn, guild)
    assert (approval["award_date"], approval["award_amount"]) == ("2001-11-02", "$64,879.80")


def test_2001_writer_shortlist_and_media_relations_continuation_keep_periods_distinct(conn, books):
    review.import_year(conn, books, year=2001)
    writer = f"{EXECUTIVE}#page=510"
    proposals = _bids(conn, writer)
    assert [b["bid_price"] for b in proposals] == ["$19,200.00", "$27,777.20", "$21,400.00"]
    assert all(b["result_stage"] == "Shortlisted proposals" for b in proposals)
    assert [(a["lot"], a["award_amount"]) for a in _awards(conn, writer)] == [
        ("Public consultation – three additional days", "$2,400"), ("Watershed strategy", "$19,200"),
    ]
    communications = f"{review._url(213027)}#page=229"
    assert not _bids(conn, communications)
    first, extension = _awards(conn, communications)
    assert (first["lot"], first["award_amount"], first["award_date"]) == ("2001 monthly rate", "$3500", None)
    assert (extension["lot"], extension["award_amount"], extension["award_date"]) == (
        "2002 season – eight months", "$26,400", "2002-05-03",
    )


def test_2001_boyd_link_does_not_add_the_direct_equipment_purchase(conn, books):
    review.import_year(conn, books, year=2001)
    link = f"{EXECUTIVE}#page=576"
    quotes = _bids(conn, link)
    assert [(b["bidder_name_raw"], b["bid_price"]) for b in quotes] == [
        ("Telus National Systems Inc.", "$2,896.20"), ("Bell", None),
    ]
    award, = _awards(conn, link)
    assert (award["lot"], award["award_amount"], award["award_date"]) == (
        "T1 link – per month for three years", "$2,896.20", "2001-11-02",
    )


def test_2001_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-2001"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 28, "agency_bid": 151, "agency_award": 31}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 151 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 144
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 107
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 5


@pytest.mark.parametrize("doc", ["211739", "211727", "211729", "213034", "213027"])
def test_2001_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_2001.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=2001)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

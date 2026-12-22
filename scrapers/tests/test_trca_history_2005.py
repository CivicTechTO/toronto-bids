"""The 2005 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(214627)
EXECUTIVE = review._url(214633)
OPENING = review._url(214643)
NEXT_AUTHORITY = review._url(243104)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_2005.toml"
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


def test_2005_equipment_distinguishes_excluded_rates_and_open_extension(conn, books):
    review.import_year(conn, books, year=2005)
    rates = _bids(conn, "RSD05-05")
    assert len(rates) == 46
    assert len({b["lot"] for b in rates}) == 15
    assert all(b["report_url"] == EXECUTIVE and "Hourly" in b["price_header"] for b in rates)
    rejected = [b for b in rates if b["status"] == "non_compliant"]
    assert [b["bid_price"] for b in rejected] == ["$90.00*", "$95.00*", "$100.00*"]
    assert all(b["bidder_name_raw"] == "Lakeside Contracting" and b["bid_price_numeric"] for b in rejected)
    first, extra = _awards(conn, "RSD05-05")
    assert (first["supplier_name_raw"], first["award_date"], first["report_url"]) == (
        "Sartor & Susin Limited", "2005-07-22", AUTHORITY,
    )
    assert (extra["supplier_name_raw"], extra["award_date"], extra["report_url"]) == (
        "Sartor & Susin Ltd.", "2006-07-28", NEXT_AUTHORITY,
    )
    assert first["award_amount"] is None and extra["award_amount"] is None


def test_2005_port_union_review_corrects_both_cobble_sizes(conn, books):
    review.import_year(conn, books, year=2005)
    assert [len(_bids(conn, f"RSD05-0{i}")) for i in range(6, 10)] == [6, 7, 13, 13]
    armour, = _awards(conn, "RSD05-07")
    assert (armour["supplier_name_raw"], armour["award_amount"]) == ("Rigbe's Quarry", "$720,000")
    for ref in ("RSD05-08", "RSD05-09"):
        lafarge = [b for b in _bids(conn, ref) if b["bidder_name_raw"] == "Lafarge Construction Materials"]
        assert [(b["lot"], b["bid_price"]) for b in lafarge] == [
            ("Trailers", "$87.50*"), ("Triaxle", "$85.50*"),
        ]
        assert all(b["report_url"] == EXECUTIVE and b["status"] == "not_stated" for b in lafarge)


def test_2005_don_consulting_leads_advance_to_fixed_fees_and_addendum(conn, books):
    review.import_year(conn, books, year=2005)
    interest = f"{AUTHORITY}#page=27"
    call = _call(conn, interest)
    assert (call["posted_date"], call["closing_date"]) == ("2005-02-10", "2005-02-24")
    leads = _bids(conn, interest)
    assert [b["bidder_name_raw"] for b in leads] == [
        "URS Canada Inc.", "Morrison Hershfield Limited", "Totten Simms Hubicki Associates Limited",
    ]
    assert all(b["bid_price"] is None and b["result_stage"] == "Expressions of interest" for b in leads)
    assert not _awards(conn, interest)
    ref = f"{AUTHORITY}#page=157"
    assert _call(conn, ref)["posted_date"] == "2005-04-08"
    fees = _bids(conn, ref)
    assert [b["bid_price"] for b in fees] == ["$1,317,111.00", "$1,674,555.00", "$525,587.21"]
    assert all(b["status"] == "compliant" and "Fixed fee" in b["price_header"] for b in fees)
    original, change = _awards(conn, ref)
    assert (original["award_date"], original["award_amount"], original["report_url"]) == (
        "2005-05-27", "$1,114,721.11", AUTHORITY,
    )
    assert (change["award_date"], change["award_amount"], change["report_url"]) == (
        "2006-09-29", "$307,843.89", NEXT_AUTHORITY,
    )


def test_2005_bala_opening_and_later_condition_clearance(conn, books):
    review.import_year(conn, books, year=2005)
    bids = _bids(conn, "RSD05-31")
    assert len(bids) == 4 and all(b["bid_price"] is None and b["report_url"] == OPENING for b in bids)
    assert _call(conn, "BW840-332.1-2.1") is None  # CN executed contract A.
    award, = _awards(conn, "RSD05-31")
    assert (award["supplier_name_raw"], award["award_date"], award["report_url"]) == (
        "Underground Services (1983) Limited", "2006-04-11", review._url(243131),
    )
    assert award["award_amount"] is None


def test_2005_vehicle_quotes_retain_different_approval_amounts(conn, books):
    review.import_year(conn, books, year=2005)
    assert [len(_bids(conn, f"FM2005-0{i}")) for i in range(1, 6)] == [2, 5, 4, 4, 4]
    passenger = _bids(conn, "FM2005-02")
    assert passenger[0]["bid_price"] == "$33,447.00" and passenger[0]["status"] == "compliant"
    assert passenger[1]["status"] == "not_stated"
    assert all(b["result_stage"] == "Tender submissions" for b in passenger)
    award, = _awards(conn, "FM2005-02")
    assert (award["award_date"], award["award_amount"]) == ("2005-03-04", "$33,477.00")
    pickup, = _awards(conn, "FM2005-05")
    assert (pickup["award_date"], pickup["report_url"]) == ("2005-06-03", EXECUTIVE)


def test_2005_fleet_openings_preserve_ambiguous_quantity_and_undated_approvals(conn, books):
    review.import_year(conn, books, year=2005)
    assert [len(_bids(conn, f"FM2005-{i:02}")) for i in range(8, 13)] == [5, 4, 4, 4, 5]
    assert [len(_bids(conn, f"FM2006-0{i}")) for i in range(1, 4)] == [4, 3, 2]
    star = _bids(conn, "FM2005-11")[1]
    assert (star["bid_price"], star["status"]) == ("$42,102.65*", "not_stated")
    truck = _bids(conn, "FM2005-12")[2]
    assert (truck["bid_price"], truck["bid_price_numeric"]) == ("$40,089.06 (x2?)", None)
    for ref, amount, doc in [
        ("FM2005-08", "23,503.00", 214636), ("FM2006-03", "$43,800.00", 243137),
    ]:
        rows = _bids(conn, ref)
        assert all(b["report_url"] == OPENING and b["result_stage"] == "Tender opening" for b in rows)
        award, = _awards(conn, ref)
        assert award["award_amount"] == amount and award["report_url"] == review._url(doc)
        assert award["award_date"] is None


def test_2005_delivery_cells_exclude_blanks_and_do_not_assign_annual_costs_by_order(conn, books):
    review.import_year(conn, books, year=2005)
    assert [len(_bids(conn, f"RSD05-{i}")) for i in range(10, 16)] == [7, 7, 7, 4, 3, 8]
    assert all(not _awards(conn, f"RSD05-{i}") for i in range(10, 16))
    merged = _bids(conn, "RSD05-10")
    assert all(b["lot"] is None for b in merged)
    assert (merged[2]["bid_price"], merged[2]["status"]) == ("$85.80*", "not_stated")
    assert [(b["lot"], b["bid_price"]) for b in _bids(conn, "RSD05-13")[:2]] == [
        ("Trailers", "$35.47"), ("Triaxle", "$35.47"),
    ]
    assert "Wickstead" in _call(conn, "RSD05-15")["title"]
    assert [len(_bids(conn, f"RSD05-{i}")) for i in (33, 34)] == [9, 10]
    assert not any(b["bidder_name_raw"] == "Red Stone Quarries" for b in _bids(conn, "RSD05-34"))
    assert len(_bids(conn, "RSD05-17")) == 3 and not _awards(conn, "RSD05-17")


def test_2005_separate_boyd_registers_and_office_costs(conn, books):
    review.import_year(conn, books, year=2005)
    first = f"{OPENING}#page=39"
    assert len(_bids(conn, first)) == 3 and not _awards(conn, first)
    assert len(_bids(conn, "104-022")) == 7
    water, = _awards(conn, "104-022")
    assert (water["supplier_name_raw"], water["award_amount"]) == (
        "Avertex Utility Solutions Inc.", "98,088.00",
    )
    office = f"{OPENING}#page=41"
    assert len(_bids(conn, office)) == 7 and all(b["status"] == "not_stated" for b in _bids(conn, office))
    assert _bids(conn, office)[1]["bid_price"] == "$93,834.72"
    cleaning, = _awards(conn, office)
    assert cleaning["award_amount"] == "87,696.00" and cleaning["award_date"] is None
    windows = _bids(conn, f"{OPENING}#page=62")
    assert [b["bid_price"] for b in windows] == ["$378,459.00", "$196,447.50", "$394,830.00"]


def test_2005_waste_rates_cover_service_cells_and_resolve_by_location(conn, books):
    review.import_year(conn, books, year=2005)
    rows = _bids(conn, "CA05-001")
    assert len(rows) == 144 and len({b["lot"] for b in rows}) == 36
    field = [b for b in rows if b["lot"].startswith("Albion Hills Field Centre") and "Recycling" in b["lot"]]
    assert len(field) == 4 and all(b["bidder_name_raw"] != "Wasteco" for b in field)
    assert len({b["bidder_name_raw"] for b in rows}) == 6
    assert all(b["report_url"] == EXECUTIVE for b in rows)
    charges = [b for b in rows if b["lot"].startswith("Heart Lake") and "Roll-off" in b["lot"]]
    assert len(charges) == 5 and all(b["bid_price_numeric"] is None for b in charges)
    assert charges[1]["bid_price"] == "$85.00 per lift, $80.00 per metric tonne + $20.00 per month"
    assert rows[-2]["bid_price"] == "$3.75" and "lift" in rows[-2]["price_header"]
    sites = _awards(conn, "CA05-001")
    assert Counter(a["supplier_name_raw"] for a in sites) == {
        "BFI Canada Inc.": 9, "Martin Disposal Limited": 5,
    }
    assert all(a["award_amount"] is None and a["award_date"] == "2005-04-08" for a in sites)
    assert "Claremont" in {a["lot"] for a in sites}


def test_2005_pool_closes_before_opening_and_excludes_funding_ceiling(conn, books):
    review.import_year(conn, books, year=2005)
    assert _call(conn, "CA05-002")["closing_date"] == "2005-04-15"
    assert [b["bid_price"] for b in _bids(conn, "CA05-002")] == ["$66,481.80", "$80,500.00", "$79,400.00"]
    pool, = _awards(conn, "CA05-002")
    assert (pool["award_date"], pool["award_amount"]) == ("2005-05-06", "$66,481.80")


def test_2005_water_and_paving_review_uses_net_bids_and_approval_stage(conn, books):
    review.import_year(conn, books, year=2005)
    design = f"{EXECUTIVE}#page=64"
    water = f"{AUTHORITY}#page=252"
    assert [len(_bids(conn, ref)) for ref in (design, water, "RSD05-19", "CA05-03")] == [5, 7, 9, 16]
    assert _awards(conn, design)[0]["award_date"] == "2005-03-04"
    assert _bids(conn, water)[0]["bid_price"] == "$779,445.00"
    assert _bids(conn, "RSD05-19")[5]["bid_price"] == "$312,533.93"
    for ref in (water, "RSD05-19"):
        assert all(b["report_url"] == EXECUTIVE for b in _bids(conn, ref))
        award, = _awards(conn, ref)
        assert (award["award_date"], award["report_url"]) == ("2005-09-30", AUTHORITY)
    paving = _bids(conn, "CA05-03")
    assert (paving[2]["bid_price"], paving[2]["status"]) == ("$144,420.00", "non_compliant")
    assert (paving[14]["bid_price"], paving[14]["status"]) == ("$146,523.00", "compliant")
    assert _awards(conn, "CA05-03")[0]["award_amount"] == "$146,000"


def test_2005_western_beaches_retender_accepts_options_without_other_project_costs(conn, books):
    review.import_year(conn, books, year=2005)
    first = _call(conn, "RSD05-16")
    assert (first["posted_date"], first["closing_date"]) == ("2005-06-20", "2005-07-14")
    assert len(_bids(conn, "RSD05-16")) == 3 and not _awards(conn, "RSD05-16")
    second = _call(conn, "RSD05-20")
    assert (second["posted_date"], second["closing_date"]) == ("2005-08-16", "2005-08-22")
    assert [(b["lot"], b["bid_price"]) for b in _bids(conn, "RSD05-20")] == [
        ("Breakwater Alternative 1", "$19,738,850"), ("Breakwater Alternative 4", "$20,338,600"),
        ("Breakwater Alternative 4", "$25,483,680"),
    ]
    accepted, = _awards(conn, "RSD05-20")
    assert (accepted["award_date"], accepted["award_amount"]) == ("2005-08-25", "$20,005,550")


def test_2005_little_rouge_letters_and_western_beaches_invitations(conn, books):
    review.import_year(conn, books, year=2005)
    letters = f"{EXECUTIVE}#page=18"
    teams = _bids(conn, letters)
    assert len(teams) == 4 and all(b["bid_price"] is None for b in teams)
    shortlisted = [b["bidder_name_raw"] for b in teams if b["result_stage"] == "Prequalification passed"]
    prices = _bids(conn, f"{AUTHORITY}#page=36")
    assert [b["bidder_name_raw"] for b in prices] == shortlisted
    assert [b["bid_price"] for b in prices] == ["$117,275.50", "$119,439"]
    assert not _awards(conn, letters)
    western = f"{AUTHORITY}#page=37"
    assert [b["bidder_name_raw"] for b in _bids(conn, western)] == ["UMA", "Vanbots"]
    assert _call(conn, western)["closing_date"] is None
    contract, = _awards(conn, western)
    assert (contract["award_date"], contract["award_amount"]) == ("2005-03-11", "$516,142.00")


def test_2005_consulting_declines_and_contingencies_stay_out(conn, books):
    review.import_year(conn, books, year=2005)
    fees = {page: _bids(conn, f"{EXECUTIVE}#page={page}") for page in (68, 150, 161, 259, 323)}
    assert [len(rows) for rows in fees.values()] == [4, 3, 4, 2, 3]
    assert _call(conn, f"{EXECUTIVE}#page=68")["closing_date"] == "2005-02-28"
    assert fees[150][0]["bid_price"] == "$55,727.60"
    assert _awards(conn, f"{EXECUTIVE}#page=150")[0]["award_amount"] == "$55,728"
    assert _awards(conn, f"{EXECUTIVE}#page=161")[0]["award_amount"] == "$86,495"
    assert {b["bidder_name_raw"] for b in fees[259]} == {
        "Greenland International Consulting Ltd.", "Earth Tech Canada Inc.",
    }
    park = f"{AUTHORITY}#page=147"
    assert _call(conn, park)["closing_date"] == "2005-04-22"
    teams = _bids(conn, park)
    assert len(teams) == 6
    assert teams[-1]["bidder_name_raw"] == "AMEC Earth and Environmental, Envision-The Hough Group"
    approved, = _awards(conn, park)
    assert (approved["supplier_name_raw"], approved["award_amount"]) == (
        "AMEC Earth and Environmental", "$126,450",
    )


def test_2005_copier_purchase_quotes_do_not_imply_a_combined_total(conn, books):
    review.import_year(conn, books, year=2005)
    ref = f"{AUTHORITY}#page=246"
    quotes = _bids(conn, ref)
    assert [b["bid_price"] for b in quotes] == ["$18,734", "$21,053", "$14,237.", "$14,476."]
    assert len({b["lot"] for b in quotes}) == 2
    assert all(b["price_header"] == "Outright purchase" for b in quotes)
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "Ikon Office Solutions" and award["award_amount"] is None


def test_2005_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-2005"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 52, "agency_bid": 447, "agency_award": 53}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 447 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 405
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 238
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 7


@pytest.mark.parametrize("doc", ["214643", "214627", "214633", "214636", "243137", "243104", "243131"])
def test_2005_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_2005.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=2005)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

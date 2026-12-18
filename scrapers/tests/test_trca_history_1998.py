"""The 1998 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(211871)
EXECUTIVE = review._url(211868)
OPENING = review._url(211880)
NEXT_AUTHORITY = review._url(194654)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_1998.toml"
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


def test_1998_quarry_prices_and_approved_totals(conn, books):
    review.import_year(conn, books, year=1998)
    counts = [3, 5, 4, 6, 3, 5, 3, 4, 5, 3, 4, 5]
    totals = {1: "$106,960", 2: "$36,225", 5: "$80,000", 7: "$40,110", 9: "$65,205", 10: "$71,850", 12: "$24,735"}
    for number, count in enumerate(counts, 1):
        ref = f"ES98-{number:02d}"
        bids = _bids(conn, ref)
        assert len(bids) == count and all(b["report_url"] == OPENING for b in bids)
        assert _call(conn, ref)["closing_date"] is None
        if number not in totals:
            assert not _awards(conn, ref)
            continue
        contract, = _awards(conn, ref)
        assert contract["award_amount"] == totals[number]
        assert contract["report_url"] == (AUTHORITY if number <= 2 else EXECUTIVE)
        assert contract["award_date"] == ("1998-03-27" if number <= 2 else "1998-03-06")
    assert _bids(conn, "ES98-01")[2]["bid_price"] == "34.75"
    assert [b["bid_price"] for b in _bids(conn, "ES98-12")] == [
        "$27.90", "$16.49", "$23.50", "$17.43", "$32.20",
    ]


def test_1998_delivery_rates_and_unpriced_lump_sum(conn, books):
    review.import_year(conn, books, year=1998)
    clear = _bids(conn, "ES98-13")
    assert Counter(b["lot"] for b in clear) == {"Stone slinger": 6, "Tandem": 8, "Trailer": 8}
    assert [(b["bidder_name_raw"], b["lot"]) for b in clear if b["bid_price"] is None] == [
        ("MILTON LIMESTONE", "Tandem"),
    ]
    assert [b["bid_price"] for b in clear if b["bidder_name_raw"] == "DUFFERIN AGGREGATES"] == [
        "16.93", "15.48", "13.41",
    ]
    soil = _bids(conn, "ES98-24")
    assert Counter(b["lot"] for b in soil) == {"Tandem": 4, "Trailer": 3}
    assert [b["bid_price"] for b in soil].count("6.55") == 2
    for ref, approved in [("ES98-13", "$33,860"), ("ES98-24", "$32,750")]:
        agreement, = _awards(conn, ref)
        assert (agreement["award_amount"], agreement["award_date"]) == (approved, "1998-06-12")


def test_1998_laboratory_items_include_deferred_third_comparison(conn, books):
    review.import_year(conn, books, year=1998)
    labs = _bids(conn, "ES98-14")
    assert Counter(b["lot"] for b in labs) == {"Item A": 4, "Item B": 4, "Item C": 4}
    assert [b["bid_price"] for b in labs if b["lot"] == "Item C"] == [
        "6,420.00", "4,467.25", "4,806.00", "5,917.10",
    ]
    awards = _awards(conn, "ES98-14")
    assert [(a["lot"], a["award_amount"]) for a in awards] == [("Item A", "$20,437"), ("Item B", "$33,250.25")]
    assert all(a["award_date"] == "1998-05-08" for a in awards)


def test_1998_hourly_review_reclassifies_miele_and_corrects_cormar(conn, books):
    review.import_year(conn, books, year=1998)
    hourly = _bids(conn, "ES98-15")
    assert all(b["report_url"] == EXECUTIVE for b in hourly)
    assert len(hourly) == 113 and len({b["bidder_name_raw"] for b in hourly}) == 11
    assert len({b["lot"] for b in hourly}) == 14
    excavator = {
        (b["bidder_name_raw"], b["lot"]): b["bid_price"] for b in hourly
        if b["bidder_name_raw"] in ("MIELE ENTERPRISES", "CORMAR CONTRACTING") and "hydraulic" in b["lot"]
    }
    assert excavator == {
        ("MIELE ENTERPRISES", "Crawler hydraulic backhoe – 24,000 kg"): "$85.00",
        ("MIELE ENTERPRISES", "Crawler hydraulic backhoe – 40,000 kg"): "$99.00",
        ("CORMAR CONTRACTING", "Crawler hydraulic backhoe – 24,000 kg"): "$85.00",
        ("CORMAR CONTRACTING", "Crawler hydraulic backhoe – 40,000 kg"): "$85.00",
        ("CORMAR CONTRACTING", "Crawler hydraulic backhoe – 50,000 kg"): "$110.00",
    }
    single, = _awards(conn, "ES98-15")
    assert (single["supplier_name_raw"], single["award_amount"], single["award_date"]) == (
        "Sartor and Susin Limited", None, "1998-05-29",
    )


def test_1998_fleet_tenders_keep_combined_cell_once(conn, books):
    review.import_year(conn, books, year=1998)
    for n, count, price in (
        (19, 3, "$57,219.40"), (20, 3, "$30,307.90"), (21, 4, "$22,777.70"), (22, 5, "$33,645.55"),
    ):
        bids = _bids(conn, f"ES98-{n}")
        assert len(bids) == count and bids[0]["bid_price"] == price
        assert [b["status"] for b in bids] == ["compliant"] + ["not_stated"] * (count - 1)
        vehicle, = _awards(conn, f"ES98-{n}")
        assert (vehicle["award_amount"], vehicle["award_date"]) == (price, "1998-05-08")
    combined = _bids(conn, "ES98-22")[3]
    assert combined["bidder_name_raw"] == "Park Lincoln Mercury Sales Ltd Northtown Ford Sales"
    assert combined["bid_price"] == "$35,347.21"
    assert len(_bids(conn, "ES98-28")) == 3
    assert _awards(conn, "ES98-28")[0]["award_amount"] == "$95,565"
    assert not _bids(conn, "ES98-26")
    mower, = _awards(conn, "ES98-26")
    assert (mower["supplier_name_raw"], mower["award_amount"]) == (
        "Turf Care Products Canada Limited", "$80,721.95",
    )


def test_1998_adjusted_pcb_prices_and_maple_syrup_invitees(conn, books):
    review.import_year(conn, books, year=1998)
    packages = _bids(conn, "ES98-23")
    assert [b["bid_price"] for b in packages] == [
        "$63,254.83", "$70,106.67", "$63,733.00", "$57,404.13", "$89,464.76",
    ]
    assert [b["status"] for b in packages] == ["compliant", "non_compliant"] + ["compliant"] * 3
    assert _awards(conn, "ES98-23")[0]["award_amount"] == "$53,248"
    syrup, = _bids(conn, "CA98-02")
    assert syrup["price_header"] == "Total tendered price"
    assert (syrup["bidder_name_raw"], syrup["bid_price"], syrup["status"]) == (
        "Robinson Maple Products", "$67,650.00", "compliant",
    )
    assert _awards(conn, "CA98-02")[0]["award_amount"] == "$67,650"


def test_1998_spadina_components_and_doctors_house_closing(conn, books):
    review.import_year(conn, books, year=1998)
    for n, price, date in (
        (2, "$28,800", "1998-06-12"), (5, "$29,300", "1998-07-10"), (6, "$34,050", "1998-07-10"),
    ):
        ref = f"ES98-25({n})"
        assert [b["bidder_name_raw"] for b in _bids(conn, ref)] == [
            "Somerville Construction", "Hobden Construction",
        ]
        work, = _awards(conn, ref)
        assert (work["award_amount"], work["award_date"]) == (price, date)
    roof = "DOC98-01"
    assert _call(conn, roof)["closing_date"] == "1998-10-14"
    assert [b["bid_price"] for b in _bids(conn, roof)] == ["$14,203.00", "$15,402.65", "$18,778.50"]
    assert not _awards(conn, roof)


def test_1998_arsenal_rates_keep_weight_bands_combined_cells_and_volume_units(conn, books):
    review.import_year(conn, books, year=1998)
    for number, count, firms, supplier, total in (
        (31, 80, 5, "Safety Kleen Inc.", "$573,750"),
        (32, 16, 2, "Philip Services Corp.", "$1,365,000"),
        (33, 14, 4, "Green Soils Inc.", "$35,000"),
    ):
        ref = f"ES98-{number}"
        call = _call(conn, ref)
        assert (call["posted_date"], call["closing_date"]) == ("1998-08-21", None)
        bids = _bids(conn, ref)
        assert len(bids) == count and len({b["bidder_name_raw"] for b in bids}) == firms
        assert all(b["lot"] and b["report_url"] == OPENING for b in bids)
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount"]) == (supplier, total)
        assert (award["report_url"], award["award_date"]) == (AUTHORITY, "1998-09-25")
    combined = [b for b in _bids(conn, "ES98-31") if b["bidder_name_raw"] == "Woodington"]
    assert len(combined) == 10 and all(b["bid_price"] == "$25.75" for b in combined)
    assert all("haulage and disposal" in b["lot"] for b in combined)
    soils = _bids(conn, "ES98-33")
    assert [b["bid_price"] for b in soils if b["bidder_name_raw"] == "Green Soils"] == [
        "$5.00", "$2.00", "$5.00", "$2.00",
    ]
    volume = [b for b in soils if b["bidder_name_raw"] == "Safety-Kleen"]
    assert [b["bid_price"] for b in volume] == ["$10.50/m³", "$4.50/m³"] * 2
    assert all(b["bid_price_numeric"] is None for b in volume)
    east = _bids(conn, "ES98-34")
    assert len(east) == 7 and east[4]["bid_price"] == "$10,486.00"
    assert _call(conn, "ES98-34")["posted_date"] is None
    assert not _awards(conn, "ES98-34")


def test_1998_security_and_design_decisions_distinguish_prices_from_awards(conn, books):
    review.import_year(conn, books, year=1998)
    guard_ref = EXECUTIVE + "#page=55"
    guards = _bids(conn, guard_ref)
    assert [b["bid_price"] for b in guards] == [
        "$93,846.40", "$92,512.00", "$88,336.00", "$88,276.96", "$87,962.84", "$87,220.16",
    ]
    assert guards[3]["status"] == "non_compliant"
    selected, = _awards(conn, guard_ref)
    assert (selected["supplier_name_raw"], selected["award_date"], selected["award_amount"]) == (
        "Primary Response Inc.", "1998-03-06", None,
    )
    design = AUTHORITY + "#page=77"
    assert [b["bid_price"] for b in _bids(conn, design)] == ["$29,594", "$29,906", "$30,000", "$31,886"]
    assert not _awards(conn, EXECUTIVE + "#page=54")
    planning, = _awards(conn, design)
    assert planning["supplier_name_raw"].startswith("Landscape Planning Limited in association")
    assert planning["award_amount"] is None and planning["award_date"] == "1998-03-27"
    rouge = EXECUTIVE + "#page=118"
    assert _call(conn, rouge)["closing_date"] == "1998-03-23"
    assert not _bids(conn, rouge) and _awards(conn, rouge)[0]["award_amount"] == "$15,000"


def test_1998_assessment_phases_and_coastal_option(conn, books):
    review.import_year(conn, books, year=1998)
    taxes = EXECUTIVE + "#page=171"
    quotes = _bids(conn, taxes)
    assert [b["bid_price"] for b in quotes] == [
        "$75", "$125", "$150", "$8,000", "$10,000", "$100", "$20,000", "$125 or 50% of tax savings",
    ]
    assert quotes[-1]["bid_price_numeric"] is None
    assert quotes[3]["lot"] == "Phase 1 – upset limit"
    consultant, appeals = _awards(conn, taxes)
    assert (appeals["lot"], appeals["award_amount"], appeals["award_date"]) == (
        "Finalize outstanding 1998 assessment appeals", "$30,000", "1998-12-11",
    )
    assert (consultant["supplier_name_raw"], consultant["award_amount"]) == (
        "Yeoman & Associates Inc.", "$10,000",
    )
    shore = EXECUTIVE + "#page=300"
    assert [b["bid_price"] for b in _bids(conn, shore)] == ["$37,285", "$31,993", "$37,289"]
    award, = _awards(conn, shore)
    assert (award["award_amount"], award["award_date"]) == ("$37,285", "1998-06-12")


def test_1998_joint_audit_separates_interest_from_fee_proposals(conn, books):
    review.import_year(conn, books, year=1998)
    finance = review._url(211874)
    initial = finance + "#page=146"
    assert _call(conn, initial)["closing_date"] == "1998-09-30"
    interest = _bids(conn, initial)
    assert {b["bidder_name_raw"] for b in interest} == {
        "Allen & Miles Chartered Accountants", "BDO Dunwoody Chartered Accountants",
        "KPMG", "Naway Taub, Chartered Accountants", "Partridge Iggulden",
        "Deloitte & Touche Chartered Accountants",
    }
    assert all(b["result_stage"] == "Expressions of interest" and b["bid_price"] is None for b in interest)
    assert not _awards(conn, initial)
    fee_ref = finance + "#page=143"
    fees = _bids(conn, fee_ref)
    assert [(b["lot"], b["bid_price"]) for b in fees if b["bidder_name_raw"] == "KPMG"] == [
        ("1998", "32,400"), ("1999", "32,400"), ("2000", "33,300"), ("2001", "33,300"), ("2002", "33,300"),
    ]
    assert [b["bidder_name_raw"] for b in fees if b["bid_price"] is None] == [
        "BDO Dunwoody", "Deloitte & Touche",
    ]
    audit, = _awards(conn, fee_ref)
    assert (audit["report_url"], audit["award_date"], audit["award_amount"]) == (
        NEXT_AUTHORITY, "1999-01-29", None,
    )


def test_1998_slope_and_fish_passage_designs(conn, books):
    review.import_year(conn, books, year=1998)
    slope = EXECUTIVE + "#page=487"
    assert [b["bid_price"] for b in _bids(conn, slope)] == ["$15,515", "$21,523", "$23,968"]
    assert _awards(conn, slope)[0]["award_date"] == "1998-09-11"
    mud = EXECUTIVE + "#page=669"
    team, = _bids(conn, mud)
    assert (team["bidder_name_raw"], team["bid_price"]) == (
        "Schollen & Company and Gartner Lee", "$19,459.02",
    )
    assert _awards(conn, mud)[0]["supplier_name_raw"] == "Schollen & Company Inc."
    eglinton = EXECUTIVE + "#page=670"
    assert [b["bid_price"] for b in _bids(conn, eglinton)] == [
        "$19,520.00", "$19,710.00", "$19,890.00", "$20,492.50", "$25,000.00",
    ]
    river, = _awards(conn, eglinton)
    assert (river["award_amount"], river["award_date"]) == ("$21,282.30", "1998-11-13")
    board = EXECUTIVE + "#page=781"
    assert len(_bids(conn, board)) == 7
    course, = _awards(conn, board)
    assert (course["award_amount"], course["award_date"]) == ("$19,015.00", "1999-01-22")


def test_1998_conservation_journeys_separates_print_and_verbal_quotes(conn, books):
    review.import_year(conn, books, year=1998)
    mailing = EXECUTIVE + "#page=602"
    assert [b["bid_price"] for b in _bids(conn, mailing)] == ["$2.17", "$2.40", "$2.99"]
    assert _awards(conn, mailing)[0]["award_amount"] == "$27,300"
    phones = EXECUTIVE + "#page=731"
    quotes = _bids(conn, phones)
    assert all(b["bid_price"] is None for b in quotes)
    assert [(b["bidder_name_raw"], b["status"]) for b in quotes] == [
        ("Ontario Science Centre (in-house team)", "non_compliant"), ("Minacs", "non_compliant"),
        ("RBR Development Associates Ltd.", "compliant"),
    ]
    assert _awards(conn, phones)[0]["award_amount"] == "$9,630"


def test_1998_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-1998"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 45, "agency_bid": 410, "agency_award": 39}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 410 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 393
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 177
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 5


@pytest.mark.parametrize("doc", ["211880", "211871", "211868", "211874", "194654"])
def test_1998_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_1998.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=1998)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

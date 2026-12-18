"""The 1997 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(211849)
EXECUTIVE = review._url(211846)
OPENING = review._url(211862)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_1997.toml"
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


def test_1997_opening_retains_all_keffer_bids_and_only_receipts_for_intake(conn, books):
    review.import_year(conn, books, year=1997)
    marsh = _bids(conn, "ES97-05")
    assert len(marsh) == 14 and all(b["report_url"] == OPENING for b in marsh)
    assert marsh[11]["bidder_name_raw"] == "Sana Construction"
    assert marsh[13]["bid_price"] == "$122,384.46"
    intake = _bids(conn, "ES97-04")
    assert [b["bid_price"] for b in intake] == ["$73,805.39", "$111,494.00", "$79,978.64"]
    for ref, price, date in (
        ("ES97-05", "$85,045.41", "1997-03-07"), ("ES97-04", "$73,805.39", "1997-04-11"),
    ):
        assert _call(conn, ref)["closing_date"] is None
        award, = _awards(conn, ref)
        assert award["report_url"] == EXECUTIVE and award["supplier_name_raw"] == "Dagmar Construction Inc."
        assert (award["award_amount"], award["award_date"]) == (price, date)


def test_1997_trail_bridge_options_have_distinct_scope(conn, books):
    review.import_year(conn, books, year=1997)
    bids = _bids(conn, "RSS97-01")
    assert [b["bid_price"] for b in bids] == [
        "76,294.45", "52,940.25", "80,387.30", "85,279.00", "73,081.00", "87,205.00", "42,051.00",
    ]
    assert bids[0]["lot"] == "Option A – supply three bridges"
    assert bids[3]["lot"] == "Option A – three bridges, installation and footings"
    assert bids[-1]["lot"] == "Option A – supply and install bridge 1"
    assert not _awards(conn, "RSS97-01")


def test_1997_quarry_openings_and_decisions_follow_different_committees(conn, books):
    review.import_year(conn, books, year=1997)
    for number, count, total in (
        (6, 3, "$60,345"), (7, 3, "$162,240"), (8, 3, "$46,935"), (9, 3, "$137,280"),
        (10, 3, "$53,935"), (11, 3, "$152,405"), (16, 6, "$65,550"), (17, 3, "$165,680"),
        (18, 6, "$67,050"), (19, 3, "$111,195"),
    ):
        ref = f"ES97-{number:02d}"
        quotes = _bids(conn, ref)
        assert len(quotes) == count
        assert all(b["report_url"] == OPENING and not b["bid_price"].startswith("$") for b in quotes)
        result, = _awards(conn, ref)
        assert result["award_amount"] == total
        assert result["award_date"] == ("1997-04-11" if number < 16 else "1997-07-25")
        assert result["report_url"] == (EXECUTIVE if number < 16 else AUTHORITY)
    assert [b["bid_price"] for b in _bids(conn, "ES97-17")] == ["35.76", "24.71", "20.71"]
    assert _awards(conn, "ES97-19")[0]["supplier_name_raw"] == "J. C. Rock"


def test_1997_rental_table_and_discarded_submission(conn, books):
    review.import_year(conn, books, year=1997)
    bids = _bids(conn, "ES97-12")
    rates = [b for b in bids if b["bid_price"] is not None]
    assert len(rates) == 70 and len({b["bidder_name_raw"] for b in rates}) == 10
    assert len({b["lot"] for b in rates}) == 12
    assert all(b["report_url"] == OPENING for b in rates)
    rejected, = [b for b in bids if b["bid_price"] is None]
    assert (rejected["bidder_name_raw"], rejected["status"], rejected["report_url"]) == (
        "Don Cordingly Grade All", "disqualified", EXECUTIVE,
    )
    winning = [b["bid_price"] for b in rates if b["bidder_name_raw"] == "Sartor & Susin"]
    assert winning == [
        "67.00", "44.60", "67.00", "76.25", "41.75", "56.00",
        "62.25", "72.00", "60.00", "68.50", "74.00", "95.50",
    ]
    award, = _awards(conn, "ES97-12")
    assert (award["supplier_name_raw"], award["award_amount"]) == ("Sartor and Susin Limited", None)


def test_1997_workstation_adjustments_and_laboratory_receipts(conn, books):
    review.import_year(conn, books, year=1997)
    work = EXECUTIVE + "#page=208"
    quotes = _bids(conn, work)
    assert len(quotes) == 8 and len({b["bidder_name_raw"] for b in quotes}) == 7
    assert [(b["lot"], b["bid_price"]) for b in quotes if b["bidder_name_raw"] == "Infinity"] == [
        ("HP", "$2,195"), ("NEC", "$2,219"),
    ]
    assert [b["bid_price"] for b in quotes if "adjusted" in b["price_header"]] == [
        "$1,407", "$1,481.19", "$1,678",
    ]
    panel = _awards(conn, work)
    assert len(panel) == 3 and all(a["award_amount"] is None for a in panel)
    assert {a["supplier_name_raw"] for a in panel if a["lot"] == "Primary supplier of record"} == {
        "Amsdell Incorporated",
    }
    labs = _bids(conn, "ES97-13")
    assert [b["bid_price"] for b in labs] == [
        "$42,810.81", "$53,708.65", "$64,797.06", "$42,133.39", "$28,595.75",
    ]
    assert _awards(conn, "ES97-13")[0]["award_amount"] == "$28,595.75"


def test_1997_syrup_and_tents_discard_unable_to_quote_entries(conn, books):
    review.import_year(conn, books, year=1997)
    syrup, = _bids(conn, "CA97-02")
    assert (syrup["bidder_name_raw"], syrup["bid_price"]) == ("Robinson Maple Products", "$40,230.00")
    assert [b["bid_price"] for b in _bids(conn, "CA97-03")] == ["$31,119.00", "$24,820.72"]
    for ref in ("CA97-02", "CA97-03"):
        award, = _awards(conn, ref)
        assert award["award_date"] == "1997-06-13"
        assert [b["bid_price"] for b in _bids(conn, ref) if b["status"] == "compliant"] == [award["award_amount"]]


def test_1997_house_repairs_and_paper_tender(conn, books):
    review.import_year(conn, books, year=1997)
    first = OPENING + "#page=14"
    second = OPENING + "#page=23"
    assert [b["bid_price"] for b in _bids(conn, first)] == ["$19,800.00", "$15,800.00"]
    assert _bids(conn, first)[1]["status"] == "not_stated"
    assert [b["bid_price"] for b in _bids(conn, second)] == ["$53,858.43", "$42,265.00", "$38,520.00"]
    assert not _awards(conn, first) and not _awards(conn, second)
    paper = EXECUTIVE + "#page=829"
    assert [b["bid_price"] for b in _bids(conn, paper)] == ["6.80", "6.95"]
    supplier, = _awards(conn, paper)
    assert (supplier["supplier_name_raw"], supplier["award_date"], supplier["award_amount"]) == (
        "Coast Paper", "1998-02-13", None,
    )


def test_1997_vehicle_and_equipment_awards_distinguish_staff_and_committee(conn, books):
    review.import_year(conn, books, year=1997)
    for number, count, amount in (
        (20, 1, "$37,219.50"), (21, 2, "$21,518.10"), (22, 1, "$22,503.65"),
        (23, 2, "$24,094.45"), (24, 1, "$24,187.25"), (25, 2, "$41,115.60"),
        (26, 5, "$32,689.90"), (27, 6, "$30,667.00"), (28, 3, "$25,619.70"),
    ):
        ref = f"ES97-{number}"
        bids = _bids(conn, ref)
        assert len(bids) == count and all(b["report_url"] == EXECUTIVE for b in bids)
        assert [b["bid_price"] for b in bids if b["status"] == "compliant"] == [amount]
        decision, = _awards(conn, ref)
        assert decision["award_date"] == (None if 21 <= number <= 24 else "1997-08-08")
        assert decision["award_amount"] == amount
    tractor = _bids(conn, "ES97-27")
    assert (tractor[0]["bidder_name_raw"], tractor[0]["bid_price"], tractor[0]["status"]) == (
        "Westmetro Ford Equipment Sales Ltd.", "$28,724.00", "non_compliant",
    )
    assert tractor[4]["bidder_name_raw"] == "Sheridan Equipment Ltd."
    assert _awards(conn, "ES97-27")[0]["supplier_name_raw"] == "Hutchinson Farm Supply Inc."


def test_1997_dredging_and_site_paving_keep_reviewed_prices(conn, books):
    review.import_year(conn, books, year=1997)
    bids = _bids(conn, "ES97-40")
    assert [b["bid_price"] for b in bids] == ["$211,860", "$167,350"]
    assert all(b["report_url"] == AUTHORITY for b in bids)
    assert [(a["lot"], a["award_amount"], a["award_date"]) for a in _awards(conn, "ES97-40")] == [
        ("Disposal fee ceiling", "$68,800", "1997-08-22"), ("Dredging", "$167,350", "1997-08-22"),
    ]
    paving = _bids(conn, "ES97-41")
    assert len(paving) == 8 and paving[6]["bid_price"] == "$61,115.00"
    award, = _awards(conn, "ES97-41")
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Mopal Construction Limited", "$61,115.00", "1997-09-05",
    )


def test_1997_port_union_design_lots_and_three_later_increments(conn, books):
    review.import_year(conn, books, year=1997)
    ref = EXECUTIVE + "#page=396"
    bids = _bids(conn, ref)
    assert [b["bid_price"] for b in bids] == ["$7500", "$54,945", "$44,000", "$59,991"]
    assert [b["lot"] for b in bids] == ["Public amenity design"] + ["Coastal engineering"] * 3
    assert bids[0]["bidder_name_raw"] == "Totten Sims Hubicki" and bids[0]["status"] == "compliant"
    by_lot = {
        a["lot"]: (a["award_amount"], a["award_date"], a["report_url"]) for a in _awards(conn, ref)
    }
    assert by_lot == {
        "Public amenity design": ("$7500", "1997-08-08", EXECUTIVE),
        "Coastal engineering": ("$44,000", "1997-08-08", EXECUTIVE),
        "Public amenity design extension": ("$12,500", "1998-01-30", AUTHORITY),
        "Coastal engineering extension": ("$9,800", "1998-04-03", review._url(211868)),
        "Phase II final design extension": ("$12,800", "2001-02-02", review._url(201772)),
    }


def test_1997_study_and_slope_design_proposals_retain_each_price_and_decision(conn, books):
    review.import_year(conn, books, year=1997)
    for page, prices, amount, date in (
        (212, ["$13,992", "$18,030", "$33,999"], "$14,971.97", "1997-06-27"),
        (327, ["$16,585", "$21,729", "$23,756"], "$16,585", "1997-07-11"),
        (328, ["$10,571.60", "$12,583.20", "$20,583.00", "$27,285.00"], "$10,571.60", "1997-07-11"),
        (579, ["$15,425", "$25,600", "$47,700"], "$15,425", "1997-10-17"),
    ):
        ref = EXECUTIVE + f"#page={page}"
        bids = _bids(conn, ref)
        assert [b["bid_price"] for b in bids] == prices
        assert all(b["result_stage"] == "Proposal submissions" and b["report_url"] == EXECUTIVE for b in bids)
        assert {b["status"] for b in bids} == ({"compliant"} if page == 327 else {"not_stated"})
        award, = _awards(conn, ref)
        assert (award["award_amount"], award["award_date"]) == (amount, date)
        assert award["report_url"] == (AUTHORITY if page == 212 else EXECUTIVE)


def test_1997_grade_revision_keeps_the_preliminary_estimates(conn, books):
    review.import_year(conn, books, year=1997)
    ref = AUTHORITY + "#page=202"
    assert [(b["bidder_name_raw"], b["bid_price"], b["lot"]) for b in _bids(conn, ref)] == [
        ("Sartor and Susin", "$50,000", "Preliminary site survey"),
        ("Ceecon", "$45,000", "Preliminary site survey"),
        ("Ceecon", "$25,800.00", "Revised grading plan"),
    ]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Ceecon", "$25,800", "1997-11-28",
    )


def test_1997_modular_office_and_handbook_use_actual_respondents_and_joint_names(conn, books):
    review.import_year(conn, books, year=1997)
    ref = EXECUTIVE + "#page=589"
    assert [b["bid_price"] for b in _bids(conn, ref)] == [
        "$96,392", "$100,223", "$126,374", "$132,993", "$162,212",
    ]
    office, = _awards(conn, ref)
    assert (office["award_amount"], office["award_date"]) == ("$96,392", "1997-10-17")
    ref = EXECUTIVE + "#page=783"
    bids = _bids(conn, ref)
    assert [b["bid_price"] for b in bids] == ["$58,348", "$53,280", "$50,880"]
    assert bids[1]["bidder_name_raw"] == "Totten Sims Hubicki Associates/Don Weatherbe and Associates"
    handbook, = _awards(conn, ref)
    assert handbook["supplier_name_raw"] == "Totten Sims Hubicki Associates and Don Weatherbe Associates"
    assert (handbook["award_amount"], handbook["award_date"]) == ("$53,280", "1998-01-16")


def test_1997_payroll_responses_and_kortright_invitees(conn, books):
    review.import_year(conn, books, year=1997)
    payroll = review._url(211855) + "#page=41"
    bids = _bids(conn, payroll)
    assert [b["bidder_name_raw"] for b in bids] == [
        "Comcheq", "Royal Bank of Canada", "Toronto Dominion Bank", "Bank of Nova Scotia",
        "National Bank of Canada", "ADP Canada",
    ]
    assert all(b["bid_price"] is None for b in bids)
    assert not _awards(conn, payroll)
    treatment = EXECUTIVE + "#page=742"
    call = _call(conn, treatment)
    assert (call["posted_date"], call["closing_date"]) == ("1997-12-01", "1997-12-15")
    assert not _bids(conn, treatment) and not _awards(conn, treatment)


def test_1997_claireville_broker_fees_and_no_lease_award(conn, books):
    review.import_year(conn, books, year=1997)
    ref = review._url(211855) + "#page=114"
    call = _call(conn, ref)
    assert (call["posted_date"], call["closing_date"]) == ("1997-06-16", "1997-06-23")
    bids = _bids(conn, ref)
    assert len({b["bidder_name_raw"] for b in bids}) == 3
    assert [b["bid_price"] for b in bids] == [
        "$50,000", "$25,000", "$25,000", "Costed on a per diem basis", "$8,875-$9,250",
        "5% of the total income of the lease term negotiated", "$7,500", "$8,500", "$12,500",
    ]
    assert [b["bid_price_numeric"] for b in bids[3:6]] == [None] * 3
    assert bids[5]["bidder_name_raw"] == "Royal LePage Commercial Inc."
    assert all(b["status"] == "not_stated" for b in bids)
    assert not _awards(conn, ref)


def test_1997_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-1997"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 43, "agency_bid": 230, "agency_award": 44}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 230 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 220
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 158
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 6


@pytest.mark.parametrize("doc", ["211862", "211849", "211846", "211855", "211868", "201772"])
def test_1997_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_1997.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=1997)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

"""The 2012 TRCA openings, separate qualification outcomes and signed decisions."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(1026036)
EXECUTIVE = review._url(1026055)
OPENING = review._url(426415)
NEXT_AUTHORITY = review._url(1026074)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_2012.toml"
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


def test_2012_opening_prices_and_later_disqualification(conn, books):
    review.import_year(conn, books, year=2012)
    gatehouse = "P&C 002-12"
    call = _call(conn, gatehouse)
    assert (call["posted_date"], call["closing_date"]) == ("2012-04-03", "2012-05-08")
    bids = _bids(conn, gatehouse)
    assert len(bids) == 11 and all(b["report_url"] == OPENING for b in bids)
    assert (bids[1]["bidder_name_raw"], bids[1]["bid_price"], bids[1]["status"]) == (
        "B.L.T. Construction Services Inc.", "575,609.00", "disqualified",
    )
    award, = _awards(conn, gatehouse)
    assert (award["report_url"], award["award_date"], award["award_amount"]) == (
        AUTHORITY, "2012-07-27", "$312,500.00",
    )
    assert len(_bids(conn, "RSD12-86")) == 8
    assert _bids(conn, "RSD12-86")[3]["bid_price"] == "248,387.40"
    assert _awards(conn, "RSD12-86")[0]["award_amount"] == "$248,387.40"
    assert _call(conn, "RSD12-86")["closing_date"] is None


def test_2012_qualifications_do_not_promote_document_requests_or_duplicate_tenders(conn, books):
    review.import_year(conn, books, year=2012)
    for url, ref, ad, closed, applied, passed, end in (
        (f"{EXECUTIVE}#page=257", "PMO12-05", "2012-04-27", "2012-05-03", 7, 7, "2012-05-24"),
        (f"{AUTHORITY}#page=256", "PMO12-07", "2012-05-25", "2012-05-30", 14, 9, "2012-07-05"),
    ):
        call = _call(conn, url)
        assert (call["posted_date"], call["closing_date"]) == (ad, closed)
        applicants = _bids(conn, url)
        assert len(applicants) == applied
        assert sum(b["result_stage"] == "Prequalification passed" for b in applicants) == passed
        assert all(b["bid_price"] is None and b["status"] == "not_stated" for b in applicants)
        assert not _awards(conn, url)
        assert _call(conn, ref)["posted_date"] is None and _call(conn, ref)["closing_date"] == end
        assert len(_bids(conn, ref)) == 6 and len(_awards(conn, ref)) == 1
    assert not _call(conn, "PMO12-06")  # T p. 4 repeats A125/12's PMO12-07 prices.
    assert _awards(conn, "PMO12-07")[0]["award_amount"] == "$1,271,440.00"


def test_2012_august_decisions_and_insulation_option(conn, books):
    review.import_year(conn, books, year=2012)
    for page, count, passed, number, tenders in (
        (384, 11, 8, 77, 3), (380, 11, 10, 94, 5), (389, 12, 11, 95, 11),
    ):
        key = f"{EXECUTIVE}#page={page}"
        applicants = _bids(conn, key)
        assert len(applicants) == count and not _awards(conn, key)
        assert sum(a["result_stage"] == "Prequalification passed" for a in applicants) == passed
        ref = f"RSD12-{number}"
        assert _call(conn, ref)["closing_date"] == "2012-07-26"
        assert len({b["bidder_name_raw"] for b in _bids(conn, ref)}) == tenders
        decision = _awards(conn, ref)[0]
        assert (decision["report_url"], decision["award_date"]) == (EXECUTIVE, "2012-08-10")
    assert _bids(conn, "RSD12-77")[-1]["bid_price"] == "$1,091,760.00"
    assert _awards(conn, "RSD12-77")[0]["award_amount"] == "$422,807.11"
    heart = _bids(conn, "RSD12-94")
    assert heart[0]["bid_price"] == "$826,908.25" and heart[0]["report_url"] == EXECUTIVE
    assert heart[-1]["status"] == "disqualified" and heart[-1]["bid_price"] == "586,000.00"
    assert heart[-1]["report_url"] == OPENING
    roof = _bids(conn, "RSD12-95")
    assert len(roof) == 14
    assert all(b["report_url"] == EXECUTIVE and b["lot"] == "Base" for b in roof[:11])
    assert all(b["report_url"] == AUTHORITY and b["lot"] == "With insulation" for b in roof[11:])
    assert [b["bid_price"] for b in roof[11:]] == ["$149,240.00", "$167,638.00", "$174,000.00"]
    original, extension = _awards(conn, "RSD12-95")
    assert original["award_amount"] == "$107,140.00"
    assert (extension["award_amount"], extension["award_date"], extension["report_url"]) == (
        "$42,100.00", "2012-09-28", AUTHORITY,
    )


def test_2012_reviewed_fees_contingency_and_an_undated_change(conn, books):
    review.import_year(conn, books, year=2012)
    assert _call(conn, "PMO12-09")["closing_date"] == "2012-08-09"
    fees = _bids(conn, "PMO12-09")
    assert len(fees) == 8 and all(b["status"] == "compliant" and b["report_url"] == EXECUTIVE for b in fees)
    assert fees[5]["bidder_name_raw"] == "AECOM" and fees[5]["bid_price"] == "$164,600.00"
    assert _awards(conn, "PMO12-09")[0]["award_amount"] == "$144,561.00"
    price = _bids(conn, "RSD12-136")[0]
    assert price["bid_price"] == "$117,332.00" and "10% contingency" in price["price_header"]
    assert _awards(conn, "RSD12-136")[0]["award_amount"] == "$118,000.00"
    original, extra = _awards(conn, "RSD12-108")
    assert (original["award_date"], original["report_url"]) == ("2012-09-07", EXECUTIVE)
    assert (extra["award_amount"], extra["award_date"], extra["report_url"]) == ("$27,370.00", None, AUTHORITY)
    assert len(_bids(conn, "RSD12-108")) == 4
    assert all(b["report_url"] == OPENING for b in _bids(conn, "RSD12-108"))


def test_2012_west_breakwater_numbered_columns_and_two_schedule_matches(conn, books):
    review.import_year(conn, books, year=2012)
    for number, prices in zip((116, 117, 118, 119, 120, 121, 122, 123, 125), (3, 4, 3, 3, 3, 2, 6, 9, 8)):
        ref = f"RSD12-{number}"
        bids = _bids(conn, ref)
        assert len(bids) == prices and all(b["bid_price_numeric"] and b["lot"] is None for b in bids)
        voted = number in (116, 117, 119, 122, 123)
        assert _call(conn, ref)["posted_date"] == ("2012-09-01" if voted else None)
        if number in (121, 125):
            assert not _awards(conn, ref)
        else:
            award, = _awards(conn, ref)
            assert award["report_url"] == AUTHORITY
            assert award["award_date"] == ("2012-10-26" if voted else None)
    assert not _call(conn, "RSD12-124")
    assert _bids(conn, "RSD12-116")[-1]["bid_price"] == "$281,350.00"
    assert _bids(conn, "RSD12-119")[0]["bid_price"] == "113,300.00"
    assert _awards(conn, "RSD12-120")[0]["award_amount"] == "10,110.00"


def test_2012_fee_proposals_and_subsequent_approval(conn, books):
    review.import_year(conn, books, year=2012)
    key = f"{AUTHORITY}#page=398"
    applicants = _bids(conn, key)
    assert len(applicants) == 10 and sum(b["result_stage"] == "Prequalification passed" for b in applicants) == 3
    assert _call(conn, key)["posted_date"] == "2012-08-03" and _call(conn, key)["closing_date"] == "2012-08-17"
    assert _call(conn, "PMO12-11")["posted_date"] is None
    assert [b["bid_price"] for b in _bids(conn, "PMO12-11")] == ["$156,360.00", "$115,720.00", "$114,215.00"]
    swan = _bids(conn, "PMO12-13")
    assert len(swan) == 10 and all(b["report_url"] == EXECUTIVE for b in swan[:9])
    assert (swan[-1]["bidder_name_raw"], swan[-1]["report_url"], swan[-1]["status"]) == (
        "Sustainable TO", OPENING, "not_stated",
    )
    assert _call(conn, "PMO12-13")["closing_date"] is None
    assert _awards(conn, "PMO12-13")[0]["award_date"] == "2012-12-07"
    assert len(_bids(conn, "PMO12-17")) == 2
    assert _bids(conn, "PMO12-17")[0]["bid_price"] == "$573,430.00"
    assert _awards(conn, "PMO12-17")[0]["award_amount"] == "$592,430.00"


def test_2012_january_openings_and_annual_limits(conn, books):
    review.import_year(conn, books, year=2012)
    for n, size in ((101, 9), (137, 7), (141, 8), (179, 5), (180, 4), (181, 3), (161, 5)):
        bids = _bids(conn, f"RSD12-{n}")
        assert len(bids) == size and all(b["report_url"] == OPENING for b in bids)
    assert _call(conn, "RSD12-180")["posted_date"] == "2012-12-18"
    assert _call(conn, "RSD12-181")["posted_date"] is None
    assert _awards(conn, "RSD12-181")[0]["award_date"] == "2013-01-25"
    assert _awards(conn, "RSD12-180")[0]["award_date"] == "2013-02-01"
    assert _awards(conn, "RSD12-161")[0]["supplier_name_raw"] == "TGB Landscape Inc."
    assert _bids(conn, "RSD12-161")[-1]["bidder_name_raw"] == "TBG Landscape Inc."
    assert _awards(conn, "RSD12-161")[0]["report_url"] == NEXT_AUTHORITY
    original, change = _awards(conn, "RSD12-179")
    assert (original["award_amount"], change["award_amount"]) == ("71,910.00", "16,779.00")
    assert original["award_date"] is change["award_date"] is None
    assert original["report_url"] == change["report_url"] == NEXT_AUTHORITY
    assert not _call(conn, "RSD12-159")  # 2013 comparison.
    assert not _call(conn, "RSD13-01")


def test_2012_report_comparisons_declines_and_cao_approval(conn, books):
    review.import_year(conn, books, year=2012)
    lakeview = _call(conn, "PMO12-1")
    assert (lakeview["posted_date"], lakeview["closing_date"]) == ("2012-01-13", "2012-02-10")
    bids = _bids(conn, "PMO12-1")
    assert len(bids) == 5 and bids[0]["status"] == "non_compliant"
    assert bids[1]["bid_price"] == "$884,765.50"
    assert _awards(conn, "PMO12-1")[0]["award_amount"] == "$862,865.50"
    assert len(_bids(conn, "RSD12-03")) == 9
    assert _bids(conn, "RSD12-03")[0]["bid_price"] == "$141,000.00"
    assert _call(conn, "RSD12-03")["closing_date"] is None
    assert _call(conn, "RSD12-91")["closing_date"] == "2012-07-13"
    assert len(_bids(conn, "RSD12-91")) == 3
    study = f"{EXECUTIVE}#page=94"
    assert len(_bids(conn, study)) == 3 and _call(conn, study)["closing_date"] is None
    assert _awards(conn, study)[0]["award_date"] == "2012-04-13"
    filming = f"{EXECUTIVE}#page=96"
    assert [b["bid_price"] for b in _bids(conn, filming)] == ["$11,040.00", "$20,800.00", "$7,360.00"]
    winner, = _awards(conn, filming)
    assert (winner["supplier_name_raw"], winner["award_date"]) == ("Images Made Real", "2012-03-23")


def test_2012_office_procurements_record_the_printed_periods_and_terms(conn, books):
    review.import_year(conn, books, year=2012)
    storage = _bids(conn, "CAO12-01")
    assert len(storage) == 3 and all("per year" in b["price_header"] for b in storage)
    assert _call(conn, "CAO12-01")["closing_date"] == "2012-07-26"
    assert storage[1]["bid_price"] == "$15,440.99"
    assert _awards(conn, "CAO12-01")[0]["award_amount"] == "$100,000.00"
    clothes = _bids(conn, "CAO12-02")
    assert [b["status"] for b in clothes] == ["non_compliant", "not_stated", "non_compliant", "compliant"]
    assert clothes[-1]["bid_price"] == "124,910.95" and clothes[-1]["report_url"] == EXECUTIVE
    decision, = _awards(conn, "CAO12-02")
    assert (decision["report_url"], decision["award_amount"], decision["award_date"]) == (
        AUTHORITY, "$125,000/year", "2012-09-28",
    )
    copier = f"{AUTHORITY}#page=427"
    assert [b["bid_price"] for b in _bids(conn, copier)] == ["$238,752.00", "$251,520.00"]
    assert all(b["report_url"] == EXECUTIVE and b["hst_basis"] is None for b in _bids(conn, copier))
    assert _awards(conn, copier)[0]["supplier_name_raw"] == "Xerox Canada"


def test_2012_awards_with_limited_competition_and_separate_repair_change(conn, books):
    review.import_year(conn, books, year=2012)
    for ref, amount in (("ECO12-01", "$190,000.00"), ("PMO12-14", "$65,300.00")):
        assert not _bids(conn, ref)
        assert _awards(conn, ref)[0]["award_amount"] == amount
    park = f"{AUTHORITY}#page=400"
    proposal, = _bids(conn, park)
    assert proposal["bid_price"] is None and proposal["bidder_name_raw"] == "Lighthouse Sustainable Building Centre"
    assert _awards(conn, park)[0]["award_amount"] == "$103,662.00"
    assert len(_bids(conn, "RSD12-151")) == 3
    fence = f"{EXECUTIVE}#page=674"
    assert len(_bids(conn, fence)) == 3
    assert _awards(conn, fence)[0]["award_date"] == "2012-11-14"
    original, change = _awards(conn, "RSD12-158")
    assert (original["report_url"], original["award_amount"], original["award_date"]) == (AUTHORITY, "53,952.66", None)
    assert (change["report_url"], change["award_amount"], change["award_date"]) == (
        EXECUTIVE, "$44,000.00", "2013-02-01",
    )
    assert not _bids(conn, "RSD12-158")


def test_2012_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-2012"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 49, "agency_bid": 270, "agency_award": 45}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 270 and all(b["supplier_id"] for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 204
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 267
    assert Counter(b["result_stage"] for b in bids if b["bid_price"] is None) == {
        "Prequalification": 17, "Prequalification passed": 48, "Proposal submissions": 1,
    }
    assert _awards(conn, "CAO12-02")[0]["award_amount_numeric"] is None
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 4


@pytest.mark.parametrize("doc", ["1026036", "1026055", "426415", "1026074"])
def test_2012_check_each_book_before_import(conn, books, doc):
    entry = review._minute_books("trca_history_2012.toml")["documents"][doc]
    (books / "agencies" / "trca_history" / (entry["sha256"] + ".pdf")).write_bytes(b"changed")
    with pytest.raises(ValueError, match="hash mismatch"):
        review.import_year(conn, books, year=2012)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

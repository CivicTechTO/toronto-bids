"""The 2011 TRCA openings, separate qualification outcomes and signed decisions."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(421563)
EXECUTIVE = review._url(422046)
OPENING = review._url(426330)
NEXT_AUTHORITY = review._url(1026036)
NEXT_EXECUTIVE = review._url(1026055)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_2011.toml"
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


def test_2011_backhoe_hourly_rates_and_next_year_extension(conn, books):
    review.import_year(conn, books, year=2011)
    ref = "RSD11-13"
    bids = _bids(conn, ref)
    assert [b["bid_price"] for b in bids] == ["$94.00", "$124.00", "$149.50", "$150.00"]
    assert all(b["report_url"] == EXECUTIVE and "Hourly" in b["price_header"] for b in bids)
    assert _call(conn, ref)["closing_date"] is None
    initial, extension = _awards(conn, ref)
    assert (initial["award_amount"], initial["report_url"], initial["award_date"]) == (
        "$135,000.00", EXECUTIVE, "2011-04-08",
    )
    assert (extension["award_amount"], extension["report_url"], extension["award_date"]) == (
        "$190,000.00", NEXT_EXECUTIVE, "2012-04-13",
    )


def test_2011_kortright_qualification_evaluation_and_opening_tax_labels(conn, books):
    review.import_year(conn, books, year=2011)
    key = f"{AUTHORITY}#page=121"
    assert _call(conn, key)["posted_date"] == "2011-02-01" and _call(conn, key)["closing_date"] is None
    applicants = _bids(conn, key)
    assert len(applicants) == 25 and sum(b["result_stage"] == "Prequalification passed" for b in applicants) == 9
    assert all(b["bid_price"] is None and b["hst_basis"] is None for b in applicants)
    ref = f"{AUTHORITY}#page=119"
    assert _call(conn, ref)["posted_date"] is None and _call(conn, ref)["closing_date"] == "2011-03-11"
    bids = _bids(conn, ref)
    assert len(bids) == 8 and all("Ledcor" not in b["bidder_name_raw"] for b in bids)
    assert all(b["report_url"] == AUTHORITY and b["hst_basis"] == "excluding" for b in bids[:5])
    assert bids[4]["bid_price"] == "$961,598.00"
    assert all(b["report_url"] == OPENING and b["status"] == "disqualified" for b in bids[5:])
    assert [(b["bid_price"], b["hst_basis"]) for b in bids[5:]] == [
        ("$1,231,700.00", "including"), ("$899,300.00 + HST", "excluding"), ("$1,240,740.00", "including"),
    ]
    assert (bids[6]["bid_price_numeric"], bids[6]["price_header"]) == (
        899_300.0, "Total tender amount (including HST), cell says + HST",
    )
    assert _awards(conn, ref)[0]["award_amount"] == "$961,598.00"


def test_2011_meadowcliffe_separate_columns_and_port_union_contingency(conn, books):
    review.import_year(conn, books, year=2011)
    for n, count, amount in ((26, 6, "$395,000.00"), (28, 6, "76,500.00"), (29, 7, "$116,250.00")):
        ref = f"RSD11-{n}"
        bids = _bids(conn, ref)
        assert len(bids) == count and all(b["lot"] is None and b["bid_price_numeric"] for b in bids)
        assert all(b["hst_basis"] == (None if n == 28 else "excluding") for b in bids)
        assert _call(conn, ref)["posted_date"] == (None if n == 28 else "2011-04-18")
        award, = _awards(conn, ref)
        assert award["award_amount"] == amount and award["report_url"] == AUTHORITY
        assert award["award_date"] == (None if n == 28 else "2011-06-24")
    assert _bids(conn, "RSD11-26")[2]["bid_price"] == "$623,700.00"
    assert len(_bids(conn, "RSD11-38")) == 7 and _bids(conn, "RSD11-38")[0]["bid_price"] == "$168,485.00"
    assert _awards(conn, "RSD11-38")[0]["award_amount"] == "$153,485.00"


def test_2011_equipment_prices_primary_and_conditional_backup(conn, books):
    review.import_year(conn, books, year=2011)
    ref = "RSD11-25"
    bids = _bids(conn, ref)
    assert sorted(Counter(b["bidder_name_raw"] for b in bids).values()) == [1, 1, 8, 11, 15]
    assert len({b["lot"] for b in bids}) == 15
    assert all(b["bid_price_numeric"] and b["status"] == "not_stated" for b in bids)
    assert [b["bid_price"] for b in bids if b["lot"] == "Hydraulic backhoe crawler mounted, long arm"] == ["$118.50"]
    initial, extension = _awards(conn, ref)
    assert initial["supplier_name_raw"] == "Sartor and Susin Limited" and initial["award_amount"] is None
    assert initial["report_url"] == AUTHORITY and initial["award_date"] == "2011-07-29"
    assert (extension["award_amount"], extension["report_url"], extension["award_date"]) == (
        "$3,200,000", NEXT_AUTHORITY, "2012-07-27",
    )


def test_2011_schedule_b_ambiguous_awards_and_addendum_review(conn, books):
    review.import_year(conn, books, year=2011)
    software = f"{OPENING}#page=6"
    assert len(_bids(conn, software)) == 6 and all(b["hst_basis"] is None for b in _bids(conn, software))
    assert len(_bids(conn, "PMO11-06")) == 3
    assert not _awards(conn, software) and not _awards(conn, "PMO11-06")
    garden = _bids(conn, "RSD11-49")
    assert len(garden) == 6 and _call(conn, "RSD11-49")["closing_date"] == "2011-07-14"
    assert garden[4]["status"] == "disqualified" and garden[4]["bid_price"] is None
    original, extra = _awards(conn, "RSD11-49")
    assert (original["award_amount"], extra["award_amount"], extra["award_date"]) == (
        "$416,256.50", "$134,993.75", "2012-01-06",
    )
    bay = _bids(conn, "RSD11-43")
    assert len(bay) == 9 and bay[0]["status"] == "disqualified" and bay[0]["bid_price"] == "$271,200.00"
    assert _awards(conn, "RSD11-43")[0]["award_amount"] == "$313,000.00"
    assert not _call(conn, "RSD10-43")


def test_2011_reviewed_ravine_totals_and_extra_bridge(conn, books):
    review.import_year(conn, books, year=2011)
    for ref, size, price in (
        ("RSD11-34", 3, "$869,000.00"), ("RSD11-45", 2, "$127,435.32"),
        ("RSD11-46", 7, "$787,390.00"), ("RSD11-56", 7, "$615,414.00"),
    ):
        assert _call(conn, ref)["posted_date"] == "2011-06-30"
        bids = _bids(conn, ref)
        assert len(bids) == size and all(b["report_url"] == AUTHORITY and b["lot"] is None for b in bids)
        assert next(b for b in bids if b["status"] == "compliant")["bid_price"] == price
        assert _awards(conn, ref)[0]["award_amount"] == price
    original, addition = _awards(conn, "RSD11-56")
    assert original["award_date"] == "2011-07-29"
    assert (addition["award_date"], addition["report_url"], addition["award_amount"]) == (
        "2012-04-27", NEXT_AUTHORITY, "$197,440.08",
    )


def test_2011_tommy_thompson_passed_late_and_no_bid(conn, books):
    review.import_year(conn, books, year=2011)
    key = f"{AUTHORITY}#page=481"
    assert (_call(conn, key)["posted_date"], _call(conn, key)["closing_date"]) == ("2011-06-15", "2011-06-22")
    applicants = _bids(conn, key)
    assert len(applicants) == 8 and sum(b["result_stage"] == "Prequalification passed" for b in applicants) == 6
    bids = _bids(conn, "RSD11-58")
    assert _call(conn, "RSD11-58")["closing_date"] == "2011-07-25"
    assert len(bids) == 5 and all(b["hst_basis"] == "excluding" for b in bids[:4])
    assert bids[0]["bid_price"] == "$1,860,075.00"
    assert (bids[4]["report_url"], bids[4]["status"], bids[4]["bid_price"]) == (OPENING, "disqualified", None)


def test_2011_gabion_dredging_and_stone_approvals(conn, books):
    review.import_year(conn, books, year=2011)
    references = (
        ("PMO11-05", 3, "$173,875.00", EXECUTIVE, "2011-08-05"),
        ("PMO11-07", 2, "13,450.00", AUTHORITY, None),
        ("RSD11-47", 2, "$185,815.00", AUTHORITY, "2011-09-30"),
        ("RSD11-48", 2, "$182,960.00", EXECUTIVE, "2011-09-09"),
        ("RSD11-61", 5, "$373,750.00", AUTHORITY, "2011-09-30"),
        ("RSD11-62", 3, "$217,500.00", AUTHORITY, "2011-09-30"),
        ("RSD11-68", 5, "$109,000.00", EXECUTIVE, "2011-09-09"),
        ("RSD11-60", 3, "$106,810.00", AUTHORITY, "2011-09-30"),
    )
    for ref, size, amount, book, date in references:
        bids = _bids(conn, ref)
        assert len(bids) == size and all(b["bid_price_numeric"] and not b["lot"] for b in bids)
        award, = _awards(conn, ref)
        assert (award["award_amount"], award["report_url"], award["award_date"]) == (amount, book, date)
    assert _call(conn, "PMO11-07")["posted_date"] is None and _bids(conn, "PMO11-07")[1]["report_url"] == OPENING
    assert _bids(conn, "RSD11-68")[0]["bid_price"] == "$109,000.00"
    assert _call(conn, "RSD11-60")["closing_date"] == "2011-09-08"
    assert _bids(conn, "RSD11-60")[1]["bid_price"] == "$106,810.00"


def test_2011_troutbrooke_separate_offsite_disposal_openings(conn, books):
    review.import_year(conn, books, year=2011)
    assert len(_bids(conn, "RSD11-67")) == 3 and not _awards(conn, "RSD11-67")
    for n in (70, 80):
        ref = f"RSD11-{n}"
        bids = _bids(conn, ref)
        assert len(bids) == 4 and bids[1]["bidder_name_raw"] == "TBG Landscape"
        assert all(b["report_url"] == OPENING for b in bids)
        assert not _awards(conn, ref) and _call(conn, ref)["posted_date"] is None
    bids = _bids(conn, "RSD11-81")
    assert len(bids) == 4 and all(b["report_url"] == EXECUTIVE for b in bids)
    assert (bids[2]["bidder_name_raw"], bids[2]["bid_price"]) == ("The Beach Gardener", "$255,515.81")
    assert _awards(conn, "RSD11-81")[0]["award_amount"] == "$166,750.00"


def test_2011_annual_summaries_and_january_tenders(conn, books):
    review.import_year(conn, books, year=2011)
    for ref, n, amount in (("RSD11-79", 3, "72,678.95"), ("RSD11-84", 4, "58,125.00")):
        assert len(_bids(conn, ref)) == n and _bids(conn, ref)[0]["report_url"] == OPENING
        award, = _awards(conn, ref)
        assert award["award_date"] is None and award["award_amount"] == amount
    assert len(_bids(conn, "RSD11-83")) == 2 and len(_bids(conn, "RSD11-85")) == 7
    assert _call(conn, "RSD11-119")["closing_date"] == "2012-01-12"
    assert len(_bids(conn, "RSD11-119")) == 6 and _awards(conn, "RSD11-119")[0]["award_date"] == "2012-01-27"
    stairs = _call(conn, "CL11-01")
    assert (stairs["posted_date"], stairs["closing_date"]) == ("2011-12-08", "2012-01-04")
    bids = _bids(conn, "CL11-01")
    assert Counter(b["status"] for b in bids) == {"compliant": 10, "non_compliant": 1}
    assert bids[9]["bidder_name_raw"] == "GMP Contracting" and bids[9]["status"] == "non_compliant"
    assert _awards(conn, "CL11-01")[0]["award_amount"] == "$238,840.00"
    assert not _call(conn, "RSD12-03")


def test_2011_security_scope_roster_and_unit_rates(conn, books):
    review.import_year(conn, books, year=2011)
    security = f"{AUTHORITY}#page=129"
    bids = _bids(conn, security)
    assert Counter(b["lot"] for b in bids) == {"Principal": 4, "Seasonal": 3}
    assert {b["lot"] for b in bids if b["bidder_name_raw"] == "Reilly Security"} == {"Principal"}
    assert all(b["report_url"] == EXECUTIVE for b in bids)
    assert _awards(conn, security)[0]["award_amount"] is None
    roster = f"{EXECUTIVE}#page=74"
    assert len(_bids(conn, roster)) == 12 and all(not b["bid_price"] for b in _bids(conn, roster))
    assert {a["supplier_name_raw"] for a in _awards(conn, roster)} == {
        "Agviro Inc.", "Energy Solutions Global Inc.", "Stantec Consulting Ltd.",
    }
    language = f"{EXECUTIVE}#page=76"
    rates = _bids(conn, language)
    assert len(rates) == 9 and all(b["hst_basis"] is None for b in rates)
    assert [b["bid_price"] for b in rates if b["lot"] == "Specialized language"] == ["0.24", "0.29", "0.27"]
    assert _awards(conn, language)[0]["award_amount"] == "$40,000"


def test_2011_reported_totals_and_dam_deadline(conn, books):
    review.import_year(conn, books, year=2011)
    park = f"{AUTHORITY}#page=164"
    assert len(_bids(conn, park)) == 3 and _bids(conn, park)[0]["bid_price"] == "$92,009"
    assert _awards(conn, park)[0]["award_amount"] == "$132,059.50"
    lab = f"{EXECUTIVE}#page=141"
    assert [b["bid_price"] for b in _bids(conn, lab)] == ["$58,075.00", "$61,000.00", "$46,500.00"]
    assert _awards(conn, lab)[0]["award_amount"] == "$61,000.00"
    dam = f"{EXECUTIVE}#page=714"
    assert _call(conn, dam)["posted_date"] == "2011-09-22" and _call(conn, dam)["closing_date"] is None
    assert len(_bids(conn, dam)) == 4 and _awards(conn, dam)[0]["award_date"] == "2012-01-13"
    assert _awards(conn, dam)[0]["award_amount"] == "$125,120.00"


def test_2011_cao_approvals_keep_charges_and_contract_awards_distinct(conn, books):
    review.import_year(conn, books, year=2011)
    for key, count, amount, day in (
        ("FM2010-01", 3, "$14,054.28", "2011-03-08"),
        (154, 4, "$9,750", "2011-03-22"),
        (156, 6, "$20,000", "2011-03-22"),
        (486, 3, "$14,864.00", "2011-08-05"),
        (566, 3, "$35,932.00", "2011-09-16"),
        (733, 4, "$15,680.00", "2011-11-30"),
        (735, 7, "$24,163.65", "2011-12-12"),
    ):
        ref = f"{EXECUTIVE}#page={key}" if isinstance(key, int) else key
        assert len(_bids(conn, ref)) == count
        decision, = _awards(conn, ref)
        assert (decision["award_amount"], decision["award_date"]) == (amount, day)
    feed = _bids(conn, f"{EXECUTIVE}#page=156")
    assert len({b["lot"] for b in feed}) == 3 and all(b["hst_basis"] is None for b in feed)
    assert _bids(conn, f"{EXECUTIVE}#page=486")[-1]["bid_price"] == "$14,867.00"
    roof = _bids(conn, f"{EXECUTIVE}#page=733")
    assert [b["status"] for b in roof].count("disqualified") == 2
    assert all(b["bid_price"] is None for b in roof[1:3])
    language = f"{EXECUTIVE}#page=735"
    assert _bids(conn, language)[4]["bidder_name_raw"] == "Renaud Expertise Incorporated"
    assert _awards(conn, language)[0]["supplier_name_raw"] == "Renaud Enterprise Inc."


def test_2011_laboratory_annual_amount_and_named_extension(conn, books):
    review.import_year(conn, books, year=2011)
    ref = "RSD-11-17"
    assert not _bids(conn, ref) and not _call(conn, "RSD11-17")
    original, extension = _awards(conn, ref)
    assert original["supplier_name_raw"] == extension["supplier_name_raw"] == "AGAT Laboratories"
    assert (original["award_date"], original["report_url"], original["award_amount"]) == (None, AUTHORITY, "75,730.00")
    assert (extension["award_date"], extension["report_url"], extension["award_amount"]) == (
        "2012-06-01", NEXT_EXECUTIVE, "$75,730.00",
    )


def test_2011_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-2011"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 50, "agency_bid": 296, "agency_award": 50}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 296 and all(b["supplier_id"] for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 247
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 252
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 5


@pytest.mark.parametrize("doc", ["421563", "422046", "426330", "1026036", "1026055"])
def test_2011_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_2011.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=2011)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

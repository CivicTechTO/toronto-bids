"""TRCA 2014 competitions, separate applications and approved changes."""

import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(1327312)
EXECUTIVE = review._url(1327362)
SUMMARY = review._url(1328270)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_2014.toml"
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


def test_2014_books_load_independently_and_preserve_identifiers(conn, books):
    slug, load = _reviewed_collections()["trca-2014"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 58, "agency_bid": 235, "agency_award": 62}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 235 and all(b["supplier_id"] for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 208
    assert sum(b["status"] == "disqualified" for b in bids) == 5
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 4
    assert not _call(conn, "10000128")  # Existing clothing import.


def test_2014_qualifications_and_tenders_remain_separate(conn, books):
    review.import_year(conn, books, year=2014)
    for page, n, date in ((37, 5, "2014-01-24"), (217, 4, "2014-03-28")):
        key = f"{AUTHORITY}#page={page}"
        assert _call(conn, key)["posted_date"] == date and not _awards(conn, key)
        rows = _bids(conn, key)
        assert len(rows) == n and all(r["report_url"] == AUTHORITY for r in rows)
        assert all(r["result_stage"] == "Prequalification passed"
                   and r["status"] == "not_stated" and r["bid_price"] is None for r in rows)
    assert _call(conn, AUTHORITY + "#page=37")["closing_date"] == "2014-02-07"
    assert _call(conn, "RSD#14-09")["posted_date"] is None
    assert _call(conn, "RSD#14-09")["closing_date"] == "2014-03-10"
    solar = _bids(conn, "RSD#14-09")
    assert [b["bidder_name_raw"] for b in solar] == [
        "Bluewater Energy", "Essex Energy", "RESCo Energy", "RESCo Energy"]
    assert [(b["lot"], b["bid_price"]) for b in solar[2:]] == [
        ("Option 1", "$206,672.40"), ("Option 2 – microinverters", "$217,496.15")]
    assert _awards(conn, "RSD#14-09")[0]["award_amount"] == solar[-1]["bid_price"]
    assert [b["bidder_name_raw"] for b in _bids(conn, "RSD14-47")] == [
        "Ellisdon", "McPherson-Andrews Contracting Ltd."]
    assert not _call(conn, AUTHORITY + "#page=41")  # Mixed 2013 qualifications.
    assert [b["status"] for b in _bids(conn, "PMO14-03")][-2:] == ["disqualified"] * 2


def test_2014_six_area_contracts_keep_distinct_prices_and_decisions(conn, books):
    review.import_year(conn, books, year=2014)
    for area, count in zip("EFGHIJ", [4, 3, 3, 4, 4, 4]):
        key = "RSD14-03 - AREA " + area
        assert _call(conn, key)["posted_date"] == "2014-01-22"
        bids = _bids(conn, key)
        assert len(bids) == count and all(b["report_url"] == EXECUTIVE for b in bids)
        assert all(b["hst_basis"] == ("excluding" if area == "I" else None) for b in bids)
        award, = _awards(conn, key)
        assert award["report_url"] == (AUTHORITY if area == "I" else EXECUTIVE)
        assert award["award_date"] == ("2014-03-28" if area == "I" else "2014-03-07")
        if area in "EH":
            assert bids[-1]["bidder_name_raw"] == "Cole Eng. & Soil Eng."
            assert award["supplier_name_raw"] == "Cole Engineering"
        if area in "IJ":
            assert bids[-1]["bidder_name_raw"] == "Soil Probe" and bids[-1]["status"] == "non_compliant"
    assert not _call(conn, "RSD14-03")


def test_2014_separate_prices_under_a_single_approval(conn, books):
    review.import_year(conn, books, year=2014)
    ref = "RSD14-42 AND RSD14-48"
    bids = _bids(conn, ref)
    assert [r["lot"] for r in bids] == ["West Breakwater", "East Breakwater"] * 7
    assert [r["bid_price"] for r in bids[:2]] == ["$744,931.52", "$814,042.41"]
    award, = _awards(conn, ref)
    assert award["award_amount_numeric"] == 1558973.93
    security = AUTHORITY + "#page=230"
    assert [(r["lot"], r["bid_price"]) for r in _bids(conn, security)] == [
        ("Seasonal security", "$68,272.56"), ("Annual security", "$172,704.00"),
        ("Annual security", "$113,026.44")]
    assert all(r["report_url"] == EXECUTIVE for r in _bids(conn, security))
    award, = _awards(conn, security)
    assert award["award_amount"] == "$722,929.68" and award["award_date"] == "2014-05-23"
    for ref, amount in (("10000107", "$111,898.00"), ("10000108", "$240,040.00")):
        bids = _bids(conn, ref)
        assert len(bids) == 6 and len({r["bidder_name_raw"] for r in bids}) == 3
        assert len({r["lot"] for r in bids}) == 2
        assert bids[-1]["bid_price"] == amount == _awards(conn, ref)[0]["award_amount"]


def test_2014_keeps_printed_prices_and_excludes_conflicting_submissions(conn, books):
    review.import_year(conn, books, year=2014)
    paving = _bids(conn, "RSD14-02")
    assert len(paving) == 11 and "Ashland Paving" not in {r["bidder_name_raw"] for r in paving}
    assert _bids(conn, "RSD14-49")[0]["bid_price"] == "$29,951.49"
    assert _awards(conn, "RSD14-49")[0]["award_amount"] == "$119,805.80"
    assert _bids(conn, "RSD14-123")[0]["bid_price_numeric"] == 394730
    award, = _awards(conn, "RSD14-123")
    assert award["award_amount"] == "$394,730.00.00" and award["award_amount_numeric"] is None
    assert _bids(conn, "10000039")[0]["bid_price_numeric"] == 427579
    assert _awards(conn, "10000039")[0]["award_amount_numeric"] == 479879
    assert len(_bids(conn, "10000077")) == 1
    assert len(_bids(conn, "RSD14-146")) == 3
    assert _awards(conn, "RSD14-146")[0]["supplier_name_raw"] == "Roni Excavating"
    assert _awards(conn, "RSD14-141")[0]["supplier_name_raw"] == "Diamond Earthworks Corporation Limited"
    assert _bids(conn, "RSD14-182")[0]["bid_price_numeric"] == 181860
    assert _awards(conn, "RSD14-182")[0]["award_amount_numeric"] == 187500


def test_2014_keeps_original_awards_changes_and_tender_opening_separate(conn, books):
    review.import_year(conn, books, year=2014)
    for ref, first, date, source, change, changed in (
        ("RSD14-58", 44045, None, AUTHORITY, 21455, "2014-06-20"),
        ("RSD14-141", 81724.32, "2014-09-05", SUMMARY, 50582.92, "2014-09-19"),
        ("RSD13-133", 79100, "2014-05-29", EXECUTIVE, 26000, "2014-12-12"),
        ("PMO13-03", 70675, "2013-03-27", EXECUTIVE, 24000, "2014-12-12"),
        ("PMO14-07", 84000, None, SUMMARY, 12350, "2014-12-12"),
        ("RSD14-102", 23770, None, SUMMARY, 70000, "2014-12-03"),
    ):
        original, amendment = _awards(conn, ref)
        assert original["lot"] is None and amendment["lot"]
        assert original["report_url"] == source
        assert (original["award_amount_numeric"], original["award_date"]) == (first, date)
        assert (amendment["award_amount_numeric"], amendment["award_date"]) == (change, changed)
    design = _bids(conn, "PMO13-03")
    assert len(design) == 6 and all(b["report_url"] == review._url(1046313) for b in design)
    assert design[2]["status"] == "disqualified" and design[2]["bid_price"] is None
    assert design[-1]["bidder_name_raw"] == "+VG Architects" and design[-1]["bid_price"] == "$64,800.00"
    assert len(_bids(conn, "PMO14-05")) == 9
    for ref, count in (("PMO14-10", 11), ("PMO14-019", 2)):
        assert len(_bids(conn, ref)) == count
        assert _awards(conn, ref)[0]["award_date"] == "2014-12-04"
    assert _bids(conn, "PMO14-10")[-1]["status"] == "disqualified"


def test_2014_emergency_contracts_preserve_only_stated_outcomes(conn, books):
    review.import_year(conn, books, year=2014)
    for ref in ("RSD14-58", "RSD14-102", "10000114"):
        assert _awards(conn, ref) and not _bids(conn, ref)
    assert not _call(conn, "RSD14-140") and not _call(conn, "RSD14-220")
    for ref in ("RSD14-139", "RSD14-140A", "RSD14-191"):
        award, = _awards(conn, ref)
        winner, = _bids(conn, ref)
        assert award["award_date"] is None
        assert award["supplier_name_raw"] == winner["bidder_name_raw"]
        assert winner["bid_price"] is None and winner["status"] == "not_stated"
        assert winner["result_stage"] == (
            "Competitive award after rejection of lowest bid" if ref == "RSD14-191"
            else "Lowest bid contract, emergency CEO approval")


def test_2014_changed_opening_book_cannot_leave_partial_import(conn, books):
    entry = review._minute_books("trca_history_2014.toml")["documents"]["1046313"]
    (books / "agencies" / "trca_history" / (entry["sha256"] + ".pdf")).write_bytes(b"changed")
    with pytest.raises(ValueError, match="hash mismatch"):
        review.import_year(conn, books, year=2014)
    for table in ("agency_solicitation", "agency_bid", "agency_award", "background_pdf"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0

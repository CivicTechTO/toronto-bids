"""The 2013 TRCA openings, separate qualification outcomes and signed decisions."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import AgencyBid, AgencySolicitation, BackgroundPdf
from toronto_bids.sources import trca_review as review
from toronto_bids.store import db

AUTHORITY = review._url(1026074)
EXECUTIVE = review._url(1025737)
OPENING = review._url(1046313)
PORT = "RSD13-096"


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_2013.toml"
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


def test_2013_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-2013"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 64, "agency_bid": 481, "agency_award": 45}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 481 and all(b["supplier_id"] for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 457
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 370
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 4
    assert not _call(conn, "PMO13-03")  # 2014 collection with the later change.


def test_2013_cable_matrix_and_annual_award_limits(conn, books):
    review.import_year(conn, books, year=2013)
    for n in range(39, 53):
        ref = f"RSD13-{n:03}"
        bids = _bids(conn, ref)
        assert len(bids) == (8 if n < 46 else 7)
        assert ("Four Seasons Site" in {b["bidder_name_raw"] for b in bids}) == (n < 46)
        assert all(b["report_url"] == OPENING and b["bid_price"] and b["lot"] is None
                   and b["hst_basis"] == "excluding" for b in bids)
        assert bool(_awards(conn, ref)) == (n in (41, 44))
    assert _bids(conn, "RSD13-039")[-1]["bid_price"] == "$114,706.82"
    assert _bids(conn, "RSD13-052")[4]["bid_price"] == "$7,792.00"
    for ref, amount in (("RSD13-041", "14,406.00"), ("RSD13-044", "4,516.00")):
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount"]) == ("Langley Utilities", amount)
        assert award["report_url"] == AUTHORITY and award["award_date"] is None
    assert not _awards(conn, "RSD13-038")
    assert all(r["hst_basis"] is None for r in _bids(conn, "RSD13-037"))


def test_2013_hourly_rates_exclude_explicit_opening_no_bid(conn, books):
    review.import_year(conn, books, year=2013)
    bids = _bids(conn, "RSD13-01")
    assert len(bids) == 111
    assert sorted(Counter(b["bidder_name_raw"] for b in bids).values()) == [2, 11, 12, 12, 14, 15, 15, 15, 15]
    assert len({b["lot"] for b in bids}) == 15
    assert all(b["report_url"] == EXECUTIVE and b["hst_basis"] == "excluding" for b in bids)
    assert all(r["bid_price_numeric"] > 0 for r in bids)
    assert not any(r["bidder_name_raw"] == "TMI Contracting"
                   and r["lot"] == "Front end loader crawler mounted, 13,500 KG" for r in bids)
    awards = _awards(conn, "RSD13-01")
    assert {a["supplier_name_raw"] for a in awards} == {"TBG Landscape Inc.", "Sartor & Susin Ltd."}
    assert all(a["award_date"] == "2013-03-22" and a["report_url"] == AUTHORITY
               and a["award_amount"] is None for a in awards)
    reviewed = _bids(conn, "RSD13-036")
    assert len(reviewed) == 6 and all(b["report_url"] == EXECUTIVE for b in reviewed)
    assert [b["status"] for b in reviewed[:3]] == ["disqualified", "disqualified", "compliant"]
    assert [b["bid_price"] for b in reviewed] == [None, None, "$89.00", "$110.00", "$135.00", "$140.00"]


def test_2013_qualifications_and_later_tenders(conn, books):
    review.import_year(conn, books, year=2013)
    for source, page, count, posted, closed, ref, n, end in (
        (EXECUTIVE, 204, 9, "2013-04-10", "2013-04-24", "PMO13-04", 7, "2013-05-23"),
        (AUTHORITY, 455, 7, "2013-10-15", "2013-10-21", "PMO13-12", 5, "2013-11-08"),
        (AUTHORITY, 535, 6, "2013-09-20", None, "RSD#13-129", 2, "2013-12-19"),
    ):
        key = f"{source}#page={page}"
        assert _call(conn, key)["posted_date"] == posted and _call(conn, key)["closing_date"] == closed
        assert not _awards(conn, key)
        applicants = _bids(conn, key)
        assert len(applicants) == count and all(b["report_url"] == source for b in applicants)
        assert all(b["result_stage"] == "Prequalification passed"
                   and b["status"] == "not_stated" and b["bid_price"] is None for b in applicants)
        assert _call(conn, ref)["posted_date"] is None and _call(conn, ref)["closing_date"] == end
        assert len(_bids(conn, ref)) == n and len(_awards(conn, ref)) == 1
    assert _bids(conn, "PMO13-12")[0]["bid_price"] == "$452,321.00"
    assert _awards(conn, "PMO13-12")[0]["award_amount"] == "$462,321.00"


def test_2013_distinct_models_lots_and_scope_changes(conn, books):
    review.import_year(conn, books, year=2013)
    trucks = _bids(conn, "FM2013-02")
    assert _call(conn, "FM2013-02")["closing_date"] == "2013-02-22"
    assert len(trucks) == 5 and len({b["bidder_name_raw"] for b in trucks}) == 3
    assert all(b["hst_basis"] is None and b["lot"] for b in trucks)
    assert [r["status"] for r in trucks] == ["compliant"] * 2 + ["non_compliant"] * 3
    assert trucks[0]["bid_price"] == "$116,700.00"
    assert _awards(conn, "FM2013-02")[0]["award_amount"] == "$121,000.00"
    aggregate = _bids(conn, "RSD13-085")
    assert len(aggregate) == 8 and len({r["lot"] for r in aggregate}) == 2
    assert aggregate[0]["bidder_name_raw"] == aggregate[4]["bidder_name_raw"]
    assert aggregate[4]["bid_price"] == "$8,563.50"
    award, = _awards(conn, "RSD13-085")
    assert award["award_amount"] == aggregate[0]["bid_price"] == "$124,275.00"
    bids = _bids(conn, "RSD13-092")
    assert len(bids) == 6 and len({b["bidder_name_raw"] for b in bids}) == 3
    assert [b["lot"] for b in bids] == ["Original scope"] * 3 + ["Reduced scope"] * 3
    assert bids[1]["bid_price"] == "$787,973.60"
    assert bids[4]["result_stage"] == "Reduced scope comparison"
    assert bids[4]["bid_price"] == _awards(conn, "RSD13-092")[0]["award_amount"] == "$576,764.20"


def test_2013_decision_provenance_and_raw_prices(conn, books):
    review.import_year(conn, books, year=2013)
    for ref, first, day, change, changed, book in (
        ("RSD13-012", 177450, "2013-02-22", 68250, "2013-08-09", EXECUTIVE),
        ("RSD13-021", 152860, "2013-03-22", 148435, "2013-07-26", AUTHORITY),
    ):
        original, added = _awards(conn, ref)
        assert original["lot"] is None and original["report_url"] == AUTHORITY
        assert added["lot"] and added["report_url"] == book
        assert (original["award_amount_numeric"], original["award_date"]) == (first, day)
        assert (added["award_amount_numeric"], added["award_date"]) == (change, changed)
    for ref, source, amount in (("RSD13-080", AUTHORITY, 138244), ("RSD13-084", EXECUTIVE, 151750),
                                ("RSD13-091", EXECUTIVE, 277967)):
        assert all(b["report_url"] == source for b in _bids(conn, ref))
        assert _bids(conn, ref)[0]["bid_price_numeric"] == amount
    assert not _bids(conn, "RSD13-116") and _awards(conn, "RSD13-116")
    assert _bids(conn, "RSD13-158")[0]["bid_price_numeric"] == 162472.5
    award, = _awards(conn, "RSD13-158")
    assert award["award_amount"] == "$162,472.50.00" and award["award_amount_numeric"] is None
    assert award["award_date"] == "2014-01-17"
    assert _bids(conn, "RSD13-087")[1]["bid_price_numeric"] == 18561.5
    assert _awards(conn, "RSD13-087")[0]["award_amount_numeric"] == 16928
    assert _bids(conn, "FMS13-01")[-1]["bidder_name_raw"] == "WESA"
    assert _awards(conn, "FMS13-01")[0]["supplier_name_raw"] == "OEL-HydroSys, a BluMetric Company"
    for page, date, count in ((24, "2013-02-08", 3), (87, "2013-04-12", 2), (101, "2013-03-21", 2)):
        key = f"{EXECUTIVE}#page={page}"
        assert _awards(conn, key)[0]["award_date"] == date
        assert len(_bids(conn, key)) == count and all(b["report_url"] == EXECUTIVE for b in _bids(conn, key))


@pytest.fixture
def previous(conn, books):
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='trca'").fetchone()[0]
    digest = review._minute_books("trca_history_2013.toml")["documents"]["1046313"]["sha256"]
    db.upsert_row(conn, BackgroundPdf(OPENING, kind="trca_history", sha256=digest), overwrite=False)
    db.upsert_row(conn, AgencySolicitation(
        buyer, PORT, "Port Union Waterfront parking lot construction", source="trca_history",
    ), overwrite=False)
    for name, amount in (
        ("Four Seasons Site Development", "$70,000.00"), ("LocPav Construction Ltd.", "$69,900.00"),
        ("Lomco Contracting", "$87,980.00"), ("Mopal Construction", "$215,002.00"),
        ("Pacific Paving", "$94,950.00"), ("Serve Construction", "$118,200.00"),
    ):
        db.upsert_row(conn, AgencyBid(
            buyer, PORT, name, amount, report_url=OPENING, source="trca_history", hst_basis="excluding",
            price_header="Total tender amount (plus HST)", result_stage="Tender submissions", status="not_stated",
        ), overwrite=False)
    build_supplier_dimension(conn)
    return books


def test_2013_release_upgrade_preserves_opening_rows(conn, previous):
    ids = [(b["id"], b["supplier_id"]) for b in _bids(conn, PORT)]
    old_id = _call(conn, PORT)["id"]
    assert review.import_year(conn, previous, year=2013) == {
        "agency_solicitation": 63, "agency_bid": 475, "agency_award": 45}
    assert _call(conn, PORT)["id"] == old_id and _call(conn, PORT)["status"] == "awarded"
    bids = _bids(conn, PORT)
    assert [(b["id"], b["supplier_id"]) for b in bids] == ids
    assert all(b["result_stage"] == "Tender opening" and b["report_url"] == OPENING for b in bids)
    assert bids[1]["bidder_name_raw"] == "LocPav Construction Ltd." and bids[1]["bid_price"] == "69,900.00"
    award, = _awards(conn, PORT)
    assert award["supplier_name_raw"] == "Loc Pave Construction" and award["award_amount"] == "69,900.00"
    assert award["report_url"] == AUTHORITY and award["award_date"] is None
    assert not any(review.import_year(conn, previous, year=2013).values())


@pytest.mark.parametrize("edit", [
    "DELETE FROM agency_bid WHERE bidder_name_raw='Pacific Paving'",
    "UPDATE agency_bid SET lot='other' WHERE bidder_name_raw='Pacific Paving'",
    "UPDATE agency_bid SET report_url='other'",
    "UPDATE agency_bid SET bid_price_numeric=1",
    "UPDATE agency_bid SET result_stage='Tender opening'",
    "UPDATE agency_bid SET source='trca_board'",
    "INSERT INTO agency_bid(buyer_id, native_ref, bidder_name_raw, source) "
    "SELECT buyer_id, native_ref, 'another bidder', source FROM agency_solicitation",
    "INSERT INTO agency_solicitation(buyer_id, native_ref, title, source) "
    "SELECT buyer_id, 'RSD13-158', 'other title', source FROM agency_solicitation",
    "UPDATE agency_bid SET bid_price='$1.00'",
    "UPDATE agency_solicitation SET title='other'",
    "UPDATE background_pdf SET sha256='changed'",
    "DELETE FROM background_pdf",
])
def test_2013_release_upgrade_rejects_incomplete_or_drifted_opening(conn, previous, edit):
    conn.execute(edit)
    before = _bids(conn, PORT)
    with pytest.raises(ValueError, match="Conflicting reviewed"):
        review.import_year(conn, previous, year=2013)
    assert _bids(conn, PORT) == before and not _awards(conn, PORT)
    assert _call(conn, PORT)["status"] is None and not _call(conn, "RSD13-017")


def test_2013_release_upgrade_cannot_reassign_an_earlier_award(conn, previous):
    conn.execute("""
        INSERT INTO agency_award(buyer_id, native_ref, supplier_name_raw, source)
        SELECT buyer_id, native_ref, 'another supplier', source FROM agency_solicitation
    """)
    before = _bids(conn, PORT)
    with pytest.raises(ValueError, match="Conflicting reviewed"):
        review.import_year(conn, previous, year=2013)
    assert _bids(conn, PORT) == before and _call(conn, PORT)["status"] is None
    award, = _awards(conn, PORT)
    assert award["supplier_name_raw"] == "another supplier"


def test_2013_changed_authority_book_rolls_back_opening_upgrade(conn, previous):
    entry = review._minute_books("trca_history_2013.toml")["documents"]["1026074"]
    (previous / "agencies" / "trca_history" / (entry["sha256"] + ".pdf")).write_bytes(b"changed")
    before = _bids(conn, PORT)
    with pytest.raises(ValueError, match="hash mismatch"):
        review.import_year(conn, previous, year=2013)
    assert _bids(conn, PORT) == before and _call(conn, PORT)["status"] is None
    assert not _awards(conn, PORT) and not _call(conn, "RSD13-017")


def test_2013_february_openings_complete_east_breakwater_comparisons(conn, books):
    review.import_year(conn, books, year=2013)
    for number, (size, reviewed) in enumerate((
        (4, EXECUTIVE), (5, AUTHORITY), (7, None), (6, EXECUTIVE), (7, None),
        (5, None), (6, AUTHORITY), (8, AUTHORITY), (8, None),
    ), 5):
        ref = f"RSD13-{number:03}"
        bids = _bids(conn, ref)
        assert len(bids) == len({bid["bid_price_numeric"] for bid in bids}) == size
        extra = [b for b in bids if b["report_url"] == review._url(426415)]
        assert len(extra) == (size - 3 if reviewed else size)
        assert all(b["hst_basis"] == "excluding" and b["result_stage"] == "Tender opening"
                   and b["status"] == "not_stated" for b in extra)
        assert all(b["report_url"] == reviewed for b in bids if b not in extra)
        assert bool(_awards(conn, ref)) == bool(reviewed)
    assert _bids(conn, "RSD13-008")[1]["bid_price"] == "$98,858.80"
    assert _bids(conn, "RSD13-005")[-1]["bidder_name_raw"] == "TGB Landscape"
    assert _bids(conn, "RSD13-013")[-1]["bid_price"] == "11,109.00"


def test_2013_cleaning_awards_keep_three_lot_ceilings_separate_from_ten_quotes(conn, books):
    review.import_year(conn, books, year=2013)
    ref = "TRCA-CS-01"
    bids = _bids(conn, ref)
    assert len(bids) == 10
    assert all(b["report_url"] == review._url(426415) and b["result_stage"] == "Quotation submissions"
               and b["hst_basis"] == "excluding" and b["status"] == "not_stated" for b in bids)
    assert [r["bid_price"] for r in bids[6:8]] == ["69,508.50", "44,141.25"]
    assert _call(conn, ref)["status"] == "awarded"
    awards = _awards(conn, ref)
    assert [(a["lot"], a["supplier_name_raw"], a["award_amount"]) for a in awards] == [
        ("Contract #1", "Quick Maccallum", "14,552.55"),
        ("Contract #2", "Mister Chemical", "24,110.52"),
        ("Contract #3", "Flexo", "11,625.00"),
    ]
    assert all(a["award_date"] is None and a["report_url"] == AUTHORITY for a in awards)
    assert not any(review.import_year(conn, books, year=2013).values())


@pytest.fixture
def earlier_comparison(conn, books):
    review.import_year(conn, books, year=2013)
    conn.execute("DELETE FROM agency_bid WHERE report_url=?", (review._url(426415),))
    db.upsert_row(conn, AgencyBid(
        _call(conn, "RSD13-01")["buyer_id"], "RSD13-01", "TMI Contracting", "$0.00",
        report_url=EXECUTIVE, source="trca_history", hst_basis="excluding",
        price_header="Hourly rates (excluding HST)", result_stage="Tender submissions",
        status="not_stated", lot="Front end loader crawler mounted, 13,500 KG",
    ), overwrite=False)
    build_supplier_dimension(conn)
    return books


def test_2013_previous_comparison_upgrade_removes_only_the_no_bid(conn, earlier_comparison):
    rates = [b for b in _bids(conn, "RSD13-01") if b["bid_price_numeric"]]
    shortlist = _bids(conn, "RSD13-005")
    assert review.import_year(conn, earlier_comparison, year=2013)["agency_bid"] == 51
    assert _bids(conn, "RSD13-01") == rates
    assert _bids(conn, "RSD13-005")[:3] == shortlist
    assert not any(review.import_year(conn, earlier_comparison, year=2013).values())


@pytest.mark.parametrize("edit", [
    "DELETE FROM agency_bid WHERE bidder_name_raw='A&G Road Cleaners'",
    "UPDATE agency_bid SET status='compliant' WHERE bid_price='$0.00'",
    "UPDATE agency_solicitation SET title='other' WHERE native_ref='RSD13-01'",
    "DELETE FROM agency_award WHERE native_ref='RSD13-01'",
    "DELETE FROM background_pdf WHERE url LIKE '%1025737%'",
    "UPDATE agency_solicitation SET title='other' WHERE native_ref='PMO13-04'",
])
def test_2013_conflicts_do_not_remove_an_existing_rate(conn, earlier_comparison, edit):
    conn.execute(edit)
    before = _bids(conn, "RSD13-01")
    with pytest.raises(ValueError, match="Conflicting reviewed"):
        review.import_year(conn, earlier_comparison, year=2013)
    assert _bids(conn, "RSD13-01") == before and len(_bids(conn, "RSD13-005")) == 3


def test_2013_check_each_supplementary_bid_book_before_upgrading(conn, previous):
    data = review._minute_books("trca_history_2013.toml")
    data["items"]["RSD13-005"]["bids"][-1]["document"] = "99999"
    before = _bids(conn, PORT)
    with pytest.raises(ValueError, match="99999"):
        review.import_year(conn, previous, year=2013)
    assert _bids(conn, PORT) == before and _call(conn, PORT)["status"] is None

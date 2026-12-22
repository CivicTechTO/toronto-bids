"""TRCA 2015 books and the later recital of the Camis decision."""

import hashlib
import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import BackgroundPdf
from toronto_bids.sources import trca_historical_decisions as history
from toronto_bids.sources import trca_review as review
from toronto_bids.store import db

AUTHORITY = review._url(1328270)
EXECUTIVE = review._url(1328232)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    data = review._minute_books("trca_history_2015.toml")
    root = tmp_path / "agencies" / "trca_history"
    root.mkdir(parents=True)
    for doc, entry in data["documents"].items():
        body = f"%PDF-1.5\n{doc}".encode()
        entry["sha256"] = hashlib.sha256(body).hexdigest()
        (root / (entry["sha256"] + ".pdf")).write_bytes(body)
    monkeypatch.setattr(review, "_minute_books", {"trca_history_2015.toml": data}.__getitem__)
    return tmp_path


def _bids(conn, ref):
    return {r["bidder_name_raw"]: r for r in conn.execute(
        "SELECT * FROM agency_bid WHERE native_ref=? ORDER BY id", (ref,))}


def _awards(conn, ref):
    return list(conn.execute("SELECT * FROM agency_award WHERE native_ref=? ORDER BY lot", (ref,)))


def _call(conn, ref):
    return conn.execute("SELECT * FROM agency_solicitation WHERE native_ref=?", (ref,)).fetchone()


def test_2015_books_are_independent_and_keep_the_decision_dates(conn, books):
    slug, load = _reviewed_collections()["trca-2015"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 38, "agency_bid": 184, "agency_award": 38}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 184 and all(b["supplier_id"] for b in bids)
    assert sum(b["bid_price"] is not None for b in bids) == 141
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 140
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert not _call(conn, "10000813") and not _call(conn, "10000128")  # Existing clothing imports.
    assert _awards(conn, "10000289")[0]["award_date"] == "2015-03-27"
    assert _awards(conn, "10000469")[0]["award_date"] == "2015-06-05"
    assert _awards(conn, "10001003")[0]["award_date"] == "2015-11-27"
    assert _awards(conn, "10001348")[0]["award_date"] == "2016-01-29"
    assert _call(conn, "10000469")["posted_date"] is None
    assert _call(conn, "10000469")["closing_date"] == "2015-05-20"
    assert _bids(conn, "10000469")["Stantec"]["bid_price_numeric"] == 223312
    assert _bids(conn, "10000904")["Ambler & Co. Inc."]["bid_price"] == "204,142.99"
    assert not _call(conn, "10009904")


def test_2015_prequalifications_keep_separate_participants_outcomes_and_dates(conn, books):
    review.import_year(conn, books, year=2015)
    for page, count, passed, ref, tender_count in (
        (117, 16, 7, "10000235", 7), (392, 3, 3, "10000397", 3), (479, 9, 9, "10000181", 9),
    ):
        key = f"{AUTHORITY}#page={page}"
        applications = list(_bids(conn, key).values())
        assert len(applications) == count
        assert sum(r["result_stage"] == "Prequalification passed" for r in applications) == passed
        assert all(r["bid_price"] is None and r["status"] == "not_stated" for r in applications)
        assert all(r["report_url"] == AUTHORITY for r in applications)
        assert _call(conn, key)["status"] is None and not _awards(conn, key)
        assert len(_bids(conn, ref)) == tender_count
        assert _call(conn, ref)["posted_date"] is None
    assert _call(conn, AUTHORITY + "#page=117")["posted_date"] == "2015-01-12"
    assert _call(conn, AUTHORITY + "#page=392")["closing_date"] == "2015-04-15"
    assert _call(conn, "10000397")["closing_date"] == "2015-06-24"
    assert _bids(conn, "10000397")["Power Vector"]["bid_price"] == "129,405.57"
    assert _call(conn, AUTHORITY + "#page=479")["closing_date"] == "2015-04-17"
    assert "Chamberlain Architect Services Ltd." not in _bids(conn, "10000181")
    valefield = _bids(conn, "10000235")["Valefield"]
    assert valefield["bid_price"] is None and "Schedule B only" in valefield["price_header"]
    assert [(a["supplier_name_raw"], a["award_amount"]) for a in _awards(conn, "10000235")] == [
        ("Sartor and Susin Limited", None), ("TMI Contracting Limited", None)]


def test_2015_keeps_original_bid_names_prices_and_contract_boundaries(conn, books):
    review.import_year(conn, books, year=2015)
    assert len(_bids(conn, "10000289")) == 13
    assert len(_bids(conn, "10000250")) == 4 and "Rain for Rent" not in _bids(conn, "10000250")
    assert len(_bids(conn, "10000145")) == 8
    malformed = _bids(conn, "10000145")["Conestoga Rovers and Associates Ltd."]
    assert malformed["bid_price"] == "$128.940.00" and malformed["bid_price_numeric"] is None
    assert _bids(conn, "10000145")["TMIG Ltd. (in partnership with DHI)"]["bid_price_numeric"] == 164005
    for ref, amount in (("RSD14-214", 192332.35), ("RSD14-215", 572061.20)):
        assert len(_bids(conn, ref)) == 7
        assert _bids(conn, ref)["TBG Landscape Inc."]["bid_price_numeric"] == amount
        assert _awards(conn, ref)[0]["supplier_name_raw"] == "TBG Contracting"
    for ref in ("RSD14-174", "RSD14-175"):
        assert len(_bids(conn, ref)) == 3 and "Nelson Aggregates" not in _bids(conn, ref)
    assert _bids(conn, "10000999")["Basekamp Construction Corp."]["status"] == "disqualified"
    csl = _bids(conn, "10000999")["CSL Group Ltd."]
    assert csl["status"] == "disqualified" and csl["bid_price_numeric"] == 323374.66
    assert _bids(conn, "10001349")["James Dick Construction Ltd."]["status"] == "disqualified"
    assert "James Dick Construction Ltd." not in _bids(conn, "10001348")
    assert _bids(conn, "10001348")["TBG Environmental Inc."]["status"] == "disqualified"
    garden = EXECUTIVE + "#page=126"
    assert len(_bids(conn, garden)) == 4 and _awards(conn, garden)[0]["award_amount_numeric"] == 98597.11
    assert len(_bids(conn, "201501W0010")) == 4
    assert "Simalam Media Inc." in _bids(conn, "201501W0010")
    assert _awards(conn, "201501W0010")[0]["supplier_name_raw"] == "Similam Media Inc."


def test_2015_distinguishes_later_increases_from_the_original_awards(conn, books):
    review.import_year(conn, books, year=2015)
    for ref, price, date, change, approved in (
        ("10000061", 80915, "2014-08-29", 21282, "2015-09-25"),
        ("RSD14-103", 76050, "2014-09-02", 15810, "2015-07-03"),
    ):
        initial, extension = _awards(conn, ref)
        assert initial["lot"] is None and extension["lot"]
        assert (initial["award_amount_numeric"], initial["award_date"]) == (price, date)
        assert (extension["award_amount_numeric"], extension["award_date"]) == (change, approved)
        bidder, = _bids(conn, ref).values()
        assert bidder["bid_price"] is None
    assert _bids(conn, "RSD14-103")["Xylem Water Solutions"]["report_url"] == AUTHORITY
    for ref, price in (("10000097", 13345), ("RSD14-84", 17398)):
        award, = _awards(conn, ref)
        assert award["award_date"] is None and award["award_amount_numeric"] == price
    assert not _call(conn, "RSD14-199")


_CAMIS_MINUTES = "https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=5240"


def _report(conn, change=None):
    # B118/19 confirms the second purchase in this report. Only the earlier
    # contract belongs in the 2015 books.
    db.upsert_row(conn, BackgroundPdf(
        _CAMIS_MINUTES, kind="agency_board",
        sha256="73a4a5ea5e7e0cf1e401139cba2a148a4af38daa3694ae36691cb9688fc5c67f",
    ), overwrite=False)
    url, digest = history.DOCUMENTS[5160]
    current = dict(reference="10022239", title="Campground reservation software, hardware and licensing",
                   decision_date="2019-11-01",
                   bids=[dict(supplier_name="CAMIS Inc.", amount_raw="$347,500", status="not_stated",
                              amount_basis="plus_HST")],
                   awards=[dict(supplier_name="CAMIS Inc.", amount_raw="$347,500", amount_basis="plus_HST")])
    recap = dict(reference="10000443", title="Supply of Campground Reservation Software and Call Centre Services",
                 decision_body="Toronto and Region Conservation Authority", decision_date="2016-01-08",
                 awards=[dict(supplier_name="Camis Inc.", amount_raw="$58,000.00", amount_basis="unknown",
                              contingency_raw="$7,000")])
    slots = [current, recap]
    if change:
        change(slots)
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=True)
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": slots}))
    return url


@pytest.mark.parametrize("books_first", [False, True])
def test_camis_earlier_award_converges_in_both_orders_without_losing_the_next_procurement(conn, books, books_first):
    report = _report(conn)
    cache = list(conn.execute("SELECT * FROM extraction_cache"))
    if not books_first:
        backfill_from_extraction(conn, "trca")
        earlier, = _awards(conn, "10000443")
        assert earlier["report_url"] == report
        identity = (_call(conn, "10000443")["id"], earlier["id"])
    counts = review.import_year(conn, books, year=2015)
    assert counts["agency_award"] == counts["agency_solicitation"] == (38 if books_first else 37)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert not any(review.import_year(conn, books, year=2015).values())
        original, = _awards(conn, "10000443")
        assert (original["source"], original["report_url"]) == ("trca_history", AUTHORITY)
        assert (original["award_amount_numeric"], original["award_date"]) == (58000, "2016-01-08")
        call = _call(conn, "10000443")
        assert (call["posted_date"], call["closing_date"]) == ("2015-07-31", "2015-08-20")
        if not books_first:
            assert (call["id"], original["id"]) == identity
        proposals = _bids(conn, "10000443")
        assert list(proposals) == ["Camis Inc.", "Value Labs"]
        assert proposals["Value Labs"]["bid_price_numeric"] == 372054
        separate, = _awards(conn, "10022239")
        assert (separate["award_date"], separate["award_amount_numeric"]) == ("2019-11-01", 347500)
        assert (separate["report_url"], separate["staff_report_url"]) == (_CAMIS_MINUTES, report)
        assert list(_bids(conn, "10022239")) == ["CAMIS Inc."]
        assert list(conn.execute("SELECT * FROM extraction_cache")) == cache


@pytest.mark.parametrize("change", [
    list.reverse,
    lambda slots: slots[1].update(title="Different contract"),
    lambda slots: slots[1].update(decision_date="2016-01-09"),
    lambda slots: slots[1]["awards"][0].update(amount_raw="$59,000"),
    lambda slots: slots[1]["awards"][0].update(supplier_name="Different company"),
])
def test_changed_recap_never_authorizes_migration_or_suppression(conn, books, change):
    _report(conn)
    backfill_from_extraction(conn, "trca")
    before = _awards(conn, "10000443")
    _report(conn, change)
    with pytest.raises(ValueError, match="5160 at slot 2"):
        review.import_year(conn, books, year=2015)
    # Reversing both appointments is detected at the first position by the
    # 2019 decision check, before the earlier recap at position two.
    error, detail = ((RuntimeError, "contract moved in 5160 at slot 1") if change is list.reverse
                     else (ValueError, "5160 at slot 2"))
    with pytest.raises(error, match=detail):
        backfill_from_extraction(conn, "trca")
    assert _awards(conn, "10000443") == before


def test_pending_camis_report_preserves_existing_facts_until_verified(conn, books):
    report = _report(conn)
    backfill_from_extraction(conn, "trca")
    before = _awards(conn, "10000443")
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (report,))
    backfill_from_extraction(conn, "trca")
    with pytest.raises(ValueError, match="10000443"):
        review.import_year(conn, books, year=2015)
    assert _awards(conn, "10000443") == before and not _bids(conn, "10000443")
    _report(conn)
    review.import_year(conn, books, year=2015)
    assert _awards(conn, "10000443")[0]["report_url"] == AUTHORITY
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (report,))
    backfill_from_extraction(conn, "trca")
    assert not any(review.import_year(conn, books, year=2015).values())
    assert len(_awards(conn, "10000443")) == len(_awards(conn, "10022239")) == 1


def test_2015_changed_camis_digest_or_legacy_heading_cannot_migrate(conn, books):
    report = _report(conn)
    backfill_from_extraction(conn, "trca")
    before = _awards(conn, "10000443")
    conn.execute("UPDATE agency_solicitation SET title='Unrelated service' WHERE native_ref='10000443'")
    with pytest.raises(ValueError, match="10000443"):
        review.import_year(conn, books, year=2015)
    assert _awards(conn, "10000443") == before
    conn.execute("UPDATE background_pdf SET sha256='changed' WHERE url=?", (report,))
    conn.execute("UPDATE extraction_cache SET sha256='changed'")
    with pytest.raises(ValueError, match="document changed in 5160"):
        review.import_year(conn, books, year=2015)
    with pytest.raises(RuntimeError, match="document changed at 5160 slot 1"):
        backfill_from_extraction(conn, "trca")
    assert _awards(conn, "10000443") == before
    assert _call(conn, "10000443")["title"] == "Unrelated service"


def test_2015_book_mismatch_rolls_back_camis_reassignment(conn, books):
    _report(conn)
    backfill_from_extraction(conn, "trca")
    before = _awards(conn, "10000443")
    digest = review._minute_books("trca_history_2015.toml")["documents"]["1328270"]["sha256"]
    (books / "agencies" / "trca_history" / (digest + ".pdf")).write_bytes(b"wrong source")
    with pytest.raises(ValueError, match="hash mismatch"):
        review.import_year(conn, books, year=2015)
    assert _awards(conn, "10000443") == before
    assert _call(conn, "10000443")["source"] == "trca_board"

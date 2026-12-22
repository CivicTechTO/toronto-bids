"""A pending staff extraction can still have retained evidence under another key."""

import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.models import BackgroundPdf
from toronto_bids.sources import trca_office as office, trca_review as review
from toronto_bids.store import db


def _stage(conn, url, digest, *contracts):
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))


def _replace(conn, url, digest="pending"):
    assert conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (digest, url)).rowcount == 1
    backfill_from_extraction(conn, "trca")


def _awards(conn):
    return list(map(tuple, conn.execute(
        "SELECT native_ref,supplier_name_raw,award_amount,award_date,report_url,staff_report_url "
        "FROM agency_award ORDER BY 1,2"
    )))


@pytest.mark.parametrize("partial", [False, True])
def test_motion_keeps_only_suppliers_missing_from_the_pending_report(conn, partial):
    seed_buyers(conn)
    item = next(r for r in review._ROSTERS if r["reference"] == "10043863")
    staff = review._ESCRIBE.replace("FileStream", "filestream") + "19635"
    minutes = review._ESCRIBE + "19726"
    claims = [{"supplier_name": name, "amount_raw": "$875,700"} for name in item["names"]]
    _stage(conn, staff, review._DOCUMENTS["19635"], {
        "reference": item["raw_reference"], "title": item["title"], "posted_date": item["posted"],
        "closed_date": item["closed"], "awards": claims,
    })
    _stage(conn, minutes, review._DOCUMENTS["19726"], {"title": item["minutes_title"], "awards": claims},
           {"awards": [{"supplier_name": "Another supplier"}]})
    backfill_from_extraction(conn, "trca")
    original = _awards(conn)
    if partial:
        conn.execute("DELETE FROM agency_award WHERE supplier_name_raw=?", (item["names"][1],))
    _replace(conn, staff)
    for _ in range(2):
        assert _awards(conn) == [
            ("10043863", item["names"][0], None, "2025-11-28", minutes, staff),
            ("10043863", item["names"][1], None, "2025-11-28", minutes, None if partial else staff),
            (minutes + "#2", "Another supplier", None, None, minutes, None),
        ]
        assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref=?", (minutes + "#1",)).fetchone()
        backfill_from_extraction(conn, "trca")
    _replace(conn, staff, review._DOCUMENTS["19635"])
    assert _awards(conn) == original


def test_pending_signed_motion_does_not_confirm_a_staff_recommendation(conn):
    seed_buyers(conn)
    staff = review._ESCRIBE.replace("FileStream", "filestream") + "20472"
    minutes = review._ESCRIBE + "20458"
    _stage(conn, staff, review._SHORELINE_SHA, *[
        {"reference": "10044455-" + lot, "awards": [{"supplier_name": name, "amount_raw": price}]}
        for lot, name, price in (("A", "MRC Building Stone Co. Ltd.", "$1,479,828"),
                                 ("B", "J.C.Rock Ltd.", "$1,973,977"))
    ])
    db.upsert_row(conn, BackgroundPdf(minutes, kind="trca_minutes", sha256=review._DOCUMENTS["20458"]),
                  overwrite=False)
    backfill_from_extraction(conn, "trca")
    assert len(_awards(conn)) == 2
    _replace(conn, minutes)
    assert _awards(conn) == []
    assert conn.execute("SELECT status FROM agency_solicitation WHERE native_ref='10044455'").fetchone()[0] is None


def test_pending_bid_table_does_not_duplicate_the_committee_spelling(conn):
    seed_buyers(conn)
    ref = "10038949"
    link = review._reviewed_titles()[ref]
    bundle = review._ESCRIBE + "14951"
    sha = next(k for k, (n, _) in review._COMMITTEE.items() if n == 14951)
    bids = [{"supplier_name": "Lyncon Construction Inc.", "amount_raw": "$288,195"},
            {"supplier_name": "Gabro con Inc.", "amount_raw": "$396,050"}]
    _stage(conn, link["report_url"], link["sha256"], {"reference": ref, "bids": bids})
    _stage(conn, bundle, sha, {"reference": ref, "bids": [
        dict(bids[0], supplier_name="Lyncon Construction Inc"), bids[1],
    ]})
    backfill_from_extraction(conn, "trca")
    conn.execute("DELETE FROM agency_bid WHERE bidder_name_raw='Gabro con Inc.'")
    _replace(conn, link["report_url"])
    assert list(map(tuple, conn.execute("SELECT bidder_name_raw,report_url FROM agency_bid ORDER BY 1"))) == [
        ("Gabro con Inc.", bundle), ("Lyncon Construction Inc.", link["report_url"]),
    ]


@pytest.mark.parametrize("pending", [15575, 15586])
def test_design_extension_depends_on_signed_minutes_during_replacement(conn, pending):
    buyer = seed_buyers(conn)["trca"]
    staff, minutes = office._URLS[15586], office._URLS[15575]
    award = {"supplier_name": office._DESIGN, "amount_raw": "$5,500,000"}
    _stage(conn, staff, office._DIGESTS[15586], {
        "reference": "#10004424", "title": office._STALE["10004424"], "decision_date": "2023-11-17",
        "awards": [award],
    })
    _stage(conn, minutes, office._DIGESTS[15575], {
        "title": "Extension", "decision_date": "2023-11-17",
        "awards": [dict(award, supplier_name=office._DESIGN + " (the Design Team)")],
    }, {})
    backfill_from_extraction(conn, "trca")
    _replace(conn, office._URLS[pending])
    if pending == 15586:
        assert _awards(conn) == [("10004424", office._DESIGN, "$5,500,000", "2023-11-17", minutes, staff)]
    else:
        assert _awards(conn) == []
        assert conn.execute("SELECT status FROM agency_solicitation WHERE native_ref='10004424'").fetchone()[0] is None
    assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref=?", (minutes + "#1",)).fetchone()
    groups = review._history_rows(buyer, review._minute_books("trca_history_2017.toml"))
    office.reconcile_import(conn, buyer, groups)
    extensions = [(a.native_ref, a.award_date) for a in groups["agency_award"] if a.source == "trca_board"]
    assert extensions == ([("10004424", "2023-11-17")] if pending == 15586 else [])
    assert tuple(conn.execute(
        "SELECT status, source FROM agency_solicitation WHERE native_ref='10004424'"
    ).fetchone()) == ("awarded", "trca_history")

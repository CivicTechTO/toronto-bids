"""Independent price, subject and identity checks for shared TRCA decisions."""

import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.linking.agency_portal import reviewed_links
from toronto_bids.models import AgencyAward, AgencySolicitation, BackgroundPdf, PortalListing
from toronto_bids.sources import trca_review as review
from toronto_bids.store import db


def _stage(conn, doc, contracts):
    digest = review._DOCUMENTS[str(doc)]
    url = review._ESCRIBE + str(doc)
    if doc in (5303, 16589, 19635, 19889):
        url = url.replace("FileStream", "filestream")
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    return url


def _motion(item):
    return {"title": item.get("minutes_title"), "reference": item.get("minutes_reference"),
            "awards": [{"supplier_name": name, "amount_raw": item["ceilings"][0]} for name in item["names"]]}


def _reports(conn, buyer, ref):
    item = next(r for r in review._ROSTERS if r["reference"] == ref)
    link = next(r for r in reviewed_links("trca_board") if r["native_ref"] == ref)
    assert item["posted"] == link["posted_date"] and item["closed"] == link["closing_date"]
    db.upsert_row(conn, PortalListing(
        buyer, link["portal_url"], link["portal_ref"], link["portal_title"], "Awarded",
        link["portal_posted_date"], link["portal_closing_date"],
    ), overwrite=False)
    bids = [{"supplier_name": name} for name in item["names"]]
    if ref == "10043863":
        bids = [{"supplier_name": "Super Save Group of Companies", "amount_raw": "$479,680"},
                {"supplier_name": "Sunbelt Rentals of Canada", "amount_raw": "$729,750"}]
    report = dict(_motion(item), reference=item["raw_reference"], title=item["title"], bids=bids,
                  posted_date=item["posted"], closed_date=item["closed"])
    staff = _stage(conn, item["report"], [report])
    assert link["report_url"] == staff
    motions = [_motion(item), {"title": "Unrelated", "awards": [{"supplier_name": "Other"}]}]
    if ref == "RFP NO. 100041036":
        motions.insert(0, _motion(next(r for r in review._ROSTERS if r["reference"] == "10040929")))
    if ref == "10042179":
        motions.extend(dict(_motion(r), reference=r["reference"]) for r in review._ROSTERS if r["report"] == 19880)
    board = _stage(conn, item["minutes"], motions)
    old_ref = "RFP 100041036" if ref == "RFP NO. 100041036" else board + "#1"
    for old, title in [(old_ref, item["minutes_title"]), (item["raw_reference"], item["title"])]:
        db.upsert_row(conn, AgencySolicitation(buyer, old, title, source="trca_board"), overwrite=False)
    return link, staff, board, report


@pytest.mark.parametrize("ref, count, date, price", [
    ("10043863", 2, "2025-11-28", None),
    ("10042179", 8, "2026-01-30", None),
    ("RFP NO. 100041036", 1, "2024-05-24", "$268,523.91"),
])
def test_solicitation_numbers_and_signed_prices_survive_replay(conn, ref, count, date, price):
    buyer = seed_buyers(conn)["trca"]
    link, staff, board, report = _reports(conn, buyer, ref)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert [tuple(r) for r in conn.execute(
            "SELECT award_amount,award_date,report_url,staff_report_url FROM agency_award WHERE native_ref=?", (ref,)
        )] == [(price, date, board, staff)] * count
        assert conn.execute("SELECT portal_url FROM agency_solicitation WHERE native_ref=?",
                            (ref,)).fetchone()[0] == link["portal_url"]
        assert conn.execute("SELECT native_ref FROM agency_award WHERE supplier_name_raw='Other'").fetchone()[0] == (
            board + ("#3" if price else "#2")
        )
        old = "RFP 100041036" if price else board + "#1"
        assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref IN (?,?,?)",
                                (report["reference"], old, "10043792")).fetchall()
        if ref == "10043863":
            assert dict(conn.execute("SELECT bidder_name_raw,bid_price FROM agency_bid")) == {
                "Super Save Group of Companies": "$479,680", "Sunbelt Rentals of Canada": "$729,750",
            }
        if ref == "10042179":
            assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref='10040929'").fetchone()
        if price:
            assert link["portal_ref"] == "10041036"
            assert conn.execute("SELECT COUNT(*) FROM agency_award "
                                "WHERE supplier_name_raw='FM Embroidery'").fetchone()[0] == 1


def test_conflicting_notice_requires_both_dates_and_never_guesses_a_ref(conn):
    buyer = seed_buyers(conn)["trca"]
    _, staff, _, report = _reports(conn, buyer, "10043863")
    conn.execute("UPDATE portal_listing SET posted_date='2025-10-11T18:00:00+00:00'")
    conn.execute("UPDATE agency_solicitation SET portal_url='kept' WHERE native_ref=?", (report["reference"],))
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT portal_url FROM agency_solicitation WHERE native_ref='10043863'").fetchone()[0] is None
    assert conn.execute("SELECT portal_url FROM agency_solicitation WHERE native_ref=?",
                        (report["reference"],)).fetchone()[0] == "kept"
    _stage(conn, 19635, [dict(report, reference="RFQ No. 10043863 / contract No. 12345678")])
    with pytest.raises(RuntimeError, match="10043863"):
        backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT COUNT(*) FROM agency_bid WHERE report_url=?", (staff,)).fetchone()[0] == 2


@pytest.mark.parametrize("doc", [5303, 5341, 5426])
def test_provincial_vehicle_selection_is_not_a_trca_purchase(conn, doc):
    buyer = seed_buyers(conn)["trca"]
    item = review._VEHICLES["reports"][str(doc)]
    claims = [{"supplier_name": name} for name in review._VEHICLES["names"]]
    url = _stage(conn, doc, [dict(item, awards=claims)])
    for name in review._VEHICLES["names"]:
        db.upsert_row(conn, AgencyAward(buyer, url, name, source="trca_board", report_url=url), overwrite=False)
    db.upsert_row(conn, AgencySolicitation(buyer, url, item["title"], source="trca_board"), overwrite=False)
    db.upsert_row(conn, AgencyAward(buyer, "KEEP", "Other", source="trca_board", report_url="other"), overwrite=False)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert [r[0] for r in conn.execute("SELECT native_ref FROM agency_award")] == ["KEEP"]
        assert not conn.execute("SELECT 1 FROM agency_solicitation").fetchone()
    claims[0]["amount_raw"] = "$1"
    _stage(conn, doc, [dict(item, awards=claims)])
    with pytest.raises(RuntimeError, match="provincial vehicle"):
        backfill_from_extraction(conn, "trca")

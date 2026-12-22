"""The Cudmore Creek tender, reduced award, amendment and replacement procurement."""

import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.models import AgencyAward, AgencySolicitation, BackgroundPdf
from toronto_bids.sources import trca_annual, trca_cudmore
from toronto_bids.store import db


def stage(conn, source, contracts):
    url, digest = source
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))


def original():
    return {
        "reference": "10035673", "decision_date": "2024-01-11", "title": trca_cudmore.TITLE,
        "bids": [dict(supplier_name="CSL Group Ltd. (CSL)", amount_raw="$2,390,759.45",
                      amount_basis="unknown", status="compliant")],
        "awards": [dict(supplier_name="CSL Group Ltd. (CSL)", amount_raw="$1,089,452.80")],
    }


def schedule(conn, buyer):
    for url in trca_annual.SCHEDULES[1][:2]:
        digest = trca_annual.SCHEDULES[1][2]
        title = "Cudmore Creek Regeneration Construction Services"
        entry = dict(title=title, awards=[dict(supplier_name="CSL Group Ltd.", amount_raw="$1,089,452.80")])
        stage(conn, (url, digest), [{}] * 101 + [entry])
        db.upsert_row(conn, AgencySolicitation(buyer, url + "#102", title, "awarded", source="trca_board"),
                      overwrite=False)
        db.upsert_row(conn, AgencyAward(buyer, url + "#102", "CSL Group Ltd.", "$1,089,452.80",
                                        report_url=url, source="trca_board"), overwrite=False)


def result(conn):
    return list(map(tuple, conn.execute("""
        SELECT native_ref, supplier_name_raw, award_amount_numeric, award_date, lot
        FROM agency_award ORDER BY award_date
    """)))


def test_original_tender_differs_from_both_approved_amounts_and_revision_recaps(conn):
    buyer = seed_buyers(conn)["trca"]
    schedule(conn, buyer)
    stage(conn, trca_cudmore.CHANGE, [original()])
    db.upsert_row(conn, AgencySolicitation(
        buyer, "10035673", trca_cudmore.OLD_TITLE, "awarded", source="trca_board",
    ), overwrite=False)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute(
            "SELECT bidder_name_raw, bid_price_numeric, status, result_stage FROM agency_bid"
        ))) == [("CSL Group Ltd.", 2390759.45, "not_stated", "November 2022 tender")]
        assert result(conn) == [
            ("10035673", "CSL Group Ltd.", 1089452.80, "2023-03-09", "Reduced construction scope"),
            ("10035673", "CSL Group Ltd.", 579720.31, "2024-01-11", "Change order for lookouts and footbridge"),
        ]
        assert list(map(tuple, conn.execute(
            "SELECT native_ref,title,posted_date,closing_date FROM agency_solicitation"
        ))) == [("10035673", trca_cudmore.TITLE, None, None)]
    before = result(conn)
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (trca_cudmore.CHANGE[0],))
    backfill_from_extraction(conn, "trca")
    assert result(conn) == before
    assert conn.execute("SELECT count(*) FROM agency_solicitation").fetchone()[0] == 1


def test_schedule_is_independent_evidence_of_original_cost_when_the_report_is_missing(conn):
    schedule(conn, seed_buyers(conn)["trca"])
    backfill_from_extraction(conn, "trca")
    assert result(conn) == [(trca_annual.SCHEDULES[1][0] + "#102", "CSL Group Ltd.", 1089452.80, None, None)]


def test_re_tender_does_not_include_the_contractor_from_an_adjacent_column(conn):
    seed_buyers(conn)
    wrong = "Pine Valley Structures Corporation Limited (CSL) (Pine)"
    value = dict(supplier_name=wrong, amount_raw="$488,521.69", amount_basis="plus_HST")
    stage(conn, trca_cudmore.RETENDER, [
        dict(title=trca_cudmore.SCOPE, bids=[dict(value, status="not_stated")], awards=[value]),
        dict(title="Another purchase", bids=[dict(supplier_name="Other")]),
    ])
    backfill_from_extraction(conn, "trca")
    key = trca_cudmore.RETENDER[0] + "#1"
    assert result(conn) == [(key, "Pine Valley Corporation", 488521.69, None, None)]
    assert list(map(tuple, conn.execute(
        "SELECT bidder_name_raw, bid_price_numeric, hst_basis FROM agency_bid WHERE native_ref=?", (key,)
    ))) == [("Pine Valley Corporation", 488521.69, "excluding")]
    assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 2


@pytest.mark.parametrize("change", ["title", "price", "award", "date", "file", "removed"])
def test_changed_evidence_aborts_before_replacing_observations(conn, change):
    seed_buyers(conn)
    item = original()
    stage(conn, trca_cudmore.CHANGE, [item])
    backfill_from_extraction(conn, "trca")
    before = result(conn)
    url, digest = trca_cudmore.CHANGE
    if change == "title":
        item["title"] = "Different project"
    if change == "price":
        item["bids"][0]["amount_raw"] = "$0"
    if change == "award":
        item["awards"][0]["supplier_name"] = "Another vendor"
    if change == "date":
        item["decision_date"] = "2024-03-22"
    if change == "file":
        digest = "changed"
        conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (digest, url))
    stage(conn, (url, digest), [] if change == "removed" else [item])
    changes = conn.total_changes
    with pytest.raises(RuntimeError, match="Cudmore"):
        backfill_from_extraction(conn, "trca")
    assert result(conn) == before
    assert conn.total_changes == changes

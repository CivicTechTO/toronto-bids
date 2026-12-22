"""Checks for reviewed historical TTC bid schedules."""

from decimal import Decimal
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf
from toronto_bids.sources import ttc_schedules
from toronto_bids.store import db


@pytest.fixture
def original(conn, monkeypatch, tmp_path):
    buyer = seed_buyers(conn)["toronto-transit-commission"]
    folder = tmp_path / "agencies/ttc_history/documents"
    folder.mkdir(parents=True)
    reports = ttc_schedules.reports()
    for report in reports:
        url = report["url"]
        ref = report.get("reference", url)
        body = url.encode()
        report["sha256"] = digest = hashlib.sha256(body).hexdigest()
        (folder / (digest + ".pdf")).write_bytes(body)
        db.upsert_row(conn, BackgroundPdf(url, kind="ttc_board", sha256=digest), overwrite=False)
        db.upsert_row(conn, AgencySolicitation(
            buyer, ref, report["title"], portal_url="https://www.merx.com/" + digest, source="ttc_board",
        ), overwrite=False)
        for bid in report["bids"]:
            db.upsert_row(conn, AgencyBid(
                buyer, ref, bid["name"], bid.get("old"), report_url=url, source="ttc_board",
                hst_basis=bid.get("basis"), status=bid["status"], result_stage="Board report",
            ), overwrite=False)
    db.upsert_row(conn, AgencyAward(
        buyer, "AW60-2", "Sanscon Construction Ltd.", "$12,419,495.92", source="ttc_board",
    ), overwrite=False)
    build_supplier_dimension(conn)
    conn.execute("UPDATE agency_bid SET first_seen='2026-01-02'")
    conn.commit()
    monkeypatch.setattr(ttc_schedules, "reports", lambda: reports)
    return reports


def rows(conn, sql):
    return list(map(tuple, conn.execute(sql)))


def test_replace_prices_once_and_keep_original_ids_suppliers_and_decisions(conn, original, tmp_path):
    fields = "id, buyer_id, native_ref, bidder_name_raw, supplier_id, first_seen"
    before = rows(conn, f"SELECT {fields} FROM agency_bid ORDER BY id")
    decisions = rows(conn, "SELECT * FROM agency_award")
    calls = rows(conn, "SELECT * FROM agency_solicitation ORDER BY id")
    assert len(before) == 65 and len(calls) == 18
    assert ttc_schedules.import_history(conn, tmp_path) == {"revised_bids": 59, "agency_bid": 92}
    build_supplier_dimension(conn)
    assert rows(conn, f"SELECT {fields} FROM agency_bid ORDER BY id LIMIT 65") == before
    assert rows(conn, "SELECT * FROM agency_award") == decisions
    assert rows(conn, "SELECT * FROM agency_solicitation ORDER BY id") == calls
    assert rows(conn, """SELECT count(*),count(bid_price),count(bid_price_numeric),count(price_header),
        count(lot),count(hst_basis),count(DISTINCT native_ref) FROM agency_bid""") == [(157, 140, 114, 151, 151, 34, 18)]
    assert rows(conn, "SELECT count(*) FROM agency_bid WHERE supplier_id IS NULL") == [(0,)]
    assert rows(conn, "SELECT count(*) FROM (SELECT DISTINCT native_ref,bidder_name_raw FROM agency_bid)") == [(65,)]
    before = conn.total_changes
    assert ttc_schedules.import_history(conn, tmp_path) == {"revised_bids": 0, "agency_bid": 0}
    assert conn.total_changes == before


def test_credits_options_and_usd_stages_are_separate(conn, original, tmp_path):
    ttc_schedules.import_history(conn, tmp_path)
    assert rows(conn, """SELECT result_stage, count(*),count(bid_price_numeric) FROM agency_bid
        WHERE bid_price LIKE '% USD' GROUP BY result_stage ORDER BY result_stage""") == [
        ("Negotiated offer", 4, 0), ("Original offer", 4, 0),
    ]
    assert rows(conn, """SELECT count(*), count(bid_price_numeric) FROM agency_bid
        WHERE bid_price LIKE '(%' OR bid_price LIKE '% credit'""") == [(18, 0)]
    assert rows(conn, """SELECT round(sum(bid_price_numeric),2) FROM agency_bid
        WHERE native_ref='AW60-2' AND bidder_name_raw LIKE 'Sanscon%' AND lot NOT LIKE 'Option 4%'""") == [
        (12419495.92,),
    ]
    assert rows(conn, """SELECT bid_price_numeric,status FROM agency_bid WHERE bidder_name_raw='Donway Ford'
        AND lot='Base cost' ORDER BY bid_price_numeric""") == [
        (208247.1, "non_compliant"), (214704, "non_compliant"),
    ]


def test_only_explicit_declines_create_no_bid_rows(conn, original, tmp_path):
    ttc_schedules.import_history(conn, tmp_path)
    assert rows(conn, """SELECT lot,count(*),count(bid_price),count(bid_price_numeric)
        FROM agency_bid WHERE status='no_bid' GROUP BY lot ORDER BY lot""") == [
        ("Copier paper", 5, 0, 0), ("Office supplies", 5, 0, 0),
        ("Section A – Recruitment services", 1, 0, 0),
        ("Section B – Data entry and courier services", 1, 0, 0),
    ]
    assert rows(conn, """SELECT lot, bid_price_numeric FROM agency_bid WHERE bidder_name_raw LIKE 'Uptown Data%'
        ORDER BY id""") == [("Section B – Data entry and courier services", 388367.64),
                           ("Section A – Recruitment services", None)]
    assert rows(conn, """SELECT lot FROM agency_bid WHERE bidder_name_raw LIKE 'H.J. Skelton%'""") == [("Item 2",)]


def test_reconcile_printed_totals_without_repairing_the_publishers_arithmetic():
    def amount(s):
        if not s or s == "No Bid":
            return Decimal(0)
        value = Decimal(s.removesuffix(" USD").strip("()$").replace(",", ""))
        return -value if s.startswith("(") else value

    discrepancies = {}
    for report in ttc_schedules.reports():
        for bid in report["bids"]:
            if not bid.get("prices") or not bid.get("old") or not bid["old"].startswith("$"):
                continue
            prices = bid["prices"]
            if report.get("reference") in {"C1-51", "AW60-2", "S6-19"}:
                assert prices[0] == bid["old"]  # Totals exclude unaccepted options.
                continue
            if "stages" in report:
                assert sum(map(amount, prices[:4])) == Decimal("25831213.53")
                prices = prices[4:]
            total = sum(map(amount, prices))
            if report["lots"][0] == "Office supplies" and prices[0] != "No Bid":
                total += 1044000
                if bid["name"] == "Grand & Toy Ltd.":
                    total -= 200000
            if total != amount(bid["old"]):
                discrepancies[bid["name"]] = total - amount(bid["old"])
    assert discrepancies == {"Ellis-Don": 800, "Tokmakjian Inc. dba TOK Performance": Decimal("0.01")}


@pytest.mark.parametrize("change", [
    "UPDATE background_pdf SET kind='other' WHERE id=(SELECT max(id) FROM background_pdf)",
    "UPDATE background_pdf SET http_status=404 WHERE id=(SELECT max(id) FROM background_pdf)",
    "UPDATE background_pdf SET sha256='changed' WHERE id=(SELECT max(id) FROM background_pdf)",
    "UPDATE agency_solicitation SET title='Other project' WHERE id=(SELECT max(id) FROM agency_solicitation)",
    "UPDATE agency_bid SET source='merx' WHERE id=(SELECT max(id) FROM agency_bid)",
    "UPDATE agency_bid SET bid_price='$0' WHERE id=(SELECT max(id) FROM agency_bid)",
    "UPDATE agency_bid SET bid_price_numeric=0 WHERE id=(SELECT max(id) FROM agency_bid)",
    "UPDATE agency_bid SET lot='Other' WHERE id=(SELECT max(id) FROM agency_bid)",
    "DELETE FROM agency_bid WHERE id=(SELECT max(id) FROM agency_bid)",
])
def test_last_conflict_blocks_all_revisions(conn, original, tmp_path, change):
    conn.execute(change)
    before = conn.total_changes
    with pytest.raises(ValueError, match="[Cc]onflict"):
        ttc_schedules.import_history(conn, tmp_path)
    assert before == conn.total_changes


def test_corrupt_pdf_and_duplicate_lots_fail_before_writes(conn, original, tmp_path):
    report = original[-1]
    path = tmp_path / "agencies/ttc_history/documents" / (report["sha256"] + ".pdf")
    path.write_bytes(b"updated")
    before = conn.total_changes
    with pytest.raises(ValueError, match="hash mismatch"):
        ttc_schedules.import_history(conn, tmp_path)
    path.write_bytes(report["url"].encode())
    report["lots"][-1] = report["lots"][0]
    with pytest.raises(ValueError, match="Ambiguous"):
        ttc_schedules.import_history(conn, tmp_path)
    assert before == conn.total_changes


def test_changed_item_is_never_overwritten(conn, original, tmp_path):
    ttc_schedules.import_history(conn, tmp_path)
    conn.execute("UPDATE agency_bid SET status='withdrawn' WHERE lot='Item 2'")
    before = conn.total_changes
    with pytest.raises(ValueError, match="Conflicting"):
        ttc_schedules.import_history(conn, tmp_path)
    assert conn.total_changes == before

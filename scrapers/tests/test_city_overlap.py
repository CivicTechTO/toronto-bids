"""Verify City committee and historic bulk overlaps without altering either source."""

import csv
import hashlib
import io
import json

import pytest

from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.linking import city_overlap
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import BackgroundPdf, Bid, Solicitation
from toronto_bids.store import db


@pytest.fixture
def reviewed(conn, tmp_path, monkeypatch):
    folder = tmp_path / "documents/committee_award"
    folder.mkdir(parents=True)
    for doc, report in city_overlap.REPORTS.items():
        db.upsert_row(conn, Solicitation(
            doc, odata_id=report["odata_id"], status="Awarded", source="odata", rfx_type="RFQ",
            issue_date=report["issued"], submission_deadline=report["closed"],
        ), overwrite=False)
        conn.execute("INSERT INTO award (document_number,supplier_name_raw,award_amount_numeric,award_date,source) "
                     "VALUES (?, 'Winner', 3000000, '2024-04-03', 'odata')", (doc,))
        raw = b"%PDF-test " + doc.encode()
        digest = hashlib.sha256(raw).hexdigest()
        monkeypatch.setitem(report, "sha256", digest)
        (folder / (digest + ".pdf")).write_bytes(raw)
        db.upsert_row(conn, BackgroundPdf(report["url"], document_number=doc, kind="committee_award",
                                         sha256=digest), overwrite=False)
        bids = []
        for name, price, status in report["rows"]:
            bids.append({"supplier_name": name, "amount_raw": price, "status": status})
            stored = None if doc == "4553928310" else status
            db.upsert_row(conn, Bid(name, document_number=doc, source="city_bulk"), overwrite=False)
            db.upsert_row(conn, Bid(name, document_number=doc, bid_price=price,
                                    status=stored, source="committee_award"), overwrite=False)
        result = {"contracts": [{"reference": doc, "declared_submissions": len(bids), "bids": bids}]}
        canonical = json.dumps(result, sort_keys=True, separators=(",", ":"))
        monkeypatch.setitem(report, "result_sha256", hashlib.sha256(canonical.encode()).hexdigest())
        db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps(result, indent=2))
    conn.execute("UPDATE bid SET first_seen='2026-11-07 04:44:40' WHERE source='city_bulk'")
    build_supplier_dimension(conn)
    return tmp_path


def test_audit_exports_both_ids_and_only_the_verified_overlaps(conn, reviewed):
    # Another call has a separate entry per category. Do not generalize by supplier name.
    conn.execute("INSERT INTO solicitation (document_number,source) VALUES ('1234567890','odata')")
    conn.execute("INSERT INTO award (document_number,supplier_name_raw,award_amount_numeric,award_date,source) "
                 "VALUES ('1234567890','Winner',3100000,'2020-01-01','odata')")
    for source in ("committee_award", "city_bulk"):
        db.upsert_row(conn, Bid("GFL Environmental Inc.", document_number="1234567890", source=source), overwrite=False)
    before = list(conn.execute("SELECT * FROM bid ORDER BY id"))
    conn.execute("PRAGMA reverse_unordered_selects=ON")
    conn.execute("PRAGMA query_only=ON")
    out = io.StringIO()
    totals = city_overlap.audit(conn, reviewed, out)
    assert totals == {"cohort": 3, "covered": 3, "linked_rows": 18, "overlaps": 8, "after_overlaps": 10}
    rows = list(csv.DictReader(io.StringIO(out.getvalue())))
    assert len(rows) == 8
    assert set(r["document_number"] for r in rows) == {"2305234907", "4553928310"}
    assert {int(r[key]) for r in rows for key in ("city_bulk_id", "committee_award_id")} == {
        r["id"] for r in before if r["document_number"] != "1234567890"
    }
    assert [r["committee_price"] for r in rows if r["committee_price"]] == ["$36,182,930.00*", "$37,247,071.64"]
    assert [r["price_basis"] for r in rows] == [""] * 6 + ["Excluding HST and contingency"] * 2
    assert [(r["page"], r["report_sha256"]) for r in rows] == [
        (str(city_overlap.REPORTS[r["document_number"]]["page"]), city_overlap.REPORTS[r["document_number"]]["sha256"])
        for r in rows
    ]
    assert list(conn.execute("SELECT * FROM bid ORDER BY id")) == before


def test_both_committee_cache_states_have_the_same_record_ids(conn, reviewed):
    first = io.StringIO()
    original = city_overlap.audit(conn, reviewed, first)
    backfill_from_extraction(conn, "committee")
    second = io.StringIO()
    assert city_overlap.audit(conn, reviewed, second) == original
    rows = list(csv.DictReader(io.StringIO(second.getvalue())))
    assert [r["committee_status"] for r in rows[-2:]] == ["compliant", "not_stated"]
    assert [r["committee_award_id"] for r in rows] == [
        r["committee_award_id"] for r in csv.DictReader(io.StringIO(first.getvalue()))
    ]


@pytest.mark.parametrize("sql", [
    "UPDATE solicitation SET odata_id='another'",
    "UPDATE award SET award_amount_numeric=100",
    "DELETE FROM extraction_cache",
    "UPDATE extraction_cache SET result_json='{}'",
    "UPDATE background_pdf SET sha256='pending'",
    "UPDATE background_pdf SET http_status=404",
    "DELETE FROM background_pdf WHERE document_number='4553928310'",
    "DELETE FROM bid WHERE source='committee_award' AND document_number='4553928310'",
    "UPDATE bid SET first_seen='another' WHERE source='city_bulk'",
    "UPDATE bid SET status='non_compliant' WHERE source='city_bulk'",
    "UPDATE bid SET status='compliant' WHERE bidder_name_raw='GFL Environmental Inc.' AND source='committee_award'",
    "UPDATE bid SET bid_price_numeric=1 WHERE bid_price IS NOT NULL",
    "UPDATE bid SET hst_basis='including'",
    "UPDATE bid SET price_header='Lot B'",
    "UPDATE bid SET supplier_id=9999 WHERE source='committee_award'",
    "INSERT INTO bid (document_number,bidder_name_raw,source) VALUES ('4553928310','Extra','other')",
])
def test_no_partial_export_when_original_evidence_or_roster_differs(conn, reviewed, sql):
    conn.execute(sql)
    changed = conn.total_changes
    out = io.StringIO()
    with pytest.raises(ValueError):
        city_overlap.audit(conn, reviewed, out)
    assert out.getvalue() == ""
    assert conn.total_changes == changed


@pytest.mark.parametrize("missing", [True, False])
def test_require_same_original_pdf(conn, reviewed, missing):
    report = city_overlap.REPORTS["4553928310"]
    path = reviewed / "documents/committee_award" / (report["sha256"] + ".pdf")
    if missing:
        path.unlink()
    else:
        path.write_bytes(b"%PDF-other")
    with pytest.raises(FileNotFoundError if missing else ValueError):
        city_overlap.audit(conn, reviewed, io.StringIO())


@pytest.mark.parametrize("state", ["pending", "gone", "changed"])
def test_original_bulk_rows_survive_a_different_committee_replay(conn, reviewed, state):
    query = "SELECT * FROM bid WHERE source='city_bulk' ORDER BY id"
    before = list(conn.execute(query))
    doc = "2305234907"
    if state == "gone":
        conn.execute("DELETE FROM background_pdf WHERE document_number=?", (doc,))
    else:
        conn.execute("UPDATE background_pdf SET sha256='other' WHERE document_number=?", (doc,))
        if state == "changed":
            db.mark_extracted(conn, "other", EXTRACTOR_VERSION, json.dumps({"contracts": []}))
    backfill_from_extraction(conn, "committee")
    out = io.StringIO()
    with pytest.raises(ValueError):
        city_overlap.audit(conn, reviewed, out)
    assert not out.getvalue()
    assert list(conn.execute(query)) == before
    assert conn.execute("SELECT COUNT(*) FROM bid WHERE source='committee_award' AND document_number=?",
                        (doc,)).fetchone()[0] == (6 if state == "pending" else 0)

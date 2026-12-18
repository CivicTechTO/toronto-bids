"""Receipts and cached forms for City Doc4711617964."""

import hashlib
import json

import pytest

from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import BackgroundPdf, Solicitation
from toronto_bids.sources import city_submissions
from toronto_bids.store import db


@pytest.fixture
def staged(conn, tmp_path, monkeypatch):
    doc = "4711617964"
    db.upsert_row(conn, Solicitation(
        doc, status="Awarded", source="odata", rfx_type="NRFP", odata_id="83d62fd0-82e1-4fea-99af-2825097cc6ce",
        issue_date="2024-12-13", submission_deadline="2025-01-31", division="Corporate Real Estate Management",
    ), overwrite=False)
    for url, digest in city_submissions.FORMS.items():
        db.upsert_row(conn, BackgroundPdf(url, document_number=doc, kind="award_summary", sha256=digest),
                      overwrite=False)
        if url.endswith("_XMJJgZ8jo2u-lXO8hgQWQ"):
            bids = [{"supplier_name": "Cti Working Environments Inc.", "amount_raw": "$79,695,950.67"}]
        else:
            bids = [{"supplier_name": name} for name in ("POI Business Interiors", "Nightingale", "Ergocentric")]
        form = {"contracts": [{"reference": "Doc" + doc, "bids": [dict(b, status="not_stated") for b in bids]}]}
        db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps(form))
    backfill_from_extraction(conn, "award_summary")
    build_supplier_dimension(conn)
    folder = tmp_path / "documents/city_bulk"
    folder.mkdir(parents=True)
    for url in city_submissions.REPORTS:
        raw = b"%PDF-test " + url.encode()
        digest = hashlib.sha256(raw).hexdigest()
        monkeypatch.setitem(city_submissions.REPORTS, url, digest)
        (folder / (digest + ".pdf")).write_bytes(raw)
    monkeypatch.setattr(city_submissions, "_pdftotext", lambda path: path.read_text())
    return tmp_path


def _facts(conn):
    return list(map(tuple, conn.execute("""
        SELECT id,first_seen,bidder_name_raw,bid_price,bid_price_numeric,status,source,supplier_id
        FROM bid ORDER BY id
    """)))


@pytest.mark.parametrize("cache_first", [True, False])
def test_technical_rejection_survives_ordinary_award_summary_backfill(conn, staged, cache_first):
    conn.execute("PRAGMA reverse_unordered_selects=ON")
    before = _facts(conn)
    assert len(before) == 4
    if cache_first:
        backfill_from_extraction(conn, "award_summary")
    assert city_submissions.import_submissions(conn, staged) == {"background_pdf": 2, "bid": 1}
    build_supplier_dimension(conn)
    after = _facts(conn)
    assert after[:-1] == before
    assert after[-1][2:-1] == ("OWO Management Inc.", None, None, "non_compliant", "city_bulk")
    assert after[-1][-1] is not None
    assert dict(conn.execute("""
        SELECT url,sha256 FROM background_pdf WHERE kind='city_bulk' AND reference IS NULL
          AND document_number='4711617964' AND text IS NOT NULL
    """)) == city_submissions.REPORTS
    assert conn.execute("SELECT COUNT(*) FROM award").fetchone()[0] == 0
    for _ in range(2):
        backfill_from_extraction(conn, "award_summary")
        build_supplier_dimension(conn)
        changed = conn.total_changes
        assert city_submissions.import_submissions(conn, staged) == {"background_pdf": 0, "bid": 0}
        assert conn.total_changes == changed
        assert _facts(conn) == after


@pytest.mark.parametrize("issue", [
    "UPDATE solicitation SET odata_id='other'",
    "UPDATE solicitation SET submission_deadline='2026-01-31'",
    "UPDATE solicitation SET source='other'",
    "UPDATE background_pdf SET sha256='wrong'",
    "UPDATE background_pdf SET url='other' WHERE url LIKE '%I1gQ3a0FTrWCUkUPiUglUQ'",
    "UPDATE background_pdf SET http_status=403",
    "INSERT INTO background_pdf(url,kind,document_number,http_status) "
    "VALUES ('new','award_summary','4711617964',403)",
    "DELETE FROM bid WHERE bidder_name_raw='Ergocentric'",
    "UPDATE bid SET source='other'",
    "UPDATE bid SET bid_price_numeric=70000000 WHERE bid_price IS NOT NULL",
    "UPDATE bid SET status='withdrawn' WHERE bid_price IS NOT NULL",
    "INSERT INTO bid (bidder_name_raw,document_number,source) VALUES ('OWO Management, Inc.','4711617964','other')",
    "INSERT INTO bid (bidder_name_raw,document_number,source,bid_price) "
    "VALUES ('Nightingale','4711617964','award_summary','$1')",
])
def test_refuse_changed_call_forms_or_bid_roster(conn, staged, issue):
    conn.execute(issue)
    before = conn.total_changes
    with pytest.raises(ValueError):
        city_submissions.import_submissions(conn, staged)
    assert conn.total_changes == before


def test_reject_altered_report_even_after_import(conn, staged):
    city_submissions.import_submissions(conn, staged)
    conn.execute("UPDATE background_pdf SET sha256='changed' WHERE url LIKE '%287133.pdf'")
    with pytest.raises(ValueError):
        city_submissions.import_submissions(conn, staged)


@pytest.mark.parametrize("missing", [True, False])
def test_require_both_receipts_before_import(conn, staged, missing):
    digest = list(city_submissions.REPORTS.values())[-1]
    path = staged / "documents/city_bulk" / (digest + ".pdf")
    if missing:
        path.unlink()
    else:
        path.write_bytes(b"%PDF-different")
    before = conn.total_changes
    with pytest.raises(FileNotFoundError if missing else ValueError):
        city_submissions.import_submissions(conn, staged)
    assert conn.total_changes == before


def test_keep_verified_entries_when_only_one_report_remains_indexed(conn, staged):
    city_submissions.import_submissions(conn, staged)
    before = _facts(conn)
    conn.execute("DELETE FROM background_pdf WHERE url LIKE '%287132.pdf'")
    assert city_submissions.import_submissions(conn, staged) == {"background_pdf": 1, "bid": 0}
    assert _facts(conn) == before


def test_refuse_changed_reviewed_status(conn, staged):
    city_submissions.import_submissions(conn, staged)
    conn.execute("UPDATE bid SET status='compliant' WHERE source='city_bulk'")
    with pytest.raises(ValueError):
        city_submissions.import_submissions(conn, staged)

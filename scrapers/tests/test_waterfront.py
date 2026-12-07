"""Offline tests for Waterfront Toronto monthly awarded-contracts capture."""

import hashlib
import json
from pathlib import Path

import pytest

from toronto_bids.export.document import build_export_document
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import waterfront as wf
from toronto_bids.store import db

FIXTURES = Path(__file__).parent / "fixtures" / "waterfront"
HTML = (FIXTURES / "awards.html").read_bytes()


def seed_cache(conn):
    for path in FIXTURES.glob("*.json"):
        if path.stem not in ("2017-09", "2021-10", "2025-07"):
            continue
        pilot = json.loads(path.read_text())
        db.mark_extracted(
            conn,
            hashlib.sha256(pilot["text"].encode()).hexdigest(),
            pilot["extractor_version"],
            json.dumps(pilot["result"]),
        )


class Page:
    def __init__(self, content=HTML):
        self.content = content
        self.urls = []

    def get_bytes(self, url):
        self.urls.append(url)
        return self.content


def test_parse_publication_covers_full_history():
    rows = wf.parse_publication(HTML)
    assert len(rows) == 510
    assert len({r["publication_month"] for r in rows}) == 111
    assert {r["publication_month"][:4] for r in rows} == {str(y) for y in range(2017, 2027)}


def test_parse_publication_rejects_layout_drift():
    with pytest.raises(ValueError, match="Unrecognized publication month"):
        wf.parse_publication(HTML.replace(b"July 2026", b"Unknown 2026"))
    with pytest.raises(ValueError):
        wf.parse_publication(b"<html>Unavailable</html>")


def test_capture_and_export_from_cached_extractions(conn, tmp_path):
    seed_cache(conn)
    page = Page()
    result = wf.capture_awards(conn, page, data_dir=tmp_path, limit=0, log=lambda _m: None)
    assert page.urls == [wf.URL]
    assert result["blocks"] == 510
    assert result["months"] == 111
    assert result["requests"] == 0
    assert result["awards"] > 0
    assert len(result["failures"]) == 108  # uncached months skipped under limit=0

    build_supplier_dimension(conn)
    awards = conn.execute(
        "SELECT supplier_name_raw, award_amount, publication_date, supplier_id "
        "FROM agency_award WHERE source='waterfront'"
    ).fetchall()
    assert len(awards) == result["awards"]
    assert all(r["supplier_id"] is not None for r in awards)

    doc = build_export_document(conn, generated_at="fixed")
    buyer = next(b for b in doc["buyers"] if b["slug"] == "waterfront-toronto")
    assert len(buyer["awards"]) == result["awards"]


def test_replay_cached_awards(conn, tmp_path):
    seed_cache(conn)
    wf.capture_awards(conn, Page(), data_dir=tmp_path, limit=0, log=lambda _m: None)
    replay = wf.replay_cached_awards(conn, data_dir=tmp_path, log=lambda _m: None)
    assert replay["awards"] > 0
    assert replay["failures"] == []

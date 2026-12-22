"""Offline tests for Waterfront Toronto monthly awarded-contracts capture."""

import hashlib
import json
from pathlib import Path

import pytest

from toronto_bids.export.document import build_export_document
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation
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


@pytest.fixture
def placeholder_ledger(conn, tmp_path):
    html = b"""<main><h2>List of Awarded Contracts</h2><dl><div>
        <dt>2025 Awarded Contracts</dt><dd><div class="field-content">
        <h3>May</h3><p>Supply by A and B. Design by C. Review by D.</p>
        <h3>April</h3><p>Excavation by E. Storage by F.</p>
        </div></dd></div></dl></main>"""
    wf._save_snapshot(tmp_path / "waterfront", html)
    results = {
        "2025-05": [
            {"title": "No award", "awards": []},
            {"title": "Supply", "reference": "unknown", "awards": [
                {"supplier_name": "A", "amount_raw": "$120"}, {"supplier_name": "B"},
            ]},
            {"title": "Design", "reference": "ARB Tender 13193", "awards": [{"supplier_name": "C"}]},
            {"title": "Review", "reference": "Review", "awards": [{"supplier_name": "D"}]},
        ],
        "2025-04": [
            {"title": "Excavation", "reference": "unknown", "awards": [{"supplier_name": "E"}]},
            {"title": "Storage", "reference": "  n/A ", "awards": [{"supplier_name": "F"}]},
        ],
    }
    digests = {}
    for row in wf.parse_publication(html):
        month = row["publication_month"]
        digests[month] = wf._sha(wf.extraction_text(month, [row]))
        db.mark_extracted(conn, digests[month], wf.EXTRACTOR_VERSION, json.dumps({"contracts": results[month]}))
    buyer = wf.seed_buyers(conn)["waterfront-toronto"]
    db.upsert_row(conn, AgencySolicitation(buyer, "unknown", title="Supply", status="awarded",
                                          source="waterfront"), overwrite=False)
    for supplier, amount in [("A", "$120"), ("B", None)]:
        db.upsert_row(conn, AgencyAward(
            buyer, "unknown", supplier, amount, award_date="2025-05", publication_date="2025-05",
            report_url=wf.URL, source="waterfront",
        ), overwrite=False)
    conn.commit()
    build_supplier_dimension(conn)
    return buyer, digests


def test_placeholder_moves_keep_award_identity_and_retire_only_after_full_replay(conn, tmp_path, placeholder_ledger):
    _, digests = placeholder_ledger
    cache = list(conn.execute("SELECT * FROM extraction_cache ORDER BY sha256"))
    identity = "SELECT id, first_seen, supplier_id FROM agency_award WHERE supplier_name_raw IN ('A', 'B') ORDER BY id"
    original = list(conn.execute(identity))
    assert len(original) == 2 and all(r["supplier_id"] for r in original)
    stats = wf.replay_cached_awards(conn, data_dir=tmp_path, only_extractions={digests["2025-05"]})
    assert stats["awards"] == 4 and stats["processed"] == [digests["2025-05"]]
    assert not conn.execute("SELECT 1 FROM agency_award WHERE native_ref='unknown'").fetchone()
    assert conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref='unknown'").fetchone()
    for _ in range(2):
        stats = wf.replay_cached_awards(conn, data_dir=tmp_path)
        assert stats["requests"] == 0 and not stats["failures"] and stats["awards"] == 6
        assert list(conn.execute(identity)) == original
        assert dict(conn.execute("SELECT native_ref, title FROM agency_solicitation")) == {
            "2025-05#2": "Supply", "ARB Tender 13193": "Design", "Review": "Review",
            "2025-04#1": "Excavation", "2025-04#2": "Storage",
        }
        assert dict(conn.execute("SELECT supplier_name_raw, native_ref FROM agency_award")) == {
            "A": "2025-05#2", "B": "2025-05#2", "C": "ARB Tender 13193", "D": "Review",
            "E": "2025-04#1", "F": "2025-04#2",
        }
        assert list(conn.execute("SELECT * FROM extraction_cache ORDER BY sha256")) == cache


@pytest.mark.parametrize("reason", ["uncached", "prior month", "unrelated", "portal", "bid", "other award"])
def test_incomplete_or_linked_placeholder_is_preserved(conn, tmp_path, placeholder_ledger, reason):
    buyer, digests = placeholder_ledger
    if reason == "uncached":
        conn.execute("DELETE FROM extraction_cache WHERE sha256=?", (digests["2025-04"],))
    elif reason == "prior month":
        db.upsert_row(conn, AgencyAward(buyer, "2025-03#1", "Other", publication_date="2025-03",
                                      source="waterfront"), overwrite=False)
    elif reason == "unrelated":
        conn.execute("UPDATE agency_solicitation SET title='Other'")
    elif reason == "portal":
        conn.execute("UPDATE agency_solicitation SET portal_url='https://example.org/old'")
    elif reason == "bid":
        db.upsert_row(conn, AgencyBid(buyer, "unknown", "Other", source="other"), overwrite=False)
    else:
        db.upsert_row(conn, AgencyAward(buyer, "unknown", "Other", source="other"), overwrite=False)
    conn.commit()
    held = conn.execute("SELECT * FROM agency_solicitation WHERE native_ref='unknown'").fetchone()
    assert wf.replay_cached_awards(conn, data_dir=tmp_path)["failures"] == []
    assert conn.execute("SELECT * FROM agency_solicitation WHERE native_ref='unknown'").fetchone() == held


def test_a_missing_award_blocks_only_the_incomplete_month_and_rolls_back_placeholder_moves(
    conn, tmp_path, placeholder_ledger
):
    buyer, digests = placeholder_ledger
    db.upsert_row(conn, AgencyAward(buyer, "Review", "D", publication_date="2025-05",
                                   source="waterfront"), overwrite=False)
    digest = digests["2025-05"]
    cached = json.loads(db.get_extraction(conn, digest, wf.EXTRACTOR_VERSION))
    cached["contracts"][-1]["awards"] = []
    db.mark_extracted(conn, digest, wf.EXTRACTOR_VERSION, json.dumps(cached))
    query = "SELECT * FROM agency_award WHERE publication_date='2025-05' ORDER BY id"
    before = list(conn.execute(query))
    stats = wf.replay_cached_awards(conn, data_dir=tmp_path)
    assert stats["failed"] == [digest] and stats["processed"] == [digests["2025-04"]]
    assert list(conn.execute(query)) == before


@pytest.mark.parametrize("collision", ["title", "earlier award", "same month"])
def test_occupied_placeholder_destination_blocks_only_that_month(conn, tmp_path, placeholder_ledger, collision):
    buyer, digests = placeholder_ledger
    if collision == "title":
        db.upsert_row(conn, AgencySolicitation(buyer, "2025-05#2", title="Other", source="waterfront"), overwrite=False)
    elif collision == "earlier award":
        db.upsert_row(conn, AgencyAward(buyer, "2025-05#2", "Other", publication_date="2025-03",
                                      source="waterfront"), overwrite=False)
    else:
        digest = digests["2025-05"]
        cached = json.loads(db.get_extraction(conn, digest, wf.EXTRACTOR_VERSION))
        cached["contracts"][2]["reference"] = "2025-05#2"
        db.mark_extracted(conn, digest, wf.EXTRACTOR_VERSION, json.dumps(cached))
    conn.commit()
    held = list(conn.execute("SELECT * FROM agency_award WHERE publication_date != '2025-04' ORDER BY id"))
    stats = wf.replay_cached_awards(conn, data_dir=tmp_path)
    assert stats["failed"] == [digests["2025-05"]] and stats["processed"] == [digests["2025-04"]]
    assert "2025-05#2" in stats["failures"][0][1]
    assert list(conn.execute("SELECT * FROM agency_award WHERE publication_date != '2025-04' ORDER BY id")) == held
    assert conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref='unknown'").fetchone()


@pytest.mark.parametrize("cached", [True, False])
@pytest.mark.parametrize("invalid", [
    {},
    {"contracts": []},
    {"contracts": [{"awards": [{"supplier_name": "A"}]}, {}]},
    {"contracts": [{"awards": [{"supplier_name": "A"}]}, {"awards": []}]},
    {"contracts": [{"awards": [{"supplier_name": "A"}, {"supplier_name": "", "amount_raw": "$24,000"}]}]},
    {"contracts": [{"awards": [{"supplier_name": "A"}]}, {"awards": [{"supplier_name": None}]}]},
    {"contracts": [{"awards": [{"supplier_name": "A"}]}, {"awards": "bad"}]},
    None,
])
def test_invalid_month_cannot_replace_supported_awards(conn, tmp_path, cached, invalid):
    month = "2023-03"
    rows = [r for r in wf.parse_publication(HTML) if r["publication_month"] == month]
    digest = wf._sha(wf.extraction_text(month, rows))
    options = dict(data_dir=tmp_path, only_extractions={digest}, log=lambda _: None)
    original = {"contracts": [{"awards": [{"supplier_name": "A"}, {"supplier_name": "B"}]}]}
    db.mark_extracted(conn, digest, wf.EXTRACTOR_VERSION, json.dumps(original))
    assert wf.capture_awards(conn, Page(), cached_only=True, **options)["awards"] == 2
    before = list(conn.execute("SELECT * FROM agency_award ORDER BY id"))
    conn.execute("DELETE FROM extraction_cache")
    conn.commit()

    if cached:
        payload = json.dumps(invalid) if invalid is not None else None
        db.mark_extracted(conn, digest, wf.EXTRACTOR_VERSION, payload)
        stats = wf.replay_cached_awards(conn, **options)
        assert db.get_extraction(conn, digest, wf.EXTRACTOR_VERSION) == payload
    else:
        class InvalidResponse:
            def extract(self, text):
                return invalid

        stats = wf.capture_awards(conn, Page(), client=InvalidResponse(), **options)
        assert not db.is_extracted(conn, digest, wf.EXTRACTOR_VERSION)
    assert stats["requests"] == int(not cached)
    assert stats["failed"] == [digest] and stats["processed"] == []
    assert stats["failures"][0][0] == "waterfront:2023-03"
    assert list(conn.execute("SELECT * FROM agency_award ORDER BY id")) == before


def test_march_dewatering_recipient_comes_from_the_matching_project_report(conn, tmp_path):
    # The ledger only names the construction manager in the "awarded by" clause.
    month = "2023-03"
    blocks = [r for r in wf.parse_publication(HTML) if r["publication_month"] == month]
    line, = [r["raw_text"] for r in blocks if "CC6567" in r["raw_text"]]
    title = line.split(" ($313,750)")[0]
    wrong = {"title": title, "awards": [{"supplier_name": "Ellis Don Civil Ltd", "amount_raw": "$313,750"}]}
    cached = json.dumps({"contracts": [wrong]})
    digest = hashlib.sha256(wf.extraction_text(month, blocks).encode()).hexdigest()
    db.mark_extracted(conn, digest, wf.EXTRACTOR_VERSION, cached)
    for _ in range(2):
        stats = wf.capture_awards(conn, Page(), data_dir=tmp_path, cached_only=True, log=lambda _: None)
        assert stats["requests"] == 0 and stats["failures"] == []
        row, = conn.execute("SELECT * FROM agency_award WHERE publication_date='2023-03'")
        assert row["supplier_name_raw"] == "WJ Groundwater"
        assert row["award_amount"] == "$313,750" and row["award_amount_numeric"] == 313750
        assert row["report_url"] == wf.URL
        assert not conn.execute("SELECT * FROM agency_bid").fetchall()
    assert db.get_extraction(conn, digest, wf.EXTRACTOR_VERSION) == cached
    award = wrong["awards"][0]
    for period, source, heading, claim in [
        ("2023-04", blocks, title, award),
        (month, [], title, award),
        (month, blocks, "Different contract", award),
        (month, blocks, title, dict(award, amount_raw="$332,261.25")),
        (month, [{"raw_text": line.replace("awarded by", "awarded to")}], title, award),
    ]:
        assert wf._recipient(period, source, heading, claim) == "Ellis Don Civil Ltd"


def test_matching_recipient_and_price_cannot_identify_a_legacy_placeholder_twice(
    conn, tmp_path, placeholder_ledger
):
    # The ledger can publish the same supplier and amount twice in one month.
    # An old record under "unknown" cannot distinguish the two positions.
    _, digests = placeholder_ledger
    digest = digests["2025-05"]
    cached = json.loads(db.get_extraction(conn, digest, wf.EXTRACTOR_VERSION))
    cached["contracts"].append({
        "title": "Second supply line", "reference": "unknown",
        "awards": [{"supplier_name": "A", "amount_raw": "$120"}],
    })
    db.mark_extracted(conn, digest, wf.EXTRACTOR_VERSION, json.dumps(cached))
    conn.commit()
    month = "SELECT * FROM agency_award WHERE publication_date='2025-05' ORDER BY id"
    before = list(conn.execute(month))
    stats = wf.replay_cached_awards(conn, data_dir=tmp_path)
    assert stats["failed"] == [digest] and stats["processed"] == [digests["2025-04"]]
    assert "Ambiguous Waterfront" in stats["failures"][0][1]
    assert list(conn.execute(month)) == before

    # When both are new, distinct source positions must survive identical prices.
    conn.execute("DELETE FROM agency_award WHERE native_ref='unknown' AND supplier_name_raw='A'")
    conn.commit()
    assert not wf.replay_cached_awards(conn, data_dir=tmp_path)["failures"]
    assert [r[0] for r in conn.execute(
        "SELECT native_ref FROM agency_award WHERE supplier_name_raw='A' ORDER BY 1"
    )] == ["2025-05#2", "2025-05#5"]

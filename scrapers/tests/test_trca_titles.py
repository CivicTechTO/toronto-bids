"""Reject changed evidence before replacing an unrelated TRCA Board heading."""

from importlib import resources
import json
import tomllib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.linking.agency_portal import reviewed_links
from toronto_bids.models import AgencySolicitation, BackgroundPdf
from toronto_bids.sources import trca_review
from toronto_bids.store import db


def _cache(conn, url, digest, contracts):
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))


def _titles(conn):
    return dict(conn.execute("SELECT native_ref,title FROM agency_solicitation WHERE source='trca_board'"))


def test_title_overrides_never_compete_with_portal_links_or_each_other():
    raw = resources.files("toronto_bids.data").joinpath("trca_unlinked_titles.toml")
    corrections = tomllib.loads(raw.read_text("utf-8"))["titles"]
    refs = {entry["native_ref"] for entry in corrections}
    assert len(refs) == len(corrections)
    assert refs.isdisjoint(r["native_ref"] for r in reviewed_links("trca_board"))
    assert {r["native_ref"] for r in corrections if r.get("missing_date")} == {
        "10003898", "10041619", "10042472",
    }
    for entry in corrections:
        assert ("closing_date" in entry) != entry.get("missing_date", False)
        assert entry["title"] not in {entry["stale_title"], entry.get("alternate_title")}
        assert "portal_url" not in entry


@pytest.mark.parametrize("previous", ["stale_title", "alternate_title"])
def test_same_humber_bay_heading_recovers_the_four_distinct_tenders(conn, previous):
    buyer = seed_buyers(conn)["trca"]
    expected = {
        "10037330": "Supply and Delivery of 6,300 tonnes of 2 – 4 tonne Non-Stackable Armour Stone",
        "10037422": "Supply and Delivery of 4,600 tonnes of 3 – 5 tonne Non-Stackable Armour Stone",
        "10037331": "Supply and Delivery of 2,350 tonnes of 3 – 5 Tonne Stackable Armour Stone",
        "10037333": "Supply and Delivery of 4,700 tonnes of 300mm to 600mm Rip Rap",
    }
    contracts = []
    for ref, title in expected.items():
        entry = trca_review._reviewed_titles()[ref]
        assert entry["stale_title"] == "2022 UNFUNDED PRIORITIES"
        assert entry["report_url"].endswith("=10689")
        db.upsert_row(conn, AgencySolicitation(
            buyer, ref, entry[previous], closing_date="2022-03-30", source="trca_board",
        ), overwrite=False)
        contracts.append({"reference": ref, "title": title, "closed_date": "2022-03-30",
                          "bids": [{"supplier_name": "Supplier for " + ref}]})
    source = trca_review._reviewed_titles()["10037330"]
    _cache(conn, source["report_url"], source["sha256"], contracts)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert _titles(conn) == expected
        assert dict(conn.execute("SELECT native_ref,bidder_name_raw FROM agency_bid")) == {
            ref: "Supplier for " + ref for ref in expected
        }
        assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE portal_url IS NOT NULL").fetchone()
        assert not conn.execute("SELECT 1 FROM agency_award").fetchone()
        cached = conn.execute("SELECT result_json FROM extraction_cache").fetchone()[0]
        assert json.loads(cached)["contracts"] == contracts


@pytest.mark.parametrize("ref", ["10003898", "10041619", "10042472", "10040440"])
@pytest.mark.parametrize("change", [
    None, "source_url", "digest", "reference", "title", "cached_close", "stored_close", "linked", "empty", "edited",
])
def test_correction_requires_exact_source_subject_and_closing_date(conn, ref, change):
    buyer = seed_buyers(conn)["trca"]
    entry = trca_review._reviewed_titles()[ref]
    before = "Reviewed by hand" if change == "edited" else entry["stale_title"]
    closed = entry.get("closing_date")
    portal = "https://example.org/notice" if change == "linked" else None
    db.upsert_row(conn, AgencySolicitation(
        buyer, ref, before, closing_date="2026-01-01" if change == "stored_close" else closed,
        portal_url=portal, source="trca_board",
    ), overwrite=False)
    contract = {
        "reference": "10000000" if change == "reference" else ref,
        "title": "Something else" if change == "title" else entry["title"],
        "closed_date": "2026-01-01" if change == "cached_close" else closed,
        "awards": [] if change == "empty" else [{"supplier_name": "Reviewed firm"}],
    }
    _cache(conn, entry["report_url"] + ("0" if change == "source_url" else ""),
           "a" * 64 if change == "digest" else entry["sha256"], [contract])
    backfill_from_extraction(conn, "trca")
    assert _titles(conn)[ref] == (before if change else entry["title"])
    assert conn.execute("SELECT portal_url FROM agency_solicitation WHERE native_ref=?", (ref,)).fetchone()[0] == portal

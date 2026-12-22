"""The annual procurement and revision schedules each have two eSCRIBE URLs."""

import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.models import AgencyAward, AgencySolicitation, BackgroundPdf
from toronto_bids.sources import trca_annual
from toronto_bids.store import db


def _stage(conn, url, digest):
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": [
        {"title": "Services", "awards": [{"supplier_name": "One", "amount_raw": "$20"},
                                         {"supplier_name": "Two", "amount_raw": "$10"}]},
        {"title": "Separate", "awards": [{"supplier_name": "One", "amount_raw": "$20"}]},
    ]}))


def _existing(conn, buyer, url):
    for i, title in enumerate(("Services", "Separate"), 1):
        ref = url + f"#{i}"
        db.upsert_row(conn, AgencySolicitation(buyer, ref, title, "awarded", source="trca_board"), overwrite=False)
        names = [("One", "$20")] + ([("Two", "$10")] if i == 1 else [])
        for name, amount in names:
            db.upsert_row(conn, AgencyAward(
                buyer, ref, name, amount, report_url=url, source="trca_board",
            ), overwrite=False)


def _facts(conn):
    return list(map(tuple, conn.execute("""
        SELECT id,native_ref,supplier_name_raw,award_amount,report_url FROM agency_award ORDER BY id
    """)))


@pytest.mark.parametrize("primary,other,digest", trca_annual.SCHEDULES)
@pytest.mark.parametrize("reverse", [False, True])
def test_identical_annual_reports_keep_the_original_positions_and_ids(conn, primary, other, digest, reverse):
    buyer = seed_buyers(conn)["trca"]
    for url in ([other, primary] if reverse else [primary, other]):
        _stage(conn, url, digest)
        _existing(conn, buyer, url)
    expected = [row for row in _facts(conn) if row[-1] == primary]
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert _facts(conn) == expected
        assert {r[0] for r in conn.execute("SELECT native_ref FROM agency_solicitation")} == {
            primary + "#1", primary + "#2",
        }
    assert conn.execute("SELECT count(*) FROM background_pdf").fetchone()[0] == 2
    assert conn.execute("SELECT count(*) FROM extraction_cache").fetchone()[0] == 1


@pytest.mark.parametrize("first", [0, 1])
def test_either_schedule_alone_is_usable_and_a_pending_copy_does_not_duplicate_it(conn, first):
    seed_buyers(conn)
    pair = trca_annual.SCHEDULES[0]
    original, other, digest = pair[first], pair[1-first], pair[2]
    _stage(conn, original, digest)
    backfill_from_extraction(conn, "trca")
    before = _facts(conn)
    assert len(before) == 3 and {r[-1] for r in before} == {original}
    _stage(conn, other, digest)
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (original,))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert _facts(conn) == before
    conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (digest, original))
    backfill_from_extraction(conn, "trca")
    assert len(_facts(conn)) == 3
    assert {row[-1] for row in _facts(conn)} == {pair[0]}
    assert conn.execute("SELECT count(*) FROM agency_solicitation").fetchone()[0] == 2


def test_pending_partial_table_protects_only_its_exact_awards(conn):
    buyer = seed_buyers(conn)["trca"]
    first, other, digest = trca_annual.SCHEDULES[1]
    _stage(conn, first, digest)
    _stage(conn, other, digest)
    _existing(conn, buyer, first)
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (first,))
    conn.execute("DELETE FROM agency_award WHERE supplier_name_raw='Two'")
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert {(r[1], r[2], r[-1]) for r in _facts(conn)} == {
            (first + "#1", "One", first), (first + "#2", "One", first), (other + "#1", "Two", other),
        }


def test_unrelated_url_and_changed_source_are_never_absorbed(conn):
    seed_buyers(conn)
    first, other, digest = trca_annual.SCHEDULES[0]
    _stage(conn, first, digest)
    _stage(conn, first + "0", digest)
    backfill_from_extraction(conn, "trca")
    assert len(_facts(conn)) == 6
    _stage(conn, other, "changed")
    before = _facts(conn)
    with pytest.raises(RuntimeError, match="annual"):
        backfill_from_extraction(conn, "trca")
    assert _facts(conn) == before


def test_only_exact_unlinked_empty_headings_can_retire(conn):
    buyer = seed_buyers(conn)["trca"]
    first, other, digest = trca_annual.SCHEDULES[0]
    for url in (first, other):
        _stage(conn, url, digest)
        _existing(conn, buyer, url)
    conn.execute("UPDATE agency_solicitation SET title='Different' WHERE native_ref=?", (other + "#1",))
    conn.execute("UPDATE agency_solicitation SET portal_url='retained' WHERE native_ref=?", (other + "#2",))
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT count(*) FROM agency_solicitation").fetchone()[0] == 4

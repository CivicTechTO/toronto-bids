"""TRCA annual summaries identify a winning respondent and a separate contract cost."""

from collections import Counter
import hashlib
import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.models import BackgroundPdf
from toronto_bids.sources import trca_annual, trca_procurements as procurement
from toronto_bids.store import db


PRIMARY, OTHER, SHA = trca_annual.SCHEDULES[0]
BOARD = "https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=12936"
TEXT = "Attachment 1 – Summary of Procurements\nAwarded Bidder    Contract Cost"
CONTRACTS = [{"title": "A fourth project", "awards": [{"supplier_name": "ABC", "amount_raw": "$80"}]}]
LINK = [12936, "10038153", "Ashland Construction Group", "$1,221,145", "2022-10-28"]


def _stage(conn, url=PRIMARY, sha=SHA, text=TEXT, contracts=CONTRACTS):
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=sha, text=text), overwrite=False)
    db.mark_extracted(conn, sha, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))


def _board(conn, *, name=LINK[2], cost=LINK[3], date=LINK[4], sha="board-pdf", ref=LINK[1]):
    _stage(conn, BOARD, sha, "Board minutes", [{
        "title": "Albion Hills Conservation Park Asphalt Resurfacing", "reference": ref, "decision_date": date,
        "awards": [{"supplier_name": name, "amount_raw": cost}],
    }])


@pytest.fixture
def reviewed(conn, monkeypatch):
    seed_buyers(conn)
    example = {
        "documents": {"16645": [PRIMARY, SHA], "12936": [BOARD, "board-pdf"]},
        "summary": [{
            "document": 16645, "text_sha256": hashlib.sha256(TEXT.encode()).hexdigest(),
            "response_sha256": procurement.response_digest(CONTRACTS),
            "rows": [
                [3, 5, "highest", "East", "Meals", "Caterer", "$90,000.00"],
                [3, 6, "lowest", "West", "Meals", "Caterer", "$90,000.00"],
                [4, 1, "limited", "Renewal", "", "Caterer", "$28,650.25"],
                [5, 7, "lowest", "Albion Hills", "Roads", "Ashland Construction Group Ltd.", "$1,221,144.60", LINK],
            ],
        }],
    }
    monkeypatch.setattr(procurement, "register", lambda: example)
    return conn


def _snapshot(conn):
    return {table: list(map(tuple, conn.execute(f"SELECT {cols} FROM {table} ORDER BY id"))) for table, cols in (
        ("agency_solicitation", "id,native_ref,title,status"),
        ("agency_bid", "id,native_ref,bidder_name_raw,report_url,bid_price,hst_basis,status,lot,result_stage"),
        ("agency_award", "id,native_ref,supplier_name_raw,report_url,award_amount,award_date"),
    )}


def test_printed_costs_and_independent_calls_survive_both_url_orders(reviewed):
    c = reviewed
    _stage(c, OTHER)
    _stage(c)
    _board(c)
    responses = list(map(tuple, c.execute("SELECT * FROM extraction_cache")))
    backfill_from_extraction(c, "trca")
    snap = _snapshot(c)
    assert len(snap["agency_solicitation"]) == 5
    assert {s[2] for s in snap["agency_solicitation"]} >= {"East — Meals", "West — Meals", "Renewal"}
    assert len(snap["agency_award"]) == 5
    assert len(snap["agency_bid"]) == 3
    assert all(b[3:] == (PRIMARY, None, None, "not_stated", None, None) for b in snap["agency_bid"])
    assert {b[1] for b in snap["agency_bid"]} == {PRIMARY + "#page=3&row=5", PRIMARY + "#page=3&row=6", LINK[1]}
    assert {b[2] for b in snap["agency_bid"] if b[1] == LINK[1]} == {"Ashland Construction Group Ltd."}
    assert {a[2:] for a in snap["agency_award"] if a[1] == LINK[1]} == {(LINK[2], BOARD, LINK[3], LINK[4])}
    assert Counter(a[4:] for a in snap["agency_award"] if a[2] == "Caterer") == {
        ("$90,000.00", None): 2, ("$28,650.25", None): 1,
    }
    backfill_from_extraction(c, "trca")
    assert _snapshot(c) == snap
    assert list(map(tuple, c.execute("SELECT * FROM extraction_cache"))) == responses


@pytest.mark.parametrize("change", [
    None, {"name": "Another bidder"}, {"cost": "$1,221,999"}, {"date": "2022-10-27"},
    {"ref": "10001111"}, {"sha": "other-board"},
])
def test_join_to_existing_cost_requires_the_reviewed_source_and_exact_award(reviewed, change):
    _stage(reviewed)
    if change:
        _board(reviewed, **change)
    backfill_from_extraction(reviewed, "trca")
    assert {b[2] for b in _snapshot(reviewed)["agency_bid"]} == {"Caterer"}


@pytest.mark.parametrize("column", ["text", "response"])
def test_changed_evidence_aborts_before_the_sweep(reviewed, column):
    c = reviewed
    _stage(c)
    backfill_from_extraction(c, "trca")
    before = _snapshot(c)
    if column == "text":
        c.execute("UPDATE background_pdf SET text='Changed'")
    else:
        c.execute("UPDATE extraction_cache SET result_json=?", (json.dumps({"contracts": []}),))
    with pytest.raises(RuntimeError, match="TRCA procurement"):
        backfill_from_extraction(c, "trca")
    assert _snapshot(c) == before


@pytest.mark.parametrize("first,second", [(PRIMARY, OTHER), (OTHER, PRIMARY)])
def test_pending_copy_neither_revokes_nor_duplicates_reported_positions(reviewed, first, second):
    c = reviewed
    _stage(c, first)
    backfill_from_extraction(c, "trca")
    before = _snapshot(c)
    assert {b[3] for b in before["agency_bid"]} == {first}
    _stage(c, second)
    c.execute("UPDATE background_pdf SET sha256='waiting' WHERE url=?", (first,))
    backfill_from_extraction(c, "trca")
    assert _snapshot(c) == before
    c.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (SHA, first))
    backfill_from_extraction(c, "trca")
    after = _snapshot(c)
    assert {b[3] for b in after["agency_bid"]} == {PRIMARY}
    assert {a[3] for a in after["agency_award"]} == {PRIMARY}
    assert list(map(len, after.values())) == [4, 2, 4]


def test_unavailable_report_retires_only_unlinked_positions(reviewed):
    c = reviewed
    _stage(c)
    _board(c)
    backfill_from_extraction(c, "trca")
    c.execute("UPDATE agency_solicitation SET portal_url='https://example.org/notice' WHERE title='Renewal'")
    c.execute("DELETE FROM background_pdf WHERE url=?", (PRIMARY,))
    backfill_from_extraction(c, "trca")
    rows = _snapshot(c)
    assert all(s[2] not in ("East — Meals", "West — Meals") for s in rows["agency_solicitation"])
    assert any(s[2] == "Renewal" for s in rows["agency_solicitation"])
    assert not rows["agency_bid"]
    assert [a[1] for a in rows["agency_award"]] == [LINK[1]]


def test_register_boundaries_and_cross_checks():
    data = procurement.register()
    lookup = {(s["document"], row[0], row[1]): row for s in data["summary"] for row in s["rows"]}
    assert len(lookup) == sum(len(s["rows"]) for s in data["summary"]) == 1041
    assert Counter(r[2] for r in lookup.values()) == {"highest": 277, "lowest": 577, "limited": 183, "roster": 4}
    assert sum(len(r) == 8 for r in lookup.values()) == 290
    for k, row in lookup.items():
        assert row[3] and row[5] and row[6].startswith("$")
        if len(row) == 8:
            doc, ref, name, amount, date = row[-1]
            assert str(doc) in data["documents"] and name and ref and amount
            assert row[2] != "limited"
    assert lookup[5571, 37, 5][5:] == ["Tony K Roofing Inc.", "$10,500.00"]
    assert lookup[5571, 52, 3][5].startswith("Thornton Tomas")
    assert lookup[7129, 7, 4][5:] == ["RWH Engineering Inc.", "$18,750.00"]
    assert lookup[16645, 14, 20][5:] == ["Benard and Associates", "$30,000.00"]
    centres = [lookup[14222, *idx] for idx in ((5, 8), (7, 2), (10, 2))]
    assert len({r[3] for r in centres}) == 3
    assert all(r[5:] == ["Gordon Food Service Canada Ltd.", "$90,000.00"] for r in centres)
    assert not any((14222, 12, i) in lookup for i in (3, 6, 7))
    assert (16645, 2, 8) not in lookup
    assert (12376, 1, 7) not in lookup
    assert lookup[16645, 7, 15][6] == "$13,956.41"
    assert lookup[16645, 15, 3][5] == "S.L. NATURAL FIBRE PRODUCTS INC."


def test_a_missing_target_does_not_strand_supplemental_bids_in_an_empty_archive(reviewed):
    c = reviewed
    _stage(c)
    _board(c)
    backfill_from_extraction(c, "trca")
    assert len(_snapshot(c)["agency_bid"]) == 3
    c.execute("DELETE FROM background_pdf")
    backfill_from_extraction(c, "trca")
    assert not _snapshot(c)["agency_bid"]
    assert not any("&row=" in a[1] for a in _snapshot(c)["agency_award"])


def test_pending_minutes_protect_an_already_verified_bid_only(reviewed):
    c = reviewed
    _stage(c)
    _board(c)
    backfill_from_extraction(c, "trca")
    original = _snapshot(c)
    c.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (BOARD,))
    backfill_from_extraction(c, "trca")
    assert _snapshot(c) == original
    c.execute("DELETE FROM agency_bid WHERE native_ref=?", (LINK[1],))
    backfill_from_extraction(c, "trca")
    assert len(_snapshot(c)["agency_bid"]) == 2
    c.execute("UPDATE background_pdf SET sha256='board-pdf' WHERE url=?", (BOARD,))
    backfill_from_extraction(c, "trca")
    assert len(_snapshot(c)["agency_bid"]) == 3


def test_loss_of_summary_text_cannot_silently_erase_reviewed_rows(reviewed):
    c = reviewed
    _stage(c)
    backfill_from_extraction(c, "trca")
    before = _snapshot(c)
    c.execute("UPDATE background_pdf SET text=NULL WHERE url=?", (PRIMARY,))
    with pytest.raises(RuntimeError, match="TRCA procurement"):
        backfill_from_extraction(c, "trca")
    assert _snapshot(c) == before


def test_roster_members_share_one_heading_with_no_inferred_cost_or_bid(reviewed):
    c = reviewed
    procurement.register()["summary"][0]["rows"].append(
        [7, 2, "roster", "Public pools", "Chemicals", ["Blue", "Green", "East"], "$80,000.00"])
    _stage(c, OTHER)
    backfill_from_extraction(c, "trca")
    ref = PRIMARY + "#page=7&row=2"

    def check(source):
        snap = _snapshot(c)
        assert [s[2:] for s in snap["agency_solicitation"] if s[1] == ref] == [("Public pools — Chemicals", "awarded")]
        assert sorted(a[2:] for a in snap["agency_award"] if a[1] == ref) == [
            (name, source, None, None) for name in ("Blue", "East", "Green")]
        assert not any(b[1] == ref for b in snap["agency_bid"])
        return snap

    before = check(OTHER)
    c.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (OTHER,))
    _stage(c)
    backfill_from_extraction(c, "trca")
    assert check(OTHER) == before
    c.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (SHA, OTHER))
    backfill_from_extraction(c, "trca")
    after = check(PRIMARY)
    backfill_from_extraction(c, "trca")
    assert check(PRIMARY) == after
    c.execute("DELETE FROM background_pdf")
    backfill_from_extraction(c, "trca")
    assert not any(r[1] == ref for rows in _snapshot(c).values() for r in rows)


def test_reviewed_roster_positions_keep_the_shared_cost_only_in_the_table():
    rosters = {(s["document"], p, i): (names, value)
               for s in procurement.register()["summary"]
               for p, i, mode, _, _, names, value, *_ in s["rows"] if mode == "roster"}
    assert {k: (len(names), value) for k, (names, value) in rosters.items()} == {
        (5571, 56, 1): (4, "$90,200.00"), (5571, 57, 2): (2, "$240,000.00"),
        (5571, 57, 3): (3, "$95,830.08"), (12376, 23, 7): (2, "$118,957"),
    }
    assert rosters[5571, 57, 3][0] == ["Water & Ice North America Inc.", "SP&S", "Glen Chemicals"]
    assert rosters[12376, 23, 7][0][0] == "Carden Demolition & Excavation Inc"
    assert all(len(names) == len(set(names)) and all(names) for names, _ in rosters.values())

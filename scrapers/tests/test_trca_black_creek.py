"""A CreateTO award appears in three information reports received by TRCA."""

import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.models import AgencyAward, AgencySolicitation, BackgroundPdf
from toronto_bids.store import db

_BASE = "https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId="
_STAFF = _BASE + "15739"
_MINUTES = _BASE.replace("filestream", "FileStream") + "15799"
_UPDATE = _BASE + "20685"
_SHA = {
    _STAFF: "7b151968d3dbf199496e47c7e69fc56e225989de13a877b773aec3f5604b321e",
    _MINUTES: "ceebcd6a96c9e391756f94226eee3d51047b62a9ebd1fcc8eea05c34d3aaf035",
    _UPDATE: "33e54cd831bb73a8aac027110a464a1e84f523878b555ce39ce585b912e2c2d2",
}
_NAME = "Hariri Pontarini Architects"


def _item(url):
    title = ("Architectural services, design development options and feasibility analysis for the "
             "Black Creek Pioneer Village parking facility")
    base = dict(reference="RFP", title=title, stage="single_stage", solicitation_type="RFP",
                buyer="CreateTO on behalf of Toronto and Region Conservation Authority (TRCA)",
                posted_date="2023-09-26", closed_date="2023-10-24", decision_date="2024-01-26",
                decision_body="Board of Directors", awards=[dict(supplier_name=_NAME)], declared_submissions=15)
    if url == _MINUTES:
        base.update(reference=None, title=title.replace("services,", "services and"), posted_date=None,
                    closed_date=None, declared_submissions=None, buyer=base["buyer"].replace("TO ", "TO, "))
    if url == _UPDATE:
        base.update(reference="RFP for Architectural Services", buyer="CreateTO",
                    title="Architectural Services for The Village at Black Creek parking facility feasibility "
                          "analysis and potential planning application process",
                    posted_date=None, closed_date=None, decision_date=None, decision_body="evaluation committee",
                    awards=[dict(supplier_name=_NAME + " (HPA)")])
    return base


def _stage(conn, url, items, digest=None):
    digest = digest or _SHA[url]
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": items}))


def _legacy(conn, url, *, link=None):
    buyer = seed_buyers(conn)["trca"]
    item = _item(url)
    ref = {_STAFF: url, _MINUTES: url + "#6", _UPDATE: "RFP FOR ARCHITECTURAL SERVICES"}[url]
    db.upsert_row(conn, AgencySolicitation(
        buyer, ref, item["title"], "awarded", item["posted_date"], item["closed_date"], link, "trca_board",
    ), overwrite=False)
    db.upsert_row(conn, AgencyAward(
        buyer, ref, item["awards"][0]["supplier_name"], award_date=item["decision_date"],
        report_url=url, source="trca_board",
    ), overwrite=False)


@pytest.mark.parametrize("url", _SHA)
def test_information_receipt_retires_just_its_own_empty_alias(conn, url):
    _legacy(conn, url)
    _stage(conn, url, ([{}] * 5 if url == _MINUTES else []) + [_item(url)])
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        for table in ("agency_solicitation", "agency_bid", "agency_award"):
            assert not conn.execute(f"SELECT * FROM {table}").fetchall()
        assert json.loads(conn.execute("SELECT result_json FROM extraction_cache").fetchone()[0])[
            "contracts"][-1] == _item(url)


def test_unrelated_minutes_keep_their_position_and_linked_headings_survive(conn):
    _legacy(conn, _MINUTES, link="https://example.org/held")
    _stage(conn, _MINUTES, [{}] * 5 + [_item(_MINUTES), dict(
        title="Other design", awards=[dict(supplier_name="Other architect", amount_raw="$300")])])
    backfill_from_extraction(conn, "trca")
    assert list(map(tuple, conn.execute("SELECT native_ref,award_amount FROM agency_award"))) == [
        (_MINUTES + "#7", "$300")]
    assert conn.execute("SELECT portal_url FROM agency_solicitation WHERE native_ref=?",
                        (_MINUTES + "#6",)).fetchone()[0] == "https://example.org/held"


@pytest.mark.parametrize("change", ["hash", "position", "buyer", "award", "count", "bids", "date"])
def test_changes_to_the_reviewed_claim_stop_the_rebuild(conn, change):
    _legacy(conn, _STAFF)
    item = _item(_STAFF)
    if change == "buyer":
        item["buyer"] = "TRCA"
    if change == "award":
        item["awards"][0]["amount_raw"] = "$100"
    if change == "count":
        item["declared_submissions"] = 17
    if change == "bids":
        item["bids"] = [dict(supplier_name=_NAME)]
    if change == "date":
        item["posted_date"] = "2023-09-25"
    _stage(conn, _STAFF, ([{}] if change == "position" else []) + [item],
           "changed" if change == "hash" else None)
    conn.commit()
    with pytest.raises(ValueError, match="Black Creek"):
        backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT supplier_name_raw FROM agency_award").fetchone()[0] == _NAME
    assert conn.execute("SELECT native_ref FROM agency_solicitation").fetchone()[0] == _STAFF


def test_pending_update_does_not_revoke_its_existing_record(conn):
    _legacy(conn, _UPDATE)
    _stage(conn, _UPDATE, [_item(_UPDATE)])
    conn.execute("DELETE FROM extraction_cache")
    _stage(conn, _STAFF, [_item(_STAFF)])
    backfill_from_extraction(conn, "trca")
    assert list(map(tuple, conn.execute("SELECT report_url FROM agency_award"))) == [(_UPDATE,)]


def test_unrelated_activity_keeps_a_pending_architecture_update(conn):
    _legacy(conn, _UPDATE)
    _stage(conn, _UPDATE, [_item(_UPDATE)])
    conn.execute("DELETE FROM extraction_cache")
    _stage(conn, _MINUTES, [{}] * 5 + [_item(_MINUTES), dict(
        title="New project", awards=[dict(supplier_name="Other firm", amount_raw="$300")])])
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert {tuple(r) for r in conn.execute("SELECT native_ref,report_url FROM agency_award")} == {
            ("RFP FOR ARCHITECTURAL SERVICES", _UPDATE), (_MINUTES + "#7", _MINUTES),
        }
    _stage(conn, _UPDATE, [_item(_UPDATE)])
    backfill_from_extraction(conn, "trca")
    assert [tuple(r) for r in conn.execute("SELECT native_ref,report_url FROM agency_award")] == [
        (_MINUTES + "#7", _MINUTES),
    ]

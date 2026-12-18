"""Offline replay uses the same observations as a live portal capture."""
from datetime import UTC, datetime
import json
from pathlib import Path

import httpx
import pytest

from toronto_bids import cli, config
from toronto_bids.buyers import seed_buyers
from toronto_bids.models import PortalListing
from toronto_bids.sources import bonfire, portal_metadata
from toronto_bids.store import db

FIXTURES = Path(__file__).parent / "fixtures"


def _record(tmp_path, folder, url, data, day=1, status=200):
    response = httpx.Response(status, content=data, request=httpx.Request("GET", url))
    bonfire._record(response, tmp_path / "agencies" / folder, datetime(2026, 12, day, tzinfo=UTC))


def test_replay_chooses_verified_latest_notices_and_preserves_existing_values(conn, tmp_path):
    ids = seed_buyers(conn)
    housing = "toronto-community-housing"
    portal = next(p for p in config.BONFIRE_PORTALS if p["slug"] == housing)
    content = (FIXTURES / "bonfire/housing-past.json").read_bytes()
    rows, payload = bonfire.parse_section(content)
    records = [r for r in rows if r["DepartmentID"] == "3720"][:2]
    urls = [portal["portal_url"] + "/opportunities/" + r["ProjectID"] for r in records]
    for url, label in zip(urls, [None, "TCHC/TSHC"]):
        db.upsert_row(conn, PortalListing(ids[housing], url, native_ref="shared", buyer_label=label,
                                          source="bonfire"), overwrite=True)
    endpoint = portal["portal_url"] + bonfire.SECTIONS["past"]
    _record(tmp_path, "bonfire/" + housing, endpoint, b"stale reply")
    _record(tmp_path, "bonfire/" + housing, endpoint, content, day=2)
    _record(tmp_path, "bonfire/" + housing, endpoint, b"unavailable", day=3, status=503)
    conn.execute("UPDATE portal_listing SET first_seen='first', last_seen='last'")
    conn.commit()
    counts = portal_metadata.backfill(conn, data_dir=tmp_path)
    assert counts == {"bonfire:" + housing: 2}
    assert portal_metadata.backfill(conn, data_dir=tmp_path) == {"bonfire:" + housing: 0}
    stored = conn.execute("SELECT * FROM portal_listing ORDER BY id").fetchall()
    assert [r["buyer_label"] for r in stored] == ["Toronto Seniors Housing", "TCHC/TSHC"]
    assert all((r["native_ref"], r["first_seen"], r["last_seen"]) == ("shared", "first", "last")
               for r in stored)
    assert not conn.execute("SELECT * FROM agency_award").fetchall()


def test_merx_requires_exact_notice_identity_and_verified_files(conn, tmp_path):
    slug = "toronto-transit-commission"
    buyer_id = seed_buyers(conn)[slug]
    url = "https://www.merx.com/ttc/solicitations/Test/0000333265"
    legacy = "https://www.merx.com/public/supplier/interception/view-notice/879704954"
    for target in (url, legacy):
        db.upsert_row(conn, PortalListing(buyer_id, target, source="merx"), overwrite=True)
    conn.commit()
    content = (FIXTURES / "merx/result-detail.html").read_bytes()
    folder = "merx/" + slug
    _record(tmp_path, folder, url + "?language=EN", content.replace(b"0000333265", b"0000333266"))
    with pytest.raises(ValueError, match="reference differs"):
        portal_metadata.backfill(conn, data_dir=tmp_path)
    assert conn.execute("SELECT count(result_notice) FROM portal_listing").fetchone()[0] == 0
    _record(tmp_path, folder, url, content, day=2)
    assert portal_metadata.backfill(conn, data_dir=tmp_path) == {"merx:" + slug: 2}
    assert dict(conn.execute("SELECT portal_url, result_notice FROM portal_listing")) == {
        url: "bid_results_tab", legacy: "legacy_gated",
    }
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()
    for path in (tmp_path / "agencies" / folder).glob("*.bin"):
        path.write_bytes(b"broken")
    with pytest.raises(ValueError, match="hash mismatch"):
        portal_metadata.backfill(conn, data_dir=tmp_path)


def test_duplicate_projects_in_a_held_collection_cannot_select_a_buyer_by_order(conn, tmp_path):
    slug = "toronto-community-housing"
    portal = next(p for p in config.BONFIRE_PORTALS if p["slug"] == slug)
    body = json.loads((FIXTURES / "bonfire/housing-past.json").read_bytes())
    payload = body["payload"]
    project = next(r for r in payload["projects"].values() if r["DepartmentID"] == "3720")
    payload["projects"] = [project, dict(project, DepartmentID="941", IsPublicAward=False)]
    project_url = portal["portal_url"] + "/opportunities/" + project["ProjectID"]
    db.upsert_row(conn, PortalListing(seed_buyers(conn)[slug], project_url, source="bonfire"), overwrite=True)
    conn.commit()
    _record(tmp_path, "bonfire/" + slug, portal["portal_url"] + bonfire.SECTIONS["past"], json.dumps(body).encode())
    with pytest.raises(ValueError, match="repeated project"):
        portal_metadata.backfill(conn, data_dir=tmp_path)
    assert tuple(conn.execute("SELECT buyer_label,result_notice FROM portal_listing").fetchone()) == (None, None)


def test_open_only_projects_missing_from_current_collection_keep_unknown_results(conn, tmp_path):
    slug = "toronto-transit-commission"
    portal = next(p for p in config.BONFIRE_PORTALS if p["slug"] == slug)
    body = json.loads((FIXTURES / "bonfire/ttc-open.json").read_bytes())
    project = next(iter(body["payload"]["projects"].values()))
    project["IsPublicAward"] = False
    url = portal["portal_url"] + "/opportunities/" + project["ProjectID"]
    endpoint = portal["portal_url"] + bonfire.SECTIONS["open"]
    db.upsert_row(conn, PortalListing(seed_buyers(conn)[slug], url, source="bonfire"), overwrite=True)
    conn.commit()
    _record(tmp_path, "bonfire/" + slug, endpoint, json.dumps(body).encode())
    _record(tmp_path, "bonfire/" + slug, endpoint, b'{"success":1,"payload":{"projects":[]}}', day=2)
    assert portal_metadata.backfill(conn, data_dir=tmp_path) == {"bonfire:" + slug: 0}
    assert conn.execute("SELECT result_notice FROM portal_listing").fetchone()[0] is None


@pytest.mark.parametrize("prefix, problem", [
    ("/ttc/solicitations", "buyer profile"),
    ("/solicitations", "issuing organization"),
])
def test_merx_replay_holds_only_the_unrelated_notice(conn, tmp_path, prefix, problem):
    slug = "createto"
    url = f"https://www.merx.com{prefix}/Test/0000333265"
    legacy = "https://www.merx.com/public/supplier/interception/view-notice/879704954"
    buyer_id = seed_buyers(conn)[slug]
    for target in (url, legacy):
        db.upsert_row(conn, PortalListing(buyer_id, target, source="merx"), overwrite=True)
    conn.commit()
    _record(tmp_path, "merx/" + slug, url, (FIXTURES / "merx/result-detail.html").read_bytes())
    with pytest.warns(UserWarning, match="0000333265.*" + problem):
        assert portal_metadata.backfill(conn, data_dir=tmp_path) == {"merx:createto": 1}
    assert dict(conn.execute("SELECT portal_url,result_notice FROM portal_listing")) == {
        url: None, legacy: "legacy_gated",
    }


def test_invalid_manifest_fails_cli_without_network_or_partial_import(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "bids.sqlite")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    with db.connect(config.DB_PATH) as conn:
        db.init_db(conn)
        buyer_id = seed_buyers(conn)["createto"]
        db.upsert_row(conn, PortalListing(buyer_id, "https://www.merx.com/test", source="merx"),
                      overwrite=True)
    folder = tmp_path / "agencies/merx/createto"
    folder.mkdir(parents=True)
    (folder / ("a" * 64 + ".json")).write_text("{}")
    assert cli.main(["backfill-portal-metadata"]) == 1


def test_same_capture_time_cannot_choose_conflicting_replies_by_filesystem_order(tmp_path):
    url = "https://www.merx.com/ttc/solicitations/Test/0000333265"
    for body in (b"one", b"other"):
        _record(tmp_path, "merx", url, body)
    folder = tmp_path / "agencies/merx"
    with pytest.raises(ValueError, match="Conflicting"):
        list(portal_metadata._held(folder, [url]))
    _record(tmp_path, "merx", url, b"newest", day=2)
    assert [entry[2] for entry in portal_metadata._held(folder, [url])] == [b"newest"]


def test_replay_counts_only_real_changes(conn, tmp_path):
    slug = "toronto-transit-commission"
    buyer_id = seed_buyers(conn)[slug]
    url = "https://www.merx.com/public/supplier/interception/view-notice/879704954"
    db.upsert_row(conn, PortalListing(buyer_id, url, source="merx", result_notice=""), overwrite=True)
    conn.commit()
    portal_metadata.backfill(conn, data_dir=tmp_path)
    assert portal_metadata.backfill(conn, data_dir=tmp_path) == {"merx:" + slug: 0}
    assert conn.execute("SELECT result_notice FROM portal_listing").fetchone()[0] == "legacy_gated"


@pytest.mark.parametrize("disagree", [True, False])
def test_same_timestamp_across_sections_requires_consistent_observations(tmp_path, disagree):
    portal = next(p for p in config.BONFIRE_PORTALS if p["slug"] == "toronto-community-housing")
    body = json.loads((FIXTURES / "bonfire/housing-past.json").read_bytes())
    pid, project = next(iter(body["payload"]["projects"].items()))
    body["payload"]["projects"] = {pid: project}
    folder = "bonfire/" + portal["slug"]
    for section in ("open", "past"):
        project["IsPublicAward"] = disagree and section == "past"
        url = portal["portal_url"] + bonfire.SECTIONS[section]
        _record(tmp_path, folder, url, json.dumps(body).encode())
    observations = portal_metadata._bonfire(tmp_path / "agencies" / folder, portal, 1)
    if disagree:
        with pytest.raises(ValueError, match="Conflicting Bonfire sections"):
            list(observations)
    else:
        row, = observations
        assert row[-1] == "no_public_award"

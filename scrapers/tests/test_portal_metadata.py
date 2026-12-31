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


def _merx_index_page(nid, published, *, section="awarded", posted="2015/01/02"):
    label = "Awarded Solicitation" if section == "awarded" else "Bid Result"
    field = "sol-award-date" if section == "awarded" else "sol-bid-results-publication-date"
    buyer = config.MERX_PORTALS[0]["body"]
    return f"""<html><title>{buyer}</title><body><p>1 {label}</p><table><tr>
        <td><a class="solicitation-link" href="/public/supplier/interception/view-notice/{nid}">Tender</a></td>
        <td class="sol-buyer-name">{buyer}</td>
        <td class="sol-publication-date"><span class="date-value">{posted}</span></td>
        <td class="{field}"><span class="date-value">{published}</span></td>
        </tr></table></body></html>""".encode()


def _merx_index_root(conn, *numbers):
    portal = config.MERX_PORTALS[0]
    buyer = seed_buyers(conn)[portal["slug"]]
    for nid in numbers:
        url = "https://www.merx.com/public/supplier/interception/view-notice/" + nid
        db.upsert_row(conn, PortalListing(buyer, url, source="merx", result_notice="legacy_gated",
                                        posted_date="2015-01-02", closing_date="2015-01-28"), overwrite=True)
    conn.execute("UPDATE portal_listing SET first_seen='first', last_seen='last'")
    conn.commit()
    return "merx/" + portal["slug"], portal["portal_url"] + "/solicitations/"


def test_merx_publication_dates_use_all_index_pages_and_leave_existing_facts_intact(conn, tmp_path):
    early, later, unknown = "879704954", "879704955", "879704956"
    folder, base = _merx_index_root(conn, early, later, unknown)
    awarded = base + "awarded-bids?selectedContent=BUYER&pageNumber=1"
    results = base + "bidresults-bids?selectedContent=BUYER&pageNumber=1"
    _record(tmp_path, folder, awarded, _merx_index_page(early, "2015/02/03"))
    _record(tmp_path, folder, awarded, _merx_index_page(later, "2015/02/04"), day=2)
    _record(tmp_path, folder, results, _merx_index_page(early, "2015/02/02", section="results"))
    _record(tmp_path, folder, results, _merx_index_page(unknown, "Not Available", section="results"), day=2)
    _record(tmp_path, folder, awarded, _merx_index_page("879704957", "2015/02/06"), day=3)
    changed = portal_metadata.backfill(conn, data_dir=tmp_path)
    assert changed == {"merx:" + config.MERX_PORTALS[0]["slug"]: 2}
    assert list(map(tuple, conn.execute("""
        SELECT award_publication_date,bid_results_publication_date,first_seen,last_seen,result_notice
        FROM portal_listing ORDER BY id
    """))) == [("2015-02-03", "2015-02-02", "first", "last", "legacy_gated"),
               ("2015-02-04", None, "first", "last", "legacy_gated"),
               (None, None, "first", "last", "legacy_gated")]
    assert not conn.execute("SELECT 1 FROM agency_bid UNION ALL SELECT 1 FROM agency_award").fetchone()
    assert not any(portal_metadata.backfill(conn, data_dir=tmp_path).values())


def test_merx_publication_dates_quarantine_conflicts_and_reversed_chronology(conn, tmp_path):
    early, other, conflict, valid = "879704954", "879704955", "879704956", "879704957"
    folder, base = _merx_index_root(conn, early, other, conflict, valid)
    url = base + "awarded-bids?selectedContent=BUYER&pageNumber=1"
    _record(tmp_path, folder, url, _merx_index_page(early, "2014/12/30"))
    _record(tmp_path, folder, url, _merx_index_page(other, "2015/01/03"))
    _record(tmp_path, folder, url, _merx_index_page(conflict, "2015/02/04"))
    _record(tmp_path, folder, url, _merx_index_page(conflict, "2015/02/05"), day=2)
    _record(tmp_path, folder, url, _merx_index_page(valid, "2015/02/09"))
    results = base + "bidresults-bids?selectedContent=BUYER&pageNumber=1"
    _record(tmp_path, folder, results, _merx_index_page(conflict, "2015/02/01", section="results"))
    with pytest.warns(UserWarning) as caught:
        assert sum(portal_metadata.backfill(conn, data_dir=tmp_path).values()) == 2
    warnings = " ".join(str(w.message) for w in caught)
    assert all(n in warnings for n in [early, other, conflict])
    assert list(map(tuple, conn.execute("""
        SELECT award_publication_date, bid_results_publication_date FROM portal_listing ORDER BY id
    """))) == [(None, None), (None, None), (None, "2015-02-01"), ("2015-02-09", None)]


def test_merx_publication_dates_never_extend_buyer_or_supersede_held_dates(conn, tmp_path):
    saved, moved, other = "879704954", "879704955", "879704956"
    folder, base = _merx_index_root(conn, saved, moved, other)
    conn.execute("UPDATE portal_listing SET award_publication_date='2015-02-06' WHERE portal_url LIKE ?",
                 ("%" + saved,))
    conn.commit()
    url = base + "awarded-bids?selectedContent=BUYER"
    _record(tmp_path, folder, url, _merx_index_page(saved, "2015/02/07"))
    _record(tmp_path, folder, url, _merx_index_page(moved, "2015/02/07", posted="2015/01/03"))
    for value in ["OTHER", "BUYER&selectedContent=OTHER"]:
        _record(tmp_path, folder, url.replace("BUYER", value), _merx_index_page(other, "2015/02/07"))
    with pytest.warns(UserWarning):
        assert not any(portal_metadata.backfill(conn, data_dir=tmp_path).values())
    assert [r[0] for r in conn.execute("SELECT award_publication_date FROM portal_listing ORDER BY id")] == [
        "2015-02-06", None, None,
    ]


def test_merx_publication_dates_survive_archive_upgrade_and_repeat_init(conn, tmp_path):
    folder, base = _merx_index_root(conn, "879704954")
    conn.execute("ALTER TABLE portal_listing DROP COLUMN award_publication_date")
    conn.execute("ALTER TABLE portal_listing DROP COLUMN bid_results_publication_date")
    old = dict(conn.execute("SELECT * FROM portal_listing").fetchone())
    db.init_db(conn)
    _record(tmp_path, folder, base + "awarded-bids?selectedContent=BUYER", _merx_index_page("879704954", "2015/02/05"))
    assert sum(portal_metadata.backfill(conn, data_dir=tmp_path).values()) == 1
    db.init_db(conn)
    assert dict(conn.execute("SELECT * FROM portal_listing").fetchone()) == {
        **old, "award_publication_date": "2015-02-05", "bid_results_publication_date": None,
    }


def test_corrupt_older_merx_index_rolls_back_the_buyers_other_changes(conn, tmp_path):
    folder, base = _merx_index_root(conn, "879704954", "879704955")
    conn.execute("UPDATE portal_listing SET result_notice=NULL")
    conn.commit()
    url = base + "awarded-bids?selectedContent=BUYER"
    _record(tmp_path, folder, url, _merx_index_page("879704954", "2015/02/03"))
    old, = (tmp_path / "agencies" / folder).glob("*.bin")
    _record(tmp_path, folder, url, _merx_index_page("879704955", "2015/02/04"), day=2)
    old.write_bytes(b"incomplete")
    with pytest.raises(ValueError, match="hash mismatch"):
        portal_metadata.backfill(conn, data_dir=tmp_path)
    assert tuple(conn.execute(
        "SELECT count(award_publication_date), count(result_notice) FROM portal_listing"
    ).fetchone()) == (0, 0)


@pytest.mark.parametrize("marker", [
    '<td class="sol-award-date"></td>',
    '<td class="sol-bid-results-publication-date"><span class="date-value">2015/02/03</span></td>',
])
def test_mixed_or_duplicated_merx_date_cells_stop_the_index_replay(conn, tmp_path, marker):
    folder, base = _merx_index_root(conn, "879704954")
    body = _merx_index_page("879704954", "2015/02/03").replace(b"</tr>", marker.encode() + b"</tr>")
    _record(tmp_path, folder, base + "awarded-bids?selectedContent=BUYER", body)
    with pytest.raises(ValueError, match="publication date"):
        portal_metadata.backfill(conn, data_dir=tmp_path)
    assert conn.execute("SELECT award_publication_date FROM portal_listing").fetchone()[0] is None


def test_merx_publication_dates_skip_verified_empty_http_attempts(conn, tmp_path):
    folder, base = _merx_index_root(conn, "879704954")
    url = base + "awarded-bids?selectedContent=BUYER"
    _record(tmp_path, folder, url, b"")
    _record(tmp_path, folder, url, _merx_index_page("879704954", "2015/02/03"), day=2)
    assert sum(portal_metadata.backfill(conn, data_dir=tmp_path).values()) == 1
    assert conn.execute("SELECT award_publication_date FROM portal_listing").fetchone()[0] == "2015-02-03"


def test_merx_publication_cell_cannot_be_shared_by_two_notices(conn, tmp_path):
    folder, base = _merx_index_root(conn, "879704954", "879704955")
    url = base + "awarded-bids?selectedContent=BUYER"
    shared = (_merx_index_page("879704954", "2015/02/03")
              .replace(b"1 Awarded Solicitation", b"2 Awarded Solicitations")
              .replace(b"</a>", b'</a><a class="solicitation-link" '
                               b'href="/public/supplier/interception/view-notice/879704955">Other</a>'))
    _record(tmp_path, folder, url, shared)
    with pytest.raises(ValueError, match="listing row"):
        portal_metadata.backfill(conn, data_dir=tmp_path)
    assert conn.execute("SELECT count(award_publication_date) FROM portal_listing").fetchone()[0] == 0

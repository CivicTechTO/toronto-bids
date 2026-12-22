"""Replay Bonfire listing responses locally, including the shared Housing profile."""

from datetime import UTC, datetime, timedelta
import hashlib
import json
from pathlib import Path
import sqlite3

import httpx
import pytest

from toronto_bids import cli, config
from toronto_bids.sources import bonfire


FIXTURES = Path(__file__).parent / "fixtures" / "bonfire"
HOUSING = "toronto-community-housing"
TTC = "toronto-transit-commission"
NOW = datetime(2026, 10, 23, 16, 30, tzinfo=UTC)


def capture(conn, tmp_path, *, slug=HOUSING, at=NOW, change=None, statuses=None):
    portal = next(p for p in config.BONFIRE_PORTALS if p["slug"] == slug)
    prefix = "ttc" if slug == TTC else "housing"
    sections = {value: key for key, value in bonfire.SECTIONS.items()}

    def handle(request):
        if request.url.path == "/portal/":
            return httpx.Response(200, content=(FIXTURES / f"{prefix}-portal.html").read_bytes())
        section = sections[request.url.path]
        data = json.loads((FIXTURES / f"{prefix}-{section}.json").read_bytes())
        if change:
            change(section, data["payload"])
        status = statuses.pop(0) if section == "open" and statuses else 200
        return httpx.Response(status, json=data)

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        bonfire.capture_portal(conn, portal, client=client, data_dir=tmp_path, sleep=lambda _: None, clock=lambda: at)
    return tmp_path / "agencies" / "bonfire" / slug


def manifests(folder):
    return {path: json.loads(path.read_text()) for path in folder.glob("*.json")}


def saved_db(conn, tmp_path):
    path = tmp_path / "release.sqlite"
    with sqlite3.connect(path) as release:
        conn.backup(release)
    return path


def check(folder, *args):
    return cli.main(["verify-bonfire-listings", str(folder), "--on", NOW.date().isoformat(), *map(str, args)])


def test_shared_profile_verifies_every_listing_offline(conn, tmp_path, capsys):
    folder = capture(conn, tmp_path)
    database = saved_db(conn, tmp_path)
    before = hashlib.sha256(database.read_bytes()).digest()
    assert check(folder, "--database", database) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["buyer"] == HOUSING and report["listings"] == 961
    assert report["sections"] == ["open", "past"]
    assert report["buyer_labels"] == {
        "Toronto Community Housing": 905, "Toronto Seniors Housing": 21, "TCHC/TSHC": 35,
    }
    assert report["statuses"] == {"Open": 16, "Awarded": 629, "Closed": 226, "Cancelled": 90}
    assert report["database_only"] == 0
    files = manifests(folder)
    assert report["grouping"] == "capture_id"
    assert len({row["capture_id"] for row in files.values()}) == 1
    assert set(report["manifests"].values()) == {p.stem for p in files}
    assert hashlib.sha256(database.read_bytes()).digest() == before


def rewrite(path, **changes):
    data = json.loads(path.read_text())
    for key, value in changes.items():
        if value is None:
            data.pop(key)
        else:
            data[key] = value
    contents = json.dumps(data, sort_keys=True, indent=2).encode()
    updated = path.with_name(hashlib.sha256(contents).hexdigest() + ".json")
    path.unlink()
    updated.write_bytes(contents + b"\n")
    return updated


def historical(folder, at=NOW):
    paths = {}
    for path, manifest in manifests(folder).items():
        order = ["portal/", "OpenPublic", "PastPublic"]
        i, = [i for i, part in enumerate(order) if part in manifest["url"]]
        stamp = (at + timedelta(seconds=i)).isoformat()
        paths[i] = rewrite(path, capture_id=None, captured_at=stamp)
    return paths


def test_old_response_sequence_marks_the_limit_of_the_evidence(conn, tmp_path, capsys):
    folder = capture(conn, tmp_path)
    files = historical(folder)
    assert check(folder) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["grouping"] == "legacy_sequence"
    assert report["manifests"] == {"landing": files[0].stem, "open": files[1].stem, "past": files[2].stem}
    assert report["started_utc"] == NOW.isoformat()
    assert report["captured_utc"] == (NOW + timedelta(seconds=2)).isoformat()
    assert report["buyer_labels"]["Toronto Seniors Housing"] == 21


@pytest.mark.parametrize("case", [
    "missing", "mixed IDs", "other date", "order", "tie", "wrong portal", "wrong endpoint", "failed", "another reply",
])
def test_legacy_listing_check_rejects_unpaired_sections(conn, tmp_path, capsys, case):
    folder = capture(conn, tmp_path)
    paths = historical(folder)
    if case == "missing":
        paths[1].unlink()
    elif case == "mixed IDs":
        rewrite(paths[1], capture_id="0" * 32)
    elif case == "other date":
        rewrite(paths[2], captured_at=(NOW + timedelta(days=1)).isoformat())
    elif case == "order":
        rewrite(paths[1], captured_at=(NOW + timedelta(seconds=3)).isoformat())
    elif case == "tie":
        rewrite(paths[1], captured_at=NOW.isoformat())
    elif case == "wrong portal":
        rewrite(paths[1], url="https://taf.bonfirehub.ca" + bonfire.SECTIONS["open"])
    elif case == "wrong endpoint":
        rewrite(paths[2], url="https://torontohousing.bonfirehub.ca" + bonfire.SECTIONS["open"])
    elif case == "failed":
        rewrite(paths[2], status=403)
    elif case == "another reply":
        saved = paths[2].read_bytes()
        rewrite(paths[2], captured_at=(NOW + timedelta(seconds=3)).isoformat())
        paths[2].write_bytes(saved)
    assert check(folder) == 1
    assert not capsys.readouterr().out


def test_two_runs_on_one_date_require_an_explicit_landing_hash(conn, tmp_path, capsys):
    folder = capture(conn, tmp_path)
    first = next(p for p, m in manifests(folder).items() if bonfire.LANDING in m["url"])
    capture(conn, tmp_path, at=NOW + timedelta(hours=1))
    assert check(folder) == 1
    assert first.stem in capsys.readouterr().err
    assert cli.main(["verify-bonfire-listings", str(folder), "--on", first.stem]) == 0
    assert json.loads(capsys.readouterr().out)["captured_utc"] == NOW.isoformat()


def test_compare_by_url_reports_shared_buyer_changes_and_checks_only_the_later_database(conn, tmp_path, capsys):
    earlier = NOW - timedelta(hours=1)
    folder = capture(conn, tmp_path, at=earlier)
    first = historical(folder, earlier)[0].stem

    def edit(section, payload):
        if section != "open":
            return
        projects = payload["projects"]
        # Replace a page while retaining the same printed reference.
        before = projects.pop("111657")
        projects["991234"] = {**before, "ProjectID": "991234", "DepartmentID": "99"}
        projects["112127"].update(DepartmentID="3721", DateClose="2026-11-30 01:15:00")
        projects["111749"].update(IsPublicAward=False)

    capture(conn, tmp_path, change=edit)
    landing = next(path.stem for path, r in manifests(folder).items()
                   if bonfire.LANDING in r["url"] and "capture_id" in r)
    database = saved_db(conn, tmp_path)
    args = ["verify-bonfire-listings", str(folder), "--on", landing, "--compare", first, "--database", str(database)]
    assert cli.main(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["baseline"]["grouping"] == "legacy_sequence"
    base = "https://torontohousing.bonfirehub.ca/opportunities/"
    assert list(report["added"]) == [base + "991234"]
    assert list(report["removed"]) == [base + "111657"]
    assert report["removed"][base + "111657"]["native_ref"] == "RFP 26162"
    assert report["removed"][base + "111657"]["buyer_label"] == "Toronto Community Housing"
    assert report["added"][base + "991234"]["native_ref"] == "RFP 26162"
    assert report["added"][base + "991234"]["buyer_label"] is None
    assert report["database_only"] == 1
    assert report["changed"] == {
        base + "112127": {
            "buyer_label": {"before": "Toronto Community Housing", "after": "TCHC/TSHC"},
            "closing_date": {"before": "2026-10-23T18:00:00+00:00", "after": "2026-11-30T01:15:00+00:00"},
        },
        base + "111749": {
            "result_notice": {"before": None, "after": "no_public_award"},
        },
    }
    assert report["unlabelled"] == 1
    for on, other in [(first, landing), (first, first)]:
        assert cli.main(["verify-bonfire-listings", str(folder), "--on", on, "--compare", other]) == 1
        assert "earlier" in capsys.readouterr().err.lower()


def test_disappearing_department_and_a_stale_saved_label_stay_visible(conn, tmp_path, capsys):
    folder = capture(conn, tmp_path, at=NOW - timedelta(days=1))

    def remove_label(section, payload):
        if section == "open":
            payload["projects"]["112127"]["DepartmentID"] = "unknown"

    capture(conn, tmp_path, change=remove_label)
    args = ["--compare", "2026-10-22"]
    assert check(folder, *args) == 0
    url = "https://torontohousing.bonfirehub.ca/opportunities/112127"
    report = json.loads(capsys.readouterr().out)
    assert report["changed"][url]["buyer_label"] == {"before": "Toronto Community Housing", "after": None}
    database = saved_db(conn, tmp_path)
    before = hashlib.sha256(database.read_bytes()).digest()
    # The archive retains a previously known nonblank label. Never silently treat it as a current observation.
    assert check(folder, *args, "--database", database) == 1
    result = capsys.readouterr()
    assert not result.out and url in result.err and "buyer_label" in result.err
    assert hashlib.sha256(database.read_bytes()).digest() == before


def test_ttc_open_only_and_unpublished_flags_are_explicit(conn, tmp_path, capsys):
    folder = capture(conn, tmp_path, slug=TTC)
    assert check(folder) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["sections"] == ["open"] and report["listings"] == 14
    assert set(report["manifests"]) == {"landing", "open"}
    assert report["unlabelled"] == 14
    assert report["result_notices"] == {"unspecified": 14}


def test_flags_do_not_replace_status_or_establish_that_an_award_was_made(conn, tmp_path, capsys):
    folder = capture(conn, tmp_path)
    assert check(folder) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["statuses"]["Awarded"] == 629
    assert result["result_notices"] == {"public_award": 630, "no_public_award": 315, "unspecified": 16}
    assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == 0


def replace_body(path, body):
    digest = hashlib.sha256(body).hexdigest()
    (path.parent / (digest + ".bin")).write_bytes(body)
    return rewrite(path, sha256=digest)


@pytest.mark.parametrize("problem", [
    "corrupt manifest", "corrupt body", "impossible digest", "missing body", "landing title",
    "empty landing", "wrong run", "missing open", "mixed portal", "duplicate section", "partial",
    "redirect", "naive time", "reversed", "duplicate JSON", "empty list", "unexpected account",
])
def test_verifier_rejects_corrupt_or_incomplete_baselines_before_reporting_a_change(
        conn, tmp_path, capsys, problem):
    folder = capture(conn, tmp_path, at=NOW - timedelta(days=1))
    old = manifests(folder)
    path, = [p for p, r in old.items() if bonfire.SECTIONS["open"] in r["url"]]
    start, = [p for p, r in old.items() if bonfire.LANDING in r["url"]]
    raw = folder / (old[path]["sha256"] + ".bin")
    capture(conn, tmp_path)
    if problem == "corrupt manifest":
        path.write_bytes(path.read_bytes() + b" ")
    elif problem == "corrupt body":
        raw.write_bytes(b"modified response")
    elif problem == "impossible digest":
        rewrite(path, sha256="../not-a-digest")
    elif problem == "missing body":
        raw.unlink()
    elif problem == "landing title":
        replace_body(start, (FIXTURES / "library-portal.html").read_bytes())
    elif problem == "empty landing":
        replace_body(start, b"")
    elif problem == "wrong run":
        rewrite(path, capture_id="f" * 32)
    elif problem == "missing open":
        path.unlink()
    elif problem == "mixed portal":
        rewrite(path, url="https://taf.bonfirehub.ca" + bonfire.SECTIONS["open"])
    elif problem == "duplicate section":
        saved = path.read_bytes()
        rewrite(path, captured_at=(NOW - timedelta(days=1, seconds=1)).isoformat())
        path.write_bytes(saved)
    elif problem in ("partial", "redirect"):
        rewrite(path, status=206 if problem == "partial" else 302)
    elif problem == "naive time":
        rewrite(path, captured_at="2026-10-22T16:30:00")
    elif problem == "reversed":
        rewrite(path, captured_at="2026-10-22T16:30:05+00:00")
    elif problem == "duplicate JSON":
        replace_body(path, b'{"success":false,"success":true,"payload":{"projects":[]}}')
    elif problem == "empty list":
        replace_body(path, b'[]')
    else:
        data = json.loads(raw.read_bytes())
        data["payload"]["proposalsForVendorForOrganization"] = [{"private": "hidden"}]
        replace_body(path, json.dumps(data).encode())
    assert check(folder, "--compare", "2026-10-22") == 1
    result = capsys.readouterr()
    assert not result.out and "hidden" not in result.err


def test_release_path_is_read_only_and_a_missing_listing_is_an_error(conn, tmp_path, capsys):
    folder = capture(conn, tmp_path)
    missing = tmp_path / "missing.sqlite"
    assert check(folder, "--database", missing) == 1
    assert not missing.exists()
    database = saved_db(conn, tmp_path)
    with sqlite3.connect(database) as target:
        target.execute("DELETE FROM portal_listing WHERE portal_url LIKE '%/112127'")
    assert check(folder, "--database", database) == 1
    result = capsys.readouterr()
    assert not result.out and "/112127" in result.err


@pytest.mark.parametrize("status", [201, 204, 206])
def test_incomplete_http_success_cannot_become_a_verified_capture(conn, tmp_path, status):
    with pytest.raises(ValueError, match="200"):
        capture(conn, tmp_path, statuses=[status])
    assert not conn.execute("SELECT 1 FROM portal_listing").fetchone()


def test_retry_keeps_its_receipt_but_only_successful_sections_are_normalized(conn, tmp_path, capsys):
    folder = capture(conn, tmp_path, statuses=[429, 503, 200])
    held = manifests(folder)
    assert len({r["capture_id"] for r in held.values()}) == 1 and len(held) == 5
    assert check(folder) == 0
    assert set(json.loads(capsys.readouterr().out)["manifests"].values()) == {
        p.stem for p, m in held.items() if m["status"] == 200
    }


@pytest.mark.parametrize("problem", ["failed", "retry after success", "duplicate key", "unexpected section"])
def test_impossible_capture_history_is_never_a_complete_verification(conn, tmp_path, capsys, problem):
    folder = capture(conn, tmp_path)
    path, = [p for p, m in manifests(folder).items() if bonfire.SECTIONS["open"] in m["url"]]
    raw = path.read_bytes()
    if problem == "failed":
        rewrite(path, status=403)
    elif problem == "retry after success":
        rewrite(path, status=429, captured_at=(NOW + timedelta(seconds=2)).isoformat())
    elif problem == "duplicate key":
        changed = raw.replace(b'{', b'{"status": 403,', 1)
        digest = hashlib.sha256(changed.removesuffix(b"\n")).hexdigest()
        path.with_name(digest + ".json").write_bytes(changed)
        path.unlink()
    else:
        rewrite(path, url="https://other.bonfirehub.ca/path", status=503)
    if problem != "duplicate key":
        path.write_bytes(raw)
    assert check(folder) == 1
    assert not capsys.readouterr().out


def test_transport_replay_does_not_hide_filter_changes_or_empty_sections(conn, tmp_path, capsys):
    def empty(section, payload):
        payload["projects"] = []

    folder = capture(conn, tmp_path, at=NOW - timedelta(days=1))
    capture(conn, tmp_path, change=empty)
    assert check(folder, "--compare", "2026-10-22", "--database", saved_db(conn, tmp_path)) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["listings"] == 0 and report["database_only"] == 961
    assert report["baseline"]["listings"] == len(report["removed"]) == 961
    assert report["added"] == {} and not report["changed"]


def test_capture_id_tolerates_midnight_but_legacy_sequences_stay_on_one_day(conn, tmp_path, capsys):
    folder = capture(conn, tmp_path)
    files = manifests(folder)
    at = NOW.replace(hour=23, minute=59, second=59)
    for path, row in files.items():
        offset = 0 if bonfire.LANDING in row["url"] else 1 if bonfire.SECTIONS["open"] in row["url"] else 2
        rewrite(path, captured_at=(at + timedelta(seconds=offset)).isoformat())
    assert check(folder) == 0
    assert json.loads(capsys.readouterr().out)["captured_utc"] == (at + timedelta(seconds=2)).isoformat()
    historical(folder, at)
    assert check(folder) == 1
    assert not capsys.readouterr().out


def test_retry_response_is_checked_even_when_the_next_attempt_succeeded(conn, tmp_path, capsys):
    folder = capture(conn, tmp_path, statuses=[503, 200])
    retry, = [p for p, r in manifests(folder).items() if r["status"] == 503]
    rewrite(retry, sha256=hashlib.sha256(b"missing error page").hexdigest())
    assert check(folder) == 1
    assert not capsys.readouterr().out


def extra_attempt(path, seconds, **fields):
    raw = path.read_bytes()
    stamp = (NOW - timedelta(seconds=seconds)).isoformat()
    rewrite(path, captured_at=stamp, **fields)
    path.write_bytes(raw)


@pytest.mark.parametrize("problem", ["exhausted", "deferred", "deadline", "header type", "early"])
def test_success_cannot_follow_a_stopped_listing_attempt(conn, tmp_path, capsys, problem):
    folder = capture(conn, tmp_path)
    landing, = [p for p, r in manifests(folder).items() if bonfire.LANDING in r["url"]]
    if problem == "exhausted":
        for n in (45, 30, 20, 10):
            extra_attempt(landing, n, status=503)
    else:
        header = {"deferred": "7200", "deadline": "Fri, 23 Oct 2026 16:32:00 GMT",
                  "early": "30", "header type": 15}[problem]
        extra_attempt(landing, 10, status=429, retry_after=header)
    assert check(folder) == 1
    assert not capsys.readouterr().out


def test_first_landing_failure_starts_the_comparison_interval(conn, tmp_path, capsys):
    folder = capture(conn, tmp_path, at=NOW - timedelta(seconds=15))
    first, = [p.stem for p, r in manifests(folder).items() if bonfire.LANDING in r["url"]]
    capture(conn, tmp_path)
    second, = [p for p, r in manifests(folder).items() if bonfire.LANDING in r["url"] and p.stem != first]
    extra_attempt(second, 20, status=503, retry_after="10")
    args = ["verify-bonfire-listings", str(folder), "--on", second.stem]
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out)["started_utc"] == (NOW - timedelta(seconds=20)).isoformat()
    assert cli.main([*args, "--compare", first]) == 1
    assert "earlier" in capsys.readouterr().err.lower()


def test_each_added_url_shows_its_own_department_and_public_award_flag(conn, tmp_path, capsys):
    folder = capture(conn, tmp_path, at=NOW - timedelta(days=1))

    def new_calls(section, payload):
        if section == "open":
            payload["departments"]["9777"] = {"DepartmentName": "Toronto Seniors Housing"}
            projects = payload["projects"]
            projects["990001"] = {**projects["111657"], "ProjectID": "990001", "DepartmentID": "9777"}
            projects["990002"] = {**projects["111657"], "ProjectID": "990002", "IsPublicAward": False}

    capture(conn, tmp_path, change=new_calls)
    assert check(folder, "--compare", "2026-10-22") == 0
    added = json.loads(capsys.readouterr().out)["added"]
    first = added["https://torontohousing.bonfirehub.ca/opportunities/990001"]
    second = added["https://torontohousing.bonfirehub.ca/opportunities/990002"]
    assert first["buyer_label"] == "Toronto Seniors Housing" and first["result_notice"] is None
    assert second["buyer_label"] == "Toronto Community Housing" and second["result_notice"] == "no_public_award"


def test_unrecognized_department_changes_stay_visible_without_a_buyer_assignment(conn, tmp_path, capsys):
    def rename(section, payload):
        if section == "open":
            payload["projects"]["112127"]["DepartmentID"] = "544"
            payload["departments"]["544"] = {"DepartmentName": names.pop(0)}

    names = ["First name", "Second name"]
    folder = capture(conn, tmp_path, at=NOW - timedelta(days=1), change=rename)
    capture(conn, tmp_path, change=rename)
    assert check(folder, "--compare", "2026-10-22", "--database", saved_db(conn, tmp_path)) == 0
    report = json.loads(capsys.readouterr().out)
    url = "https://torontohousing.bonfirehub.ca/opportunities/112127"
    old = {"id": "544", "name": "First name"}
    new = {"id": "544", "name": "Second name"}
    assert report["unrecognized_departments"] == {url: new}
    assert report["baseline"]["unrecognized_departments"] == {url: old}
    assert report["changed"][url] == {"unrecognized_department": {"before": old, "after": new}}
    assert report["unlabelled"] == 1 and "Second name" not in report["buyer_labels"]

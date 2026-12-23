"""Exercise the public capture and export with browser requests intercepted offline."""

from base64 import b64encode
import hashlib
import json
from pathlib import Path
import shutil

import pytest
from playwright.sync_api import Browser, sync_playwright

from toronto_bids import cli, config
from toronto_bids.buyers import seed_buyers
from toronto_bids.export.document import build_export_document
from toronto_bids.models import PortalListing
from toronto_bids.store import db

requires_pdfinfo = pytest.mark.skipif(
    not shutil.which("pdfinfo") or not shutil.which("pdftotext"), reason="Poppler tools are required"
)

SLUG = "the-atmospheric-fund"
OPPORTUNITY = "https://taf.bonfirehub.ca/opportunities/97473"
TINY = (Path(__file__).parent / "fixtures/tiny.pdf").read_bytes()
NOTICE = (Path(__file__).parent / "fixtures/bonfire/synthetic-25Pr02.pdf").read_bytes()
DOWNLOAD = f'<a href="data:application/pdf;base64,{b64encode(NOTICE).decode()}" download="Contract Award Notification.pdf">Download</a>'


def _fixture_download_page(download_action):
    return f"""<html><body>
    <h2>Project Details</h2><p>25Pr02</p>
    <h2>Supporting Documentation:</h2>
    <table><thead><tr><th>File</th><th>Type</th><th>Description</th><th>Date Created</th><th>Actions</th></tr></thead>
    <tbody><tr><td>Contract Award Notification.pdf</td><td>Other</td><td>Contract Award Notification</td>
    <td>Nov 25th 2025, 3:17 PM EST</td><td>{download_action}</td></tr></tbody></table>
    <h2>Award Notices:</h2>
    <table><thead><tr><th>Vendor</th><th>Date Awarded</th><th>Value</th><th>Actions</th></tr></thead>
    <tbody><tr><td>Buy Social Canada</td><td>-</td><td>-</td><td></td></tr></tbody></table>
    </body></html>"""


@pytest.fixture
def portal(tmp_path, monkeypatch):
    with sync_playwright() as pw:
        if not Path(pw.chromium.executable_path).exists():
            pytest.skip("Install Playwright Chromium to exercise the offline browser fixture")
    database = tmp_path / "bids.sqlite"
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", database)
    with db.connect(database) as conn:
        db.init_db(conn)
        buyer = seed_buyers(conn)[SLUG]
        for url in (OPPORTUNITY, OPPORTUNITY + "0"):
            db.upsert_row(conn, PortalListing(buyer, url, native_ref="25Pr02", source="bonfire",
                                             status="Awarded", result_notice="public_award"), overwrite=False)
    replies = []
    visits = []
    original = Browser.new_context

    def intercept(route):
        if route.request.url.endswith("/late-deferral"):
            return route.fulfill(status=429, headers={"Retry-After": "120"}, body="Busy")
        if route.request.url.endswith("/protected"):
            return route.fulfill(status=429, body="Too many requests")
        if not route.request.is_navigation_request():
            return route.abort()
        visits.append(route.request.url)
        if not replies:
            return route.abort()
        reply = replies.pop(0)
        route.fulfill(content_type="text/html", **reply)

    def local_context(browser, **kwargs):
        context = original(browser, **kwargs)
        context.route("**/*", intercept)
        return context

    monkeypatch.setattr(Browser, "new_context", local_context)
    return replies, visits


def receipt():
    path = config.DATA_DIR / "agencies" / "bonfire" / SLUG / "details/97473.json"
    return json.loads(path.read_text())


@requires_pdfinfo
def test_public_capture_keeps_the_exact_listing_and_separates_attachment_date(portal):
    replies, visits = portal
    replies.append(dict(body=_fixture_download_page(DOWNLOAD)))
    args = ["capture-bonfire-details", "--only", SLUG, "--opportunity", OPPORTUNITY]
    assert cli.main(args) == 0
    saved = receipt()
    assert saved["state"] == "complete" and not saved["gaps"]
    assert saved["award_rows"] == [["Buy Social Canada", None, None]]
    item, = saved["documents"]
    assert item["created"] == "Nov 25th 2025, 3:17 PM EST"
    assert item["kind"] == "award_notice"
    assert (config.DATA_DIR / item["archive_path"]).read_bytes() == NOTICE
    with db.connect(config.DB_PATH) as conn:
        buyer, = [b for b in build_export_document(conn)["buyers"] if b["slug"] == SLUG]
        award, = buyer["awards"]
        assert award["native_ref"] == award["report_url"] == OPPORTUNITY
        assert award["award_date"] is award["award_amount"] is None
        assert award["supplier_name_raw"] == "Buy Social Canada"
        file, = buyer["bonfire_documents"]
        assert file["portal_url"] == OPPORTUNITY
        assert visits == [OPPORTUNITY]


@pytest.mark.parametrize("flag,expected", [("public_award", "partial"), ("no_public_award", "complete")])
@requires_pdfinfo
def test_closed_listing_without_a_visible_result_uses_the_explicit_award_flag(portal, flag, expected):
    replies, visits = portal
    with db.connect(config.DB_PATH) as conn:
        conn.execute("UPDATE portal_listing SET status='Closed',result_notice=?", (flag,))
    reply = _fixture_download_page(DOWNLOAD).split("<h2>Award Notices:")[0]
    reply = reply.replace("Contract Award Notification", "Original RFP")
    replies.append(dict(body=reply))
    # The second listing has no known supplier or mandatory document.
    assert cli.main(["capture-bonfire-details", "--opportunity", OPPORTUNITY + "0"]) == int(expected == "partial")
    saved = json.loads((config.DATA_DIR / "agencies/bonfire" / SLUG / "details/974730.json").read_text())
    assert saved["state"] == expected
    assert saved["result_notice"] == flag
    assert not saved["award_rows"]
    assert bool(saved["gaps"]) == (flag == "public_award")
    assert visits == [OPPORTUNITY + "0"]


@requires_pdfinfo
def test_challenge_stops_the_whole_batch_and_keeps_held_files(portal, capsys):
    replies, visits = portal
    replies.append(dict(body=_fixture_download_page(DOWNLOAD)))
    args = ["capture-bonfire-details", "--only", SLUG, "--opportunity", OPPORTUNITY]
    assert cli.main(args) == 0
    first = receipt()
    replies.append(dict(status=403, headers={"cf-mitigated": "challenge"}, body="Just a moment"))
    assert cli.main(args) == 1
    blocked = receipt()
    assert blocked["state"] == "blocked"
    capsys.readouterr()
    assert cli.main(["verify-bonfire-details", "--only", SLUG]) == 1
    records = json.loads(capsys.readouterr().out)["opportunities"]
    item, = [item for item in records if item["opportunity"] == OPPORTUNITY]
    assert item["award_rows"] is None and item["award_table_observed"] is None
    assert "Cloudflare" in blocked["gaps"][0]["reason"]
    assert blocked["documents"] == [dict(d, current=False) for d in first["documents"]]
    assert (config.DATA_DIR / blocked["documents"][0]["archive_path"]).read_bytes() == NOTICE
    with db.connect(config.DB_PATH) as conn:
        assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == 1
    replies.append(dict(status=429, body="Throttled"))
    assert cli.main(["capture-bonfire-details", "--only", SLUG]) == 1
    assert len(visits) == 3


def test_signed_out_supporting_table_preserves_visible_award_and_stops_batch(portal):
    replies, visits = portal
    page = _fixture_download_page("–").replace("</body>", "<p>Log in or Register</p></body>")
    replies.extend([dict(body=page), dict(body=page)])
    assert cli.main(["capture-bonfire-details", "--only", SLUG]) == 1
    assert len(visits) == 1
    path, = (config.DATA_DIR / "agencies/bonfire" / SLUG / "details").glob("*.json")
    data = json.loads(path.read_text())
    assert data["state"] == "partial"
    assert data["award_rows"] == [["Buy Social Canada", None, None]]
    assert not data["documents"] and "sign-in required" in data["gaps"][0]["reason"]
    with db.connect(config.DB_PATH) as conn:
        assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == 1
        assert not conn.execute("SELECT 1 FROM bonfire_document").fetchone()


def test_verify_without_a_receipt_distinguishes_missing_captures_from_unpublished_results(tmp_path, monkeypatch, capsys):
    database = tmp_path / "release.sqlite"
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    with db.connect(database) as conn:
        db.init_db(conn)
        buyer = seed_buyers(conn)[SLUG]
        db.upsert_row(conn, PortalListing(buyer, OPPORTUNITY, source="bonfire",
                                         status="Closed", result_notice="no_public_award"), overwrite=False)
    before = database.read_bytes()
    assert cli.main(["verify-bonfire-details", "--only", SLUG, "--database", str(database)]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["by_buyer"][SLUG] == {"missing": 1}
    item, = report["opportunities"]
    assert item["opportunity"] == OPPORTUNITY
    assert item["result_notice"] == "no_public_award"
    assert item["state"] == "missing"
    assert item["award_rows"] is None
    assert database.read_bytes() == before
    assert not (tmp_path / "agencies").exists()


@requires_pdfinfo
def test_receipt_cannot_be_reused_for_a_second_opportunity_with_the_same_reference(portal, capsys):
    replies, visits = portal
    replies.append(dict(body=_fixture_download_page(DOWNLOAD)))
    assert cli.main(["capture-bonfire-details", "--opportunity", OPPORTUNITY]) == 0
    folder = config.DATA_DIR / "agencies/bonfire" / SLUG / "details"
    (folder / "974730.json").write_bytes((folder / "97473.json").read_bytes())
    capsys.readouterr()
    assert cli.main(["verify-bonfire-details", "--only", SLUG]) == 1
    audit = json.loads(capsys.readouterr().out)
    assert audit["by_buyer"][SLUG] == {"complete": 1, "invalid": 1}
    assert next(r for r in audit["opportunities"] if r["state"] == "complete")["award_rows"] == [
        ["Buy Social Canada", None, None]
    ]
    replies.append(dict(body=_fixture_download_page(DOWNLOAD)))
    assert cli.main(["capture-bonfire-details", "--only", SLUG]) == 0
    assert visits == [OPPORTUNITY, OPPORTUNITY + "0"]
    capsys.readouterr()
    assert cli.main(["verify-bonfire-details", "--only", SLUG]) == 0
    assert json.loads(capsys.readouterr().out)["by_buyer"][SLUG] == {"complete": 2}
    capsys.readouterr()
    assert cli.main(["verify-bonfire-details"]) == 1
    aggregate = json.loads(capsys.readouterr().out)
    expected = {p["slug"] for p in config.BONFIRE_PORTALS if p["enabled"] and p.get("permission")}
    assert aggregate["missing_buyers"] == sorted(expected - {SLUG})
    assert aggregate["by_buyer"] == {SLUG: {"complete": 2}}
    assert len(aggregate["opportunities"]) == 2


@pytest.mark.parametrize("damage", ["pdf", "registration", "award", "history", "listing", "broken_json", "observation"])
@requires_pdfinfo
def test_offline_receipt_requires_the_original_download_and_recorded_award(tmp_path, monkeypatch, capsys, damage):
    database = tmp_path / "release.sqlite"
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", database)
    with db.connect(database) as conn:
        db.init_db(conn)
        buyer = seed_buyers(conn)[SLUG]
        db.upsert_row(conn, PortalListing(buyer, OPPORTUNITY, native_ref="25Pr02", source="bonfire",
                                         status="Closed", result_notice="public_award"), overwrite=False)
        conn.execute("""INSERT INTO agency_award (buyer_id,native_ref,supplier_name_raw,report_url,source)
                        VALUES (?,?,'Buy Social Canada',?,'bonfire')""", (buyer, OPPORTUNITY, OPPORTUNITY))
    file = tmp_path / "Contract Award Notification.pdf"
    file.write_bytes(NOTICE)
    assert cli.main(["archive-bonfire-document", "--opportunity", OPPORTUNITY, "--source-url", OPPORTUNITY,
                     "--kind", "award_notice", "--file", str(file)]) == 0
    document = json.loads(capsys.readouterr().out)
    document.update(description="Contract Award Notification", created="November 25, 2025, 3:17 PM EST", current=True)
    data = json.dumps(dict(state="complete", buyer=SLUG, opportunity=OPPORTUNITY,
                           listing={"native_ref": "25Pr02", "title": None, "buyer_label": None,
                                    "posted_date": None, "closing_date": None},
                           listing_status="Closed", result_notice="public_award", gaps=[],
                           documents=[document], award_table_observed=True, award_rows=[["Buy Social Canada", None, None]],
                           captured_at="2026-11-24T10:45:00+00:00")).encode()
    history = tmp_path / "agencies/bonfire" / SLUG / "details/97473"
    history.mkdir(parents=True)
    snapshot = history / (hashlib.sha256(data).hexdigest() + ".json")
    snapshot.write_bytes(data)
    history.with_suffix(".json").write_bytes(data)
    verify = ["verify-bonfire-details", "--only", SLUG]
    assert cli.main(verify) == 0
    capsys.readouterr()
    if damage == "history":
        snapshot.unlink()
    elif damage == "pdf":
        (tmp_path / document["archive_path"]).write_bytes(b"corrupt")
    elif damage == "broken_json":
        history.with_suffix(".json").write_bytes(b"{")
    elif damage == "observation":
        data = json.dumps(dict(json.loads(data), award_table_observed=False)).encode()
        (history / (hashlib.sha256(data).hexdigest() + ".json")).write_bytes(data)
        history.with_suffix(".json").write_bytes(data)
    else:
        with db.connect(database) as conn:
            conn.execute({"award": "DELETE FROM agency_award",
                          "registration": "DELETE FROM bonfire_document",
                          "listing": "UPDATE portal_listing SET result_notice='no_public_award'"}[damage])
    assert cli.main(verify) == 1
    item, = json.loads(capsys.readouterr().out)["opportunities"]
    assert item["state"] == ("stale" if damage == "listing" else "invalid")


@requires_pdfinfo
def test_refresh_archives_changed_bytes_under_the_same_name_and_timestamp(portal, capsys):
    replies, visits = portal
    replacement = NOTICE + b"\n"
    second = DOWNLOAD.replace(b64encode(NOTICE).decode(), b64encode(replacement).decode())
    replies.extend([dict(body=_fixture_download_page(action)) for action in (DOWNLOAD, second)])
    args = ["capture-bonfire-details", "--opportunity", OPPORTUNITY]
    assert cli.main(args) == 0
    assert cli.main([*args, "--refresh"]) == 0
    archived = receipt()["documents"]
    assert {(config.DATA_DIR / entry["archive_path"]).read_bytes() for entry in archived} == {NOTICE, replacement}
    assert visits == [OPPORTUNITY, OPPORTUNITY]
    capsys.readouterr()
    assert cli.main(["verify-bonfire-details", "--only", SLUG]) == 1  # One sibling remains unvisited.
    assert json.loads(capsys.readouterr().out)["by_buyer"][SLUG] == {"complete": 1, "missing": 1}


def test_paginated_results_cannot_be_reported_as_a_complete_capture(portal):
    replies, visits = portal
    page = _fixture_download_page(DOWNLOAD)
    page = page.replace("<h2>Award Notices:</h2>", '<h2>Award Notices:</h2><div class="dataTables_wrapper">')
    page = page.replace("</body>", '<div class="dataTables_info">Showing 1 to 1 of 3 entries</div></div></body>')
    replies.append(dict(body=page))
    assert cli.main(["capture-bonfire-details", "--opportunity", OPPORTUNITY]) == 1
    data = receipt()
    assert visits == [OPPORTUNITY]
    assert data["state"] == "partial"
    assert not data["award_rows"]
    assert "pagination" in data["gaps"][0]["reason"]


def test_login_overlay_stops_before_trying_a_download_or_another_listing(portal):
    replies, visits = portal
    body = _fixture_download_page(DOWNLOAD).replace("</body>", "<p>Log in or Register to download</p></body>")
    replies.extend([dict(body=body), dict(body=body)])
    assert cli.main(["capture-bonfire-details", "--only", SLUG]) == 1
    assert len(visits) == 1
    path, = (config.DATA_DIR / "agencies/bonfire" / SLUG / "details").glob("*.json")
    report = json.loads(path.read_text())
    assert report["sign_in_required"] and not report["documents"]
    assert report["gaps"] == [
        {"filename": "Contract Award Notification.pdf", "reason": "sign-in required for supporting files"},
    ]
    assert report["award_rows"] == [["Buy Social Canada", None, None]]


def test_access_block_on_a_portal_subrequest_stops_the_batch_and_omits_private_urls(portal, capsys):
    replies, visits = portal
    body = _fixture_download_page(DOWNLOAD).replace(
        "<h2>Project Details</h2>",
        """<script>fetch("/protected").then(() => {
            document.body.insertAdjacentHTML("afterbegin", "<h2>Project Details</h2>")
        })</script>""",
    )
    replies.extend([dict(body=body), dict(body=body)])
    assert cli.main(["capture-bonfire-details", "--only", SLUG]) == 1
    assert len(visits) == 1
    report, = json.loads(capsys.readouterr().out)
    assert report["state"] == "blocked" and "429" in report["gaps"][0]["reason"]
    assert "/protected" not in json.dumps(report)
    assert report["documents"] == []


def test_private_invalid_session_is_rejected_without_printing_the_payload(tmp_path, monkeypatch, capsys):
    database = tmp_path / "bids.sqlite"
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", database)
    with db.connect(database) as conn:
        db.init_db(conn)
        buyer = seed_buyers(conn)[SLUG]
        db.upsert_row(conn, PortalListing(buyer, OPPORTUNITY, source="bonfire"), overwrite=False)
    session = tmp_path / "session.json"
    session.write_text('{"cookies": "private-test-payload", "origins": []}')
    session.chmod(0o600)
    assert cli.main(["capture-bonfire-details", "--storage-state", str(session)]) == 1
    output = capsys.readouterr()
    assert "private-test-payload" not in output.err + output.out
    assert "session" in output.err
    assert not (tmp_path / "agencies").exists()


@requires_pdfinfo
def test_bounded_backfill_makes_progress_past_an_inaccessible_file(portal):
    replies, visits = portal
    replies.extend([dict(body=_fixture_download_page("–")), dict(body=_fixture_download_page(DOWNLOAD))])
    args = ["capture-bonfire-details", "--only", SLUG, "--limit", "1"]
    assert cli.main(args) == 1
    assert cli.main(args) == 0
    assert len(set(visits)) == 2
    assert receipt()["state"] == "complete"


@requires_pdfinfo
def test_missing_award_table_is_unresolved_without_an_explicit_negative_flag(portal):
    replies, visits = portal
    with db.connect(config.DB_PATH) as conn:
        conn.execute("UPDATE portal_listing SET status='Closed',result_notice=NULL")
    html = _fixture_download_page(DOWNLOAD).replace("<th>Vendor</th>", "<th>Winner</th>")
    replies.append(dict(body=html))
    assert cli.main(["capture-bonfire-details", "--opportunity", OPPORTUNITY]) == 1
    assert receipt()["state"] == "partial"
    assert "award table" in receipt()["gaps"][0]["reason"]


@pytest.mark.parametrize("change", ["supplier", "disappearance", "merged"])
@requires_pdfinfo
def test_conflicting_awards_preserve_every_line_and_leave_a_reviewable_gap(portal, capsys, change):
    replies, visits = portal
    first = _fixture_download_page(DOWNLOAD)
    second = first.replace("Buy Social Canada", "A different vendor")
    if change == "merged":
        paid = "<tr><td>Buy Social Canada</td><td>-</td><td>$100</td><td></td></tr>"
        first = first.replace("</td></tr></tbody></table>\n    </body>", "</td></tr>" + paid + "</tbody></table>\n    </body>")
        second = _fixture_download_page(DOWNLOAD).replace("<td>-</td><td>-</td>", "<td>-</td><td>$100</td>")
    if change == "disappearance":
        second = first.split("<h2>Award Notices:")[0]
    replies.extend([dict(body=first), dict(body=second)])
    # A separate listing can legitimately have two award lines.
    url = OPPORTUNITY + "0" if change == "merged" else OPPORTUNITY
    args = ["capture-bonfire-details", "--opportunity", url]
    assert cli.main(args) == 0
    with db.connect(config.DB_PATH) as conn:
        before = build_export_document(conn)["buyers"]
        if change == "disappearance":
            conn.execute("UPDATE portal_listing SET status='Closed',result_notice='no_public_award'")
    assert cli.main(args) == 1
    capsys.readouterr()
    assert cli.main(["verify-bonfire-details", "--only", SLUG]) == 1
    item, = [r for r in json.loads(capsys.readouterr().out)["opportunities"] if r["opportunity"] == url]
    assert item["state"] == "partial"
    assert "previously recorded" in item["gaps"][0]["reason"]
    with db.connect(config.DB_PATH) as conn:
        after = build_export_document(conn)["buyers"]
    previous, = [b["awards"] for b in before if b["slug"] == SLUG]
    current, = [b["awards"] for b in after if b["slug"] == SLUG]
    assert len(previous) == (2 if change == "merged" else 1)
    assert previous == current


@pytest.mark.parametrize("status", [429, 503])
def test_server_deferral_is_shared_with_the_listing_collector_and_survives_restart(portal, capsys, status):
    replies, visits = portal
    replies.extend([dict(status=status, headers={"Retry-After": "120"}, body="Busy"),
                    dict(body=_fixture_download_page(DOWNLOAD))])
    args = ["capture-bonfire-details", "--only", SLUG]
    assert cli.main(args) == 1
    assert len(visits) == 1
    report, = json.loads(capsys.readouterr().out)
    assert report["state"] == "blocked"
    deadline = config.DATA_DIR / "agencies/bonfire" / SLUG / "retry-not-before.txt"
    assert deadline.is_file()
    assert cli.main(args) == 1
    assert len(visits) == 1
    assert deadline.read_text().strip() in capsys.readouterr().err


def test_login_panel_instead_of_file_table_stops_after_the_first_public_result(portal):
    replies, visits = portal
    html = _fixture_download_page(DOWNLOAD)
    html = html[:html.index("<table>")] + "<p>Log in or Register to download</p>" + html[html.index("<h2>Award"):]
    replies.extend([dict(body=html), dict(body=html)])
    assert cli.main(["capture-bonfire-details", "--only", SLUG]) == 1
    assert len(visits) == 1
    path, = (config.DATA_DIR / "agencies/bonfire" / SLUG / "details").glob("*.json")
    data = json.loads(path.read_text())
    assert data["sign_in_required"]
    assert data["award_rows"] == [["Buy Social Canada", None, None]]


def test_changed_result_indicator_invalidates_even_a_blocked_visit(portal, capsys):
    replies, visits = portal
    replies.append(dict(status=403, body="Blocked"))
    assert cli.main(["capture-bonfire-details", "--opportunity", OPPORTUNITY]) == 1
    capsys.readouterr()
    with db.connect(config.DB_PATH) as conn:
        conn.execute("UPDATE portal_listing SET result_notice='no_public_award'")
    assert cli.main(["verify-bonfire-details", "--only", SLUG]) == 1
    assert json.loads(capsys.readouterr().out)["by_buyer"][SLUG] == {"missing": 1, "stale": 1}


def test_sign_in_on_one_row_stops_before_an_enabled_download_on_the_next(portal):
    replies, visits = portal
    second = f"<tr><td>Other.pdf</td><td>Other</td><td>Terms</td><td>May 1</td><td>{DOWNLOAD}</td></tr>"
    html = _fixture_download_page("–").replace("</tbody>", second + "</tbody>", 1)
    html = html.replace("</body>", "<p>Log in or Register</p></body>")
    replies.extend([dict(body=html), dict(body=_fixture_download_page(DOWNLOAD))])
    assert cli.main(["capture-bonfire-details", "--only", SLUG]) == 1
    assert len(visits) == 1
    data = json.loads(next((config.DATA_DIR / "agencies/bonfire" / SLUG / "details").glob("*.json")).read_text())
    assert data["sign_in_required"] and data["documents"] == []
    assert [gap["filename"] for gap in data["gaps"]] == ["Contract Award Notification.pdf", "Other.pdf"]
    assert data["award_rows"] == [["Buy Social Canada", None, None]]
    assert not list(config.DATA_DIR.glob("agencies/bonfire/documents/*"))


def test_late_retry_belongs_to_the_visited_buyer_and_stops_the_next_one(portal, capsys):
    replies, visits = portal
    url = "https://ttc.bonfirehub.ca/opportunities/110871"
    slug = "toronto-transit-commission"
    with db.connect(config.DB_PATH) as conn:
        buyer, = conn.execute("SELECT id FROM buyer WHERE slug=?", (slug,)).fetchone()
        db.upsert_row(conn, PortalListing(buyer, url, native_ref="TTC example", source="bonfire",
                                         status="Awarded", result_notice="public_award"), overwrite=False)
    page = _fixture_download_page("–").replace("25Pr02", "TTC example")
    start, end = page.index("<tbody>"), page.index("</tbody>")
    page = (page[:start] + "<tbody><tr><td>No data available in table</td></tr>" + page[end:]
            + '<script>setTimeout(() => fetch("/late-deferral"), 500)</script>')
    replies.extend([dict(body=page), dict(body=_fixture_download_page(DOWNLOAD))])
    assert cli.main(["capture-bonfire-details", "--limit", "2"]) == 1
    report, = json.loads(capsys.readouterr().out)
    assert visits == [url]
    assert report["buyer"] == slug and report["state"] == "blocked"
    assert "429" in report["gaps"][0]["reason"]
    archive = config.DATA_DIR / "agencies/bonfire"
    assert (archive / slug / "retry-not-before.txt").is_file()
    assert not (archive / SLUG / "retry-not-before.txt").exists()
    assert cli.main(["capture-bonfire-details", "--only", slug]) == 1
    assert visits == [url]


@pytest.mark.parametrize("missing", ["empty", "rfp_only", "vendor"])
@requires_pdfinfo
def test_25pr02_requires_the_observed_supplier_and_the_original_award_document(portal, capsys, missing):
    replies, _ = portal
    page = _fixture_download_page(DOWNLOAD)
    if missing == "empty":
        start, end = page.index("<tbody>"), page.index("</tbody>")
        page = page[:start] + "<tbody><tr><td>No data available in table</td></tr>" + page[end:]
    elif missing == "rfp_only":
        page = page.replace("Contract Award Notification", "Original RFP")
    else:
        page = page.replace("Buy Social Canada", "Different Supplier")
    replies.append(dict(body=page))
    assert cli.main(["capture-bonfire-details", "--opportunity", OPPORTUNITY]) == 1
    saved = receipt()
    assert saved["state"] == "partial"
    assert "25Pr02" in saved["gaps"][0]["reason"]
    if missing == "vendor":
        assert saved["conflicting_award_rows"] == [["Different Supplier", None, None]]
        with db.connect(config.DB_PATH) as conn:
            assert not conn.execute("SELECT * FROM agency_award").fetchall()
    # An earlier collector could store the same incomplete evidence as a success.
    saved.update(state="complete", gaps=[])
    encoded = json.dumps(saved).encode()
    history = config.DATA_DIR / "agencies/bonfire" / SLUG / "details/97473"
    (history / (hashlib.sha256(encoded).hexdigest() + ".json")).write_bytes(encoded)
    history.with_suffix(".json").write_bytes(encoded)
    capsys.readouterr()
    assert cli.main(["verify-bonfire-details", "--only", SLUG]) == 1
    report, = [r for r in json.loads(capsys.readouterr().out)["opportunities"] if r["opportunity"] == OPPORTUNITY]
    assert report["state"] == "invalid"


@requires_pdfinfo
@pytest.mark.parametrize("visible", [True, False])
def test_review_a_new_portal_award_alongside_a_prior_vendor_appointment(portal, visible):
    from toronto_bids.models import AgencyAward

    replies, visits = portal
    slug = "waterfront-toronto"
    url = "https://waterfrontoronto.bonfirehub.ca/opportunities/54242"
    with db.connect(config.DB_PATH) as conn:
        buyer = seed_buyers(conn)[slug]
        db.upsert_row(conn, PortalListing(buyer, url, native_ref="RFP #2022-17", source="bonfire",
                                         status="Closed", result_notice="no_public_award"), overwrite=False)
        db.upsert_row(conn, AgencyAward(buyer, url, "Cision Canada Inc.", lot="Vendor of Record",
                                       report_url="https://www.waterfrontoronto.ca/node/6573",
                                       source="waterfront_roster"), overwrite=False)
    body = _fixture_download_page(DOWNLOAD).replace("25Pr02", "RFP #2022-17")
    body = body.replace("Buy Social Canada", "Cision Canada Inc.")
    if not visible:
        body = body.split("<h2>Award Notices:")[0].replace("Contract Award Notification", "Original RFP")
    replies.append(dict(body=body))
    assert cli.main(["capture-bonfire-details", "--only", slug, "--opportunity", url]) == int(visible)
    saved = json.loads((config.DATA_DIR / "agencies/bonfire" / slug / "details/54242.json").read_text())
    if visible:
        assert saved["conflicting_award_rows"] == [["Cision Canada Inc.", None, None]]
        assert "roster" in str(saved["gaps"])
    else:
        assert saved["state"] == "complete" and not saved["award_rows"]
    with db.connect(config.DB_PATH) as conn:
        assert [tuple(r) for r in conn.execute("SELECT source,lot FROM agency_award")] == [
            ("waterfront_roster", "Vendor of Record")
        ]
    assert visits == [url]


@pytest.mark.parametrize("table", ["Award Notices", "Supporting Documentation"])
def test_incomplete_rendered_rows_fail_even_when_pagination_says_all_visible(portal, table):
    replies, _ = portal
    start = f"<h2>{table}:</h2>"
    page = _fixture_download_page(DOWNLOAD)
    before, after = page.split(start)
    info = '<div class="dt-info">Showing 1 to 2 of 2 entries</div>'
    after = after.replace("</table>", "</table>" + info + "</div>", 1)
    replies.append(dict(body=before + start + '<div class="dt-container">' + after))
    assert cli.main(["capture-bonfire-details", "--opportunity", OPPORTUNITY]) == 1
    saved = receipt()
    assert saved["state"] == "partial" and "pagination" in saved["gaps"][0]["reason"]
    assert not saved["documents"]
    if table == "Award Notices":
        assert not saved["award_rows"]


def test_login_barrier_stops_batch_even_when_the_award_is_in_conflict(portal):
    replies, visits = portal
    with db.connect(config.DB_PATH) as conn:
        conn.execute("UPDATE portal_listing SET status='Closed',result_notice='no_public_award' "
                     "WHERE portal_url<>?", (OPPORTUNITY,))
    page = _fixture_download_page("Sign in to download").replace("Buy Social Canada", "Another vendor")
    replies.extend([dict(body=page), dict(body=_fixture_download_page(DOWNLOAD))])
    assert cli.main(["capture-bonfire-details", "--only", SLUG]) == 1
    assert visits == [OPPORTUNITY]
    saved = receipt()
    assert saved["sign_in_required"] and saved["state"] == "partial"
    assert not saved["documents"] and saved["conflicting_award_rows"] == [["Another vendor", None, None]]


@requires_pdfinfo
@pytest.mark.parametrize("change", ["native_ref", "title", "posted_date", "closing_date"])
def test_receipt_belongs_to_the_original_listing_identity(portal, capsys, change):
    replies, visits = portal
    replies.append(dict(body=_fixture_download_page(DOWNLOAD)))
    args = ["capture-bonfire-details", "--opportunity", OPPORTUNITY]
    assert cli.main(args) == 0
    with db.connect(config.DB_PATH) as conn:
        value = "2027-01-08" if change.endswith("_date") else "25Pr99"
        conn.execute(f"UPDATE portal_listing SET {change}=? WHERE portal_url=?", (value, OPPORTUNITY))
    capsys.readouterr()
    assert cli.main(["verify-bonfire-details", "--only", SLUG]) == 1
    assert json.loads(capsys.readouterr().out)["by_buyer"][SLUG] == {"stale": 1, "missing": 1}
    assert visits == [OPPORTUNITY]
    if change == "native_ref":
        replies.append(dict(body=_fixture_download_page(DOWNLOAD).replace("25Pr02", "25Pr99")))
        assert cli.main(args) == 1
        assert receipt()["state"] == "partial" and "25Pr02" in str(receipt()["gaps"])


@requires_pdfinfo
def test_failed_refresh_retries_the_download_and_keeps_only_the_latest_version_current(portal):
    replies, visits = portal
    with db.connect(config.DB_PATH) as conn:
        conn.execute("DELETE FROM portal_listing WHERE portal_url<>?", (OPPORTUNITY,))
    replacement = NOTICE + b"\n"
    new = DOWNLOAD.replace(b64encode(NOTICE).decode(), b64encode(replacement).decode())
    replies.extend(dict(body=_fixture_download_page(link)) for link in (DOWNLOAD, "-", new, "-"))
    args = ["capture-bonfire-details", "--only", SLUG]
    assert cli.main(args) == 0
    assert cli.main([*args, "--refresh"]) == 1
    assert receipt()["state"] == "partial"
    assert cli.main(args) == 0
    saved = receipt()
    assert {d["sha256"] for d in saved["documents"]} == {
        hashlib.sha256(body).hexdigest() for body in (NOTICE, replacement)
    }
    current, = [d for d in saved["documents"] if d["current"]]
    assert current["sha256"] == hashlib.sha256(replacement).hexdigest()
    assert cli.main([*args, "--opportunity", OPPORTUNITY]) == 0
    assert [d for d in receipt()["documents"] if d["current"]] == [current]
    assert visits == [OPPORTUNITY] * 4


@requires_pdfinfo
def test_wrong_suggested_filename_does_not_get_renamed_or_logged(portal, capsys):
    replies, _ = portal
    wrong = DOWNLOAD.replace('download="Contract Award Notification.pdf"', 'download="Unexpected RFP.pdf"')
    replies.append(dict(body=_fixture_download_page(wrong)))
    assert cli.main(["capture-bonfire-details", "--opportunity", OPPORTUNITY]) == 1
    saved = receipt()
    assert saved["state"] == "partial" and not saved["documents"]
    assert "filename" in saved["gaps"][0]["reason"]
    output = capsys.readouterr()
    assert "Unexpected RFP" not in json.dumps(saved) + output.out + output.err
    with db.connect(config.DB_PATH) as conn:
        assert not conn.execute("SELECT 1 FROM bonfire_document").fetchone()


@requires_pdfinfo
@pytest.mark.parametrize("origin", ["portal", "publisher"])
def test_25pr02_award_cannot_be_the_same_file_as_the_rfp(portal, origin):
    from toronto_bids.sources.bonfire import archive_document

    replies, _ = portal
    page = _fixture_download_page(DOWNLOAD)
    if origin == "portal":
        rfp = DOWNLOAD.replace("Contract Award Notification", "Original RFP")
        row = f"<tr><td>Original RFP.pdf</td><td>Documentation</td><td>RFP</td><td>Oct 15</td><td>{rfp}</td></tr>"
        page = page.replace("</tbody>", row + "</tbody>", 1)
    else:
        path = config.DATA_DIR / "Original RFP.pdf"
        path.write_bytes(NOTICE)
        with db.connect(config.DB_PATH) as conn:
            archive_document(conn, config.DATA_DIR, OPPORTUNITY, "https://taf.ca/rfp.pdf", "solicitation", path)
    replies.append(dict(body=page))
    assert cli.main(["capture-bonfire-details", "--opportunity", OPPORTUNITY]) == 1
    saved = receipt()
    assert saved["state"] == "partial" and "25Pr02" in str(saved["gaps"])
    with db.connect(config.DB_PATH) as conn:
        assert [r[0] for r in conn.execute("SELECT kind FROM bonfire_document")] == ["solicitation"]


@requires_pdfinfo
@pytest.mark.parametrize("difference", ["time", "value", "additional"])
def test_25pr02_surfaces_changes_to_the_human_observation_for_review(portal, difference):
    replies, _ = portal
    page = _fixture_download_page(DOWNLOAD)
    if difference == "time":
        page = page.replace("Nov 25th 2025", "Nov 25th 2018")
    elif difference == "value":
        page = page.replace("<td>-</td><td>-</td>", "<td>2025-11-20</td><td>$350.00</td>")
    else:
        row = "<tr><td>Another vendor</td><td>-</td><td>-</td><td></td></tr>"
        page = page.replace("</tbody></table>\n    </body>", row + "</tbody></table>\n    </body>")
    replies.append(dict(body=page))
    assert cli.main(["capture-bonfire-details", "--opportunity", OPPORTUNITY]) == 1
    saved = receipt()
    assert saved["state"] == "partial" and "25Pr02" in str(saved["gaps"])
    if difference == "time":
        assert "2018" in saved["documents"][0]["created"]
    else:
        assert saved["conflicting_award_rows"] and not saved["award_rows"]
        with db.connect(config.DB_PATH) as conn:
            assert not conn.execute("SELECT 1 FROM agency_award").fetchone()


@requires_pdfinfo
@pytest.mark.parametrize("other", [TINY, NOTICE.replace(b"25Pr02", b"25Pr03"),
                                  NOTICE.replace(b"Buy Social Canada", b"Different Company")],
                         ids=["unrelated", "another-reference", "another-supplier"])
def test_25pr02_checks_the_contents_even_with_a_matching_download_name(portal, capsys, other):
    replies, _ = portal
    link = DOWNLOAD.replace(b64encode(NOTICE).decode(), b64encode(other).decode())
    replies.append(dict(body=_fixture_download_page(link)))
    assert cli.main(["capture-bonfire-details", "--opportunity", OPPORTUNITY]) == 1
    saved = receipt()
    assert saved["state"] == "partial" and "25Pr02" in str(saved["gaps"])
    candidate, = saved["documents"]
    assert (config.DATA_DIR / candidate["archive_path"]).read_bytes() == other
    saved.update(state="complete", gaps=[])
    data = json.dumps(saved).encode()
    history = config.DATA_DIR / "agencies" / "bonfire" / SLUG / "details/97473"
    (history / (hashlib.sha256(data).hexdigest() + ".json")).write_bytes(data)
    history.with_suffix(".json").write_bytes(data)
    capsys.readouterr()
    assert cli.main(["verify-bonfire-details", "--only", SLUG]) == 1
    assert json.loads(capsys.readouterr().out)["by_buyer"][SLUG] == {"invalid": 1, "missing": 1}


@pytest.mark.parametrize("case", ["cached", "conflict", "enabled", "ambiguous"])
@requires_pdfinfo
def test_disabled_download_under_a_login_prompt_stops_before_reuse_or_sorting(portal, case):
    replies, visits = portal
    with db.connect(config.DB_PATH) as conn:
        conn.execute("UPDATE portal_listing SET status='Closed',result_notice='no_public_award' "
                     "WHERE portal_url<>?", (OPPORTUNITY,))
    args = ["capture-bonfire-details", "--only", SLUG]
    if case == "cached":
        replies.append(dict(body=_fixture_download_page(DOWNLOAD)))
        args.extend(["--opportunity", OPPORTUNITY])
        assert cli.main(args) == 0
        visits.clear()
    page = _fixture_download_page("–").replace("</body>", "<p>Log in or Register</p></body>")
    if case == "ambiguous":
        table = page[page.index("<table>"):page.index("</table>") + len("</table>")]
        page = page.replace(table, table + table)
    elif case == "conflict":
        page = page.replace("Buy Social Canada", "Another vendor")
    elif case == "enabled":
        link = DOWNLOAD.replace("Contract Award Notification", "Other")
        other = f"<tr><td>Other.pdf</td><td>Other</td><td>Terms</td><td>May 1</td><td>{link}</td></tr>"
        page = page.replace("</tbody>", other + "</tbody>", 1)
    replies.extend([dict(body=page), dict(body=_fixture_download_page(DOWNLOAD))])
    assert cli.main(args) == 1
    saved = receipt()
    assert visits == [OPPORTUNITY] and saved["sign_in_required"]
    assert saved["state"] == "partial" and not any(d["current"] for d in saved["documents"])
    if case != "cached":
        assert not list(config.DATA_DIR.glob("agencies/bonfire/documents/*"))


@requires_pdfinfo
def test_25pr02_rechecks_an_unverified_pdf_without_losing_old_bytes(portal):
    replies, visits = portal
    wrong = DOWNLOAD.replace(b64encode(NOTICE).decode(), b64encode(TINY).decode())
    replies.extend(dict(body=_fixture_download_page(link)) for link in (DOWNLOAD, wrong, DOWNLOAD))
    args = ["capture-bonfire-details", "--opportunity", OPPORTUNITY]
    assert cli.main(args) == 0
    assert cli.main([*args, "--refresh"]) == 1
    assert receipt()["state"] == "partial"
    assert cli.main(args) == 0
    docs = receipt()["documents"]
    assert {(config.DATA_DIR / doc["archive_path"]).read_bytes(): doc["current"] for doc in docs} == {
        NOTICE: True, TINY: False
    }
    assert visits == [OPPORTUNITY] * 3


@pytest.mark.parametrize("signed_in", [True, False])
def test_do_not_write_a_signed_download_label_to_logs_or_receipts(portal, capsys, signed_in):
    replies, _ = portal
    page = _fixture_download_page(DOWNLOAD if signed_in else "Sign in to download")
    page = page.replace("Notification.pdf</td>", "Notification.pdf?sig=private-test</td>")
    replies.append(dict(body=page))
    assert cli.main(["capture-bonfire-details", "--opportunity", OPPORTUNITY]) == 1
    output = capsys.readouterr()
    assert "private-test" not in json.dumps(receipt()) + output.out + output.err
    assert not list(config.DATA_DIR.glob("agencies/bonfire/documents/*"))


def _empty_tables(award_message, file_message="No data available in table"):
    return f"""<h2>Project Details</h2><p>25Pr02</p>
        <table><thead><tr><th>File</th><th>Type</th><th>Description</th><th>Date Created</th><th>Actions</th></tr></thead>
        <tbody><tr><td colspan="5">{file_message}</td></tr></tbody></table>
        <table><thead><tr><th>Vendor</th><th>Date Awarded</th><th>Value</th></tr></thead>
        <tbody><tr><td colspan="3">{award_message}</td></tr></tbody></table>"""


@pytest.mark.parametrize("table", ["award", "files"])
def test_filtered_table_without_pager_does_not_prove_an_empty_result(portal, table):
    replies, _ = portal
    with db.connect(config.DB_PATH) as conn:
        conn.execute("UPDATE portal_listing SET status='Closed',result_notice='no_public_award'")
    empty, filtered = "No data available in table", "No matching records found"
    page = _empty_tables(filtered, empty) if table == "award" else _empty_tables(empty, filtered)
    replies.append(dict(body=page))
    assert cli.main(["capture-bonfire-details", "--opportunity", OPPORTUNITY + "0"]) == 1
    saved = json.loads((config.DATA_DIR / "agencies/bonfire" / SLUG / "details/974730.json").read_text())
    assert saved["state"] == "partial" and "filter" in saved["gaps"][0]["reason"]


@pytest.mark.parametrize("damage", ["amount", "extra", "wrong_source"])
def test_a_changed_award_cannot_pass_verification_or_be_discarded_on_refresh(portal, capsys, damage):
    replies, _ = portal
    url = OPPORTUNITY + "0"
    page = _empty_tables("dummy").replace(
        '<td colspan="3">dummy</td>', '<td>Vendor A</td><td>2025-01-12</td><td>$120.50</td>',
    )
    args = ["capture-bonfire-details", "--opportunity", url]
    replies.extend([dict(body=page), dict(body=page)])
    assert cli.main(args) == 0
    with db.connect(config.DB_PATH) as conn:
        assert conn.execute("SELECT award_amount_numeric FROM agency_award").fetchone()[0] == 120.50
        if damage == "amount":
            conn.execute("UPDATE agency_award SET award_amount_numeric=9999")
        elif damage == "extra":
            conn.execute("""
                INSERT INTO agency_award(buyer_id,native_ref,supplier_name_raw,report_url,source)
                SELECT buyer_id,native_ref,'Vendor B',?,'bonfire' FROM agency_award
            """, (OPPORTUNITY,))
        else:
            conn.execute("UPDATE agency_award SET report_url=?", (OPPORTUNITY,))
        held = conn.execute("SELECT * FROM agency_award ORDER BY id").fetchall()
    capsys.readouterr()
    assert cli.main(["verify-bonfire-details", "--only", SLUG]) == 1
    assert json.loads(capsys.readouterr().out)["by_buyer"][SLUG] == {"missing": 1, "invalid": 1}
    assert cli.main(args) == 1
    with db.connect(config.DB_PATH) as conn:
        assert conn.execute("SELECT * FROM agency_award ORDER BY id").fetchall() == held


def test_verification_separates_an_empty_table_from_an_absent_table(portal, capsys):
    replies, _ = portal
    url = OPPORTUNITY + "0"
    with db.connect(config.DB_PATH) as conn:
        conn.execute("UPDATE portal_listing SET status='Closed',result_notice='no_public_award'")
    empty = _empty_tables("No data available in table")
    missing = empty.split("</table>", 1)[0] + "</table>"
    for page, observed, rows in [(empty, True, []), (missing, False, None)]:
        replies.append(dict(body=page))
        assert cli.main(["capture-bonfire-details", "--opportunity", url]) == 0
        capsys.readouterr()
        assert cli.main(["verify-bonfire-details", "--only", SLUG]) == 1  # Other opportunity unvisited.
        records = json.loads(capsys.readouterr().out)["opportunities"]
        item, = [item for item in records if item["opportunity"] == url]
        assert item["state"] == "complete"
        assert item["award_table_observed"] is observed
        assert item["award_rows"] == rows

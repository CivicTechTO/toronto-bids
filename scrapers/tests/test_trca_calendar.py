"""Check eSCRIBE calendar coverage against an offline copy of the original documents."""

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from toronto_bids import cli, config
from toronto_bids.sources import trca_board, trca_calendar
from toronto_bids.store import db

PDF = (Path(__file__).parent / "fixtures/agencies/trca_20812.pdf").read_bytes()
DIGEST = hashlib.sha256(PDF).hexdigest()
BASE = "https://pub-trca.escribemeetings.com/"
needs_poppler = pytest.mark.skipif(shutil.which("pdftotext") is None, reason="requires pdftotext")


def _link(doc, kind):
    return {"Type": kind, "Format": ".pdf", "Url": f"/FileStream.ashx?DocumentId={doc}", "Title": kind}


def _meeting(mid, *links):
    return {"ID": mid, "MeetingName": "Partners in Project Green Executive Management Committee",
            "StartDate": "2026/06/16 09:30:00",
            "MeetingDocumentLink": list(links), "HasAgenda": True}


def _register(conn, doc, kind="agency_board", digest=DIGEST):
    conn.execute("INSERT INTO background_pdf (url,kind,sha256,text) VALUES(?,?,?,'recorded minutes')",
                 (BASE + "filestream.ashx?DocumentId=" + str(doc), kind, digest))


@pytest.fixture
def archive(tmp_path):
    root = tmp_path / "archive"
    root.mkdir()
    (root / (DIGEST + ".pdf")).write_bytes(PDF)
    packet = (Path(__file__).parent / "fixtures/agencies/trca_20636.pdf").read_bytes()
    packet_digest = hashlib.sha256(packet).hexdigest()
    (root / (packet_digest + ".pdf")).write_bytes(packet)
    database = tmp_path / "release.sqlite"
    with db.connect(database) as conn:
        db.init_db(conn)
        _register(conn, 20812)
        _register(conn, 20636, "trca_minutes", packet_digest)
        _register(conn, 20909, "trca_minutes_attachment")
    path = tmp_path / "calendar-2026.json"
    path.write_text(json.dumps({"d": [
        _meeting("first", _link(20812, "PostMinutes"), _link(20813, "MinutesWithAttachments"),
                 _link(20909, "AdditionalDocuments"), {"Type": "AdditionalDocuments", "Format": ".mp4"}),
        dict(_meeting("second", _link(20636, "MinutesWithAttachments")), StartDate="2026/04/14 09:30:00"),
    ]}))
    return path, database, root


def _command(archive):
    path, database, root = archive
    return ["verify-trca-calendar", str(path), "--database", str(database), "--reports-dir", str(root)]


def _page(folder, stage, *entries, mid="first"):
    action = f"./Meeting.aspx?Id={mid}&amp;Agenda={stage}&amp;lang=English"
    links = "".join(
        f'<div class="AgendaItemAttachment AgendaItemAttachment{item}"><span class="Sequence">1.</span>'
        f'<a href="filestream.ashx?DocumentId={doc}">{title}</a></div>' for item, doc, title in entries
    )
    # The mobile and desktop versions repeat each attachment.
    path = folder / f"{mid}-{stage}.html"
    path.write_text(f'<html><form action="{action}"><div class="AgendaItem AgendaItem1">'
                    f'{links}{links}</div></form></html>')
    return path


@pytest.fixture
def attachment_pages(archive):
    path, _, root = archive
    calendar = json.loads(path.read_bytes())
    meeting = calendar["d"][0]
    for stage in ("Agenda", "Merged", "PostMinutes"):
        meeting["MeetingDocumentLink"].append(dict(
            Type=stage, Format="HTML", Url=f"/Meeting.aspx?Id=first&Agenda={stage}&lang=English",
        ))
        _page(root, stage, (48, 20909, "Map.pdf"))
    path.write_text(json.dumps({"d": [meeting]}))
    return _command(archive) + ["--attachments-dir", str(root)]


@needs_poppler
def test_attachment_check_includes_late_reports_even_when_a_packet_is_listed(archive, attachment_pages, capsys):
    _, database, folder = archive
    before = database.read_bytes()
    assert cli.main(attachment_pages) == 0
    assert json.loads(capsys.readouterr().out)["verified"]
    _page(folder, "Merged", (48, 20909, "Map.pdf"), (49, 12888, "Asphalt.pdf"))
    _page(folder, "PostMinutes", (48, 20909, "Map.pdf"), (49, 12932, "Asphalt.pdf"))
    assert cli.main(_command(archive)) == 0
    assert "attachments" not in json.loads(capsys.readouterr().out)
    assert cli.main(attachment_pages) == 1
    report = json.loads(capsys.readouterr().out)
    assert not report["verified"] and not report["attachments"]["verified"]
    positions = report["attachments"]["positions"]
    assert [(row["item"], row["title"], row["state"]) for row in positions] == [
        ("48", "Map.pdf", "verified"), ("49", "Asphalt.pdf", "not_indexed"),
    ]
    assert positions[1]["ids"] == {"Merged": 12888, "PostMinutes": 12932}
    assert database.read_bytes() == before


@pytest.mark.parametrize("later, state", [
    (20812, "verified"),            # New ID, byte-identical file.
    (20636, "changed"),             # Same filename, different document.
    (21069, "partial"),             # Original held, later ID unseen.
    (21314, "unverified"),          # Indexed PDF with no matching file.
])
def test_attachment_equivalence_needs_the_files(archive, attachment_pages, capsys, later, state):
    _, database, folder = archive
    with db.connect(database) as conn:
        _register(conn, 21314, digest="a" * 64)
    for stage in ("Agenda", "Merged", "PostMinutes"):
        number = later if stage == "PostMinutes" or later == 21314 else 20909
        _page(folder, stage, (25, number, "Roster.pdf"))
    cli.main(attachment_pages)
    report = json.loads(capsys.readouterr().out)["attachments"]
    position, = report["positions"]
    assert position["state"] == state
    assert report["verified"] == (state == "verified")
    if later == 21314:
        assert report["documents"] == [{"id": 21314, "sha256": "a" * 64, "state": "missing_file"}]


@pytest.mark.parametrize("change, expected", [
    ("absent", "missing_page"), ("wrong_meeting", "invalid_page"), ("wrong_stage", "invalid_page"),
    ("challenge", "invalid_page"), ("malformed_url", "invalid_page"), ("no_html_link", "unlisted"),
    ("missing_href", "invalid_page"), ("renamed_endpoint", "invalid_page"), ("missing_title", "invalid_page"),
    ("no_action_target", "invalid_page"),
])
def test_unseen_attachment_pages_are_distinct_from_unindexed_reports(
        archive, attachment_pages, capsys, change, expected):
    path, _, folder = archive
    page = folder / "first-Merged.html"
    if change == "absent":
        page.rename(folder / "first-Merged-old.html")
    elif change == "no_html_link":
        data = json.loads(path.read_bytes())
        meeting = data["d"][0]
        meeting["MeetingDocumentLink"] = [l for l in meeting["MeetingDocumentLink"] if l["Type"] != "Merged"]
        meeting["MeetingDocumentLink"].append(_link(12892, "Merged"))
        path.write_text(json.dumps(data))
    elif change == "wrong_meeting":
        page.write_text(page.read_text().replace("Id=first", "Id=other"))
    elif change == "wrong_stage":
        page.write_text(page.read_text().replace("Agenda=Merged", "Agenda=Agenda"))
    elif change == "malformed_url":
        page.write_text(page.read_text().replace("filestream.ashx", "https://other.test/filestream.ashx"))
    elif change == "missing_href":
        page.write_text(page.read_text().replace("href=", "data-ref="))
    elif change == "renamed_endpoint":
        page.write_text(page.read_text().replace("filestream.ashx", "moved"))
    elif change == "missing_title":
        page.write_text(page.read_text().replace("Map.pdf", ""))
    elif change == "no_action_target":
        page.write_text(page.read_text().replace('action="', 'action="" data-original="'))
    else:
        page.write_text("<html>Please sign in</html>")
    assert cli.main(attachment_pages) == 1
    report = json.loads(capsys.readouterr().out)["attachments"]
    assert [(p["stage"], p["state"]) for p in report["pages"]] == [
        ("Agenda", "observed"), ("Merged", expected), ("PostMinutes", "observed"),
    ]
    assert [r["state"] for r in report["positions"]] == ["verified"]
    assert not report["verified"]


def test_attachment_check_requires_an_advertised_agenda_even_when_only_minutes_are_linked(
        archive, attachment_pages, capsys):
    path = archive[0]
    data = json.loads(path.read_bytes())
    meeting = data["d"][0]
    meeting["MeetingDocumentLink"] = [
        link for link in meeting["MeetingDocumentLink"] if link["Type"] == "PostMinutes"
    ]
    path.write_text(json.dumps(data))
    assert cli.main(attachment_pages) == 1
    report = json.loads(capsys.readouterr().out)["attachments"]
    assert [(p["stage"], p["state"]) for p in report["pages"]] == [
        ("Agenda", "unlisted"), ("PostMinutes", "observed"),
    ]
    assert not report["verified"]


def test_attachment_slots_keep_reused_ids_and_show_later_omissions(archive, attachment_pages, capsys):
    folder = archive[2]
    # Same map under two different items, then only the second link survives.
    _page(folder, "Agenda", (48, 20909, "Map.pdf"), (49, 20909, "Map.pdf"))
    _page(folder, "Merged", (49, 20909, "Map.pdf"))
    _page(folder, "PostMinutes", (49, 20909, "Map.pdf"))
    assert cli.main(attachment_pages) == 1
    report = json.loads(capsys.readouterr().out)["attachments"]
    assert [(r["item"], r["missing_from"]) for r in report["positions"]] == [
        ("48", ["Merged", "PostMinutes"]), ("49", []),
    ]
    assert len(report["documents"]) == 1
    assert not report["verified"]


def test_attachment_comparison_detects_retired_agenda_links(archive, attachment_pages, capsys):
    path, _, folder = archive
    data = json.loads(path.read_bytes())
    meeting = data["d"][0]
    links = meeting["MeetingDocumentLink"]
    links.extend([_link(12878, "Agenda"), _link(12892, "Merged")])
    previous = folder / "previous.json"
    previous.write_text(json.dumps(data))
    meeting["HasAgenda"] = False
    meeting["MeetingDocumentLink"] = [link for link in links if link["Type"] not in ("Merged", "Agenda")]
    path.write_text(json.dumps(data))
    assert cli.main(attachment_pages + ["--compare", str(previous)]) == 1
    report = json.loads(capsys.readouterr().out)["attachments"]
    assert {(link["stage"], link["format"]) for link in report["lost_links"]} == {
        ("Agenda", ".pdf"), ("Agenda", "HTML"), ("Merged", ".pdf"), ("Merged", "HTML"),
    }
    assert not report["verified"]


@pytest.mark.parametrize("previous, state", [
    ((49, 20812, "Lost.pdf"), "removed"),
    ((48, 20812, "Map.pdf"), "identical"),
    ((48, 20636, "Map.pdf"), "changed"),
    ((48, 21069, "Map.pdf"), "partial"),
])
def test_compare_attachment_links_inside_unchanged_calendar_pages(
        archive, attachment_pages, capsys, previous, state):
    path, _, folder = archive
    old = folder / "previous"
    old.mkdir()
    for stage in ("Agenda", "Merged", "PostMinutes"):
        _page(old, stage, previous if stage == "Merged" else (48, 20909, "Map.pdf"))
    cli.main(attachment_pages + ["--compare", str(path), "--compare-attachments-dir", str(old)])
    report = json.loads(capsys.readouterr().out)["attachments"]
    assert report["verified"] == (state == "identical")
    assert report["lost_links"] == []
    assert previous[1] in {r["id"] for r in report["documents"]}
    change, = [r for r in report["changes"] if r["before"]]
    assert (change["stage"], change["title"], change["before"], change["after"], change["state"]) == (
        "Merged", previous[2], previous[1], None if state == "removed" else 20909, state,
    )


def test_attachment_review_flags_a_meeting_with_only_a_combined_packet(archive, attachment_pages, capsys):
    path = archive[0]
    data = json.loads(path.read_bytes())
    data["d"].append(_meeting("second", _link(20636, "MinutesWithAttachments")))
    path.write_text(json.dumps(data))
    assert cli.main(attachment_pages) == 1
    report = json.loads(capsys.readouterr().out)["attachments"]
    assert report["without_pages"] == ["second"]
    assert not report["verified"]


@pytest.mark.parametrize("second", [(48, 20812, "Map.pdf"), (48, 20909, "Other.pdf")])
def test_attachment_check_rejects_disagreement_at_one_sequence(archive, attachment_pages, capsys, second):
    _page(archive[2], "Merged", (48, 20909, "Map.pdf"), second)
    assert cli.main(attachment_pages) == 1
    report = json.loads(capsys.readouterr().out)["attachments"]
    assert report["pages"][1]["state"] == "invalid_page"
    assert not report["verified"]


@needs_poppler
def test_calendar_checks_standalone_then_packet_and_also_checks_supplementary_pdfs(archive, capsys):
    path, database, root = archive
    before = database.read_bytes()
    files = set(root.iterdir())
    assert cli.main(_command(archive)) == 1  # Second file has no meeting date in the opening.
    report = json.loads(capsys.readouterr().out)
    assert report["calendars"] == [{"file": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                                    "meetings": 2}]
    assert report["meetings"] == 2 and report["without_minutes"] == []
    assert [(r["id"], r["type"], r["state"]) for r in report["documents"]] == [
        (20812, "PostMinutes", "verified"), (20909, "AdditionalDocuments", "verified"),
        (20636, "MinutesWithAttachments", "verified"),
    ]
    assert [d.get("date_check") for d in report["documents"]] == ["match", None, "undated"]
    path.write_text(json.dumps({"d": json.loads(path.read_text())["d"][:1]}))
    assert cli.main(_command(archive)) == 0
    assert json.loads(capsys.readouterr().out)["verified"]
    assert database.read_bytes() == before
    assert set(root.iterdir()) == files


def test_nonempty_calendars_survive_invalid_and_retired_endpoint_responses(conn, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "TRCA_REPORTS_DIR", tmp_path)
    monkeypatch.setattr(config, "TRCA_ESCRIBE_YEARS", [2026, 2027])
    meeting = _meeting("first")
    meeting["HasAgenda"] = False
    original = {"d": [meeting]}

    class Calendar:
        response = original

        def post_json(self, url, json):
            return self.response if json["calendarStartDate"] == "2026-01-01" else {"d": []}

    source = Calendar()
    failures = []
    trca_board.download_reports(conn, source, failures=failures)
    assert not failures
    folder = tmp_path / "calendars"
    held = folder / "2026.json"
    assert json.loads(held.read_bytes()) == original
    assert json.loads((folder / "2027.json").read_bytes()) == {"d": []}
    for invalid in ({"message": "retired"}, {"d": None}, {"d": {}}, {"d": []}, {"d": ["moved"]},
                    {"d": [dict(meeting, MeetingDocumentLink="redirect")]}, {"d": [meeting, meeting]}):
        source.response = invalid
        failures = []
        trca_board.download_reports(conn, source, failures=failures)
        assert len(failures) == 1 and failures[0][0] == "download:trca" and "2026" in failures[0][1]
        assert json.loads(held.read_bytes()) == original
    source.response = {"d": [meeting, dict(meeting, ID="second")]}
    trca_board.download_reports(conn, source)
    assert json.loads(held.read_bytes()) == source.response
    assert any(json.loads(snapshot.read_bytes()) == original for snapshot in (folder / "2026").glob("*.json"))


@pytest.mark.parametrize("field,value,state", [
    ("text", " \n\t\f", "missing_transcript"),
    ("text", None, "missing_transcript"),
    ("sha256", "bad", "invalid_digest"),
    ("sha256", "a" * 64, "missing_file"),
    ("http_status", 403, "unavailable"),
])
def test_broken_document_evidence_fails_the_calendar(archive, capsys, field, value, state):
    _, database, _ = archive
    with db.connect(database) as conn:
        conn.execute(f"UPDATE background_pdf SET {field}=? WHERE kind='agency_board'", (value,))
    assert cli.main(_command(archive)) == 1
    assert json.loads(capsys.readouterr().out)["documents"][0]["state"] == state


@pytest.mark.parametrize("raw,state", [(b"%PDF-altered", "changed_file"), (b"<html>", "invalid_pdf")])
def test_pdf_bytes_must_match_the_original(archive, capsys, raw, state):
    _, _, root = archive
    (root / (DIGEST + ".pdf")).write_bytes(raw)
    assert cli.main(_command(archive)) == 1
    assert json.loads(capsys.readouterr().out)["documents"][0]["state"] == state


def test_empty_year_cannot_hide_behind_other_complete_calendars(archive, capsys):
    empty = archive[0].with_name("2027.json")
    empty.write_text('{"d":[]}')
    args = _command(archive)
    args.insert(2, str(empty))
    assert cli.main(args) == 1
    assert json.loads(capsys.readouterr().out)["calendars"][1]["meetings"] == 0


@pytest.mark.parametrize("change", [
    {"StartDate": "bad"}, {"MeetingName": ""}, {"MeetingName": 3}, {"ID": None},
    {"MeetingDocumentLink": [{"Format": ".pdf", "Type": "AdditionalDocuments", "Url": 42}]},
    {"MeetingDocumentLink": [{"Type": "AdditionalDocuments", "Url": "/FileStream.ashx?DocumentId=20909"}]},
    {"MeetingDocumentLink": [{"Type": "PostMinutes", "Format": ".pdf", "Url": "https://other.test/a.pdf"}]},
])
def test_invalid_meeting_does_not_report_verified(archive, capsys, change):
    m = _meeting("original", _link(20812, "PostMinutes"))
    m.update(change)
    archive[0].write_text(json.dumps({"d": [m]}))
    assert cli.main(_command(archive)) == 1
    assert "verification failed" in capsys.readouterr().err


@pytest.mark.parametrize("change", [
    {"MeetingName": ""}, {"StartDate": "2025/09/18 09:30:00"}, {"ID": None},
    {"MeetingDocumentLink": [{"Type": "PostMinutes", "Format": ".pdf", "Url": "https://other.test/a.pdf"}]},
    {"MeetingDocumentLink": [{"Type": "AdditionalDocuments", "Format": ".pdf", "Url": "/login"}]},
])
def test_bad_year_or_link_cannot_displace_a_good_calendar(conn, tmp_path, monkeypatch, change):
    monkeypatch.setattr(config, "TRCA_REPORTS_DIR", tmp_path)
    monkeypatch.setattr(config, "TRCA_ESCRIBE_YEARS", [2026])
    meeting = dict(_meeting("first"), HasAgenda=False)

    class Source:
        def post_json(self, url, json):
            return {"d": [meeting]}

    trca_board.download_reports(conn, Source())
    held = tmp_path / "calendars" / "2026.json"
    before = held.read_bytes()
    meeting.update(change)
    failures = []
    trca_board.download_reports(conn, Source(), failures=failures)
    assert len(failures) == 1 and failures[0][0] == "download:trca"
    assert held.read_bytes() == before


def test_reviewed_supplementary_minutes_distinguish_same_day_from_prior_meeting(archive, capsys, monkeypatch):
    monkeypatch.setattr(trca_calendar, "_first_page", lambda _: "Date: March 22, 2022")
    path, database, root = archive
    path = path.with_name("calendar-2022.json")
    archive = path, database, root
    with db.connect(database) as conn:
        _register(conn, 9554, "trca_minutes_attachment")
    title = "Partners in Project Green Committee Minutes March 22, 2022"
    link = dict(_link(9554, "AdditionalDocuments"), Title=title)
    meeting = dict(_meeting("b842711e-d289-4199-982a-c3b358eaf51b", link),
                   MeetingName="Partners in Project Green Executive Management Committee",
                   StartDate="2022/03/22 18:30:00")
    path.write_text(json.dumps({"d": [meeting]}))
    assert cli.main(_command(archive)) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["without_minutes"] == []
    assert report["documents"][0]["type"] == "AdditionalDocuments"
    assert report["documents"][0]["supplementary_minutes"] is True
    for variant in (dict(meeting, StartDate="2022/04/22 18:30:00"), dict(meeting, ID="other"),
                    dict(meeting, MeetingDocumentLink=[dict(link, Title=title + " (DRAFT)")])):
        path.write_text(json.dumps({"d": [variant]}))
        assert cli.main(_command(archive)) == 1
        assert len(json.loads(capsys.readouterr().out)["without_minutes"]) == 1


def test_lost_meetings_and_documents_cannot_replace_an_earlier_capture(conn, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "TRCA_REPORTS_DIR", tmp_path)
    monkeypatch.setattr(config, "TRCA_ESCRIBE_YEARS", [2026])
    monkeypatch.setattr(trca_board, "_store_pending_pdfs", lambda *a, **k: 0)
    first = dict(_meeting("first", _link(21107, "PostMinutes")), HasAgenda=False)
    last = dict(_meeting("last", _link(21126, "PostMinutes")), HasAgenda=False)

    class Source:
        current = [first, last]

        def post_json(self, url, json):
            return {"d": self.current}

    source = Source()
    trca_board.download_reports(conn, source)
    held = tmp_path / "calendars" / "2026.json"
    before = held.read_bytes()
    for reduced in ([last], [dict(first, MeetingDocumentLink=[]), last],
                    [dict(first, MeetingDocumentLink=[dict(_link(21107, "PostMinutes"), Format="HTML", Url=7)]), last]):
        source.current = reduced
        failures = []
        trca_board.download_reports(conn, source, failures=failures)
        assert held.read_bytes() == before
        assert len(failures) == 1 and "2026" in failures[0][1]


def test_compare_rejects_omitted_meeting_even_with_all_remaining_pdfs(archive, capsys):
    path, _, _ = archive
    earlier = path.with_name("earlier.json")
    earlier.write_bytes(path.read_bytes())
    current = json.loads(path.read_bytes())
    current["d"].pop()
    path.write_text(json.dumps(current))
    assert cli.main([*_command(archive), "--compare", str(earlier)]) == 1
    assert "second" in capsys.readouterr().err


def test_verifier_rejects_mixed_years_mislabeled_calendars_and_bad_unselected_links(archive, capsys):
    path, _, _ = archive
    current = json.loads(path.read_bytes())
    wrong = path.with_name("2027.json")
    wrong.write_bytes(path.read_bytes())
    assert cli.main(_command((wrong, *archive[1:]))) == 1
    assert "year" in capsys.readouterr().err
    other = path.with_name("mixed.json")
    current["d"][0]["StartDate"] = "2027/01/22 09:30:00"
    other.write_text(json.dumps(current))
    assert cli.main(_command((other, *archive[1:]))) == 1
    assert "year" in capsys.readouterr().err
    current = json.loads(path.read_bytes())
    current["d"][0]["MeetingDocumentLink"][1]["Url"] = "https://other.test/foreign.pdf"
    path.write_text(json.dumps(current))
    assert cli.main(_command(archive)) == 1
    assert "verification failed" in capsys.readouterr().err


@pytest.mark.parametrize("second", [20812, 20777])
def test_two_meetings_cannot_share_a_minutes_id_or_file(archive, capsys, second):
    path, database, _ = archive
    with db.connect(database) as conn:
        _register(conn, 20777, "trca_minutes")  # Same bytes as 20812 under a second document ID.
    first = _meeting("first", _link(20812, "PostMinutes"))
    other = dict(_meeting("other", _link(second, "MinutesWithAttachments")),
                 MeetingName=first["MeetingName"] + " - Leadership Activities")
    path.write_text(json.dumps({"d": [first, other]}))
    assert cli.main(_command(archive)) == 1
    report = json.loads(capsys.readouterr().out)
    assert not report["verified"] and report["without_minutes"] == []
    assert [d["shared_with"] for d in report["documents"]] == [["other"], ["first"]]


@needs_poppler
def test_calendar_date_must_match_the_meeting_opening_in_the_original_pdf(archive, capsys):
    path, _, _ = archive
    event = dict(_meeting("first", _link(20812, "PostMinutes")), StartDate="2026/04/14 09:30:00")
    path.write_text(json.dumps({"d": [event]}))
    assert cli.main(_command(archive)) == 1
    item, = json.loads(capsys.readouterr().out)["documents"]
    assert item["state"] == "verified"
    assert item["minutes_date"] == "2026-06-16" and item["date_check"] == "mismatch"


@needs_poppler
def test_approval_of_previous_minutes_does_not_date_the_current_minutes(archive, capsys):
    path, database, _ = archive
    with db.connect(database) as conn:
        conn.execute("UPDATE background_pdf SET text=? WHERE url LIKE '%=20636'", ("Date: January 20, 2026",))
    meeting = dict(_meeting("first", _link(20636, "PostMinutes")), StartDate="2026/01/20 09:30:00")
    path.write_text(json.dumps({"d": [meeting]}))
    assert cli.main(_command(archive)) == 1
    item, = json.loads(capsys.readouterr().out)["documents"]
    assert item["minutes_date"] is None and item["date_check"] == "undated"


@pytest.mark.parametrize("field,value", [
    ("StartDate", "2026/03/17 09:30:00"),
    ("MeetingName", "Partners in Project Green Executive Management Committee - Leadership Activities"),
])
def test_compare_flags_a_changed_meeting_label_or_day_under_the_same_id(archive, capsys, field, value):
    path, _, _ = archive
    active = _meeting("same", _link(20812, "PostMinutes"))
    earlier = path.with_name("before.json")
    path.write_text(json.dumps({"d": [active]}))
    earlier.write_text(json.dumps({"d": [{**active, field: value}]}))
    assert cli.main([*_command(archive), "--compare", str(earlier)]) == 1
    report = json.loads(capsys.readouterr().out)
    assert not report["verified"]
    change, = report["meeting_changes"]
    assert change["meeting_id"] == "same" and change["file"] == earlier.name
    assert change["before"] != change["after"]


@pytest.mark.parametrize("heading,check,printed", [
    ("A Special Meeting of the Board of Directors was held via videoconference on Friday, "
     "November 8, 2024, pursuant to March 26, 2020 Minister of Environment directions.", "match", "2024-11-08"),
    ("The meeting was held pursuant to November 8, 2024 directions.", "undated", None),
    ("Executive Committee Meeting #9/24 was held on November 8. 2024 pursuant to section c.12.",
     "match", "2024-11-08"),
    ("Board of Directors Meeting #?/2? was held on Friday, ??, 202?. APPROVAL OF MINUTES OF November 8, 2024",
     "placeholder", None),
    ("Date: November 31, 2024", "invalid", None),
    ("Current date unavailable. The previous meeting was held on November 8, 2024.", "undated", None),
    ("Date: November 8, 2024 or November 9, 2024", "ambiguous", None),
    ("Date: November 8, 2024 PRESENT 1. CALL TO ORDER Board Meeting was held on November 9, 2024.",
     "ambiguous", None),
    ("Date: November 8, 2024 PRESENT 1. CALL TO ORDER Board Meeting was held on November 8, 2024.",
     "match", "2024-11-08"),
    ("THAT the minutes of meeting #5/24, which was held on November 8, 2024, be approved.", "undated", None),
    (None, "unreadable", None),
])
def test_read_only_the_current_opening_date(archive, capsys, monkeypatch, heading, check, printed):
    monkeypatch.setattr(trca_calendar, "_first_page", lambda _: heading)
    path, _, _ = archive
    meeting = dict(_meeting("first", _link(20812, "MinutesWithAttachments")),
                   StartDate="2024/11/08 09:30:00")
    path = path.with_name("calendar-2024.json")
    path.write_text(json.dumps({"d": [meeting]}))
    assert cli.main(_command((path, *archive[1:]))) == (0 if check == "match" else 1)
    report = json.loads(capsys.readouterr().out)
    doc, = report["documents"]
    assert doc["minutes_date"] == printed and doc["date_check"] == check


@pytest.mark.parametrize("alias", [False, True])
def test_regular_packet_cannot_also_satisfy_a_same_day_hearing(archive, monkeypatch, capsys, alias):
    path, database, _ = archive
    with db.connect(database) as conn:
        if alias:
            conn.execute("INSERT INTO background_pdf (url,kind,sha256,text) "
                         "SELECT ?,kind,sha256,text FROM background_pdf WHERE url LIKE '%=20636'",
                         (BASE + "filestream.ashx?DocumentId=20777",))
    monkeypatch.setattr(trca_calendar, "_first_page", lambda _: "Date: June 16, 2026")
    first = _meeting("regular", _link(20812, "PostMinutes"), _link(20636, "MinutesWithAttachments"))
    hearing = dict(_meeting("hearing"), MeetingName="HEARING - EXECUTIVE COMMITTEE")
    earlier = path.with_name("before.json")
    earlier.write_text(json.dumps({"d": [first, hearing]}))
    hearing["MeetingDocumentLink"] = [_link(20777 if alias else 20636, "MinutesWithAttachments")]
    path.write_text(json.dumps({"d": [first, hearing]}))
    assert cli.main([*_command(archive), "--compare", str(earlier)]) == 1
    report = json.loads(capsys.readouterr().out)
    assert len(report["documents"]) == 2
    assert report["documents"][1]["shared_with"] == ["regular"]
    packet, = report["shared_packets"]
    assert packet["id"] == 20636 and packet["shared_with"] == ["hearing"]


@needs_poppler
def test_post_agenda_is_a_separate_source_for_late_attachments(archive, attachment_pages, capsys):
    path, _, folder = archive
    data = json.loads(path.read_bytes())
    meeting = data["d"][0]
    meeting["MeetingDocumentLink"].append({
        "Type": "PostAgenda", "Format": "HTML",
        "Url": "/Meeting.aspx?Id=first&Agenda=PostAgenda&lang=English",
    })
    path.write_text(json.dumps(data))
    assert cli.main(attachment_pages) == 1
    audit = json.loads(capsys.readouterr().out)["attachments"]
    post, = [p for p in audit["pages"] if p["stage"] == "PostAgenda"]
    assert post["state"] == "missing_page"
    # The supplementary page need not repeat the original agenda.
    _page(folder, "PostAgenda", (49, 12888, "Supplement.pdf"))
    assert cli.main(attachment_pages) == 1
    audit = json.loads(capsys.readouterr().out)["attachments"]
    original, extra = audit["positions"]
    assert original["missing_from"] == []
    assert extra["ids"] == {"PostAgenda": 12888} and extra["state"] == "not_indexed"
    assert extra["missing_from"] == ["Merged", "PostMinutes"]
    earlier = folder / "earlier.json"
    earlier.write_bytes(path.read_bytes())
    meeting["MeetingDocumentLink"].pop()
    path.write_text(json.dumps(data))
    assert cli.main(attachment_pages + ["--compare", str(earlier)]) == 1
    loss, = json.loads(capsys.readouterr().out)["attachments"]["lost_links"]
    assert loss["stage"] == "PostAgenda" and loss["format"] == "HTML"


@needs_poppler
@pytest.mark.parametrize("damage", ["format", "unnumbered", "missing_link", "duplicate", "blank_position"])
def test_attached_files_cannot_vanish_on_a_layout_change(archive, attachment_pages, capsys, damage):
    _, _, folder = archive
    for stage in ("Agenda", "Merged", "PostMinutes"):
        path = _page(folder, stage, (48, 20909, "Map.pdf"))
        markup = path.read_text()
        if damage in ("format", "unnumbered"):
            markup = markup.replace("Sequence", "Order").replace("Map.pdf", "Map")
            if damage == "unnumbered":
                markup = markup.replace(" AgendaItemAttachment48", "")
        elif damage == "missing_link":
            markup = markup.replace('class="Sequence">1.</span>', 'class="Missing"></span>')
            markup = markup.replace('href="filestream.ashx?DocumentId=20909"', "")
        elif damage == "duplicate":
            markup = markup.replace("</a>", '</a><a href="filestream.ashx?DocumentId=20909">Download</a>')
        else:
            markup = markup.replace('class="Sequence">1.', 'class="Sequence">  ')
        path.write_text(markup)
    assert cli.main(attachment_pages) == 1
    report = json.loads(capsys.readouterr().out)["attachments"]
    assert {page["state"] for page in report["pages"]} == {"invalid_page"}
    assert not report["verified"]


@needs_poppler
def test_empty_meeting_items_and_placeholder_panels_are_not_missing_files(archive, attachment_pages, capsys):
    _, _, folder = archive
    for stage in ("Agenda", "Merged", "PostMinutes"):
        path = _page(folder, stage)
        path.write_text(path.read_text().replace("</form>", '<div class="AgendaItemAttachment"></div></form>'))
    assert cli.main(attachment_pages) == 0
    report = json.loads(capsys.readouterr().out)["attachments"]
    assert report["positions"] == [] and report["verified"]


def test_retired_posted_page_keeps_the_only_proof_of_its_archived_file(archive, attachment_pages, capsys):
    path, _, folder = archive
    earlier = folder / "previous"
    earlier.mkdir()
    for stage in ("Agenda", "Merged", "PostMinutes"):
        _page(earlier, stage, (48, 20909, "Map.pdf"))
    _page(earlier, "PostMinutes", (48, 20909, "Map.pdf"), (49, 20812, "Removed.pdf"))
    (folder / "first-PostMinutes.html").unlink()
    assert cli.main(attachment_pages + ["--compare", str(path), "--compare-attachments-dir", str(earlier)]) == 1
    report = json.loads(capsys.readouterr().out)["attachments"]
    assert not report["changes"]  # An unobserved page is not proof of removal.
    assert {"id": 20812, "state": "verified", "sha256": DIGEST} in report["documents"]


@pytest.mark.parametrize("alias", [False, True])
def test_attachment_comparison_requires_an_independent_saved_directory(archive, attachment_pages, capsys, alias):
    path, _, folder = archive
    baseline = folder
    if alias:
        baseline = folder.parent / "earlier"
        baseline.symlink_to(folder, target_is_directory=True)
    assert cli.main(attachment_pages + ["--compare", str(path), "--compare-attachments-dir", str(baseline)]) == 1
    assert "different" in capsys.readouterr().err

"""Check eSCRIBE calendar coverage against an offline copy of the original documents."""

import hashlib
import json
from pathlib import Path

import pytest

from toronto_bids import cli, config
from toronto_bids.sources import trca_board
from toronto_bids.store import db

PDF = (Path(__file__).parent / "fixtures/agencies/trca_20812.pdf").read_bytes()
DIGEST = hashlib.sha256(PDF).hexdigest()
BASE = "https://pub-trca.escribemeetings.com/"


def _link(doc, kind):
    return {"Type": kind, "Format": ".pdf", "Url": f"/FileStream.ashx?DocumentId={doc}", "Title": kind}


def _meeting(mid, *links):
    return {"ID": mid, "MeetingName": "Executive Committee", "StartDate": "2026/09/18 09:30:00",
            "MeetingDocumentLink": list(links), "HasAgenda": True}


def _register(conn, doc, kind="agency_board"):
    conn.execute("INSERT INTO background_pdf (url,kind,sha256,text) VALUES(?,?,?,'recorded minutes')",
                 (BASE + "filestream.ashx?DocumentId=" + str(doc), kind, DIGEST))


@pytest.fixture
def archive(tmp_path):
    root = tmp_path / "archive"
    root.mkdir()
    (root / (DIGEST + ".pdf")).write_bytes(PDF)
    database = tmp_path / "release.sqlite"
    with db.connect(database) as conn:
        db.init_db(conn)
        _register(conn, 20812)
        _register(conn, 20777, "trca_minutes")
        _register(conn, 20909, "trca_minutes_attachment")
    path = tmp_path / "calendar-2026.json"
    path.write_text(json.dumps({"d": [
        _meeting("first", _link(20812, "PostMinutes"), _link(20813, "MinutesWithAttachments"),
                 _link(20909, "AdditionalDocuments"), {"Type": "AdditionalDocuments", "Format": ".mp4"}),
        _meeting("second", _link(20777, "MinutesWithAttachments")),
    ]}))
    return path, database, root


def _command(archive):
    path, database, root = archive
    return ["verify-trca-calendar", str(path), "--database", str(database), "--reports-dir", str(root)]


def test_calendar_checks_standalone_then_packet_and_also_checks_supplementary_pdfs(archive, capsys):
    path, database, root = archive
    before = database.read_bytes()
    assert cli.main(_command(archive)) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["calendars"] == [{"file": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                                    "meetings": 2}]
    assert report["meetings"] == 2 and report["without_minutes"] == []
    assert [(r["id"], r["type"], r["state"]) for r in report["documents"]] == [
        (20812, "PostMinutes", "verified"), (20909, "AdditionalDocuments", "verified"),
        (20777, "MinutesWithAttachments", "verified"),
    ]
    assert database.read_bytes() == before
    assert list(root.iterdir()) == [root / (DIGEST + ".pdf")]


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


def test_reviewed_supplementary_minutes_distinguish_same_day_from_prior_meeting(archive, capsys):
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

"""Recover posted attachments from the archived copy after a deferred download."""

from hashlib import sha256
import json

import pytest

from toronto_bids import cli, config
from toronto_bids.sources import trca_board as trca
from toronto_bids.store import db

BASE = "https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId="


def test_reviewed_attachment_manifest():
    meetings = trca.reviewed_attachments()
    assert len({m["minutes"] for m in meetings}) == len(meetings) == 14
    items = [a for m in meetings for a in m["attachment"]]
    assert len({a["id"] for a in items}) == len(items) == 33
    assert len({a["sha256"] for a in items}) == 33
    assert all(len(bytes.fromhex(r["sha256"])) == 32 for r in meetings + items)
    last = next(m for m in meetings if m["minutes"] == 21126)
    assert [a["id"] for a in last["attachment"]] == [21119, 21121, 21122]
    assert all(len(a["slot"]) == 3 and a["slot"][2].lower().endswith(".pdf") for a in items)


@pytest.fixture
def documents(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "bids.sqlite")
    root = tmp_path / "agencies/trca"
    (root / "post_minutes").mkdir(parents=True)
    links = []
    meetings = [dict(minutes=101, sha256="a" * 64, attachment=[])]
    for i in (102, 103):
        pdf = b"%PDF-1.4 Test presentation " + str(i).encode()
        digest = sha256(pdf).hexdigest()
        (root / (digest + ".pdf")).write_bytes(pdf)
        # Same filename, separate agenda item and PDF.
        meetings[0]["attachment"].append(dict(id=i, sha256=digest, slot=[str(i), "1.", "Presentation.pdf"]))
        links.append(f'<div class="AgendaItemAttachment{i}"><span class="Sequence">1.</span>'
                     f'<a href="{BASE}{i}">Presentation.pdf</a></div>')
    (root / "post_minutes/101.html").write_text("".join(links))
    monkeypatch.setattr(trca, "reviewed_attachments", lambda: meetings)
    monkeypatch.setattr(trca, "_pdftotext", lambda p: p.read_bytes().decode())
    return meetings


def queue(conn, kind="trca_minutes"):
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?,?,?)", (BASE + "101", kind, "a" * 64))
    conn.executemany("INSERT INTO background_pdf(url,kind) VALUES (?,'trca_minutes_attachment')",
                     [(BASE + str(i),) for i in (102, 103, 104)])
    conn.commit()


@pytest.mark.parametrize("kind", ["agency_board", "trca_minutes"])
def test_restores_only_listed_attachments_without_advancing_dates(conn, documents, kind):
    queue(conn, kind)
    audit = "SELECT id, url, kind, first_seen, last_seen, http_status FROM background_pdf ORDER BY id"
    before = conn.execute(audit).fetchall()
    assert trca.import_attachments(conn, config.DATA_DIR) == {"background_pdf": 2}
    assert trca.import_attachments(conn, config.DATA_DIR) == {"background_pdf": 0}
    assert conn.execute(audit).fetchall() == before
    for attachment in documents[0]["attachment"]:
        row = conn.execute("SELECT * FROM background_pdf WHERE url=?", (BASE + str(attachment["id"]),)).fetchone()
        assert row["sha256"] == attachment["sha256"]
        assert row["local_path"].endswith("/" + row["sha256"] + ".pdf")
        assert row["text"].endswith(str(attachment["id"]))
    assert not conn.execute("SELECT 1 FROM background_pdf WHERE url=? AND sha256 IS NOT NULL", (BASE + "104",)).fetchone()
    for table in ("agency_solicitation", "agency_bid", "agency_award", "extraction_cache"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()


@pytest.mark.parametrize("change", ["slot", "parent", "file", "hash", "partial", "extract"])
def test_later_conflict_leaves_both_attachments_queued(conn, documents, change, monkeypatch):
    queue(conn)
    last = documents[0]["attachment"][-1]
    if change == "slot":
        last["slot"][0] = "102"
    elif change == "parent":
        documents[0]["sha256"] = "b" * 64
    elif change == "file":
        last["sha256"] = "f" * 64
    elif change == "hash":
        # Simulate a previously corrupted file without touching the archive.
        monkeypatch.setattr("toronto_bids.sources.reviewed.hashlib.file_digest",
                            lambda stream, algorithm: sha256(b"different bytes"))
    elif change == "partial":
        conn.execute("UPDATE background_pdf SET text='Independent transcript' WHERE url=?", (BASE + "103",))
    else:
        monkeypatch.setattr(trca, "_pdftotext", lambda p: None)
    before = conn.execute("SELECT * FROM background_pdf ORDER BY id").fetchall()
    with pytest.raises((OSError, ValueError)):
        trca.import_attachments(conn, config.DATA_DIR)
    assert conn.execute("SELECT * FROM background_pdf ORDER BY id").fetchall() == before


@pytest.mark.parametrize("protected", ["sha256='newer'", "http_status=404", "http_status=410", "kind='agency_board'"])
def test_completed_and_permanent_rows_stay_unchanged(conn, documents, protected):
    queue(conn)
    conn.execute(f"UPDATE background_pdf SET {protected} WHERE url=?", (BASE + "102",))
    query = "SELECT * FROM background_pdf WHERE url=?"
    previous = conn.execute(query, (BASE + "102",)).fetchone()
    assert trca.import_attachments(conn, config.DATA_DIR) == {"background_pdf": 1}
    assert conn.execute(query, (BASE + "102",)).fetchone() == previous


def test_attachment_command_does_not_trigger_supplier_rebuild(documents, capsys, monkeypatch):
    with db.connect(config.DB_PATH) as conn:
        db.init_db(conn)
        queue(conn)
    monkeypatch.setattr("toronto_bids.linking.supplier.build_supplier_dimension",
                        lambda conn: pytest.fail("Document recovery should not rebuild supplier links"))
    for count in (2, 0):
        assert cli.main(["import-reviewed", "trca-attachments"]) == 0
        assert json.loads(capsys.readouterr().out) == {"background_pdf": count}

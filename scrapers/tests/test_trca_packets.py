"""Only published, byte-verified meeting packets can supply missing TRCA minutes."""

from hashlib import sha256
import json
from uuid import UUID

import pytest

from toronto_bids import cli, config
from toronto_bids.extraction import CORPORA
from toronto_bids.sources import trca_board as trca
from toronto_bids.store import db


BASE = "https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId="


def test_reviewed_packets_have_one_sitting_each():
    packets = trca.reviewed_packets()
    assert set(packets) == {5099, 5556, 5978, 5979, 6402, 6637, 7328, 8560, 8700}
    assert len({UUID(p["meeting"]) for p in packets.values()}) == len(packets)
    assert len({bytes.fromhex(p["sha256"]) for p in packets.values()}) == len(packets)
    assert sum(p["pages"] for p in packets.values()) == 1155
    assert packets[8700]["day"] == "2022-03-25"
    assert trca._browser_limit(6402) == 90_993_943
    assert trca._browser_limit(8700) == trca._browser_limit(1111) == 64 * 1024 * 1024


@pytest.fixture
def packets(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "bids.sqlite")
    directory = tmp_path / "agencies" / "trca"
    directory.mkdir(parents=True)
    entries = {}
    for doc in [100, 200]:
        content = b"%PDF-1.4 Meeting " + str(doc).encode()
        digest = sha256(content).hexdigest()
        (directory / (digest + ".pdf")).write_bytes(content)
        entries[doc] = dict(sha256=digest, size=len(content), pages=1)
    monkeypatch.setattr(trca, "reviewed_packets", lambda: entries)
    monkeypatch.setattr(trca, "_pdftotext", lambda path: path.read_bytes().decode() + "\f")
    return entries


def test_offline_import_recovers_a_pending_packet_and_adds_a_missing_one(packets, capsys):
    with db.connect(config.DB_PATH) as conn:
        db.init_db(conn)
        conn.execute("INSERT INTO background_pdf(id,url,kind) VALUES (14,?,'trca_minutes')", (BASE + "100",))
    for count in (2, 0):
        assert cli.main(["import-reviewed", "trca-packets"]) == 0
        assert json.loads(capsys.readouterr().out) == {"background_pdf": count}
    with db.connect(config.DB_PATH) as conn:
        rows = list(conn.execute("SELECT * FROM background_pdf ORDER BY id"))
        assert len(rows) == 2 and rows[0]["id"] == 14
        for row, doc in zip(rows, (100, 200), strict=True):
            assert row["url"] == BASE + str(doc) and row["kind"] == "trca_minutes"
            assert row["sha256"] == packets[doc]["sha256"]
            assert row["text"].strip().endswith(str(doc))
        assert not conn.execute(f"SELECT 1 FROM background_pdf WHERE {CORPORA['trca']}").fetchone()
        assert not conn.execute("SELECT 1 FROM extraction_cache").fetchone()


@pytest.mark.parametrize("change", ["file", "pages", "hash", "case", "queued", "gone", "other"])
def test_packet_conflict_leaves_all_rows_unchanged(conn, packets, change, monkeypatch):
    if change == "file":
        packets[200]["sha256"] = "a" * 64
    elif change == "pages":
        packets[200]["pages"] = 2
    elif change == "hash":
        monkeypatch.setattr("toronto_bids.sources.reviewed.hashlib.file_digest",
                            lambda stream, algorithm: sha256(b"unexpected bytes"))
    else:
        url = BASE + "200"
        conn.execute("INSERT INTO background_pdf(url,kind,text,http_status,sha256) VALUES (?,?,?,?,?)",
                     (url.lower() if change == "case" else url, "trca_minutes",
                      "earlier text" if change == "queued" else None,
                      410 if change == "gone" else None, "other" if change == "other" else None))
    before = conn.execute("SELECT * FROM background_pdf").fetchall()
    with pytest.raises((OSError, ValueError)):
        trca.import_packets(conn, config.DATA_DIR)
    assert conn.execute("SELECT * FROM background_pdf").fetchall() == before


def test_later_agenda_already_holds_the_packet(conn, packets):
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?,'agency_board',?)",
                 (BASE.lower() + "100", packets[100]["sha256"]))
    assert trca.import_packets(conn, config.DATA_DIR) == {"background_pdf": 1}
    assert dict(conn.execute("SELECT url,kind FROM background_pdf")) == {
        BASE.lower() + "100": "agency_board", BASE + "200": "trca_minutes",
    }


def test_oversized_browser_response_requires_registered_identity(tmp_path, monkeypatch):
    from pathlib import Path

    pdf = (Path(__file__).parent / "fixtures/agencies/trca_20812.pdf").read_bytes()
    monkeypatch.setattr(trca, "_MAX_PDF_BYTES", len(pdf) - 1)
    entry = {"sha256": sha256(pdf).hexdigest(), "size": len(pdf)}
    monkeypatch.setattr(trca, "reviewed_packets", lambda: {6402: entry})
    trca._validate_pdf_bytes(pdf, tmp_path, 6402)
    with pytest.raises(ValueError):
        trca._validate_pdf_bytes(pdf, tmp_path, 8700)
    entry["sha256"] = "a" * 64
    with pytest.raises(ValueError):
        trca._validate_pdf_bytes(pdf, tmp_path, 6402)

from pathlib import Path
import shutil

import pytest

from toronto_bids.export.document import build_export_document
from toronto_bids.models import Buyer, PortalListing
from toronto_bids.sources.bonfire import archive_document
from toronto_bids.store import db


@pytest.mark.skipif(shutil.which("pdfinfo") is None, reason="Poppler pdfinfo is required")
def test_archive_supporting_file_preserves_versions_and_exact_listing(tmp_path):
    conn = db.connect(':memory:')
    db.init_db(conn)
    db.upsert_row(conn, Buyer(slug='example', name='Example'), overwrite=False)
    buyer = conn.execute('SELECT id FROM buyer').fetchone()[0]
    opportunity = 'https://example.bonfirehub.ca/opportunities/12'
    other = 'https://example.bonfirehub.ca/opportunities/13'
    for url in (opportunity, other):
        db.upsert_row(conn, PortalListing(buyer, url, native_ref='25Pr02', source='bonfire'), overwrite=False)
    conn.commit()
    file = tmp_path / 'Award Notice.pdf'
    publisher = 'https://buyer.example/award.pdf'

    original = (Path(__file__).parent / 'fixtures/tiny.pdf').read_bytes()
    file.write_bytes(original)
    first = archive_document(conn, tmp_path, opportunity, publisher, 'award_notice', file)
    assert archive_document(conn, tmp_path, opportunity, publisher, 'award_notice', file) == first
    file.write_bytes(original + b'\n')
    second = archive_document(conn, tmp_path, opportunity, publisher, 'award_notice', file)
    assert first['sha256'] != second['sha256']
    assert (tmp_path / first['archive_path']).read_bytes() == original
    assert (tmp_path / second['archive_path']).read_bytes() == file.read_bytes()
    db.init_db(conn)
    db.init_db(conn)
    docs = build_export_document(conn)['buyers'][0]['bonfire_documents']
    assert len(docs) == 2
    assert {row['portal_url'] for row in docs} == {opportunity}
    assert {row['source_url'] for row in docs} == {publisher}
    assert not conn.execute('PRAGMA foreign_key_check').fetchall()

    with pytest.raises(ValueError, match='without session parameters'):
        archive_document(conn, tmp_path, opportunity, publisher + '?token=example', 'award_notice', file)
    with pytest.raises(ValueError, match='exactly one'):
        archive_document(conn, tmp_path, opportunity + '4', publisher, 'award_notice', file)
    file.write_text('<html>Sign in</html>')
    with pytest.raises(ValueError, match='invalid header'):
        archive_document(conn, tmp_path, opportunity, publisher, 'award_notice', file)
    file.write_bytes(b'%PDF-1.7 truncated')
    with pytest.raises(ValueError, match='PDF'):
        archive_document(conn, tmp_path, opportunity, publisher, 'award_notice', file)
    assert conn.execute('SELECT COUNT(*) FROM bonfire_document').fetchone()[0] == 2


def test_archive_supporting_file_detects_corrupt_held_bytes(tmp_path):
    conn = db.connect(':memory:')
    db.init_db(conn)
    db.upsert_row(conn, Buyer(slug='example', name='Example'), overwrite=False)
    buyer = conn.execute('SELECT id FROM buyer').fetchone()[0]
    opportunity = 'https://example.bonfirehub.ca/opportunities/12'
    db.upsert_row(conn, PortalListing(buyer, opportunity, source='bonfire'), overwrite=False)
    conn.commit()
    file = tmp_path / 'specification.txt'
    file.write_text('Publisher specification')
    result = archive_document(conn, tmp_path, opportunity, opportunity, 'supporting', file)
    Path(tmp_path, result['archive_path']).write_text('damaged')
    with pytest.raises(ValueError, match='hash verification'):
        archive_document(conn, tmp_path, opportunity, opportunity, 'supporting', file)


def test_archive_document_cli_reports_receipt(tmp_path, monkeypatch, capsys):
    import json

    from toronto_bids import cli, config

    database = tmp_path / 'bids.sqlite'
    conn = db.connect(database)
    db.init_db(conn)
    db.upsert_row(conn, Buyer(slug='example', name='Example'), overwrite=False)
    buyer = conn.execute('SELECT id FROM buyer').fetchone()[0]
    opportunity = 'https://example.bonfirehub.ca/opportunities/12'
    db.upsert_row(conn, PortalListing(buyer, opportunity, source='bonfire'), overwrite=False)
    conn.commit()
    conn.close()
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    monkeypatch.setattr(config, 'DB_PATH', database)
    file = tmp_path / 'original.txt'
    file.write_text('Document from publisher')
    assert cli.main(['archive-bonfire-document', '--opportunity', opportunity,
                     '--source-url', opportunity, '--kind', 'supporting', '--file', str(file)]) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert (tmp_path / receipt['archive_path']).read_text() == file.read_text()

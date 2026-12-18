import hashlib
from pathlib import Path

import pytest

from toronto_bids.sources import city_documents


def test_review_sources_use_the_import_paths():
    files = city_documents.receipts()
    assert all(not path.is_absolute() and ".." not in path.parts for path in files)
    assert all(url.startswith("https://") and len(digest) == 64 for url, digest in files.values())
    folders = {path.parent for path in files}
    assert {str(folder) for folder in folders} == {
        "documents/city_bulk", "agencies/ttc_history/documents", "documents/archived_calls",
        "documents/council", "documents/committee_award",
    }
    assert len([p for p in files if p.suffix == ".html"]) == 6


@pytest.fixture
def evidence(monkeypatch, tmp_path):
    relative = Path("documents/archived_calls/notice.html")
    evidence = b"original notice"
    url = "https://web.archive.org/example"
    monkeypatch.setattr(city_documents, "receipts", lambda: {relative: (url, hashlib.sha256(evidence).hexdigest())})
    monkeypatch.setattr(city_documents.time, "sleep", lambda _: None)
    return tmp_path / relative, url, evidence


def test_missing_review_defaults_to_offline(tmp_path, evidence):
    path, _, _ = evidence
    with pytest.raises(FileNotFoundError):
        city_documents.stage(tmp_path)
    assert not path.exists()


def test_replays_only_the_missing_file_and_never_overwrites_it(tmp_path, evidence):
    path, url, body = evidence
    requests = []
    fetch = lambda source: requests.append(source) or body
    assert city_documents.stage(tmp_path, fetch) == 1
    assert path.read_bytes() == body
    assert city_documents.stage(tmp_path, fetch) == 0
    assert city_documents.stage(tmp_path) == 0
    path.write_bytes(b"other")
    with pytest.raises(ValueError):
        city_documents.stage(tmp_path, fetch)
    assert path.read_bytes() == b"other"
    assert requests == [url]


def test_changed_response_leaves_no_file(tmp_path, evidence):
    path, _, _ = evidence
    with pytest.raises(ValueError):
        city_documents.stage(tmp_path, lambda _: b"capture page")
    assert not path.exists()

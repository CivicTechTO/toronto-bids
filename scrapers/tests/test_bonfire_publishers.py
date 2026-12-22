"""Replay reviewed issuer files independently of the signed-in portal capture."""

import hashlib
import json
from pathlib import Path

import pytest

from toronto_bids import cli, config
from toronto_bids.buyers import seed_buyers
from toronto_bids.export.document import build_export_document
from toronto_bids.models import PortalListing
from toronto_bids.store import db


@pytest.fixture
def archive(tmp_path, monkeypatch):
    from toronto_bids.sources import bonfire_publishers

    database = tmp_path / "bids.sqlite"
    monkeypatch.setattr(config, "DB_PATH", database)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    tiny = (Path(__file__).parent / "fixtures/tiny.pdf").read_bytes()
    paths = []
    with db.connect(database) as conn:
        db.init_db(conn)
        buyers = seed_buyers(conn)
        for index, entry in enumerate(bonfire_publishers.FILES):
            db.upsert_row(conn, PortalListing(buyers[entry["buyer"]], entry["opportunity"],
                                             native_ref=entry["reference"], source="bonfire"), overwrite=False)
            content = tiny + b"\n" * index
            digest = hashlib.sha256(content).hexdigest()
            monkeypatch.setitem(entry, "sha256", digest)
            file = tmp_path / "agencies/bonfire/publisher" / digest / entry["source_url"].rsplit("/", 1)[1]
            file.parent.mkdir(parents=True)
            file.write_bytes(content)
            paths.append(file)
    return paths


def _profiles():
    with db.connect(config.DB_PATH) as conn:
        return {b["slug"]: b for b in build_export_document(conn)["buyers"] if b["bonfire_documents"]}


def test_replay_retains_both_government_relations_versions_without_inventing_awards(archive, capsys):
    args = ["import-reviewed", "bonfire-files"]
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out) == {"bonfire_document": 23}
    profiles = _profiles()
    assert {k: len(p["bonfire_documents"]) for k, p in profiles.items()} == {
        "the-atmospheric-fund": 20, "toronto-community-housing": 1,
        "toronto-public-library": 1, "exhibition-place": 1,
    }
    items = profiles["the-atmospheric-fund"]["bonfire_documents"]
    versions = [d for d in items if d["portal_url"] == "https://taf.bonfirehub.ca/opportunities/94259"]
    assert len(versions) == 2 and len({d["sha256"] for d in versions}) == 2
    assert len({d["portal_url"] for d in items}) == 13
    assert sum(d["kind"] == "addendum" for d in items) == 5
    assert all(not b["awards"] and not b["bids"] for b in profiles.values())
    assert not list(config.DATA_DIR.glob("agencies/bonfire/*/details/*.json"))
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out) == {"bonfire_document": 0}
    assert _profiles() == profiles


def test_a_damaged_registration_cannot_pass_replay_and_an_earlier_insert_rolls_back(archive, capsys):
    args = ["import-reviewed", "bonfire-files"]
    assert cli.main(args) == 0
    with db.connect(config.DB_PATH) as conn:
        conn.execute("DELETE FROM bonfire_document WHERE id=1")
        conn.execute("UPDATE bonfire_document SET archive_path='other.bin' WHERE id=23")
    before = _profiles()
    capsys.readouterr()
    assert cli.main(args) == 1
    assert "Conflicting" in capsys.readouterr().err
    assert _profiles() == before

import hashlib
import json

import pytest

from toronto_bids import cli, config
from toronto_bids.sources import bids_tenders as bt
from toronto_bids.store import db


@pytest.fixture
def records():
    return [
        dict(Id=f"00000000-0000-4000-8000-{n:012}", Title="10001234 - Road works",
             Status="Closed", buyer_slug="trca", status_filter="All")
        for n in (1, 2)
    ]


def snapshot(root, records, monkeypatch):
    checksums = []
    monkeypatch.setattr(config, "PORTAL_RECORDINGS_DIR", root)
    bt.record_listings(records, root, checksums=checksums)
    return bt._snapshot("trca", checksums)


def test_snapshot_checks_all_distinct_ids_on_a_read_only_copy(records, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(bt.httpx, "Client", lambda **kwargs: pytest.fail("unexpected HTTP"))
    monkeypatch.setattr(cli, "_open_db", lambda: pytest.fail("unexpected writable DB"))
    path = snapshot(tmp_path, records, monkeypatch)
    args = ["verify-bids-tenders", str(path)]
    assert cli.main(args) == 0
    checked = json.loads(capsys.readouterr().out)
    assert (checked["buyer"], checked["listings"], checked["references"]) == ("trca", 2, 1)
    assert checked["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    database = tmp_path / "saved.sqlite"
    args.extend(["--database", str(database)])
    assert cli.main(args) == 1
    assert not database.exists()
    with db.connect(database) as conn:
        db.init_db(conn)
        ids = bt.seed_buyers(conn)
        older = dict(records[0], Id="00000000-0000-4000-8000-000000000003")
        bt.store_listings(conn, [*records, older], ids)
    before = database.read_bytes()
    assert cli.main(args) == 0
    assert database.read_bytes() == before
    with db.connect(database) as conn:
        conn.execute("UPDATE portal_listing SET title='Later title'")
    assert cli.main(args) == 1
    assert "differ" in capsys.readouterr().err.lower()


@pytest.mark.parametrize("error", ["buyer", "repeated", "filter", "empty", "invalid_id", "no_title"])
def test_rehashed_invalid_content_cannot_verify(records, tmp_path, monkeypatch, error):
    if error == "buyer":
        records[1]["buyer_slug"] = "toronto-zoo"
    if error == "repeated":
        records[1]["Id"] = records[0]["Id"].upper()
    if error == "filter":
        records[1]["status_filter"] = "Open"
    if error == "empty":
        records.clear()
    if error == "invalid_id":
        records[0]["Id"] = "unrecognized"
    if error == "no_title":
        records[0]["Title"] = "  "
    with pytest.raises(ValueError):
        bt.verify_snapshot(snapshot(tmp_path, records, monkeypatch))


@pytest.mark.parametrize("error", ["count", "digest", "bytes", "missing", "manifest", "entry"])
def test_file_or_manifest_change_fails_before_success(records, tmp_path, monkeypatch, error):
    path = snapshot(tmp_path, records, monkeypatch)
    if error == "count":
        path = path.rename(path.with_name(path.name.replace("-2-", "-1-")))
    if error == "digest":
        path = path.rename(path.with_name(path.stem[:-4] + "zzzz.sha256"))
    if error == "bytes":
        next(tmp_path.glob("*.json")).write_bytes(b"other")
    if error == "missing":
        next(tmp_path.glob("*.json")).rename(tmp_path / "unlisted")
    if error == "manifest":
        path.write_text(path.read_text().upper())
    if error == "entry":
        data = path.read_bytes().replace(b"  trca-", b"  ../trca-")
        path = path.with_name(path.stem[:-64] + hashlib.sha256(data).hexdigest() + ".sha256")
        path.write_bytes(data)
    with pytest.raises((ValueError, FileNotFoundError)):
        bt.verify_snapshot(path)


def baseline(root, rows, monkeypatch, slug="trca"):
    path = snapshot(root, [dict(r, buyer_slug=slug) for r in rows], monkeypatch)
    _, count, digest = path.stem.rsplit("-", 2)
    return path.rename(path.with_name(f"{slug}-20010101T000000Z-{count}-{digest}.sha256"))


def test_compare_snapshots_keeps_distinct_listings_with_a_shared_reference(records, monkeypatch, tmp_path, capsys):
    old = baseline(tmp_path, records, monkeypatch)
    changed = dict(records[0], Status="Awarded", DateClosing="2027-01-26")
    new = dict(records[1], Id="00000000-0000-4000-8000-000000000003")
    current = snapshot(tmp_path, [new, changed], monkeypatch)
    database = tmp_path / "later.sqlite"
    with db.connect(database) as conn:
        db.init_db(conn)
        bt.store_listings(conn, [new, changed], bt.seed_buyers(conn))
    args = ["verify-bids-tenders", str(current), "--compare", str(old), "--database", str(database)]
    assert cli.main(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["listings"] == report["baseline"]["listings"] == 2
    assert report["references"] == report["baseline"]["references"] == 1
    assert report["baseline"]["sha256"] == hashlib.sha256(old.read_bytes()).hexdigest()
    assert report["added"] == [bt.parse_listing(new, 0).portal_url]
    assert report["removed"] == [bt.parse_listing(records[1], 0).portal_url]
    assert report["changed"] == {bt.parse_listing(changed, 0).portal_url: {
        "status": {"before": "Closed", "after": "Awarded"},
        "closing_date": {"before": None, "after": "2027-01-26"},
    }}
    (tmp_path / old.read_text().splitlines()[0].split()[1]).write_bytes(b"tampered")
    assert cli.main(args) == 1
    captured = capsys.readouterr()
    assert not captured.out and "digest" in captured.err


def test_compare_snapshots_requires_same_buyer_and_an_earlier_capture(records, monkeypatch, tmp_path):
    zoo = baseline(tmp_path, records, monkeypatch, "toronto-zoo")
    early = baseline(tmp_path, records, monkeypatch)
    late = snapshot(tmp_path, list(reversed(records)), monkeypatch)
    with pytest.raises(ValueError, match="buyer"):
        bt.verify_snapshot(late, compare=zoo)
    for path in (late, early):
        with pytest.raises(ValueError, match="earlier"):
            bt.verify_snapshot(early, compare=path)
    report = bt.verify_snapshot(late, compare=early)
    assert not any(report[key] for key in ("added", "removed", "changed"))

"""Run the independent minute books as one collection or by publication year."""

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.sources import trca_review as review


@pytest.fixture
def verified(conn, monkeypatch):
    seed_buyers(conn)
    checked = []
    monkeypatch.setattr(review, "verify_pdf", lambda path, digest: checked.append((path.name, digest)))
    return checked


def test_full_run_reuses_shared_books_and_existing_year(conn, tmp_path, verified):
    slug, load = _reviewed_collections()["trca-1983-2012"]
    assert slug == "trca"
    partial = review.import_year(conn, tmp_path, year=2011)
    verified.clear()
    counts = load(conn, tmp_path)
    totals = {"agency_solicitation": 1224, "agency_bid": 8301, "agency_award": 1340}
    assert counts == {table: n - partial[table] for table, n in totals.items()}
    assert len(verified) == len(set(verified)) == 100
    assert all(name == f"{digest}.pdf" for name, digest in verified)
    assert conn.execute("SELECT count(*) FROM background_pdf WHERE kind='trca_history'").fetchone()[0] == 100
    before = conn.total_changes
    assert load(conn, tmp_path) == dict.fromkeys(totals, 0)
    assert review.import_year(conn, tmp_path, year=1986) == dict.fromkeys(totals, 0)
    assert conn.total_changes == before


@pytest.mark.parametrize("problem", ["shared digest", "repeated call", "missing file"])
def test_corrupt_collection_never_writes_an_earlier_year(conn, tmp_path, verified, monkeypatch, problem):
    read = review._minute_books

    def changed(name):
        data = read(name)
        if name == "trca_history_2012.toml":
            if problem == "shared digest":
                data["documents"]["1026036"]["sha256"] = "0" * 64
            elif problem == "repeated call":
                key = next(iter(data["items"]))
                data["items"]["RSD11-13"] = data["items"].pop(key)
            else:
                raise FileNotFoundError(name)
        return data

    monkeypatch.setattr(review, "_minute_books", changed)
    before = conn.total_changes
    with pytest.raises((ValueError, FileNotFoundError)):
        _reviewed_collections()["trca-1983-2012"][1](conn, tmp_path)
    assert conn.total_changes == before

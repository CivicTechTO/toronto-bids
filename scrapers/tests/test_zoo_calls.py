"""Independent Zoo calls must survive Board replay without a second decision."""

import hashlib
import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.models import AgencyBid, AgencySolicitation
from toronto_bids.sources import zoo_calls, zoo_review
from toronto_bids.store import db


def rows(conn, sql):
    return [tuple(row) for row in conn.execute(sql)]


@pytest.fixture
def archive(conn, tmp_path, monkeypatch):
    seed_buyers(conn)
    folder = tmp_path / "agencies/zoo"
    folder.mkdir(parents=True)
    for name, (url, _) in zoo_calls.FILES.items():
        content = ("Public notice " + name).encode()
        digest = hashlib.sha256(content).hexdigest()
        monkeypatch.setitem(zoo_calls.FILES, name, (url, digest))
        (folder / (digest + (".html" if name.startswith("list-") else ".pdf"))).write_bytes(content)
    for key in ("2016/93485", "2022/199184", "2015/83331", "2016/90659"):
        content = ("Zoo Board " + key).encode()
        digest = hashlib.sha256(content).hexdigest()
        document = zoo_review._DOCUMENTS[key]
        url = zoo_review._url(key)
        monkeypatch.setitem(document, "sha256", digest)
        monkeypatch.setitem(zoo_review._KEYS, (url, digest), key)
        monkeypatch.delitem(zoo_review._KEYS, next(pair for pair in zoo_review._KEYS if pair[0] == url))
        (folder / (digest + ".pdf")).write_bytes(content)
        conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?,'agency_board',?)", (url, digest))
    conn.commit()
    return tmp_path


def ids(conn):
    return rows(conn, """SELECT a.id,s.id,a.first_seen,s.first_seen,a.supplier_name_raw
                          FROM agency_award a JOIN agency_solicitation s USING (buyer_id,native_ref)
                          WHERE a.source='zoo_board' ORDER BY a.supplier_name_raw""")


@pytest.mark.parametrize("board_first", [True, False])
def test_import_identifies_two_existing_selections_and_one_audit(conn, archive, board_first):
    if board_first:
        backfill_from_extraction(conn, "zoo")
        before = ids(conn)
        assert [v[-1] for v in before] == ["Boyden Ltd.", "Brizicam"]
    result = zoo_calls.import_history(conn, archive)
    assert result == {"agency_solicitation": 9 if board_first else 11, "agency_award": 1 if board_first else 3,
                      "updated_references": 2 if board_first else 0}
    if board_first:
        assert ids(conn) == before
    initial = ids(conn)
    assert len(initial) == 2
    assert rows(conn, """SELECT a.native_ref,s.closing_date,a.supplier_name_raw,a.report_url
                         FROM agency_award a JOIN agency_solicitation s USING (buyer_id,native_ref)
                         WHERE s.status='awarded' AND a.award_date IS NULL AND a.award_amount IS NULL
                         ORDER BY a.supplier_name_raw""") == [
        ("RFP 63 (2014-12)", "2014-12-19", "Boyden Ltd.", zoo_review._url("2016/93485")),
        ("RFP 04 (2021-02)", "2021-02-18", "Brizicam", zoo_review._url("2022/199184")),
        ("RFP 01 (2015-03)", "2015-04-24", "CCI Group", zoo_review._url("2015/83331")),
    ]
    for key in ("2016/93485", "2022/199184"):
        doc = zoo_review._DOCUMENTS[key]
        db.mark_extracted(conn, doc["sha256"], EXTRACTOR_VERSION,
                          json.dumps({"contracts": [{"awards": [{"supplier_name": doc["prior_supplier"]}]}]}))
    conn.commit()
    backfill_from_extraction(conn, "zoo")
    assert ids(conn) == initial
    assert not any(zoo_calls.import_history(conn, archive).values())
    assert rows(conn, "SELECT count(*) FROM agency_solicitation") == [(11,)]
    assert rows(conn, "SELECT count(*) FROM agency_award") == [(3,)]
    assert not rows(conn, "SELECT * FROM agency_bid")
    assert rows(conn, "SELECT count(*) FROM extraction_cache") == [(2,)]
    assert rows(conn, "SELECT count(*) FROM background_pdf WHERE kind='zoo_calls'") == [(27,)]


def test_no_anonymous_suppliers_or_outcomes_for_separate_competitions(conn, archive):
    zoo_calls.import_history(conn, archive)
    assert rows(conn, """SELECT native_ref,closing_date,status FROM agency_solicitation
                         WHERE source='zoo_calls' AND status IS NOT 'awarded' ORDER BY closing_date""") == [
        ("RFP 16 (2016-11)", "2016-11-30", None),
        ("RFP 12 (2017-07)", "2017-09-01", None),
        ("RFP 12 (2018-03)", "2018-05-04", None),
        ("RFQ 04 (2018-01)", "2018-05-11", "cancelled"),
        ("RFP 12 (2018-03) REV", "2018-07-19", None),
        ("RFPQ 01 (2018-07)", "2018-08-01", None),
        ("RFP 10 (2018-09)", "2018-10-05", None),
        ("RFP 28 (2018-09)", "2018-11-16", None),
    ]


@pytest.mark.parametrize("case", [
    "missing", "digest", "different_report", "failed_report", "linked", "price", "bid", "duplicate", "old_alias",
])
def test_invalid_archive_or_unknown_rows_stop_before_writes(conn, archive, case):
    backfill_from_extraction(conn, "zoo")
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-zoo'").fetchone()[0]
    if case == "missing":
        (archive / "agencies/zoo" / (zoo_calls.FILES["livecam"][1] + ".pdf")).unlink()
    if case == "digest":
        (archive / "agencies/zoo" / (zoo_calls.FILES["list-2018"][1] + ".html")).write_bytes(b"changed")
    if case == "different_report":
        conn.execute("UPDATE background_pdf SET sha256='changed' WHERE url LIKE '%83331.pdf'")
    if case == "failed_report":
        conn.execute("UPDATE background_pdf SET http_status=404 WHERE url LIKE '%199184.pdf'")
    if case == "linked":
        conn.execute("UPDATE agency_solicitation SET portal_url='another tender'")
    if case == "price":
        conn.execute("UPDATE agency_award SET award_amount='$8'")
    if case == "bid":
        db.upsert_row(conn, AgencyBid(buyer, zoo_review._url("2016/93485"), "Other", source="zoo_board"),
                      overwrite=False)
    if case == "duplicate":
        db.upsert_row(conn, AgencySolicitation(buyer, "RFP # 01 (2015-03)", source="other"), overwrite=False)
    if case == "old_alias":
        db.upsert_row(conn, AgencySolicitation(buyer, "RFP 63 (2014-12)", source="other"), overwrite=False)
    conn.commit()
    before = conn.total_changes
    with pytest.raises((FileNotFoundError, ValueError)):
        zoo_calls.import_history(conn, archive)
    assert conn.total_changes == before


def test_missing_earlier_invitation_cannot_recreate_a_board_url_alias(conn, archive):
    zoo_calls.import_history(conn, archive)
    conn.execute("DELETE FROM background_pdf WHERE url=?", (zoo_calls.FILES["foundation"][0],))
    conn.commit()
    before = ids(conn)
    with pytest.raises(ValueError, match="Incomplete Zoo call evidence"):
        backfill_from_extraction(conn, "zoo")
    assert ids(conn) == before


def test_registered_archive_source_must_still_match(conn, archive):
    zoo_calls.import_history(conn, archive)
    conn.execute("UPDATE background_pdf SET http_status=503 WHERE url=?", (zoo_calls.FILES["list-2021"][0],))
    conn.commit()
    before = conn.total_changes
    with pytest.raises(ValueError, match="Conflicting Zoo evidence"):
        zoo_calls.import_history(conn, archive)
    assert conn.total_changes == before


def test_packaged_publisher_receipts_are_distinct_and_complete():
    assert {key for call in zoo_calls.CALLS.values() for key in call["evidence"]} == set(zoo_calls.FILES)
    assert len({value[1] for value in zoo_calls.FILES.values()}) == 27
    assert len({value[0] for value in zoo_calls.FILES.values()}) == 27
    for url, digest in zoo_calls.FILES.values():
        assert url.startswith("https://web.archive.org/web/")
        assert len(bytes.fromhex(digest)) == 32
    for call in zoo_calls.CALLS.values():
        assert call["evidence"][0].startswith("list-")
        assert len(call["evidence"]) >= 2
        if key := call.get("report"):
            evidence = zoo_review._DOCUMENTS[key]
            if "prior_supplier" in evidence:
                assert call["title"] == evidence["title"]

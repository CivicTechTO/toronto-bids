"""Approved Library Board competitions before and after normal model extraction."""

import hashlib
import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.models import AgencyAward
from toronto_bids.sources import tpl_history as history
from toronto_bids.store import db

BASE = "https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/"


@pytest.fixture
def archive(conn, tmp_path, monkeypatch):
    seed_buyers(conn)
    directory = tmp_path / "agencies/tpl"
    directory.mkdir(parents=True)
    for url, _, kind in history.documents():
        body = b"%PDF-1.4 " + url.encode()
        digest = hashlib.sha256(body).hexdigest()
        (directory / (digest + ".pdf")).write_bytes(body)
        if kind == "agency_board":
            monkeypatch.setitem(history._REPORTS[url], "sha256", digest)
        else:
            monkeypatch.setitem(history._DATA["minutes"], url.removeprefix(BASE), digest)
    monkeypatch.setattr(history, "_pdftotext", lambda path: "Staff report or minutes")
    return tmp_path


def rows(conn, query):
    return list(map(tuple, conn.execute(query)))


def test_direct_import_keeps_existing_facts_and_distinguishes_tenders_from_approved_totals(conn, archive):
    buyer = seed_buyers(conn)["toronto-public-library"]
    conn.execute("INSERT INTO agency_bid(buyer_id,native_ref,bidder_name_raw,source) "
                 "VALUES (?, 'Other', 'Existing', 'tpl_board')", (buyer,))
    conn.execute("INSERT INTO background_pdf(url,kind) VALUES (?, 'agency_board')", (BASE + "10-70.pdf",))
    assert history.import_history(conn, archive) == {
        "agency_solicitation": 10, "agency_bid": 11, "agency_award": 11,
    }
    assert not any(history.import_history(conn, archive).values())
    assert rows(conn, "SELECT kind,count(sha256),count(text) FROM background_pdf GROUP BY kind ORDER BY kind") == [
        ("agency_board", 7, 7), ("tpl_minutes", 6, 6),
    ]
    assert not rows(conn, "SELECT * FROM extraction_cache")
    assert rows(conn, "SELECT bidder_name_raw FROM agency_bid WHERE native_ref='Other'") == [("Existing",)]
    assert rows(conn, """
        SELECT bidder_name_raw,bid_price,hst_basis,award_amount,award_date
        FROM agency_bid b JOIN agency_award a USING (buyer_id,native_ref)
        WHERE b.bid_price IS NOT NULL ORDER BY award_date
    """) == [
        ("TRP Construction General Contractors", "$1,156,000", "excluding", "$1,271,600", "2014-10-20"),
        ("Cantech Elevators Inc.", "$665,000", "excluding", "$731,500", "2015-01-19"),
        ("Maxim Group General Contracting Ltd.", "$442,442", "excluding", "$492,442.00", "2015-04-20"),
    ]
    assert rows(conn, """
        SELECT bidder_name_raw,b.lot,result_stage,bid_price,b.status,award_amount
        FROM agency_bid b LEFT JOIN agency_award a
          ON b.buyer_id=a.buyer_id AND b.native_ref=a.native_ref AND b.lot=a.lot
             AND bidder_name_raw=supplier_name_raw
        WHERE b.native_ref='TPL 020-2014' ORDER BY bidder_name_raw,b.lot
    """) == [
        ("RFID Canada", "Audio-visual tags", "RFP evaluation, audiovisual tags", None, "not_stated", "$376,200"),
        ("RFID Canada", "Print tags", "RFP submission", None, "not_stated", None),
        ("SirsiDynix/Bibliotecha", "Audio-visual tags", "RFP submission", None, "not_stated", None),
        ("SirsiDynix/Bibliotecha", "Print tags", "RFP evaluation, print tags", None, "not_stated", "$642,600"),
    ]


@pytest.mark.parametrize("backfill_first", [True, False])
def test_previous_rfid_rows_gain_lots_only_after_all_existing_claims_match(conn, archive, backfill_first):
    history.import_history(conn, archive)
    call = "native_ref='TPL 020-2014'"
    conn.execute(f"DELETE FROM agency_bid WHERE {call} AND result_stage='RFP submission'")
    conn.execute(f"UPDATE agency_bid SET lot=NULL WHERE {call}")
    conn.execute(f"UPDATE agency_award SET lot=NULL WHERE {call}")
    prior = rows(conn, f"SELECT id FROM agency_bid WHERE {call} ORDER BY id")
    decisions = rows(conn, f"SELECT id FROM agency_award WHERE {call} ORDER BY id")
    conn.execute(f"UPDATE agency_award SET award_amount='$1' WHERE {call} AND supplier_name_raw='RFID Canada'")
    with pytest.raises(ValueError, match="Conflicting reviewed reference"):
        history.import_history(conn, archive)
    assert rows(conn, f"SELECT lot FROM agency_bid WHERE {call}") == [(None,), (None,)]
    conn.execute(f"UPDATE agency_award SET award_amount='$376,200' WHERE {call} AND supplier_name_raw='RFID Canada'")
    if backfill_first:
        # No extraction cache exists for this verified pair. The ordinary sweep
        # protects the old observations, so the historical review must reconcile them.
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, f"SELECT count(*) FROM agency_bid WHERE {call}") == [(4,)]
        assert rows(conn, f"SELECT count(*) FROM agency_award WHERE {call}") == [(2,)]
    assert history.import_history(conn, archive) == {
        "agency_solicitation": 0, "agency_bid": 0 if backfill_first else 2, "agency_award": 0,
    }
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert history.import_history(conn, archive) == {
            "agency_solicitation": 0, "agency_bid": 0, "agency_award": 0,
        }
        assert rows(conn, f"SELECT id FROM agency_bid WHERE {call} AND result_stage LIKE 'RFP evaluation%' "
                    "AND lot IS NOT NULL ORDER BY id") == prior
        assert rows(conn, f"SELECT id FROM agency_award WHERE {call} AND lot IS NOT NULL ORDER BY id") == decisions
        assert rows(conn, f"SELECT lot,COUNT(*) FROM agency_bid WHERE {call} GROUP BY lot ORDER BY lot") == [
            ("Audio-visual tags", 2), ("Print tags", 2),
        ]


def test_pending_rfid_review_never_retires_an_unrecognized_observation(conn, archive):
    history.import_history(conn, archive)
    conn.execute("UPDATE agency_bid SET lot=NULL,result_stage='Another submission' "
                 "WHERE native_ref='TPL 020-2014' AND result_stage='RFP evaluation, print tags'")
    conn.execute("UPDATE agency_award SET lot=NULL,award_date='2014-05-01' "
                 "WHERE native_ref='TPL 020-2014' AND lot='Print tags'")
    backfill_from_extraction(conn, "tpl")
    assert rows(conn, "SELECT result_stage FROM agency_bid WHERE native_ref='TPL 020-2014' AND lot IS NULL") == [
        ("Another submission",),
    ]
    assert rows(conn, "SELECT award_date FROM agency_award WHERE native_ref='TPL 020-2014' AND lot IS NULL") == [
        ("2014-05-01",),
    ]
    with pytest.raises(ValueError, match="Conflicting reviewed reference"):
        history.import_history(conn, archive)


def test_normal_replay_uses_each_review_once_and_preserves_the_original_response(conn, archive):
    history.import_history(conn, archive)
    query = """SELECT b.id,b.native_ref,bidder_name_raw,bid_price,b.report_url,a.id,award_amount,award_date,a.report_url
               FROM agency_bid b JOIN agency_award a USING (buyer_id,native_ref)
               WHERE bidder_name_raw=supplier_name_raw AND b.lot IS a.lot ORDER BY b.id"""
    before = rows(conn, query)
    assert len(before) == 8
    assert len(list(history.supplemental_rows(conn))) == 7
    backfill_from_extraction(conn, "tpl")
    assert rows(conn, query) == before
    report = history._REPORTS[BASE + "11-65.pdf"]
    raw = json.dumps({"contracts": [{"awards": [{"supplier_name": "Maxim", "amount_raw": "$442,442"}]}]})
    db.mark_extracted(conn, report["sha256"], EXTRACTOR_VERSION, raw)
    assert len(list(history.supplemental_rows(conn))) == 6
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, query) == before
        assert rows(conn, "SELECT count(*) FROM agency_award") == [(11,)]
        assert rows(conn, "SELECT count(*) FROM agency_solicitation") == [(10,)]
        assert rows(conn, "SELECT result_json FROM extraction_cache") == [(raw,)]


@pytest.mark.parametrize("file", ["11-65.pdf", "04-Minutes-April-20.pdf"])
def test_import_checks_both_files_before_writing(conn, archive, file):
    digest = next(sha for url, sha, _ in history.documents() if url == BASE + file)
    (archive / "agencies/tpl" / (digest + ".pdf")).write_bytes(b"changed")
    with pytest.raises(ValueError, match="hash mismatch"):
        history.import_history(conn, archive)
    assert not rows(conn, "SELECT * FROM background_pdf")
    assert not rows(conn, "SELECT * FROM agency_award")


@pytest.mark.parametrize("file", ["11-65.pdf", "04-Minutes-April-20.pdf"])
@pytest.mark.parametrize("change", ["url='https://other'", "sha256='other'", "http_status=410", "kind='unrelated'"])
def test_incomplete_or_changed_evidence_cannot_override_a_cached_result(conn, archive, file, change):
    history.import_history(conn, archive)
    row = next(r for r in history.supplemental_rows(conn) if r["url"] == BASE + "11-65.pdf")
    conn.execute(f"UPDATE background_pdf SET {change} WHERE url=?", (BASE + file,))
    assert len(list(history.supplemental_rows(conn))) == 6
    prior = [{"title": "Unreviewed"}]
    assert history.review_contracts(conn, row, prior) is prior


def test_unfinished_cache_entry_is_never_replaced_with_a_supplement(conn, archive):
    history.import_history(conn, archive)
    row = next(history.supplemental_rows(conn))
    db.mark_extracted(conn, row["sha256"], EXTRACTOR_VERSION, None)
    assert row["url"] not in {r["url"] for r in history.supplemental_rows(conn)}
    with pytest.raises(ValueError, match="Invalid cached extraction"):
        backfill_from_extraction(conn, "tpl")
    assert rows(conn, "SELECT result_json FROM extraction_cache") == [(None,)]


def test_minutes_missing_after_import_retain_supported_bids_and_allow_reimport(conn, archive):
    history.import_history(conn, archive)
    conn.execute("DELETE FROM background_pdf WHERE kind='tpl_minutes'")
    backfill_from_extraction(conn, "tpl")
    assert rows(conn, "SELECT count(*) FROM agency_bid") == [(11,)]
    # Page 2 of each staff report independently confirms the earlier RFQ selection.
    assert rows(conn, """SELECT supplier_name_raw,award_date,award_amount FROM agency_award
                         ORDER BY supplier_name_raw""") == [
        ("Ayling Consulting Services Inc.", "2014-07-31", None),
        ("Read Jones Christoffersen Consulting Engineers", None, None),
        ("Ward 99 Architects", None, None),
    ]
    assert rows(conn, "SELECT count(*) FROM agency_solicitation WHERE status='awarded'") == [(3,)]
    assert not rows(conn, "SELECT * FROM agency_solicitation WHERE status='awarded' AND native_ref NOT LIKE '%#2'")
    assert history.import_history(conn, archive) == {
        "agency_solicitation": 0, "agency_bid": 0, "agency_award": 8,
    }
    assert rows(conn, "SELECT count(*) FROM agency_solicitation WHERE status='awarded'") == [(10,)]


def test_staff_loss_only_retires_matching_reviewed_facts(conn, archive):
    history.import_history(conn, archive)
    conn.execute("DELETE FROM background_pdf WHERE kind='agency_board'")
    conn.execute("UPDATE agency_bid SET result_stage='Separate submission' WHERE native_ref='TPL 020-2015'")
    conn.execute("UPDATE agency_award SET award_date='2020-03-01' WHERE native_ref='TPL 020-2015'")
    backfill_from_extraction(conn, "tpl")
    assert rows(conn, "SELECT result_stage FROM agency_bid") == [("Separate submission",)]
    assert rows(conn, "SELECT award_date FROM agency_award") == [("2020-03-01",)]
    assert rows(conn, "SELECT native_ref FROM agency_solicitation WHERE status='awarded'") == [("TPL 020-2015",)]


def test_existing_metadata_and_fact_conflicts_abort_before_adding_documents(conn, archive):
    conn.execute("INSERT INTO background_pdf(url,sha256,kind) VALUES (?, 'different', 'tpl_minutes')",
                 (BASE + "04-17.pdf",))
    with pytest.raises(ValueError, match="Conflicting TPL document"):
        history.import_history(conn, archive)
    assert rows(conn, "SELECT count(*) FROM background_pdf") == [(1,)]
    conn.execute("DELETE FROM background_pdf")
    buyer = seed_buyers(conn)["toronto-public-library"]
    conn.execute("INSERT INTO agency_award(buyer_id,native_ref,supplier_name_raw,source) "
                 "VALUES (?, 'TPL 043-2013', 'Competing evidence', 'other')", (buyer,))
    with pytest.raises(ValueError, match="Conflicting reviewed reference"):
        history.import_history(conn, archive)
    assert not rows(conn, "SELECT * FROM background_pdf")
    assert rows(conn, "SELECT supplier_name_raw FROM agency_award") == [("Competing evidence",)]


def test_import_refuses_an_earlier_cache_fallback_for_the_same_report(conn, archive):
    buyer = seed_buyers(conn)["toronto-public-library"]
    conn.execute("INSERT INTO agency_solicitation(buyer_id,native_ref,source) VALUES (?, ?, 'tpl_board')",
                 (buyer, BASE + "15-24.pdf#1"))
    with pytest.raises(ValueError, match="Conflicting reviewed reference"):
        history.import_history(conn, archive)
    conn.execute("DELETE FROM agency_solicitation")
    conn.execute("INSERT INTO agency_bid(buyer_id,native_ref,bidder_name_raw,source,report_url) "
                 "VALUES (?, 'Another reference', 'Earlier supplier', 'tpl_board', ?)", (buyer, BASE + "11-65.pdf"))
    with pytest.raises(ValueError, match="Conflicting TPL procurement"):
        history.import_history(conn, archive)
    assert not rows(conn, "SELECT * FROM background_pdf")


def test_historical_extension_requires_both_original_documents_and_survives_reimport(conn, archive):
    url = BASE + "17-janitorial-services-contract-extension.pdf"
    sha = "8fb3b579a259ee4c7367b5b597062f41ef220b58c7c0dd444d1eb628003bdaea"
    original = BASE + "14-32.pdf"
    contract = {"title": "Janitorial Services Contract – Extension", "awards": [
        {"supplier_name": "TBM Service Group", "amount_raw": "$5,053,645"},
    ]}
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?, 'agency_board',?)", (url, sha))
    db.mark_extracted(conn, sha, EXTRACTOR_VERSION, json.dumps({"contracts": [contract]}))
    backfill_from_extraction(conn, "tpl")
    assert rows(conn, "SELECT native_ref FROM agency_solicitation") == [(url,)]
    minutes = BASE + "04-minutes-oct-19-mtg.pdf"
    assert rows(conn, "SELECT award_date, report_url, staff_report_url FROM agency_award") == [
        ("2020-10-19", minutes, url),
    ]
    [(extension_id, first_seen)] = rows(conn, "SELECT id, first_seen FROM agency_award")
    conn.execute("UPDATE agency_award SET award_amount='$1' WHERE staff_report_url=?", (url,))
    with pytest.raises(ValueError, match="Conflicting reviewed records"):
        history.import_history(conn, archive)
    assert rows(conn, "SELECT url FROM background_pdf") == [(url,)]
    conn.execute("UPDATE agency_award SET award_amount='$5,053,645' WHERE staff_report_url=?", (url,))
    history.import_history(conn, archive)
    # The normal CLI cycle backfills before it imports. It must converge
    # on the historical reference immediately without replacing the award.
    assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref=?", (url,)).fetchone()
    assert rows(conn, "SELECT id,first_seen,native_ref FROM agency_award WHERE award_amount='$5,053,645'") == [
        (extension_id, first_seen, original),
    ]
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert not any(history.import_history(conn, archive).values())
        assert rows(conn, "SELECT 1 FROM agency_solicitation WHERE title LIKE '%Extension%'") == []
        assert rows(conn, "SELECT native_ref,supplier_name_raw FROM agency_award WHERE award_amount='$5,053,645'") == [
            (original, "TBM Service Group"),
        ]
        assert [r[0] for r in conn.execute("SELECT bidder_name_raw FROM agency_bid WHERE native_ref=?", (original,))] == [
            "Topnotch Building Maintenance Ltd.",
        ]
    conn.execute("UPDATE agency_award SET award_amount='$1' WHERE staff_report_url=?", (url,))
    with pytest.raises(ValueError, match="Conflicting reviewed reference"):
        history.import_history(conn, archive)
    conn.execute("UPDATE background_pdf SET sha256='other-version' WHERE url=?", (BASE + "04-17.pdf",))
    backfill_from_extraction(conn, "tpl")
    assert rows(conn, "SELECT native_ref FROM agency_award WHERE award_amount='$5,053,645'") == [(url,)]


def cached_project(conn):
    """A City study, a Library RFQ and the tender in the same staff report."""
    name = "11-65.pdf"
    report = history._REPORTS[BASE + name]
    row = [
        {"title": "Condition assessment of the exterior granite panel cladding system",
         "awards": [{"supplier_name": "Reid Jones Christoffersen Consulting Engineers"}]},
        {"title": "Engineering services for the North York Central Library exterior granite panel restoration, "
                  "including tender-document preparation and construction contract management",
         "awards": [{"supplier_name": "Read Jones Christoffersen Consulting Engineers"}]},
        {"title": "Rehabilitation of the exterior granite cladding at North York Central Library",
         "reference": "TPL 020-2015", "posted_date": "2015-03-24", "closed_date": "2015-04-09",
         "bids": [{"supplier_name": "Maxim Group General Contracting Ltd.", "amount_raw": "$442,442",
                   "status": "compliant", "amount_basis": "net_of_taxes"}],
         "awards": [{"supplier_name": "Maxim Group General Contracting Ltd.", "amount_raw": "$492,442.00"}]},
    ]
    raw = json.dumps({"contracts": row})
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?, 'agency_board', ?)",
                 (BASE + name, report["sha256"]))
    db.mark_extracted(conn, report["sha256"], EXTRACTOR_VERSION, raw)
    backfill_from_extraction(conn, "tpl")
    return raw


def test_import_recognizes_cached_project_and_keeps_the_library_rfq(conn, archive, monkeypatch):
    raw = cached_project(conn)
    report = history._REPORTS[BASE + "11-65.pdf"]
    monkeypatch.setitem(report, "response_sha256", hashlib.sha256(raw.encode()).hexdigest())
    prior = rows(conn, "SELECT id FROM agency_bid WHERE native_ref='TPL 020-2015'")
    assert len(prior) == 1
    assert rows(conn, "SELECT count(*) FROM agency_award") == [(3,)]
    for _ in range(2):
        history.import_history(conn, archive)
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, "SELECT id FROM agency_bid WHERE native_ref='TPL 020-2015'") == prior
        assert rows(conn, "SELECT count(*) FROM agency_solicitation WHERE native_ref LIKE '%11-65.pdf#1'") == [(0,)]
        assert rows(conn, """SELECT native_ref,supplier_name_raw,award_amount FROM agency_award
                            WHERE supplier_name_raw LIKE '%Christoffersen%'""") == [
            (BASE + "11-65.pdf#2", "Read Jones Christoffersen Consulting Engineers", None),
        ]
        assert rows(conn, """SELECT award_date,staff_report_url,award_amount FROM agency_award
                            WHERE native_ref='TPL 020-2015'""") == [
            ("2015-04-20", BASE + "11-65.pdf", "$492,442.00"),
        ]
        assert rows(conn, "SELECT result_json FROM extraction_cache") == [(raw,)]


def test_minutes_indexed_before_import_retire_only_the_unused_staff_heading(conn, archive, monkeypatch):
    raw = cached_project(conn)
    report = history._REPORTS[BASE + "11-65.pdf"]
    monkeypatch.setitem(report, "response_sha256", hashlib.sha256(raw.encode()).hexdigest())
    minutes = report["minutes"]
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?, 'tpl_minutes', ?)",
                 (BASE + minutes, history._DATA["minutes"][minutes]))
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, "SELECT native_ref FROM agency_solicitation ORDER BY native_ref") == [
            ("TPL 020-2015",), (BASE + "11-65.pdf#2",),
        ]
    history.import_history(conn, archive)
    assert not any(history.import_history(conn, archive).values())


@pytest.mark.parametrize("change", ["cache", "supplier", "price", "linked"])
def test_changed_legacy_cache_projection_keeps_all_original_rows(conn, archive, monkeypatch, change):
    raw = cached_project(conn)
    report = history._REPORTS[BASE + "11-65.pdf"]
    monkeypatch.setitem(report, "response_sha256", hashlib.sha256(raw.encode()).hexdigest())
    if change == "cache":
        conn.execute("UPDATE extraction_cache SET result_json='{}'")
    elif change == "supplier":
        conn.execute("UPDATE agency_award SET supplier_name_raw='Other firm' WHERE native_ref LIKE '%11-65.pdf#1'")
    elif change == "price":
        conn.execute("UPDATE agency_bid SET bid_price='$1234'")
    else:
        conn.execute("UPDATE agency_solicitation SET portal_url='other' WHERE native_ref LIKE '%11-65.pdf#1'")
    tables = ("agency_solicitation", "agency_bid", "agency_award", "background_pdf", "extraction_cache")
    before = {t: rows(conn, f"SELECT * FROM {t} ORDER BY 1") for t in tables}
    with pytest.raises(ValueError, match="Conflicting"):
        history.import_history(conn, archive)
    assert {t: rows(conn, f"SELECT * FROM {t} ORDER BY 1") for t in tables} == before


def test_elevator_application_does_not_supply_a_second_tender_or_a_price(conn, archive):
    history.import_history(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT bidder_name_raw, result_stage, bid_price, hst_basis, status
            FROM agency_bid WHERE native_ref LIKE '%/10-70.pdf' ORDER BY bidder_name_raw
        """) == [
            ("Cantech Elevators Inc.", "Tender submissions", "$665,000", "excluding", "compliant"),
            ("Vertical Motion Inc.", "Prequalification application", None, None, "not_stated"),
        ]
        assert not rows(conn, "SELECT id FROM agency_award WHERE supplier_name_raw='Vertical Motion Inc.'")


@pytest.mark.parametrize("already_linked", [False, True])
def test_import_upgrades_existing_extension_receipts_without_creating_renewals(conn, archive, already_linked):
    url = BASE + "16-comp-hvac-and-chiller-maintenance-ser-ext-of-contract.pdf"
    ext = history._EXTENSIONS[url]
    buyer = seed_buyers(conn)["toronto-public-library"]
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?, 'agency_board',?)", (url, ext["sha256"]))
    ref = "TPL 043-2013" if already_linked else url
    if not already_linked:
        conn.execute("INSERT INTO agency_solicitation(buyer_id,native_ref,source) VALUES (?, ?, 'tpl_board')",
                     (buyer, ref))
    db.upsert_row(conn, AgencyAward(
        buyer, ref, "Dunlis Mechanical Services", "$764,675",
        award_date="2017-02-21", report_url=url, source="tpl_board",
    ), overwrite=False)
    [(old_id,)] = rows(conn, "SELECT id FROM agency_award")
    history.import_history(conn, archive)
    assert not any(history.import_history(conn, archive).values())
    [(current_id, original, decision, staff, lot)] = rows(conn, """
        SELECT id,native_ref,report_url,staff_report_url,lot FROM agency_award WHERE award_amount='$764,675'
    """)
    assert (current_id, original, decision, staff) == (old_id, "TPL 043-2013", BASE + "04-minutes-february-21.pdf", url)
    assert "annual" in lot and "optional" in lot
    assert not rows(conn, "SELECT * FROM agency_award WHERE award_amount='$627,040'")


def test_extensions_are_independently_dated_and_rejoin_only_their_exact_originals(conn, archive):
    for url, ext in history._EXTENSIONS.items():
        conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?, 'agency_board',?)", (url, ext["sha256"]))
        payload = dict(awards=[dict(supplier_name=ext["supplier"], amount_raw=ext["amount"])],
                       decision_date=ext.get("cached_date"))
        db.mark_extracted(conn, ext["sha256"], EXTRACTOR_VERSION, json.dumps({"contracts": [payload]}))
    for originals in (False, True):
        if originals:
            history.import_history(conn, archive)
        for _ in range(2):
            backfill_from_extraction(conn, "tpl")
            ext_rows = rows(conn, """
                SELECT a.award_amount, a.award_date, a.native_ref=a.staff_report_url, a.lot IS NOT NULL
                FROM agency_award a WHERE a.staff_report_url LIKE '%extension%.pdf'
                OR a.staff_report_url LIKE '%/16-comp-hvac-%' ORDER BY a.award_date, a.award_amount
            """)
            assert ext_rows == [(value, day, not originals, True) for value, day in [
                ("$764,675", "2017-02-21"), ("$2,264,338", "2017-10-23"), ("$627,040", "2017-10-23"),
                ("$2,559,031", "2018-12-10"), ("$2,784,028", "2019-10-22"), ("$5,053,645", "2020-10-19"),
            ]]


@pytest.mark.parametrize("import_first", [False, True])
def test_upgrade_before_or_after_normal_replay_preserves_extension_identity(conn, archive, import_first):
    buyer = seed_buyers(conn)["toronto-public-library"]
    url = BASE + "17-janitorial-services-contract-extension.pdf"
    ext = history._EXTENSIONS[url]
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?, 'agency_board',?)", (url, ext["sha256"]))
    contract = dict(awards=[dict(supplier_name=ext["supplier"], amount_raw=ext["amount"])])
    db.mark_extracted(conn, ext["sha256"], EXTRACTOR_VERSION, json.dumps({"contracts": [contract]}))
    db.upsert_row(conn, AgencyAward(
        buyer, url, ext["supplier"], ext["amount"], report_url=url, source="tpl_board",
    ), overwrite=False)
    conn.execute("UPDATE agency_award SET supplier_id=817, first_seen='2025-01-01' WHERE report_url=?", (url,))
    [(old_id,)] = rows(conn, "SELECT id FROM agency_award")
    if not import_first:
        backfill_from_extraction(conn, "tpl")
    history.import_history(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT id, supplier_id, first_seen, native_ref, award_date FROM agency_award
            WHERE award_amount='$5,053,645'
        """) == [(old_id, 817, "2025-01-01", BASE + "14-32.pdf", "2020-10-19")]
    conn.execute("DELETE FROM background_pdf WHERE url=?", (BASE + "04-17.pdf",))
    backfill_from_extraction(conn, "tpl")
    assert rows(conn, """
        SELECT id,supplier_id,native_ref FROM agency_award WHERE award_amount='$5,053,645'
    """) == [(old_id, 817, url)]

"""Library staff reports dated during and after a Board recess."""

import hashlib
import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.sources import tpl_archives as archives


@pytest.fixture
def archive(conn, tmp_path, monkeypatch):
    seed_buyers(conn)
    folder = tmp_path / "agencies/tpl"
    folder.mkdir(parents=True)
    for path in archives._MINUTES:
        body = b"%PDF-1.4 " + path.encode()
        digest = hashlib.sha256(body).hexdigest()
        (folder / (digest + ".pdf")).write_bytes(body)
        monkeypatch.setitem(archives._MINUTES, path, digest)
    for record in archives._REPORTS.values():
        for path, field in (("path", "sha256"), ("minutes", "minutes_sha256")):
            if path not in record:
                continue
            body = b"%PDF-1.4 " + record[path].encode()
            digest = hashlib.sha256(body).hexdigest()
            (folder / (digest + ".pdf")).write_bytes(body)
            monkeypatch.setitem(record, field, digest)
    monkeypatch.setattr(archives, "_pdftotext", lambda path: "A Library report")
    return tmp_path


def rows(conn, sql):
    return [tuple(row) for row in conn.execute(sql)]


def test_prequalification_tender_and_board_approval_are_distinct(conn, archive):
    counts = archives.import_history(conn, archive)
    assert counts["agency_bid"] > 0
    assert not any(archives.import_history(conn, archive).values())
    assert not rows(conn, "SELECT * FROM extraction_cache")
    before = rows(conn, "SELECT id, native_ref, first_seen FROM agency_bid ORDER BY id")
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, "SELECT id, native_ref, first_seen FROM agency_bid ORDER BY id") == before
        assert rows(conn, """
            SELECT bidder_name_raw, bid_price, status, hst_basis, result_stage
            FROM agency_bid WHERE native_ref LIKE '%TRL-Cooling-Tower-Replacement-1.pdf#%'
            ORDER BY native_ref, bidder_name_raw
        """) == [
            ("Bird Mechanical", None, "not_stated", None, "Prequalification application"),
            ("Gimco Limited", None, "not_stated", None, "Prequalification application"),
            ("Van Mechanical", None, "not_stated", None, "Prequalification application"),
            ("Bird Mechanical", "$796,868", "compliant", "excluding", "Tender submissions"),
            ("Gimco Limited", None, "not_stated", None, "Tender submissions"),
        ]
        assert rows(conn, """
            SELECT supplier_name_raw, award_amount, award_date FROM agency_award
            WHERE native_ref LIKE '%TRL-Cooling-Tower-Replacement-1.pdf#%'
        """) == [("Bird Mechanical", "$796,868", None)]
        assert rows(conn, """
            SELECT award_amount, award_date, report_url, staff_report_url FROM agency_award
            WHERE supplier_name_raw='LGA Architectural Partners'
        """) == [("$2,205,324", "2026-09-28", archives._BASE + "2026/10/04-september-28-minutes-1.pdf",
                  archives._BASE + "2026/09/17-northern-district-branch-award-of-architect-contract.pdf")]


def test_changed_publication_blocks_import_before_writing(conn, archive):
    _, digest, _ = list(archives.documents())[-1]
    (archive / "agencies/tpl" / (digest + ".pdf")).write_bytes(b"%PDF-1.4 changed")
    with pytest.raises(ValueError):
        archives.import_history(conn, archive)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not rows(conn, f"SELECT * FROM {table}")


def test_summer_roofing_and_youth_hub_orders_are_separate(conn, archive):
    archives.import_history(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT bidder_name_raw, lot, bid_price, award_amount, award_date
            FROM agency_bid b JOIN agency_award a USING (buyer_id,native_ref,lot)
            WHERE native_ref='168-26-TPL-RFT' ORDER BY lot
        """) == [
            ("H.N. Construction Limited", "Amesbury Park", None, "$390,000", None),
            ("MJ. K. Construction Inc.", "Main Street", None, "$389,007", None),
            ("MJ. K. Construction Inc.", "Sanderson", None, "$1,139,170", None),
        ]
        assert rows(conn, """
            SELECT lot, award_amount, award_date FROM agency_award
            WHERE supplier_name_raw='FoodReach' ORDER BY id
        """) == [
            ("Original Youth Hub supply, March 2022 to April 2023", "$345,000", None),
            ("May to August 2023 extension", "$120,000", None),
            ("September and October 2023 extension", "$57,500", None),
        ]
        assert not rows(conn, "SELECT * FROM agency_bid WHERE bidder_name_raw='FoodReach'")


def test_references_require_the_right_held_notice_and_closing_date(conn, archive, monkeypatch):
    from toronto_bids.linking.agency_portal import reviewed_links
    from toronto_bids.models import PortalListing
    from toronto_bids.store import db

    wanted = {"174-21-TPL-RFT", "227-22-TPL-RFT", "176-22-TPL-RFP", "201-23-TPL-RFT",
              "168-26-TPL-RFT (L2)", "159-26-TPL-RFP", "221-26-TPL-RFT (L2)"}
    links = [l for l in reviewed_links("tpl_board") if l.get("portal_ref") in wanted]
    assert len(links) == len(wanted)
    buyer = seed_buyers(conn)["toronto-public-library"]
    for link in links:
        report = archives._REPORTS[link["report_url"]]
        monkeypatch.setitem(link, "sha256", report["sha256"])
        db.upsert_row(conn, PortalListing(
            buyer, link["portal_url"], link["portal_ref"], link["portal_title"], "Closed",
            closing_date=link["portal_closing_date"], source="bonfire",
        ), overwrite=False)
    conn.execute("UPDATE portal_listing SET closing_date='2021-02-23' WHERE native_ref='174-21-TPL-RFT'")
    archives.import_history(conn, archive)
    query = "SELECT portal_url FROM agency_solicitation WHERE portal_url IS NOT NULL"
    assert {r[0] for r in rows(conn, query)} == {
        link["portal_url"] for link in links if link["portal_ref"] != "174-21-TPL-RFT"
    }
    backfill_from_extraction(conn, "tpl")
    assert not any(archives.import_history(conn, archive).values())
    assert len(rows(conn, query)) == len(wanted) - 1


def test_additional_awards_keep_the_source_of_each_existing_scope(conn, archive):
    from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf
    from toronto_bids.store import db

    buyer = seed_buyers(conn)["toronto-public-library"]
    ref = "123-26-TPL-RFT"
    call = next(c for r in archives._REPORTS.values() for c in r["calls"] if c.get("ref") == ref)
    path, digest = call["related"][0]
    url = archives._BASE + path
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
    db.upsert_row(conn, AgencySolicitation(
        buyer, ref, call["title"], "awarded", "2026-03-04", "2026-04-14", source="tpl_board",
    ), overwrite=False)
    for row in (
        AgencyBid(buyer, ref, "H.N. Construction Limited", "$339,000", report_url=url,
                  lot="Humber Bay", source="tpl_board"),
        AgencyAward(buyer, ref, "H.N. Construction Limited", "$339,000", report_url=url,
                    lot="Humber Bay", source="tpl_board"),
    ):
        db.upsert_row(conn, row, overwrite=False)
    archives.import_history(conn, archive)
    assert not any(archives.import_history(conn, archive).values())
    assert rows(conn, """
        SELECT lot, bid_price, status FROM agency_bid WHERE native_ref='123-26-TPL-RFT' ORDER BY lot
    """) == [("Gerrard/Ashdale", None, "compliant"), ("Humber Bay", "$339,000", None)]
    assert rows(conn, """
        SELECT lot, award_amount FROM agency_award WHERE native_ref='123-26-TPL-RFT' ORDER BY lot
    """) == [("Gerrard/Ashdale", "$540,000"), ("Humber Bay", "$339,000")]
    conn.execute("UPDATE background_pdf SET sha256='replacement' WHERE url=?", (url,))
    with pytest.raises(ValueError, match="Conflicting"):
        archives.import_history(conn, archive)


def test_dell_and_hvac_are_additional_commitments_under_the_existing_agreements(conn, archive):
    archives.import_history(conn, archive)
    refs = ("RFP #2016-261", "TPL 006-2019")
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert [tuple(r) for r in conn.execute("""
            SELECT native_ref, award_amount, award_date FROM agency_award
            WHERE native_ref IN (?, ?) ORDER BY native_ref
        """, refs)] == [(refs[0], "$1,684,787", None), (refs[1], "$588,705", None)]
        assert not conn.execute("SELECT * FROM agency_bid WHERE native_ref IN (?, ?)", refs).fetchall()


def test_staff_can_prove_a_proposal_without_proving_board_approval(conn, archive):
    archives.import_history(conn, archive)
    name = "LGA Architectural Partners"
    url = archives._BASE + "2026/10/04-september-28-minutes-1.pdf"
    conn.execute("DELETE FROM background_pdf WHERE url=?", (url,))
    backfill_from_extraction(conn, "tpl")
    bid = """
        SELECT s.status, b.bidder_name_raw FROM agency_solicitation s
        JOIN agency_bid b USING (buyer_id, native_ref) WHERE b.bidder_name_raw=?
    """
    assert [tuple(r) for r in conn.execute(bid, (name,))] == [(None, name)]
    assert not conn.execute("SELECT * FROM agency_award WHERE supplier_name_raw=?", (name,)).fetchall()
    assert archives.import_history(conn, archive)["agency_award"] == 1
    assert [tuple(r) for r in conn.execute(bid, (name,))] == [("awarded", name)]
    assert not any(archives.import_history(conn, archive).values())


def test_separate_authorities_for_design_renewal_and_construction(conn, archive):
    archives.import_history(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT supplier_name_raw, award_amount, award_date,
                   (staff_report_url IS NOT NULL) FROM agency_award
            WHERE supplier_name_raw IN ('MacLennan Jaunkalns Miller Architect Ltd.', 'Aquicon Construction',
                                        'Ceridian Canada Services Ltd.', 'SirsiDynix')
            ORDER BY award_date
        """) == [
            ("MacLennan Jaunkalns Miller Architect Ltd.", "approximately $193,000", None, 0),
            ("Aquicon Construction", "$1,006,817", "2015-11-23", 1),
            ("MacLennan Jaunkalns Miller Architect Ltd.", "approximately $450,000", "2016-01-25", 1),
            ("SirsiDynix", "up to $2,540,000", "2023-09-18", 1),
            ("Ceridian Canada Services Ltd.", "up to $1,809,883", "2024-02-26", 1),
        ]
        assert not rows(conn, "SELECT * FROM agency_bid WHERE bidder_name_raw LIKE 'MacLennan%'")


def test_conflicting_cached_supplier_blocks_both_paths_without_rewriting_cache(conn, archive):
    from toronto_bids.extract import EXTRACTOR_VERSION
    from toronto_bids.store import db

    url = archives._BASE + "2026/09/17-northern-district-branch-award-of-architect-contract.pdf"
    digest = archives._REPORTS[url]["sha256"]
    raw = '{"contracts":[{"bids":[{"supplier_name":"A different architect"}]}]}'
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, raw)
    with pytest.raises(ValueError, match="Conflicting"):
        archives.import_history(conn, archive)
    assert not rows(conn, "SELECT * FROM background_pdf")
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?, 'agency_board', ?)", (url, digest))
    conn.commit()
    with pytest.raises(ValueError, match="Conflicting"):
        backfill_from_extraction(conn, "tpl")
    assert rows(conn, "SELECT result_json FROM extraction_cache") == [(raw,)]
    assert not rows(conn, "SELECT * FROM agency_bid")


def test_empty_unreviewed_report_alias_blocks_overlapping_import(conn, archive):
    ref = archives._BASE + "2026/09/21-extended-authority-awards.pdf#1"
    buyer = seed_buyers(conn)["toronto-public-library"]
    conn.execute("INSERT INTO agency_solicitation(buyer_id,native_ref,source) VALUES (?,?,'tpl_board')",
                 (buyer, ref))
    with pytest.raises(ValueError, match="Conflicting"):
        archives.import_history(conn, archive)
    assert rows(conn, "SELECT native_ref FROM agency_solicitation") == [(ref,)]
    assert not rows(conn, "SELECT * FROM background_pdf")


def test_lighting_report_establishes_three_branch_bids_but_no_december_vote(conn, archive):
    archives.import_history(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert rows(conn, """
            SELECT posted_date,closing_date,status FROM agency_solicitation WHERE native_ref='221-26-TPL-RFT'
        """) == [("2026-08-31", "2026-10-08", None)]
        assert rows(conn, """
            SELECT lot, bid_price FROM agency_bid
            WHERE native_ref='221-26-TPL-RFT' AND bidder_name_raw='Struct-Con Construction Limited'
              AND hst_basis='excluding' AND status='compliant' AND report_url LIKE '%/19-2026-lighting-retrofits-%'
            ORDER BY lot
        """) == [
            ("Leaside", "$458,016"),
            ("North York Central Library", "$152,839"),
            ("Scarborough Civic Centre", "$254,935"),
        ]
        assert rows(conn, """
            SELECT count(*),sum(bid_price_numeric) FROM agency_bid WHERE native_ref='221-26-TPL-RFT'
        """) == [(3, 865790.0)]
        assert not rows(conn, "SELECT * FROM agency_award WHERE native_ref='221-26-TPL-RFT'")


def test_supporting_minutes_are_unique_and_distinct_from_other_imports():
    from toronto_bids.sources import tpl_history

    urls = [url for url, _, _ in archives.documents()]
    assert len(urls) == len(set(urls))
    for catalog in (archives.tender_documents(), tpl_history.documents()):
        assert set(urls).isdisjoint(url for url, _, _ in catalog)
    assert archives._BASE + "2026/11/04-november-02-minutes.pdf" in urls
    assert archives._BASE + "2025/05/07-december-04-minutes.pdf" in urls


def test_later_minutes_are_proof_only_and_preserve_earlier_receipts(conn, archive):
    url = archives._BASE + "2026/11/04-november-02-minutes.pdf"
    digest, = [digest for u, digest, kind in archives.documents() if u == url and kind == "tpl_minutes"]
    older, old_digest, _ = next(item for item in archives.documents() if item[0].endswith("/04-22.pdf"))
    conn.execute("INSERT INTO background_pdf(url,kind,sha256,text) VALUES (?, 'agency_board', ?, 'prior copy')",
                 (older, old_digest))
    before = rows(conn, "SELECT * FROM background_pdf WHERE text='prior copy'")
    archives.import_history(conn, archive)
    recorded = rows(conn, "SELECT * FROM background_pdf WHERE kind='tpl_minutes' ORDER BY id")
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert not any(archives.import_history(conn, archive).values())
        assert rows(conn, "SELECT * FROM background_pdf WHERE kind='tpl_minutes' ORDER BY id") == recorded
        assert rows(conn, "SELECT * FROM background_pdf WHERE text='prior copy'") == before
        assert rows(conn, """
            SELECT url,sha256,kind FROM background_pdf WHERE url LIKE '%/04-november-02-minutes.pdf'
        """) == [(url, digest, "tpl_minutes")]
        assert not rows(conn, "SELECT * FROM agency_award WHERE report_url LIKE '%/04-november-02-minutes.pdf'")
        assert not rows(conn, "SELECT * FROM extraction_cache")


@pytest.mark.parametrize("issue", ["missing", "changed", "conflict"])
def test_bad_supporting_minutes_block_the_whole_archive(conn, archive, issue):
    url, digest, _ = next(item for item in archives.documents() if item[0].endswith("/04-november-02-minutes.pdf"))
    pdf = archive / "agencies/tpl" / (digest + ".pdf")
    if issue == "missing":
        pdf.unlink()
    elif issue == "changed":
        pdf.write_bytes(b"%PDF-1.4 replacement")
    else:
        conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?, 'tpl_minutes', 'replacement')", (url,))
    before = rows(conn, "SELECT * FROM background_pdf")
    with pytest.raises(FileNotFoundError if issue == "missing" else ValueError):
        archives.import_history(conn, archive)
    assert rows(conn, "SELECT * FROM background_pdf") == before
    for table in ("agency_solicitation", "agency_bid", "agency_award"):
        assert not rows(conn, f"SELECT * FROM {table}")


def test_december_staff_proposals_cannot_supply_new_awards_on_later_cache_replay(conn, archive):
    from toronto_bids.extract import EXTRACTOR_VERSION
    from toronto_bids.store import db

    cases = [
        ("/16-dayforce-", None, "Dayforce Services Canada Ltd.", "$5,044,633"),
        ("/18-branch-sorters-", None, "Lyngsoe Systems", "$1,257,748 USD"),
        ("/19-2026-lighting-", "221-26-TPL-RFT", "Struct-Con Construction Limited", "$952,369"),
        ("/21-fire-and-security-", None, "ADT Security Services Canada Inc./Telus Communications Inc.", "$145,000"),
    ]
    for prefix, ref, name, amount in cases:
        [report] = [doc for doc in archives._REPORTS.values() if prefix in doc["path"]]
        payload = {"reference": ref, "awards": [{"supplier_name": name, "amount_raw": amount}]}
        if ref:
            payload["bids"] = [{"supplier_name": name, "amount_raw": "$865,790"}]
        db.mark_extracted(conn, report["sha256"], EXTRACTOR_VERSION, json.dumps({"contracts": [payload]}))
    before = rows(conn, "SELECT sha256,result_json FROM extraction_cache ORDER BY sha256")
    archives.import_history(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert not any(archives.import_history(conn, archive).values())
        assert rows(conn, """
            SELECT supplier_name_raw,award_amount,award_amount_numeric,award_date,lot FROM agency_award
            WHERE report_url LIKE '%/2026/11/%' OR report_url LIKE '%/2026/12/%'
        """) == [("Lyngsoe Systems", "$416,958 USD", None, None, "January 2025 to December 2026")]
        assert rows(conn, """
            SELECT bidder_name_raw, count(*),sum(bid_price_numeric) FROM agency_bid
            WHERE report_url LIKE '%/2026/11/%' OR report_url LIKE '%/2026/12/%' GROUP BY bidder_name_raw
        """) == [("Struct-Con Construction Limited", 3, 865790.0)]
        assert rows(conn, "SELECT sha256,result_json FROM extraction_cache ORDER BY sha256") == before


@pytest.mark.parametrize("supplier,amount", [
    ("Another company", "$952,369"),
    ("Struct-Con Construction Limited", "$999,999"),
])
def test_lighting_hold_needs_the_reported_recommendation(conn, archive, supplier, amount):
    from toronto_bids.extract import EXTRACTOR_VERSION
    from toronto_bids.store import db

    [report] = [doc for doc in archives._REPORTS.values() if "/19-2026-lighting-" in doc["path"]]
    payload = {"reference": "221-26-TPL-RFT", "awards": [{"supplier_name": supplier, "amount_raw": amount}]}
    db.mark_extracted(conn, report["sha256"], EXTRACTOR_VERSION, json.dumps({"contracts": [payload]}))
    with pytest.raises(ValueError, match="Conflicting cached TPL awards"):
        archives.import_history(conn, archive)
    assert not rows(conn, "SELECT * FROM background_pdf")


def test_replay_removes_a_proposed_dayforce_award_without_creating_an_empty_call(conn):
    from toronto_bids.extract import EXTRACTOR_VERSION
    from toronto_bids.store import db

    buyer = seed_buyers(conn)["toronto-public-library"]
    [doc] = [r for r in archives._REPORTS.values() if "/16-dayforce-" in r["path"]]
    url = archives._BASE + doc["path"]
    name = "Dayforce Services Canada Ltd."
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?, 'agency_board', ?)", (url, doc["sha256"]))
    conn.execute("INSERT INTO agency_solicitation(buyer_id,native_ref,source) VALUES (?,?,'tpl_board')",
                 (buyer, url))
    conn.execute("""
        INSERT INTO agency_award(buyer_id,native_ref,source,supplier_name_raw,award_amount,report_url)
        VALUES (?,?,'tpl_board',?,'$5,044,633',?)
    """, (buyer, url, name, url))
    raw = json.dumps({"contracts": [{"awards": [{"supplier_name": name, "amount_raw": "$5,044,633"}]}]})
    db.mark_extracted(conn, doc["sha256"], EXTRACTOR_VERSION, raw)
    conn.commit()
    for _ in range(2):
        backfill_from_extraction(conn, "tpl")
        assert not rows(conn, "SELECT * FROM agency_solicitation")
        assert not rows(conn, "SELECT * FROM agency_award")
        assert rows(conn, "SELECT result_json FROM extraction_cache") == [(raw,)]

"""The historical Zoo bid schedule and the separate Board award confirmation."""

import hashlib
import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.models import AgencyAward, AgencySolicitation, BackgroundPdf
from toronto_bids.sources import zoo_history as history
from toronto_bids.store import db


def rows(conn, query):
    return [tuple(row) for row in conn.execute(query)]


@pytest.fixture
def archive(tmp_path, monkeypatch):
    for attr in ("TENDER_SHA256", "BEVERAGE_SHA256"):
        content = b"%PDF-1.4 Zoo schedule fixture " + attr.encode()
        digest = hashlib.sha256(content).hexdigest()
        monkeypatch.setattr(history, attr, digest)
        path = tmp_path / "agencies/zoo" / (digest + ".pdf")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    for url in history._SCHEDULES:
        content = b"%PDF-1.4 City consultant register " + url.encode()
        digest = hashlib.sha256(content).hexdigest()
        monkeypatch.setitem(history._SCHEDULES, url, digest)
        (tmp_path / "agencies/zoo" / (digest + ".pdf")).write_bytes(content)
    return tmp_path


def confirmations(conn, buyer, *, legacy=False):
    for url in history._UPDATES:
        db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=history._UPDATE_DIGEST), overwrite=False)
        if legacy:
            db.upsert_row(conn, AgencySolicitation(
                buyer, url, title=history.TITLE, status="awarded", source="zoo_board",
            ), overwrite=False)
            db.upsert_row(conn, AgencyAward(
                buyer, url, "Gillam Group", source="zoo_board", report_url=url,
            ), overwrite=False)
    db.mark_extracted(conn, history._UPDATE_DIGEST, EXTRACTOR_VERSION, json.dumps({
        "contracts": [{"reference": None, "title": history.TITLE, "awards": [{"supplier_name": "Gillam Group"}]}],
    }))
    conn.commit()


def test_alternative_prices_and_no_bid_without_award_inference(conn, archive):
    seed_buyers(conn)
    assert history.import_history(conn, archive) == {"agency_solicitation": 2, "agency_bid": 15, "agency_award": 1}
    assert rows(conn, "SELECT native_ref, posted_date, closing_date, status FROM agency_solicitation WHERE native_ref LIKE 'RFT%'") == [
        ("RFT #47 (2014-09)", "2014-09-30", "2014-11-06", None),
    ]
    assert rows(conn, "SELECT * FROM agency_award WHERE native_ref LIKE 'RFT%'") == []
    assert rows(conn, "SELECT kind,sha256,url FROM background_pdf WHERE url LIKE '%73813.pdf'") == [
        ("zoo_history", history.TENDER_SHA256, history.TENDER_URL),
    ]
    assert rows(conn, "SELECT DISTINCT source,report_url FROM agency_bid WHERE native_ref LIKE 'RFT%'") == [("zoo_history", history.TENDER_URL)]
    assert rows(conn, """
        SELECT bidder_name_raw, status, lot FROM agency_bid WHERE bid_price IS NULL AND native_ref LIKE 'RFT%'
    """) == [("Bird Construction Group", "no_bid", None)]
    assert rows(conn, """
        SELECT lot, hst_basis, status, COUNT(DISTINCT bidder_name_raw), COUNT(bid_price_numeric)
        FROM agency_bid WHERE bid_price IS NOT NULL GROUP BY 1,2,3 ORDER BY 1
    """) == [("Full scope", "including", "compliant", 6, 6), ("Reduced scope", "including", "compliant", 6, 6)]
    assert rows(conn, """
        SELECT lot,bid_price,bid_price_numeric FROM agency_bid WHERE bidder_name_raw='Gillam Group Inc.' ORDER BY 1
    """) == [("Full scope", "17,581,451", 17581451), ("Reduced scope", "16,124,944", 16124944)]
    before = rows(conn, "SELECT * FROM agency_bid")
    assert not any(history.import_history(conn, archive).values())
    assert rows(conn, "SELECT * FROM agency_bid") == before


@pytest.mark.parametrize("order", ["history_first", "board_first", "upgrade"])
def test_confirmed_award_survives_both_import_orders_and_replay(conn, archive, order):
    buyer = seed_buyers(conn)["toronto-zoo"]
    legacy_id = None
    if order == "history_first":
        history.import_history(conn, archive)
    confirmations(conn, buyer, legacy=order == "upgrade")
    if order == "upgrade":
        legacy_id = conn.execute("SELECT id FROM agency_award WHERE native_ref=?", (history._UPDATES[0],)).fetchone()[0]
    elif order == "board_first":
        backfill_from_extraction(conn, "zoo")
    cache = rows(conn, "SELECT * FROM extraction_cache")
    history.import_history(conn, archive)
    if legacy_id:
        assert rows(conn, "SELECT id FROM agency_award WHERE native_ref LIKE 'RFT%'") == [(legacy_id,)]
    bids = rows(conn, "SELECT * FROM agency_bid")
    backfill_from_extraction(conn, "zoo")
    query = """SELECT id,first_seen,native_ref,supplier_name_raw,award_amount,award_date,report_url
               FROM agency_award WHERE native_ref LIKE 'RFT%'"""
    award = rows(conn, query)
    assert [r[2:] for r in award] == [
        ("RFT #47 (2014-09)", "Gillam Group", None, None, history._UPDATES[0]),
    ]
    assert not any(history.import_history(conn, archive).values())
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, query) == award
    assert rows(conn, "SELECT native_ref,status FROM agency_solicitation WHERE native_ref LIKE 'RFT%'") == [(history.REFERENCE, "awarded")]
    assert rows(conn, "SELECT * FROM agency_bid") == bids
    assert rows(conn, "SELECT * FROM extraction_cache") == cache


@pytest.mark.parametrize("change", [
    "INSERT INTO agency_solicitation(buyer_id,native_ref,source) "
    "SELECT DISTINCT buyer_id,'rFp 117 (2010-07)','other' FROM agency_award",
    "UPDATE background_pdf SET sha256='replacement' WHERE url LIKE '%81245.pdf'",
    "UPDATE agency_award SET supplier_name_raw='Another firm' WHERE native_ref LIKE '%80353.pdf'",
    "UPDATE agency_award SET award_amount='$16,124,944'",
    "UPDATE agency_solicitation SET portal_url='linked'",
    "INSERT INTO agency_bid (buyer_id,native_ref,bidder_name_raw,source) "
    "SELECT buyer_id,native_ref,'Additional bidder','other' FROM agency_award",
    "INSERT INTO agency_solicitation(buyer_id,native_ref,source) "
    "SELECT DISTINCT buyer_id,'rft 47 (2014-09)','other' FROM agency_award",
])
def test_conflicting_legacy_aliases_are_untouched(conn, archive, change):
    confirmations(conn, seed_buyers(conn)["toronto-zoo"], legacy=True)
    conn.execute(change)
    before = conn.total_changes
    with pytest.raises(ValueError, match="Conflicting"):
        history.import_history(conn, archive)
    assert conn.total_changes == before


def test_wrong_or_changed_tender_cannot_update_rows(conn, archive):
    seed_buyers(conn)
    history.import_history(conn, archive)
    conn.execute("UPDATE agency_bid SET bid_price='$5' WHERE bidder_name_raw='Gillam Group Inc.'")
    before = conn.total_changes
    with pytest.raises(ValueError, match="agency_bid"):
        history.import_history(conn, archive)
    (archive / "agencies/zoo" / (history.TENDER_SHA256 + ".pdf")).write_bytes(b"%PDF-1.4 changed")
    with pytest.raises(ValueError, match="hash mismatch"):
        history.import_history(conn, archive)
    assert conn.total_changes == before


@pytest.mark.parametrize("legacy", [False, True])
def test_beverage_proposals_original_term_and_renewal_do_not_create_sponsorship_prices(conn, archive, legacy):
    buyer = seed_buyers(conn)["toronto-zoo"]
    ref = "RFP #117 (2010-07)"
    supplier = "Coca-Cola Bottling Company"
    revenue = "$156.0 thousand annually"
    report = history._RENEWAL
    db.upsert_row(conn, BackgroundPdf(report, kind="agency_board", sha256=history._RENEWAL_DIGEST), overwrite=False)
    db.mark_extracted(conn, history._RENEWAL_DIGEST, EXTRACTOR_VERSION, json.dumps({
        "contracts": [{"reference": ref, "awards": [{"supplier_name": supplier, "amount_raw": revenue}]}],
    }))
    if legacy:
        db.upsert_row(conn, AgencyAward(buyer, ref, supplier, revenue, award_date="2015-08-31",
                                        report_url=report, source="zoo_board"), overwrite=False)
    else:
        backfill_from_extraction(conn, "zoo")
    history.import_history(conn, archive)
    for _ in range(2):
        backfill_from_extraction(conn, "zoo")
        assert not any(history.import_history(conn, archive).values())
        assert rows(conn, """
            SELECT bidder_name_raw,bid_price,report_url FROM agency_bid WHERE native_ref LIKE 'RFP%' ORDER BY 1
        """) == [(supplier, None, history.BEVERAGE_URL), ("The Pepsi Bottling Group", None, history.BEVERAGE_URL)]
        assert rows(conn, """
            SELECT native_ref,source,award_amount,award_date,report_url,staff_report_url
            FROM agency_award ORDER BY award_date
        """) == [
            (ref, "zoo_history", None, "2010-08-24", history._DECISION + "2010.ZB7.19", history.BEVERAGE_URL),
            (ref, "zoo_board", None, "2015-09-10", history._DECISION + "2015.ZB5.12", report),
        ]
    conn.execute("UPDATE agency_award SET award_amount='$10' WHERE source='zoo_board'")
    before = conn.total_changes
    with pytest.raises(ValueError, match="agency_award"):
        history.import_history(conn, archive)
    assert conn.total_changes == before


def _consultant_sources(conn, buyer):
    for url, digest in history._STAFF_REPORTS.items():
        db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
    report = history._GOVERNANCE
    cases = (
        ("#3", "The Future of Toronto Zoo Governance", ["Mansfield Communications", "Schultz & Williams"]),
        ("#4", "Second phase of research and analysis of governance options and financial implications", ["MNP"]),
    )
    for suffix, title, firms in cases:
        db.upsert_row(conn, AgencySolicitation(buyer, report + suffix, title=title, status="awarded",
                                               source="zoo_board"), overwrite=False)
        for firm in firms:
            db.upsert_row(conn, AgencyAward(buyer, report + suffix, firm, report_url=report, source="zoo_board"),
                          overwrite=False)
    db.mark_extracted(conn, history._STAFF_REPORTS[report], EXTRACTOR_VERSION, json.dumps({
        "contracts": [{}, {}] + [
            {"awards": [{"supplier_name": firm} for firm in firms]} for _, _, firms in cases
        ],
    }))
    db.mark_extracted(conn, history._STAFF_REPORTS[history._ORANGUTAN], EXTRACTOR_VERSION, json.dumps({
        "contracts": [{"reference": "RFP 58 (2018-10)", "awards": [
            {"supplier_name": "Zeidler Partnership Architects", "amount_raw": "$350,075.00"},
        ]}],
    }))
    conn.commit()


def test_consulting_orders_stay_grouped_and_distinct_from_later_procurements(conn, archive):
    _consultant_sources(conn, seed_buyers(conn)["toronto-zoo"])
    assert history.import_history(conn, archive) == {"agency_solicitation": 6, "agency_bid": 15, "agency_award": 5}
    assert not rows(conn, "SELECT * FROM agency_solicitation WHERE native_ref LIKE '%76755.pdf#%'")
    query = """SELECT native_ref,supplier_name_raw,award_date,award_amount,report_url,staff_report_url
               FROM agency_award WHERE source='zoo_history' AND native_ref NOT LIKE 'RFP%' ORDER BY native_ref"""
    expected = [
        ("0063706", "Balind Architect Inc.", None, None, history._CAPITAL_2016, history._ORANGUTAN),
        ("PO0041449 PO0040952", "Mansfield Communications", None, None, history._OPERATING_2012, history._GOVERNANCE),
        ("PO0043345 PO0044164 PO0048324", "Meyers Norris Penny", None, None, history._OPERATING_2013, history._GOVERNANCE),
        ("PO0043620", "Schultz & Williams", None, None, history._OPERATING_2012, history._GOVERNANCE),
    ]
    assert rows(conn, query) == expected
    for _ in range(2):
        backfill_from_extraction(conn, "zoo")
        assert not any(history.import_history(conn, archive).values())
        assert rows(conn, query) == expected
        assert rows(conn, "SELECT COUNT(*) FROM agency_bid") == [(15,)]
        assert rows(conn, "SELECT native_ref,supplier_name_raw FROM agency_award WHERE source='zoo_board'") == [
            ("RFP 58 (2018-10)", "Zeidler Partnership Architects"),
        ]


@pytest.mark.parametrize("change", [
    "UPDATE background_pdf SET sha256='replacement' WHERE url LIKE '%76755.pdf'",
    "UPDATE agency_award SET supplier_name_raw='Another consultant' WHERE supplier_name_raw='Schultz & Williams'",
    "UPDATE agency_solicitation SET posted_date='2012-09-05' WHERE native_ref LIKE '%76755.pdf#3'",
    "INSERT INTO agency_solicitation (buyer_id,native_ref,source) "
    "SELECT DISTINCT buyer_id,'PO 0048324','another' FROM agency_award",
    "INSERT INTO agency_solicitation (buyer_id,native_ref,source) "
    "SELECT DISTINCT buyer_id,'po0063706','another' FROM agency_award",
])
def test_consultant_crosswalk_rejects_changed_evidence_and_individual_po_collisions(conn, archive, change):
    _consultant_sources(conn, seed_buyers(conn)["toronto-zoo"])
    conn.execute(change)
    before = conn.total_changes
    with pytest.raises(ValueError, match="Conflicting"):
        history.import_history(conn, archive)
    assert conn.total_changes == before

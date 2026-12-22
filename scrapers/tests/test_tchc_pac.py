"""Quarterly awards under delegated authority and previously reported orders."""

from decimal import Decimal
import hashlib
import json
import sqlite3

import pytest

from toronto_bids import cli, config
from toronto_bids.buyers import seed_buyers
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf, PortalListing
from toronto_bids.sources import tchc_pac as review
from toronto_bids.store import db


def _rows(conn, sql):
    return list(map(tuple, conn.execute(sql)))


def _money(amount):
    return Decimal(amount[1:].replace(",", ""))


@pytest.fixture
def staged(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    url, _ = review.tchc_votes.MINUTES[review.PACKET]
    content = b"%PDF-PAC Q3"
    digest = hashlib.sha256(content).hexdigest()
    monkeypatch.setitem(review.tchc_votes.MINUTES, review.PACKET, (url, digest))
    target = tmp_path / "agencies/tchc_votes" / (digest + ".pdf")
    target.parent.mkdir(parents=True)
    target.write_bytes(content)
    for report, digest in review.REPORTS.values():
        db.upsert_row(conn, BackgroundPdf(report, kind="agency_board", sha256=digest), overwrite=False)
    for url, ref, title, close, status, visibility in review.NOTICES.values():
        db.upsert_row(conn, PortalListing(
            buyer, url, ref, title + " ", status, closing_date=close, source="bonfire",
            buyer_label="Toronto Community Housing", result_notice=visibility,
        ), overwrite=False)
    db.upsert_row(conn, AgencySolicitation(
        buyer, "RFP 20123-PP", "Tenant Service Hub construction and changes under RFP 20123-PP",
        "awarded", source="tchc_board",
    ), overwrite=False)
    return buyer


def test_register_preserves_published_line_amounts_and_footer_difference():
    panel = review.COMMITTEE
    amounts = [row[5] for row in panel["single"]] + [row[2] for row in panel["hubs"]["sites"]]
    amounts += [panel["change"]["amount"]] + [row[2] for row in panel["excluded"]["orders"]]
    assert len(amounts) == 29
    assert sum(map(_money, amounts)) == _money(review.DATA["line_total"]) == Decimal("18321758.49")
    assert _money(review.DATA["footer"]) - _money(review.DATA["line_total"]) == Decimal("3000.01")


def test_individual_bids_and_lots_do_not_duplicate_annual_awards_or_hub_history(conn, tmp_path, staged):
    old = _rows(conn, "SELECT * FROM portal_listing")
    assert review.import_pac(conn, tmp_path) == {"agency_solicitation": 8, "agency_bid": 25, "agency_award": 22}
    assert _rows(conn, """
        SELECT count(*),count(bid_price_numeric),count(DISTINCT native_ref)
        FROM agency_bid WHERE source='tchc_pac' AND price_header='Total of Winning Bids (excl. taxes)'
        AND status='not_stated'
    """) == [(25, 25, 11)]
    assert _rows(conn, """
        SELECT count(*),count(DISTINCT lot),count(DISTINCT bidder_name_raw)
        FROM agency_bid WHERE native_ref='RFP 20123-PP' AND result_stage LIKE '%RFP 20123%'
    """) == [(15, 15, 9)]
    assert _rows(conn, "SELECT bidder_name_raw,bid_price FROM agency_bid WHERE lot='5 Wakunda Place'") == [
        ("CGI Constructors Inc.", "$576,449.57"),
    ]
    assert not _rows(conn, "SELECT * FROM agency_award WHERE lot='5 Wakunda Place'")
    assert _rows(conn, """
        SELECT bidder_name_raw,bid_price FROM agency_bid b JOIN portal_listing p
        ON b.native_ref=p.portal_url ORDER BY bidder_name_raw
    """) == [("Coreio Inc.", "$1,847,377.40"), ("M.D. Charlton Co. Ltd.", "$563,370.75"),
             ("Vista Security & Investigations Inc.", "$1,057,913.25")]
    assert _rows(conn, """
        SELECT native_ref FROM agency_solicitation WHERE portal_url IS NOT NULL ORDER BY 1
    """) == [("RFP 20033-PP",), ("RFP 20137-PP",), ("RFPQ 20147",)]
    assert _rows(conn, """
        SELECT native_ref,supplier_name_raw,award_amount,award_date FROM agency_award WHERE native_ref LIKE 'VAC%'
    """) == [("VAC 20376", "Pegasus Electric Company Ltd.", "$107,800.00", "2020-09-16")]
    assert not _rows(conn, "SELECT * FROM agency_bid WHERE native_ref LIKE 'VAC%'")
    assert _rows(conn, "SELECT count(*) FROM background_pdf WHERE kind='tchc_votes'") == [(1,)]
    before = conn.total_changes
    assert not any(review.import_pac(conn, tmp_path).values())
    assert before == conn.total_changes
    assert _rows(conn, "SELECT * FROM portal_listing") == old


@pytest.mark.parametrize("issue", [
    "missing_file", "changed_file", "wrong_receipt", "pending_source", "wrong_history", "missing_heading",
    "unsupported_title", "listed_previously", "same_number", "notice_change", "department_change", "absent_notice",
])
def test_q3_needs_its_original_evidence_and_existing_hub_context(conn, staged, tmp_path, issue):
    url, path, digest = next(review.documents(tmp_path))
    if issue == "missing_file":
        path.unlink()
    elif issue == "changed_file":
        path.write_bytes(b"%PDF-another document")
    elif issue == "wrong_receipt":
        db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
    elif issue == "pending_source":
        conn.execute("UPDATE background_pdf SET http_status=503 WHERE url=?", (review.REPORTS["hubs"][0],))
    elif issue == "wrong_history":
        conn.execute("UPDATE background_pdf SET sha256='other' WHERE url=?", (review.REPORTS["pegasus"][0],))
    elif issue == "missing_heading":
        conn.execute("DELETE FROM agency_solicitation")
    elif issue == "unsupported_title":
        conn.execute("UPDATE agency_solicitation SET title='Other work'")
    elif issue == "listed_previously":
        conn.execute("UPDATE agency_solicitation SET portal_url='https://example.com/other'")
    elif issue == "same_number":
        db.upsert_row(conn, PortalListing(
            staged, "https://example.com/other", "RFQ #20031", "Other", "Awarded", source="bonfire",
        ), overwrite=False)
    elif issue == "notice_change":
        conn.execute("UPDATE portal_listing SET closing_date='2020-01-01'")
    elif issue == "department_change":
        conn.execute("UPDATE portal_listing SET buyer_label='Toronto Seniors Housing'")
    else:
        conn.execute("DELETE FROM portal_listing WHERE portal_url=?", (review.NOTICES["20176"][0],))
    before = conn.total_changes
    with pytest.raises((ValueError, FileNotFoundError), match="TCHC"):
        review.import_pac(conn, tmp_path)
    assert conn.total_changes == before


@pytest.mark.parametrize("order", ["before", "after"])
def test_existing_register_and_subsequent_history_do_not_receive_repeated_awards(conn, staged, tmp_path, order):
    db.upsert_row(conn, AgencyAward(
        staged, "RFP 20123-PP", "Century Group Inc.", "$576,449.57", source="tchc_board",
        report_url=review.REPORTS["hubs"][0] + "#page=2", lot="Original contract, Centennial Apartments, 5 Wakunda Place",
    ), overwrite=False)
    item = next(item for item in review.tchc_awards.AWARDS if item["reference"] == "RFQ-20031")
    if order == "after":
        review.import_pac(conn, tmp_path)
    for award in review.tchc_awards._lines(staged, review.NOTICES["20031"][0], item, "tchc_awards"):
        db.upsert_row(conn, award, overwrite=False)
    review.import_pac(conn, tmp_path)
    assert _rows(conn, "SELECT count(*) FROM agency_award WHERE native_ref LIKE '%/30406'") == [(2,)]
    assert _rows(conn, "SELECT count(*) FROM agency_bid WHERE native_ref LIKE '%/30406'") == [(1,)]
    assert _rows(conn, "SELECT count(*) FROM agency_award WHERE award_amount_numeric=576449.57") == [(1,)]
    conn.execute("UPDATE agency_award SET award_amount='$1' WHERE native_ref LIKE '%/30406'")
    with pytest.raises(ValueError, match="Conflicting"):
        review.import_pac(conn, tmp_path)


@pytest.mark.parametrize("record", ["alias", "change", "bid", "price", "notice", "annual", "site"])
def test_duplicate_and_conflicting_facts_are_rejected_before_any_write(conn, staged, tmp_path, record):
    if record == "alias":
        row = AgencySolicitation(staged, "RFP#20033 - PP", "Another", source="tchc_board")
    elif record == "change":
        row = AgencyAward(staged, "CO-VAC-20376", "Other", source="tchc_history")
    elif record == "bid":
        row = AgencyBid(staged, "RFP 20123-PP", "Another", "$528,611.30", source="tchc_board")
    elif record == "price":
        row = AgencyAward(staged, "Other", "Pegasus Electric Company Ltd", "$107,800", source="tchc_board")
    elif record == "notice":
        row = AgencySolicitation(staged, "Other", "Another", portal_url=review.NOTICES["20137"][0])
    elif record == "annual":
        row = AgencyAward(staged, review.NOTICES["20031"][0], "Other", source="tchc_awards")
    else:
        row = AgencyAward(staged, "RFP 20123-PP", "Another", "$123", lot="10 Driftwood Court", source="tchc_board")
    db.upsert_row(conn, row, overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError, match="TCHC|Conflicting"):
        review.import_pac(conn, tmp_path)
    assert conn.total_changes == before


def test_unrelated_equal_price_and_vac_number_are_preserved(conn, staged, tmp_path):
    db.upsert_row(conn, AgencyAward(
        staged, "VAC 20033", "Other vendor", "$107,800.00", source="tchc_board",
    ), overwrite=False)
    review.import_pac(conn, tmp_path)
    assert _rows(conn, """
        SELECT native_ref,award_amount FROM agency_award WHERE award_amount_numeric=107800 ORDER BY native_ref
    """) == [("VAC 20033", "$107,800.00"), ("VAC 20376", "$107,800.00")]


def test_q3_never_partially_publishes_a_packet(conn, staged, tmp_path):
    conn.execute("""
        CREATE TRIGGER failed_last_order BEFORE INSERT ON agency_award WHEN NEW.native_ref='VAC 20376'
        BEGIN SELECT RAISE(ABORT,'failed change'); END
    """)
    with pytest.raises(sqlite3.IntegrityError, match="failed change"):
        review.import_pac(conn, tmp_path)
    assert not _rows(conn, "SELECT * FROM background_pdf WHERE kind='tchc_votes'")
    assert not _rows(conn, "SELECT * FROM agency_solicitation WHERE source='tchc_pac'")
    assert not _rows(conn, "SELECT * FROM agency_bid")
    assert not _rows(conn, "SELECT * FROM agency_award")


def test_pac_cli_reuses_original_minutes_and_resolves_suppliers(conn, staged, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "bids.sqlite")
    url, path, digest = next(review.documents(tmp_path))
    db.upsert_row(conn, BackgroundPdf(url, kind="tchc_votes", sha256=digest, local_path="/old"), overwrite=False)
    conn.commit()
    with db.connect(config.DB_PATH) as archive:
        conn.backup(archive)
    command = ["import-reviewed", "tchc-pac"]
    assert cli.main(command) == 0
    assert json.loads(capsys.readouterr().out) == {"agency_solicitation": 8, "agency_bid": 25, "agency_award": 22}
    with db.connect(config.DB_PATH) as archive:
        assert _rows(archive, "SELECT count(supplier_id) FROM agency_award") == [(22,)]
        assert _rows(archive, "SELECT count(supplier_id) FROM agency_bid") == [(25,)]
        assert _rows(archive, "SELECT local_path FROM background_pdf WHERE kind='tchc_votes'") == [("/old",)]
    assert cli.main(command) == 0
    assert not any(json.loads(capsys.readouterr().out).values())
    path.unlink()
    assert cli.main(command) == 1
    assert "Missing TCHC minutes" in capsys.readouterr().err

"""Reviewed Housing contract and order identities from City consulting expenditures."""

import hashlib
import json
import sqlite3

import pytest

from toronto_bids import cli, config, extraction
from toronto_bids.buyers import seed_buyers
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf, PortalListing
from toronto_bids.sources import tchc_consulting as review
from toronto_bids.store import db


@pytest.fixture
def staged(conn, tmp_path, monkeypatch):
    for files, folder, suffix in (
        (review.WORKBOOKS, "consulting", ".xlsx"), (review.PACKAGES, "tshc", ".pdf"),
    ):
        target = tmp_path / "agencies" / folder
        target.mkdir(parents=True)
        for key, (url, _, *pages) in files.items():
            content = (b"PK" if suffix == ".xlsx" else b"%PDF-") + url.encode()
            digest = hashlib.sha256(content).hexdigest()
            monkeypatch.setitem(files, key, (url, digest, *pages))
            (target / (digest + suffix)).write_bytes(content)
    return seed_buyers(conn)["toronto-community-housing"]


def _notice(buyer):
    url, ref, title, close = review.NOTICES["304754"]
    return PortalListing(buyer, url, ref, title, "Awarded", closing_date=close, source="bonfire",
                         buyer_label="Toronto Community Housing", result_notice="public_award")


def test_distinct_buyers_suppliers_and_extensions_without_expenditure_as_price(conn, tmp_path, staged):
    db.upsert_row(conn, _notice(staged), overwrite=False)
    assert review.import_orders(conn, tmp_path) == {"agency_solicitation": 42, "agency_award": 42}
    assert dict(conn.execute("SELECT source, count(*) FROM agency_award GROUP BY source")) == {
        "tchc_consulting": 34, "tshc_consulting": 8,
    }
    facts = {r["native_ref"]: r for r in conn.execute("""
        SELECT a.*, s.title, s.portal_url FROM agency_award a JOIN agency_solicitation s
        USING (buyer_id, native_ref, source)
    """)}
    assert len(facts) == 42
    assert all(r["buyer_id"] == staged and r["award_amount"] is r["award_amount_numeric"] is r["award_date"] is None
               and r["report_url"].endswith(".xlsx") for r in facts.values())
    assert not list(conn.execute("SELECT * FROM agency_bid"))
    assert {k for k, r in facts.items() if r["portal_url"]} == {"304754"}
    assert facts["304754"]["portal_url"].endswith("/72278")
    assert facts["304754"]["supplier_name_raw"] == "Ernst & Young LLP"
    assert "extension" in facts["304754"]["title"].lower()
    assert "RFQ 250135" in facts["316690"]["title"] and facts["316690"]["supplier_name_raw"] == "Deloitte LLP"
    assert facts["802369"]["supplier_name_raw"] == "WSP Canada Inc."
    assert "Regent Park" in facts["802369"]["title"]
    assert "Inclusion Survey" in facts["295629"]["title"]
    assert facts["295629"]["source"] == "tchc_consulting"
    assert facts["287914"]["supplier_name_raw"] == facts["308581"]["supplier_name_raw"] == "MNP LLP"
    assert "risk management" in facts["287914"]["title"]
    assert "RFS 24-002" in facts["308581"]["title"] and "extension" in facts["308581"]["title"]
    assert {k: r["staff_report_url"] for k, r in facts.items() if r["staff_report_url"]} == {
        key: item[0] for key, item in review.PACKAGES.items()
    }
    assert not {"802369-4", "318164", "266197", "268241", "272064", "283172", "301398"} & facts.keys()
    assert dict(conn.execute("SELECT kind,count(*) FROM background_pdf GROUP BY kind")) == {
        "city_consulting": 4, "tshc_board": 2,
    }
    for clause in extraction.CORPORA.values():
        assert not list(conn.execute(f"SELECT url FROM background_pdf WHERE {clause}"))
    before = conn.total_changes
    assert review.import_orders(conn, tmp_path) == {"agency_solicitation": 0, "agency_award": 0}
    assert conn.total_changes == before


def test_preserve_existing_receipts_and_only_upgrade_missing_confirmed_link(conn, tmp_path, staged):
    for url, path, digest in review.documents(tmp_path):
        kind = "zoo_consulting" if path.suffix == ".xlsx" else "tshc_board"
        db.upsert_row(conn, BackgroundPdf(url, kind=kind, sha256=digest, local_path="/untrusted"), overwrite=False)
    before = list(conn.execute("SELECT * FROM background_pdf ORDER BY url"))
    review.import_orders(conn, tmp_path)
    row = conn.execute("SELECT id,portal_url FROM agency_solicitation WHERE native_ref='304754'").fetchone()
    assert row[1] is None
    db.upsert_row(conn, _notice(staged), overwrite=False)
    changed = conn.total_changes
    assert not any(review.import_orders(conn, tmp_path).values())
    assert conn.total_changes == changed + 1
    assert conn.execute("SELECT portal_url FROM agency_solicitation WHERE id=?", (row[0],)).fetchone()[0].endswith("/72278")
    assert list(conn.execute("SELECT * FROM background_pdf ORDER BY url")) == before
    conn.execute("DELETE FROM portal_listing")
    with pytest.raises(ValueError, match="Conflicting"):
        review.import_orders(conn, tmp_path)


@pytest.mark.parametrize("failure", [
    "changed_worksheet", "changed_board", "conflicting_receipt", "changed_department", "reissued",
    "wrong_closing", "wrong_result", "bid", "supplier", "stale", "prior_scope", "same_url",
    "RFQ #250135", "RFS 24-002", "RFP23234", "PO00287600 / PO 287914", "Purchase order no. 00308581",
    "802369-4", "316690",
])
def test_no_overlapping_housing_facts_or_conflicting_links(conn, tmp_path, staged, failure):
    notice = _notice(staged)
    db.upsert_row(conn, notice, overwrite=False)
    if failure.startswith("changed_") and failure != "changed_department":
        suffix = ".xlsx" if failure.endswith("worksheet") else ".pdf"
        next(path for _, path, _ in review.documents(tmp_path) if path.suffix == suffix).write_bytes(b"changed")
    elif failure == "conflicting_receipt":
        url = review.PACKAGES["287914"][0]
        db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256="other"), overwrite=False)
    elif failure == "changed_department":
        conn.execute("UPDATE portal_listing SET buyer_label='Toronto Seniors Housing'")
    elif failure == "wrong_closing":
        conn.execute("UPDATE portal_listing SET closing_date='2025-01-03'")
    elif failure == "wrong_result":
        conn.execute("UPDATE portal_listing SET status='Cancelled'")
    elif failure == "reissued":
        db.upsert_row(conn, PortalListing(staged, notice.portal_url + "9", "RFP #23234"), overwrite=False)
    elif failure == "bid":
        db.upsert_row(conn, AgencyBid(staged, "304754", "Ernst & Young LLP", source="other"), overwrite=False)
    elif failure == "supplier":
        db.upsert_row(conn, AgencyAward(staged, "316690", "Other", source="other"), overwrite=False)
    elif failure == "stale":
        db.upsert_row(conn, AgencyAward(staged, "old", "Other", source="tshc_consulting"), overwrite=False)
    elif failure == "prior_scope":
        db.upsert_row(conn, AgencySolicitation(staged, "previous", "Air quality testing", source="other"), overwrite=False)
        db.upsert_row(conn, AgencyAward(staged, "previous", "TS Environmental Services", source="other"), overwrite=False)
    elif failure == "same_url":
        db.upsert_row(conn, AgencySolicitation(staged, "previous", portal_url=notice.portal_url, source="other"),
                      overwrite=False)
    else:
        db.upsert_row(conn, AgencySolicitation(staged, failure, source="other"), overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError):
        review.import_orders(conn, tmp_path)
    assert conn.total_changes == before


def test_import_rolls_back_receipts_and_rows_on_late_failure(conn, tmp_path, staged):
    conn.execute("""
        CREATE TRIGGER fail_order BEFORE INSERT ON agency_award WHEN new.native_ref='308581'
        BEGIN SELECT RAISE(ABORT,'late error'); END
    """)
    with pytest.raises(sqlite3.IntegrityError, match="late error"):
        review.import_orders(conn, tmp_path)
    for table in ("agency_solicitation", "agency_award", "background_pdf"):
        assert not list(conn.execute(f"SELECT * FROM {table}"))


def test_housing_consulting_cli_binds_supplier_ids_and_rechecks_evidence(staged, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "bids.sqlite")
    command = ["import-reviewed", "housing-consulting"]
    assert cli.main(command) == 0
    assert json.loads(capsys.readouterr().out) == {"agency_solicitation": 42, "agency_award": 42}
    with db.connect(config.DB_PATH) as conn:
        assert tuple(conn.execute("SELECT count(*), count(supplier_id) FROM agency_award").fetchone()) == (42, 42)
    assert cli.main(command) == 0
    assert not any(json.loads(capsys.readouterr().out).values())
    next(p for _, p, _ in review.documents(tmp_path) if p.suffix == ".xlsx").write_bytes(b"changed")
    assert cli.main(command) == 1
    assert "hash mismatch" in capsys.readouterr().err


def test_missing_department_only_defers_the_order_link(conn, tmp_path, staged):
    db.upsert_row(conn, _notice(staged), overwrite=False)
    conn.execute("UPDATE portal_listing SET buyer_label=NULL")
    assert review.import_orders(conn, tmp_path) == {"agency_solicitation": 42, "agency_award": 42}
    assert not list(conn.execute("SELECT * FROM agency_solicitation WHERE portal_url IS NOT NULL"))
    conn.execute("UPDATE portal_listing SET buyer_label='Toronto Community Housing'")
    assert not any(review.import_orders(conn, tmp_path).values())
    url, = conn.execute("SELECT portal_url FROM agency_solicitation WHERE native_ref='304754'").fetchone()
    assert url == _notice(staged).portal_url

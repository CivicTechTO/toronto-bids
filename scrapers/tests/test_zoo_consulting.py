"""Only documented Toronto Zoo consulting orders belong in this supplemental register."""

import hashlib
import json
import sqlite3

import pytest

from toronto_bids import cli, config, extraction
from toronto_bids.buyers import seed_buyers
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, Award, BackgroundPdf, PortalListing
from toronto_bids.sources import zoo_board, zoo_consulting as review
from toronto_bids.store import db


@pytest.fixture
def files(tmp_path, monkeypatch):
    folder = tmp_path / "agencies/zoo"
    folder.mkdir(parents=True)
    for key, (url, _) in review.FILES.items():
        suffix = ".xlsx" if url.endswith(".xlsx") else ".pdf"
        data = (b"PK\x03\x04" if suffix == ".xlsx" else b"%PDF-") + url.encode()
        digest = hashlib.sha256(data).hexdigest()
        monkeypatch.setitem(review.FILES, key, (url, digest))
        (folder / (digest + suffix)).write_bytes(data)
    return tmp_path


def _notices(conn, buyer):
    for url, ref, title, posted, closed in review.NOTICES.values():
        db.upsert_row(conn, PortalListing(
            buyer, url, ref, title, "Awarded", posted, closed, source="bids_tenders",
        ), overwrite=False)


@pytest.fixture
def archive(conn, files):
    buyer = seed_buyers(conn)["toronto-zoo"]
    for url, digest in review.BOARD.values():
        db.upsert_row(conn, BackgroundPdf(url, sha256=digest, kind="agency_board"), overwrite=False)
    _notices(conn, buyer)
    return buyer, files


def test_registers_are_verified_before_import_and_excluded_from_capture_and_extraction(conn, files, monkeypatch):
    seed_buyers(conn)
    assert review.import_orders(conn, files) == {"agency_solicitation": 43, "agency_award": 43}
    receipts = list(conn.execute("SELECT * FROM background_pdf"))
    assert len(receipts) == 11
    assert all(r["kind"] == ("city_consulting" if r["url"].endswith(".xlsx") else "zoo_consulting")
               and r["text"] is None for r in receipts)
    assert {(r["url"], r["local_path"], r["sha256"]) for r in receipts} == {
        (url, str(path), digest) for url, path, digest in review.documents(files)
    }
    assert sum(r["url"].endswith(".xlsx") and r["local_path"].endswith(".xlsx") for r in receipts) == 5
    for clause in extraction.CORPORA.values():
        assert not list(conn.execute(f"SELECT * FROM background_pdf WHERE {clause}"))
    monkeypatch.setattr(config, "ZOO_REPORTS_DIR", files / "agencies/zoo")
    assert zoo_board.download_zoo_reports(conn, None, {}) == 0
    assert extraction.extract_corpus(conn, "zoo", client=None, classifier=None)["total"] == 0
    assert not list(conn.execute("SELECT * FROM extraction_cache"))


def test_workbooks_are_shared_without_rewriting_legacy_receipts(conn, files):
    seed_buyers(conn)
    books = [(url, path, sha) for url, path, sha in review.documents(files) if path.suffix == ".xlsx"]
    shared = files / "agencies/consulting"
    shared.mkdir()
    for url, old, digest in books:
        old.replace(shared / old.name)
    for kind, (url, old, digest) in zip(("city_consulting", "zoo_consulting"), books):
        db.upsert_row(conn, BackgroundPdf(url, kind=kind, sha256=digest), overwrite=False)
    before = list(conn.execute("SELECT * FROM background_pdf ORDER BY url"))
    assert review.import_orders(conn, files) == {"agency_solicitation": 43, "agency_award": 43}
    for row in before:
        assert conn.execute("SELECT * FROM background_pdf WHERE url=?", (row["url"],)).fetchone() == row
    assert dict(conn.execute("SELECT kind,count(*) FROM background_pdf GROUP BY kind")) == {
        "zoo_consulting": 7, "city_consulting": 4,
    }
    assert all(path.parent == shared for _, path, _ in review.documents(files) if path.suffix == ".xlsx")
    before = conn.total_changes
    assert not any(review.import_orders(conn, files).values())
    assert conn.total_changes == before


def test_wrong_shared_file_does_not_fall_back_to_valid_legacy_copy(conn, files):
    seed_buyers(conn)
    url, old, digest = next(x for x in review.documents(files) if x[1].suffix == ".xlsx")
    shared = files / "agencies/consulting"
    shared.mkdir()
    (shared / old.name).write_bytes(b"changed")
    with pytest.raises(ValueError, match="hash mismatch"):
        review.import_orders(conn, files)
    assert not list(conn.execute("SELECT * FROM background_pdf"))


@pytest.mark.parametrize("column", ["sha256", "reference", "document_number", "text", "kind"])
def test_workbook_cannot_replace_a_different_source(conn, files, column):
    seed_buyers(conn)
    url, path, digest = next(x for x in review.documents(files) if x[1].suffix == ".xlsx")
    fields = dict(kind="city_consulting", sha256=digest)
    fields[column] = "unrelated"
    db.upsert_row(conn, BackgroundPdf(url, **fields), overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError, match="Conflicting"):
        review.import_orders(conn, files)
    assert conn.total_changes == before


def test_consulting_orders_preserve_groups_scope_and_sourced_names_without_implying_bids_or_award_totals(conn, archive):
    buyer, root = archive
    assert review.import_orders(conn, root) == {"agency_solicitation": 45, "agency_award": 45}
    facts = {r["native_ref"]: r for r in conn.execute("""
        SELECT a.*,s.title FROM agency_award a JOIN agency_solicitation s USING(buyer_id,native_ref)
        WHERE a.source='zoo_consulting' AND s.source=a.source
    """)}
    assert len(facts) == 45
    assert all(r["buyer_id"] == buyer and r["award_amount"] is r["award_amount_numeric"] is r["award_date"] is None
               for r in facts.values())
    assert not list(conn.execute("SELECT * FROM agency_bid"))
    assert facts["PO0079301"]["supplier_name_raw"] == "WSP Canada Group Ltd."
    assert facts["PO0079301"]["report_url"].endswith("backgroundfile-157704.pdf")
    assert facts["PO0076278"]["supplier_name_raw"] == "Julius Horvath Architect Inc"
    assert facts["PO0076278"]["report_url"].endswith("2024-consulting-database-xlsx.xlsx")
    assert facts["PO0071197, PO0072982, PO0074219"]["supplier_name_raw"] == "IRC Building Sciences Group Inc."
    assert facts["PO0077324"]["staff_report_url"].endswith("backgroundfile-145416.pdf")
    assert facts["PO0084394"]["staff_report_url"].endswith("backgroundfile-221853.pdf")
    assert "roof" in facts["PO0082828"]["title"].lower()
    assert {facts[p]["title"].split()[-1] for p in ("PO0074700", "PO0077421")} == {"2018", "2019"}
    assert {"PO0072982", "PO0074219", "PO0084310", "PO0075469", "PO0078537", "PO113313"}.isdisjoint(facts)
    before = conn.total_changes
    assert review.import_orders(conn, root) == {"agency_solicitation": 0, "agency_award": 0}
    assert conn.total_changes == before


def test_earlier_red_panda_and_later_orangutan_design_remain_distinct_even_with_same_firm(conn, archive):
    buyer, root = archive
    prior = review.NOTICES["red-panda"][0]
    db.upsert_row(conn, AgencySolicitation(
        buyer, "RFP38", "Design Consulting and Construction Contract Administration for Red Panda Habitat Project",
        status="awarded", portal_url=prior, source="zoo_board",
    ), overwrite=False)
    db.upsert_row(conn, AgencyAward(
        buyer, "RFP38", "Coolearth Architecture Inc.", award_date="2023-11-14", source="zoo_board",
    ), overwrite=False)
    review.import_orders(conn, root)
    links = dict(conn.execute("""
        SELECT native_ref,portal_url FROM agency_solicitation WHERE portal_url IS NOT NULL
    """))
    assert links == {"RFP38": prior, "PO117284": review.NOTICES["PO117284"][0],
                     "PO113017": review.NOTICES["PO113017"][0]}
    by_ref = {r["native_ref"]: r for r in conn.execute("SELECT * FROM agency_solicitation")}
    assert "orangutan" in by_ref["PO117284"]["title"]
    assert "coaching" in by_ref["PO113017"]["title"] and "gorilla" in by_ref["PO113599"]["title"]
    assert by_ref["PO113599"]["portal_url"] is None
    assert all(r["posted_date"] is r["closing_date"] is None for r in by_ref.values())


def test_notices_arriving_later_can_only_attach_to_the_exact_order(conn, files):
    buyer = seed_buyers(conn)["toronto-zoo"]
    review.import_orders(conn, files)
    query = "SELECT id, first_seen, portal_url FROM agency_solicitation WHERE native_ref='PO117284'"
    old, = conn.execute(query)
    assert old["portal_url"] is None
    _notices(conn, buyer)
    review.import_orders(conn, files)
    new, = conn.execute(query)
    assert tuple(new) == (*old[:2], review.NOTICES["PO117284"][0])
    conn.execute("DELETE FROM portal_listing WHERE portal_url=?", (new["portal_url"],))
    with pytest.raises(ValueError, match="Conflicting"):
        review.import_orders(conn, files)
    held, = conn.execute(query)
    assert held == new


@pytest.mark.parametrize("change", [
    "missing workbook", "wrong worksheet", "wrong PDF", "pending", "wrong role", "missing Board",
    "missing order", "other PO format", "PO fragment", "City award", "bid", "changed amount", "other source",
    "repost", "changed title", "changed date", "changed red panda", "conflicting supplier", "link claimed",
    "purchase order", "printed alias", "same engagement", "changed Board", "alternate listing number",
])
def test_changed_or_ambiguous_proof_rejects_the_whole_import(conn, archive, change):
    buyer, root = archive
    first = change in ("pending", "wrong role", "missing Board", "changed amount", "missing order")
    if first:
        review.import_orders(conn, root)
    if change in ("missing workbook", "wrong worksheet", "wrong PDF"):
        suffix = ".pdf" if change == "wrong PDF" else ".xlsx"
        path = next(p for _, p, _ in review.documents(root) if p.suffix == suffix)
        if change == "missing workbook":
            path.unlink()
        else:
            path.write_bytes(b"changed")
    elif change == "pending":
        conn.execute("UPDATE background_pdf SET http_status=503 WHERE kind='city_consulting' AND url LIKE '%.xlsx'")
    elif change == "wrong role":
        conn.execute("UPDATE background_pdf SET kind='agency_board' WHERE url LIKE '%.xlsx'")
    elif change == "missing Board":
        conn.execute("DELETE FROM background_pdf WHERE url LIKE '%145416.pdf'")
    elif change == "missing order":
        conn.execute("UPDATE agency_award SET native_ref='unknown' WHERE native_ref='PO0079301'")
    elif change == "other PO format":
        db.upsert_row(conn, AgencyAward(buyer, "PO 79301", "WSP"), overwrite=False)
    elif change == "PO fragment":
        db.upsert_row(conn, AgencyAward(buyer, "0072982", "IRC"), overwrite=False)
    elif change == "purchase order":
        db.upsert_row(conn, AgencyAward(buyer, "Purchase Order No. 79301", "WSP"), overwrite=False)
    elif change == "printed alias":
        db.upsert_row(conn, AgencyAward(buyer, "RFP No. 26", "Mimeri Investments Ltd"), overwrite=False)
    elif change == "same engagement":
        db.upsert_row(conn, AgencySolicitation(
            buyer, "OTHER", "WASHROOM RENOVATION DESIGN PLANNING", source="zoo_board",
        ), overwrite=False)
        db.upsert_row(conn, AgencyAward(
            buyer, "OTHER", "Julius Horvath Architect Inc.", source="zoo_board",
        ), overwrite=False)
    elif change == "changed Board":
        conn.execute("UPDATE background_pdf SET sha256='replaced' WHERE url LIKE '%221853.pdf'")
    elif change == "alternate listing number":
        db.upsert_row(conn, PortalListing(
            buyer, "https://example.com/second", "RFP 52", review.NOTICES["PO113017"][2], source="bids_tenders",
        ), overwrite=False)
    elif change == "City award":
        db.upsert_row(conn, Award("0076278", "Julius Horvath"), overwrite=False)
    elif change == "bid":
        db.upsert_row(conn, AgencyBid(buyer, "PO113017", "Consultant"), overwrite=False)
    elif change == "changed amount":
        conn.execute("UPDATE agency_award SET award_amount='$78,115' WHERE native_ref='PO0077324'")
    elif change == "other source":
        db.upsert_row(conn, AgencyAward(
            buyer, "OTHER", "TSS Building Science Inc", report_url=review.FILES["2025"][0],
        ), overwrite=False)
    elif change == "repost":
        db.upsert_row(conn, PortalListing(
            buyer, "https://example.com/repost", "RFP #38", "Second posting", source="bids_tenders",
        ), overwrite=False)
    elif change in ("changed title", "changed date", "changed red panda"):
        field = "closing_date" if change == "changed date" else "title"
        key = "red-panda" if change == "changed red panda" else "PO117284"
        conn.execute(f"UPDATE portal_listing SET {field}='different' WHERE portal_url=?", (review.NOTICES[key][0],))
    elif change == "conflicting supplier":
        db.upsert_row(conn, AgencyAward(buyer, "RFP 26", "Different consultant"), overwrite=False)
    elif change == "link claimed":
        db.upsert_row(conn, AgencySolicitation(
            buyer, "OTHER", portal_url=review.NOTICES["PO113017"][0],
        ), overwrite=False)
    before = conn.total_changes
    with pytest.raises((ValueError, FileNotFoundError)):
        review.import_orders(conn, root)
    assert conn.total_changes == before


def test_failed_insert_preserves_the_enclosing_transaction_and_prior_data(conn, archive):
    buyer, root = archive
    db.upsert_row(conn, AgencySolicitation(buyer, "OTHER", source="zoo_board"), overwrite=False)
    conn.execute("""
        CREATE TEMP TRIGGER fail_order BEFORE INSERT ON agency_award
        WHEN new.native_ref='PO113017' BEGIN SELECT RAISE(ABORT,'unavailable'); END
    """)
    with pytest.raises(sqlite3.IntegrityError):
        review.import_orders(conn, root)
    assert conn.in_transaction and len(list(conn.execute("SELECT * FROM background_pdf"))) == 2
    assert not list(conn.execute("SELECT * FROM agency_award"))
    assert list(map(tuple, conn.execute("SELECT native_ref FROM agency_solicitation"))) == [("OTHER",)]


def test_zoo_consulting_cli_checks_all_held_files_and_links_supplier_ids(files, monkeypatch, capsys):
    monkeypatch.setattr(config, "DATA_DIR", files)
    monkeypatch.setattr(config, "DB_PATH", files / "bids.sqlite")
    command = ["import-reviewed", "zoo-consulting"]
    assert cli.main(command) == 0
    assert json.loads(capsys.readouterr().out) == {"agency_solicitation": 43, "agency_award": 43}
    with db.connect(config.DB_PATH) as conn:
        assert tuple(conn.execute("SELECT count(*), count(supplier_id) FROM agency_award").fetchone()) == (43, 43)
    assert cli.main(command) == 0
    assert not any(json.loads(capsys.readouterr().out).values())
    next(p for _, p, _ in review.documents(files) if p.suffix == ".xlsx").write_bytes(b"changed workbook")
    assert cli.main(command) == 1
    assert "hash mismatch" in capsys.readouterr().err

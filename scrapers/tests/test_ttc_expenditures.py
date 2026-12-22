"""The TTC's management reports distinguish actual contract IDs from issued orders."""

import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import AgencyAward, AgencyBid, BackgroundPdf, PortalListing
from toronto_bids.sources import ttc_confirmations, ttc_expenditures as expenditures, ttc_review
from toronto_bids.store import db


@pytest.fixture
def staged(conn, tmp_path, monkeypatch):
    seed_buyers(conn)
    review = expenditures.reports()
    assert len(set(expenditures.documents(review))) == len(review) == 12
    root = tmp_path / "agencies/ttc_history/documents"
    root.mkdir(parents=True)
    for item in review:
        pages = [["These were " + item["approval"]]]
        passages = []
        for field in ("contracts", "orders"):
            for page, first, last, ref, name, amount, scope in item.get(field, []):
                while len(pages) < page:
                    header = "PURCHASE VENDOR DESCRIPTION VALUE ORDER NO."
                    pages.append([header])
                lines = pages[page - 1]
                assert len(lines) < first
                lines.extend([""] * (last - len(lines)))
                alias = item.get("order_numbers", {}).get(ref, "")
                line = f"{ref} {name} {scope} {amount or alias}"
                if field == "contracts":
                    line = "Contract " + line
                if ref == "PM1803000":
                    line += " UPSET LIMIT Single Source"
                if ref == "PM1835000":
                    line += " USPET LIMIT Single Source"
                if ref == "PC0053605":
                    line += " UPSET with terms LIMIT Sole Source"
                lines[first - 1] = line
                lines[last - 1] += " End"
                passages.append(line + " End")
        text = "\f".join("\n".join(p) for p in pages)
        body = b"%PDF-test " + text.encode()
        item["sha256"] = hashlib.sha256(body).hexdigest()
        (root / (item["sha256"] + ".pdf")).write_bytes(body)
        item["review"] = ttc_confirmations.fingerprint(item, passages)
        db.upsert_row(conn, BackgroundPdf(
            item["url"], kind="ttc_archive_document", sha256=item["sha256"], text=text,
        ), overwrite=False)
    monkeypatch.setattr(expenditures, "reports", lambda: review)
    return tmp_path


def test_issued_orders_have_separate_headings_and_no_competitor_or_date_inference(conn, staged):
    assert expenditures.import_history(conn, staged) == {"agency_solicitation": 91, "agency_award": 91}
    assert not conn.execute("SELECT 1 FROM agency_bid").fetchone()
    assert not conn.execute("""
        SELECT 1 FROM agency_award a LEFT JOIN agency_solicitation s USING (buyer_id, native_ref)
        WHERE s.id IS NULL OR s.source<>'ttc_expenditures' OR a.source<>s.source OR s.status<>'awarded'
           OR a.award_date IS NOT NULL OR a.publication_date IS NOT NULL OR s.portal_url IS NOT NULL
           OR a.report_url NOT LIKE '%#page=%'
    """).fetchone()
    assert conn.execute("""
        SELECT count(*) FROM agency_solicitation
        WHERE native_ref LIKE 'PO %' AND title LIKE 'Purchase order %'
    """).fetchone()[0] == 83
    assert list(map(tuple, conn.execute("""
        SELECT native_ref, supplier_name_raw, award_amount_numeric FROM agency_award
        WHERE native_ref NOT LIKE 'PO %' ORDER BY native_ref
    """))) == [
        ("D8-18", "Triumph Roofing & Sheet Metal", 1740607.77),
        ("G35-23", "Bomben Plumbing & Heating Ltd.", None),
        ("G60-167", "T.A.C. Controls & Automation", 1239000),
        ("G60-185", "Servocraft Ltd.", 1180000),
        ("G60-194A", "Cosar General Contracting", 2500000),
        ("G60-194B", "The State Group", 2500000),
        ("M60-76", "Elite Construction Inc.", 1491000),
        ("X85-4", "M. Naqvi and Associates Inc.", None),
    ]
    assert list(map(tuple, conn.execute("""
        SELECT native_ref, lot FROM agency_award WHERE award_amount IS NULL ORDER BY native_ref
    """))) == [
        ("G35-23", "PO C11PF05706, amount unavailable"),
        ("X85-4", "PO C11PK05760, amount unavailable"),
    ]
    assert list(map(tuple, conn.execute("""
        SELECT native_ref, supplier_name_raw, lot FROM agency_award
        WHERE award_amount_numeric=1700000 ORDER BY native_ref
    """))) == [
        ("PO PM1803000", "Vapor Rail Inc.", "Upset limit, single source"),
        ("PO PM1835000", "Bombardier Transportation Canada Inc.", "Upset limit, single source"),
    ]
    assert conn.execute(
        "SELECT lot FROM agency_award WHERE native_ref='PO PC0053605'"
    ).fetchone()[0] == "Upset limit, sole source"
    build_supplier_dimension(conn)
    before = conn.total_changes
    assert expenditures.import_history(conn, staged) == {"agency_solicitation": 0, "agency_award": 0}
    assert conn.total_changes == before
    conn.execute("DELETE FROM agency_award WHERE native_ref='PO PM1803000'")
    assert expenditures.import_history(conn, staged) == {"agency_solicitation": 0, "agency_award": 1}


@pytest.mark.parametrize("change", [
    "pdf", "unavailable", "approval", "price", "changed supplier", "wrong role", "moved row",
    "changed award", "renamed order", "removed report",
])
def test_changed_ledger_or_projection_blocks_the_whole_batch(conn, staged, change):
    review = expenditures.reports()
    item = review[-1]
    if change in ("changed award", "renamed order", "removed report"):
        expenditures.import_history(conn, staged)
        conn.execute("DELETE FROM agency_award WHERE native_ref='D8-18'")
    if change == "pdf":
        (staged / "agencies/ttc_history/documents" / (item["sha256"] + ".pdf")).write_bytes(b"changed")
    elif change == "unavailable":
        conn.execute("UPDATE background_pdf SET http_status=404 WHERE url=?", (item["url"],))
    elif change == "approval":
        conn.execute("UPDATE background_pdf SET text=replace(text,'approved','recommended')")
    elif change == "price":
        conn.execute("UPDATE background_pdf SET text=replace(text,'$130,000.00','$131,000.00')")
    elif change == "changed supplier":
        item["orders"][0][4] = "Unknown"
    elif change == "wrong role":
        item["contracts"] = item.pop("orders")
    elif change == "moved row":
        item["orders"][0][0] = 100
    elif change == "changed award":
        conn.execute("UPDATE agency_award SET award_amount=NULL WHERE native_ref='PO PC41923'")
    elif change == "renamed order":
        conn.execute("UPDATE agency_solicitation SET title='Tender' WHERE native_ref='PO PC41923'")
    else:
        review.pop()
    before = conn.total_changes
    with pytest.raises(ValueError):
        expenditures.import_history(conn, staged)
    assert conn.total_changes == before


@pytest.mark.parametrize("overlap", [
    "award", "bid", "listing", "title", "cancellation", "substitution", "alias", "cancelled alias",
])
def test_duplicate_or_superseded_orders_must_be_reviewed(conn, staged, overlap):
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-transit-commission'").fetchone()[0]
    if overlap == "award":
        row = AgencyAward(buyer, "Earlier", "Vapor Rail Incorporated", "$1,700,000", source="ttc_board")
    elif overlap == "bid":
        row = AgencyBid(buyer, "PM1803000", "Another bidder", source="merx")
    elif overlap == "alias":
        row = AgencyAward(buyer, "PO C11PF05706", "Bomben Plumbing & Heating", source="merx")
    elif overlap == "listing":
        row = PortalListing(buyer, "https://example.org/listing", "G60 – 194A")
    elif overlap == "title":
        row = PortalListing(buyer, "https://example.org/listing", "n/a", "Contract G60-167 awarded")
    else:
        message = "cancelled G60-194A" if overlap == "cancellation" else "PM1803000 was superseded"
        if overlap == "cancelled alias":
            message = "Order C11PK05760 was cancelled"
        row = BackgroundPdf(ttc_review.BOARD + "following.pdf", text=message, kind="ttc_archive_report")
    db.upsert_row(conn, row, overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError, match="Possible"):
        expenditures.import_history(conn, staged)
    assert conn.total_changes == before

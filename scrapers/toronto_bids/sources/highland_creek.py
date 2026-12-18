"""Reviewed panel receipt for Highland Creek, tender 213-2019 (#164)."""

from pathlib import Path

from toronto_bids.models import Bid
from toronto_bids.sources.reviewed import missing_rows, verify_pdf
from toronto_bids.store import db

REPORT = "https://www.toronto.ca/legdocs/mmis/2020/ba/bgrd/backgroundfile-147737.pdf"
SHA256 = "96c22246b0b79dfa03885f4e770b49475c695a32d691799e41b38b28f3fc9d36"
_DOC, _REF = "2132019000", "2020.BA84.6"

# Table 2, page 2. * marks corrected prices, ** a non-compliant bid.
_BIDS = (
    ("Varcon Construction Corporation", "$11,856,897.90**"),
    ("Clearway Construction Inc.", "$14,363,882.00*"),
    ("Kenaidan Contracting Ltd.", "$14,984,245.32"),
    ("McNally Construction Inc.", "$15,232,400.00"),
    ("Bennett Mechanical Installations (2001) Ltd.", "$15,262,910.00"),
    ("Drainstar Contracting Ltd.", "$22,294,900.00*"),
)


def import_highland_creek(conn, data_dir):
    """Verify the held panel report and its City award before linking the receipt."""
    verify_pdf(Path(data_dir) / "documents/council" / REPORT.rsplit("/", 1)[1], SHA256)
    # The original tender notice confirms July 31 despite the panel report's July 30 date.
    award = conn.execute("""
        SELECT a.supplier_name_raw, a.award_amount_numeric, a.award_date
        FROM solicitation s JOIN award a USING (document_number)
        WHERE s.document_number=? AND s.source='odata' AND a.source='odata'
        AND s.odata_id='6c3124fe-fd9e-4755-8755-ab32da030f2a' AND s.rfx_type='RFT'
        AND s.issue_date='2019-07-31' AND s.submission_deadline='2019-10-17'
    """, (_DOC,))
    if list(map(tuple, award)) != [("Clearway Construction Inc.", 14494400, "2020-06-10")]:
        raise ValueError("Highland Creek solicitation or award differs from the reviewed record")
    reports = conn.execute("""
        SELECT url, sha256, http_status, document_number
        FROM background_pdf JOIN council_item USING (reference) WHERE reference=? AND kind='bgrd'
    """, (_REF,))
    if list(map(tuple, reports)) != [(REPORT, SHA256, None, None)]:
        raise ValueError("Highland Creek panel report differs from the reviewed record")
    where, params = "reference=? OR document_number=?", (_REF, _DOC)
    links = conn.execute(f"SELECT reference, document_number FROM solicitation_link WHERE {where}", params)
    existing = list(map(tuple, links))
    if existing and existing != [params]:
        raise ValueError("Conflicting Highland Creek reference")
    rows = [Bid(
        name, reference=_REF, bid_price=price, hst_basis="including", source="bid_award_panel",
        price_header="Summary of Bids Received for RFT No. 213-2019 (including HST)",
        status="non_compliant" if price.endswith("**") else "not_stated",
    ) for name, price in _BIDS]
    additions = missing_rows(conn, "bid", rows, where, params)
    if not existing:
        conn.execute("INSERT INTO solicitation_link (reference, document_number, method) "
                     "VALUES (?, ?, 'city_bulk_reviewed_receipt')", params)
    for row in additions:
        db.upsert_row(conn, row, overwrite=False)
    return {"bid": len(additions), "solicitation_link": int(not existing)}

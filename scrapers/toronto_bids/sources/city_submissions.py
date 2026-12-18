"""Restore one confirmed submission omitted from the City furniture award forms (#164)."""

from pathlib import Path

from toronto_bids.models import BackgroundPdf, Bid
from toronto_bids.sources.award_summary import _UPLOAD
from toronto_bids.sources.committee_awards import _pdftotext
from toronto_bids.sources.reviewed import missing_rows, verify_pdf
from toronto_bids.store import db

_DOC = "4711617964"
_CHAIRS = "c95c27750ee63b217cfe137ccd8a6e74aa05616ba376153509d1bfeadc07427b"
FORMS = {
    _UPLOAD + "I1gQ3a0FTrWCUkUPiUglUQ": _CHAIRS,
    _UPLOAD + "LK8H7f6e7JNpFAByNI4BqQ": _CHAIRS,
    _UPLOAD + "Yqa7D3r6D93egdQWHnMgCg": _CHAIRS,
    _UPLOAD + "_XMJJgZ8jo2u-lXO8hgQWQ": "9d2fb83a388de8cb7bc6464247115e2f936ccdeb4a0afe4a9c459b502652fa00",
}
_FOLDER = "https://www.toronto.ca/legdocs/mmis/2026/gg/bgrd/"
REPORTS = {
    _FOLDER + "backgroundfile-287132.pdf": "f0b9b22110ed57536eee1caaaaadf673350d2d21d38361f43f293b391173ba49",
    _FOLDER + "backgroundfile-287133.pdf": "9315b6d4db6c67feb091adc17ea0a86fa9cc56c8ce7f9714f9f2bfc05e75f9cd",
}


def _reports(conn, folder):
    # Three uploads of the same task chair form, one office furniture form.
    forms = conn.execute("""
        SELECT url,sha256,http_status,reference FROM background_pdf
        WHERE document_number=? AND kind='award_summary'
    """, (_DOC,))
    if set(map(tuple, forms)) != {(url, digest, None, None) for url, digest in FORMS.items()}:
        raise ValueError("Furniture award summary forms differ from the reviewed copies")
    held = conn.execute("""
        SELECT url,kind,sha256,document_number,reference,http_status FROM background_pdf
        WHERE url IN (?, ?) OR (document_number=? AND kind='city_bulk')
    """, (*REPORTS, _DOC))
    existing = {url: tuple(attrs) for url, *attrs in held}
    if existing.keys() - REPORTS.keys():
        raise ValueError("Unexpected furniture report")
    for url, digest in REPORTS.items():
        path = folder / (digest + ".pdf")
        verify_pdf(path, digest)
        if url in existing:
            if existing[url] != ("city_bulk", digest, _DOC, None, None):
                raise ValueError(f"Conflicting furniture receipt at {url}")
        else:
            yield BackgroundPdf(url, document_number=_DOC, kind="city_bulk", local_path=str(path),
                                sha256=digest, text=_pdftotext(path))


def import_submissions(conn, data_dir):
    """Require the original forms and bid rows. Add only the missing supplier and its receipts."""
    if not conn.execute("""
        SELECT 1 FROM solicitation WHERE document_number=? AND source='odata' AND status='Awarded'
          AND odata_id='83d62fd0-82e1-4fea-99af-2825097cc6ce' AND rfx_type='NRFP'
          AND issue_date='2024-12-13' AND submission_deadline='2025-01-31'
          AND division='Corporate Real Estate Management'
    """, (_DOC,)).fetchone():
        raise ValueError("Furniture solicitation differs from the reviewed call")

    reports = list(_reports(conn, Path(data_dir) / "documents/city_bulk"))
    original = [
        Bid(name, document_number=_DOC, bid_price=price, status="not_stated", source="award_summary")
        for name, price in (
            ("POI Business Interiors", None), ("Nightingale", None), ("Ergocentric", None),
            ("Cti Working Environments Inc.", "$79,695,950.67"),
        )
    ]
    # Staff report pp. 7–8 and fairness monitor pp. 4–6. OWO's bid
    # covered both lots and failed mandatory technical review at stage 2A.
    omitted = Bid("OWO Management Inc.", document_number=_DOC, status="non_compliant", source="city_bulk")
    bids = missing_rows(conn, "bid", [*original, omitted], "document_number=?", (_DOC,))
    if bids and bids != [omitted]:
        raise ValueError("Missing original furniture bid rows")
    for row in [*reports, *bids]:
        db.upsert_row(conn, row, overwrite=False)
    return {"background_pdf": len(reports), "bid": len(bids)}

"""Separate Exhibition Place tender 169-2016 from Toronto Water tender 69-2016."""

from collections import Counter
from pathlib import Path

from toronto_bids.sources.reviewed import verify_pdf

_DOC = "1692016000"
_REF = "2016.BD92.4"
_METHOD = "council_pre_ariba"
_SEWER_TITLE = ("Award of Tender Call No. 69-2016 to Clean Water Works Inc. for the Full Length Trenchless "
                "Rehabilitation of Existing Gravity Sewers")
SEWER = "https://www.toronto.ca/legdocs/mmis/2016/bd/bgrd/backgroundfile-95064.pdf"
REPORTS = {
    SEWER: "7f56982139cca0a485b60e525a6fe23cfd99ae4b0370ad072acf23438e68d529",
    "https://www.explace.on.ca/files/file/58b5f8f0b2e3c/Item-14-New-Chiller-Enercare.pdf":
        "34ea4045ffdee4a4301a3462b4e1f5c33015cad88ca7aba46573be1bea4b9580",
    "https://www.explace.on.ca/files/file/58b608e17bafc/Item-1-Minutes-Sept-30-16(2).pdf":
        "85d0716f808fbaf22bee0c2c1ef651ba4007641d097149476ec2e9e388a73d1a",
}


def documents(data_dir):
    root = Path(data_dir)
    for url, digest in REPORTS.items():
        path = (root / "documents/council" / url.rsplit("/", 1)[1] if url == SEWER
                else root / "agencies/ep" / f"{digest}.pdf")
        yield url, path, digest


def _check(conn):
    def require(found, expected):
        if Counter(map(tuple, found)) != Counter(expected):
            raise ValueError("City records for tender 169-2016 differ from the reviewed conflict")

    # Both award feeds carry the same misidentified award. Preserve both.
    require(conn.execute("""
        SELECT source, supplier_name_raw, award_amount, award_amount_numeric, award_date FROM award
        WHERE document_number=?
    """, (_DOC,)), [(src, "Clean Water Works Inc.", "7230965.00", 7230965, "2016-07-20")
                    for src in ("odata", "ckan_awarded")])
    require(conn.execute("""
        SELECT title FROM council_item WHERE reference=?
    """, (_REF,)), [(_SEWER_TITLE,)])
    require(conn.execute("""
        SELECT reference, document_number, url, kind, http_status, COALESCE(sha256, ?)
        FROM background_pdf WHERE reference=? OR document_number=?
    """, (REPORTS[SEWER], _REF, _DOC)), [(_REF, None, SEWER, "bgrd", None, REPORTS[SEWER])])
    require(conn.execute("""
        SELECT reference, document_number, source, bidder_name_raw, bid_price, hst_basis, price_header, status
        FROM bid WHERE reference=? OR document_number=?
    """, (_REF, _DOC)), [
        (_REF, None, "bid_award_panel", name, price, "including", "Bid Price (Incl. HST)", None)
        for name, price in (
            ("Clean Water Works Inc.", "$   8,170,990.45"),
            ("Capital Sewer Services Inc.", "$   9,300,458.22"),
            ("Insituform Technologies Limited", "$ 10,876,742.68"),
        )
    ])
    titles = list(map(tuple, conn.execute("""
        SELECT title, title_source FROM solicitation
        WHERE document_number=? AND source='odata' AND odata_id='0203d822-c1eb-4dc5-acd8-96ad4715fbb9'
          AND division='Exhibition Place' AND rfx_type='RFT'
          AND issue_date='2016-07-21' AND submission_deadline='2016-08-22'
    """, (_DOC,))))
    links = list(map(tuple, conn.execute("""
        SELECT reference, document_number, method FROM solicitation_link WHERE reference=? OR document_number=?
    """, (_REF, _DOC))))
    if titles not in ([(_SEWER_TITLE, _METHOD)], [(None, None)]) or links not in ([], [(_REF, _DOC, _METHOD)]):
        raise ValueError("Changed title or link for City tender 169-2016")


def isolate(conn, data_dir):
    """Withdraw only two derived inferences. Keep the panel bids under their own reference."""
    for _, path, digest in documents(data_dir):
        verify_pdf(path, digest)
    _check(conn)
    removed = conn.execute("""
        DELETE FROM solicitation_link WHERE reference=? AND document_number=? AND method=?
    """, (_REF, _DOC, _METHOD)).rowcount
    cleared = conn.execute("""
        UPDATE solicitation SET title=NULL, title_source=NULL
        WHERE document_number=? AND title=? AND title_source=?
    """, (_DOC, _SEWER_TITLE, _METHOD)).rowcount
    return {"removed_links": removed, "cleared_titles": cleared}

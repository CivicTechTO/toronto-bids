"""Competitive engagements identified in Toronto Port Lands Company's 2011 fee report."""

from pathlib import Path

from toronto_bids.models import AgencyAward, AgencySolicitation
from toronto_bids.sources.reviewed import import_agency_rows, verify_pdf

_SOURCE = "tplc_history"
REPORT = "https://www.toronto.ca/legdocs/mmis/2013/cc/bgrd/backgroundfile-59488.pdf"
SHA256 = "dd74c7d5defb32cdaf5c046706c59967fd3e5ab85d087215db1b2f2d1568c518"

# Appendix B labels these vendor and scope groups as competitively procured.
# Count from the first data row on each page, including redacted positions.
_PURCHASES = (
    (7, 1, "Vertex Environmental Inc.", "Groundwater treatment system at 51 Commissioners"),
    (7, 7, "Golder Associates", "Environmental work at 252 and 600 Unwin, 595 and 75 Commissioners"),
    (7, 9, "AMEC Earth & Environmental", "Annual asbestos survey in the Port Lands"),
    (8, 2, "Conestoga-Rovers Associates", "Property use compliance inspections at 275 Unwin"),
    (8, 4, "Furcon Environmental", "Asbestos abatement in the Port Lands"),
)


def _check_evidence(conn, buyer, refs):
    receipt = conn.execute(
        "SELECT sha256, http_status, document_number FROM background_pdf WHERE url=?", (REPORT,),
    ).fetchone()
    if receipt and tuple(receipt) != (SHA256, None, None):
        raise ValueError("Conflicting TPLC fee report")

    for table, links in (
        ("portal_listing", "portal_url"),
        ("agency_solicitation", "portal_url"),
        ("agency_bid", "report_url"),
        ("agency_award", "report_url, staff_report_url"),
    ):
        for ref, source, *urls in conn.execute(
            f"SELECT native_ref, source, {links} FROM {table} WHERE buyer_id=?", (buyer,)
        ):
            if table != "portal_listing" and ref in refs:
                continue  # import_agency_rows validates the full records on these keys.
            if source == _SOURCE or any(u and u.strip().partition("#")[0] == REPORT for u in (ref, *urls)):
                raise ValueError(f"Conflicting TPLC reference {ref} in {table}")


def import_history(conn, data_dir):
    """Retain one supplier per scope, without inferring submissions or award amounts from invoices."""
    row = conn.execute("SELECT id FROM buyer WHERE slug='createto'").fetchone()
    if not row:
        raise ValueError("The CreateTO buyer is missing")
    buyer = row[0]
    verify_pdf(Path(data_dir) / "agencies/createto/tplc-2011.pdf", SHA256)
    calls, awards = [], []
    for page, position, supplier, scope in _PURCHASES:
        report = f"{REPORT}#page={page}"
        ref = f"{report}&row={position}"
        calls.append(AgencySolicitation(buyer, ref, "Toronto Port Lands Company – " + scope,
                                        "awarded", source=_SOURCE))
        awards.append(AgencyAward(buyer, ref, supplier, report_url=report, source=_SOURCE))
    _check_evidence(conn, buyer, {call.native_ref for call in calls})
    counts = import_agency_rows(
        conn, buyer, [], {"agency_solicitation": calls, "agency_bid": [], "agency_award": awards}, str.strip,
    )
    return {**counts, "agency_bid": 0}

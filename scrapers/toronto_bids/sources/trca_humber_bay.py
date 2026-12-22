"""Humber Bay Park East tender in the March 25, 2022 combined Board minutes."""

from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation
from toronto_bids.sources import trca_board

_PACKET = "https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=8700"
_CHANGE = "https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=18407"
_SOURCE = "trca_board"
_REF = "10036957"
_TITLE = ("Construction of a boardwalk, two (2) bridges and a shoreline pond wall "
          "for the Humber Bay Park East Revitalization Project")
_HOBDEN = "Hobden Construction Company Ltd."
_PRICE = "$2,073,169.27"

# Item 7.3, p. 35. The second list names the thirteen firms invited.
# Attendance at the site meeting does not establish a submitted tender.
_APPLICATIONS = (
    ("Bronte Construction Ltd.", False),
    ("Clearway Construction Inc.", True),
    ("CSL Group", True),
    ("Chandos Construction", True),
    ("Dynex Construction Inc.", True),
    ("EllisDon Corporation.", True),
    ("Forest Ridge Landscaping Inc.", False),
    (_HOBDEN, True),
    ("Loc-Pave Construction Limited", True),
    ("McPherson-Andrews Contracting Limited", True),
    ("Metric Contracting Services Corp.", True),
    ("Midome Construction Services Ltd", True),
    ("Orin Contractors Corp", True),
    ("R&M Construction", True),
    ("Rutherford Contracting Ltd.", True),
)
# Page 36 prints the six prices and assesses only Hobden's compliance.
_TENDERS = (
    ("EllisDon Corporation", "$4,336,353.00"),
    (_HOBDEN, _PRICE),
    ("Metric Contracting Services Corporation", "$3,995,000.00"),
    ("Midome Construction Services Ltd.", "$5,144,000.00"),
    ("ORIN Contractors Corporation", "$3,780,000.00"),
    ("Rutherford Contracting Ltd.", "$3,818,886.16"),
)


def add_tender(conn, buyer, calls, bids, awards):
    """The combined packet supplies both the staff table and A25/22 on pp. 3–4."""
    digest = trca_board.reviewed_packets()[8700]["sha256"]
    if not conn.execute("""
        SELECT 1 FROM background_pdf WHERE url=? AND kind='trca_minutes'
        AND sha256=? AND http_status IS NULL
    """, (_PACKET, digest)).fetchone():
        if conn.execute("""
            SELECT 1 FROM agency_bid WHERE buyer_id=? AND source='trca_board'
            AND native_ref=? AND report_url=?
        """, (buyer, _PACKET, _PACKET)).fetchone():
            raise RuntimeError("Previously reviewed Humber Bay tender packet has changed")
        return

    # The later change report confirms the original contract. It gives no
    # competing prices. Replace only its reviewed fallback observations.
    bid = AgencyBid(buyer, _REF, _HOBDEN, report_url=_CHANGE, source=_SOURCE, status="not_stated")
    if bid in bids:
        bids.remove(bid)
    original = AgencyAward(buyer, _REF, _HOBDEN, _PRICE, award_date="2022-03-25",
                           report_url=_CHANGE, source=_SOURCE)
    if original in awards:
        awards.remove(original)
    if any(b.native_ref in (_REF, _PACKET) for b in bids):
        raise RuntimeError("Unreviewed additional Humber Bay submissions")

    # The RFPQ has no separate number. November 25 is a receipt date.
    calls.append(AgencySolicitation(buyer, _PACKET, "RFPQ – " + _TITLE, posted_date="2021-11-08", source=_SOURCE))
    bids.extend(AgencyBid(buyer, _PACKET, name, report_url=_PACKET, source=_SOURCE, status="not_stated",
                          result_stage="Prequalification passed" if invited else "Prequalification")
                for name, invited in _APPLICATIONS)
    calls.append(AgencySolicitation(buyer, _REF, _TITLE, "awarded", "2022-01-27", "2022-03-08", source=_SOURCE))
    bids.extend(AgencyBid(buyer, _REF, name, price, report_url=_PACKET, source=_SOURCE,
                          hst_basis="excluding", price_header="Total (excluding HST)",
                          status="compliant" if name == _HOBDEN else "not_stated")
                for name, price in _TENDERS)
    awards.append(AgencyAward(buyer, _REF, _HOBDEN, _PRICE, award_date="2022-03-25",
                              report_url=_PACKET, source=_SOURCE))

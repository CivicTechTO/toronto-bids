"""Reviewed Zoo proposals and consulting contracts across City and Zoo Board reports."""

from pathlib import Path
import re

from toronto_bids.linking.agency_reference import normalize_agency_reference
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf
from toronto_bids.sources.reviewed import import_agency_rows, missing_rows, remove_orphan, verify_pdf


BEVERAGE_URL = "https://www.toronto.ca/legdocs/mmis/2010/zb/bgrd/backgroundfile-33285.pdf"
BEVERAGE_SHA256 = "1e0bcb4d1d6123eed14d543eb298a288b775985ef30b62b8aa8cad55bc89f655"
BEVERAGE_REF = "RFP #117 (2010-07)"
_BEVERAGE_TITLE = "Beverage Supply and Sponsorship Agreement"
_SUPPLIER = "Coca-Cola Bottling Company"
_DECISION = "https://secure.toronto.ca/council/agenda-item.do?item="
_RENEWAL = "https://www.toronto.ca/legdocs/mmis/2015/zb/bgrd/backgroundfile-83363.pdf"
_RENEWAL_DIGEST = "ee6f367c695792db78bcdfa9519099f77501de95b10114eba0fe27fd992c9faa"

TENDER_URL = "https://www.toronto.ca/legdocs/mmis/2014/zb/bgrd/backgroundfile-73813.pdf"
TENDER_SHA256 = "ce4c11a55767b0d94031b9eae7ac1035db873f994bb245f76f65d80e7f72d10c"
REFERENCE = "RFT #47 (2014-09)"
TITLE = "Wildlife Health Centre construction"
ISSUED, CLOSED = "2014-09-30", "2014-11-06"
# 2014.ZB36.2 was conditional. 2015.CC2.2 approved the funding in December.
# Pages 4 and 5 of the update disagree on the month of the award.
_UPDATE_DIGEST = "0b8354a4299fb735f571991155b30901b6ea073f2325c91d86a5f402cf399977"
_UPDATES = (
    "https://www.toronto.ca/legdocs/mmis/2015/zb/bgrd/backgroundfile-81245.pdf",
    "https://www.toronto.ca/legdocs/mmis/2015/zb/bgrd/backgroundfile-80353.pdf",
)

# The City's consulting schedules show one row per engagement. Keep the
# PO numbers within a single published cell together, in their printed order.
_OPERATING_2012 = "https://www.toronto.ca/legdocs/mmis/2013/gm/bgrd/backgroundfile-58478.pdf"
_OPERATING_2013 = "https://www.toronto.ca/legdocs/mmis/2014/gm/bgrd/backgroundfile-68725.pdf"
_CAPITAL_2016 = "https://www.toronto.ca/legdocs/mmis/2017/gm/bgrd/backgroundfile-103890.pdf"
_SCHEDULES = {
    _OPERATING_2012: "1e5159e6b7e8a36b525d323a859495cb1bc8a3f22f2cf0a7823794ba849cec37",
    _OPERATING_2013: "a2dc188b2161217128fece67b1b327aa6a6d5823a1c401911fa88af9a394f6cf",
    _CAPITAL_2016: "cd0908b98aa4df0ea173acaeb52b09d595a4a921652553f30e7d5370512e7031",
}
_GOVERNANCE = "https://www.toronto.ca/legdocs/mmis/2015/zb/bgrd/backgroundfile-76755.pdf"
_ORANGUTAN = "https://www.toronto.ca/legdocs/mmis/2018/zb/bgrd/backgroundfile-122143.pdf"
_STAFF_REPORTS = {
    _GOVERNANCE: "43842bca76de00e5534fb2d49c2008a06dc1b7ba46666d58a525960fdab7c404",
    _ORANGUTAN: "9dabf326859f99c50c443f9d54aa72d858d3cd42487240e6b5d4f4ed6492c774",
}
_CONSULTANTS = (
    # 2012 p. 15. Schultz & Williams appears under the same PO in 2013 p. 16.
    ("PO0041449 PO0040952", "Mansfield Communications", "Zoo governance review and strategic advice",
     _OPERATING_2012, _GOVERNANCE),
    ("PO0043620", "Schultz & Williams", "Zoo governance review and operating projections",
     _OPERATING_2012, _GOVERNANCE),
    # 2013 p. 16. The Zoo calls this firm MNP in the second phase of work.
    ("PO0043345 PO0044164 PO0048324", "Meyers Norris Penny", "Proposed new governance model for the Toronto Zoo",
     _OPERATING_2013, _GOVERNANCE),
    # 2016 p. 13. Balind's original design predates the replacement RFP in 2018.
    ("0063706", "Balind Architect Inc.", "Original design for the Outdoor Orangutan Exhibit",
     _CAPITAL_2016, _ORANGUTAN),
)
_PO_GROUPS = {po.removeprefix("PO"): ref for ref, *_ in _CONSULTANTS for po in ref.split()}


# Appendix I, p. 4. These are two alternatives for each submission. The
# middle column gives deductions, which are neither bids nor contract prices.
_PRICES = (
    ("Aquicon Construction", "20,748,503", "20,008,974"),
    ("Bondfield Construction Co. Ltd.", "17,381,886", "16,717,128"),
    ("Elite Construction", "19,280,870", "18,193,346"),
    ("Gillam Group Inc.", "17,581,451", "16,124,944"),
    ("Graham Construction & Eng. Ltd.", "19,228,900", "18,260,917"),
    ("Pomerleau Inc.", "22,456,575", "21,767,453"),
)


def reviewed_files():
    """Public source URLs and the exact PDF bytes required for offline replay."""
    return {TENDER_URL: TENDER_SHA256, BEVERAGE_URL: BEVERAGE_SHA256, **_SCHEDULES}


def _reference(raw):
    ref = normalize_agency_reference("toronto-zoo", raw)
    if ref and re.fullmatch(r"RFT\s*#?\s*47\s*\(2014-09\)", ref):
        return REFERENCE
    if ref and re.fullmatch(r"RFP\s*#?\s*117\s*\(2010-07\)", ref):
        return BEVERAGE_REF
    # A separate row for one member of a printed PO group is a conflict.
    if ref and re.fullmatch(r"(?:PO|[0-9, +/#-])+", ref):
        for po in re.findall(r"(?<![0-9])[0-9]{7}(?![0-9])", ref):
            if po in _PO_GROUPS:
                return _PO_GROUPS[po]
    return ref


def _report(conn, url, digest):
    return conn.execute(
        """SELECT 1 FROM background_pdf WHERE url=? AND sha256=?
           AND kind='agency_board' AND http_status IS NULL""", (url, digest),
    ).fetchone()


def _renewal(conn, buyer):
    """Allow only the exact legacy sponsorship figure or the reviewed, unpriced renewal."""
    row = conn.execute(
        """SELECT id,report_url FROM agency_award WHERE buyer_id=? AND native_ref=? AND source='zoo_board'""",
        (buyer, BEVERAGE_REF),
    ).fetchone()
    if not row:
        return None, None
    if not _report(conn, _RENEWAL, _RENEWAL_DIGEST):
        raise ValueError("Conflicting Zoo beverage renewal source")
    if row["report_url"] == _RENEWAL:
        legacy = AgencyAward(buyer, BEVERAGE_REF, _SUPPLIER, "$156.0 thousand annually",
                             award_date="2015-08-31", report_url=_RENEWAL, source="zoo_board")
        return legacy, row["id"]
    return AgencyAward(buyer, BEVERAGE_REF, _SUPPLIER, award_date="2015-09-10",
                       report_url=_DECISION + "2015.ZB5.12", staff_report_url=_RENEWAL, source="zoo_board"), None


def _confirmation(conn, buyer, ref):
    """Accept only the exact unpriced Gillam entry in one of the two identical capital updates."""
    row = conn.execute(
        "SELECT id,report_url FROM agency_award WHERE buyer_id=? AND native_ref=?", (buyer, ref),
    ).fetchone()
    if not row:
        return None
    award_id, url = row
    if url not in _UPDATES or ref not in (REFERENCE, url) or not _report(conn, url, _UPDATE_DIGEST):
        raise ValueError(f"Conflicting Zoo award source at {ref}")
    expected = AgencyAward(buyer, ref, "Gillam Group", source="zoo_board", report_url=url)
    where = "buyer_id=? AND native_ref=?"
    missing_rows(conn, "agency_award", [expected], where, (buyer, ref))
    if ref == REFERENCE:
        return award_id, expected
    alias = AgencySolicitation(buyer, ref, title=TITLE, status="awarded", source="zoo_board")
    if (missing_rows(conn, "agency_solicitation", [alias], where, (buyer, ref))
            or conn.execute("SELECT 1 FROM agency_bid WHERE buyer_id=? AND native_ref=?", (buyer, ref)).fetchone()):
        raise ValueError(f"Conflicting Zoo report alias at {ref}")
    return award_id, expected


def _consultant_aliases(conn, buyer):
    """Validate the two former catch-all headings before replacing them with contract references."""
    cases = (
        ("#3", "The Future of Toronto Zoo Governance", ("Mansfield Communications", "Schultz & Williams")),
        ("#4", "Second phase of research and analysis of governance options and financial implications", ("MNP",)),
    )
    where = "buyer_id=? AND native_ref=?"
    for suffix, title, firms in cases:
        alias = _GOVERNANCE + suffix
        if not conn.execute("SELECT 1 FROM agency_award WHERE buyer_id=? AND native_ref=?", (buyer, alias)).fetchone():
            continue
        header = AgencySolicitation(buyer, alias, title=title, status="awarded", source="zoo_board")
        receipts = [AgencyAward(buyer, alias, name, report_url=_GOVERNANCE, source="zoo_board") for name in firms]
        if (missing_rows(conn, "agency_solicitation", [header], where, (buyer, alias))
                or missing_rows(conn, "agency_award", receipts, where, (buyer, alias))
                or conn.execute("SELECT 1 FROM agency_bid WHERE buyer_id=? AND native_ref=?", (buyer, alias)).fetchone()):
            raise ValueError(f"Conflicting Zoo governance alias at {alias}")
        yield alias


def _consultant_contracts(conn, buyer, solicitations, awards):
    # Require the independent Zoo identification before using a City PO.
    # The GM columns show balances, annual expenditure and PO/contract dates.
    # They provide neither the award amount nor a precise decision date.
    checked = set()
    for url, digest in _STAFF_REPORTS.items():
        if _report(conn, url, digest):
            checked.add(url)
        elif conn.execute("SELECT 1 FROM background_pdf WHERE url=?", (url,)).fetchone():
            raise ValueError(f"Conflicting Zoo consulting report at {url}")
    for ref, supplier, title, report, staff in _CONSULTANTS:
        if staff in checked:
            solicitations.append(AgencySolicitation(buyer, ref, title=title, source="zoo_history", status="awarded"))
            awards.append(AgencyAward(buyer, ref, supplier, report_url=report, staff_report_url=staff, source="zoo_history"))
    return list(_consultant_aliases(conn, buyer)) if _GOVERNANCE in checked else []


def import_history(conn, data_dir):
    """Add verified historical proposals, preserving confirmations from the ordinary Board replay."""
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-zoo'").fetchone()
    if not buyer:
        raise ValueError("The Toronto Zoo buyer is missing")
    buyer = buyer[0]
    source = "zoo_history"
    documents = []
    for url, digest in reviewed_files().items():
        path = Path(data_dir) / "agencies/zoo" / (digest + ".pdf")
        verify_pdf(path, digest)
        held = conn.execute("SELECT kind,sha256,http_status FROM background_pdf WHERE url=?", (url,)).fetchone()
        if held and tuple(held) != (source, digest, None):
            raise ValueError(f"Conflicting Zoo tender evidence at {url}")
        if not held:
            documents.append(BackgroundPdf(url, kind=source, sha256=digest, local_path=str(path)))

    confirmed = _confirmation(conn, buyer, REFERENCE)
    aliases = [(url, row[0]) for url in _UPDATES if (row := _confirmation(conn, buyer, url))]
    solicitation = AgencySolicitation(
        buyer, REFERENCE, title=TITLE, status="awarded" if confirmed or aliases else None,
        posted_date=ISSUED, closing_date=CLOSED, source="zoo_board",
    )
    bids = [
        AgencyBid(buyer, REFERENCE, name, price, report_url=TENDER_URL, source=source, hst_basis="including",
                  price_header=header, status="compliant", result_stage="Tender alternatives", lot=lot)
        for name, full, reduced in _PRICES
        for price, lot, header in (
            (full, "Full scope", "BULK TENDER (incl. applicable taxes)"),
            (reduced, "Reduced scope", "BULK TENDER Reduced Scope (incl. applicable taxes)"),
        )
    ]
    bids.append(AgencyBid(buyer, REFERENCE, "Bird Construction Group", report_url=TENDER_URL,
                          source=source, status="no_bid"))
    # The Board approved the first term in August 2010. Page 1 names
    # both respondents. The commercial incentives are revenue for the Zoo.
    beverage = AgencySolicitation(buyer, BEVERAGE_REF, title=_BEVERAGE_TITLE, status="awarded", source="zoo_board")
    bids.extend(AgencyBid(buyer, BEVERAGE_REF, name, report_url=BEVERAGE_URL, source=source, status="not_stated")
                for name in (_SUPPLIER, "The Pepsi Bottling Group"))
    awards = [AgencyAward(buyer, BEVERAGE_REF, _SUPPLIER, source=source, award_date="2010-08-24",
                          report_url=_DECISION + "2010.ZB7.19", staff_report_url=BEVERAGE_URL)]
    renewal, legacy_id = _renewal(conn, buyer)
    if renewal:
        awards.append(renewal)
    if confirmed:
        awards.append(confirmed[1])
    solicitations = [solicitation, beverage]
    consultants = _consultant_contracts(conn, buyer, solicitations, awards)
    counts = import_agency_rows(
        conn, buyer, documents,
        {"agency_solicitation": solicitations, "agency_bid": bids, "agency_award": awards},
        _reference,
    )
    for ref in consultants:
        conn.execute("DELETE FROM agency_award WHERE buyer_id=? AND native_ref=? AND source='zoo_board'", (buyer, ref))
        remove_orphan(conn, buyer, "zoo_board", ref, _GOVERNANCE, _STAFF_REPORTS[_GOVERNANCE])
    if legacy_id is not None:
        conn.execute(
            """UPDATE agency_award SET award_amount=NULL,award_amount_numeric=NULL,
               award_date='2015-09-10',report_url=?,staff_report_url=? WHERE id=?""",
            (_DECISION + "2015.ZB5.12", _RENEWAL, legacy_id),
        )
    # A release predating the Zoo review can contain both copies. Keep the
    # June update in preference to the meeting without quorum in May.
    for url, award_id in aliases:
        if confirmed:
            conn.execute("DELETE FROM agency_award WHERE id=?", (award_id,))
        else:
            conn.execute("UPDATE agency_award SET native_ref=? WHERE id=?", (REFERENCE, award_id))
            confirmed = True
        remove_orphan(conn, buyer, "zoo_board", url, url, _UPDATE_DIGEST)
    return counts

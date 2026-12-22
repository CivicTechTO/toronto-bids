"""Quarterly procurements reported to The Atmospheric Fund's Board, 2024–2026."""

from pathlib import Path

from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation
from toronto_bids.sources.reviewed import check_report_aliases, import_agency_rows, verified_reports

BUYER = "the-atmospheric-fund"
SOURCE = "taf_review"
_CITY = "https://www.toronto.ca/legdocs/mmis/"
_DESIGN = _CITY + "2024/ta/bgrd/backgroundfile-250276.pdf"
_Q1 = _CITY + "2025/ta/bgrd/backgroundfile-257152.pdf"
_MID = _CITY + "2025/ta/bgrd/backgroundfile-259910.pdf"
_YEAR = _CITY + "2026/ta/bgrd/backgroundfile-284265.pdf"
_SPRING = _CITY + "2026/ta/bgrd/backgroundfile-288976.pdf"
_FALL = _CITY + "2026/ta/bgrd/backgroundfile-290745.pdf"
REPORTS = {
    _DESIGN: "fd731d6e0cffb76e39453104a62cc127fe1da88f9ef2a435235257dc0f72da91",
    _Q1: "9a538bffa01388504c8b76204b8b2432b8cd510c7596419875ae0b92363f1707",
    _MID: "c2e7896d3a187851a4b63d8fea9be8cbc588e105f212f16668d7b580b7b0c812",
    _YEAR: "f3ead4b4f755eac68eceb63c421a5920af4be2de31e6587e60d6c5cd888ebf2c",
    _SPRING: "1ec2e9c0c42798a396599ec34dbd26e79b967a344c423f6e9a3cf3c5184fbaf6",
    _FALL: "0d67dd6f4b8053f2e6cf4d16df3877edc4521511d2ff2be7a02108871c23a69b",
}
_DUNSKY = "6893449 Canada Inc. (Dunsky Energy + Climate Advisors)"

# Report, PDF page, procurement ordinal in that report, process, provider, printed limit, scope.
# The Board gives no Bonfire IDs. Use the schedule coordinates rather than guessing a call.
_ROWS = (
    (_DESIGN, 2, 1, "Invitational RFP", "Dunsky Energy + Climate Advisors", "Up to $109,450 plus applicable taxes",
     "Design of a turnkey local solar and storage program"),
    (_Q1, 2, 1, "Non-competitive additional services", "Dunsky Energy + Climate Advisors",
     "Up to $20,000 plus applicable taxes", "Technical support for EV-ready upgrades to GTHA residential buildings"),
    (_MID, 2, 1, "Non-competitive", "Building Up", "Up to $150,000",
     "Construction support and job opportunities for people facing barriers to employment"),
    (_MID, 2, 2, "Open RFP", "Hypenotic", "Up to $ 286,400",
     "Content, creative and website services on demand for three years"),
    (_MID, 2, 3, "Open RFP", _DUNSKY, "Up to 132,604", "Public EV charging action plan for Toronto"),
    (_MID, 2, 4, "Open RFP", "iPlume Writing Inc.", "Up to $50,000",
     "Grant writing and related fundraising services for two years"),
    (_MID, 2, 5, "Non-competitive", "JSC SAF Tehnika", "Up to $ 120,000",
     "Indoor environmental quality monitoring equipment, cloud services and technical support for two years"),
    (_MID, 2, 6, "Open RFP", "Counsel Public Affairs", "Up to $ 80,000",
     "Government relations and advocacy support for one year"),
    (_MID, 2, 7, "Open RFP", "H.H. Angus and Associates Limited", "Up to $ 106,500",
     "EV-ready feasibility and electrical design for nine multifamily buildings"),
    (_YEAR, 2, 1, "Non-competitive", "QEA Tech Inc.", "Up to $100,000",
     "Building envelope energy audits, 3D models and customer portal for two years"),
    (_YEAR, 2, 2, "Open RFP", "Buy Social Canada CCC Ltd.", "Up to $63,025",
     "Social contracting guide for construction and retrofit projects"),
    (_YEAR, 2, 3, "Non-competitive", "Énska Advisors Ltd.", "Up to $150,000",
     "Deep retrofit in an Indigenous community, pre-validation and CCDC 30 preparation"),
    (_YEAR, 2, 4, "Open RFP", "Murbly - Consulting Services", "Up to $40,000",
     "EV-ready feasibility and electrical design for two multifamily buildings"),
    (_YEAR, 2, 5, "Open RFP", "Glean Sustainability Inc.", "Up to $1,300,391",
     "Residential solar and storage program delivery and installation support for three years"),
    (_YEAR, 2, 6, "Non-competitive additional services", "Euna Solutions Inc.", "Up to $38,840",
     "Procurement management platform for three years"),
    (_SPRING, 2, 1, "Open RFP", "Elocity Technologies Inc.", "Up to $769,055",
     "Supply and operation of EV-ready infrastructure and Level 2 chargers for up to eleven buildings"),
    (_SPRING, 2, 2, "Non-competitive", "Rathco Eng Limited", "Up to $47,500",
     "Thermal storage retrofit feasibility study"),
    (_SPRING, 2, 3, "Non-competitive expansion", _DUNSKY, "Up to $52,408.50",
     "Additional public charging research, modelling and engagement for non-municipal lands"),
    (_FALL, 2, 1, "Competitive RFP", "SmartyGrants", "Up to $45,000", "Grants management software platform"),
    (_FALL, 2, 2, "Non-competitive", "Énska Advisors Ltd.", "Up to $30,000",
     "Integrated Project Delivery facilitation and procurement support for a deep retrofit"),
    (_FALL, 3, 3, "Non-competitive", "Purpose Building", "Up to $454,050.",
     "Design and delivery of a domestic hot water heat pump sizing pilot"),
    (_FALL, 3, 4, "Invitational RFQ", "Canadian Viewpoint", "Up to $120,000",
     "Resident recruitment and survey administration for residential retrofits"),
    (_FALL, 3, 5, "Non-competitive", "OPEN Technologies.", "Up to $118,750",
     "Virtual Decarbonization Plan software and assessments for multi-unit residential buildings"),
)


def import_history(conn, data_dir):
    """Keep the selected providers and contract limits apart from portal outcomes."""
    buyer = conn.execute("SELECT id FROM buyer WHERE slug=?", (BUYER,)).fetchone()[0]
    calls, awards = [], []
    for url, page, row, method, supplier, limit, title in _ROWS:
        report = f"{url}#page={page}"
        if (url, row) == (_SPRING, 3):
            # The change expressly names the original provider and charging plan.
            ref = _MID + "#page=2&row=3"
            method = f"{method}, {title}"
        else:
            ref = f"{report}&row={row}"
            calls.append(AgencySolicitation(buyer, ref, title, "awarded", source=SOURCE))
        awards.append(AgencyAward(buyer, ref, supplier, limit, report_url=report, source=SOURCE,
                                  lot=f"{method}, contract limit excl. applicable taxes"))
    check_report_aliases(conn, buyer, {r.native_ref for r in calls}, REPORTS, SOURCE)
    counts = import_agency_rows(
        conn, buyer, verified_reports(conn, Path(data_dir) / "agencies/taf", REPORTS, SOURCE),
        {"agency_solicitation": calls, "agency_award": awards, "agency_bid": []}, str.strip,
    )
    return {**counts, "agency_bid": 0}


_UPLOADS = "https://taf.ca/custom/uploads/"
_ERFS = _UPLOADS + "2025/10/ERFS-Roster-1.pdf"
_ORIGINAL = _UPLOADS + "2024/11/TAF_WSP-Prefabricated-Overcladding-Solutions-for-Deep-Retrofits.pdf"
_ADDITIONS = _CITY + "2026/ta/bgrd/backgroundfile-284307.pdf"
ROSTERS = {
    _ERFS: "ac5bb735f75b667ce44451fbfb51650c869fcc367905b1b3cc849a549d6a2518",
    _UPLOADS + "2025/10/ERFS-Roster_Oct25.pdf": "fbbacd208990e79388ba91bc6b7312951bfc8784283359f0d4793c3124122bb7",
    _UPLOADS + "2025/11/ERFS-Roster_Nov25.pdf": "84b3cd60bf496fbbeb6c5fee89a9cbe96506b0df7e846893d79716ac263c90cd",
    _ORIGINAL: "5b96ea6aa57093999cc92bc2f4480c68c36e213248d3784b5b7fb3cfe17ace58",
    _ADDITIONS: "f356058be749f70033c099ef16bdcb5a9886cc99b5eb20838a2251edc2cf178c",
    _CITY + "2026/ta/bgrd/backgroundfile-264725.pdf": "6519dee8820568c41bbe3f95a8d9fb43f7469f35932395f9e2adddf622815ebe",
}


def import_rosters(conn, data_dir):
    """Record only named prequalified firms and products, without inferring project awards."""
    buyer = conn.execute("SELECT id FROM buyer WHERE slug=?", (BUYER,)).fetchone()[0]
    source = "taf_rosters"
    study = _ERFS + "#page=1"
    earlier = _ORIGINAL + "#page=15"
    later = _ADDITIONS + "#page=4"
    calls = [
        AgencySolicitation(buyer, study, "Enhanced Reserve Fund Study providers, 2025", source=source),
        AgencySolicitation(buyer, earlier, "Prefabricated overcladding panels, April 2024", source=source),
        AgencySolicitation(buyer, later, "Prefabricated overcladding panels, second round", source=source),
    ]
    # All three dated study lists identify the same nine consultants.
    consultants = ("CIMA+", "Entuitive", "EXP", "Paterson Group", "Pretium Engineering",
                   "RDH", "Sense Engineering", "Synergy Engineers", "WSP")
    # The CEO lists seven approved systems. The 2024 results identify the first
    # three. The annual report independently confirms four additions on p. 10.
    panels = [
        (earlier, "Flynn Group of Companies", "SpeedWall"),
        (earlier, "Quantum Passivhaus", "Non-Combustible Panel"),
        (earlier, "Quantum Passivhaus", "Wood-Framed Panel"),
        (later, "Primeline Windows and Doors", "Primewall"),
        (later, "Toketree Passive Homes", "SEED Panels"),
        (later, "Ennova Facades", "ENNVELOP"),
        (later, "UnitiWall", "UnitiWall High Performance Wall System"),
    ]
    results = [(study, firm, None) for firm in consultants] + panels
    bids = [
        AgencyBid(buyer, ref, firm, report_url=ref, source=source, lot=product,
                  result_stage="Prequalification passed", status="not_stated")
        for ref, firm, product in results
    ]
    check_report_aliases(conn, buyer, {r.native_ref for r in calls}, ROSTERS, source)
    counts = import_agency_rows(
        conn, buyer, verified_reports(conn, Path(data_dir) / "agencies/taf", ROSTERS, source),
        {"agency_solicitation": calls, "agency_award": [], "agency_bid": bids}, str.strip,
    )
    return {**counts, "agency_award": 0}

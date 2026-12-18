"""Verified CreateTO and Build Toronto submissions from public competition reports."""

from pathlib import Path

from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, PortalListing
from toronto_bids.sources import trca_black_creek as creek
from toronto_bids.sources.reviewed import missing_rows, verify_pdf
from toronto_bids.store import db

_PORTAL = "https://www.merx.com/buildtorontotplc/solicitations/"
FORT_YORK = "https://www.merx.com/public/supplier/interception/view-notice/879614617"
ECC = _PORTAL + "Etobicoke-Civic-Centre-Design-Competition-Stage-1/0000046350"
STLC = _PORTAL + "RFSQ-2022-067-St-Lawrence-Centre-for-the-Arts-Design-Competition-Stage-1/0000234074"
BLACK_CREEK = _PORTAL + "Architectural-Services-1000-Murray-Ross-Parkway/0000256775"
_SOURCE = "createto_review"
_MEDIA = "https://a-us.storyblok.com/f/1017201/x/"
REPORTS = {
    "fy-report.pdf": (
        "https://www.toronto.ca/legdocs/mmis/2015/ex/bgrd/backgroundfile-81655.pdf",
        "63eb77d02936de6fbe01b46cac0dbf3783ab67048f7288622516f2a3e0591585"),
    "fy-newsletter.pdf": (
        "https://friendsoffortyork.ca/wp-content/uploads/2026/05/fife-and-drum-july-2015-1.pdf",
        "24e852a49f21b3240af290a09990e19d1ae98b5c5d88479681dd13ddea12f238"),
    "fy-naming.pdf": (
        "https://www.toronto.ca/legdocs/mmis/2017/te/bgrd/backgroundfile-99337.pdf",
        "a5baba77beb44e1e48ad343f14cb66f0d07c02a7d96a29205c2f64e2b94af032"),
    "ecc-design.pdf": (
        _MEDIA + "8935c8342c/resource_-2017-business-case-report-etobicoke-civic-centre.pdf",
        "229a7fab3ac750964eed34bc06aa1345b636005341cd0a974ae5fbec7e760609"),
    "stlc-shortlist.pdf": (
        _MEDIA + "2e05463724/resource-press-release-createto-and-to-live-announce-shortlist-for-"
        "stlc-design-competition.pdf",
        "b9f13845ade9cb629d001be67a379e9aea8fc5dc53c8ead074da05e9b2547289"),
    "stlc-final.pdf": (
        _MEDIA + "b6c99e57fc/resource-press-release-createto-and-to-live-announce-winner-of-the-"
        "stlc-design-competition.pdf",
        "a524023d50b645b43ac5bda5cece046adcad7045b399fb91328ccc8a8ef2c190"),
}


def notices(buyer):
    """Stage 1 RFSQs and the separate CreateTO architectural services RFP."""
    return [
        PortalListing(buyer, FORT_YORK, "RFSQ 2014-008",
                      "Design/Build Services - Fort York Pedestrian and Cycle Bridge, Toronto, ON",
                      "Closed", "2014-10-14", "2014-11-17", "merx", result_notice="legacy_gated"),
        PortalListing(buyer, ECC, "RFSQ 2017-001", "Etobicoke Civic Centre Design Competition - Stage 1",
                      "Closed", "2016-12-21", "2017-01-20", "merx", result_notice="no_result_tabs"),
        PortalListing(buyer, STLC, "RFSQ#2022-067",
                      "RFSQ#2022-067 - St Lawrence Centre for the Arts Design Competition Stage 1",
                      "Closed", "2022-10-14", "2022-11-10", "merx", result_notice="award_tab"),
        PortalListing(buyer, BLACK_CREEK, "RFP#2023-016", "Architectural Services – 1000 Murray Ross Parkway",
                      "Closed", creek.POSTED, creek.CLOSED, "merx", "CreateTO", "award_tab"),
    ]


def portal_awards(buyer):
    # MERX identifies one organization per STLC shortlist entry. Keep those
    # names intact, including the organizations whose team labels differ.
    result = "https://www.merx.com/public/solicitations/"
    for name in ("DIAMOND SCHMITT ARCHITECTS", "Hariri Pontarini Architects", "RDH Architects Inc.",
                 "Trahan Architects", "Zeidler Architecture Inc."):
        yield AgencyAward(buyer, STLC, name, "Undisclosed", award_date="2022-11-29",
                          publication_date="2022-11-29", source="merx",
                          report_url=result + "2319185258/abstract/award")
    yield AgencyAward(buyer, BLACK_CREEK, creek.ARCHITECT, "Undisclosed", award_date="2024-01-22",
                      publication_date="2024-01-22", source="merx",
                      report_url=result + "2629203771/abstract/award")


def _verify(conn, folder, buyer):
    for filename, (_, digest) in REPORTS.items():
        verify_pdf(folder / "createto" / filename, digest)
    for url, digest in creek.DOCUMENTS.items():
        verify_pdf(folder / "trca" / (digest + ".pdf"), digest)
        receipt = conn.execute("SELECT sha256,kind,http_status FROM background_pdf WHERE url=?", (url,)).fetchone()
        if receipt and tuple(receipt) != (digest, "agency_board", None):
            raise ValueError(f"Conflicting TRCA report at {url}")
    for n in notices(buyer):
        # Permit a pre-migration ledger with no metadata. Never replace a
        # printed owner, nor infer one from the winning proponent.
        if not conn.execute("""
            SELECT 1 FROM portal_listing WHERE buyer_id=? AND portal_url=? AND native_ref=? AND title=?
                AND status=? AND posted_date=? AND closing_date=? AND source='merx'
                AND (buyer_label IS NULL OR buyer_label=?) AND (result_notice IS NULL OR result_notice=?)
        """, (buyer, n.portal_url, n.native_ref, n.title, n.status, n.posted_date, n.closing_date,
              n.buyer_label, n.result_notice)).fetchone():
            raise ValueError(f"Missing or changed CreateTO listing {n.native_ref}")
    if missing_rows(conn, "agency_award", list(portal_awards(buyer)),
                    "buyer_id=? AND native_ref IN (?,?,?,?)", (buyer, FORT_YORK, ECC, STLC, BLACK_CREEK)):
        raise ValueError("Missing previously reviewed CreateTO award")


def _records(buyer):
    # A later RFP without a printed number gets its own evidence page.
    # Relating it to the earlier RFSQ as if they were one notice would merge the stages.
    bridge = REPORTS["fy-naming.pdf"][0]
    ecc = REPORTS["ecc-design.pdf"][0]
    stlc = REPORTS["stlc-final.pdf"][0]
    fy_ref, ecc_ref, stlc_ref = bridge + "#page=2", ecc + "#page=17", stlc + "#page=2"
    calls = [
        AgencySolicitation(buyer, fy_ref, "Build Toronto – Fort York Pedestrian and Cycle Bridge design/build RFP",
                           "awarded", source=_SOURCE),
        AgencySolicitation(buyer, ecc_ref, "Build Toronto – Etobicoke Civic Centre design competition, Stage 2",
                           source=_SOURCE),
        AgencySolicitation(buyer, stlc_ref, "CreateTO for TO Live – St. Lawrence Centre for the Arts, Stage 2",
                           source=_SOURCE),
    ]
    bids = [AgencyBid(buyer, BLACK_CREEK, creek.ARCHITECT, source=_SOURCE, report_url=creek.REPORT,
                      status="not_stated", result_stage="Evaluated proposal")]

    def add(ref, url, stage, names, *, selected=None):
        for name in names:
            label = stage + " (selected design)" if name == selected else stage
            bids.append(AgencyBid(buyer, ref, name, report_url=url, source=_SOURCE,
                                  status="not_stated", result_stage=label))

    # The 2014 annual review p. 12 and the City p. 2 corroborate all three
    # positions. The contemporary account p. 12 identifies the proponents.
    bridge_names = ["Dufferin Construction Co.", "EllisDon", "Landmark Bridge Builders"]
    for ref, stage in [(FORT_YORK, "Shortlisted qualification"), (fy_ref, "Design/build proposal")]:
        add(ref, REPORTS["fy-newsletter.pdf"][0], stage, bridge_names)

    # Business case pp. 4 and 16–17. One of the five withdrew before Stage 2.
    winner = "Adamson Associates Architects | Henning Larsen Architects | PMA Landscape Architects"
    finalists = [winner, "Diamond Schmitt Architects | Michael Van Valkenburgh Associates",
                 "KPMB Architects | West 8 Urban Design & Landscape Architecture",
                 "Moriyama & Teshima Architects | MacLennan Jaunkalns Miller Architects | FORREC Ltd."]
    add(ECC, ecc, "Stage 1 shortlisted qualification",
        [*finalists, "Montgomery Sisam Architects | Adjaye Associates | OLIN"])
    add(ecc_ref, ecc, "Stage 2 design proposal", finalists, selected=winner)

    # November release p. 1 and March release pp. 1–2. The submitted team
    # includes LMN, absent from the earlier published shortlist.
    common = [
        "Brook McIlroy | Trahan Architects | Hood Design Studio",
        "Diamond Schmitt Architects | Smoke Architecture | MVVA",
        "RDHA | Mecanoo | Two Row Architect | NAK Design Strategies",
        "Zeidler Architecture | Diller Scofidio + Renfro | Two Row Architect | PLANT Architect",
    ]
    partners = "Tawaw Architecture Collective | Smoke Architecture | SLA"
    add(STLC, REPORTS["stlc-shortlist.pdf"][0], "Stage 1 shortlisted qualification",
        [*common, "Hariri Pontarini Architects | " + partners])
    winning_team = "Hariri Pontarini Architects | LMN Architects | " + partners
    add(stlc_ref, stlc, "Stage 2 design proposal", [*common, winning_team], selected=winning_team)

    # The City confirms a contract in fall 2015, without a day or value.
    awards = [AgencyAward(buyer, fy_ref, "Dufferin Construction", report_url=bridge, source=_SOURCE)]
    return {"agency_solicitation": calls, "agency_bid": bids, "agency_award": awards}


def import_history(conn, data_dir):
    row = conn.execute("SELECT id FROM buyer WHERE slug='createto'").fetchone()
    if not row:
        raise ValueError("The CreateTO buyer is missing")
    buyer = row[0]
    _verify(conn, Path(data_dir) / "agencies", buyer)
    groups = _records(buyer)
    refs = [s.native_ref for s in groups["agency_solicitation"]]
    additions = {}
    for table, rows in groups.items():
        keys = refs + ([FORT_YORK, ECC, STLC, BLACK_CREEK] if table == "agency_bid" else [])
        marks = ",".join("?" for _ in keys)
        additions[table] = missing_rows(
            conn, table, rows, f"buyer_id=? AND (native_ref IN ({marks}) OR source=?)",
            (buyer, *keys, _SOURCE),
        )
    for rows in additions.values():
        for record in rows:
            db.upsert_row(conn, record, overwrite=False)
    return {table: len(rows) for table, rows in additions.items()}

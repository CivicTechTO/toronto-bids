"""TSHC awards identified by exact RFP numbers in combined Board packages."""

from functools import partial
from pathlib import Path

from toronto_bids.amount import parse_agency_amount
from toronto_bids.linking.agency_reference import comparison_reference
from toronto_bids.models import AgencyAward, AgencySolicitation, BackgroundPdf
from toronto_bids.sources.reviewed import import_agency_rows, verify_pdf

_BASE = "https://www.torontoseniorshousing.ca/wp-content/uploads/2026/"
_PORTAL = "https://torontohousing.bonfirehub.ca/opportunities/"
_BUYER = "toronto-community-housing"
_SOURCE = "tshc_board"

# For each decision verify the report, the recorded motion and the later
# approval of those minutes. Page numbers count from the beginning of the PDF.
PACKAGES = {
    "meals": (
        _BASE + "02/TSHC-Board-of-Directors-Material-Package-February-23-2026.pdf",
        "dc4c7a85471139cdf3e1e7894fe337d14269aa7d5c78d3209b9f65f0dbf55bcf",
    ),
    "meals_motion": (
        _BASE + "03/TSHC-Board-of-Directors-Public-Material-Package-April-2-2026.pdf",
        "ed376eed3566387c44cca6f38c79e4274038f2f26b94c40a3afda58abc209c45",
    ),
    "meals_minutes": (
        _BASE + "04/TSHC-Board-Public-Material-Package-April-28-2026-Version-2.pdf",
        "508382124d3073a3ed529457c3657ea4bd6572a607ee5324b6dcab9356b252e9",
    ),
    "benefits": (
        _BASE + "07/TSHC-Board-Public-Material-Package-July-8-2026.pdf",
        "b406d45bb0dd942c23aa9a4a09a4ad79d5b10f0b4de6c98903d08b344e8a4e54",
    ),
    "benefits_motion": (
        _BASE + "09/TSHC-Board-Public-Package-September-8-2026.pdf",
        "fdddf2d5f08c71078f828285dafeff2888f21a683d745dc4970b67d81d07b28b",
    ),
    "benefits_minutes": (
        _BASE + "11/TSHC-Board-Public-Package-November-10-2026-v2.pdf",
        "7be9e08ee2c51b5fedffb50dc0b95fb38ff347586f2f8f1786bf60299b264f78",
    ),
}


# The packages name the buyer, project, RFP process and ultimate supplier.
# Project reference numbers come from the exact archived listings below.
PROJECT_PACKAGES = {
    "strategy_request": (
        _BASE + "02/TSHC-QTEC-Public-Material-Package-February-23-2026-v2.pdf",
        "af325e5e0d244ada1a4a203bcde67387c767a8572ff535107c3ac95ad1d556a3",
    ),
    "engagement": (
        "https://www.torontoseniorshousing.ca/wp-content/uploads/2023/12/PUBLIC-TSHC-Board-Meeting-Package-December-8-2023-Updated.pdf",
        "290d7495f873d67a8acf9e2a929012479a329ce8e57c62fb5c3a9abc16b2b8c2",
    ),
    "survey_request": (
        "https://www.torontoseniorshousing.ca/wp-content/uploads/2023/08/PUBLIC-TSHC-Board-Meeting-Package-2023.08.03.pdf",
        "c8a9a76c31a7872c454e2faa02d17704632a3bf880372b279ad0ed69ba492967",
    ),
    "survey": (
        "https://www.torontoseniorshousing.ca/wp-content/uploads/2024/07/TSHC-Public-Board-of-Directors-Meeting-Package-July-18-2024-1.pdf",
        "ddd7efe686abd82366520a6ebd70f95ab6987b8b1f82ce7b0505d012eb3d1080",
    ),
}
PROJECTS = {
    "RFP 25-009": (
        _PORTAL + "99740", "Strategic Planning Consultant",
        "2025-12-16T19:00:00+00:00", "Beam Group", "meals_minutes", 116, "strategy_request",
    ),
    "RFP 23-001": (
        _PORTAL + "61573",
        "Development of Tenant Engagement Model Framework for Toronto Seniors Housing Corporation (TSHC) ",
        "2023-02-06T19:00:00+00:00", "Barnes Management Group", "engagement", 20, None,
    ),
    "RFP 23-005": (
        _PORTAL + "69181",
        "Senior Tenant Experience Survey",
        "2023-08-16T18:00:00+00:00", "Forum Research Inc.", "survey", 29, "survey_request",
    ),
}


def _document(conn, folder, url, digest):
    path = folder / (digest + ".pdf")
    verify_pdf(path, digest)
    held = conn.execute(
        "SELECT kind, sha256, http_status, reference, document_number FROM background_pdf WHERE url=?", (url,)
    ).fetchone()
    if not held:
        return BackgroundPdf(url, kind=_SOURCE, sha256=digest, local_path=str(path))
    if tuple(held) != (_SOURCE, digest, None, None, None):
        raise ValueError(f"Conflicting TSHC Board package at {url}")
    return None


def _project_listing(conn, buyer, ref, url, title, close):
    confirmed = False
    for row in conn.execute("""
        SELECT portal_url,native_ref,title,closing_date,status,source,result_notice,buyer_label
        FROM portal_listing WHERE buyer_id=?
    """, (buyer,)):
        if row[0] == url:
            if (tuple(row[:7]) != (url, ref, title, close, "Awarded", "bonfire", "public_award")
                    or row[7] not in (None, "Toronto Seniors Housing")):
                raise ValueError(f"Conflicting TSHC project notice at {url}")
            confirmed = row[7] is not None
        elif (" ".join((row[2] or "").casefold().split()) == " ".join(title.casefold().split())
              or comparison_reference(_BUYER, row[1]) == ref):
            raise ValueError(f"Conflicting TSHC project notice for {ref}")
    return confirmed


def _projects(conn, buyer, folder, documents, solicitations, awards):
    for ref, (url, title, close, supplier, package, page, earlier) in PROJECTS.items():
        # The April 28 package also supports the meals decision and is
        # already verified with the required packages on every import.
        proof = [(PACKAGES | PROJECT_PACKAGES)[package]]
        if earlier:
            proof.append(PROJECT_PACKAGES[earlier])
        confirmed = _project_listing(conn, buyer, ref, url, title, close)
        pending = not confirmed or any(not (folder / (digest + ".pdf")).is_file() for _, digest in proof)
        # A fresh archive can be incomplete. A previously verified project must
        # retain the notice, department and every supporting package on replay.
        for table, column in (("agency_solicitation", "portal_url"), ("agency_award", "report_url")):
            rows = conn.execute(f"SELECT * FROM {table} WHERE buyer_id=?", (buyer,))
            for row in rows:
                key, other = row["native_ref"], row[column]
                # A separately captured award uses the opportunity URL as
                # both the key and the source. It cannot stand in for a Board row.
                if (table == "agency_award" and row["source"] == "bonfire" and key == other == url
                        and row["value_confidential"] == 0 and row["staff_report_url"] is None
                        and row["publication_date"] is None and row["lot"] is None
                        and row["award_amount_numeric"] == parse_agency_amount(row["award_amount"])):
                    continue
                same_ref = comparison_reference(_BUYER, key) == ref
                same_proof = key == url or other in (url, proof[0][0] + f"#page={page}")
                if table == "agency_award" and row["source"] == _SOURCE and row["supplier_name_raw"] == supplier:
                    # A package can cover other contracts. Match the supplier
                    # too if a prior citation has lost its page or reference.
                    urls = {u.partition("#")[0] for u in (other, row["staff_report_url"]) if u}
                    same_proof |= any(source in urls for source, _ in proof)
                if (same_ref or same_proof) and (pending or key != ref):
                    raise ValueError(f"Conflicting or missing evidence for TSHC project {ref}")
        if pending:
            continue
        for source, digest in proof:
            if (source, digest) not in PACKAGES.values():
                if item := _document(conn, folder, source, digest):
                    documents.append(item)
        solicitations.append(AgencySolicitation(
            buyer, ref, title=title.strip(), status="awarded", portal_url=url, source=_SOURCE,
        ))
        awards.append(AgencyAward(
            buyer, ref, supplier, source=_SOURCE, report_url=proof[0][0] + f"#page={page}",
            staff_report_url=proof[1][0] if earlier else None,
        ))


def import_history(conn, data_dir):
    """Keep agency results on the shared profile and identify TSHC's portion by source."""
    buyer = conn.execute("SELECT id FROM buyer WHERE slug=?", (_BUYER,)).fetchone()
    if not buyer:
        raise ValueError("The shared housing buyer is missing")
    buyer_id = buyer[0]
    solicitations = []
    for ref, title, page, label in (
        ("RFP 25-008", "Holiday Meals - As Required", "98427", "Toronto Seniors Housing"),
        ("RFP 23063", "Employee Benefits Carrier Services Program", "66307", "TCHC/TSHC"),
    ):
        url = _PORTAL + page
        listing = conn.execute(
            "SELECT native_ref, buyer_label, source FROM portal_listing WHERE buyer_id=? AND portal_url=?",
            (buyer_id, url),
        ).fetchone()
        if listing and (listing[0] != ref or listing[1] not in (None, label) or listing[2] != "bonfire"):
            raise ValueError(f"Conflicting Bonfire listing for {ref}")
        solicitations.append(AgencySolicitation(
            buyer_id, ref, title=title, status="awarded", portal_url=url, source=_SOURCE,
        ))

    # The benefits attachment estimates initial costs. Only the change in
    # authorized spending has a confirmed amount and decision date.
    awards = [
        AgencyAward(buyer_id, "RFP 25-008", "Hearty Catering Inc.", "$90,000.00",
                    award_date="2025-10-31", report_url=PACKAGES["meals"][0] + "#page=8", source=_SOURCE),
        AgencyAward(buyer_id, "RFP 25-008", "Hearty Catering Inc.", "$39,591.64",
                    award_date="2026-02-23", report_url=PACKAGES["meals_motion"][0] + "#page=16",
                    source="tshc_board_change_order"),
        AgencyAward(buyer_id, "RFP 23063", "Medavie Blue Cross",
                    report_url=PACKAGES["benefits"][0] + "#page=22", source=_SOURCE),
        AgencyAward(buyer_id, "RFP 23063", "Medavie Blue Cross", "$1,580,000",
                    award_date="2026-07-08", report_url=PACKAGES["benefits_motion"][0] + "#page=7",
                    source="tshc_board_change_order"),
    ]
    folder = Path(data_dir) / "agencies/tshc"
    documents = [item for url, digest in PACKAGES.values() if (item := _document(conn, folder, url, digest))]
    _projects(conn, buyer_id, folder, documents, solicitations, awards)
    return import_agency_rows(
        conn, buyer_id, documents,
        {"agency_solicitation": solicitations, "agency_award": awards},
        partial(comparison_reference, _BUYER),
    )

"""CreateTO competitions distinct from the public MERX rosters and City purchase orders."""

import hashlib
import re
from pathlib import Path

from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation
from toronto_bids.sources.reviewed import import_agency_rows

_SOURCE = "createto_history"
_CITY = "https://www.toronto.ca/"
REPORTS = {
    "leslie-competition.pdf": (
        "https://www.waterfrontoronto.ca/sites/default/files/documents/"
        "jan-27-2021-wdrp-1-leslie-street-lookout---issues-identification.pdf",
        "fbd170ec1cac6fe62d92ce237ea37148ac71af70e711dbddce6ca71195308e41"),
    "leslie-award.pdf": (
        "https://a-us.storyblok.com/f/1017201/x/cc2c67c646/leslie-lookout-park-indigenous-design-brief.pdf",
        "2e61fa3073b900f7353f110a6e5b1fcf2438ba66cd9a899c1965213d44f67525"),
    "modular-audit.pdf": (
        _CITY + "legdocs/mmis/2023/au/bgrd/backgroundfile-237804.pdf",
        "af193acb7e15e0af4f8a6d41d3be3f5c081003f3167e93a860e1520d4df81b08"),
    "modular-authority.pdf": (
        _CITY + "legdocs/mmis/2024/ph/bgrd/backgroundfile-246284.pdf",
        "899f4f6212e56ac06dae718b3903558f6affb6c5e5b2b38154d271d78b1587f0"),
    "modular-housing.html": (
        _CITY + "community-people/housing-shelter/building-affordable-homes/housing-initiatives/"
        "modular-housing-initiative/",
        "7f1081a822a5288407a55f4e157aaac58b5fa343acf137a1f67045fdac8dfe89"),
}
_LES = REPORTS["leslie-competition.pdf"][0] + "#page=2"
_RFP = "RFP #2020-053"
_RFP_NUMBER = re.compile(r"(?:RFP\s*(?:No\.?|#)?\s*)?2020\s*[-–]\s*053\b", re.I)


def _preflight(conn, buyer, folder):
    reports = {url for url, _ in REPORTS.values()}
    for name, (url, digest) in REPORTS.items():
        with (folder / name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"Reviewed CreateTO source hash mismatch at {name}")
        receipt = conn.execute("SELECT sha256, http_status FROM background_pdf WHERE url=?", (url,)).fetchone()
        if receipt and tuple(receipt) != (digest, None):
            raise ValueError(f"Conflicting CreateTO source at {url}")

    # A future publisher record or an earlier import under another key needs
    # review. Keep the City's separate noncompetitive workspace out of this check.
    for table, fields in (
        ("portal_listing", "title, portal_url"),
        ("agency_solicitation", "title, portal_url"),
        ("agency_bid", "NULL, report_url"),
        ("agency_award", "NULL, report_url, staff_report_url"),
    ):
        for ref, source, title, *urls in conn.execute(
            f"SELECT native_ref, source, {fields} FROM {table} WHERE buyer_id=?", (buyer,)
        ):
            if table != "portal_listing" and ref in (_LES, _RFP):
                continue  # Full row check in import_agency_rows.
            # MERX can include a trailing period or print the number only in the title.
            same_number = _RFP_NUMBER.fullmatch((ref or "").strip().removesuffix("."))
            heading = " ".join((title or "").lower().split())
            same_title = _RFP_NUMBER.match(heading) or re.search(
                r"\bleslie (?:slip )?lookout park\W+design competition\b", heading,
            )
            same_report = any(u and u.strip().partition("#")[0] in reports for u in (ref, *urls))
            if source == _SOURCE or same_number or same_title or same_report:
                raise ValueError(f"Conflicting CreateTO reference {ref} in {table}")


def import_history(conn, data_dir):
    """Keep the City-funded design-build contracts off the CreateTO award ledger."""
    row = conn.execute("SELECT id FROM buyer WHERE slug='createto'").fetchone()
    if not row:
        raise ValueError("The CreateTO buyer is missing")
    buyer = row[0]
    _preflight(conn, buyer, Path(data_dir) / "agencies/createto")

    # The fall 2020 competition gives no solicitation number. The jury selected
    # a team. The project brief names only the lead as the contract recipient.
    calls = [
        AgencySolicitation(buyer, _LES, "CreateTO – Leslie Slip Lookout Park design competition",
                           "awarded", source=_SOURCE),
        AgencySolicitation(buyer, _RFP, "CreateTO for the City of Toronto – Modular Housing Initiative "
                           "Phase Two design-build RFP", "awarded", "2020-11-10", "2020-12-04", source=_SOURCE),
    ]
    bids = [
        AgencyBid(buyer, _LES, "Claude Cormier + Associés | gh3 | ARUP", report_url=_LES,
                  status="not_stated", result_stage="Design competition (jury selection)", source=_SOURCE),
        # City audit pp. 55–56 separates qualification, RFP and selection.
        # PH13.5 p. 6 ties this RFP number and issuer to the two City orders.
        AgencyBid(buyer, _RFP, "NRB Modular Solutions", status="not_stated",
                  result_stage="Phase Two RFP (successful proponent)", source=_SOURCE,
                  report_url=REPORTS["modular-housing.html"][0] + "#accordion-background-resources"),
    ]
    awards = [
        AgencyAward(buyer, _LES, "Claude Cormier + Associés", source=_SOURCE,
                    report_url=REPORTS["leslie-award.pdf"][0] + "#page=5"),
    ]
    return import_agency_rows(
        conn, buyer, [], {"agency_solicitation": calls, "agency_bid": bids, "agency_award": awards}, str.strip,
    )

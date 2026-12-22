"""Source-checked Toronto Police Service Board disclosures and procurement decisions."""

from importlib import resources
from pathlib import Path
import re
import tomllib

from toronto_bids.extract import EXTRACTOR_VERSION, cached_contracts
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf
from toronto_bids.sources import tpsb_disclosures, tpsb_minutes, tpsb_submissions
from toronto_bids.sources.reviewed import import_agency_rows, remove_orphan, verify_pdf

_UPLOADS = "https://tpsb.ca/wp-content/uploads/"
_ARCHIVE = _UPLOADS + "download-manager-files/"
_KPMG = _ARCHIVE + "aeminutes_feb24_public.pdf#page=198"
_KPMG_SHA = "9edf46dfe711bb99a679b8fd448451a9dc907df33d24e26c0f40fb82fc30489e"
_APPENDIX = _ARCHIVE + "aeminutes_feb24_public.pdf#page=199"
_APPENDIX_SHA = "66a40d24a0de55999495c010711be00d75d2f1df4306f1aebfd81775d1fa516d"

# MERX reused 2016-21. The September RFS and November RFP have different
# scopes and suppliers. The latter's first extension has no reference in cache.
_ADVISOR = _ARCHIVE + "51minutes_nov17_public_web.pdf#page=114"
_ADVISOR_SHA = "77c1c519933faed34a17d03c2014bff25049de31600e08b34cf4565e2463c9a3"
_HR = _ARCHIVE + "61minutes_public_august24.pdf#page=247"
_HR_SHA = "756f20f63c2d7b2fdf5fc0f6efae91a72258fa084104a38bce63edf612ce45f8"
_HR_TITLE = "Professional services for the development of an Organizational Competency Framework"
_HR_EXTENSION = "Human Resources Professional Services (contract extension for promotional process review)"

# Each A.I.M.S. decision covers one year at $84,000 and gives the Chief
# discretion to exercise two more years. The cache split the first option
# amount into a second award and included both options in the later award.
_PARADIGM = "Paradigm Business Systems North America"
_AIMS = {
    _ARCHIVE + "ccpublic_minutes_july29.pdf#page=106": (
        "2151c188987c7f59e6fffa87d5cd7c3fadca6b80172e8450ba4d170b6f80ceb0",
        "2021-07-29", ["$84,000", "$168,000"],
    ),
    _ARCHIVE + "2cpublic_minutes_nov12.pdf#page=87": (
        "a380b7adb97c21ca1392d0d773a032e8a8602179bd012da56f69e993972ef74a",
        "2024-11-12", ["$252,000"],
    ),
}

# The appendix tables call these grouped purchases "Confidential/Covert".
# Match slice digest, original extraction position and printed total together.
_TOTALS = {
    _ARCHIVE + "aapublic_minutes_june19.pdf#page=189": (
        "b82d5a753d859430ded0c1260e7bf9aede4fbb2b490bd7f858d1cd3f6ba791ea", {56: "$439,239"}),
    _ARCHIVE + "aepublic_minutes_may20.pdf#page=76": (
        "1c942889b07a157367f474be016e3741dad3068d6b99de0201dbb74d53ddeace", {41: "$2,425,498"}),
    _ARCHIVE + "23public_minutes_may2.pdf#page=308": (
        "2650257a5dc81ed69730a931b86145977d83c8c8cad0bce465947a40ad1e539f", {44: "$1,166,299", 61: "$28,450"}),
    _UPLOADS + "2026/04/PUBLIC_MINUTES_MAY18-1.pdf#page=211": (
        "3e0abc9c3367fc5daa683cc5977ec5628f7be0e15bf54c614a9afd3a447ad2ed", {60: "$1,002,844", 79: "$189,459"}),
    _ARCHIVE + "f4public_minutes_may31.pdf#page=189": (
        "e3191e2289e35ba0d56af81fe391cb0a94cfed2b119fd32e27d6060bb1127c44", {55: "$2,671,889"}),
    _ARCHIVE + "37public_mibutes_-_june_12_2025.pdf#page=412": (
        "765a69992be0464d25fa815dd921757dc0d9ead79893e35036254432e2ce051e", {50: "$3,313,808", 71: "$68,961"}),
    _UPLOADS + "2026/10/Public-Minutes-July-23-2026_.pdf#page=326": (
        "72a9c1fa8c607f56efbcb0f9662aede57095f5df5cbcd7f02c59bab3d2d8ecbf", {71: "$1,919,791", 81: "$3,886,218"}),
}


def _award_matches(contract, names, amount):
    awards = contract.get("awards", [])
    return (len(awards) == 1 and awards[0].get("supplier_name") in names
            and awards[0].get("amount_raw") == amount)


def _single_award(contract, names, amount):
    return (not contract.get("bids") and not contract.get("reference")
            and _award_matches(contract, names, amount))


def _has_kpmg_retainer(conn):
    row = conn.execute(
        "SELECT bp.url, ec.result_json FROM background_pdf bp JOIN extraction_cache ec ON ec.sha256=bp.sha256 "
        "WHERE bp.url=? AND bp.sha256=? AND bp.kind='agency_board' AND bp.http_status IS NULL "
        "AND ec.extractor_version=?", (_APPENDIX, _APPENDIX_SHA, EXTRACTOR_VERSION),
    ).fetchone()
    if not row:
        return False
    claims = cached_contracts(row)
    return len(claims) == 1 and _single_award(claims[0], {"KPMG LLP"}, "$265,000.00")


def _review_2016(row, contracts):
    if row["url"] == _ADVISOR and row["sha256"] == _ADVISOR_SHA:
        firm = "Sandra Buckler, c.o.b. as Mountain Pass Communications"
        if len(contracts) != 1:
            raise RuntimeError("Changed RFS 2016-21 report")
        call = contracts[0]
        if (call.get("reference") != "RFS #2016-21" or call.get("decision_date") != "2016-11-17"
                or call.get("posted_date") != "2016-09-06" or call.get("declared_submissions") != 13
                or call.get("bids") or not _award_matches(call, {firm}, "$278,000")):
            raise RuntimeError("Changed RFS 2016-21 result")
        # P266 identifies the successful interviewee among the 13 responses.
        call["bids"] = [dict(supplier_name=firm, status="not_stated")]
        call["awards"][0]["amount_raw"] = "approximately $278,000 (including taxes)"
    if row["url"] == _HR and row["sha256"] == _HR_SHA:
        firm = "Korn Ferry Hay Group"
        if len(contracts) != 2:
            raise RuntimeError("Changed RFP 2016-21 report")
        original, additional = contracts
        bids = original.get("bids", [])
        if (original.get("reference") != "2016-21" or original.get("posted_date") != "2016-11-08"
                or original.get("title") != _HR_TITLE or len(bids) != 1 or bids[0].get("supplier_name") != firm
                or bids[0].get("amount_raw") not in (None, "$200,500")
                or not _award_matches(original, {firm}, "$200,500")
                or additional.get("decision_date") != "2017-08-24"
                or not _single_award(additional, {firm}, "$330,864")):
            raise RuntimeError("Changed RFP 2016-21 result")
        # P196, pp. 247–249. The original cost was published as an award.
        # Only the identity and compliance of the highest-scoring bid are stated.
        original["reference"] = additional["reference"] = "RFP #2016-21"
        bids[0].update(amount_raw=None, amount_basis=None, price_header=None)


def review_contracts(row, contracts, conn):
    """Preserve neighboring URL ordinals and the stored extraction when omitting a claim."""
    url = row["url"]
    _review_2016(row, contracts)
    if url in _AIMS and len(contracts) == 1:
        digest, date, amounts = _AIMS[url]
        contract = contracts[0]
        awards = contract.get("awards", [])
        if (row["sha256"] == digest and contract.get("decision_date") == date
                and not contract.get("bids") and not contract.get("reference")
                and [(a.get("supplier_name"), a.get("amount_raw")) for a in awards]
                == [(_PARADIGM, amount) for amount in amounts]):
            contract["awards"] = [dict(awards[0], amount_raw="$84,000")]
    if url in _TOTALS:
        digest, totals = _TOTALS[url]
        if row["sha256"] == digest:
            for index, contract in enumerate(contracts, 1):
                if (index in totals and (contract.get("title") or "").startswith("Confidential/Covert")
                        and _single_award(contract, {"Various", "Confidential/Covert"}, totals[index])):
                    contract["awards"] = []
    # P42 is the ratification of the very same retainer detailed in Appendix A.
    if (url == _KPMG and row["sha256"] == _KPMG_SHA and len(contracts) == 1
            and _single_award(contracts[0], {"KPMG LLP"}, None) and _has_kpmg_retainer(conn)):
        contracts[0]["awards"] = []
    contracts = tpsb_minutes.review_changes(row, contracts, conn)
    contracts = tpsb_disclosures.review_contracts(row, contracts, conn)
    return tpsb_submissions.review_contracts(row, contracts, conn)


def clean_solicitations(conn, buyer_id):
    """Remove only unused fallback keys from the exact reviewed reports."""
    # The bare number alone could also identify the unrelated September RFS.
    if conn.execute(
        """SELECT 1 FROM agency_solicitation WHERE buyer_id=? AND native_ref='2016-21'
           AND source='tpsb_board' AND title=? AND portal_url IS NULL""", (buyer_id, _HR_TITLE),
    ).fetchone():
        remove_orphan(conn, buyer_id, "tpsb_board", "2016-21", _HR, _HR_SHA)
    remove_orphan(conn, buyer_id, "tpsb_board", _HR + "#2", _HR, _HR_SHA)
    conn.execute(
        """UPDATE agency_solicitation SET title=?
           WHERE buyer_id=? AND source='tpsb_board' AND native_ref='RFP #2016-21' AND title=?
             AND EXISTS (SELECT 1 FROM agency_bid b JOIN background_pdf f ON f.url=b.report_url
                         WHERE b.buyer_id=? AND b.source='tpsb_board' AND b.native_ref='RFP #2016-21'
                           AND f.url=? AND f.sha256=?)""",
        (_HR_TITLE, buyer_id, _HR_EXTENSION, buyer_id, _HR, _HR_SHA),
    )
    for url, (digest, totals) in _TOTALS.items():
        for index in totals:
            remove_orphan(conn, buyer_id, "tpsb_board", f"{url}#{index}", url, digest)
    if _has_kpmg_retainer(conn):
        remove_orphan(conn, buyer_id, "tpsb_board", _KPMG, _KPMG, _KPMG_SHA)
    tpsb_disclosures.clean_solicitations(conn, buyer_id)
    tpsb_minutes.clean_solicitations(conn, buyer_id)


_SOURCE = "tpsb_history"
_MERX = "https://www.merx.com/public/supplier/interception/view-notice/"


def _meetings():
    resource = resources.files("toronto_bids.data").joinpath("tpsb_history.toml")
    return tomllib.loads(resource.read_text(encoding="utf-8"))


def _legacy_ref(raw):
    # Older references have seven digits and may include the solicitation type.
    refs = set(re.findall(r"(?<!\d)(\d{7})\s*[-–—]\s*(\d{2})(?![\dA-Za-z-])", raw))
    if len(refs) > 1:
        raise ValueError(f"Ambiguous Toronto Police reference {raw}")
    return "-".join(refs.pop()) if refs else None


def import_history(conn, data_dir):
    """Import reviewed public meetings without altering MERX listings or automated slices."""
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-police-service'").fetchone()
    if not buyer:
        raise ValueError("The Toronto Police Service buyer is missing")
    buyer_id = buyer[0]
    data = _meetings()
    folder = Path(data_dir) / "agencies" / "tpsb"
    for filename, digest in data["documents"].values():
        verify_pdf(folder / (digest + ".pdf"), digest)
        base = conn.execute(
            "SELECT sha256, http_status FROM background_pdf WHERE url=?", (_ARCHIVE + filename,),
        ).fetchone()
        if base and tuple(base) != (digest, None):
            raise ValueError(f"Conflicting Toronto Police meeting package {filename}")

    documents, solicitations, bids, awards = [], [], [], []
    for ref, item in data["items"].items():
        filename, digest = data["documents"][item["date"]]
        url = f"{_ARCHIVE}{filename}#page={item['page']}"
        portal = _MERX + item["notice"]
        listing = conn.execute(
            "SELECT native_ref FROM portal_listing WHERE buyer_id=? AND portal_url=?", (buyer_id, portal),
        ).fetchone()
        if listing and _legacy_ref(listing[0] or "") != ref:
            raise ValueError(f"Conflicting MERX reference for {ref}")
        prior = conn.execute(
            "SELECT kind, sha256, http_status FROM background_pdf WHERE url=?", (url,),
        ).fetchone()
        if prior and tuple(prior) != (_SOURCE, digest, None):
            raise ValueError(f"Conflicting Toronto Police report for {ref}")
        if not prior:
            # Keep the complete meeting eligible for the normal TPSB slicer on a fresh archive.
            documents.append(BackgroundPdf(
                url, kind=_SOURCE, sha256=digest, local_path=str(folder / (digest + ".pdf")),
            ))
        solicitations.append(AgencySolicitation(
            buyer_id, ref, title=item["title"], status="awarded", closing_date=item.get("closed"),
            portal_url=portal, source=_SOURCE,
        ))
        for bid in item["bids"]:
            bids.append(AgencyBid(
                buyer_id, ref, bid["name"], bid.get("amount"), report_url=url, source=_SOURCE,
                hst_basis=bid.get("basis"), price_header=bid.get("header"),
                status=bid.get("status", "not_stated"), result_stage=bid.get("stage", "Submissions"),
            ))
        for award in item["awards"]:
            awards.append(AgencyAward(
                buyer_id, ref, award["name"], award.get("amount"),
                award_date=item["date"], report_url=url, source=_SOURCE,
            ))
    return import_agency_rows(
        conn, buyer_id, documents,
        {"agency_solicitation": solicitations, "agency_bid": bids, "agency_award": awards},
        _legacy_ref,
    )

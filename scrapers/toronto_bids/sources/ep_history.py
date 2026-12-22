"""Exhibition Place selections documented in the histories of later staff reports."""

from functools import partial
from pathlib import Path

from toronto_bids.linking.agency_reference import comparison_reference
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf
from toronto_bids.sources import ep_review, ep_schedules
from toronto_bids.sources.reviewed import import_agency_rows, verify_pdf

_BUYER = "exhibition-place"
_SOURCE = "ep_history"

# Physical page, reported approval day, scope and recipients as printed in later histories.
# The original minutes in ep_schedules take precedence for the confirmed approval date.
# The later staff reports concern different terms, sometimes with the same firm.
_SELECTIONS = {
    259485: (3, "2003-04-25", "Bandshell Park Redevelopment Opportunity – restaurant lease", "1475530 Ontario Inc."),
    124442: (2, "2015-03-06", "Partition wall systems maintenance and repair", "Corflex Partitions Inc."),
    124443: (2, "2015-03-06", "Bi-directional communication system maintenance",
             "Mobile Business Communications Ltd."),
    131378: (2, "2015-04-21", "Building automation maintenance, testing and repair", "Johnson Controls"),
    131329: (2, "2015-04-21", "Housekeeping services", "Kleenway", "Impact Cleaning Services"),
    131379: (2, "2015-09-04", "HVAC maintenance and repairs", "Superior"),
    133755: (2, "2015-09-04", "CCTV and security system services", "AC Technical Systems Ltd."),
    133687: (2, "2013-10-25", "Elevator and escalator testing, repairs and maintenance", "CEE"),
    133688: (2, "2015-09-04", "Mechanical thermal insulation repair and installation", "Furcon"),
    133689: (2, "2015-09-04", "Pest control services", "Steritech"),
    137211: (2, None, "Non-exclusive supply of hardware and building products (September 2015)", "Rona Inc."),
    137212: (2, None, "Janitorial products (November 2015)", "Mister Chemical"),
    137213: (2, None, "Uniform clothing (November 2015)", "Five Star"),
    147855: (2, "2016-02-12", "Sheet metal contractor services", "De Courcy Steel Ltd."),
    147856: (2, "2016-02-12", "Supply and delivery of HVAC filters", "Dafco Filtration Group"),
    165301: (2, "2017-07-27", "Locksmith supplies", "Hardware Agencies"),
    165305: (2, "2017-07-27", "Sprinkler and fire protection system services", "Troy Life and Fire Safety Ltd"),
    165307: (2, "2017-05-18", "Engineering safety review and assessment services", "2122654 Ontario Inc."),
    241069: (2, "2018-11-15", "Non-exclusive snow removal", "R. Galati Contracting Ltd."),
    252590: (2, "2018-11-01", "Non-exclusive asphalt patch repairs", "Battista"),
    # Consultant engagements. Three reports establish retention but no approval day.
    223087: (3, "2012-05-25", "Consulting for the food and beverage services RFP", "fsSTRATEGY"),
    133691: (2, "2015-04-15", "Grounds-wide parking study funded by MLSE", "WSP Canada Inc."),
    131392: (2, "2018-01-30", "Pedestrian connection design concept", "NORR Limited"),
    133728: (1, None, "CEO recruitment assistance", "Odgers Berndston"),
    167525: (3, None, "Traffic management plan for TFC matches at BMO Field", "WSP"),
    248231: (2, None, "Economic impact study of 2023 events", "HLT Advisory Inc"),
}

# The histories in 165301 and 241069 cite these item identifiers explicitly.
# Guard against importing the underlying approval twice if the older archive arrives.
_PRIOR_ITEMS = {"2018.EP15.19"} | {r["item"] for r in ep_schedules.CALLS.values() if "item" in r}
_PRIOR_NUMBERS = {n for r in ep_schedules.CALLS.values() for n in ep_schedules.comparison_numbers(r)}

# The reissue reports (249268 p. 2 and 287714 p. 3) identify the original
# projects and dates. Only the matching notices give the original numbers.
_ORIGINALS = {
    249268: ("EP109-2024", "82793", "Renovations to Security Office", "2024-07-25", "2024-08-14"),
    287714: ("EP103-2026", "102694", "Parking Lot CP853 Rehabilitation", "2026-02-12", "2026-03-10"),
}

# These reports are additional to the existing EP decision register.
_ADDITIONAL = {
    133691: ("2019.EP3.18", "918734f6d67d61b88d468d47fae048bb13cb2fb7bdecd21ec0d5a4ebd6413e66"),
    133728: ("2019.EP3.3", "c83d22c99ddad68e79553bda3cc14744ec48ab5e1472ff97fbe5e0926ae56b9a"),
    167525: ("2021.EP18.5", "303c280ed3b4db60a1f1d43047dd2dd9d76b5cbdc9757cd4535424923677230c"),
    248231: ("2024.EP11.11", "0098c7c21dc5d80581afe88c759dece5b7d0bfdf99cca36b5bc2101429aa7a59"),
    259485: ("2025.EP19.2", "5205eaf55661b6ee000cb8cda691d7cd88b8b10565e45229c58ea0ac79877370"),
}
REPORTS = {doc: ep_review.REPORTS[doc][:2] for doc in (*_SELECTIONS, *_ORIGINALS) if doc not in _ADDITIONAL}
for _doc, (_item, _digest) in _ADDITIONAL.items():
    REPORTS[_doc] = (f"https://www.toronto.ca/legdocs/mmis/{_item[:4]}/ep/bgrd/backgroundfile-{_doc}.pdf", _digest)
REPORTS.update(ep_schedules.REPORTS)


def _verify_sources(conn, folder):
    documents = []
    for doc, (url, digest) in REPORTS.items():
        path = folder / (digest + ".pdf")
        verify_pdf(path, digest)
        held = conn.execute(
            "SELECT reference, kind, sha256, http_status, document_number FROM background_pdf WHERE url=?", (url,),
        ).fetchone()
        if doc in ep_schedules.REPORTS:
            item = ep_schedules.CALLS.get(doc, {}).get("item")
            # The Board corpus is replayed independently. Keep earlier schedules and minutes
            # outside it, retaining any already verified active document under its original ID.
            if not held:
                documents.append(BackgroundPdf(url, reference=item, kind=_SOURCE, sha256=digest, local_path=str(path)))
                continue
            if tuple(held) == (item, _SOURCE, digest, None, None):
                continue
        else:
            item = _ADDITIONAL[doc][0] if doc in _ADDITIONAL else ep_review.REPORTS[doc][2]
        if held and (held[0] not in (None, item, item and item.rsplit(".", 1)[0])
                     or tuple(held[1:]) != ("agency_board", digest, None, None)):
            raise ValueError(f"Conflicting Exhibition Place report {url}")
    return documents


def _check_references(conn, buyer, calls):
    refs = {call.native_ref for call in calls}
    # Other EP Board rows can legitimately cite the same PDF for a later term.
    # The page-specific keys identify these earlier decisions separately.
    evidence = refs | {c.portal_url for c in calls if c.portal_url}
    other_reports = {REPORTS[n][0] for n in (*_ADDITIONAL, *ep_schedules.CALLS)}
    other_reports.update(
        REPORTS[table["file"]][0] for r in ep_schedules.CALLS.values() for table in r.get("tables", [])
        if "file" in table
    )
    for table, links in (
        ("agency_solicitation", "portal_url"),
        ("agency_bid", "report_url"),
        ("agency_award", "report_url, staff_report_url"),
    ):
        for ref, source, *urls in conn.execute(
            f"SELECT native_ref, source, {links} FROM {table} WHERE buyer_id=?", (buyer,),
        ):
            if ref in refs:
                continue  # import_agency_rows checks the complete row for each expected key.
            points_here = any(
                url in evidence or url.partition("#")[0] in other_reports
                or url.upper().rpartition("?ITEM=")[2] in _PRIOR_ITEMS
                for url in (value.strip() for value in (ref, *urls) if value)
            )
            if (source == _SOURCE or points_here or ref.upper() in _PRIOR_ITEMS
                    or "".join(c for c in ref if c.isdigit()) in _PRIOR_NUMBERS):
                raise ValueError(f"Conflicting Exhibition Place reference {ref} in {table}")


def _mentions(raw, ref):
    try:
        return comparison_reference(_BUYER, raw) == ref
    except ValueError:
        # An ambiguous bundled reference can block a match but cannot establish one.
        return ref.casefold() in raw.casefold()


def _original_tenders(conn, buyer):
    notices = list(conn.execute(
        """SELECT portal_url, native_ref, title, closing_date, status, source, result_notice, posted_date, buyer_label
           FROM portal_listing WHERE buyer_id=?""", (buyer,),
    ))
    for ref, number, title, issued, closed in _ORIGINALS.values():
        url = "https://explace.bonfirehub.ca/opportunities/" + number
        # Scope and the original close are unique in the reviewed notices.
        # A second URL under an equivalent number also requires fresh review.
        matches = [tuple(n) for n in notices if n["portal_url"] == url or _mentions(n["native_ref"], ref)]
        if not matches:
            continue
        expected = (url, ref, title, closed + "T16:00:00+00:00", "Cancelled",
                    "bonfire", "no_public_award", None, None)
        same_scope = [
            n for n in notices if (n["closing_date"] or "")[:10] == closed
            and (not (n["title"] or "").strip() or " ".join(n["title"].split()).casefold() == title.casefold())
        ]
        if matches != [expected] or len(same_scope) != 1:
            raise ValueError(f"Conflicting original Exhibition Place tender {ref}")
        yield AgencySolicitation(buyer, ref, title, "cancelled", issued, closed, url, _SOURCE)


def import_history(conn, data_dir):
    """Keep each earlier selection separate from the later tender and its prices."""
    row = conn.execute("SELECT id FROM buyer WHERE slug=?", (_BUYER,)).fetchone()
    if not row:
        raise ValueError("The Exhibition Place buyer is missing")
    buyer = row[0]
    documents = _verify_sources(conn, Path(data_dir) / "agencies/ep")
    calls, bids, awards = list(_original_tenders(conn, buyer)), [], []
    for doc, (page, date, title, *suppliers) in _SELECTIONS.items():
        ref = f"{REPORTS[doc][0]}#page={page}"
        calls.append(AgencySolicitation(buyer, ref, title, "awarded", source=_SOURCE))
        for name in suppliers:
            awards.append(AgencyAward(buyer, ref, name, award_date=date, report_url=ref, source=_SOURCE))
        # The lease report explicitly identifies the only restaurant proposal.
        # Improvements financed by the tenant are outside the procurement price.
        if doc == 259485:
            tenant, = suppliers
            bids.append(AgencyBid(buyer, ref, tenant, report_url=ref, source=_SOURCE, status="not_stated",
                                  result_stage="2002 expression of interest (restaurant proposal)"))
    updates = ep_schedules.add_schedules(conn, buyer, REPORTS, _SELECTIONS, calls, bids, awards)
    _check_references(conn, buyer, calls)
    if not conn.in_transaction:
        conn.execute("BEGIN")
    conn.execute("SAVEPOINT ep_history")
    try:
        result = import_agency_rows(
            conn, buyer, documents, {"agency_solicitation": calls, "agency_bid": bids, "agency_award": awards},
            partial(comparison_reference, _BUYER),
        )
        ep_schedules.upgrade(conn, updates)
        return result
    except Exception:
        conn.execute("ROLLBACK TO ep_history")
        raise
    finally:
        conn.execute("RELEASE ep_history")

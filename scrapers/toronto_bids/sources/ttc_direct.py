"""TTC Board approvals of direct orders and purchases under other issuers' agreements."""

from datetime import date
from importlib import resources
from pathlib import Path
import re
import tomllib

from toronto_bids.linking.agency_reference import normalize_agency_reference
from toronto_bids.linking.supplier import supplier_key
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation
from toronto_bids.sources import ttc_confirmations, ttc_minutes, ttc_submissions
from toronto_bids.sources.reviewed import import_agency_rows, report_references, report_urls

BUYER = "toronto-transit-commission"
SOURCE = "ttc_board"


def reports():
    data = resources.files("toronto_bids.data").joinpath("ttc_direct.toml")
    return tomllib.loads(data.read_text(encoding="utf-8"))["reports"]


def documents(review):
    """All required source URLs, SHA-256 digests and public archive roles."""
    yield from ttc_submissions.documents(review)


def _printed_amount(amount, vote):
    """Match both currency labels when the decision separates the two amounts with prose."""
    if "USD" not in amount:
        return amount in vote
    first, _, second = amount.partition(" (")
    if not second.endswith(")"):
        return False
    second = second.removeprefix("approximately ").removesuffix(")")
    normalized = vote.replace("U.S (USD)", "USD").replace("Canadian (CAD)", "CAD")
    return first in normalized and second in normalized


def _check_prior(item, support, vote):
    supplier, amount, lot = item["prior"]
    if (supplier not in support or len(item["awards"]) != 1 or item["awards"][0][0] != supplier
            or lot == item["awards"][0][2] or "This amount is in addition to" not in vote
            or "already been authorized by the Chief Executive Officer" not in vote
            or "authorization from the CEO for a partial order of 125" not in support
            or not _printed_amount(amount, vote) or not _printed_amount(amount, support)):
        raise ValueError(f"Missing prior TTC authority for {supplier}")


def _check_deferral(conn, item, support, vote):
    staff, decision = item["related"]
    proposal, delay = item["deferred"]
    original = ttc_submissions._passage(conn, staff, proposal)
    deferred = ttc_submissions._passage(conn, decision, delay)
    if (staff[2] != "ttc_archive_report" or decision[2] != "ttc_archive_decision"
            or original not in vote or "The Board deferred this item" not in deferred
            or "December 16, 2015" not in deferred or "December 16, 2015 Resubmitted January 21, 2016" not in support):
        raise ValueError(f"Missing TTC deferral for {staff[0]}")


def _check_meeting(root, item, vote):
    """The undated decision sheets link to a dated meeting with the same motion."""
    (url, digest, role), = item["related"]
    if role != "inline":
        raise ValueError(f"Unexpected TTC meeting receipt for {url}")
    page = (root / "pages" / (digest + ".html")).read_text(encoding="utf-8")
    body = ttc_minutes._meeting(page, item["date"])
    links = body.xpath("//a/@href")
    passage = ttc_minutes._passage(body, *item["meeting"])
    motion = passage[passage.index("1. "):].removesuffix(" Approved").rstrip(".")
    if (item["staff"][0] not in links or item["decision"][0] not in links
            or not passage.endswith(" Approved") or not motion or motion not in vote):
        raise ValueError(f"Conflicting TTC minutes for {url}")


def _check_limit(item, vote, support, supplier, amount):
    printed = item.get("short_name", supplier)
    if (printed.removesuffix(".") not in vote
            or printed != supplier and (supplier not in support or not supplier.startswith(printed + " "))):
        raise ValueError(f"Unconfirmed TTC supplier {supplier}")
    if "card_limit" in item:
        # The authority covers TTC staff purchases on cards, not fees to the bank.
        if (amount or "agreement with the Bank of Montreal" not in vote or item["card_limit"] not in vote
                or "for the purchase of non-repetitive" not in support or "authorized TTC staff" not in support):
            raise ValueError("Unconfirmed TTC purchasing card agreement")
    elif "new contract with Bechtel" in vote:
        if amount != "$3,000,000 plus HST" or "$3,000,000 plus applicable HST" not in vote:
            raise ValueError("Unconfirmed TTC closeout limit")
    elif not amount or not _printed_amount(amount, vote):
        raise ValueError(f"Unconfirmed TTC limit for {supplier}")


def _check_bid(item, support, name, status, price="", lot="", header=""):
    if status == "no_bid" and ("did not submit a bid" not in support or "revised estimated quantities" not in support):
        raise ValueError(f"Unverified TTC non-response for {name}")
    if not price:
        return
    if header == "Final Proposal":
        # In the PDF text the Current, Final Proposal and Savings columns interleave.
        rate, _, unit = price.partition(" per month per ")
        columns = rf"{re.escape(lot)} (?:\$\S+|N/A(?: \(\$\S+\))?) {re.escape(rate)} "
        suffix = rf"(?:\$\S+|N/A) \(Per month / per {re.escape(unit)}\)"
        confirmed = "Final Item Current $ Savings Proposal" in support and re.search(columns + suffix, support)
    elif header == "Total Bid USD (HST Included)":
        confirmed = (item.get("hst_basis") == "including" and price.endswith(" USD")
                     and f"{header} {price.removesuffix(' USD')}" in support)
    else:
        confirmed = price in support
    if not confirmed:
        raise ValueError(f"Missing TTC quotation evidence for {name}")


def _check_city_roster(conn, item, support, vote):
    """Use the voted allocations, checked against the table of original limits."""
    later, = item["related"]
    history = " ".join(ttc_submissions._passage(conn, later, quote) for quote in item["corroboration"])
    if (later[2] != "ttc_archive_document" or later[1] == item["staff"][1]
            or "not to proceed with a TTC RFP" not in support or "17 recommended companies" not in support
            or "KPMG $107,000 $75,000 $183,000" not in support
            or "July 2011 Board meeting to award contracts to seventeen" not in history
            or "KPMG $182,000" not in history or "Total $14,999,000" not in history
            or "Total Upset Limit Amount all contracts / $15,000,000" not in vote):
        raise ValueError("Changed TTC roster evidence")
    categories = {
        "Standard services": 1_275_000,
        "Document and information management": 107_000,
        "Data warehousing and business intelligence": 75_000,
        "Geospatial services": 125_000,
    }
    limits = []
    for i, (name, amount, lot) in enumerate(item["awards"], 1):
        labels = lot.split(", ")
        limit = sum(categories.get(label, 0) for label in labels)
        if (not set(labels) <= categories.keys() or len(set(labels)) != len(labels)
                or f"{i}. {name} / {amount}" not in vote.replace("$ ", "$") or f"${limit:,}" != amount):
            raise ValueError(f"Changed TTC roster allocation for {name}")
        limits.append(limit)
    if len(limits) != 17 or sum(limits) != 14_999_000:
        raise ValueError("Changed TTC roster total")


def _inline_vote(root, item):
    _, digest, _ = item["decision"]
    page = (root / "pages" / (digest + ".html")).read_text(encoding="utf-8")
    body = ttc_minutes._meeting(page, item["date"])
    vote = ttc_minutes._passage(body, *item["motion"])
    if (item["staff"][0] not in body.xpath("//a/@href") or vote != item["approval"]
            or "It is recommended that the Commission" not in vote or not vote.endswith(" Approved")):
        raise ValueError("Missing TTC vote in meeting minutes")
    return vote


def _check_inventory(item, support, vote):
    """An approved inventory limit and a negotiated offer have different amounts."""
    (name, limit), = item["awards"]
    if item["decision"][2] == "inline":
        motion = vote.removeprefix(item["motion"][0]).strip().removesuffix(" Approved")
    else:
        day = date.fromisoformat(item["date"])
        heading = f"The Board on {day:%B} {day.day}, {day.year} adopted the following: 1. "
        if not vote.startswith(heading):
            raise ValueError("Missing TTC rail parts approval")
        motion = vote.removeprefix(heading)
    if (not motion or motion not in support or "three-year inventory supply contract" not in motion
            or "including applicable taxes" not in motion
            or ttc_minutes._allocations(motion, []) != [(name, limit)]
            or not re.search(rf"(?<![\d,]){item['inventory']:,} (?:part types|items) are being recommended", support)
            or f"{name} (" not in support or "was invited to submit a proposal" not in support):
        raise ValueError(f"Conflicting TTC inventory approval for {name}")

    bids = [[name, "not_stated"]]
    if "initial total proposed value" in support:
        initial = re.search(r"initial total proposed value was (\$[\d,]+\.\d\d) based on ([\d,]+) part types", support)
        if (not initial or "original submission contained numerous and significant errors" not in support
                or "submitted a revised bid" not in support):
            raise ValueError("Missing TTC initial proposal correction")
        amount, types = initial.groups()
        bids = [
            [name, "not_stated", amount, f"Initial proposal, {types} types, superseded", "Initial total proposed value"],
            [name, "not_stated", "", "Revised bid"],
        ]
    elif "the revised pricing" not in support and "provided a proposal" not in support:
        raise ValueError(f"Missing TTC inventory proposal from {name}")
    if item["bids"] != bids or item.get("hst_basis"):
        raise ValueError(f"Conflicting TTC inventory proposal from {name}")


def _check_city_contracts(conn, item, support, vote):
    """These City competitions led to distinct TTC contracts, with the votes in the minutes."""
    if item["bids"]:
        raise ValueError("Unexpected City bids on TTC contracts")
    if "corroboration" in item:
        _check_city_roster(conn, item, support, vote)
        return
    # Voice/data services under the City's 2003 and 2010 agreements.
    if ("to Bell Canada" not in vote or "City" not in support
            or re.findall(r"\$[\d,]+", vote) != [row[1] for row in item["awards"]]):
        raise ValueError("Inconsistent TTC telecommunications limits")
    for name, amount, lot in item["awards"]:
        if name != "Bell Canada" or f"{amount} for {lot.lower()}" not in vote or amount not in support:
            raise ValueError(f"Unconfirmed TTC telecommunications order for {lot}")


def _wheel_trans(conn, item, vote, support):
    """The master agreement has two TTC orders. Only the second has its own published ceiling."""
    statement, minutes = item["related"]
    accounts = ttc_submissions._passage(conn, statement, item["statement"])
    resolution = ttc_submissions._passage(conn, minutes, item["minutes"])
    first, lot = item["wheel_trans"]
    (name, amount, scope), = item["awards"]
    motion = vote.partition("as follows: ")[2]
    if (statement[2] != "ttc_archive_report" or minutes[2] != "ttc_archive_minutes"
            or len({doc[1] for doc in (item["staff"], item["decision"], statement, minutes)}) != 4
            or item["bids"] or item["date"] != "2017-09-05" or first != "2017-03-16"
            or lot != "20 Wheel-Trans mini-buses"
            or scope != "60 Wheel-Trans mini-buses including change allowance"
            or "Metrolinx released RFP-2016-TPI-009" not in support
            or "Metrolinx signed the master agreement with Creative Carriage Ltd on December 29, 2016" not in support
            or "currently contracted with Creative Carriage for the procurement of 20" not in support
            or f"On March 16, 2017, {name} was awarded a contract for the purchase of 20" not in accounts
            or "On September 5, 2017, the Board authorized the procurement of an additional 60" not in accounts
            or "the contract was awarded to Creative Carriage" not in accounts
            or "$14.8 million with 11 buses delivered to TTC at a cost of $2.1 million" not in accounts
            or "the Board adopted the recommendations" not in resolution or not resolution.endswith(" Approved")
            or not motion or motion not in resolution or motion not in support
            or f"procurement of 60 new low floor Wheel-Trans mini-buses to {name} in the amount of {amount}" not in motion
            or amount != "$11,400,000.00" or "$11,100,000.00 inclusive" not in motion
            or "$300,000.00 inclusive" not in motion or "upset limit change allowance" not in motion):
        raise ValueError("Conflicting TTC and Metrolinx orders for Wheel-Trans")


def _check_vote(conn, root, item):
    staff, decision = item["staff"], item["decision"]
    vote_kind = "ttc_archive_document" if "inventory" in item else "ttc_archive_decision"
    if (staff[2] not in {"ttc_archive_document", "ttc_archive_report"}
            or decision[2] not in {vote_kind, "inline"} or decision[1] == staff[1]
            or "reference" in item or not item["support"] or not item["awards"]
            or ttc_confirmations.fingerprint(item, []) != item["review"]):
        raise ValueError(f"Changed TTC purchase review for {staff[0]}")
    support = " ".join(ttc_submissions._passage(conn, staff, quote) for quote in item["support"])
    vote = (_inline_vote(root, item) if decision[2] == "inline" else
            ttc_submissions._passage(conn, decision, item["approval"]))
    if "inventory" in item:
        _check_inventory(item, support, vote)
        return support
    if decision[2] == "inline":
        _check_city_contracts(conn, item, support, vote)
        return support
    day = date.fromisoformat(item["date"])
    if "meeting" in item:
        _check_meeting(root, item, vote)
    elif f"{day:%B} {day.day}, {day.year}" not in vote:
        raise ValueError(f"Missing dated TTC approval for {staff[0]}")
    action = ("award", "enter into an agreement", "enter into a new contract", "approve a single source order")
    if "wheel_trans" in item:
        _wheel_trans(conn, item, vote, support)
        action = ("Authorize the procurement of",)
    if ("Board" not in vote or not re.search(r"\b(?:adopted|approved) the", vote)
            or not any(text in vote for text in action)):
        raise ValueError(f"Missing TTC approval for {staff[0]}")
    for supplier, amount, *_ in item["awards"]:
        _check_limit(item, vote, support, supplier, amount)
    if "prior" in item:
        _check_prior(item, support, vote)
    if "deferred" in item:
        _check_deferral(conn, item, support, vote)
    for bid in item["bids"]:
        _check_bid(item, support, *bid)
    return support


def _bell_terms(conn, buyer, root, item, groups):
    """Keep funding under the 1996 agreement separate from the 2003 agreement and its extension."""
    proof = item["bell"]
    staff = item["staff"]
    voice, data, renewal, amendment, meeting, later = item["related"]
    if (item["date"] != "2003-12-17" or item["decision"][2] != "inline"
            or any(doc[2] != "inline" for doc in (voice, data, renewal, meeting))
            or {doc[2] for doc in (staff, amendment, later)} != {"ttc_archive_document"}
            or len({staff[1], amendment[1], later[1]}) != 3):
        raise ValueError("Changed TTC Bell contract history")

    # The history dates both annual limits in October 2000. The data vote was in November.
    earlier = ttc_submissions._passage(conn, staff, proof["earlier"])
    if ("In 1996 the Commission entered into a five-year agreement with Bell Canada" not in earlier
            or "two-year extension of the Bell contract" not in earlier
            or re.findall(ttc_minutes._AMOUNT, earlier) != [row[1] for row in proof["limits"]]):
        raise ValueError("Missing earlier TTC Bell agreement")
    ref = staff[0]
    previous = ref + "#page=1"
    groups["agency_solicitation"].append(AgencySolicitation(
        buyer, previous, proof["title"], "awarded", source=SOURCE,
    ))
    for document, (day, amount, lot), lines in zip(
        [voice, data, renewal, renewal], proof["limits"], proof["votes"], strict=True,
    ):
        ttc_submissions._reviewed_minutes(root, document, day, lines)
        service, period = lot.split(", ", 1)
        label = "voice communications" if service.startswith("Voice ") else "data communication"
        motion = lines[1].replace("period from ", "period ").replace(" up to ", " to ")
        if (lines[-1] != "Approved" or service not in {
                "Voice communications", "Data communications", "Voice extension", "Data extension"}
                or f"{amount} for {label} services provided by Bell Canada for the period {period}." not in motion
                or (document is renewal) != service.endswith("extension")):
            raise ValueError("Changed TTC Bell funding vote")
        groups["agency_award"].append(AgencyAward(
            buyer, previous, "Bell Canada", amount, award_date=day, lot=lot, source=SOURCE,
            report_url=document[0], staff_report_url=ref,
        ))

    day = proof["date"]
    vote = ttc_submissions._reviewed_minutes(root, meeting, day, proof["motion"])
    extension, original, bridge, table = (
        ttc_submissions._passage(conn, amendment, proof[key]) for key in ("extension", "original", "bridge", "table")
    )
    history = ttc_submissions._passage(conn, later, proof["history"])
    if (amendment[0] not in vote.xpath("//a/@href") or day != "2009-05-28"
            or not " ".join(proof["motion"]).endswith(extension + " Approved")
            or "existing contracts with Bell Canada for an additional nineteen months" not in extension
            or "In 2003, the Commission entered into a five-year agreement with Bell Canada" not in original
            or "extend the contracts to June 14, 2009, with no dollar amount increases" not in bridge
            or "December 17, 2003 meeting" not in history
            or "May 28, 2009 meeting, the Commission approved exercising the two-year extension" not in history
            or "$5,365,000 Less Remaining on existing PO 500,000" not in table):
        raise ValueError("Unconfirmed TTC Bell extension")
    for (amount, lot), service in zip(proof["increases"], ("voice communication", "data telecommunication"), strict=True):
        period = "June 15, 2009 to January 14, 2011"
        if (lot != service.split()[0].title() + " extension, " + period
                or f"{amount} for {service} services from {period}" not in extension.replace(", for ", " for ")
                or amount not in table):
            raise ValueError("Conflicting TTC Bell extension limit")
        groups["agency_award"].append(AgencyAward(
            buyer, ref, "Bell Canada", amount, award_date=day, lot=lot, source=SOURCE,
            report_url=meeting[0], staff_report_url=amendment[0],
        ))


def _prior_workcars(conn, buyer, item, support, groups):
    """The workcar report names winners of earlier tenders separately from the current order."""
    supplier = item["previous_supplier"]
    calls = item["previous"]
    refs = {ref for ref, _ in calls}
    first, second, third = [f"{title} ({ref})" for ref, title in calls]
    statement = (f"Similar Work {supplier} has been the successful bidder on recent similar workcar contracts "
                 f"that were subject to competitive procurement such as the {first}, {second} and {third}.")
    if len(refs) != 3 or statement not in support or f"Arva Industries ({supplier})" not in support:
        raise ValueError("Changed TTC workcar history")

    # The usual comparison catches a direct collision. Also check prefixed
    # identifiers and competing listings before accepting historical evidence.
    token = re.compile(r"\b(?:" + "|".join(map(re.escape, refs)) + r")\b", re.I)
    for ref, portal in conn.execute("""
        SELECT native_ref,0 FROM agency_solicitation WHERE buyer_id=?
        UNION ALL SELECT native_ref,0 FROM agency_bid WHERE buyer_id=?
        UNION ALL SELECT native_ref,0 FROM agency_award WHERE buyer_id=?
        UNION ALL SELECT native_ref,1 FROM portal_listing WHERE buyer_id=?
    """, (buyer,) * 4):
        if token.search(ref or "") and (portal or ref not in refs):
            raise ValueError(f"Overlapping TTC workcar reference {ref}")
    staff = item["staff"][0]
    for ref, title in calls:
        groups["agency_solicitation"].append(AgencySolicitation(buyer, ref, title, "awarded", source=SOURCE))
        groups["agency_bid"].append(AgencyBid(
            buyer, ref, supplier, report_url=staff, source=SOURCE, status="not_stated",
            result_stage="Prior competitive procurement",
        ))
        groups["agency_award"].append(AgencyAward(buyer, ref, supplier, report_url=staff, source=SOURCE))


def _check_overlap(conn, buyer, review, awards):
    """Guard the reviewed papers and flag unresolved supplier and award collisions."""
    expected = {}
    shared_orders = {}
    for item in review:
        papers = [item["staff"]]
        if "wheel_trans" in item:
            # The minutes and accounts cover many orders. Reserve only this supplier's two purchases.
            for alias in ("Creative Carriage", "Creative Carriage Ltd.", "Creative Carriage Limited"):
                shared_orders[supplier_key(alias)] = (item["staff"][0], {doc[0] for doc in item["related"]})
        if item["decision"][2] != "inline":  # A meeting can approve several unrelated purchases.
            papers.append(item["decision"])
        if "bell" in item:
            papers.append(item["related"][3])  # The extension has its own staff paper.
        if "deferred" in item:  # Reserve the earlier proposal, but not later amendment reports.
            papers.extend(item["related"])
        for url, _, _ in papers:
            if url in expected:
                raise ValueError("Repeated TTC purchase document")
            expected[url] = {item["staff"][0]}
        expected[item["staff"][0]].update(ref for ref, _ in item.get("previous", []))
        if "bell" in item:
            expected[item["staff"][0]].add(item["staff"][0] + "#page=1")
    for table, ref, _, urls in report_references(conn, buyer):
        if any(url in expected and ref not in expected[url] for url in urls):
            raise ValueError(f"Conflicting TTC purchase reference {ref} in {table}")
    by_supplier = {}
    for award in awards:
        by_supplier.setdefault(supplier_key(award.supplier_name_raw), []).append(award)
    for ref, decision, staff, supplier, price, numeric, day in conn.execute("""
        SELECT native_ref,report_url,staff_report_url,supplier_name_raw,award_amount,award_amount_numeric,award_date
        FROM agency_award WHERE buyer_id=?
    """, (buyer,)):
        key = supplier_key(supplier)
        if key in shared_orders:
            reference, papers = shared_orders[key]
            if ref != reference and report_urls(ref, decision, staff) & papers:
                raise ValueError(f"Possible duplicate TTC order for {supplier}")
        for award in by_supplier.get(key, []):
            if ref == award.native_ref:
                continue
            # An equal cap on a separately documented earlier purchase is not a collision.
            same_limit = (price is not None and price == award.award_amount) or (
                numeric is not None and numeric == award.award_amount_numeric
            )
            dated = day and award.award_date
            separate = dated and day != award.award_date and staff and decision and staff != decision
            if (dated and day == award.award_date) or (same_limit and not separate):
                raise ValueError(f"Possible duplicate TTC purchase for {supplier}")


def import_history(conn, data_dir):
    """Keep the approved amount separate from any directly documented supplier offer."""
    buyer, = conn.execute("SELECT id FROM buyer WHERE slug=?", (BUYER,)).fetchone() or (None,)
    if not buyer:
        raise ValueError("The TTC buyer is missing")
    review = reports()
    root = Path(data_dir) / "agencies/ttc_history"
    ttc_submissions._check_archive(conn, root, review)
    groups = {"agency_solicitation": [], "agency_bid": [], "agency_award": []}
    for item in review:
        support = _check_vote(conn, root, item)
        if "previous" in item:
            _prior_workcars(conn, buyer, item, support, groups)
        if "bell" in item:
            _bell_terms(conn, buyer, root, item, groups)
        ref = item["staff"][0]
        groups["agency_solicitation"].append(AgencySolicitation(
            buyer, ref, item["title"], "awarded", source=SOURCE,
        ))
        for bid in item["bids"]:
            groups["agency_bid"].append(ttc_submissions._bid(buyer, ref, ref, item, *bid))
        if "wheel_trans" in item:
            first, lot = item["wheel_trans"]
            groups["agency_award"].append(AgencyAward(
                buyer, ref, item["awards"][0][0], None, source=SOURCE, report_url=item["related"][0][0],
                staff_report_url=ref, award_date=first, lot=lot,
            ))
        limits = [(award, item["date"]) for award in item["awards"]]
        if "prior" in item:
            limits.append((item["prior"], None))
        for (name, amount, *lot), day in limits:
            groups["agency_award"].append(AgencyAward(
                buyer, ref, name, amount or None, source=SOURCE, report_url=item["decision"][0],
                staff_report_url=ref, award_date=day, lot=lot[0] if lot else None,
            ))
    _check_overlap(conn, buyer, review, groups["agency_award"])
    counts = import_agency_rows(conn, buyer, [], groups, lambda ref: normalize_agency_reference(BUYER, ref))
    return {table: counts.get(table, 0) for table in groups}

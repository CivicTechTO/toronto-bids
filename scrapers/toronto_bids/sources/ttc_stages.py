"""Recover earlier TTC calls documented in reports on later contracts."""

from datetime import date
from importlib import resources
from pathlib import Path
import re
import tomllib

from toronto_bids.linking.agency_portal import ttc_identifiers
from toronto_bids.linking.supplier import supplier_key
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation
from toronto_bids.sources import ttc_confirmations, ttc_submissions
from toronto_bids.sources.reviewed import import_agency_rows, missing_rows

BUYER = "toronto-transit-commission"
SOURCE = "ttc_board"
MERX = "https://www.merx.com/public/supplier/interception/view-notice/"


def reports():
    data = resources.files("toronto_bids.data").joinpath("ttc_stages.toml")
    return tomllib.loads(data.read_text(encoding="utf-8"))["reports"]


def _day(iso):
    day = date.fromisoformat(iso)
    return f"{day:%B} {day.day}, {day.year}"


def _proof(conn, item):
    ref = item["reference"]
    if ttc_confirmations.fingerprint(item, []) != item["review"]:
        raise ValueError(f"Changed TTC stage review for {ref}")
    documents = [item["staff"], *item.get("related", [])]
    return [
        " ".join(ttc_submissions._passage(conn, doc, passage) for passage in passages)
        for doc, passages in zip(documents, item["evidence"], strict=True)
    ]


def _notice_key(value):
    return re.split(r"[?#]", (value or "").strip(), maxsplit=1)[0].rstrip("/")


def _scope(title):
    # Only for detecting alternatives. Positive matches require exact titles.
    compact = re.sub("[^a-z0-9]", "", (title or "").lower())
    return re.sub(r"^[a-z]\d{2}[a-z]{2}\d{5}", "", compact)


def _supplier(name):
    # Both forms appear in TTC decisions. Only compare them for conflicts.
    key = supplier_key(name)
    return "drivercheck inc" if key == "driver check inc" else key


def _check_conflicts(conn, buyer, review, groups):
    refs = {row.native_ref for row in groups["agency_solicitation"]}
    notices = {row.portal_url: row.native_ref for row in groups["agency_solicitation"] if row.portal_url}
    papers = {}
    shared_accounts = {}
    conversion = None
    for item in review:
        staff = item["staff"][0]
        shared = {staff if k == "staff" else k for k in item.get("shared", [])}
        papers[_notice_key(staff)] = {item["reference"], *shared}
        if item["reference"] == "R32PH17912":
            _, update, accounts = item["related"]
            # The update also changes the existing diesel contract. The
            # financial statements cover unrelated suppliers on the same page.
            papers[_notice_key(update[0])] = set()
            original = next((r["staff"][0] for r in review if r["reference"] == "R32PL16911"), None)
            conversion = conn.execute("""
                SELECT id FROM agency_award WHERE buyer_id=? AND native_ref='P32PL17757'
                  AND report_url=? AND staff_report_url=? AND source='ttc_board' AND award_date IS NULL
                  AND supplier_name_raw='Nova Bus, a Division of Volvo Group Canada Inc.'
                  AND award_amount='$15.9 million' AND award_amount_numeric=15900000
                  AND lot='January 2018 change – 54 of 325 diesel buses to hybrids'
            """, (buyer, update[0] + "#page=12", original)).fetchone()
            aliases = ("BYD Canada Company Limited", "New Flyer Industries Canada ULC")
            names = [*item["battery"], *aliases, *(name for name, _, _ in item["bids"] if name != "Nova Bus")]
            shared_accounts[_notice_key(accounts[0])] = {_supplier(name) for name in names}
        for url, _, kind in item.get("related", []):
            if kind in {"ttc_archive_decision", "ttc_archive_minutes"}:
                papers[_notice_key(url)] = set()
    events = {
        (row.award_date, row.award_amount_numeric, _supplier(row.supplier_name_raw)): row.native_ref
        for row in groups["agency_award"] if row.award_date and row.award_amount_numeric is not None
    }
    # The same bus manufacturers appear under short and corporate names.
    # Compare only this dated contract and price. Preserve the printed labels.
    for row in groups["agency_award"]:
        if row.lot == "200 hybrids":
            full = "Nova Bus, a Division of Volvo Group Canada Inc."
            for alias in ("Nova", "Nova Bus Inc.", full, full + " (Nova)"):
                events[row.award_date, row.award_amount_numeric, _supplier(alias)] = row.native_ref
    for table, columns in (("agency_solicitation", "portal_url"), ("agency_bid", "report_url"),
                           ("agency_award", "report_url,staff_report_url")):
        for row_id, key, *sources in conn.execute(
            f"SELECT id,native_ref,{columns} FROM {table} WHERE buyer_id=?", (buyer,),
        ):
            if table == "agency_award" and conversion and row_id == conversion[0]:
                continue  # Only the 54-bus change may reuse the update.
            if key in refs:
                continue  # import_agency_rows compares every field.
            urls = {_notice_key(value) for value in [key, *sources]}
            if (ttc_identifiers(key) & refs or urls.intersection(notices)
                    or any(key not in papers[url] for url in urls.intersection(papers))):
                raise ValueError(f"Conflicting TTC stage in {table} under {key}")
    for key, day, amount, name, report, staff in conn.execute("""
        SELECT native_ref,award_date,award_amount_numeric,supplier_name_raw,report_url,staff_report_url
        FROM agency_award WHERE buyer_id=?
    """, (buyer,)):
        if key not in refs and any(_supplier(name) in shared_accounts.get(_notice_key(url), ())
                                   for url in (key, report, staff)):
            raise ValueError(f"Possible duplicate TTC battery purchase under {key}")
        original = events.get((day, amount, _supplier(name)))
        if original and original != key:
            raise ValueError(f"Possible duplicate TTC approval for {original}")


def _notice(conn, buyer, item, proof):
    ref = item["reference"]
    number, title, close = item["notice"]
    # Accessible listings carry their own reference. The older intercepted
    # notices only carry a title and a numeric URL.
    public = number.startswith("https://www.merx.com/ttc/torontotransitcommission/solicitations/")
    url = number if public else MERX + number
    printed = ttc_identifiers(title)
    # The SAP fairness report prints the code while MERX supplies only the
    # distinctive service, wave, stage and posting day.
    confirmed = (f"RFPQ No. {ref} issued {_day(item['posted'])}" in proof and not printed
                 if ref == "R25PX15740" else printed == {ref})
    has_deadline = ref in {"R32PL16911", "R11PN16771", "R32PH17912"}
    if (not confirmed or _day(item["posted"]) not in proof or ("close" in item) != has_deadline
            or has_deadline and (item["close"] != close or _day(close) not in proof)
            or not conn.execute("""
                SELECT 1 FROM portal_listing WHERE buyer_id=? AND source='merx' AND portal_url=?
                  AND title=? AND native_ref IS ? AND posted_date=? AND closing_date=?
                  AND status='Closed' AND buyer_label IS NULL
            """, (buyer, url, title, ref if public else None, item["posted"], close)).fetchone()):
        raise ValueError(f"Unconfirmed TTC notice for {ref}")
    for other, key, heading, day in conn.execute("""
        SELECT portal_url,native_ref,title,posted_date FROM portal_listing WHERE buyer_id=? AND portal_url<>?
    """, (buyer, url)):
        if (ref in ttc_identifiers(key) | ttc_identifiers(heading) or _notice_key(other) == url
                or _scope(heading) == _scope(title) and (not printed or day == item["posted"])):
            raise ValueError(f"Competing TTC notice for {ref}")
    return url


def _earlier_awards(buyer, item, proof):
    ref = item["reference"]
    awards = item["awards"]
    if ref == "P03PL14789":
        # The closing balance has mixed separators. Use the original limit
        # and the two funded additions, never the zero-dollar amendments.
        (supplier, base, day, _), first, fourth = awards
        required = [
            f"awarded to {supplier} on {_day(day)}", f"upset limit of {base}.",
            f"{_day(first[2])} the first amendment", f"increase the upset limit by {first[1]} ",
            f"fourth amendment was issued on {_day(fourth[2])}", f"fourth amendment also added {fourth[1]}",
            "$2,061.874.00",
        ]
        if (any(text not in proof for text in required) or first[0] != supplier or fourth[0] != supplier
                or [r[3] for r in awards] != ["Original contract", "Amendment 1", "Amendment 4"]):
            raise ValueError(f"Unverified TTC limits for {ref}")
    else:
        (supplier, amount, day, lot), = awards
        if ref != "P25PA17749" or f"The contract was awarded to {supplier}" not in proof or amount or day or lot:
            raise ValueError(f"Unverified TTC award for {ref}")
    rows = [
        AgencyAward(buyer, ref, name, amount or None, award_date=day or None, lot=lot or None,
                    report_url=item["staff"][0], source=SOURCE)
        for name, amount, day, lot in awards
    ]
    if ref == "P03PL14789" and sum(r.award_amount_numeric or 0 for r in rows) != 2_061_874:
        raise ValueError(f"Inconsistent TTC limits for {ref}")
    return rows


def _responses(buyer, item, proof):
    ref, names = item["reference"], item["bids"]
    quoted, *other = proof
    if ref == "R32PL16911":
        outcomes = [("non_compliant", "Request for information")] * 3 + [("compliant", "Request for information")] * 2
        if ("proposed buses did not meet" not in quoted or "they were considered compliant" not in quoted
                or any(("*" + name in quoted) != (status == "non_compliant") for name, status, _ in names)):
            raise ValueError(f"Unconfirmed TTC information request for {ref}")
    elif ref == "R32PH17912":
        if ([name for name, _, _ in names] != ["BYD", "New Flyer", "Nova Bus", "Proterra"]
                or f"RFI# {ref} on {_day(item['posted'])} with a closing date of {_day(item['close'])}" not in quoted
                or "four bus OEMs including BYD, New Flyer, Nova Bus and Proterra submitted proposals" not in quoted
                or "BYD, New Flyer and Proterra were identified as good candidates" not in quoted):
            raise ValueError(f"Unconfirmed TTC green bus information request for {ref}")
        stage = "Request for information"
        further = stage + " – candidate for further evaluation"
        outcomes = [("not_stated", choice) for choice in (further, further, stage, further)]
    elif ref == "R11PM15715":
        outcomes = ([("not_stated", "Prequalification passed")] * 3
                    + [("not_stated", "Prequalification – ineligible at invitation")] * 2)
        if "only PCL, EllisDon and BEJV were pre-qualified" not in quoted or "not eligible" not in quoted:
            raise ValueError(f"Unconfirmed TTC eligibility for {ref}")
    elif ref == "R11PN16771":
        outcomes = [("not_stated", "Prequalification passed")] * 5
        # One joint prequalification. The two later tenders name Black & McDonald differently.
        if (len(other) != 1 or "Contract M1-115 and Contract C1-41" not in quoted
                or "Contract No. C1-51" not in other[0] or _day(item["posted"]) not in other[0]
                or _day(item["close"]) not in other[0]
                or any(name.replace("&", "and") not in other[0] for name, _, _ in names)):
            raise ValueError(f"Unconfirmed joint TTC prequalification for {ref}")
    elif ref == "R25PX15740" and "five (5) proponents were selected" in quoted:
        outcomes = [("not_stated", "Prequalification shortlist")] * 5
    else:
        raise ValueError(f"Unexpected TTC stage for {ref}")
    # Preserve the order in the source. The McNicoll and bus outcomes
    # change after the third entry in their respective lists.
    positions = [quoted.find(name) for name, _, _ in names]
    if ([(status, stage) for _, status, stage in names] != outcomes or -1 in positions
            or sorted(set(positions)) != positions):
        raise ValueError(f"Unverified TTC participants for {ref}")
    return [
        AgencyBid(buyer, ref, name, report_url=item["staff"][0], source=SOURCE, status=status, result_stage=stage)
        for name, status, stage in names
    ]


def _green_orders(buyer, item, proof, groups):
    """The RFI led to negotiations. The two issued purchases carry no tender numbers here."""
    _, authority, update, accounts = proof
    vote, report, financial = item["related"]
    day, firm, amount = item["hybrid"]
    flyer, byd, proterra = item["battery"]
    if ([vote[2], report[2], financial[2]] != ["ttc_archive_decision", "ttc_archive_report", "ttc_archive_report"]
            or len({d[1] for d in (item["staff"], vote, report, financial)}) != 4
            or "November 13, 2017, the Board adopted" not in authority
            or "delegate authority to the TTC CEO to negotiate" not in authority
            or "230 new generation hybrid electric buses" not in authority
            or "November 13, 2017 TTC board was presented with the Green Bus Technology Plan" not in update
            or "New Flyer pulled out of the competition" not in update
            or (f"On {_day(day)}, {firm} was awarded a contract for 200 next generation hybrids "
                f"to be delivered in 2019 and at a cost of {amount}.") not in update
            or "orders have been issued with BYD and New Flyer for 10 eBuses each" not in update
            or "Negotiation with Proterra continues" not in update
            or f"In 2018, contracts were awarded to {flyer} and {byd} for 30 buses in total." not in accounts
            or f"In March 2019, {proterra} was awarded the contract for the purchase of 20 buses" not in accounts):
        raise ValueError("Unconfirmed TTC bus orders after the 2017 information request")
    hybrid = report[0] + "#page=12"
    electric = report[0] + "#page=15"
    groups["agency_solicitation"].extend([
        AgencySolicitation(buyer, hybrid, "200 next generation hybrid electric buses", "awarded", source=SOURCE),
        AgencySolicitation(buyer, electric, "Long range battery electric buses", "awarded", source=SOURCE),
    ])
    groups["agency_award"].append(AgencyAward(
        buyer, hybrid, firm, amount, award_date=day, lot="200 hybrids", report_url=hybrid, source=SOURCE,
    ))
    # The financial statements name three suppliers but give only one combined price.
    for name in (flyer, byd, proterra):
        groups["agency_award"].append(AgencyAward(
            buyer, electric, name, lot="March 2019 contract" if name == proterra else "2018 contract",
            report_url=financial[0] + "#page=32", staff_report_url=electric, source=SOURCE,
        ))


def _station_contracts(conn, buyer, item, proof, groups):
    """Each station received its own proposal request after the joint qualification."""
    report, vote, minutes = item["staff"], *item["related"]
    terms, decision, resolution = proof
    day = item["approved"]
    start, end = item["proposal_posted"], item["proposal_close"]
    if ([report[2], vote[2], minutes[2]] != ["ttc_archive_report", "ttc_archive_decision", "ttc_archive_minutes"]
            or len({report[1], vote[1], minutes[1]}) != 3
            or f"each individual station was issued on {_day(start)}" not in terms
            or f"closing date of {_day(end)}" not in terms
            or "If approved, Contracts will be awarded to the artists" not in terms
            or f"{_day(day)}, the Board approved the recommendations" not in decision
            or "10. Approval of Art Concepts" not in resolution or "Daniel Borins. Approved 11." not in resolution
            or len({entry[0] for entry in item["concepts"]}) != 7):
        raise ValueError("Unconfirmed TTC station decisions")
    for station, page, concept, artist, amount in item["concepts"]:
        # Read all three accounts of the motion. The appendix identifies
        # each proposal by its own physical page, even with variant spellings.
        access = "Easier Access and Second Exit" if station == "Woodbine" else "Easier Access"
        motion = f"{station} Station {access}: “{concept}” by {artist}"
        ttc_submissions._passage(conn, report, (page, station + " Station"))
        heading = "FLORAE" if station == "Chester" else concept
        ttc_submissions._passage(conn, report, (page, ": " + heading))
        ttc_submissions._passage(conn, report, (2 if station in {"Wilson", "Woodbine"} else 1, motion))
        ttc_submissions._passage(conn, vote, (1, motion))
        ttc_submissions._passage(conn, minutes, (7 if station in {"St. Patrick", "Wilson", "Woodbine"} else 6, motion))
        # Only the financial summary omits the second 'r' in Sherbourne.
        printed = "Sherboune" if station == "Sherbourne" else station
        ttc_submissions._passage(conn, report, (2, f"{amount} for {printed}"))
        key = f"{report[0]}#page={page}"
        groups["agency_solicitation"].append(AgencySolicitation(
            buyer, key, f"{station} Station public art proposal", "awarded", start, end, source=SOURCE,
        ))
        groups["agency_award"].append(AgencyAward(
            buyer, key, artist, amount, award_date=day, lot=f"Approved concept – {concept}",
            report_url=vote[0], staff_report_url=report[0], source=SOURCE,
        ))


def _testing_contract(conn, buyer, item, proof, groups):
    """Staff confirm the first two amounts. The vote adds two more and delegates the final option."""
    report, decision = proof
    staff, _, role = item["staff"]
    (vote, _, vote_kind), = item["related"]
    supplier = item["supplier"]
    # The similarly titled 2021 notice has no confirmed link. A result
    # there could overlap these unnumbered limits and needs a new review.
    code, portal = item["possible_notice"]
    for ref, report_url, name in conn.execute("""
        SELECT native_ref,report_url,supplier_name_raw FROM agency_award
        WHERE buyer_id=? AND native_ref<>?
    """, (buyer, staff)):
        if (code in ttc_identifiers(ref) or portal in {_notice_key(ref), _notice_key(report_url)}):
            if _supplier(name) == _supplier(supplier):
                raise ValueError(f"Possible duplicate TTC result for {code}")
    start, first, increase, second = item["funded"]
    if (role != "ttc_archive_document" or vote_kind != "ttc_archive_decision" or staff != item["reference"]
            or f"Testing Services was awarded to {supplier}" not in report
            or f"{start} for the period March 19, 2022" not in report
            or "In February 2024, under staff authority, the first optional year term was exercised" not in report
            or f"{first}, increasing the contract value to $6.21 million" not in report
            or f"{_day(item['approved'])}, adopted" not in decision
            or f"{supplier} by {increase}, from $6,210,000 to $7,909,000" not in decision
            or "exercise a contract extension option from March 18, 2025 to March 18, 2026" not in decision
            or f"{supplier} by {second}, from $7,909,000 to $11,059,300" not in decision
            or "Delegate authority" not in decision):
        raise ValueError("Unconfirmed TTC testing contract extension")
    groups["agency_solicitation"].append(AgencySolicitation(
        buyer, staff, item["title"], "awarded", source=SOURCE,
    ))
    for amount, label, voted in (
        (start, "Original contract, 2022–24", False),
        (first, "First extension, February 2024", False),
        (increase, "Increase for service through March 2025", True),
        (second, "Second extension, 2025–26", True),
    ):
        groups["agency_award"].append(AgencyAward(
            buyer, staff, supplier, amount, lot=label, report_url=vote if voted else staff, source=SOURCE,
            award_date=item["approved"] if voted else None, staff_report_url=staff if voted else None,
        ))


def verified_bids(conn, buyer, url, ref):
    """A later tender can share this report, but never its prices or participation stage."""
    for item in reports():
        if item["staff"][0] == url and item["reference"] == ref and "bids" in item:
            rows = _responses(buyer, item, _proof(conn, item))
            return not missing_rows(conn, "agency_bid", rows, "buyer_id=? AND native_ref=?", (buyer, ref))
    return False


def import_history(conn, data_dir):
    """Verify all stages and any earlier rows before writing a single fact."""
    buyer, = conn.execute("SELECT id FROM buyer WHERE slug=?", (BUYER,)).fetchone() or (None,)
    if not buyer:
        raise ValueError("The TTC buyer is missing")
    review = reports()
    ttc_submissions._check_archive(conn, Path(data_dir) / "agencies/ttc_history", review)
    groups = {"agency_solicitation": [], "agency_bid": [], "agency_award": []}
    for item in review:
        ref = item["reference"]
        evidence = _proof(conn, item)
        if "funded" in item:
            _testing_contract(conn, buyer, item, evidence, groups)
            continue
        proof = evidence[0]
        url = _notice(conn, buyer, item, proof)
        if ref == "R32PH17912":
            _green_orders(buyer, item, evidence, groups)
        if "concepts" in item:
            _station_contracts(conn, buyer, item, evidence, groups)
        if "bids" in item:
            groups["agency_bid"].extend(_responses(buyer, item, evidence))
        if item.get("cancelled"):
            if item.get("awards") or "This proposal was cancelled" not in proof:
                raise ValueError(f"Unconfirmed TTC cancellation for {ref}")
            status = "cancelled"
        elif "awards" in item:
            groups["agency_award"].extend(_earlier_awards(buyer, item, proof))
            status = "awarded"
        else:
            status = None
        groups["agency_solicitation"].append(AgencySolicitation(
            buyer, ref, item["title"], status, item["posted"], item.get("close"), portal_url=url, source=SOURCE,
        ))
    _check_conflicts(conn, buyer, review, groups)
    counts = import_agency_rows(conn, buyer, [], groups, lambda key: key)
    return {table: counts.get(table, 0) for table in groups}

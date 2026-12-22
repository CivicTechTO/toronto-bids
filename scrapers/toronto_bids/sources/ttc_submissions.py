"""Reviewed TTC submissions and decisions outside the original Board projection."""

from collections import Counter
import datetime
from decimal import Decimal
import hashlib
from importlib import resources
from pathlib import Path
import re
import tomllib

from toronto_bids.amount import parse_agency_amount
from toronto_bids.linking import agency_portal
from toronto_bids.linking.agency_reference import normalize_agency_reference
from toronto_bids.linking.supplier import supplier_key
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation
from toronto_bids.sources import council, ttc_confirmations, ttc_minutes, ttc_schedules
from toronto_bids.sources.reviewed import import_agency_rows, verify_pdf
from toronto_bids.sources.ttc_minutes import ARCHIVE
from toronto_bids.sources.ttc_review import BOARD

BUYER = "toronto-transit-commission"
SOURCE = "ttc_board"
SALT_CLAUSE = "https://www.toronto.ca/legdocs/2005/agendas/council/cc050928/pof8rpt/cl029.pdf"
CLRV_CLAUSE = "https://www.toronto.ca/legdocs/2005/agendas/council/cc050928/pof8rpt/cl019.pdf"


def reports():
    data = resources.files("toronto_bids.data").joinpath("ttc_submissions.toml")
    return tomllib.loads(data.read_text(encoding="utf-8"))["reports"]


def documents(review):
    """Unique URLs, content digests and roles, including the earlier votes on deferrals."""
    records = {}
    for item in review:
        for doc in [item["staff"], *item.get("related", [])]:
            records[tuple(doc)] = None
        if "decision" in item:
            records[tuple(item["decision"])] = None
    yield from records


def _check_archive(conn, root, review):
    for url, digest, kind in documents(review):
        if kind == "inline":
            path = root / "pages" / (digest + ".html")
            if not url.startswith(ARCHIVE) or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError(f"Changed TTC minutes at {url}")
        else:
            verify_pdf(root / "documents" / (digest + ".pdf"), digest)
            if kind == "city_clause":
                # This pre-TMMIS condition is verified directly, outside the TTC publication archive.
                if url not in {SALT_CLAUSE, CLRV_CLAUSE} or conn.execute("""
                    SELECT 1 FROM background_pdf WHERE url=? AND (sha256 IS NOT ? OR http_status IS NOT NULL)
                """, (url, digest)).fetchone():
                    raise ValueError(f"Conflicting City clause at {url}")
                continue
            origin = "https://www.toronto.ca/legdocs/mmis/" if kind == "bgrd" else BOARD
            if not url.startswith(origin) or not conn.execute(
                "SELECT 1 FROM background_pdf WHERE url=? AND sha256=? AND kind=? AND http_status IS NULL",
                (url, digest, kind),
            ).fetchone():
                raise ValueError(f"Missing or conflicting TTC document at {url}")


def _bid(buyer, ref, url, call, name, status, price=None, lot=None, header=None):
    return AgencyBid(
        buyer, ref, name, price or None, report_url=url, source=SOURCE, status=status, lot=lot or None,
        result_stage=call.get("stage", "Board report"),
        hst_basis=call.get("hst_basis") if price else None,
        price_header=(header or call.get("price_header")) if price else None,
    )


def _check_references(conn, buyer, review):
    """A staff report can cover several calls, but only the reviewed calls."""
    expected = {
        (item["staff"][0], call.get("reference", item["staff"][0]))
        for item in review for call in item["calls"]
    }
    staff = {url for url, _ in expected}
    replacements = set()
    for item in review:
        url, _, kind = item["staff"]
        if "reissued_as" in item:
            # The same Board paper documents both the cancelled call and its replacement.
            call, = item["calls"]
            later = item["reissued_as"]
            passage = _passage(conn, item["staff"], item["cancellation"])
            if "original_round" in item:
                # The fairness monitor identifies both calls. The staff report
                # supplies the cancellation and number of original bids.
                if "only receiving one bid" not in passage or "decided to cancel" not in passage:
                    raise ValueError("Missing TTC cancellation and submission count")
                passage = _passage(conn, item["staff"], item["original_round"])
                ended = "did not result in a Contract Award" in passage
                replacements.add((url, later))
            else:
                ended = "cancelled" in passage
            if (kind != "ttc_board" or not call.get("cancelled") or later == call["reference"]
                    or call["reference"] not in passage or later not in passage or not ended
                    or ttc_confirmations.fingerprint(item, []) != item["review"]):
                raise ValueError(f"Unverified TTC cancellation at {url}")
            expected.add((url, later))
        elif kind not in {"ttc_archive_report", "ttc_archive_document"}:
            raise ValueError(f"Unexpected TTC report type at {url}")
    # Use the report itself as the approval source only for documented actions.
    histories = {item["staff"][0] for item in review if "medical" in item or "capacity" in item or item.get("recess")}
    # Some reports also document a separately reviewed earlier qualification.
    from toronto_bids.sources import ttc_stages

    verified = set()
    for url, ref, role in conn.execute("""
        SELECT report_url, native_ref, 'bid' FROM agency_bid WHERE buyer_id=?
        UNION ALL SELECT staff_report_url, native_ref, 'staff' FROM agency_award WHERE buyer_id=?
        UNION ALL SELECT report_url, native_ref, 'decision' FROM agency_award WHERE buyer_id=?
    """, (buyer, buyer, buyer)):
        if url not in staff:
            continue
        if role == "bid" and (url, ref) not in expected:
            if (url, ref) not in verified and not ttc_stages.verified_bids(conn, buyer, url, ref):
                raise ValueError(f"Conflicting use of TTC report {url}")
            verified.add((url, ref))
        elif ((url, ref) not in expected
              or role == "decision" and url not in histories and (url, ref) not in replacements):
            raise ValueError(f"Conflicting use of TTC report {url}")


def _passage(conn, document, evidence):
    url, _, _ = document
    page, quote = evidence
    text, = conn.execute("SELECT text FROM background_pdf WHERE url=?", (url,)).fetchone()
    pages = (text or "").split("\f")
    if not 1 <= page <= len(pages) or not quote or quote not in " ".join(pages[page - 1].split()):
        raise ValueError(f"Missing TTC confirmation at {url}")
    return quote


def _reviewed_minutes(root, doc, day, lines):
    raw = (root / "pages" / (doc[1] + ".html")).read_text(encoding="utf-8")
    page = ttc_minutes._meeting(raw, day)
    if ttc_minutes._passage(page, lines[0], len(lines)) != " ".join(lines):
        raise ValueError(f"Changed TTC vote at {doc[0]}")
    return page


def _check_award_overlap(conn, buyer, ref, supplier, amounts, *, day=None, meeting=None, sources=(),
                         events=(), notice=None, aliases=()):
    """Reports can cover multiple contracts. Compare suppliers for dates, amounts and shared meetings."""
    keys = {supplier_key(name) for name in (supplier, *aliases)}
    for key_ref, name, other, date, url, staff in conn.execute("""
        SELECT native_ref,supplier_name_raw,award_amount_numeric,award_date,report_url,staff_report_url
        FROM agency_award WHERE buyer_id=? AND native_ref<>?
    """, (buyer, ref)):
        if notice and (notice["portal_url"] in (key_ref, url, staff)
                       or {ref, notice["title_ref"]} & agency_portal.ttc_identifiers(key_ref)):
            raise ValueError(f"Conflicting TTC notice result for {ref}")
        overlap = (other in amounts or (date, other) in events or day and date == day or meeting and url == meeting)
        if url in sources or staff in sources or overlap and supplier_key(name) in keys:
            raise ValueError(f"Possible duplicate TTC approval for {ref}")


def _propulsion(conn, buyer, root, item):
    """Match the dated 102-unit contract to the sole compliant proponent and the negotiated option."""
    call, = item["calls"]
    staff, update = item["staff"], item["decision"]
    decision, clause, later = item["related"]
    proof = item["propulsion"]
    ref = staff[0]
    if ("reference" in call or decision[2] != "inline" or clause[0] != CLRV_CLAUSE or clause[2] != "city_clause"
            or staff[2] != "ttc_archive_document" or update[2] != "ttc_archive_document"
            or later[2] != "ttc_archive_report" or len({staff[1], update[1], later[1]}) != 3
            or ttc_confirmations.fingerprint(item, []) != item["review"]):
        raise ValueError("Changed TTC propulsion review")

    motion = proof["motion"]
    meeting = _reviewed_minutes(root, decision, proof["conditional"], motion)
    summary = _passage(conn, staff, proof["recommendation"])
    responses = _passage(conn, staff, proof["response"])
    winner = _passage(conn, staff, proof["selection"])
    negotiation = _passage(conn, staff, proof["negotiation"])
    options = _passage(conn, staff, proof["options"])
    terms = _passage(conn, staff, proof["terms"])
    award = _passage(conn, update, proof["award"])
    stopped = _passage(conn, later, proof["stopped"])
    (supplier, amount, lot), = call["awards"]
    limit = proof["limit"]
    if (ref not in meeting.xpath("//a/@href") or proof["conditional"] != "2005-09-21"
            or motion[1:] != [summary.replace(" subject to", ", subject to"), "Approved"]
            or f"award of a contract to {supplier} for the design and supply of 102 propulsion" not in summary
            or f"{limit} subject to confirmation of receiving financing approval" not in summary
            or f"lowest priced bid was submitted by {supplier}" not in winner
            or "cancel the RFP and commence negotiations with Siemens" not in negotiation
            or "the lowest priced compliant proponent for the original RFP" not in negotiation
            or "payment terms of Option 1" not in terms or f"{limit} includes $3,500,000" not in terms):
        raise ValueError("Unconfirmed TTC propulsion selection")

    # All original responses stay unpriced for the whole scope. A separate prototype price follows below.
    bids = call["bids"]
    if (len(bids) != 6 or call.get("posted_date") != "2004-08-26" or "August 26, 2004" not in responses
            or "4 companies submitted Proposals on March 17, 2005" not in responses
            or any(name not in responses or price or stage != "Cancelled RFP"
                   or status != ("compliant" if name == supplier else "non_compliant")
                   for name, status, price, stage in bids[:4])):
        raise ValueError("Changed TTC propulsion responses")
    for number, (name, status, price, stage) in enumerate(bids[4:], 1):
        if (name != supplier or status != "compliant" or stage != f"Negotiated option {number}, 102 units"
                or f"{price} for Option {number}" not in options or (number == 1) != (lot == stage)):
            raise ValueError("Unverified TTC propulsion option")
    day = datetime.date.fromisoformat(item["date"])
    if ("100 base + 2 spare units" not in award or f"The contract was awarded on {day:%B %d, %Y}." not in award
            or not award.endswith("Total Contract Cost 2006-2010 102 " + amount)
            or bids[4][2] != amount + ".20" or "decided to stop the CLRV Life Extension Program" not in stopped):
        raise ValueError("Unconfirmed TTC propulsion award")

    path = root / "documents" / (clause[1] + ".pdf")
    body = council.validate_pdf_file(path, layout=True, check_text=True)
    pages = [" ".join(page.split()) for page in (body or "").split("\f")]
    close = datetime.date.fromisoformat(call["closing_date"])
    prototype = proof["prototype"]
    if (len(pages) < 5 or "19 Request for City Council Funding Approval - CLRV Life Extension Program" not in pages[0]
            or "This Clause, as amended, was adopted by City Council" not in pages[0]
            or "CTT050 for the purchase of 102 car-sets of three major vehicle systems (Propulsion Control" not in pages[1]
            or f"The RFP for propulsion control closed on {close:%B %d, %Y}." not in pages[4]
            or f"two prototype units in the amount of {prototype} " not in pages[4]
            or "only commercially compliant vendor" not in pages[4]
            or f"2 prototypes (approximately {prototype})" not in negotiation):
        raise ValueError("Missing City propulsion evidence")
    values = {parse_agency_amount(value) for value in (amount, limit, bids[4][2])}
    _check_award_overlap(conn, buyer, ref, supplier, values, day=item["date"], meeting=decision[0],
                         sources=(clause[0], update[0]))
    if conn.execute("SELECT 1 FROM agency_bid WHERE buyer_id=? AND native_ref<>? AND report_url=?",
                    (buyer, ref, clause[0])).fetchone():
        raise ValueError("Duplicate TTC prototype quote")
    return AgencyBid(
        buyer, ref, supplier, prototype, report_url=clause[0], source=SOURCE, status="compliant",
        lot="Cancelled RFP, two prototypes", price_header="Two prototype units", result_stage="Original RFP",
    )


def _refurbishment(conn, buyer, root, item):
    """The exact proposal number ties an earlier amended authorization to a later cancellation."""
    call, = item["calls"]
    staff, decision = item["staff"], item["decision"]
    ref = call["reference"]
    proof = item["refurbishment"]
    if (ref != "P32PD06771" or not call.get("cancelled") or call.get("awards")
            or staff[2] != "ttc_archive_document" or decision[2] != "inline" or item["date"] != "2006-10-25"
            or ttc_confirmations.fingerprint(item, []) != item["review"]):
        raise ValueError("Changed TTC refurbishment")
    (supplier, status), = call["bids"]
    motion = proof["motion"]
    _reviewed_minutes(root, decision, item["date"], motion)
    cancellation = _passage(conn, staff, proof["cancellation"])
    amount, estimate = proof["authorization"], proof["estimate"]
    if (status != "not_stated" or f"proposal submitted by {supplier} and award a contract" not in motion[3]
            or f"{amount} in Canadian funds" not in motion[3] or f"proposal no. {ref.lower()}." not in motion[3]
            or not motion[3].endswith(" carried.") or not motion[4].endswith("as amended.")
            or "A PROPOSAL THAT WAS CANCELLED" not in cancellation
            or f"{ref} Refurbishment of CLRV’s {estimate} Reason for Cancellation:" not in cancellation
            or "purchase new low floor streetcars" not in cancellation):
        raise ValueError("Unverified TTC refurbishment cancellation")
    values = {parse_agency_amount(value) for value in (amount, estimate)}
    _check_award_overlap(conn, buyer, ref, supplier, values, day=item["date"], meeting=decision[0])
    return decision[0]


def _medical_history(conn, buyer, root, item):
    """The two earlier approvals are documented in the report on exercising a further option."""
    call, = item["calls"]
    staff, decision = item["staff"], item["decision"]
    proof = item["medical"]
    if (decision[2] != "inline" or staff[2] != "ttc_archive_document" or item["date"] != "2005-04-06"
            or "reference" in call or ttc_confirmations.fingerprint(item, []) != item["review"]):
        raise ValueError("Changed TTC pre-placement review")

    motion = proof["motion"]
    meeting = _reviewed_minutes(root, decision, item["date"], motion)
    vote = _passage(conn, staff, proof["vote"])
    original = _passage(conn, staff, proof["original"])
    contract = _passage(conn, staff, proof["contract"])
    _passage(conn, staff, proof["performance"])
    extension = _passage(conn, staff, proof["extension"])
    table = _passage(conn, staff, proof["table"])

    (supplier, increase, period), = call["awards"]
    (base, first), (interim, second) = proof["previous"]
    limit = proof["ceiling"]
    amounts = [parse_agency_amount(value) for value in (base, interim, increase, limit)]
    if (staff[0] not in meeting.xpath("//a/@href") or motion[1:] != [vote, "Approved"]
            or f"option to extend the contract with {supplier} (MDS)" not in vote
            or period != "Extension from May 1, 2005 to April 30, 2007" or period.removeprefix("Extension ") not in vote
            or f"increase the upset limit amount by {increase} to {limit}" not in vote
            or "In February 2004 staff approved awarding a contract to MDS" not in original
            or f"for a term of one year for {base}" not in original
            or "An interim Purchase Order Amendment was approved by staff" not in contract
            or f"increase the upset limit by an additional {interim}" not in contract
            or f"Original Upset Limit Amount {base} Purchase Order Amendment {interim} This Amendment {increase} "
               f"Revised Upset Limit Amount {limit}" not in contract.replace("$ ", "$")
            or None in amounts or sum(amounts[:3]) != amounts[-1]
            or "original $250,000" not in extension or "increased by a total of $102,000" not in extension
            or first != "Original one-year limit" or second != "Interim extension through April 30, 2005"):
        raise ValueError("Unconfirmed TTC medical contract amounts")

    # Appendix A runs off the page after four complete columns.
    prices = " ".join(bid[2] for bid in call["bids"])
    if ("six companies submitted proposals" not in original or len(call["bids"]) != 4
            or call["bids"][0][:2] != [supplier, "compliant"]
            or f"Total Price 3 Years {prices} $ 675,000" not in table):
        raise ValueError("Conflicting TTC medical proposals")

    ref = staff[0]
    _check_award_overlap(conn, buyer, ref, supplier, amounts, day=item["date"])
    return [AgencyAward(buyer, ref, supplier, value, source=SOURCE, report_url=ref, lot=label)
            for value, label in proof["previous"]]


def _salt_approval(conn, buyer, root, item):
    """The TTC order was conditional on approval of a separate, much larger City contract."""
    staff, decision = item["staff"], item["decision"]
    clause, = item["related"]
    call, = item["calls"]
    proof = item["salt"]
    if (decision[2] != "inline" or staff[2] != "ttc_archive_document" or item["date"] != "2005-09-21"
            or clause[0] != SALT_CLAUSE or clause[2] != "city_clause" or proof["rfq"] != "6619-05-3277"
            or "reference" in call or ttc_confirmations.fingerprint(item, []) != item["review"]):
        raise ValueError("Changed TTC rock salt review")

    motion = proof["motion"]
    meeting = _reviewed_minutes(root, decision, item["date"], motion)
    summary = _passage(conn, staff, proof["recommendation"])
    shared = _passage(conn, staff, proof["shared"])
    allowance = _passage(conn, staff, proof["allowance"])
    table = _passage(conn, staff, proof["table"])
    (supplier, amount), = call["awards"]
    (bidder, status, price), = call["bids"]
    if (staff[0] not in meeting.xpath("//a/@href")
            or motion[1] != summary.replace("entitled “", "entitled, “") + " Approved"
            or f"purchase order to the {supplier}," not in summary
            or f"total upset limit of {amount} subject to approval by the City of Toronto" not in summary
            or bidder + " Limited" != supplier or status != "compliant" or call["posted_date"] != "2005-07-14"
            or "On July 14, 2005" not in shared or "Commission’s requirements" not in shared
            or f"The only quotation received, which was submitted by the {bidder} " not in shared
            or "allowance of 10%" not in allowance or bidder.upper() not in table
            or f"TOTAL TENDERED PRICE {price} * Recommended for Award" not in table):
        raise ValueError("Unconfirmed TTC rock salt order")

    path = root / "documents" / (clause[1] + ".pdf")
    body = council.validate_pdf_file(path, layout=True, check_text=True)
    pages = [" ".join(page.split()) for page in (body or "").split("\f")]
    title = summary.partition("“")[2].partition("”")[0].replace("(3 years)", "(Three Years)")
    rfq, total = proof["rfq"], proof["city_amount"]
    close = datetime.date.fromisoformat(call["closing_date"])
    if (len(pages) < 2 or not title or f"29 Request for Quotation (RFQ) {rfq} - {title}" not in pages[0]
            or "City Council on September 28, 29 and 30, 2005, adopted this Clause without amendment." not in pages[0]
            or f"RFQ {rfq}" not in pages[1] or f"awarded to The {supplier} in the total amount of {total}" not in pages[1]
            or f"The RFQ closed and the price was read out at the public opening on {close:%B %d, %Y}." not in pages[1]
            or len({price, amount, total}) != 3):
        raise ValueError("Missing City rock salt approval")
    for ref, name, value, day in conn.execute("""
        SELECT native_ref,supplier_name_raw,award_amount_numeric,award_date
        FROM agency_award WHERE buyer_id=? AND native_ref<>?
    """, (buyer, staff[0])):
        if (ref == rfq or supplier_key(name) == supplier_key(supplier)
                and (day == item["date"] or value in (parse_agency_amount(amount), parse_agency_amount(total)))):
            raise ValueError("Duplicate TTC rock salt order")


def _works_vote(conn, buyer, root, item):
    """Check a carried motion, the disposition of any amendment and later approval of the minutes."""
    call, = item["calls"]
    ref = call["reference"]
    staff, decision = item["staff"], item["decision"]
    confirmation, *related = item["related"]
    proof = item["works_vote"]
    if (ref not in {"A45-14", "H1-15"} or staff[2] != "ttc_archive_document"
            or decision[2] != "inline" or confirmation[2] != "inline" or item["date"] >= proof["confirmed"]
            or ttc_confirmations.fingerprint(item, []) != item["review"]):
        raise ValueError("Changed TTC works review")

    motion = proof["motion"]
    meeting = _reviewed_minutes(root, decision, item["date"], motion)
    approval, carried = proof["adoption"]
    _reviewed_minutes(root, confirmation, proof["confirmed"], proof["adoption"])
    summary = _passage(conn, staff, proof["recommendation"])
    table = _passage(conn, staff, proof["table"])
    (supplier, amount), = call["awards"]
    [(winner, _, price)] = [bid for bid in call["bids"] if bid[1] == "compliant"]
    marks = {"compliant": "*", "non_compliant": "**", "not_stated": ""}
    cells = [f"{name}{marks.get(status, '?')} {value}" for name, status, value in call["bids"]]
    if (staff[0] not in meeting.xpath("//a/@href") or not motion[0].endswith("Contract " + ref)
            or f"approve the minutes from Meeting No. {proof['meeting']} " not in approval
            or not carried.endswith(" carried.") or ref not in summary or ref not in table
            or " ".join(cells) + " Engineer’s Estimate" not in table
            or winner != supplier or supplier not in summary or price not in summary):
        raise ValueError(f"Unconfirmed TTC award for {ref}")

    amounts = {parse_agency_amount(price)}
    if ref == "A45-14":
        policy, = related
        referral = _passage(conn, policy, proof["policy"])
        highlight = proof["highlight"]
        if (policy[2] != "ttc_archive_document" or price != amount or len(cells) != 4
                or "review the procurement process" not in motion[1] or "submit bids containing errors" not in motion[1]
                or not motion[2].endswith(" carried.") or "adoption of the item, as amended." not in motion[3]
                or not motion[4].endswith(" carried.") or "review the procurement process" not in referral
                or "A45-14 Referred to Chief Financial and Administration Officer" not in referral
                or ttc_minutes._passage(meeting, highlight, 1) != highlight
                or f"approved the award of a contract worth $5.9 million to {supplier}" not in highlight
                or "elevator" not in highlight or "Lawrence West Station" not in highlight):
            raise ValueError("Unconfirmed TTC Lawrence West award")
    else:
        # The signed-off motion differs from the recommendation in one respect, the amount.
        minute_amount = proof["minute_amount"]
        if (related or amount or len(cells) != 6 or price == minute_amount
                or motion[1:] != [summary.replace(price, minute_amount), "Approved"]):
            raise ValueError("Disputed TTC Malvern award price")
        amounts.add(parse_agency_amount(minute_amount))

    _check_award_overlap(conn, buyer, ref, supplier, amounts, day=item["date"], meeting=decision[0])


def _completion_bids(conn, buyer, item):
    """Resolve the adopted lump sum against the two columns for this one contract."""
    call, = item["calls"]
    staff, decision = item["staff"], item["decision"]
    minutes, = item["related"]
    ref = call["reference"]
    proof = item["completion"]
    if (ref != "A35-17" or item["date"] != "2016-12-20" or call["price_header"] != "TOTAL BID PRICE"
            or staff[2] != "ttc_archive_report" or decision[2] != "ttc_archive_decision"
            or minutes[2] != "ttc_archive_document" or len({staff[1], decision[1], minutes[1]}) != 3
            or ttc_confirmations.fingerprint(item, []) != item["review"]):
        raise ValueError("Changed TTC completion tender")

    summary = _passage(conn, staff, proof["summary"])
    scope = _passage(conn, staff, proof["scope"])
    procedure = _passage(conn, staff, proof["procedure"])
    reduced = _passage(conn, staff, proof["reduced"])
    table = _passage(conn, staff, proof["table"])
    approval = _passage(conn, decision, proof["approval"])
    motion = _passage(conn, minutes, proof["motion"])
    day = _passage(conn, minutes, proof["day"])
    (supplier, amount, lot), = call["awards"]
    price = amount.removesuffix(" including HST")
    approved = f"Award of Contract {ref} – TYSSE – Completion Services to the successful bidder in the amount of {price}"
    if (not amount.endswith(" including HST") or lot != "Lump sum work only"
            or f"to {supplier} (Grascan) in the amount of {price} on the basis of the lowest priced compliant bid" not in summary
            or "delete these work scopes" not in scope or "three submissions were received" not in procedure
            or f"recommended for award to {supplier}" not in reduced
            or "The Board approved the recommendation" not in approval or not motion.endswith(" Approved")
            or not all(approved + " (incl. HST)" in body for body in (approval, motion))
            or "December 20, 2016" not in day):
        raise ValueError("Changed TTC scope or approval")

    rows = []
    cells = []
    for total, partial in zip(call["bids"], call["lump_sum"], strict=True):
        name, status, value = partial
        selected = value == price
        if (total[:2] != [name, "not_stated"] or len(total) != 3
                or selected != (name == supplier.removesuffix("."))
                or status != ("compliant" if selected else "not_stated")):
            raise ValueError("Mismatched TTC completion bid")
        cells.append(f"{name}{' *' if selected else ''} {total[2]} {value}")
        rows.append(AgencyBid(
            buyer, ref, name, value, report_url=staff[0], source=SOURCE, status=status, lot=lot,
            price_header="LUMP SUM BID PRICE", result_stage="Retained scope",
        ))
    if (len(rows) != 3 or [row.bid_price for row in rows].count(price) != 1
            or "LUMP SUM BID PRICE** " + " ".join(cells) + " * RECOMMENDED COMPANY" not in table
            or "RECOMMENDATION BASED ON LUMP SUM WORK ONLY" not in table
            or conn.execute("SELECT 1 FROM agency_award WHERE buyer_id=? AND native_ref<>? AND report_url=?",
                            (buyer, ref, decision[0])).fetchone()):
        raise ValueError("Unconfirmed TTC lump sum or duplicate approval")
    return rows


def _benefit_contracts(conn, buyer, item):
    """The carriers' offers required contracts with TTC, City and Police."""
    call, = item["calls"]
    history, = item["related"]
    staff, decision = item["staff"], item["decision"]
    proof = item["benefits"]
    ref = call["reference"]
    if (ref != "9105-16-7020" or item["date"] != "2016-07-11" or decision[2] != "ttc_archive_decision"
            or {staff[2], history[2]} != {"ttc_archive_report"} or staff[1] == history[1]
            or ttc_confirmations.fingerprint(item, []) != item["review"]):
        raise ValueError("Changed TTC joint benefit procurement")

    scope = _passage(conn, staff, proof["scope"])
    offers = _passage(conn, staff, proof["offers"])
    _passage(conn, staff, proof["failed"])
    _passage(conn, staff, proof["declines"])
    for projection in proof["projections"]:
        _passage(conn, staff, projection)
    vote = _passage(conn, decision, proof["approval"])
    _passage(conn, decision, proof["options"])
    _passage(conn, history, proof["incumbents"])
    contracts = _passage(conn, history, proof["contracts"])
    if (ref not in scope or "Meeting Date: July 11, 2016 The Board approved" not in vote
            or vote.count("offer is contingent upon each of the three participants awarding") != 2
            or "at its July 11, 2016, meeting" not in contracts or "effective January 1, 2017" not in contracts
            or "City of Toronto and Toronto Police also entered into similar agreements "
               "with the same recommended vendors and contract terms" not in contracts):
        raise ValueError("Missing TTC benefit contract confirmation")

    selected = [[bid[0], "", bid[3]] for bid in call["bids"] if len(bid) == 4 and bid[1] == "compliant"]
    if (call["awards"] != selected or len(selected) != 2 or any(len(b) > 2 and b[2] for b in call["bids"])
            or [lot for _, _, lot in selected] != ["Category A", "Category B"]):
        raise ValueError("Invalid TTC benefit allocations")
    for (name, _, category), label in zip(selected, ("Green Shield Canada", "Manulife"), strict=True):
        if (name not in offers or f"({category}) to {name}" not in vote
                or f"{label} submitted the only qualified compliant bid" not in vote
                or f"{label} for the provision of {category} services".casefold()
                   not in contracts.replace(" (Green Shield)", "").casefold()):
            raise ValueError(f"Mismatched TTC benefit award for {name}")
    if conn.execute("""
        SELECT 1 FROM agency_award WHERE buyer_id=? AND native_ref<>? AND report_url=?
    """, (buyer, ref, decision[0])).fetchone():
        raise ValueError("Duplicated TTC benefit decision")


def _original_roster(conn, buyer, root, item):
    """The 2006 vote names eight proponents. A 2010 report gives their original limits."""
    call, = item["calls"]
    minutes, digest, role = item["decision"]
    staff = item["staff"]
    if (role != "inline" or staff[2] != "ttc_archive_document" or item["date"] != "2006-08-30"
            or call["reference"] != staff[0] + "#page=2" or "posted_date" in call or "closing_date" in call
            or ttc_confirmations.fingerprint(item, []) != item["review"]):
        raise ValueError("Changed TTC technology competition")

    proof = item["original_roster"]
    original = _passage(conn, staff, proof["original"])
    table = _passage(conn, staff, proof["table"])
    if ("Twenty-Three companies responded to the RFP" not in original
            or "August 30, 2006 meeting, the Commission approved" not in original
            or "initial purchase orders totalled $40,800,000.00" not in original
            or "among the eight companies in the upset limit of $5,100,000.00 each." not in original
            or table.count("$ 5,100,000.00") != 8):
        raise ValueError("Missing TTC original limits")

    page = (root / "pages" / (digest + ".html")).read_text(encoding="utf-8")
    body = ttc_minutes._meeting(page, item["date"])
    motion = proof["motion"]
    names = [name for name, _ in call["awards"]]
    lines = [f"{i}. {name} / $ 5,100,000" for i, name in enumerate(names, 1)]
    if (ttc_minutes._passage(body, motion[0], len(motion)) != " ".join(motion)
            or "27. Purchase Authorization" not in motion[0]
            or "highest rated qualified proponents" not in motion[1]
            or motion[2:-2] != lines or motion[-2:] != ["Total Upset Limit Amount (3 year term) / $40,800,000", "Approved"]
            or len(set(names)) != 8 or len(names) != 8
            or call["bids"] != [[name, "compliant"] for name in names]
            or any(amount != "$5,100,000" for _, amount in call["awards"])):
        raise ValueError(f"Unconfirmed TTC roster vote at {minutes}")
    selected = {name.casefold() for name in names}
    for name, in conn.execute("""
        SELECT supplier_name_raw FROM agency_award
        WHERE buyer_id=? AND native_ref<>? AND award_date=?
    """, (buyer, call["reference"], item["date"])):
        if (name or "").casefold() in selected:
            raise ValueError(f"Possible duplicate TTC roster contract for {name}")


def _joint_roster(conn, buyer, item):
    """One TTC limit per supplier. A mandatory response is neither a work order nor a price."""
    call, = item["calls"]
    staff, decision = item["staff"], item["decision"]
    proof = item["roster"]
    if (staff[2] != "ttc_archive_report" or decision[2] != "ttc_archive_decision"
            or "reference" in call or ttc_confirmations.fingerprint(item, []) != item["review"]):
        raise ValueError("Changed TTC joint roster")
    for field in ("joint", "terms", "timeline", "categories"):
        _passage(conn, staff, proof[field])
    rejections = _passage(conn, staff, proof["rejections"])
    eligible = [name for name, status in call["bids"] if status == "compliant"]
    rejected = [name for name, status in call["bids"] if status == "non_compliant"]
    text, = conn.execute("SELECT text FROM background_pdf WHERE url=?", (staff[0],)).fetchone()
    # The extracted columns interleave wrapped lines. Match every word once,
    # retaining the cell boundaries verified against the hashed original PDF.
    table = text.split("\f")[9].partition("COMPLIANT RESPONSES")[2]
    if (len(eligible) != 46 or len(rejected) != 5 or len(set(eligible + rejected)) != 51
            or Counter(table.split()) != Counter(" ".join(eligible).split())
            or not all(name in rejections for name in rejected)):
        raise ValueError("Changed TTC roster responses")

    awards = call["awards"]
    page, motion = proof["approval"]
    limits = " ".join(f"{name} {price}" for name, price, _ in awards)
    _passage(conn, decision, [page, f"{motion} {limits} Total Upset Limit Amount all Contracts $60,000,000"])
    if (len(awards) != 14 or sum(parse_agency_amount(price) for _, price, _ in awards) != 60_000_000
            or "adopted the recommendation" not in motion):
        raise ValueError("Changed TTC roster limits")
    names = {name.casefold() for name, _, _ in awards}
    for supplier, url, day in conn.execute("""
        SELECT supplier_name_raw,report_url,award_date FROM agency_award
        WHERE buyer_id=? AND native_ref<>? AND (report_url=? OR award_date=?)
    """, (buyer, staff[0], decision[0], item["date"])):
        if url == decision[0] or (day == item["date"] and (supplier or "").casefold() in names):
            raise ValueError("Possible duplicate TTC roster award")


def _delegated_limits(conn, item, call):
    """Require both later accounts of the award and each original supplier limit."""
    staff, decision = item["staff"], item["decision"]
    minutes, later = item["related"]
    docs = (staff, decision, minutes, later)
    if ("date" in item or "reference" in call or "confirmation" in call
            or len({doc[1] for doc in docs}) != len(docs)
            or minutes[2] != "ttc_archive_minutes"
            or any(doc[2] != "ttc_archive_document" for doc in (staff, decision, later))):
        raise ValueError("Invalid TTC delegation records")
    proof = call["delegated"]
    # The PDF wraps “Co-Operative” at the hyphen in the submission list.
    submissions = _passage(conn, staff, proof["submissions"]).replace("- ", "-")
    authority = _passage(conn, minutes, proof["authority"])
    contractors = _passage(conn, later, proof["contractors"])
    award = _passage(conn, decision, proof["award"])
    limits = _passage(conn, decision, proof["limits"])
    labels = proof["table_names"]
    # Both announcements list the contractors in the same order. Require
    # complete names, even for the bidder listed without its corporate suffix.
    bidders = [name for name, _ in call["bids"]]
    suppliers = [name for name, _ in call["awards"]]
    if (any(len(set(names)) != 3 or len(names) != 3 for names in (labels, bidders, suppliers))
            or "THE AUTHORITY TO AWARD" not in authority or not authority.endswith("CARRIED.")
            or f"submitted by {bidders[0]}, {bidders[1]}, and {bidders[2]} were" not in submissions
            or limits.count("Original Upset Limit Contract Price:") != 3):
        raise ValueError("Unconfirmed TTC delegation or original limits")
    recipients = f"{suppliers[0]}, {suppliers[1]}, and {suppliers[2]}"
    if (not contractors.endswith(f"were awarded the work: {recipients}")
            or not award.endswith(f"were awarded to {recipients}")):
        raise ValueError("Mismatched TTC contractors")
    for (supplier, amount), label in zip(call["awards"], labels, strict=True):
        if f"{label} Original Upset Limit Contract Price: {amount} " not in limits:
            raise ValueError(f"Unconfirmed TTC original limit for {supplier}")


def _confirmed_later(conn, item, call):
    """Check the dated approval and its contract number in separate subsequent reports."""
    sources = [item["decision"], *item["related"]]
    quotes = []
    for doc, evidence in zip(sources, call["confirmation"], strict=True):
        url, digest, kind = doc
        if kind != "ttc_archive_document" or digest == item["staff"][1]:
            raise ValueError(f"Missing TTC confirmation at {url}")
        quotes.append(_passage(conn, doc, evidence))
    day = datetime.date.fromisoformat(item["date"])
    (supplier, amount), = call["awards"]
    short_name = call["confirmation_supplier"]
    if (len({doc[1] for doc in sources}) < 2
            or [b[0] for b in call["bids"] if b[0].startswith(short_name)] != [supplier]
            or f"{day:%B} {day.day}, {day.year} the Commission approved the award of a contract "
               f"to {short_name} in the amount of {amount} " not in quotes[0]
            or not all(f"Contract {call['reference']} in {day:%B %Y} to {short_name} " in q.replace(",", "")
                       for q in quotes[1:])):
        raise ValueError(f"Inconsistent TTC confirmation for {call['reference']}")


def _confirmed_history(conn, item, call):
    """Check the independently published account of the original award before any amendment."""
    url, digest, role = item["decision"]
    if (url == item["staff"][0] or digest == item["staff"][1]
            or role not in {"ttc_archive_document", "ttc_archive_report", "ttc_board"}
            or [c for c in item["calls"] if not c.get("cancelled")] != [call]
            or ttc_confirmations.fingerprint(item, []) != item["review"]):
        raise ValueError(f"Changed TTC confirmation at {url}")
    (supplier, amount, *_), = call["awards"]
    # Supplementary evidence may also give the funding decision, contract
    # number and base amount before subsequent adjustments.
    proofs = item.get("corroboration", [])
    for doc, evidence in zip(item.get("related", [])[:len(proofs)], proofs, strict=True):
        _passage(conn, doc, evidence)
    bidder = item.get("bidder", supplier).casefold()
    names = [name.casefold() for name, status, *_ in call["bids"] if status != "no_bid"]
    history = " ".join(_passage(conn, item["decision"], evidence) for evidence in item["history"])
    if names.count(bidder) != 1 or supplier not in history or not amount or amount not in history:
        raise ValueError(f"Inconsistent TTC confirmation at {url}")


def _prior_award(conn, buyer, item, call):
    """Keep the original vote distinct from the amount added by an amendment."""
    (meeting, digest, role), = item["related"]
    prior = call["prior"]
    supplier, amount, lot = prior["award"]
    staff = item["staff"]
    ref = call["reference"]
    account = _passage(conn, staff, prior["evidence"])
    if (role != "inline" or digest in {staff[1], item["decision"][1]}
            or prior["date"] >= item["date"] or ttc_confirmations.fingerprint(item, []) != item["review"]
            or ref not in account or f"Original contract amount {amount}" not in account
            or not any(b[0] == supplier and b[3] == lot for b in call["bids"])
            or any(a[0] != supplier or a[2] == lot for a in call["awards"])):
        raise ValueError(f"Inconsistent TTC original award for {ref}")
    return AgencyAward(
        buyer, ref, supplier, amount, award_date=prior["date"], report_url=meeting,
        source=SOURCE, staff_report_url=staff[0], lot=lot,
    )


def _capacity_limits(conn, item, documents):
    """Reconcile the dated approval amounts against Attachment 2 and the two Board motions."""
    call, = item["calls"]
    ref = call["reference"]
    (supplier, increase, label), = call["awards"]
    review = item["capacity"]
    proof = [" ".join(_passage(conn, doc, e) for e in excerpts)
             for doc, excerpts in zip(documents, review["evidence"], strict=True)]
    history = review["history"]
    if (list(row[0] for row in history) != ["Original contract", "Amendment 6", "Amendment 7", "Amendment 9"]
            or label != "July 2022 increase"):
        raise ValueError(f"Changed TTC amendment stages for {ref}")

    def dollars(amount):
        return Decimal(amount.removeprefix("$").replace(",", ""))

    def day(iso, pattern="%B %d, %Y"):
        return datetime.date.fromisoformat(iso).strftime(pattern)

    schedule, july, original, february, confirmation = proof
    (_, base, awarded), (_, sixth, issued), (_, seventh, voted), (_, ninth, approved) = history
    # The seventh and ninth amendments were issued after approval. Preserve
    # the approval dates and never treat the later balance as a new award.
    binding = [
        (original, f"Contract {ref} {call['title']} was awarded to {supplier} on {day(awarded)} "
                   f"for the upset limit amount of {base.removesuffix('.00')}."),
        (confirmation, f"On {day(awarded)}, Contract {ref} {call['title']} was awarded to {supplier} "),
        (schedule, f"Attachment 2 – Contract {ref} Amendments Summary"),
        (schedule, f"0 {base} {day(awarded, '%B %d/%y')}"),
        (schedule, f"6 {sixth} {day(issued, '%b %d/%y')}"),
        (schedule, f"7 {seventh} "),
        (schedule, f"9 {ninth} "),
        (schedule, f"(ECRC approval {day(approved, '%b %d/%y')})"),
        (schedule, f"The current contract value is {review['prior_limit']}"),
        (february, f"{day(voted)}, adopted the following"),
        (february, f"to AECOM for Contract {ref}"),
        (february, f"increasing the upset limit amount by {seventh.removesuffix('.00')},"),
        (july, f"{day(item['date'])}, adopted the following"),
        (july, f"{supplier} under Contract No. {ref}"),
        (july, f"increase the upset limit amount by {increase} "),
        (july, f"total upset limit amount of {review['final_limit']}"),
    ]
    # Attachment 2 differs by $99 from the narrative. Only the table
    # reconciles with both the prior limit and the final approved limit.
    prior = sum(dollars(amount) for _, amount, _ in history)
    if (any(phrase not in text for text, phrase in binding)
            or prior != dollars(review["prior_limit"]) or prior + dollars(increase) != dollars(review["final_limit"])):
        raise ValueError(f"Inconsistent TTC contract limits for {ref}")


def _capacity_history(conn, buyer, item):
    """Keep the original S85-42 limit and changes separate from the July 2022 increase."""
    call, = item["calls"]
    ref = call["reference"]
    (supplier, increase, _), = call["awards"]
    documents = [item["staff"], item["decision"], *item["related"]]
    report, vote = "ttc_archive_report", "ttc_archive_decision"
    if ([d[2] for d in documents] != [report, vote, report, vote, report]
            or len({d[1] for d in documents}) != 5 or call["bids"]
            or ttc_confirmations.fingerprint(item, []) != item["review"]):
        raise ValueError(f"Changed TTC contract review for {ref}")
    _capacity_limits(conn, item, documents)
    history = item["capacity"]["history"]

    staff, decision, earlier, approval, confirmation = [d[0] for d in documents]
    events = {(day, parse_agency_amount(amount)) for _, amount, day in history}
    events.add((item["date"], parse_agency_amount(increase)))
    notice = next((link for link in agency_portal.reviewed_links(SOURCE) if link["native_ref"] == ref), None)
    _check_award_overlap(conn, buyer, ref, supplier, set(), events=events, notice=notice,
                         sources=(staff, decision, earlier, approval, confirmation))
    # The 2020 motion is the approval date. The register also records its later issue date.
    receipts = [(confirmation, earlier), (staff, None), (approval, earlier), (staff, None)]
    return [AgencyAward(buyer, ref, supplier, amount, award_date=day, lot=label, source=SOURCE,
                        report_url=url, staff_report_url=report_url)
            for (label, amount, day), (url, report_url) in zip(history, receipts, strict=True)]


def _tunnel_increases(conn, buyer, item):
    """The 2019 history itemizes three earlier changes before the separate April vote."""
    call, = item["calls"]
    account, vote = item["related"]
    changes = item["tunnel_changes"]
    ref = call["reference"]
    if (account[2] != "ttc_archive_report" or vote[2] != "ttc_archive_decision"
            or len({doc[1] for doc in (account, vote, item["staff"], item["decision"])}) != 4
            or ttc_confirmations.fingerprint(item, []) != item["review"]):
        raise ValueError(f"Changed TTC amendment history for {ref}")
    supplier = changes["supplier"]
    _check_award_overlap(conn, buyer, ref, supplier, set(), sources=(account[0], vote[0]))
    rows = [AgencyAward(buyer, ref, supplier, amount, lot=label, source=SOURCE, report_url=account[0])
            for label, amount in changes["history"]]
    rows.append(AgencyAward(buyer, ref, supplier, changes["increase"], lot="April 2019 increase",
                            award_date=changes["date"], report_url=vote[0], staff_report_url=account[0], source=SOURCE))
    return rows


def _recess_approvals(conn, item):
    """Check the signed-off amounts, including the four increases in Appendix 2."""
    url, _, kind = item["staff"]
    text, = conn.execute("SELECT text FROM background_pdf WHERE url=?", (url,)).fetchone()
    pages = (text or "").split("\f")
    if (kind != "ttc_archive_report" or ttc_confirmations.fingerprint(item, []) != item["review"]
            or len(pages) < 8 or "approved by the Chief Executive Officer" not in " ".join(pages[4].split())
            or "Summary of Contract Awards" not in pages[6] or "Summary of Contract Amendments" not in pages[7]):
        raise ValueError("Unverified TTC recess approvals")
    for call in item["calls"]:
        page, start, end = call["lines"]
        lines = pages[page - 1].splitlines()[start - 1:end]
        row = " ".join(" ".join(lines).split()).replace("$ ", "$")
        total = call["total"]
        day = datetime.date.fromisoformat(call["approved"]).strftime("%B %d, %Y")
        # The first dollar column holds the approval. Later columns include
        # revised totals or annual spending, neither of which is another award.
        if (call["reference"] not in row.split() or day not in row
                or re.findall(r"\$[0-9,]+(?:\.\d{2})?", row)[:1] != [total]
                or round(sum(parse_agency_amount(a[1]) for a in call["awards"]), 2) != parse_agency_amount(total)
                or bool(call["bids"]) != ("only compliant bid received" in row)):
            raise ValueError(f"Changed TTC approval for {call['reference']}")
        for name, amount, *lot in call["awards"]:
            # The supplier column can wrap across other columns on the next line.
            if (not re.search(".*?".join(map(re.escape, name.split())), row)
                    or amount not in row or (page == 8 and lot[0].split()[0] not in row)):
                raise ValueError(f"Changed TTC allocation to {name}")


def _qualification_bids(conn, buyer, item, call):
    proof = item["qualification"]
    evidence = _passage(conn, item["staff"], proof["evidence"])
    names = proof["names"]
    ref = call["reference"]
    if (f"(RFSQ) No. {ref} on June 30, 2022" not in evidence
            or "six responses" not in evidence or "considered pre-qualified" not in evidence
            or evidence.split(" • ")[1:] != names or len(set(names)) != 4
            or any(name not in names for name, _ in call["bids"])):
        raise ValueError(f"Changed TTC qualification round for {ref}")
    return [AgencyBid(buyer, ref, name, source=SOURCE, report_url=item["staff"][0], status="not_stated",
                      result_stage="Prequalification passed", lot="RFSQ issued June 30, 2022")
            for name in names]


def _conditional_buses(item, evidence, supplier):
    """An approved order with an irreconcilable published total. Keep the amount unknown."""
    report, decision, later, financial, delivery = evidence
    if not item.get("conditional"):
        raise ValueError("Missing conditional TTC purchase")
    day, units, printed, components = item["conditional"]
    if (day != "2016-11-30" or units != 285 or "Date: November 30, 2016" not in report
            or "310 forty-foot diesel buses have been approved" not in report
            or "The Board approved the recommendations" not in decision
            or "At its November 30, 2016 meeting, the Board approved the purchase of 285 buses" not in later
            or "November_30/Reports/12_PAA_-_Purchase_285.pdf" not in later
            or "285 40‐foot low floor clean diesel buses in November 2016 for delivery in 2017 and 2018" not in financial
            or "Bus Maintenance received 342" not in delivery or "new Nova buses in 2017 and 40" not in delivery
            or "new Nova buses in Q1-2018" not in delivery):
        raise ValueError("Unconfirmed conditional TTC order")
    for text in (report, decision):
        if ("Authorize the amendment to Contract C32PM13774" not in text
                or f"with Nova in the amount of {printed}" not in text
                or "purchase of 285 additional 40 foot buses" not in text
                or "subject to City Council approval" not in text
                or re.findall(ttc_minutes._AMOUNT, text) != [printed, *components]
                or _dollars(printed) - sum(map(_dollars, components)) != Decimal("180000")):
            raise ValueError("Changed TTC funding condition or published discrepancy")
    return 8, day, supplier, None, "C32PM13774 amendment, 285 additional buses (published amounts disagree)"


def _dollars(amount):
    return Decimal(amount.removeprefix("$").replace(",", ""))


def _bus_increases(item, evidence):
    """The February vote is undated. The May 2016 report confirms that approval and the option count."""
    call, = item["calls"]
    (supplier, price), = call["awards"]
    original, approval, *changes = evidence[:8]
    if (item["date"] != "2014-04-30" or "April 30, 2014 meeting adopted" not in approval
            or len(changes) != 6 or "approved at the February 25, 2015 Board meeting" not in changes[4]
            or any(f"{supplier} in the amount of {price}" not in text or "purchase of 55" not in text
                   for text in (original, approval))):
        raise ValueError("Missing TTC approval for the original 55 Nova buses")

    aliases = ("Nova", "Nova Bus", supplier.removesuffix(" (Nova)"))
    for index, ((day, units, amount, components), report, vote) in enumerate(
        zip(item["fleet"], changes[::2], changes[1::2], strict=True)
    ):
        date = datetime.date.fromisoformat(day).strftime("%B %d, %Y")
        if (f"Date: {date}" not in report or index > 0 and date not in vote
                or "a contract was awarded to Nova on April 30, 2014 for the 55 buses" not in report
                or not re.search(r"Board (?:adopted|approved) the recommendation", vote)
                or sum(map(_dollars, components)) != _dollars(amount)):
            raise ValueError(f"Missing or inconsistent TTC bus approval on {day}")
        for text in (report, vote):
            # Clause 4 of the May vote omits the dollar sign on the last allowance.
            values = text.replace("4. 263,010.00 inclusive", "4. $263,010.00 inclusive")
            limits = [_dollars(v) for v in re.findall(ttc_minutes._AMOUNT, values)]
            if (not re.search(r"amendment to [Cc]ontract C32PM13774 .*?with Nova", text)
                    or f"in the amount of {amount}" not in text
                    or f"purchase of {units} additional" not in text
                    or limits != list(map(_dollars, [amount, *components]))):
                raise ValueError(f"Conflicting TTC bus amounts or quantities on {day}")
        lot = f"C32PM13774 amendment, {units} additional buses including allowances"
        yield 2 + index * 2, day, supplier, amount, lot, aliases
    yield (*_conditional_buses(item, evidence[8:], supplier), aliases)


def _sedan_increases(item, evidence):
    """Only the sedan votes allocate the increase between suppliers."""
    call, = item["calls"]
    original, approval, deferral, resumed, report, vote = evidence
    if (call.get("reference") != "P34PZ13766" or item["date"] != "2014-05-28"
            or "REQUEST FOR BIDS (RFB) NO. P34PZ13766" not in original
            or "April 30, 2014 meeting deferred" not in deferral
            or "April 30, 2014, Attachment ‘A’ was deferred" not in resumed
            or "two compliant and acceptable bids" not in resumed
            or "May 28, 2014 adopted" not in approval or "Approve the recommendation in the deferred report" not in approval
            or "competitive bid process was conducted in early 2014" not in report
            or "/April_30/Reports/Procurement_Authorization_Sedan_MeterBased" not in report.replace(" ", "")
            or "July 12, 2017, the Board approved" not in vote or "to distribute the subject increases" not in vote):
        raise ValueError("Unverified TTC sedan contract history")
    # Contract numbers and names are printed together in the amended decision.
    prior = {"C34PZ14797": "Associated Toronto Taxi Cab Co-Operative Limited (Co-Op)",
             "C34PZ14798": "Beck Taxi Limited (Beck)"}
    if {r[1] for r in item["fleet"]} != prior.keys() or len(item["fleet"]) != len(prior):
        raise ValueError("Missing or repeated TTC sedan contract")
    for day, code, name, increase, total in item["fleet"]:
        clause = (f"Contract No. {code}, {name}, in the amount of {increase} inclusive of all applicable taxes, "
                  f"increasing the total upset limit from $40,000,000 to {total}")
        if (day != "2017-07-12" or [prior[code], "$ 40,000,000"] not in call["awards"]
                or f"{prior[code]} $ 40,000,000" not in original or clause not in report or clause not in vote
                or parse_agency_amount(increase) + 40_000_000 != parse_agency_amount(total)):
            raise ValueError(f"Conflicting TTC sedan increase for {code}")
        aliases = (prior[code], prior[code].split(" (")[0], "Beck Taxi" if code == "C34PZ14798" else "Co-Op")
        yield 4, day, name, increase, f"{code} sedan service increase", aliases


def _fleet_increases(conn, buyer, item):
    call, = item["calls"]
    ref = call.get("reference", item["staff"][0])
    docs = [item["staff"], item["decision"], *item["related"]]
    role = "ttc_archive_report", "ttc_archive_decision"
    sedan = ref == "P34PZ13766"
    roles = (*role, *reversed(role), *role) if sedan else (*role * 5, "ttc_board", role[0], role[0])
    if (not item.get("fleet") or not item.get("fleet_evidence")
            or tuple(doc[2] for doc in docs) != roles or len({doc[1] for doc in docs}) != len(docs)
            or ttc_confirmations.fingerprint(item, []) != item["review"]):
        raise ValueError(f"Changed TTC fleet record for {ref}")
    evidence = [" ".join(_passage(conn, doc, quote) for quote in pages)
                for doc, pages in zip(docs, item["fleet_evidence"], strict=True)]
    increases = _sedan_increases if sedan else _bus_increases
    notice = next((link for link in agency_portal.reviewed_links(SOURCE) if link["native_ref"] == ref), None)
    # An earlier import may use an executed contract number in place of the tender number.
    identifiers = {"P34PZ13766", "C34PZ14797", "C34PZ14798"} if sedan else {"P32PM13774", "C32PM13774"}
    amendments = {doc[0] for doc in (docs[4:] if sedan else docs[2:10])}
    for other, url in conn.execute("""
        SELECT native_ref,portal_url FROM agency_solicitation WHERE buyer_id=?
        UNION ALL SELECT native_ref,report_url FROM agency_bid WHERE buyer_id=?
        UNION ALL SELECT native_ref,NULL FROM agency_award WHERE buyer_id=?
    """, (buyer, buyer, buyer)):
        if url in amendments or other != ref and (other in amendments or identifiers & agency_portal.ttc_identifiers(other)):
            raise ValueError(f"Conflicting TTC contract reference for {ref}")
    for index, day, supplier, amount, lot, aliases in increases(item, evidence):
        report, vote = docs[index][0], docs[index + 1][0]
        amounts = (amount,) if amount else (None, item["conditional"][2], "$185,422,800.97", *item["conditional"][3])
        events = {(day, parse_agency_amount(value)) for value in amounts}
        _check_award_overlap(conn, buyer, ref, supplier, set(), events=events,
                             sources=(report, vote), aliases=aliases, notice=notice)
        yield AgencyAward(buyer, ref, supplier, amount, award_date=day, lot=lot,
                          report_url=vote, staff_report_url=report, source=SOURCE)


def _award_source(conn, item, call):
    decision, approval_sha, role = item["decision"]
    if "earlier_contract" in call:
        # Both later SAP reports explicitly identify the earlier competition
        # and year. Neither supplies the contract value or exact award day.
        staff, first = call["earlier_contract"]
        later = _passage(conn, item["staff"], staff)
        original = _passage(conn, item["decision"], first)
        (provider, amount), = call["awards"]
        ref = call["reference"]
        if (role != "ttc_board" or item["staff"][1] == approval_sha or "date" in item
                or ttc_confirmations.fingerprint(item, []) != item["review"]
                or amount or call["bids"] or provider not in original
                or original.split()[:2] != later.split()[:2]
                or any("contract was awarded" not in text or f"(Proposal No. {ref})" not in text
                       for text in (original, later))):
            raise ValueError(f"Changed TTC contract history for {ref}")
        return decision, None
    if "propulsion" in item:
        return decision, item["date"]  # The executed contract is verified against both stages below.
    if "history" in item:
        _confirmed_history(conn, item, call)
        return decision, item.get("date")
    if "delegated" in call:
        _delegated_limits(conn, item, call)
        return decision, None  # The date of delegated authority is not the date of award.
    staff, digest, _ = item["staff"]
    if "confirmation" in call:
        _confirmed_later(conn, item, call)
    elif (decision == staff or approval_sha == digest
          or role not in {"ttc_archive_decision", "ttc_archive_minutes", "inline"}):
        raise ValueError(f"Missing independent TTC decision for {call.get('reference', staff)}")
    return decision, item["date"]


def import_history(conn, data_dir):
    """Import only verified reports. Keep the caller's existing rows or reject a conflict."""
    buyer, = conn.execute("SELECT id FROM buyer WHERE slug=?", (BUYER,)).fetchone() or (None,)
    if not buyer:
        raise ValueError("The TTC buyer is missing")
    review = reports()
    root = Path(data_dir) / "agencies/ttc_history"
    _check_archive(conn, root, review)
    _check_references(conn, buyer, review)
    # Earlier reviews can have a confirmed notice but no independent decision yet.
    held = {ref: (url, status, close) for ref, url, status, close in conn.execute(
        "SELECT native_ref,portal_url,status,closing_date FROM agency_solicitation WHERE buyer_id=?", (buyer,),
    )}
    newly_awarded = []
    confirmed_closings = []
    price_changes = []
    portals = {link["native_ref"]: link["portal_url"] for link in agency_portal.reviewed_links(SOURCE)}
    groups = {"agency_solicitation": [], "agency_bid": [], "agency_award": []}
    for item in review:
        staff = item["staff"][0]
        bidding = staff
        if item.get("recess"):
            _recess_approvals(conn, item)
        if "fleet" in item or "fleet_evidence" in item:
            groups["agency_award"].extend(_fleet_increases(conn, buyer, item))
        if "capacity" in item:
            groups["agency_award"].extend(_capacity_history(conn, buyer, item))
        if "tunnel_changes" in item:
            groups["agency_award"].extend(_tunnel_increases(conn, buyer, item))
        if "refurbishment" in item:
            bidding = _refurbishment(conn, buyer, root, item)
        if "medical" in item:
            groups["agency_award"].extend(_medical_history(conn, buyer, root, item))
        if "salt" in item:
            _salt_approval(conn, buyer, root, item)
        if "works_vote" in item:
            _works_vote(conn, buyer, root, item)
        if "benefits" in item:
            _benefit_contracts(conn, buyer, item)
        if "original_roster" in item:
            _original_roster(conn, buyer, root, item)
            bidding = item["decision"][0]
        if "roster" in item:
            _joint_roster(conn, buyer, item)
        for call in item["calls"]:
            ref = call.get("reference", staff)
            awards = call.get("awards", [])
            status = "cancelled" if call.get("cancelled") else None
            if awards:
                if status == "cancelled":
                    raise ValueError(f"Cancelled TTC tender with an award for {ref}")
                status = "awarded"
                decision, date = (staff, call["approved"]) if item.get("recess") else _award_source(conn, item, call)
                if "prior" in call:
                    groups["agency_award"].append(_prior_award(conn, buyer, item, call))
                for name, amount, *lot in awards:
                    groups["agency_award"].append(AgencyAward(
                        buyer, ref, name, amount or None, award_date=date, report_url=decision,
                        source=SOURCE, staff_report_url=None if item.get("recess") else staff,
                        lot=lot[0] if lot else None,
                    ))
            close = call.get("closing_date")
            notice, previous, previous_close = held.get(ref, (None, status, close))
            if ("salt" in item or "propulsion" in item) and previous_close is None:
                confirmed_closings.append((close, buyer, ref))
                close = None
            if status == "awarded" and previous is None:
                newly_awarded.append((buyer, ref))
                status = None  # Validate every other field before updating the existing row.
            groups["agency_solicitation"].append(AgencySolicitation(
                buyer, ref, call["title"], status,
                call.get("posted_date"), close,
                portals.get(ref) if notice is not None else None, source=SOURCE,
            ))
            bids = [_bid(buyer, ref, bidding, call, *bid) for bid in call["bids"]]
            if "propulsion" in item:
                bids.append(_propulsion(conn, buyer, root, item))
            if "completion" in item:
                bids.extend(_completion_bids(conn, buyer, item))
            if "qualification" in item:
                bids.extend(_qualification_bids(conn, buyer, item, call))
            if "schedule" in call:
                bids, changes = ttc_schedules.supplemental_prices(conn, bids, call["schedule"])
                price_changes.extend(changes)
            groups["agency_bid"].extend(bids)
    counts = import_agency_rows(
        conn, buyer, [], groups, lambda ref: normalize_agency_reference(BUYER, ref),
    )
    counts["agency_bid"] += ttc_schedules.apply_changes(conn, price_changes)
    conn.executemany(
        """UPDATE agency_solicitation SET status='awarded'
           WHERE buyer_id=? AND native_ref=? AND status IS NULL AND source='ttc_board'""",
        newly_awarded,
    )
    conn.executemany(
        """UPDATE agency_solicitation SET closing_date=?
           WHERE buyer_id=? AND native_ref=? AND closing_date IS NULL AND source='ttc_board'""",
        confirmed_closings,
    )
    counts["portal_links"] = agency_portal.apply_reviewed_links(conn, buyer, SOURCE)
    return counts

"""Verify amendments to TTC fleet contracts against the original calls and later Board decisions."""

from dataclasses import dataclass
import datetime
from decimal import Decimal
import re

from toronto_bids.amount import parse_agency_amount
from toronto_bids.sources import ttc_minutes


@dataclass(frozen=True)
class Change:
    report: str
    decision: str
    day: str
    supplier: str
    amount: str | None
    lot: str
    aliases: tuple[str, ...]
    other_amounts: tuple[str, ...] = ()
    with_call: bool = False


def _conditional_buses(item, evidence, supplier, aliases, sources):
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
    lot = "C32PM13774 amendment, 285 additional buses (published amounts disagree)"
    subtotal = sum(map(_dollars, components))
    return Change(*sources, day, supplier, None, lot, aliases, (printed, f"${subtotal:,.2f}", *components))


def _dollars(amount):
    return Decimal(amount.removeprefix("$").replace(",", ""))


def _bus_increases(item, evidence, sources):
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
        yield Change(*sources[index + 1], day, supplier, amount, lot, aliases, tuple(components))
    yield _conditional_buses(item, evidence[8:], supplier, aliases, sources[-1])


def _sedan_increases(item, evidence, sources):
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
        yield Change(*sources[-1], day, name, increase, f"{code} sedan service increase", aliases, (total,))


def _repairs(item, evidence, sources):
    """TTC PO C31PA16912 and the OEM's XL5004 denote a single contract."""
    call, = item["calls"]
    report, vote, later, amendment = evidence
    (supplier, amount, lot), = call["awards"]
    (date, name, increase, label), = item["fleet"]
    if (call["title"] != "Repair and Replacement of SRT Carbody (XL5004)"
            or call.get("posted_date") or call.get("closing_date")
            or call["stage"] != "Sole-source RFQ for 26 SRT vehicles"
            or call["bids"] != [[supplier, "not_stated"]]
            or "Bombardier has provided three repair prices" not in report
            or "A Request for Quotation (RFQ) was issued to Bombardier on January 25, 2017" not in report
            or "services of 26 Line 3 vehicles on the basis of sole source" not in report
            or item["date"] != "2017-04-20" or "Date: April 20, 2017" not in report
            or "April 20, 2017, the Board approved the recommendations" not in vote
            or date != "2018-05-08" or "Date: May 08, 2018" not in later
            or "May 8, 2018, the TTC Board adopted the recommendations" not in amendment
            or lot != "XL5004 increase, 26 SRT vehicles including allowance"
            or label != "XL5004 increase, 58 trucks including HST"):
        raise ValueError("Changed TTC vehicle repair history")

    for text in (report, vote):
        if (f"amendment to {supplier} for Repair and Replacement Contract XL5004" not in text
                or f"increasing the amount by {amount} for the repair of the remaining 26 SRT" not in text
                or "as an allowance for additional condition based repairs" not in text):
            raise ValueError("Changed TTC carbody approval")
    for text in (later, amendment):
        if (f"amendment to the {name} Contract XL5004" not in text
                or f"by {increase} (Incl. HST)" not in text or "58 trucks" not in text
                or f"TTC PO {call['reference']} (OEM {name} contract XL5004)" not in text):
            raise ValueError("Changed TTC truck approval")

    def other_amounts(staff, decision, change, count):
        # The motion gives the increase, the new cumulative amount and a breakdown of the increase.
        values = re.findall(ttc_minutes._AMOUNT, staff)
        if (values != re.findall(ttc_minutes._AMOUNT, decision) or len(values) != count
                or values[0] != change or _dollars(change) != sum(map(_dollars, values[2:]))):
            raise ValueError("Changed TTC repair amounts")
        return tuple(values[1:])

    aliases = (supplier, name)
    yield Change(*sources[0], item["date"], supplier, amount, lot, aliases,
                 other_amounts(report, vote, amount, 4), with_call=True)
    yield Change(*sources[1], date, name, increase, label, aliases, other_amounts(later, amendment, increase, 5))


def verify(item, docs, evidence):
    """Return the contract numbers and increases supported by verified passages."""
    call, = item["calls"]
    ref = call.get("reference")
    role = "ttc_archive_report", "ttc_archive_decision"
    if ref == "P34PZ13766":
        roles = (*role, *reversed(role), *role)
        identifiers = {ref, "C34PZ14797", "C34PZ14798"}
        increases = _sedan_increases
    elif ref == "C31PA16912":
        roles = role * 2
        identifiers = {ref, "XL5004"}
        increases = _repairs
    elif ref is None:
        roles = (*role * 5, "ttc_board", role[0], role[0])
        identifiers = {"P32PM13774", "C32PM13774"}
        increases = _bus_increases
    else:
        raise ValueError(f"Unrecognized TTC fleet reference {ref}")
    if tuple(d[2] for d in docs) != roles or len({d[1] for d in docs}) != len(docs):
        raise ValueError(f"Wrong TTC fleet documents for {ref}")
    # Any later confirmations after the votes (accounts, delivery records) can cover unrelated orders.
    sources = [(report[0], vote[0]) for report, vote in zip(docs[::2], docs[1::2])
               if (report[2], vote[2]) == role]
    return identifiers, list(increases(item, evidence, sources))

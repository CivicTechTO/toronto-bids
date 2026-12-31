"""Import selected TTC Commission votes and earlier contracts documented in the same papers."""

from importlib import resources
from pathlib import Path
import re
import tomllib

from toronto_bids.linking.agency_reference import normalize_agency_reference
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation
from toronto_bids.sources import ttc_confirmations, ttc_minutes, ttc_submissions
from toronto_bids.sources.reviewed import import_agency_rows, report_references
from toronto_bids.sources.ttc_submissions import BUYER, SOURCE, documents


def reports():
    data = resources.files("toronto_bids.data").joinpath("ttc_commission.toml")
    return tomllib.loads(data.read_text(encoding="utf-8"))["reports"]


def _page_one(conn, document):
    text, = conn.execute("SELECT text FROM background_pdf WHERE url=?", (document[0],)).fetchone()
    return " ".join((text or "").partition("\f")[0].split())


def _engineering_vote(conn, directory, item, call):
    url, digest, _ = item["decision"]
    page = (directory / "pages" / (digest + ".html")).read_text(encoding="utf-8")
    tree = ttc_minutes._meeting(page, call["date"])
    if item["staff"][0] not in tree.xpath("//a/@href"):
        raise ValueError(f"Missing TTC agenda link at {url}")
    headings = [p for p in tree.iter("p") if " ".join(" ".join(p.itertext()).split()) == item["heading"]]
    if len(headings) != 1:
        raise ValueError(f"Missing or ambiguous TTC item at {url}")
    lines = []
    for node in headings[0].itersiblings():
        if node.tag != "p":
            break
        line = " ".join(" ".join(node.itertext()).split())
        if line.partition(".")[0].isdigit():
            break
        lines.append(line)
    if call.get("conditional"):
        # Item 11. A vote to recess precedes the two recorded votes.
        # Permit the recorded attendance and vote lists between a motion and its outcome.
        # Anything else after the first motion could change what the Commission adopted.
        reject = "Vice-Chair Milczyn moved that the Commission not adopt the recommendation"
        start = [i for i, line in enumerate(lines) if reject in line]
        voting = ("Commissioner Parker requested a recorded vote", "In favour:", "Opposed:",
                  "Not present during the recorded vote:", "The meeting adjourned at ")
        if len(start) != 1 or [line for line in lines[start[0] + 1:] if not line.startswith(voting)] != [
            "The motion by Vice-Chair Milczyn lost on a vote of 3 to 4.",
            "Chair Stintz moved adoption of the recommendation contained in the staff report.",
            "The motion by Chair Stintz carried on a vote of 6 to 1.",
        ]:
            raise ValueError(f"Unconfirmed TTC conditional vote at {url}")
        return

    # Item 16. The next agenda heading shares the paragraph containing Approved.
    terms = f"{call['supplier']} (BAH) in the upset limit amount of {call['amount']}"
    if (len(lines) < 2 or lines[1].partition(" 17.")[0] != "Approved"
            or "Commission authorize the award of contract to " + terms not in lines[0]
            or terms not in _page_one(conn, item["staff"])):
        raise ValueError(f"Unconfirmed TTC engineering vote at {url}")
    ttc_submissions._passage(conn, item["staff"], (
        2, "was issued to BAH on August 26, 2010 and their proposal was submitted on September 7, 2010.",
    ))


def _banking_vote(conn, item, call):
    report = _page_one(conn, item["staff"])
    decision = _page_one(conn, item["decision"])
    if not decision.startswith("At its meeting on June 24, 2014 the TTC Board adopted the following:"):
        raise ValueError("Missing TTC adoption of the banking recommendation")
    # Only clause 1 covers the new five-year contract. Clause 2 extends the preceding contract.
    for page in (report, decision):
        first, boundary, _ = page.partition("2. The Board")
        if (not boundary or "The Board authorize the award of a contract to " + call["supplier"] not in first
                or "for " + call["title"] + " in the upset limit amount of " + call["amount"] not in first
                or "with a term of 5 years from Notification of Award on the basis of lowest priced qualified bidder"
                not in first):
            raise ValueError("Unconfirmed TTC banking award or submission")


def _reference(ref):
    if not ref.startswith("https://"):
        match = re.search(r"\bA85[\s–—-]*(71|104)\b", ref, re.I)
        if match:
            return "A85-" + match[1]
    return normalize_agency_reference(BUYER, ref)


def import_history(conn, data_dir):
    buyer, = conn.execute("SELECT id FROM buyer WHERE slug=?", (BUYER,)).fetchone() or (None,)
    if not buyer:
        raise ValueError("The TTC buyer is missing")
    directory = Path(data_dir) / "agencies/ttc_history"
    review = reports()
    ttc_submissions._check_archive(conn, directory, review)
    groups = {"agency_solicitation": [], "agency_bid": [], "agency_award": []}
    for item in review:
        staff = item["staff"][0]
        if ttc_confirmations.fingerprint(item, []) != item["review"]:
            raise ValueError(f"Changed TTC review at {staff}")
        for call in item["calls"]:
            if "history_page" in call:
                # These scanned pages name earlier awards. Their dates, if given, precede the report.
                decision = staff + f"#page={call['history_page']}"
                ref = call.get("reference", decision)
                report = None
            else:
                decision, _, kind = item["decision"]
                if kind == "inline":
                    _engineering_vote(conn, directory, item, call)
                elif kind == "ttc_archive_decision":
                    _banking_vote(conn, item, call)
                else:
                    raise ValueError(f"Missing TTC decision at {staff}")
                ref = call.get("reference", staff)
                report = staff
            award = AgencyAward(
                buyer, ref, call["supplier"], call.get("amount"), award_date=call.get("date"),
                report_url=decision, staff_report_url=report, source=SOURCE, lot=call.get("lot"),
            )
            amounts = [] if award.award_amount is None else [award.award_amount_numeric]
            ttc_submissions._check_award_overlap(
                conn, buyer, ref, call["supplier"], amounts, day=award.award_date,
            )
            groups["agency_solicitation"].append(AgencySolicitation(
                buyer, ref, call["title"], None if call.get("conditional") else "awarded", source=SOURCE,
            ))
            groups["agency_award"].append(award)
            if "submission" in call:
                groups["agency_bid"].append(AgencyBid(
                    buyer, ref, call["supplier"], report_url=staff, source=SOURCE,
                    status=call["status"], result_stage=call["submission"],
                ))
    # Other reviews also use ttc_board. Only these reports are exclusive, not entire meeting pages.
    pdfs = {url for url, _, kind in documents(review) if kind != "inline"}
    refs = {row.native_ref for row in groups["agency_solicitation"]}
    for table, ref, _, urls in report_references(conn, buyer):
        if ref not in refs and not pdfs.isdisjoint(urls):
            raise ValueError(f"Conflicting TTC report reference {ref} in {table}")
    return import_agency_rows(conn, buyer, [], groups, _reference)

"""Explicit contract awards adopted in the TTC's published minutes."""

from collections import Counter
from dataclasses import replace
import hashlib
from importlib import resources
from pathlib import Path
import re
import tomllib

from toronto_bids.amount import parse_agency_amount
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation
from toronto_bids.sources import ttc_minutes
from toronto_bids.sources.reviewed import missing_rows, verify_pdf
from toronto_bids.sources.ttc_confirmations import fingerprint
from toronto_bids.sources.ttc_expenditures import _vendor
from toronto_bids.sources.ttc_review import BOARD
from toronto_bids.store import db

SOURCE = "ttc_authorizations"


def reports():
    source = resources.files("toronto_bids.data").joinpath("ttc_authorizations.toml")
    return tomllib.loads(source.read_text(encoding="utf-8"))["reports"]


def documents(review):
    """Full inline archives of the meeting, including the votes."""
    scans = {}
    for item in review:
        yield item["url"], item["sha256"], "inline"
        if support := item.get("tabulation"):
            scans[tuple(support["document"])] = None
    yield from scans


def _vote(body, ref, name, amount, kind):
    """Keep the amount of the submitted offer separate from an award that follows it."""
    if (not re.search(rf"\b(?:Contract|Tender No\.) {re.escape(ref)}\b", body, re.I)
            or not name or name not in body or re.findall(ttc_minutes._AMOUNT, body) != [amount]):
        raise ValueError(f"Changed TTC contract details for {ref}")
    submitted = re.search(r"\b(tender|proposal) submitted by (.*?) in the (?:total )?amount of ", body, re.I)
    if submitted:
        form, bidder = submitted.groups()
        stage = form.lower()
        if re.search(r"\baward\b", bidder, re.I):
            stage = "unpriced " + stage
        if not bidder.startswith(name) or stage != kind:
            raise ValueError(f"Changed TTC submission for {ref}")
    else:
        stage = "limit" if re.search(r"\bupset\b", body, re.I) else "award"
        if re.search(r"\bsole source\b", body, re.I):
            stage = "sole-source " + stage
        if stage != kind:
            raise ValueError(f"Changed TTC approval terms for {ref}")


def _limit_value(amount):
    # G85-198 prints three "$2.1M" lines and a $6,300,000 total. Use the scale only
    # for this review's checks. The award itself keeps the source spelling.
    return parse_agency_amount("$2.1 million" if amount == "$2.1M" else amount)


def _itemized(parts, row):
    """Check one contiguous vote, including each allocation and any printed total."""
    ref = row["reference"]
    motion = " ".join(parts).removeprefix(row["heading"] + " ")
    body = motion.removesuffix(" Approved")
    accepts = "accept the Proposals from and authorize the issuance of purchase orders"
    instruction = r"It is recommended that the Commission (?:accept the Proposals from and )?authorize the "
    order = r"(?:award of (?:contracts|a contract)|issuance of purchase orders) to the following "
    if (len(parts) != row["paragraphs"] or body == motion
            or not re.match(instruction + order, body, re.I)
            or any(key != ref for key in re.findall(r"\bContract ([A-Z]\d+-\d+)\b", body))
            or re.search(r"\b(?:received|approved|notice|deferred|amendment|conditional)\b", body, re.I)
            or "upset" not in body.lower()
            or row["kind"] not in {"split", "each", "proposal limits"}
            or (accepts in body) != (row["kind"] == "proposal limits")):
        raise ValueError(f"Missing TTC allocation approval for {ref}")
    names, amounts = zip(*row["awards"], strict=True)
    expected = list(amounts)
    if row["kind"] == "each":
        if len(set(amounts)) != 1 or f"{amounts[0]} each" not in body:
            raise ValueError(f"Unequal TTC limits for {ref}")
        expected = [amounts[0]]
    if total := row.get("total"):
        values = list(map(_limit_value, amounts))
        if None in values or sum(values) != _limit_value(total):
            raise ValueError(f"Inconsistent TTC limit total for {ref}")
        expected.append(total)
    printed = re.findall(rf"\$2\.1M|{ttc_minutes._AMOUNT}", body)
    if Counter(printed) != Counter(expected) or len(set(names)) != len(names):
        raise ValueError(f"Changed TTC allocation amounts for {ref}")
    stages = row.get("stages", [""] * len(names))
    if re.findall(r"Stages? [\d&]+", body) != [s for s in stages if s]:
        raise ValueError(f"Changed TTC work stages for {ref}")
    for name, amount, stage in zip(names, amounts, stages, strict=True):
        firm, value = re.escape(name), re.escape(amount)
        if row["kind"] == "each":
            clause = firm
        else:
            # Lists place the amount either immediately before or after its supplier.
            clause = rf"(?:{value} to {firm}|{firm}(?: \([^)]*\))?(?: for | */ *| ){value})"
        if stage:
            clause += re.escape(" (upset limit) " + stage)
        if len(re.findall(clause, body)) != 1:
            raise ValueError(f"Unverified TTC supplier allocation for {ref}")
    return body


def _agenda(paragraphs, row):
    """A numbered heading can supply the ID omitted from the following motion."""
    ref = row["reference"]
    heading = row["heading"]
    starts = [n for n, p in enumerate(paragraphs) if p == heading
              or ("paragraphs" in row and p.startswith(heading + " It is recommended"))]
    if len(starts) != 1 or starts[0] + 2 >= len(paragraphs) or not re.search(
        rf"\b(?:Contract|Tender|Proposal)\s*(?:No\.?:?|#)?\s*{re.escape(ref)}\b", heading, re.I,
    ):
        raise ValueError(f"Ambiguous TTC agenda heading for {ref}")
    if "paragraphs" in row:
        return _itemized(paragraphs[starts[0]:starts[0] + row["paragraphs"]], row)
    if row["kind"] == "proposal limits" or "stages" in row:
        raise ValueError(f"Missing TTC allocation list for {ref}")
    body, outcome = paragraphs[starts[0] + 1:starts[0] + 3]
    if body.endswith(" Approved"):
        body = body.removesuffix(" Approved")
    elif not re.match(r"^approved(?:$| \d+\.)", outcome, re.I):
        raise ValueError(f"Missing TTC agenda approval for {ref}")
    names, amounts = zip(*row["awards"], strict=True)
    expected = list(amounts)
    if len(names) > 1:
        if sum(map(parse_agency_amount, amounts)) != parse_agency_amount(row["total"]):
            raise ValueError(f"Inconsistent TTC approval total for {ref}")
        if row["kind"] == "each":
            if len(set(amounts)) != 1 or f"{amounts[0]} each" not in body:
                raise ValueError(f"Ambiguous equal TTC limits for {ref}")
            expected = [amounts[0]]
        expected.append(row["total"])
    if (not body.startswith("It is recommended that the Commission ")
            or not re.search(".*?".join(map(re.escape, names)), body)
            or re.findall(ttc_minutes._AMOUNT, body) != expected
            or (row["kind"] == "revenue" and "to the Commission" not in body)):
        raise ValueError(f"Changed TTC agenda vote for {ref}")
    return body


def _claims(folder, item):
    url = item["url"]
    digest = item["sha256"]
    page = (folder / (digest + ".html")).read_bytes()
    if not url.startswith(ttc_minutes.ARCHIVE) or hashlib.sha256(page).hexdigest() != digest:
        raise ValueError(f"Changed TTC minutes at {url}")
    root = ttc_minutes._meeting(page.decode("utf-8"), item["date"])
    approved = list(ttc_minutes._approvals(root))
    passages = []
    for ref, title, name, amount, kind in item["calls"]:
        matches = [line for line, _ in approved if re.search(rf"\b{re.escape(ref)}\b", line)]
        if not title or len(matches) != 1:
            raise ValueError(f"Missing or ambiguous TTC vote for {ref}")
        body, = matches
        _vote(body, ref, name, amount, kind)
        passages.append(body)
    if "agenda" in item:
        paragraphs = [" ".join(" ".join(p.itertext()).split()) for p in root.xpath("//p|//li[not(.//p)]")]
        passages.extend(_agenda(paragraphs, row) for row in item["agenda"])
    if not passages or fingerprint(item, passages) != item["review"]:
        raise ValueError(f"Changed TTC vote evidence at {url}")
    for ref, title, name, amount, kind in item["calls"]:
        yield ref, title, [(name, amount)], kind, None
    for row in item.get("agenda", []):
        yield row["reference"], row["title"], row["awards"], row["kind"], row.get("stages")


def _tabulation(conn, buyer, folder, item, awarded):
    record = item["tabulation"]
    ref = record["reference"]
    url, digest, role = record["document"]
    verify_pdf(folder.parent / "documents" / (digest + ".pdf"), digest)
    bidders = dict(record["bids"])
    if (role != "ttc_archive_document" or not url.startswith(BOARD)
            or len(bidders) != len(record["bids"]) or awarded.get(ref) not in bidders
            or not conn.execute("""
                SELECT 1 FROM background_pdf WHERE url=? AND sha256=? AND kind=? AND http_status IS NULL
            """, (url, digest, role)).fetchone()):
        raise ValueError(f"Unverified TTC proposal list for {ref}")
    for name, status in record["bids"]:
        yield AgencyBid(
            buyer, ref, name, result_stage=record["stage"], status=status,
            report_url=url + f"#page={record['page']}", source=SOURCE,
        )


def _rows(conn, buyer, folder):
    rows = {"agency_solicitation": [], "agency_bid": [], "agency_award": []}
    seen = set()
    for item in reports():
        url = item["url"]
        awarded = {}
        for ref, title, suppliers, kind, stages in _claims(folder, item):
            if ref in seen:
                raise ValueError(f"Repeated TTC vote for {ref}")
            seen.add(ref)
            scan = item.get("tabulation", {})
            posted = scan.get("posted_date") if scan.get("reference") == ref else None
            rows["agency_solicitation"].append(AgencySolicitation(
                buyer, ref, title, status="awarded", source=SOURCE, posted_date=posted,
            ))
            for index, (name, amount) in enumerate(suppliers):
                if kind.endswith(("tender", "proposal")) or kind in ("proposal limit", "proposal limits"):
                    form = "tender" if "tender" in kind else "proposal"
                    priced = kind in ("proposal", "tender")
                    rows["agency_bid"].append(AgencyBid(
                        buyer, ref, name, amount if priced else None,
                        result_stage=f"Accepted {form} in TTC minutes",
                        price_header=f"Submitted {form} amount" if priced else None,
                        report_url=url, source=SOURCE,
                    ))
                awarded[ref] = name
                label = "Upset limit" if kind in ("limit", "proposal limit", "proposal limits", "split", "each") else None
                if stages:
                    label += ", " + stages[index]
                if kind == "sole-source limit":
                    label = "Upset limit, sole source"
                if kind == "revenue":
                    label = f"Revenue to TTC, {amount} including GST, rent and leasehold improvements"
                    amount = None
                rows["agency_award"].append(AgencyAward(
                    buyer, ref, name, amount, award_date=item["date"], lot=label,
                    report_url=url, source=SOURCE,
                ))
        if "tabulation" in item:
            rows["agency_bid"].extend(_tabulation(conn, buyer, folder, item, awarded))
    if not seen:
        raise ValueError("Missing TTC approvals")
    return rows


# On these days the same vendor had an independently numbered award for a
# different project. Earth Tech's busway and Ross Clair's Jane Station work
# are distinct from Union Station and Birchmount Garage, respectively.
_OTHER_AWARDS = {
    ("U85-6", "AY-29-D3", 2300000),
    ("E3-19", "W45-1", 2964000),
    ("P31PV05713", "GR75-11", 723000),  # Transformer rebuild vs Greenwood switchgear.
}


# The same supplier can have distinct, independently numbered contracts. These
# exceptions apply to just the two reviewed references and the stated limit.
_EQUAL_LIMITS = {
    ("A85-60", "G85-199", "giffelsassociates", 400000),
    ("P11PF02803", "U85-2", "employmentsolution", 250000),
    ("D85-9", "G85-197", "hatchmottmacdonald", 2500000),
}
_OTHER_LIMITS = {
    ("E85-17", "G85-216", "tottensimshubickiassociates1997", 1100000, "2006-05-17"),
    ("G85-154", "P02PC05910", "mccormickrankin", 1000000, "2006-01-25"),
    ("G85-197", "G85-226", "marshallmacklinmonaghan", 2500000, "2007-01-31"),
    ("G85-224", "G85-323", "norr", 5000000, "2014-08-19"),
    ("G85-224", "G85-344", "norr", 5000000, "2016-07-11"),
    ("G85-225", "G85-160", "davroctestinglaboratories", 1000000, "2002-11-20"),
}


def _overlaps(conn, buyer, awards):
    ids = [row.native_ref.replace("-", r"[\s‐‑–—-]*") for row in awards]
    pattern = re.compile(r"\b(?:" + "|".join(ids) + r")\b", re.I)
    for table in ("portal_listing", "agency_solicitation"):
        for ref, title in conn.execute(
            f"SELECT native_ref, title FROM {table} WHERE buyer_id=? AND source<>?", (buyer, SOURCE),
        ):
            if pattern.search(ref or "") or pattern.search(title or ""):
                raise ValueError(f"Possible duplicate TTC vote in {table} at {ref}")

    prices, dates = {}, {}
    for row in awards:
        ref = row.native_ref
        vendor = _vendor(row.supplier_name_raw)
        value = _limit_value(row.award_amount)
        if value is not None:
            same = prices.setdefault((vendor, value), set())
            if any((*sorted((ref, prior)), vendor, value) not in _EQUAL_LIMITS for prior in same):
                raise ValueError("Possible duplicate TTC amount in review")
            same.add(ref)
        same_day = dates.setdefault((vendor, row.award_date), set())
        # Totten Sims received separate limits for Birchmount and structural assessments.
        if same_day and (same_day | {ref} != {"E85-17", "G85-198"}
                         or vendor != "tottensimshubickiassociates1997" or ref in same_day):
            raise ValueError("Possible duplicate TTC vote in review")
        same_day.add(ref)
    for ref, name, value, day in conn.execute("""
        SELECT native_ref, supplier_name_raw, award_amount_numeric, award_date
        FROM agency_award WHERE buyer_id=? AND source<>?
        UNION ALL
        SELECT native_ref, bidder_name_raw, bid_price_numeric, NULL
        FROM agency_bid WHERE buyer_id=? AND source<>?
    """, (buyer, SOURCE, buyer, SOURCE)):
        vendor = _vendor(name)
        same_day = dates.get((vendor, day), ())
        same_price = prices.get((vendor, value), ())
        if (pattern.search(ref)
                or any((prior, ref, vendor, value, day) not in _OTHER_LIMITS for prior in same_price)
                or any((prior, ref, value) not in _OTHER_AWARDS for prior in same_day)):
            raise ValueError(f"Possible duplicate TTC vote at {ref}")


def import_history(conn, data_dir):
    """Restore missing contract facts only after checking the votes and existing records."""
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-transit-commission'").fetchone()
    if not buyer:
        raise ValueError("The TTC buyer is missing")
    rows = _rows(conn, buyer[0], Path(data_dir) / "agencies/ttc_history/pages")
    _overlaps(conn, buyer[0], rows["agency_award"])
    where = "buyer_id=? AND source=?"
    params = (buyer[0], SOURCE)
    # Prior reviews included the bids from the scan without its posting date.
    # Compare every other field before filling that single blank.
    dates = []
    for index, row in enumerate(rows["agency_solicitation"]):
        if row.posted_date and conn.execute("""
            SELECT 1 FROM agency_solicitation WHERE buyer_id=? AND source=? AND native_ref=? AND posted_date IS NULL
        """, (*params, row.native_ref)).fetchone():
            dates.append((row.posted_date, *params, row.native_ref))
            rows["agency_solicitation"][index] = replace(row, posted_date=None)
    missing = {}
    for table, items in rows.items():
        if not items and conn.execute(f"SELECT 1 FROM {table} WHERE {where}", params).fetchone():
            raise ValueError(f"Unexpected TTC authorization records in {table}")
        missing[table] = missing_rows(conn, table, items, where, params) if items else []
    for items in missing.values():
        for row in items:
            db.upsert_row(conn, row, overwrite=False)
    counts = {table: len(items) for table, items in missing.items()}
    counts["agency_solicitation"] += conn.executemany("""
        UPDATE agency_solicitation SET posted_date=?
        WHERE buyer_id=? AND source=? AND native_ref=? AND posted_date IS NULL
    """, dates).rowcount
    return counts

"""Import individually reviewed TCHC Board motions with their register and report cross-checks."""

import hashlib
from importlib import resources
from pathlib import Path
import re
import tomllib

from toronto_bids.linking.agency_reference import comparison_reference
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf
from toronto_bids.sources import tchc_awards, tchc_decisions
from toronto_bids.sources.reviewed import import_agency_rows


_BUYER = "toronto-community-housing"
_SOURCE = "tchc_votes"
_DATA = tomllib.loads(resources.files("toronto_bids.data").joinpath("tchc_votes.toml").read_text("utf-8"))
MINUTES = _DATA["minutes"]
BACKGROUNDERS = _DATA["backgrounders"]
NOTICES = _DATA["notices"]
PRE_NOTICE = _DATA["pre_notice"]
DECISIONS = _DATA["decision"]
REPORTS = _DATA["reports"]
ANNUAL = {c["annual"][0]: tchc_awards.LEGACY_REPORTS[c["annual"][0]] for c in DECISIONS if "annual" in c}


def documents(data_dir, *, keys=None):
    """Board minutes and published selection records. Annual tables use their own archive."""
    records = {**MINUTES, **BACKGROUNDERS}
    for key in records if keys is None else keys:
        url, digest = records[key]
        suffix = ".pdf" if url.endswith(".pdf") else ".html"
        yield url, Path(data_dir) / "agencies/tchc_votes" / (digest + suffix), digest


def minute_receipts(conn, data_dir, *, keys=None):
    """Check the shared original even when another Housing collection recorded it first."""
    releases = {url for url, _ in BACKGROUNDERS.values()}
    for url, path, digest in documents(data_dir, keys=keys):
        role = "selection record" if url in releases else "minutes"
        if not path.is_file():
            raise FileNotFoundError(f"Missing TCHC {role} for {url} at {path}")
        with path.open("rb") as raw:
            if hashlib.file_digest(raw, "sha256").hexdigest() != digest:
                raise ValueError(f"TCHC {role} hash mismatch at {path}")
        held = conn.execute("""
            SELECT kind,sha256,http_status,reference,document_number FROM background_pdf WHERE url=?
        """, (url,)).fetchone()
        if not held:
            yield BackgroundPdf(url, kind=_SOURCE, sha256=digest, local_path=str(path))
        elif tuple(held) != (_SOURCE, digest, None, None, None):
            raise ValueError(f"Conflicting TCHC {role} at {url}")


def _receipts(conn, data_dir):
    yield from minute_receipts(conn, data_dir)
    for url, digest, _ in REPORTS.values():
        report = conn.execute(
            "SELECT kind,sha256,http_status FROM background_pdf WHERE url=?", (url,)
        ).fetchone()
        if not report or tuple(report) != ("agency_board", digest, None):
            raise ValueError(f"Missing or changed TCHC history report at {url}")
    yield from tchc_awards._documents(conn, data_dir, ANNUAL)


def _links(conn, buyer):
    """Match each call to its one published result. The Moss Park advance notice has no result."""
    links = {}
    for url, ref, title, close, status, source, label, result in conn.execute("""
        SELECT portal_url,native_ref,title,closing_date,status,source,buyer_label,result_notice
        FROM portal_listing WHERE buyer_id=?
    """, (buyer,)):
        numbers = set(re.findall(r"(?<!\d)\d{5}(?!\d)", (ref or "") + " " + (title or "")))
        for number, notice in NOTICES.items():
            early = PRE_NOTICE.get(number)
            identity = [url, ref, (title or "").rstrip(), close]
            if number not in numbers and url != notice[0] and not (early and url == early[0]):
                continue
            if source == "bonfire" and label == "Toronto Community Housing":
                if identity == early and (status, result) == ("Closed", "no_public_award"):
                    continue
                if identity == notice and (status, result) == ("Awarded", "public_award"):
                    links[number] = url
                    continue
            raise ValueError(f"Conflicting TCHC notice for {number}")
    if links.keys() != NOTICES.keys():
        raise ValueError("Missing TCHC award notice")
    return links


def _awards(buyer, item):
    ref = item["ref"]
    if "report" in item:
        # The annual register confirms the named recipients. A later report
        # records the history. Do not date Moss Park by its committee referral.
        year, page = item["annual"]
        report = tchc_awards.url(year) + f"#page={page}"
        staff = REPORTS[item["report"]][0]
    else:
        report = MINUTES[item["minutes"]][0]
        if "page" in item:
            report += f"#page={item['page']}"
        staff = tchc_awards.url(item["annual"][0]) if "annual" in item else None
        if "offer" in item:
            staff = BACKGROUNDERS[item["offer"]["report"]][0]
    if "shared" in item:
        names = item["suppliers"]
        if (not item["shared"] or "awards" in item or len(names) < 2
                or len(names) != len({s.strip().casefold() for s in names if s.strip()})):
            raise ValueError(f"Ambiguous shared TCHC amount at {ref}")
        lines = [(name, None) for name in names]
    else:
        lines = item["awards"]
    day = item["date"].isoformat() if "date" in item else None
    for name, amount, *lots in lines:
        yield AgencyAward(
            buyer, ref, name, amount or None, award_date=day, lot=lots[0] if lots else None,
            report_url=report, staff_report_url=staff, source=_SOURCE,
        )


def _key(ref):
    value = comparison_reference(_BUYER, ref)
    if value and value.startswith(("TCHC", "BIFAC")):
        return re.sub(r"^(TCHC|BIFAC)\s*[:-]?\s*(C?\d{4})\s*[:-]\s*(\d+)$", r"\1:\2-\3", value)
    return value


def _separate_change(conn, buyer, table, ref):
    """Permit only the known Board changes when upgrading before the Board replay."""
    if ref not in ("RFP 19173", "RFP 19267") or table == "agency_bid":
        return False
    decision = next(c for c in tchc_decisions.EVIDENCE["decision"] if c["ref"] == ref)
    day = decision["date"].isoformat()
    reports = {tchc_decisions.BASE + row[0] for row in decision["reports"]}
    if table == "agency_solicitation":
        title, linked = conn.execute(
            "SELECT title,portal_url FROM agency_solicitation WHERE buyer_id=? AND native_ref=?", (buyer, ref),
        ).fetchone()
        if ref == "RFP 19173":
            # The staff report printed the termite number on Martinway's change.
            return title == decision["reports"][0][5]["title"] and not linked
        return title == "Change Order: Additional Funding for Demand Maintenance Services – Plumbing"
    rows = conn.execute("""
        SELECT supplier_name_raw,award_amount,award_date,report_url,staff_report_url FROM agency_award
        WHERE buyer_id=? AND native_ref=?
    """, (buyer, ref))
    for name, amount, date, url, staff in rows:
        if [name, amount or ""] not in decision["awards"] or date != day or (staff or url) not in reports:
            return False
    return True


def _alias(ref):
    # CO-VAC 20314 and RFP 20314 identify unrelated purchases.
    return re.sub(r"^(CO)?VAC", "VAC", re.sub(r"[\s.#-]", "", ref.upper())).removesuffix("PP")


def _firm(name):
    text = re.sub(r"\b(inc|ltd|limited|corp|corporation)\.?$", "", name.casefold())
    return re.sub(r"\W", "", text.replace("&", "and"))


def _check_existing(conn, buyer, calls, bids, awards):
    refs = {row.native_ref for row in calls}
    aliases = {_alias(other) for c in DECISIONS for other in c.get("aliases", [])}
    links = {row.portal_url for row in calls if row.portal_url}
    # A disagreement on the closing day precludes assigning the notice. An
    # existing result under that key would still risk a second copy.
    links.update(c["unlinked_notice"] for c in DECISIONS if "unlinked_notice" in c)
    for table, column in (("agency_solicitation", "portal_url"), ("agency_bid", "report_url"),
                          ("agency_award", "report_url")):
        for ref, source, url in conn.execute(
            f"SELECT native_ref,source,{column} FROM {table} WHERE buyer_id=?", (buyer,),
        ):
            if ref in refs:
                continue  # import_agency_rows checks every field of an exact reference.
            if source == _SOURCE or ref in links or url in links:
                raise ValueError(f"Conflicting TCHC vote at {ref}")
            if _alias(ref) in aliases:
                if source == "tchc_board" and _separate_change(conn, buyer, table, ref):
                    continue
                raise ValueError(f"Possible overlap with a TCHC vote at {ref}")
    for table, rows, name, price in (
        ("agency_award", awards, "supplier_name_raw", "award_amount_numeric"),
        ("agency_bid", bids, "bidder_name_raw", "bid_price_numeric"),
    ):
        priced = [(_firm(getattr(row, name)), getattr(row, price)) for row in rows if getattr(row, price) is not None]
        for ref, firm, amount in conn.execute(
            f"""SELECT native_ref,{name},{price} FROM {table}
                WHERE buyer_id=? AND source IS NOT ? AND {price} IS NOT NULL""", (buyer, _SOURCE),
        ):
            vendor = _firm(firm)
            if any(other == vendor and abs(amount - value) < 1 for other, value in priced):
                raise ValueError(f"Possible repeated TCHC {table} at {ref}")


def _evaluation(conn, buyer, item):
    """All three qualified firms also passed the RFP proposal evaluation."""
    evaluation = item["evaluation"]
    qualification = evaluation["qualification"]
    names = evaluation["proponents"]
    if (len(names) != 3 or len({name.strip().casefold() for name in names if name.strip()}) != 3
            or len(item["awards"]) != 1 or item["awards"][0] not in [[name, ""] for name in names]
            or any(year not in ANNUAL for year, _ in evaluation["annual"])):
        raise ValueError("Changed TCHC Regent Park evaluation")
    numbers = {ref.split()[-1] for ref in (qualification, item["ref"])}
    for ref, title in conn.execute(
        """SELECT native_ref,title FROM portal_listing WHERE buyer_id=?
           UNION ALL SELECT native_ref,title FROM agency_solicitation WHERE buyer_id=? AND source IS NOT ?""",
        (buyer, buyer, _SOURCE),
    ):
        if numbers.intersection(re.findall(r"(?<!\d)\d{5}(?!\d)", (ref or "") + " " + (title or ""))):
            raise ValueError(f"Possible overlap with a Regent Park competition at {ref or title}")
    heading = AgencySolicitation(buyer, qualification, evaluation["title"], source=_SOURCE)
    bids = []
    for ref, stage, record in [
        (qualification, "Passed the qualification threshold", "regent_background"),
        (item["ref"], "Rated proposal advanced to best and final offer", "regent_selection"),
    ]:
        bids.extend(AgencyBid(
            buyer, ref, name, source=_SOURCE, report_url=BACKGROUNDERS[record][0],
            result_stage=stage, status="not_stated",
        ) for name in names)
    return heading, bids


def _qualified_offer(buyer, item):
    """Only the named lowest-qualified bidder is public. Its bid and the voted cap agree."""
    offer = item["offer"]
    if (not 0 < offer["qualified"] <= offer["received"] or "notice" in item
            or not item["issued"] < item["closed"] < item["date"]
            or len(item["awards"]) != 1 or _firm(item["awards"][0][0]) != _firm(offer["bidder"])
            or offer["price"] != item["awards"][0][1]):
        raise ValueError(f"Changed TCHC qualified offer for {item['ref']}")
    staff = BACKGROUNDERS[offer["report"]][0]
    return AgencyBid(
        buyer, item["ref"], offer["bidder"], offer["price"], source=_SOURCE,
        status="compliant", result_stage="Lowest-priced qualified submission",
        report_url=f"{staff}#page={offer['page']}",
    )


def import_votes(conn, data_dir):
    """Add separate approvals without allocating shared totals or inferring bidders."""
    buyer = tchc_awards._buyer_id(conn)
    receipts = list(_receipts(conn, data_dir))
    links = _links(conn, buyer)
    calls, bids, awards = [], [], []
    for item in DECISIONS:
        if "evaluation" in item:
            heading, stages = _evaluation(conn, buyer, item)
            calls.append(heading)
            bids.extend(stages)
        if "offer" in item:
            bids.append(_qualified_offer(buyer, item))
        calls.append(AgencySolicitation(
            buyer, item["ref"], item["title"], "awarded", source=_SOURCE, portal_url=links.get(item.get("notice")),
            posted_date=item["issued"].isoformat() if "issued" in item else None,
            closing_date=item["closed"].isoformat() if "closed" in item else None,
        ))
        awards.extend(_awards(buyer, item))
    _check_existing(conn, buyer, calls, bids, awards)
    if not conn.in_transaction:
        conn.execute("BEGIN")
    conn.execute("SAVEPOINT tchc_votes")
    try:
        return import_agency_rows(
            conn, buyer, receipts, {"agency_solicitation": calls, "agency_bid": bids, "agency_award": awards}, _key,
        )
    except Exception:
        conn.execute("ROLLBACK TO tchc_votes")
        raise
    finally:
        conn.execute("RELEASE tchc_votes")

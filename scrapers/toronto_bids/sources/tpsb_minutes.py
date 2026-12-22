"""Complete Police minutes and reviewed changes to earlier competitions."""

from collections import defaultdict
from functools import cache
from importlib import resources
from pathlib import Path
import re
import tomllib

from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation
from toronto_bids.sources.reviewed import import_agency_rows, remove_orphan, verify_pdf

UPLOADS = "https://tpsb.ca/wp-content/uploads/"
_HISTORY = "tpsb_history"
_BOARD = "tpsb_board"


@cache
def manifest():
    file = resources.files("toronto_bids.data").joinpath("tpsb_minutes.toml")
    return tomllib.loads(file.read_text(encoding="utf-8"))


def documents():
    for path, digest in manifest()["packages"].items():
        yield UPLOADS + path, digest


def _held(conn, url, digest):
    return conn.execute(
        "SELECT 1 FROM background_pdf WHERE url=? AND sha256=? AND kind='agency_board' AND http_status IS NULL",
        (url, digest),
    ).fetchone() is not None


def _number(raw):
    if not raw or raw.startswith("https://"):
        return None
    # Only the records management notice omits RFPQ. The Board also uses
    # 2022-01 and 2023-01 for unrelated calls, so retain the type on those.
    if raw == "2021-05":
        return "R.F.P.Q. # 2021-05"
    refs = {num + "-" + year.upper() for num, year in re.findall(
        r"(?<!\d)(\d{7,8})\s*[-–—]\s*(\d{2}(?:[A-Za-z]|-\d+)?)(?![\dA-Za-z-])", raw,
    )}
    refs.update(f"R.F.P.Q. # {year}-{num}" for year, num in re.findall(
        r"\bR\.?F\.?P\.?Q\.?\s*#?\s*(20\d{2})\s*[-–—]\s*(\d{2})(?![\dA-Za-z-])", raw, re.I,
    ))
    if len(refs) > 1:
        raise ValueError(f"Ambiguous Police reference {raw}")
    return next(iter(refs), None)


def _check_notices(conn, buyer, calls):
    notices = defaultdict(list)
    for row in conn.execute("""
        SELECT native_ref, title, posted_date, closing_date, portal_url, source FROM portal_listing
        WHERE buyer_id=?
    """, (buyer,)):
        notices[_number(row[0])].append(tuple(row))
    owners = defaultdict(set)
    for ref, url in conn.execute(
        "SELECT native_ref, portal_url FROM agency_solicitation WHERE buyer_id=? AND portal_url IS NOT NULL", (buyer,),
    ):
        owners[url].add(ref)
    for ref, item in calls.items():
        if "notice" not in item:
            if notices[ref]:
                raise ValueError(f"Unreviewed Police MERX listing for {ref}")
            continue
        dates = item.get("conflicting_dates", (item.get("posted"), item["closed"]))
        expected = (item["portal_ref"], item.get("portal_title", item["title"]), *dates, item["notice"], "merx")
        allowed = set() if "conflicting_dates" in item else {ref}
        if notices[ref] != [expected] or owners[item["notice"]] - allowed:
            raise ValueError(f"Missing, changed or ambiguous Police MERX listing for {ref}")
        # MERX results use the notice URL as their key, outside the printed
        # reference checks in import_agency_rows. Only the known awards can coexist.
        if conn.execute("SELECT 1 FROM agency_bid WHERE buyer_id=? AND native_ref=?",
                        (buyer, item["notice"])).fetchone():
            raise ValueError(f"Overlapping Police MERX bids for {ref}")
        awards = conn.execute("""
            SELECT supplier_name_raw, award_amount, award_date, report_url, source FROM agency_award
            WHERE buyer_id=? AND native_ref=? ORDER BY supplier_name_raw
        """, (buyer, item["notice"]))
        day = item.get("portal_award_date", item["date"])
        exceptions = item.get("portal_award_dates", {})
        expected_awards = [
            (name, item["portal_amount"], exceptions.get(name, day), item["portal_report"], "merx")
            for name in item.get("portal_awards", [])
        ]
        if list(map(tuple, awards)) != expected_awards:
            raise ValueError(f"Changed Police MERX awards for {ref}")


def _original(conn, change):
    item = manifest()["calls"][change["ref"]]
    path = item["package"]
    if _held(conn, UPLOADS + path, manifest()["packages"][path]):
        return item
    return None


def _vote(change):
    return UPLOADS + change["path"].split("#")[0] + "#page=" + str(change["vote"])


def review_changes(row, contracts, conn):
    """Bind a later decision to the original competition only after checking both packages."""
    for change in manifest()["changes"]:
        if (row["url"], row["sha256"]) != (UPLOADS + change["path"], change["sha256"]):
            continue
        parent = row["url"].split("#")[0]
        if not _held(conn, parent, change["parent_sha256"]) or not _held(conn, row["url"], row["sha256"]):
            continue
        hardware = change.get("hardware")
        original = None if hardware else _original(conn, change)
        if not hardware and not original:
            continue
        if len(contracts) != 1:
            raise RuntimeError(f"Ambiguous Police decision at {row['url']}")
        [contract] = contracts
        awards = contract.get("awards", [])
        bids = contract.get("bids", [])
        if original and "prequalification_stage" in original:
            if (contract.get("posted_date") != original["posted"]
                    or contract.get("closed_date") != original["closed"]
                    or contract.get("prequalified") != [change["supplier"]]):
                raise RuntimeError(f"Changed Police prequalification at {row['url']}")
        if (contract.get("reference") != change.get("reference") or contract.get("title") != change["title"]
                or contract.get("decision_date") != (None if hardware else change["date"])
                or len(awards) != 1 or awards[0].get("supplier_name") != change["supplier"]
                or awards[0].get("amount_raw") != change["amount"] or awards[0].get("value_confidential")
                or [b.get("supplier_name") for b in bids] != ([change["supplier"]] if hardware else [])):
            raise RuntimeError(f"Changed Police decision at {row['url']}")
        contract.update(decision_date=change["date"], award_report_url=_vote(change))
        awards[0]["lot"] = change["lot"]
        if original:
            contract.update(reference=change["ref"], title=original["title"],
                            posted_date=original["posted"], closed_date=original["closed"])
    return contracts


def clean_solicitations(conn, buyer):
    """A historical upgrade can start with just the 2023 extension under the old number."""
    for change in manifest()["changes"]:
        if change.get("hardware"):
            continue
        ref = change["ref"]
        url = UPLOADS + change["path"]
        if not conn.execute("""
            SELECT 1 FROM agency_award WHERE buyer_id=? AND source=? AND native_ref=?
              AND staff_report_url=? AND report_url=? AND supplier_name_raw=? AND award_amount=? AND lot=?
        """, (buyer, _BOARD, ref, url, _vote(change), change["supplier"], change["amount"], change["lot"])).fetchone():
            continue
        if change.get("reference"):
            conn.execute("""
                UPDATE agency_solicitation SET title=?
                WHERE buyer_id=? AND source=? AND native_ref=? AND title=?
            """, (manifest()["calls"][ref]["title"], buyer, _BOARD, ref, change["title"]))
        else:
            remove_orphan(conn, buyer, _BOARD, url, url, change["sha256"])


def _existing_changes(conn, buyer, awards):
    """Allow exact, already recorded amendments alongside the historical award."""
    for change in manifest()["changes"]:
        if change.get("hardware"):
            continue
        url = UPLOADS + change["path"]
        if conn.execute(
            "SELECT 1 FROM agency_award WHERE buyer_id=? AND native_ref=? AND staff_report_url=?",
            (buyer, change["ref"], url),
        ).fetchone():
            if (not _held(conn, url, change["sha256"])
                    or not _held(conn, url.split("#")[0], change["parent_sha256"])):
                raise ValueError(f"Missing Police amendment evidence at {url}")
            awards.append(AgencyAward(
                buyer, change["ref"], change["supplier"], change["amount"], lot=change["lot"],
                award_date=change["date"], source=_BOARD, report_url=_vote(change), staff_report_url=url,
            ))


def import_history(conn, data_dir):
    """Read reviewed votes from complete held packages. Never extract or replace automated sections."""
    row = conn.execute("SELECT id FROM buyer WHERE slug='toronto-police-service'").fetchone()
    if not row:
        raise ValueError("The Toronto Police Service buyer is missing")
    buyer = row[0]
    data = manifest()
    folder = Path(data_dir) / "agencies/tpsb"
    for url, digest in documents():
        verify_pdf(folder / (digest + ".pdf"), digest)
        if not _held(conn, url, digest):
            raise ValueError(f"Missing or changed Police meeting package at {url}")
    _check_notices(conn, buyer, data["calls"])
    solicitations, bids, awards, link = [], [], [], []
    _existing_changes(conn, buyer, awards)
    later_awards = {award.native_ref for award in awards}
    board_calls = {c["ref"] for c in data["changes"] if not c.get("hardware")}
    for ref, item in data["calls"].items():
        parent = UPLOADS + item["package"]
        source = _BOARD if ref in board_calls else _HISTORY
        portal = None if "conflicting_dates" in item else item.get("notice")
        if source == _BOARD and conn.execute(
            "SELECT 1 FROM agency_solicitation WHERE buyer_id=? AND native_ref=? AND portal_url IS NULL",
            (buyer, ref),
        ).fetchone():
            link.append((portal, buyer, ref))
            portal = None
        # MERX can publish a roster as $1 awards. Only a later purchase
        # establishes an award on a prequalification.
        stage = item.get("prequalification_stage")
        status = None if stage and ref not in later_awards else "awarded"
        solicitations.append(AgencySolicitation(
            buyer, ref, item["title"], status, item.get("posted"), item.get("closed"), portal, source=source,
        ))
        for bid in item.get("bids", []):
            bids.append(AgencyBid(
                buyer, ref, bid["name"], bid.get("price"), source=_HISTORY, status=bid.get("status", "not_stated"),
                price_header=bid.get("header"), result_stage=bid.get("stage", stage or "Submissions"), lot=bid.get("lot"),
                report_url=f"{parent}#page={bid['page']}",
            ))
        decision = item.get("follow_up", (
            item.get("vote_package", item["package"]), item["vote"], item["minute"], item["date"],
        ))
        filename, page, _, day = decision
        if item.get("later_limit"):
            # MERX confirms the original selection. A later Board motion raises the contract ceiling.
            if (item.get("portal_amount") != "Undisclosed" or item["portal_award_date"] >= day
                    or len(item["portal_awards"]) != 1 or len(item["awards"]) != 1):
                raise ValueError(f"Ambiguous Police contract limit for {ref}")
        elif "portal_awards" in item:
            continue
        for award in item["awards"]:
            awards.append(AgencyAward(
                buyer, ref, award["name"], award.get("amount"), source=_HISTORY, lot=award.get("lot"),
                award_date=None if item.get("prior") or award.get("prior") else day,
                report_url=f"{UPLOADS}{filename}#page={page}", staff_report_url=parent,
            ))
        amendments = item.get("extensions", [])
        if "amendment" in item:
            if amendments:
                raise ValueError(f"Ambiguous Police amendments for {ref}")
            amendments = [item["amendment"]]
        seen_lots = {row.get("lot") for row in item["awards"]}
        last_day = day
        for amendment in amendments:
            [original] = item["awards"]
            # An undated original can be attested in the same report as its increase.
            if (amendment["package"] not in data["packages"] or amendment["vote"] < 1
                    or not amendment["lot"] or amendment["lot"] in seen_lots
                    or (not original.get("prior") and amendment["date"] <= last_day)):
                raise ValueError(f"Unverified or repeated Police amendment for {ref}")
            seen_lots.add(amendment["lot"])
            last_day = amendment["date"]
            staff = UPLOADS + amendment["package"]
            awards.append(AgencyAward(
                buyer, ref, original["name"], amendment.get("amount"), source=_HISTORY, lot=amendment["lot"],
                award_date=amendment["date"], staff_report_url=staff, report_url=f"{staff}#page={amendment['vote']}",
            ))
    counts = import_agency_rows(
        conn, buyer, [],
        {"agency_solicitation": solicitations, "agency_bid": bids, "agency_award": awards}, _number,
    )
    conn.executemany(
        "UPDATE agency_solicitation SET portal_url=? WHERE buyer_id=? AND native_ref=? AND portal_url IS NULL",
        link,
    )
    return counts

"""Cross-check annual Toronto Police purchases against the cited Board decisions."""

from functools import lru_cache
from importlib import resources
import re
import tomllib

from toronto_bids.amount import parse_agency_amount
from toronto_bids.extract import EXTRACTOR_VERSION, cached_contracts
from toronto_bids.sources import tpsb_submissions
from toronto_bids.sources.reviewed import retire_empty_alias


_UPLOADS = "https://tpsb.ca/wp-content/uploads/"


@lru_cache(maxsize=1)
def manifest():
    source = resources.files("toronto_bids.data").joinpath("tpsb_disclosures.toml")
    return tomllib.loads(source.read_text(encoding="utf-8"))


def reviews():
    return manifest()["reviews"]


def _matches(entry, contracts):
    if len(contracts) != entry.get("count", 1):
        return False
    claim = contracts[entry.get("position", 1) - 1]
    awards = claim.get("awards", [])
    return (
        not claim.get("bids")
        and not claim.get("award_date")
        and not claim.get("posted_date")
        and not claim.get("closed_date")
        and claim.get("reference") == entry.get("reference")
        and claim.get("decision_date") == entry.get("date")
        and claim.get("title") == entry["title"]
        and len(awards) == 1
        and not awards[0].get("value_confidential")
        and awards[0].get("supplier_name") == entry["supplier"]
        and awards[0].get("amount_raw") == entry["amount"]
    )


def _fallback(entry):
    url = _UPLOADS + entry["path"]
    return f"{url}#{entry['position']}" if "position" in entry else url


@lru_cache(maxsize=1)
def _decisions():
    """A spending review may cite an authority already covered by a contract review."""
    return {
        _fallback(entry): entry
        for group in reviews() for entry in group["reports"]
        if "minutes" in entry and not entry.get("supplement") and ("initial" in entry or "ref" in entry)
    }


def _approved_awards(entry):
    """A cited motion can cover different suppliers and terms than the annual purchase."""
    if "awards" in entry:
        return entry["awards"]
    return [{"supplier_name": entry["supplier"], "amount_raw": entry.get("initial", entry["amount"])}]


def _evidence(conn, review):
    """Check each original package and extraction, distinguishing a pending replacement."""
    pending = False
    checks = [(entry, _matches) for entry in review["reports"]]
    for entry in review["reports"]:
        if "submission" in entry:
            original = tpsb_submissions.original_decision(
                entry["submission"], entry["ref"], entry["scope"], entry["supplier"],
            )
            if not original:
                return "incomplete"
            checks.append((original, tpsb_submissions.matches_report))
    for entry, matches in checks:
        packages = {}
        if "parent" in entry:
            packages[entry["parent"].removeprefix(_UPLOADS)] = entry["digest"]
        if "minutes" in entry:
            minutes, digest = entry["minutes"]
            packages[minutes.split("#")[0]] = digest
        source = entry["path"].split("#")[0]
        if source not in packages:
            packages[source] = manifest()["annual_packages"][source]
        for package, digest in packages.items():
            if not conn.execute("""
                SELECT 1 FROM background_pdf
                WHERE url=? AND sha256=? AND kind='agency_board' AND http_status IS NULL
            """, (_UPLOADS + package, digest)).fetchone():
                return "incomplete"
        row = conn.execute("""
            SELECT bp.url, bp.sha256, ec.result_json,
                   EXISTS (SELECT 1 FROM extraction_cache replacement
                           WHERE replacement.sha256=bp.sha256
                             AND replacement.extractor_version=ec.extractor_version) AS extracted
            FROM background_pdf bp JOIN extraction_cache ec ON ec.sha256=? AND ec.extractor_version=?
            WHERE bp.url=? AND bp.kind='agency_board' AND bp.http_status IS NULL
        """, (entry["sha256"], EXTRACTOR_VERSION, _UPLOADS + entry["path"])).fetchone()
        if not row or not matches(entry, cached_contracts(row)):
            return "incomplete"
        if row["sha256"] != entry["sha256"]:
            if row["extracted"]:
                return "incomplete"
            pending = True
    return "pending" if pending else "current"


def _complete(conn, review, *, replay=False):
    """Pending reports can protect an existing decision, never establish a new one."""
    state = _evidence(conn, review)
    if state == "current" or not replay:
        return state == "current"

    published = False
    intact = True
    for entry in review["reports"]:
        if entry.get("omit") or entry.get("expenditure"):
            # An independent contract review can exist in a partial archive
            # that never suppressed this annual purchase.
            if conn.execute("""
                SELECT 1 FROM agency_award a JOIN buyer b ON b.id=a.buyer_id
                WHERE b.slug='toronto-police-service' AND a.source='tpsb_board'
                  AND a.native_ref=? AND a.report_url=?
            """, (_fallback(entry), _UPLOADS + entry["path"])).fetchone():
                return False
            continue
        expected = entry if entry.get("supplement") else _decisions().get(_fallback(entry), entry)
        source = _UPLOADS + entry["path"]
        report = _UPLOADS + entry["minutes"][0] if "minutes" in entry else source
        ref = expected.get("ref") or expected.get("reference") or _fallback(entry)
        for award in _approved_awards(expected):
            rows = conn.execute("""
                SELECT a.native_ref, a.award_amount, a.award_date, a.lot
                FROM agency_award a JOIN buyer b ON b.id=a.buyer_id
                WHERE b.slug='toronto-police-service' AND a.source='tpsb_board'
                  AND a.report_url=? AND a.staff_report_url IS ? AND a.supplier_name_raw=?
            """, (report, source if "minutes" in entry else None, award["supplier_name"])).fetchall()
            claim = (ref, award.get("amount_raw"), expected.get("approved", entry.get("date")), award.get("lot"))
            if rows and ("minutes" in entry or any(r[0] == ref for r in rows)):
                published = True
            if list(map(tuple, rows)) != [claim]:
                intact = False
    if state == "pending" and published and intact:
        return True
    if published:
        raise RuntimeError(f"Reviewed Toronto Police disclosure changed for {review['reports'][0]['path']}")
    return False


def _check_other_award(conn, entry, award):
    """The same authorization must not also exist under a separate reference."""
    conflict = conn.execute("""
        SELECT 1 FROM agency_award a JOIN buyer b ON b.id=a.buyer_id
        WHERE b.slug='toronto-police-service'
          AND (a.source!='tpsb_board' OR a.native_ref NOT IN (?, ?))
          AND a.supplier_name_raw COLLATE NOCASE IN (?, ?)
          AND (a.report_url=? OR (a.award_date=? AND a.award_amount_numeric IS ?))
    """, (entry["ref"], _fallback(entry), award["supplier_name"],
          entry["supplier"] if entry.get("supplement") else None, _UPLOADS + entry["minutes"][0],
          entry.get("approved", entry.get("date")), parse_agency_amount(award.get("amount_raw")))).fetchone()
    if conflict:
        raise RuntimeError(f"Duplicate Toronto Police decision for {entry['ref']}")


def _check_order(conn, entry):
    """Keep each order and every member of a printed group exclusive to this record."""
    ref = entry["ref"]
    numbers = set(re.findall(r"\d+", ref))
    expected = {
        "agency_solicitation": (
            "title, status, posted_date, closing_date, portal_url", (entry["scope"], "awarded", None, None, None),
        ),
        "agency_award": (
            "supplier_name_raw, award_amount, award_amount_numeric, value_confidential, award_date, "
            "report_url, staff_report_url, lot",
            (entry["supplier"], None, None, 0, None, _UPLOADS + entry["minutes"][0], _UPLOADS + entry["path"], None),
        ),
        "agency_bid": ("bidder_name_raw", None),
        "portal_listing": ("portal_url", None),
    }
    possible = " OR ".join("instr(native_ref, ?)" for _ in numbers)
    for table, (fields, allowed) in expected.items():
        rows = conn.execute(f"""
            SELECT native_ref, source, {fields} FROM {table}
            WHERE buyer_id=(SELECT id FROM buyer WHERE slug='toronto-police-service') AND ({possible})
        """, tuple(numbers))
        for key, source, *facts in rows:
            if numbers.intersection(n.lstrip("0") for n in re.findall(r"\d+", key)):
                if key != ref or source != "tpsb_board" or tuple(facts) != allowed:
                    raise RuntimeError(f"Conflicting Toronto Police order {key} for {ref}")


def _verified_entries(row, contracts, conn):
    """Validate all uses of the original claims before a decision edits one in place."""
    entries = []
    for review in reviews():
        for entry in review["reports"]:
            if row["url"] != _UPLOADS + entry["path"]:
                continue
            # Repeated authorities are evidence for the annual purchase only.
            if not entry.get("supplement") and _decisions().get(_fallback(entry), entry) != entry:
                continue
            if (not _complete(conn, review, replay=True) or row["sha256"] != entry["sha256"]
                    or not _matches(entry, contracts)):
                continue
            if entry.get("ref", "").startswith("PO "):
                _check_order(conn, entry)
            entries.append(entry)
    return entries


def review_contracts(row, contracts, conn):
    supplements = []
    for entry in _verified_entries(row, contracts, conn):
        claim = contracts[entry.get("position", 1) - 1]
        if entry.get("omit") or entry.get("expenditure"):
            # Keep the position of every neighbouring procurement in the same appendix.
            claim["awards"] = []
        else:
            if entry.get("supplement"):
                # Cite the history without replacing the later decision in the same report.
                claim = {}
                supplements.append(claim)
            if "ref" in entry:
                claim["reference"] = entry["ref"]
            if "scope" in entry:
                for award in _approved_awards(entry):
                    _check_other_award(conn, entry, award)
                claim["title"] = entry["scope"]
            if "minutes" in entry:
                claim["award_report_url"] = _UPLOADS + entry["minutes"][0]
            if "awards" in entry:
                claim["awards"] = [dict(a) for a in entry["awards"]]
            elif "initial" in entry:
                claim["awards"][0]["amount_raw"] = entry["initial"]
            if "approved" in entry:
                claim["decision_date"] = entry["approved"]
    if supplements and len(contracts) == 1 and not contracts[0].get("reference"):
        # The original single-report URL must not acquire a new #1 suffix.
        contracts[0]["reference"] = row["url"]
    return contracts + supplements


def clean_solicitations(conn, buyer_id):
    """Reconcile verified extension titles and retire only unused URL fallbacks."""
    for review in reviews():
        if not _complete(conn, review):
            continue
        # A linked extension can be inserted before the report whose extraction
        # carries the number. Preserve that report's title in either import order.
        numbered = {r["reference"]: r["title"] for r in review["reports"] if r.get("reference")}
        for entry in review["reports"]:
            if entry.get("reference") or entry.get("supplement"):
                continue
            ref = entry.get("ref")
            if ref in numbered:
                conn.execute("""
                    UPDATE agency_solicitation SET title=?
                    WHERE buyer_id=? AND source='tpsb_board' AND native_ref=? AND title=?
                      AND portal_url IS NULL AND posted_date IS NULL AND closing_date IS NULL
                """, (numbered[ref], buyer_id, ref, entry["title"]))
            if not (entry.get("omit") or entry.get("expenditure") or ref):
                continue
            retire_empty_alias(conn, buyer_id, "tpsb_board", _fallback(entry), entry["title"])

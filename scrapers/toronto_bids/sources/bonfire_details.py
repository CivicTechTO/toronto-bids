"""Capture rendered public Bonfire awards and supporting files in an authorized session."""

import hashlib
import json
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from toronto_bids import config
from toronto_bids.amount import parse_agency_amount
from toronto_bids.models import AgencyAward
from toronto_bids.sources.bonfire import archive_document, check_retry_deadline, defer_retry, validate_document_pdf
from toronto_bids.sources.council import validate_pdf_file
from toronto_bids.store import db

_DOCUMENT_COLUMNS = ("file", "type", "description", "date created", "actions")
_AWARD_COLUMNS = ("vendor", "date awarded", "value")
_EMPTY_TABLE = {"no data available in table", "no records to display"}
_DOWNLOAD = (
    "a[download], a[title*='download' i], button[title*='download' i], "
    "a[aria-label*='download' i], button[aria-label*='download' i]"
)


# Issue #376 documents one public result whose two pieces of evidence must
# both survive replay. Never synthesize either from the financial reports.
_TAF_GUIDE = "https://taf.bonfirehub.ca/opportunities/97473"
_TAF_NOTICE = "Contract Award Notification.pdf"


def _guide_award_gap(awards):
    if not any(vendor == "Buy Social Canada" for vendor, _, _ in awards):
        return "25Pr02 award table lacks the previously recorded supplier"
    if [tuple(line) for line in awards] != [("Buy Social Canada", None, None)]:
        return "25Pr02 award table differs from the previously recorded supplier, blank date or blank value"
    return None


def _guide_file_conflict(conn, digest):
    """The independently reviewed RFP is available even before it has been imported."""
    from toronto_bids.sources.bonfire_publishers import FILES

    if any(d["opportunity"] == _TAF_GUIDE and d["kind"] == "solicitation" and d["sha256"] == digest
           for d in FILES):
        return True
    return conn.execute("""SELECT 1 FROM bonfire_document
                           WHERE portal_url=? AND sha256=? AND (kind<>'award_notice' OR filename<>?)""",
                        (_TAF_GUIDE, digest, _TAF_NOTICE)).fetchone() is not None


def _guide_evidence_gap(conn, data_dir, report):
    if report["opportunity"] != _TAF_GUIDE:
        return None
    if report["listing"]["native_ref"] != "25Pr02":
        return "25Pr02 opportunity reference changed"
    if reason := _guide_award_gap(report["award_rows"]):
        return reason
    notices = [d for d in report["documents"] if d["filename"] == _TAF_NOTICE
               and d["kind"] == "award_notice" and d.get("current") is True]
    if len(notices) != 1:
        return "25Pr02 requires one current Contract Award Notification.pdf"
    notice, = notices
    if not re.fullmatch(r"Nov(?:ember)? 25(?:th)?,? 2025,? 3:17 PM EST", notice["created"], re.I):
        return "25Pr02 award document posting time needs review"
    if _guide_file_conflict(conn, notice["sha256"]):
        return "25Pr02 award notice duplicates a different document"
    # A filename and a valid PDF alone do not identify the enclosed award.
    # Preserve image-only or differently worded copies for manual review.
    try:
        text = _normalize(validate_pdf_file(data_dir / notice["archive_path"], check_text=True) or "")
    except (OSError, ValueError):
        text = ""
    if not re.search(r"\b25Pr02\b", text, re.I) or not re.search(r"\bBuy Social Canada\b", text, re.I):
        return "Check the original PDF for 25Pr02 and Buy Social Canada"
    return None


class PortalAccessBlocked(ValueError):
    """Report a blocked session without attempting to defeat its access controls."""


def _normalize(text):
    return " ".join(text.split())


def _table(page, columns):
    matches = []
    for table in page.get_by_role("table").all():
        labels = tuple(_normalize(s).casefold() for s in table.get_by_role("columnheader").all_inner_texts())
        if labels[:len(columns)] == columns:
            matches.append(table)
    if len(matches) > 1:
        raise ValueError(f"Multiple visible Bonfire tables match {columns[0]}")
    return matches[0] if matches else None


def _rows(table, columns):
    if table is None:
        return
    # DataTables may only render the first page. Do not silently import that subset.
    wrapper = table.locator("xpath=ancestor::*[contains(@class,'dataTables_wrapper') "
                            "or contains(@class,'dt-container')][1]")
    rows = table.locator("tbody tr").all()
    if not rows:
        raise ValueError(f"Bonfire {columns[0]} table has no rows or empty-table message")
    parsed = []
    for row in rows:
        cells = [_normalize(c) for c in row.locator("td").all_inner_texts()]
        if len(rows) == 1 and len(cells) == 1:
            if cells[0].casefold() == "no matching records found":
                raise ValueError(f"Bonfire {columns[0]} table filter needs review")
            if cells[0].casefold() in _EMPTY_TABLE:
                continue
        if len(cells) < len(columns):
            raise ValueError(f"Unrecognized Bonfire {columns[0]} table row")
        parsed.append((row, tuple(cells[:len(columns)])))
    for info in wrapper.locator(".dataTables_info, .dt-info").all_inner_texts():
        message = _normalize(info).replace(",", "").casefold()
        count = re.fullmatch(r"showing (\d+) to (\d+) of (\d+) (?:entries|rows|records)", message)
        if not count or tuple(map(int, count.groups())) != (int(bool(parsed)), len(parsed), len(parsed)):
            raise ValueError(f"Bonfire {columns[0]} table pagination needs review")
    yield from parsed


def _nullable(text):
    return None if text in ("", "-", "—", "–") else text


def _award_date(text):
    if not text:
        return None
    match = re.match(r"^([A-Za-z]+) (\d{1,2})(?:st|nd|rd|th)?[,]? (\d{4})(?:,|$)", text)
    if match:
        for fmt in ("%b %d %Y", "%B %d %Y"):
            try:
                return datetime.strptime(" ".join(match.groups()), fmt).date().isoformat()
            except ValueError:
                continue
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return datetime.strptime(text, "%Y-%m-%d").date().isoformat()
    return None  # The visible string is retained in the capture receipt.


def _access_block(response):
    if response.headers.get("cf-mitigated") == "challenge":
        return f"Cloudflare challenge (HTTP {response.status})"
    if response.status in (401, 403, 429) or response.headers.get("retry-after"):
        return f"Bonfire access blocked (HTTP {response.status})"
    return None


def _open_page(page, listing):
    response = page.goto(listing["portal_url"], wait_until="domcontentloaded", timeout=30_000)
    if response is None:
        raise ValueError("Bonfire returned no navigation response")
    if reason := _access_block(response):
        raise PortalAccessBlocked(reason)
    if response.status >= 400:
        raise ValueError(f"Bonfire returned HTTP {response.status}")
    wanted, actual = map(urlsplit, (listing["portal_url"], page.url))
    if (wanted.netloc, wanted.path) != (actual.netloc, actual.path) or actual.scheme != "https":
        raise PortalAccessBlocked("Bonfire redirected away from the opportunity")
    page.get_by_text("Project Details", exact=True).first.wait_for(timeout=15_000)
    identity = listing["native_ref"] or listing["title"]
    if not identity or not page.get_by_text(identity, exact=True).filter(visible=True).count():
        raise ValueError("Rendered Bonfire opportunity identity disagrees with the archived listing")


_AWARD_SCOPE = "buyer_id=? AND native_ref=? AND source='bonfire'"


def _held_awards(conn, listing):
    """Check every award in the rebuild scope, including those with conflicting provenance."""
    identity = listing["buyer_id"], listing["portal_url"]
    observations = []
    for row in conn.execute(f"""
        SELECT supplier_name_raw, award_amount, award_date, award_amount_numeric, report_url,
               value_confidential, staff_report_url, publication_date, lot
        FROM agency_award WHERE {_AWARD_SCOPE}
    """, identity):
        name, amount, date, numeric, report, confidential, staff, published, lot = row
        if (report != listing["portal_url"] or numeric != parse_agency_amount(amount)
                or confidential != 0 or staff is not None or published is not None or lot is not None):
            raise ValueError("Conflicting Bonfire award source or amount")
        observations.append((name, amount, date))
    return observations


def _store_awards(conn, listing, observations):
    url = listing["portal_url"]
    rows = [
        AgencyAward(buyer_id=listing["buyer_id"], native_ref=url, supplier_name_raw=vendor,
                    award_amount=value, award_date=_award_date(date), report_url=url, source="bonfire")
        for vendor, date, value in observations
    ]
    if len(rows) != len({(r.supplier_name_raw, r.award_amount) for r in rows}):
        raise ValueError("Bonfire published ambiguous repeated award rows")
    identity = (listing["buyer_id"], url)
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        # A roster can name the same supplier once per service category.
        # Preserve the published table for review before adding another award.
        if rows and conn.execute("""
            SELECT 1 FROM agency_award WHERE buyer_id=? AND native_ref=? AND source='waterfront_roster'
        """, identity).fetchone():
            raise ValueError("Bonfire award overlaps a Waterfront roster appointment")
        prior = set(_held_awards(conn, listing))
        incoming = {(r.supplier_name_raw, r.award_amount, r.award_date) for r in rows}
        # Match identical lines first. Only a unique, unused replacement can
        # supply a missing date or amount on a previously published line.
        available = incoming - prior
        for supplier, amount, date in prior - incoming:
            matches = [line for line in available if line[0] == supplier
                       and (amount is None or line[1] == amount) and (date is None or line[2] == date)]
            if len(matches) != 1:
                raise ValueError("Bonfire award table omits or changes previously recorded evidence")
            available.remove(matches[0])
        if rows:
            db.rebuild_rows(conn, rows, scope=_AWARD_SCOPE, params=identity)


def _safe_filename(name):
    return (isinstance(name, str) and name not in ("", ".", "..")
            and not any(c in name for c in ("/", "\\", "\x00", "?")))


def _sign_in_gap(receipt, pending):
    receipt["sign_in_required"] = True
    reason = "sign-in required for supporting files"
    if not pending:
        receipt["gaps"].append({"reason": reason})
    for _, (name, *_) in pending:
        if _safe_filename(name):
            receipt["gaps"].append({"filename": name, "reason": reason})
        else:
            receipt["gaps"].append({"reason": reason})


def _download_action(row):
    actions = row.locator(_DOWNLOAD).filter(visible=True)
    if actions.count() == 0:
        actions = row.get_by_role("link", name="Download", exact=True).or_(
            row.get_by_role("button", name="Download", exact=True)).filter(visible=True)
    if actions.count() == 1 and actions.first.is_enabled():
        return actions.first
    return None


def _read_opportunity(page, conn, data_dir, listing, receipt, prior, blocked):
    if listing["portal_url"] == _TAF_GUIDE and listing["native_ref"] != "25Pr02":
        raise ValueError("25Pr02 opportunity reference changed")
    _open_page(page, listing)
    if blocked:
        return
    # A changed award or malformed table must never obscure a sign-in barrier.
    login = page.get_by_text(re.compile(r"log in or register", re.I)).filter(visible=True)
    download_login = page.get_by_text(re.compile(r"(?:log in|sign in|register).*?to download", re.I)).filter(visible=True)
    restricted = bool(download_login.count())
    if restricted or login.count():
        receipt["sign_in_required"] = True
    files = _table(page, _DOCUMENT_COLUMNS)
    # A generic login link also appears on public pages. Only clear this
    # provisional stop after checking the entire table, before reusing files.
    if receipt.get("sign_in_required") and not restricted and files is not None:
        if all(_download_action(row) is not None for row, _ in _rows(files, _DOCUMENT_COLUMNS)):
            del receipt["sign_in_required"]
    table = _table(page, _AWARD_COLUMNS)
    awards = [(vendor, _nullable(date), _nullable(value))
              for _, (vendor, date, value) in _rows(table, _AWARD_COLUMNS)]
    if any(not _nullable(vendor) for vendor, _, _ in awards):
        raise ValueError("A Bonfire award row is missing its supplier")
    receipt["award_table_observed"] = table is not None
    try:
        if listing["portal_url"] == _TAF_GUIDE and awards and (reason := _guide_award_gap(awards)):
            raise ValueError(reason)
        _store_awards(conn, listing, awards)
    except ValueError:
        receipt["conflicting_award_rows"] = awards
        raise
    receipt["award_rows"] = awards
    if not awards and (listing["result_notice"] == "public_award" or listing["status"] == "Awarded"):
        receipt["gaps"].append({"reason": "public award table has no visible rows"})
    elif table is None and listing["result_notice"] != "no_public_award":
        receipt["gaps"].append({"reason": "award table missing and award indicator unknown"})

    if receipt.get("sign_in_required"):
        # Stop even when the table is paginated or fails to parse. When
        # names are visible, keep a checklist without touching any action.
        _sign_in_gap(receipt, list(_rows(files, _DOCUMENT_COLUMNS)))
        return
    if files is None:
        receipt["gaps"].append({"reason": "supporting documentation table did not render"})
        return

    descriptors = list(_rows(files, _DOCUMENT_COLUMNS))
    keys = {(name, description, created) for _, (name, _, description, created, _) in descriptors}
    if len(keys) != len(descriptors):
        raise ValueError("Bonfire published indistinguishable document rows")
    if listing["portal_url"] == _TAF_GUIDE:
        # Establish the hashes of the other files before accepting the notice.
        descriptors.sort(key=lambda item: item[1][0] == _TAF_NOTICE)
    retained = {(doc["filename"], doc["description"], doc["created"]): doc
                for doc in prior.get("documents", []) if doc.get("current") is True and doc["created"]}
    for index, (row, (name, file_type, description, created, _)) in enumerate(descriptors):
        if not _safe_filename(name):
            raise ValueError("Bonfire supporting document has an invalid filename")
        held = retained.get((name, description, created))
        retry_notice = (listing["portal_url"] == _TAF_GUIDE and name == _TAF_NOTICE
                        and prior.get("state") != "complete")
        if held and not retry_notice:
            receipt["documents"].append(held)
            continue
        action = _download_action(row)
        if action is None:
            if login.count():
                _sign_in_gap(receipt, descriptors[index:])
                return
            receipt["gaps"].append({"filename": name, "reason": "download action unavailable"})
            continue
        try:
            with tempfile.TemporaryDirectory(prefix="bonfire-supporting-") as staging:
                path = Path(staging) / name
                page.wait_for_timeout(1000)
                if blocked:
                    return
                with page.expect_download(timeout=35_000) as pending:
                    action.click(timeout=8000)
                download = pending.value
                if download.suggested_filename != name:
                    # The suggested name may contain private or signed data.
                    receipt["gaps"].append({"filename": name, "reason": "download filename differs from listing"})
                    continue
                download.save_as(path)
                if listing["portal_url"] == _TAF_GUIDE and name == _TAF_NOTICE:
                    with path.open("rb") as source:
                        digest = hashlib.file_digest(source, "sha256").hexdigest()
                    if _guide_file_conflict(conn, digest):
                        receipt["gaps"].append({"filename": name,
                                                "reason": "25Pr02 notice duplicates a different document"})
                        continue
                label = f"{name} {description}".casefold()
                kind = ("award_notice" if re.search(r"award (notice|notification)|notice of award", label)
                        else "addendum" if "addendum" in label
                        else "solicitation" if file_type.casefold() == "documentation"
                        else "supporting")
                archived = archive_document(conn, data_dir, listing["portal_url"],
                                            listing["portal_url"], kind, path)
                receipt["documents"].append(dict(archived, description=description, created=created, current=True))
        except Exception as error:
            # Browser exceptions can include signed attachment URLs.
            receipt["gaps"].append({"filename": name, "reason": f"download failed ({type(error).__name__})"})


def _listing_identity(listing):
    fields = ("native_ref", "title", "buyer_label", "posted_date", "closing_date")
    return {key: listing[key] for key in fields}


def _portals(only):
    return {p["slug"]: p["portal_url"] for p in config.BONFIRE_PORTALS
            if p["enabled"] and p.get("permission") and (not only or p["slug"] == only)}


def _opportunities(conn, data_dir, only=None, opportunity=None):
    portals = _portals(only)
    rows = conn.execute("""SELECT p.*, b.slug FROM portal_listing p JOIN buyer b ON p.buyer_id=b.id
                           WHERE p.source='bonfire'
                           ORDER BY p.result_notice='public_award' DESC, p.status='Awarded' DESC, p.id DESC""").fetchall()
    for row in rows:
        slug, url = row["slug"], row["portal_url"]
        if slug not in portals or (opportunity and url != opportunity):
            continue
        expected = re.escape(portals[slug].rstrip("/")) + r"/opportunities/([1-9]\d*)"
        match = re.fullmatch(expected, url)
        if not match:
            raise ValueError("Stored Bonfire opportunity does not match its configured public portal")
        receipt = data_dir / "agencies" / "bonfire" / slug / "details" / (match[1] + ".json")
        yield row, receipt


def verify_details(conn, data_dir, *, only=None):
    """Audit enabled public listings without loading a browser or modifying the archive."""
    report = {"by_buyer": {}, "opportunities": []}
    data_dir = Path(data_dir)
    for row, path in _opportunities(conn, data_dir, only):
        item = dict(opportunity=row["portal_url"], buyer=row["slug"], result_notice=row["result_notice"],
                    listing_status=row["status"], state="missing", award_table_observed=None,
                    award_rows=None, documents=None, gaps=[])
        state, saved = _read_receipt(conn, data_dir, path, row)
        item["state"] = state
        if saved:
            for name in ("documents", "gaps", "captured_at"):
                item[name] = saved[name]
            item["award_table_observed"] = saved.get("award_table_observed")
            if "conflicting_award_rows" in saved:
                item["conflicting_award_rows"] = saved["conflicting_award_rows"]
            elif item["award_table_observed"]:
                item["award_rows"] = saved["award_rows"]
        report["opportunities"].append(item)
        counts = report["by_buyer"].setdefault(row["slug"], {})
        counts[item["state"]] = counts.get(item["state"], 0) + 1
    report["missing_buyers"] = sorted(_portals(only).keys() - report["by_buyer"].keys())
    return report


def _document_matches(conn, data_dir, row, doc):
    digest = doc["sha256"]
    expected = f"agencies/bonfire/documents/{digest}.bin"
    if (doc["opportunity"] != row["portal_url"] or not _safe_filename(doc["filename"])
            or not re.fullmatch("[0-9a-f]{64}", digest)
            or doc["archive_path"] != expected or not isinstance(doc["created"], str)
            or not isinstance(doc["description"], str)):
        return False
    path = data_dir / expected
    if path.is_symlink() or not path.is_file() or path.stat().st_size != doc["size_bytes"]:
        return False
    if doc["filename"].lower().endswith(".pdf"):
        validate_document_pdf(path)
    with path.open("rb") as held:
        if hashlib.file_digest(held, "sha256").hexdigest() != digest:
            return False
    return conn.execute("""SELECT 1 FROM bonfire_document
                           WHERE buyer_id=? AND portal_url=? AND source_url=? AND filename=? AND kind=?
                             AND sha256=? AND size_bytes=? AND archive_path=?""",
                        (row["buyer_id"], row["portal_url"], row["portal_url"], doc["filename"],
                         doc["kind"], digest, doc["size_bytes"], expected)).fetchone() is not None


def _awards_match(conn, row, saved):
    observed = saved.get("award_table_observed")
    if ((saved["state"] == "complete" or "award_table_observed" in saved) and type(observed) is not bool
            or saved["award_rows"] and observed is not True):
        return False
    if not saved["award_rows"] and saved["state"] != "complete":
        return True  # An access failure says nothing about earlier awards.
    if not saved["award_rows"]:
        if row["status"] == "Awarded" or row["result_notice"] == "public_award":
            return False
        if row["result_notice"] != "no_public_award" and saved.get("award_table_observed") is not True:
            return False
    expected = {(name, amount, _award_date(date)) for name, date, amount in saved["award_rows"]}
    held = _held_awards(conn, row)
    return len(expected) == len(held) == len(saved["award_rows"]) and expected == set(held)


def _read_receipt(conn, data_dir, path, row):
    if not path.exists():
        return "missing", {}
    try:
        data = path.read_bytes()
        history = path.with_suffix("") / (hashlib.sha256(data).hexdigest() + ".json")
        saved = json.loads(data)
        if (not isinstance(saved, dict) or saved.get("buyer") != row["slug"]
                or saved.get("opportunity") != row["portal_url"] or history.read_bytes() != data
                or saved.get("state") not in ("complete", "partial", "blocked")
                or not isinstance(saved.get("captured_at"), str)
                or any(not isinstance(saved.get(k), list) for k in ("award_rows", "documents", "gaps"))
                or (saved["state"] == "complete") == bool(saved["gaps"])):
            return "invalid", {}
    except (OSError, ValueError):
        return "invalid", {}
    # Older blocked receipts still record an access failure. An old success
    # without a listing identity cannot verify the current opportunity.
    identity = _listing_identity(row)
    if ("listing" in saved or saved["state"] == "complete") and saved.get("listing") != identity:
        return "stale", {}
    if (saved.get("listing_status") != row["status"]
            or (saved["state"] == "complete" or "result_notice" in saved)
            and saved.get("result_notice") != row["result_notice"]):
        return "stale", {}
    try:
        if not _awards_match(conn, row, saved) or not all(
            _document_matches(conn, data_dir, row, doc) for doc in saved["documents"]
        ):
            return "invalid", {}
        if saved["state"] == "complete" and _guide_evidence_gap(conn, data_dir, saved):
            return "invalid", {}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return "invalid", {}
    return saved["state"], saved


def _visit(browser, state, conn, data_dir, listing, path, report, prior):
    """Finish one buyer's responses before writing its receipt or opening another page."""
    blocked = []

    def observe(response):
        # Signed links and cookies must never enter receipts or logs.
        if reason := _access_block(response):
            blocked.append(reason)
            defer_retry(path.parent.parent, response.headers.get("retry-after"), datetime.now(UTC))

    with browser.new_context(storage_state=state, accept_downloads=True) as context:
        context.on("response", observe)
        page = context.new_page()
        try:
            _read_opportunity(page, conn, data_dir, listing, report, prior, blocked)
        except PortalAccessBlocked as error:
            blocked.append(str(error))
        except Exception as error:
            report["gaps"].append({"reason": str(error) if type(error) is ValueError
                                   else f"opportunity failed ({type(error).__name__})"})
        if not blocked and not report.get("sign_in_required"):
            # Keep the listener active during the required pause. Late
            # subrequests still belong to this opportunity and its publisher.
            page.wait_for_timeout(1000)
    if blocked:
        report["gaps"].append({"reason": blocked[0]})
    return bool(blocked)


def capture_details(conn, data_dir, *, only=None, opportunity=None, limit=20,
                    storage_state=None, refresh=False, headed=False, log=print):
    """Run a bounded capture and preserve results and gaps for each attempted opportunity."""
    from playwright.sync_api import sync_playwright

    if limit < 1:
        raise ValueError("Bonfire opportunity limit must be positive")
    state = None
    if storage_state:
        path = Path(storage_state)
        if not path.is_file() or path.is_symlink() or path.stat().st_mode & 0o077:
            raise ValueError("Bonfire session file must be private (mode 0600)")
        try:
            state = json.loads(path.read_bytes())
            if not isinstance(state, dict) or not all(isinstance(state.get(k), list) for k in ("cookies", "origins")):
                raise ValueError
        except (OSError, ValueError):
            raise ValueError("Invalid Playwright session file") from None

    selected = []
    data_dir = Path(data_dir)
    for row, receipt in _opportunities(conn, data_dir, only, opportunity):
        status, prior = _read_receipt(conn, data_dir, receipt, row)
        if not refresh and not opportunity and status == "complete":
            continue
        selected.append((row, receipt, prior))
    # Visit unseen listings in publisher-priority order. Rotate retries by the
    # last visit so unavailable documents cannot monopolize a bounded run.
    selected.sort(key=lambda item: item[2].get("captured_at", ""))
    selected = selected[:limit]
    if opportunity and not selected:
        raise ValueError("Opportunity is absent from the enabled public Bonfire listings")
    if not selected:
        return []

    for root in {path.parent.parent for _, path, _ in selected}:
        try:
            check_retry_deadline(root, datetime.now(UTC))
        except RuntimeError as error:
            raise ValueError(str(error)) from None

    reports = []
    with sync_playwright() as playwright, playwright.chromium.launch(headless=not headed) as browser:
        for listing, path, prior in selected:
            report = dict(opportunity=listing["portal_url"], buyer=listing["slug"], documents=[], award_rows=[],
                          listing=_listing_identity(listing),
                          listing_status=listing["status"], result_notice=listing["result_notice"],
                          gaps=[], captured_at=datetime.now(UTC).isoformat())
            blocked = _visit(browser, state, conn, data_dir, listing, path, report, {} if refresh else prior)
            if not report["gaps"] and (reason := _guide_evidence_gap(conn, data_dir, report)):
                report["gaps"].append({"reason": reason})
            # Keep older revisions verifiable, but never let them satisfy a
            # failed refresh or displace the version just downloaded.
            current = {(d["filename"], d["created"], d["sha256"]) for d in report["documents"]}
            report["documents"].extend(dict(d, current=False) for d in prior.get("documents", [])
                                       if (d["filename"], d["created"], d["sha256"]) not in current)
            report["state"] = "blocked" if blocked else "partial" if report["gaps"] else "complete"
            path.parent.mkdir(parents=True, exist_ok=True)
            history = path.with_suffix("")
            history.mkdir(exist_ok=True)
            encoded = (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode()
            digest = hashlib.sha256(encoded).hexdigest()
            (history / (digest + ".json")).write_bytes(encoded)
            temporary = path.with_suffix(".tmp")
            temporary.write_bytes(encoded)
            os.replace(temporary, path)
            reports.append(report)
            log(f"{listing['portal_url']} {report['state']} "
                f"({len(report['award_rows'])} awards, {len(report['documents'])} files)")
            if blocked or report.get("sign_in_required"):
                break
    return reports

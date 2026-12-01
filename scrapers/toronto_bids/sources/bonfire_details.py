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
from toronto_bids.models import AgencyAward
from toronto_bids.sources.bonfire import archive_document
from toronto_bids.store import db

_DOCUMENT_COLUMNS = ("file", "type", "description", "date created", "actions")
_AWARD_COLUMNS = ("vendor", "date awarded", "value")
_EMPTY_TABLE = {"no data available in table", "no matching records found", "no records to display"}
_DOWNLOAD = (
    "a[download], a[title*='download' i], button[title*='download' i], "
    "a[aria-label*='download' i], button[aria-label*='download' i]"
)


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
    for row in table.locator("tbody tr").all():
        cells = [_normalize(c) for c in row.locator("td").all_inner_texts()]
        if len(cells) == 1 and cells[0].casefold() in _EMPTY_TABLE:
            continue
        if len(cells) < len(columns):
            raise ValueError(f"Unrecognized Bonfire {columns[0]} table row")
        yield row, tuple(cells[:len(columns)])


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


def _open_page(page, listing):
    response = page.goto(listing["portal_url"], wait_until="domcontentloaded", timeout=30_000)
    if response is None:
        raise ValueError("Bonfire returned no navigation response")
    status = response.status
    if response.headers.get("cf-mitigated") == "challenge":
        raise PortalAccessBlocked(f"Cloudflare challenge (HTTP {status})")
    if status in (401, 403, 429):
        raise PortalAccessBlocked(f"Bonfire access blocked (HTTP {status})")
    if status >= 400:
        raise ValueError(f"Bonfire returned HTTP {status}")
    wanted, actual = map(urlsplit, (listing["portal_url"], page.url))
    if (wanted.netloc, wanted.path) != (actual.netloc, actual.path) or actual.scheme != "https":
        raise PortalAccessBlocked("Bonfire redirected away from the opportunity")
    page.get_by_text("Project Details", exact=True).first.wait_for(timeout=15_000)
    identity = listing["native_ref"] or listing["title"]
    if not identity or not page.get_by_text(identity, exact=True).count():
        raise ValueError("Rendered Bonfire opportunity identity disagrees with the archived listing")


def _store_awards(conn, listing, observations):
    url = listing["portal_url"]
    rows = [
        AgencyAward(buyer_id=listing["buyer_id"], native_ref=url, supplier_name_raw=vendor,
                    award_amount=value, award_date=_award_date(date), report_url=url, source="bonfire")
        for vendor, date, value in observations
    ]
    if len(rows) != len({(r.supplier_name_raw, r.award_amount) for r in rows}):
        raise ValueError("Bonfire published ambiguous repeated award rows")
    if not rows:
        return
    scope = "buyer_id=? AND native_ref=? AND source='bonfire'"
    identity = (listing["buyer_id"], url)
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        prior = {tuple(r) for r in conn.execute(f"""SELECT supplier_name_raw,award_amount,award_date
                                                     FROM agency_award WHERE {scope}""", identity)}
        incoming = {(r.supplier_name_raw, r.award_amount, r.award_date) for r in rows}
        for supplier, amount, date in prior:
            if not any(v == supplier and (amount is None or a == amount) and (date is None or d == date)
                       for v, a, d in incoming):
                raise ValueError("Bonfire award table omits or changes previously recorded evidence")
        db.rebuild_rows(conn, rows, scope=scope, params=identity)
        conn.execute(f"UPDATE agency_award SET procurement_id=? WHERE {scope}",
                     (listing["procurement_id"], *identity))


def _retained(data_dir, prior, description, created, filename):
    if not created:
        return None
    for held in prior.get("documents", []):
        if (held["filename"], held["description"], held["created"]) != (filename, description, created):
            continue
        path = data_dir / held["archive_path"]
        if path.is_file():
            with path.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() == held["sha256"]:
                    return held
    return None


def _read_opportunity(page, conn, data_dir, listing, receipt, prior):
    _open_page(page, listing)
    awards = [(vendor, _nullable(date), _nullable(value))
              for _, (vendor, date, value) in _rows(_table(page, _AWARD_COLUMNS), _AWARD_COLUMNS)]
    if any(not _nullable(vendor) for vendor, _, _ in awards):
        raise ValueError("A Bonfire award row is missing its supplier")
    receipt["award_rows"] = awards
    if listing["status"] == "Awarded" and not awards:
        receipt["gaps"].append({"reason": "public award table has no visible rows"})
    _store_awards(conn, listing, awards)

    files = _table(page, _DOCUMENT_COLUMNS)
    if files is None:
        receipt["gaps"].append({"reason": "supporting documentation table did not render"})
        return

    descriptors = list(_rows(files, _DOCUMENT_COLUMNS))
    keys = {(name, description, created) for _, (name, _, description, created, _) in descriptors}
    if len(keys) != len(descriptors):
        raise ValueError("Bonfire published indistinguishable document rows")
    for row, (name, file_type, description, created, _) in descriptors:
        if not name or name in (".", "..") or any(c in name for c in ("/", "\\", "\x00")):
            raise ValueError("Bonfire supporting document has an invalid filename")
        held = _retained(data_dir, prior, description, created, name)
        if held:
            receipt["documents"].append(held)
            continue
        actions = row.locator(_DOWNLOAD).filter(visible=True)
        if actions.count() == 0:
            actions = row.get_by_role("link", name="Download", exact=True).or_(
                row.get_by_role("button", name="Download", exact=True)).filter(visible=True)
        if actions.count() != 1 or not actions.first.is_enabled():
            signed_out = page.get_by_text(re.compile(r"log in or register", re.I)).count()
            reason = "sign-in required for supporting files" if signed_out else "download action unavailable"
            receipt["gaps"].append({"filename": name, "reason": reason})
            continue
        try:
            with tempfile.TemporaryDirectory(prefix="bonfire-supporting-") as staging:
                path = Path(staging) / name
                with page.expect_download(timeout=35_000) as pending:
                    actions.first.click(timeout=8000)
                pending.value.save_as(path)
                label = f"{name} {description}".casefold()
                kind = ("award_notice" if re.search(r"award (notice|notification)|notice of award", label)
                        else "addendum" if "addendum" in label
                        else "solicitation" if file_type.casefold() == "documentation"
                        else "supporting")
                archived = archive_document(conn, data_dir, listing["portal_url"],
                                            listing["portal_url"], kind, path)
                receipt["documents"].append(dict(archived, description=description, created=created))
        except Exception as error:
            # Browser exceptions can include signed attachment URLs.
            receipt["gaps"].append({"filename": name, "reason": f"download failed ({type(error).__name__})"})


def _read_receipt(path):
    return json.loads(path.read_text()) if path.is_file() else {}


def capture_details(conn, data_dir, *, only=None, opportunity=None, limit=20,
                    storage_state=None, refresh=False, headed=False, log=print):
    """Run a bounded capture and preserve results and gaps for each attempted opportunity."""
    from playwright.sync_api import sync_playwright

    if limit < 1:
        raise ValueError("Bonfire opportunity limit must be positive")
    portals = {p["slug"]: p["portal_url"] for p in config.BONFIRE_PORTALS if p["enabled"]}
    if storage_state:
        state = Path(storage_state)
        if not state.is_file() or state.stat().st_mode & 0o077:
            raise ValueError("Bonfire session file must exist and have mode 0600")
    else:
        state = None

    rows = conn.execute("""SELECT p.*, b.slug FROM portal_listing p JOIN buyer b ON p.buyer_id=b.id
                           WHERE p.source='bonfire' AND p.procurement_id IS NOT NULL
                           ORDER BY p.status='Awarded' DESC, p.id DESC""").fetchall()
    selected = []
    data_dir = Path(data_dir)
    for row in rows:
        slug, url = row["slug"], row["portal_url"]
        if slug not in portals or (only and slug != only) or (opportunity and url != opportunity):
            continue
        expected = re.escape(portals[slug].rstrip("/")) + r"/opportunities/([1-9]\d*)"
        match = re.fullmatch(expected, url)
        if not match:
            raise ValueError("Stored Bonfire opportunity does not match its configured public portal")
        receipt = data_dir / "agencies" / "bonfire" / slug / "details" / (match[1] + ".json")
        prior = _read_receipt(receipt)
        if not refresh and not opportunity and prior.get("state") == "complete" and prior.get("listing_status") == row["status"]:
            if all(_retained(data_dir, prior, d["description"], d["created"], d["filename"])
                   for d in prior.get("documents", [])):
                continue
        selected.append((row, receipt, prior))
        if len(selected) >= limit:
            break
    if opportunity and not selected:
        raise ValueError("Opportunity is absent or lacks a resolved enabled Bonfire listing")
    if not selected:
        return []

    reports = []
    with sync_playwright() as playwright, playwright.chromium.launch(headless=not headed) as browser:
        context = browser.new_context(storage_state=str(state) if state else None, accept_downloads=True)
        page = context.new_page()
        for index, (listing, path, prior) in enumerate(selected):
            if index:
                page.wait_for_timeout(1000)
            report = dict(opportunity=listing["portal_url"], buyer=listing["slug"], documents=[], award_rows=[],
                          listing_status=listing["status"], gaps=[], captured_at=datetime.now(UTC).isoformat())
            blocked = False
            try:
                _read_opportunity(page, conn, data_dir, listing, report, prior)
            except PortalAccessBlocked as error:
                report["gaps"].append({"reason": str(error)})
                blocked = True
            except Exception as error:
                report["gaps"].append({"reason": str(error) if type(error) is ValueError
                                       else f"opportunity failed ({type(error).__name__})"})
            # Retain successful files across partial rechecks and network failures.
            current = {(d["filename"], d["created"], d["sha256"]) for d in report["documents"]}
            report["documents"].extend(d for d in prior.get("documents", [])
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
            if blocked:
                break
    return reports

"""Download, index, and store TRCA eSCRIBE board/executive PDF reports."""

import base64
from collections import Counter
from datetime import datetime
import hashlib
import json
from contextlib import ExitStack, contextmanager
import pathlib
import re
import subprocess
import tempfile
import time
from urllib.parse import parse_qs, urlsplit
from html import unescape

import httpx
from lxml import etree, html

from toronto_bids import config
from toronto_bids.models import BackgroundPdf
from toronto_bids.store import db

# Match <a href=...> only; eSCRIBE also serves stylesheets/logos via FileStream.ashx (<link>/<img>).
_ANCHOR_FILESTREAM = re.compile(
    r"""<a\b[^>]*?href=["']([^"']*[Ff]ile[Ss]tream\.ashx\?DocumentId=\d+[^"']*)""",
    re.IGNORECASE,
)
_ANY_FILESTREAM = re.compile(
    r"""(?:href|src)=["']([^"']*[Ff]ile[Ss]tream\.ashx\?DocumentId=\d+[^"']*)"""
)
_MEETING = re.compile(
    r"""<a\b[^>]*?href=["']([^"']*Meeting\.aspx\?[^"']+)""", re.IGNORECASE
)


def _absolute(url: str) -> str:
    if url.startswith("http"):
        return url
    return config.TRCA_ESCRIBE_BASE.rstrip("/") + "/" + url.lstrip("/")


def _absolute_unique(matches) -> list[str]:
    seen, out = set(), []
    for m in matches:
        # Decode HTML entities (some hrefs encode ':' as '&#58;' as well as '&amp;').
        u = _absolute(unescape(m))
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def escribe_document_urls(html: str) -> list[str]:
    """Return unique absolute FileStream and Meeting URLs linked from <a> tags."""
    return _absolute_unique(_ANCHOR_FILESTREAM.findall(html) + _MEETING.findall(html))


def escribe_asset_urls(html: str) -> list[str]:
    """Return FileStream URLs loaded as non-anchor assets (stylesheets/logos) so they can be unqueued."""
    linked = set(_absolute_unique(_ANCHOR_FILESTREAM.findall(html)))
    return [
        u for u in _absolute_unique(_ANY_FILESTREAM.findall(html)) if u not in linked
    ]


def meeting_start(meeting):
    if not isinstance(meeting.get("MeetingName"), str) or not meeting["MeetingName"].strip():
        raise ValueError("Missing eSCRIBE meeting name")
    if not isinstance(meeting.get("StartDate"), str):
        raise ValueError("Missing eSCRIBE meeting date")
    return datetime.strptime(meeting["StartDate"], "%Y/%m/%d %H:%M:%S")


def calendar_entries(calendar, *, year=None):
    """Reject changed endpoint responses before they replace a saved calendar."""
    if not isinstance(calendar, dict) or not isinstance(calendar.get("d"), list):
        raise ValueError("Expected an eSCRIBE meeting list")
    seen = set()
    for meeting in calendar["d"]:
        if not isinstance(meeting, dict):
            raise ValueError("Invalid eSCRIBE meeting")
        links = meeting.get("MeetingDocumentLink")
        if links is not None and (not isinstance(links, list) or not all(isinstance(v, dict) for v in links)):
            raise ValueError("Invalid eSCRIBE meeting links")
        for link in links or []:
            if not all(isinstance(link.get(k), str) and link[k] for k in ("Type", "Format")):
                raise ValueError("Missing eSCRIBE document type or format")
            if link["Format"] in (".pdf", "HTML") and not isinstance(link.get("Url"), str):
                raise ValueError("Invalid eSCRIBE document link")
        mid = meeting.get("ID")
        if not isinstance(mid, str) or not re.fullmatch(r"[A-Za-z0-9-]+", mid) or mid in seen:
            raise ValueError("Duplicate or invalid eSCRIBE meeting ID")
        seen.add(mid)
        start = meeting_start(meeting)
        if year is None:
            year = start.year
        if start.year != year:
            raise ValueError("Meeting date is outside the requested calendar year")
    return calendar["d"]


def calendar_pdfs(meeting):
    """Keep short minutes when available and identify all related PDFs."""
    links = [link for link in meeting.get("MeetingDocumentLink") or [] if link["Format"] == ".pdf"]
    short = [link for link in links if link["Type"] == "PostMinutes"]
    packets = [link for link in links if link["Type"] == "MinutesWithAttachments"]
    extras = [link for link in links if link["Type"] == "AdditionalDocuments"]
    return short, packets, extras


def check_calendar_coverage(earlier, current):
    def documents(meeting):
        return {(link["Type"], _trca_document_id(_absolute(link["Url"])))
                for group in calendar_pdfs(meeting) for link in group}

    indexed = {m["ID"]: m for m in current}
    for meeting in earlier:
        mid = meeting["ID"]
        if mid not in indexed:
            raise ValueError(f"Previously listed meeting missing: {mid}")
        lost = documents(meeting) - documents(indexed[mid])
        if lost:
            raise ValueError(f"Previously listed PDFs missing at meeting {mid}: {sorted(lost)}")


def _save_calendar(year, calendar):
    folder = config.TRCA_REPORTS_DIR / "calendars"
    current = folder / f"{year}.json"
    # Keep the decoded public response. Do not replace earlier versions when
    # the publisher posts minutes, moves attachments or retires a calendar.
    data = (json.dumps(calendar, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    history = folder / str(year) / (hashlib.sha256(data).hexdigest() + ".json")
    history.parent.mkdir(parents=True, exist_ok=True)
    for target in (history, current):
        if target.exists():
            old = target.read_bytes()
            if old == data:
                continue
            if target == history:
                raise ValueError("Saved calendar hash mismatch")
            check_calendar_coverage(calendar_entries(json.loads(old), year=year), calendar["d"])
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
            tmp.write(data)
        pathlib.Path(tmp.name).replace(target)


def meeting_detail_urls(calendar_json: dict) -> list[str]:
    """Return agenda'd meeting detail URLs from a GetCalendarMeetings JSON response."""
    urls = []
    for meeting in calendar_json.get("d", []):
        mid = meeting.get("ID")
        if mid and meeting.get("HasAgenda"):
            urls.append(
                f"{config.TRCA_ESCRIBE_BASE}Meeting.aspx?Id={mid}"
                f"&Agenda=Agenda&lang=English"
            )
    return urls


def _download_failure(prefix, message, log, failures):
    log(f"  {prefix} {message}")
    if failures is not None:
        failures.append((f"download:{prefix}", message))


def _attachment_slots(markup):
    """Identify a PDF within its meeting item, ignoring duplicate mobile links."""
    return dict(attachment_links(html.fromstring(markup))) if markup.strip() else {}


def attachment_links(tree):
    """Yield each linked PDF and position before grouping by document or meeting item."""
    for link in tree.xpath("//a[@href]"):
        href = link.get("href")
        title = " ".join(link.text_content().split())
        if "filestream.ashx?" not in href.lower() or not title.lower().endswith(".pdf"):
            continue
        doc_id = _trca_document_id(_absolute(href))
        parent = link.getparent()
        item = re.search(r"\bAgendaItemAttachment(\d+)\b", parent.get("class", ""))
        sequence = parent.findtext('span[@class="Sequence"]')
        # Identical filenames in different agenda items can be different files.
        yield doc_id, (item[1], sequence, title) if item and sequence else None


def _late_attachments(http, url, minutes_id, agenda):
    """Check the posted minutes for presentations added after the agenda was published."""
    # Cache the public HTML by the published minutes PDF ID. A new version
    # automatically invalidates that meeting's cache without polling old pages.
    folder = config.TRCA_REPORTS_DIR / "post_minutes"
    cache = folder / f"{minutes_id}.html"
    cached = cache.is_file()
    page = cache.read_text(encoding="utf-8") if cached else http.get_text(url)
    posted = _attachment_slots(page)
    if not posted and "AgendaItem" not in page:
        raise ValueError("Not a public eSCRIBE minutes page")
    if not cached:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, mode="w", encoding="utf-8", delete=False) as tmp:
            tmp.write(page)
        pathlib.Path(tmp.name).replace(cache)
    original = _attachment_slots(agenda)
    before, after = Counter(original.values()), Counter(posted.values())
    # eSCRIBE gives the same report a second document ID in the minutes.
    # Only suppress a one-to-one match on item, position and printed filename.
    return {
        doc_id for doc_id, slot in posted.items() if doc_id not in original
        and (not slot or before[slot] != 1 or after[slot] != 1)
    }


def download_reports(conn, http, log=lambda _m: None, *, failures=None) -> int:
    """Index eSCRIBE meeting PDFs by year and download queued (sha256 IS NULL) reports. Resumable.

    Calendar/meeting HTTP errors are logged to failures without aborting the run.
    """
    config.TRCA_REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    assets: set[str] = set()
    minutes: set[int] = set()
    attachments: set[int] = set()
    # Calendar and agenda links spell FileStream.ashx differently. Preserve the
    # original URL and kind when a subsequent agenda links earlier minutes.
    known = {
        url.casefold(): url for (url,) in conn.execute(
            "SELECT url FROM background_pdf WHERE url LIKE '%escribemeetings%'"
        )
    }

    def queue(url, kind):
        original = known.setdefault(url.casefold(), url)
        db.upsert_row(conn, BackgroundPdf(url=original, kind=kind), overwrite=False)

    for year in config.TRCA_ESCRIBE_YEARS:
        try:
            calendar = http.post_json(
                config.TRCA_CALENDAR_URL,
                json={
                    "calendarStartDate": f"{year}-01-01",
                    "calendarEndDate": f"{year}-12-31",
                },
            )
            entries = calendar_entries(calendar, year=year)
        except (httpx.HTTPError, ValueError) as exc:
            _download_failure("trca", f"{year}: calendar fetch failed: {exc}", log, failures)
            continue
        # The final meeting need not have a later agenda to carry its minutes.
        # Archive the signed decisions separately from reports sent for extraction.
        pages = {}
        valid = True
        for meeting in entries:
            links = meeting.get("MeetingDocumentLink") or []
            minutes_id = None
            standalone, packets, extras = calendar_pdfs(meeting)
            for link in standalone + packets + extras:
                try:
                    doc_id = _trca_document_id(_absolute(link["Url"]))
                except ValueError as exc:
                    valid = False
                    _download_failure("trca", f"{year}: invalid minutes link: {exc}", log, failures)
                    continue
                if link in (standalone or packets):
                    minutes.add(doc_id)
                    minutes_id = doc_id
            if not minutes_id or packets:
                continue
            mid = meeting.get("ID") or ""
            if not re.fullmatch(r"[A-Za-z0-9-]+", mid):
                continue
            url = _absolute(f"Meeting.aspx?Id={mid}&Agenda=PostMinutes&lang=English")
            if any(link.get("Type") == "PostMinutes" and link.get("Format") == "HTML"
                   and _absolute(link.get("Url") or "") == url for link in links):
                pages[url.replace("Agenda=PostMinutes", "Agenda=Agenda")] = (url, minutes_id)
        if valid:
            try:
                _save_calendar(year, calendar)
            except (OSError, ValueError) as exc:
                _download_failure("trca", f"{year}: calendar archive failed: {exc}", log, failures)
        detail_urls = meeting_detail_urls(calendar)
        log(f"  trca {year}: {len(detail_urls)} meetings")
        for murl in dict.fromkeys([*detail_urls, *pages]):
            try:
                mhtml = http.get_text(murl) if murl in detail_urls else ""
            except httpx.HTTPError as exc:
                _download_failure("trca", f"skip meeting {murl}: {exc}", log, failures)
                continue
            for durl in escribe_document_urls(mhtml):
                if "ashx" in durl.lower():
                    queue(durl, "agency_board")
            assets.update(escribe_asset_urls(mhtml))
            if murl in pages:
                url, minutes_id = pages[murl]
                try:
                    attachments.update(_late_attachments(http, url, minutes_id, mhtml))
                except (httpx.HTTPError, OSError, ValueError, etree.ParserError) as exc:
                    _download_failure("trca", f"skip minutes attachments {url}: {exc}", log, failures)
        conn.commit()
    # A later year's agenda may link the same minutes. Preserve agenda coverage
    # on a fresh archive and only add otherwise missing calendar documents.
    for doc_id in sorted(minutes):
        queue(_absolute(f"FileStream.ashx?DocumentId={doc_id}"), "trca_minutes")
    for doc_id in sorted(attachments - minutes):
        queue(_absolute(f"FileStream.ashx?DocumentId={doc_id}"), "trca_minutes_attachment")
    conn.commit()
    _prune_page_assets(conn, assets, log)
    return _store_pending_pdfs(
        conn, http, config.TRCA_REPORTS_DIR, "%escribemeetings%", log, "trca",
        failures=failures,
    )


def _prune_page_assets(conn, assets: set[str], log) -> int:
    """Delete unheld (sha256 IS NULL) background_pdf rows confirmed as page assets on a loaded meeting page."""
    if not assets:
        return 0
    ids = [
        r["id"]
        for r in conn.execute(
            "SELECT id, url FROM background_pdf WHERE kind='agency_board' "
            "AND url LIKE '%escribemeetings%' AND sha256 IS NULL"
        ).fetchall()
        if r["url"] in assets
    ]
    if not ids:
        return 0
    conn.executemany("DELETE FROM background_pdf WHERE id=?", [(i,) for i in ids])
    conn.commit()
    log(f"  trca: unqueued {len(ids)} page asset(s) mis-indexed as documents (#175)")
    return len(ids)


class _DeferredDownloads(RuntimeError):
    """The source requested backoff; leave the rest queued for a later run."""


_PERMANENT_HTTP_STATUSES = db.PERMANENT_HTTP_STATUSES


class _PermanentHttpError(RuntimeError):
    """The server reported the document permanently absent (HTTP 404/410)."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


_TRCA_HOST = "pub-trca.escribemeetings.com"
_MAX_PDF_BYTES = 64 * 1024 * 1024


def _trca_document_id(url: str) -> int:
    parsed = urlsplit(url)
    ids = parse_qs(parsed.query).get("DocumentId", [])
    if (
        parsed.scheme != "https"
        or parsed.hostname != _TRCA_HOST
        or parsed.port not in (None, 443)
        or parsed.path.lower() != "/filestream.ashx"
        or len(ids) != 1
        or not re.fullmatch(r"[1-9][0-9]*", ids[0])
    ):
        raise ValueError("Not a public TRCA FileStream document URL")
    return int(ids[0])


def _browser_response(page, url):
    """Bound the download before passing the PDF to Python in small messages."""
    maximum = _browser_limit(_trca_document_id(url))
    response = page.evaluate_handle(
        """async ({url, maximum}) => {
            const controller = new AbortController();
            const timer = setTimeout(() => controller.abort(), 60000);
            try {
                const r = await fetch(url, {signal: controller.signal});
                const info = {status: r.status, url: r.url,
                              content_type: r.headers.get('content-type'),
                              retry_after: r.headers.get('retry-after'), size: 0};
                if (!r.ok || !r.body || info.retry_after) return {info};
                if (Number(r.headers.get('content-length')) > maximum)
                    throw new Error('Document exceeds byte limit');
                const chunks = [];
                const reader = r.body.getReader();
                while (true) {
                    const {done, value} = await reader.read();
                    if (done) break;
                    info.size += value.length;
                    if (info.size > maximum) throw new Error('Document exceeds byte limit');
                    chunks.push(value);
                }
                return {info, body: new Blob(chunks)};
            } finally {
                clearTimeout(timer);
                controller.abort();
            }
        }""",
        {"url": url, "maximum": maximum},
    )
    try:
        result = response.evaluate("r => r.info")
        size = result.pop("size")
        if not 0 <= size <= maximum:
            raise ValueError("Document exceeds byte limit")
        # Sending the entire 577-page packet as one base64 string can exceed
        # the browser protocol's message size and create several large copies.
        block = 3 * 1024 * 1024
        body = bytearray()
        for start in range(0, size, block):
            encoded = response.evaluate(
                """async (r, [start, end]) => {
                    const bytes = new Uint8Array(await r.body.slice(start, end).arrayBuffer());
                    let binary = '';
                    for (let i = 0; i < bytes.length; i += 32768)
                        binary += String.fromCharCode(...bytes.subarray(i, i + 32768));
                    return btoa(binary);
                }""", [start, start + block],
            )
            body.extend(base64.b64decode(encoded, validate=True))
        if len(body) != size:
            raise ValueError("Incomplete PDF from browser")
        result["body"] = bytes(body)
        return result
    finally:
        response.dispose()


@contextmanager
def _browser_fetch():
    """Anonymous headed browser fallback for eSCRIBE verification interstitials."""
    from playwright.sync_api import sync_playwright
    from pyvirtualdisplay import Display

    with Display(visible=False, size=(1440, 900)), sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False)
        try:
            page = browser.new_page()
            page.goto(
                f"https://{_TRCA_HOST}/MeetingsCalendarView.aspx",
                wait_until="domcontentloaded",
                timeout=45000,
            )
            previous = time.monotonic()

            def fetch(url):
                nonlocal previous
                _trca_document_id(url)
                time.sleep(max(0, 1.0 - (time.monotonic() - previous)))
                previous = time.monotonic()
                return _browser_response(page, url)

            yield fetch
        finally:
            browser.close()


def _validate_pdf_bytes(blob: bytes, directory: pathlib.Path, doc_id=None) -> None:
    if not isinstance(blob, bytes) or not blob.startswith(b"%PDF-"):
        raise ValueError("Response is not a valid PDF")
    if len(blob) > _MAX_PDF_BYTES:
        packet = reviewed_packets().get(doc_id)
        if not packet or len(blob) != packet["size"] or hashlib.sha256(blob).hexdigest() != packet["sha256"]:
            raise ValueError("Oversized PDF does not match the reviewed minutes packet")
    with tempfile.NamedTemporaryFile(dir=directory, suffix=".pdf", delete=False) as temp:
        path = pathlib.Path(temp.name)
        temp.write(blob)
    try:
        info = subprocess.run(["pdfinfo", str(path)], capture_output=True, timeout=120)
        pages = re.search(rb"^Pages:\s+(\d+)\s*$", info.stdout, re.M)
        if info.returncode or not pages or int(pages[1]) < 1:
            raise ValueError("PDF structure could not be validated with pdfinfo")
    finally:
        path.unlink(missing_ok=True)


def _fetch_report(http, url, prefix, stack, session, reports_dir, log):
    """Fetch a report over HTTP, falling back to an anonymous browser only on eSCRIBE verification interstitials."""
    try:
        blob = http.get_bytes(url)
    except httpx.HTTPStatusError as exc:
        if prefix == "trca" and (exc.response.status_code == 429
                or exc.response.headers.get("retry-after")):
            raise _DeferredDownloads(f"source requested backoff; remaining downloads deferred: {exc}") from exc
        if exc.response.status_code in _PERMANENT_HTTP_STATUSES:
            raise _PermanentHttpError(exc.response.status_code, str(exc)) from exc
        if prefix != "trca" or exc.response.status_code != 403:
            raise
        blob = exc.response.content
        if b"verifying your browser" not in blob.lower():
            raise
    if prefix != "trca" or b"verifying your browser" not in blob.lower():
        return blob
    expected_id = _trca_document_id(url)
    if session.get("unavailable"):
        raise RuntimeError("ordinary browser unavailable earlier in this pass; left queued")
    if "fetch" not in session:
        try:
            session["fetch"] = stack.enter_context(_browser_fetch())
        except Exception:
            session["unavailable"] = True
            raise
    log(f"  trca: eSCRIBE verification page; ordinary browser fallback for {url}")
    response = session["fetch"](url)
    if response["status"] == 429 or response.get("retry_after"):
        raise _DeferredDownloads("browser requested backoff; remaining downloads deferred")
    if response["status"] in _PERMANENT_HTTP_STATUSES:
        raise _PermanentHttpError(response["status"], f"browser HTTP {response['status']}")
    if response["status"] != 200:
        raise ValueError(f"browser HTTP {response['status']}")
    if _trca_document_id(response["url"]) != expected_id:
        raise ValueError("browser response changed the document identity")
    blob = response["body"]
    _validate_pdf_bytes(blob, reports_dir, expected_id)
    return blob


def _store_pending_pdfs(
    conn, http, reports_dir, url_like: str, log, prefix: str, *, failures=None
) -> int:
    """Download pending agency board PDFs and TRCA minutes.

    Records HTTP 404/410 on background_pdf.http_status and logs a warning so permanently missing
    PDFs do not fail nightly runs or get retried indefinitely. Other HTTP, transport, or non-PDF
    errors are logged to failures and left queued rather than aborting.
    """
    reports_dir.mkdir(parents=True, exist_ok=True)
    n = 0
    session = {}
    with ExitStack() as stack:
        for row in conn.execute(
            "SELECT id, url FROM background_pdf WHERE kind IN ('agency_board', ?, ?) "
            "AND url LIKE ? AND sha256 IS NULL "
            "AND (http_status IS NULL OR http_status NOT IN (404, 410)) "
            "ORDER BY id",
            ("trca_minutes" if prefix == "trca" else None,
             "trca_minutes_attachment" if prefix == "trca" else None, url_like),
        ).fetchall():
            try:
                blob = _fetch_report(http, row["url"], prefix, stack, session, reports_dir, log)
            except _DeferredDownloads as exc:
                _download_failure(prefix, f"{row['url']}: {exc}; left queued", log, failures)
                break
            except _PermanentHttpError as exc:
                conn.execute(
                    "UPDATE background_pdf SET http_status=?, last_seen=datetime('now') WHERE id=?",
                    (exc.status, row["id"]),
                )
                conn.commit()
                log(
                    f"  {prefix} warning: permanent HTTP {exc.status} for {row['url']}; "
                    f"marked unavailable"
                )
                continue
            except Exception as exc:  # noqa: BLE001
                _download_failure(
                    prefix, f"skip {row['url']}: {exc}; left queued (cause unverified)",
                    log, failures,
                )
                continue
            if not blob.startswith(b"%PDF"):
                # Leave non-PDF responses queued (may be transient interstitials) and record the failure.
                _download_failure(
                    prefix, f"not a PDF ({blob[:4]!r}, {len(blob)} bytes), left queued: {row['url']}",
                    log, failures,
                )
                continue
            sha = hashlib.sha256(blob).hexdigest()
            path = reports_dir / f"{sha}.pdf"
            path.write_bytes(blob)
            conn.execute(
                "UPDATE background_pdf SET sha256=?, local_path=?, text=?, http_status=NULL "
                "WHERE id=?",
                (sha, str(path), _pdftotext(path), row["id"]),
            )
            conn.commit()
            n += 1
            log(f"  {prefix} report {n}: {row['url']}")
    return n


def _pdftotext(path: pathlib.Path) -> str | None:
    try:
        out = subprocess.run(
            ["pdftotext", "-layout", str(path), "-"], capture_output=True, timeout=120
        )
        return out.stdout.decode("utf-8", errors="replace") or None
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None


def reviewed_packets():
    """Minutes published only in a combined packet, missing from the December 18 release."""
    import tomllib
    from importlib import resources

    source = resources.files("toronto_bids.data").joinpath("trca_packets.toml")
    return {p["id"]: p for p in tomllib.loads(source.read_text(encoding="utf-8"))["packet"]}


def _browser_limit(doc_id):
    # The September 2020 Board packet is larger than the normal limit.
    return max(_MAX_PDF_BYTES, reviewed_packets().get(doc_id, {}).get("size", 0))


def import_packets(conn, data_dir):
    """Restore verified calendar packets on an offline copy before replaying the reports."""
    from toronto_bids.sources.reviewed import verify_pdf

    folder = data_dir / "agencies" / "trca"
    additions = []
    for number, packet in reviewed_packets().items():
        url = _absolute(f"FileStream.ashx?DocumentId={number}")
        digest = packet["sha256"]
        matches = conn.execute(
            "SELECT * FROM background_pdf WHERE url=? COLLATE NOCASE", (url,)
        ).fetchall()
        if matches:
            row = matches[0]
            if (len(matches) != 1 or row["http_status"] is not None
                    or row["kind"] not in ("agency_board", "trca_minutes")):
                raise ValueError(f"Conflicting TRCA packet at {url}")
            if row["sha256"] == digest:
                continue
            if (row["url"] != url or row["kind"] != "trca_minutes" or
                    any(row[k] is not None for k in ("sha256", "text", "reference", "document_number", "local_path"))):
                raise ValueError(f"Changed TRCA packet at {url}")
        path = folder / (digest + ".pdf")
        verify_pdf(path, digest)
        text = _pdftotext(path)
        if not text or not text.strip() or text.count("\f") != packet["pages"]:
            raise ValueError(f"Incomplete text for TRCA packet {number}")
        additions.append(BackgroundPdf(url, kind="trca_minutes", sha256=digest, local_path=str(path), text=text))
    for pdf in additions:
        db.upsert_row(conn, pdf, overwrite=False)
    return {"background_pdf": len(additions)}


def reviewed_attachments():
    """Public eSCRIBE attachments previously captured with the minutes of their meeting."""
    import tomllib
    from importlib import resources

    source = resources.files("toronto_bids.data").joinpath("trca_attachments.toml")
    return tomllib.loads(source.read_text(encoding="utf-8"))["meeting"]


def import_attachments(conn, data_dir):
    """Fill empty download rows from verified local copies, leaving sync history untouched."""
    from toronto_bids.sources.reviewed import verify_pdf

    folder = data_dir / "agencies" / "trca"
    prefix = _absolute("FileStream.ashx?DocumentId=")
    pending = {
        row["url"]: row for row in conn.execute("""
            SELECT id, url, local_path, text, reference, document_number FROM background_pdf
            WHERE kind='trca_minutes_attachment' AND sha256 IS NULL AND http_status IS NULL
        """)
    }
    additions = []
    for meeting in reviewed_attachments():
        minutes = meeting["minutes"]
        slots = None
        for item in meeting["attachment"]:
            doc_id = item["id"]
            row = pending.get(prefix + str(doc_id))
            if row is None:
                continue
            if any(row[k] is not None for k in ("local_path", "text", "reference", "document_number")):
                raise ValueError(f"Conflicting TRCA attachment at {row['url']}")
            if slots is None:
                if not conn.execute("""
                    SELECT 1 FROM background_pdf WHERE url=? AND sha256=? AND http_status IS NULL
                    AND kind IN ('agency_board','trca_minutes')
                """, (prefix + str(minutes), meeting["sha256"])).fetchone():
                    raise ValueError(f"Missing or changed TRCA minutes {minutes}")
                page = folder / "post_minutes" / f"{minutes}.html"
                slots = _attachment_slots(page.read_text(encoding="utf-8"))
            if slots.get(doc_id) != tuple(item["slot"]):
                raise ValueError(f"TRCA attachment {doc_id} no longer matches minutes {minutes}")
            path = folder / (item["sha256"] + ".pdf")
            verify_pdf(path, item["sha256"])
            text = _pdftotext(path)
            if not text or not text.strip():
                raise ValueError(f"Missing text for TRCA attachment {doc_id}")
            additions.append((item["sha256"], str(path), text, row["id"]))
    # Validate the whole set before changing any record. The caller owns the transaction.
    conn.executemany("UPDATE background_pdf SET sha256=?, local_path=?, text=? WHERE id=?", additions)
    return {"background_pdf": len(additions)}


def store_trca_reports(conn, log=lambda _m: None, failures=None) -> dict:
    """Extract and backfill agency_* rows from cached LLM extractions."""
    from toronto_bids.extraction import extract_and_backfill

    result = extract_and_backfill(conn, "trca", log=log, failures=failures)
    return {
        "solicitations": result["solicitations_written"],
        "awards": result["awards_written"],
        "bids": result["bids_written"],
    }

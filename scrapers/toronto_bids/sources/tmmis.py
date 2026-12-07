"""Shared TMMIS committee agenda scraping and legdocs PDF link extraction.

Used by TMMIS-hosted agency boards (Toronto Zoo ZB, Exhibition Place EP,
Toronto Parking Authority PA, and 2025+ TTC Board). Fetching requires headed
Chromium because Akamai blocks plain HTTP and headless browsers.
"""

from contextlib import contextmanager
from datetime import date
import json
import pathlib
import re

from lxml import etree
from lxml import html as _html
from lxml.html import HtmlComment

from toronto_bids.sources.council import pdf_kind

AGENDA_URL = "https://secure.toronto.ca/council/report.do"

_ITEM_HEADING = re.compile(
    r"^\s*(?P<ref>[A-Z]{2,4}\d+\.\d+)\s*-\s*(?P<title>.+?)\s*$", re.DOTALL
)
_WS = re.compile(r"\s+")

# TMMIS returns HTTP 200 with an error page for nonexistent meeting references.
_MISSING_MARKERS = (
    "this meeting is not available",
    "the published report was not found",
)


def _clean(text: str | None) -> str:
    return _WS.sub(" ", text or "").strip()


def agenda_is_missing(html: str) -> bool:
    """Return True when TMMIS served a missing-meeting error page."""
    text = (html or "").lower()
    return any(marker in text for marker in _MISSING_MARKERS)


@contextmanager
def agenda_fetcher(virtual_display: bool = False):
    """Yield fetch(meeting) -> html using one shared headed Chromium instance."""
    from playwright.sync_api import sync_playwright

    display = None
    if virtual_display:
        from pyvirtualdisplay import Display

        display = Display(visible=False, size=(1440, 900))
        display.start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                headless=False, args=["--disable-blink-features=AutomationControlled"]
            )
            try:
                page = browser.new_context().new_page()

                def fetch(meeting: str) -> str:
                    page.goto(
                        f"{AGENDA_URL}?meeting={meeting}&type=agenda",
                        wait_until="domcontentloaded",
                        timeout=45000,
                    )
                    page.wait_for_timeout(700)
                    return page.content()

                yield fetch
            finally:
                browser.close()
    finally:
        if display is not None:
            display.stop()


def agenda_date(html: str) -> str | None:
    """Extract the agenda's meeting date as YYYY-MM-DD, or None."""
    plain = _clean(_html.fromstring(html).text_content()) if "<" in html else html
    m = re.search(
        r"Meeting Date:\s*\w+day,\s*(\w+)\s+(\d{1,2}),\s*(\d{4})",
        plain,
    ) or re.search(r"\w+day,\s*(\w+)\s+(\d{1,2}),\s*(\d{4})", plain)
    if not m:
        return None
    months = [
        "january", "february", "march", "april", "may", "june",
        "july", "august", "september", "october", "november", "december",
    ]
    month = months.index(m.group(1).lower()) + 1
    return f"{m.group(3)}-{month:02d}-{int(m.group(2)):02d}"


def _read_agenda_date(page: str) -> str | None:
    try:
        when = agenda_date(page) if page.strip() else None
        return date.fromisoformat(when).isoformat() if when else None
    except (ValueError, etree.ParserError):
        return None


def _agenda_in_term(page: str, term: str) -> str | None:
    if agenda_is_missing(page):
        return None
    when = _read_agenda_date(page)
    if not when:
        raise RuntimeError("unrecognized agenda response; no valid meeting date")
    start, end = term.split("-")
    return when if f"{start}-11-01" <= when < f"{end}-11-01" else None


def _automatic_term_plan(fetch, term_starts, today, log):
    """Probe first agendas for each term and extend 4-year council terms through today."""
    terms = list(term_starts)
    first = {}

    def confirm(entry):
        series, year, term, first_n = entry
        for candidate in (year, year + 1):
            ref = f"{candidate}.{series}{first_n}"
            when = _agenda_in_term(fetch(ref), term)
            if when:
                return {"successor": ref, "date": when}
        return None

    for entry in terms:
        proof = confirm(entry)
        if proof:
            first[f"{entry[0]}{entry[2]}"] = proof
    if not terms:
        return terms, first
    series, year, term, _ = terms[-1]
    start, end = map(int, term.split("-"))
    if end - start != 4:
        raise ValueError(f"automatic council terms require a four-year seed, got {term!r}")
    while end <= int(today[:4]):
        start, end = end, end + 4
        entry = (series, start, f"{start}-{end}", 1)
        proof = confirm(entry)
        if proof:
            terms.append(entry)
            first[f"{series}{entry[2]}"] = proof
            log(f"  {series} {entry[2]}: confirmed first agenda {proof['successor']}")
        else:
            log(f"  {series} {entry[2]}: first agenda not confirmed; no closure inferred")
    return terms, first


def discover_meetings(
    fetch,
    log=lambda _m: None,
    max_per_term=260,
    stop_after_misses=4,
    *,
    term_starts,
    closed_terms: dict | None = None,
    on_term_closed=lambda key, last_n: None,
    auto_terms=False,
    today=None,
):
    """Probe contiguous meeting numbers per term and return {reference: html} for existing agendas."""
    if auto_terms:
        today = today or date.today().isoformat()
        date.fromisoformat(today)
        live_fetch = fetch
        probes = {}

        def fetch(ref):
            if ref not in probes:
                probes[ref] = live_fetch(ref)
            return probes[ref]

        term_starts, first_agendas = _automatic_term_plan(fetch, term_starts, today, log)
    found = {}
    closed_terms = closed_terms or {}
    last_index = len(term_starts) - 1
    for i, (series, start_year, term, first_n) in enumerate(term_starts):
        key = f"{series}{term}"
        cap = first_n + max_per_term - 1
        proof = None
        if auto_terms:
            proof = next(
                (
                    first_agendas[f"{later[0]}{later[2]}"]
                    for later in term_starts[i + 1 :]
                    if later[0] == series
                    and f"{later[0]}{later[2]}" in first_agendas
                    and first_agendas[f"{later[0]}{later[2]}"]["date"] <= today
                ),
                None,
            )
        can_close = bool(proof) if auto_terms else i != last_index
        saved = closed_terms.get(key)
        if auto_terms:
            valid_boundary = (
                isinstance(saved, dict)
                and proof is not None
                and saved.get("successor") == proof["successor"]
                and saved.get("date") == proof["date"]
                and type(saved.get("last_n")) is int
                and saved["last_n"] >= first_n - 1
            )
        else:
            valid_boundary = can_close and saved is not None
        if can_close and valid_boundary:
            cap = min(cap, saved["last_n"] if isinstance(saved, dict) else saved)
        session = start_year
        misses = 0
        for n in range(first_n, cap + 1):
            html = ref = None
            for candidate in (session, session + 1):
                probe = f"{candidate}.{series}{n}"
                page = fetch(probe)
                if _agenda_in_term(page, term) if auto_terms else not agenda_is_missing(page):
                    html, ref, session = page, probe, candidate
                    break
            if html is None:
                misses += 1
                log(f"  {series} {term}: no meeting {n} (miss {misses}/{stop_after_misses})")
                if misses >= stop_after_misses:
                    last_n = n - misses
                    log(f"  {series} {term}: stopping after {last_n} meetings")
                    if can_close and not valid_boundary:
                        on_term_closed(key, {"last_n": last_n, **proof} if auto_terms else last_n)
                    break
                continue
            misses = 0
            found[ref] = html
            log(f"  {ref:<12} {agenda_date(html)}  ({len(found)} so far)")
    return found


def cached_agendas(agenda_dir) -> dict:
    """Load cached {reference: html} agenda files from agenda_dir."""
    root = pathlib.Path(agenda_dir)
    if not root.is_dir():
        return {}
    return {p.stem: p.read_text(errors="replace") for p in sorted(root.glob("*.html"))}


def _closed_terms_path(agenda_dir) -> pathlib.Path:
    return pathlib.Path(agenda_dir) / ".closed_terms.json"


def _load_closed_terms(agenda_dir) -> dict:
    path = _closed_terms_path(agenda_dir)
    if not path.exists():
        return {}
    try:
        records = json.loads(path.read_text())
        if not isinstance(records, dict):
            return {}
        return {
            key: value
            for key, value in records.items()
            if isinstance(key, str)
            and (
                (type(value) is int and value >= 0)
                or (
                    isinstance(value, dict)
                    and type(value.get("last_n")) is int
                    and value["last_n"] >= 0
                )
            )
        }
    except (json.JSONDecodeError, OSError):
        return {}


def scrape_agendas(
    agenda_dir,
    *,
    virtual_display: bool = False,
    log=lambda _m: None,
    term_starts,
    auto_terms=False,
    today=None,
) -> dict:
    """Discover, cache, and return {reference: html} agendas, persisting closed-term boundaries."""
    root = pathlib.Path(agenda_dir)
    root.mkdir(parents=True, exist_ok=True)
    closed_terms = _load_closed_terms(agenda_dir)

    def cache_is_agenda(meeting, page):
        if not auto_terms:
            return True
        year, code = meeting.split(".", 1)
        year = int(year)
        if not any(code.startswith(entry[0]) for entry in term_starts):
            return False
        when = _read_agenda_date(page)
        return bool(when and f"{year - 1}-11-01" <= when < f"{year + 1}-01-01")

    def _persist_closed(key: str, last_n) -> None:
        closed_terms[key] = last_n
        _closed_terms_path(root).write_text(json.dumps(closed_terms))

    with agenda_fetcher(virtual_display=virtual_display) as fetch_live:

        def fetch(meeting: str) -> str:
            cached = root / f"{meeting}.html"
            if cached.exists():
                held = cached.read_text(errors="replace")
                if cache_is_agenda(meeting, held):
                    return held
                log(f"  {meeting}: cached page has no valid term date; checking the source")
            html = fetch_live(meeting)
            if not agenda_is_missing(html) and cache_is_agenda(meeting, html):
                match = re.search(r"(<main.*</main>)", html, re.DOTALL)
                cached.write_text(match.group(1) if match else html)
            return html

        return discover_meetings(
            fetch,
            log=log,
            term_starts=term_starts,
            closed_terms=closed_terms,
            on_term_closed=_persist_closed,
            auto_terms=auto_terms,
            today=today,
        )


def parse_agenda_pdfs(html: str, meeting: str) -> list[dict]:
    """Extract legdocs PDF links from an agenda page, attributed to the preceding item heading."""
    root = _html.fromstring(html)
    out, seen = [], set()
    reference = meeting
    for el in root.iter():
        if isinstance(el, HtmlComment) or not isinstance(el.tag, str):
            continue
        if el.tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            m = _ITEM_HEADING.match(_clean(el.text_content()))
            if m:
                reference = f"{meeting}.{m.group('ref').split('.', 1)[1]}"
            continue
        if el.tag != "a":
            continue
        url = el.get("href") or ""
        if "/legdocs/mmis/" not in url or not url.lower().endswith(".pdf") or url in seen:
            continue
        seen.add(url)
        out.append({"url": url, "reference": reference, "kind": pdf_kind(url)})
    return out

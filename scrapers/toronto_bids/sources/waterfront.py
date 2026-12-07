"""Fetch and extract Waterfront Toronto's monthly awarded-contracts page into agency_award."""

from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from lxml import html

from toronto_bids import config
from toronto_bids.batch_extraction import ExtractionPending
from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION, ExtractionClient
from toronto_bids.models import AgencyAward, AgencySolicitation
from toronto_bids.store import db

URL = "https://www.waterfrontoronto.ca/opportunities/procurement/awarded-contracts"
MONTHS = {
    name: i
    for i, name in enumerate(
        (
            "January", "February", "March", "April", "May", "June",
            "July", "August", "September", "October", "November", "December",
        ),
        1,
    )
}


def _clean(text: str) -> str:
    return " ".join(text.split())


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _events(element):
    buf = []

    def flush():
        text = _clean("".join(buf))
        buf.clear()
        return [("text", text)] if text else []

    def walk(node):
        if not isinstance(node.tag, str):
            return
        tag = node.tag.lower()
        if tag in ("h3", "h4"):
            yield from flush()
            text = _clean(node.text_content())
            if text:
                yield "heading", text
            return
        if tag in ("p", "li", "ul", "ol", "div", "br"):
            yield from flush()
        if node.text:
            buf.append(node.text)
        for child in node:
            yield from walk(child)
            if child.tail:
                buf.append(child.tail)
        if tag in ("p", "li", "ul", "ol", "div", "br"):
            yield from flush()

    yield from walk(element)
    yield from flush()


def parse_publication(content: bytes | str) -> list[dict]:
    """Parse Waterfront Toronto's awarded-contracts HTML into per-month text blocks."""
    doc = html.fromstring(content)
    headings = [n for n in doc.xpath("//h2") if _clean(n.text_content()) == "List of Awarded Contracts"]
    if len(headings) != 1:
        raise ValueError("Expected one awarded-contracts heading")
    panels = headings[0].getparent().xpath(".//dl/div")
    if not panels:
        raise ValueError("No award year panels")

    rows, years, periods = [], set(), set()
    for panel in panels:
        dt = panel.xpath("./dt")
        match = re.fullmatch(r"(\d{4}) Awarded Contracts", _clean(dt[0].text_content())) if len(dt) == 1 else None
        if not match or match[1] in years:
            raise ValueError("Unknown or repeated award year panel")
        year = match[1]
        years.add(year)
        bodies = panel.xpath('.//dd//div[contains(concat(" ",normalize-space(@class)," ")," field-content ")]')
        if len(bodies) != 1:
            raise ValueError("Expected one year body")
        month = None
        for kind, text in _events(bodies[0]):
            if kind == "heading":
                m = re.fullmatch(r"([A-Za-z]+)(?: (\d{4}))?", text.replace("\u200b", "").strip())
                if not m or m[1] not in MONTHS or (m[2] and m[2] != year):
                    raise ValueError("Unrecognized publication month: " + text)
                month = f"{year}-{MONTHS[m[1]]:02d}"
                if month in periods:
                    raise ValueError("Repeated publication month: " + month)
                periods.add(month)
            else:
                if month is None:
                    raise ValueError("Award body precedes publication month")
                rows.append({"publication_month": month, "raw_text": text})
    if not rows:
        raise ValueError("Award publication contains no text blocks")
    return rows


def extraction_text(month: str, rows: list[dict]) -> str:
    return (
        "Waterfront Toronto — published awarded contracts.\n"
        f"Publication month only (no exact award day published): {month}\n\n"
        + "\n".join(r["raw_text"] for r in rows)
    )


def _save_snapshot(root: Path, content: bytes) -> str:
    root.mkdir(parents=True, exist_ok=True)
    sha = hashlib.sha256(content).hexdigest()
    path = root / f"{sha}.html"
    if not path.exists():
        with tempfile.NamedTemporaryFile(dir=root, suffix=".tmp", delete=False) as tmp:
            tmp_path = Path(tmp.name)
            try:
                tmp.write(content)
                tmp.close()
                os.replace(tmp_path, path)
            finally:
                tmp_path.unlink(missing_ok=True)
    with tempfile.NamedTemporaryFile(dir=root, mode="w", delete=False) as marker:
        tmp_path = Path(marker.name)
        try:
            marker.write(sha)
            marker.close()
            os.replace(tmp_path, root / "latest")
        finally:
            tmp_path.unlink(missing_ok=True)
    return sha


def _rows_from_extraction(buyer_id: int, month: str, result: dict) -> tuple[list[AgencySolicitation], list[AgencyAward]]:
    solicitations, awards = [], []
    for idx, contract in enumerate(result.get("contracts", []), 1):
        award_list = contract.get("awards", [])
        if not award_list:
            continue
        title = _clean(contract.get("title") or "") or None
        ref = _clean(contract.get("reference") or "") or f"{month}#{idx}"
        solicitations.append(
            AgencySolicitation(
                buyer_id=buyer_id,
                native_ref=ref,
                title=title,
                status="awarded",
                source="waterfront",
            )
        )
        for award in award_list:
            name = _clean(award.get("supplier_name") or "")
            if not name:
                continue
            awards.append(
                AgencyAward(
                    buyer_id=buyer_id,
                    native_ref=ref,
                    supplier_name_raw=name,
                    award_amount=_clean(award.get("amount_raw") or "") or None,
                    value_confidential=1 if award.get("value_confidential") else 0,
                    award_date=month,
                    publication_date=month,
                    report_url=URL,
                    source="waterfront",
                )
            )
    return solicitations, awards


def capture_awards(
    conn,
    http,
    *,
    data_dir=None,
    client=None,
    limit=None,
    log=print,
    cached_only=False,
    only_extractions=None,
) -> dict:
    """Fetch the awards page, snapshot it, and extract per-month awards into agency_award."""
    if limit is not None and limit < 0:
        raise ValueError("Extraction limit must be nonnegative")
    root = Path(data_dir or config.DATA_DIR) / "waterfront"
    content = http.get_bytes(URL)
    _save_snapshot(root, content)
    rows = parse_publication(content)
    buyer_id = seed_buyers(conn)["waterfront-toronto"]

    by_month: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_month[row["publication_month"]].append(row)

    requests = accepted = pending = 0
    failures, processed, failed = [], [], []

    for month, blocks in by_month.items():
        text = extraction_text(month, blocks)
        digest = _sha(text)
        if only_extractions is not None and digest not in only_extractions:
            continue
        cached = db.get_extraction(conn, digest, EXTRACTOR_VERSION)
        try:
            if cached is None:
                if cached_only:
                    continue
                if limit is not None and requests >= limit:
                    raise ValueError("Extraction pending (new-request limit reached)")
                if client is None:
                    client = ExtractionClient()
                requests += 1
                if hasattr(client, "extract_document"):
                    result = client.extract_document(digest, [text], source="waterfront")
                else:
                    result = client.extract(text)
                db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps(result, ensure_ascii=False))
            else:
                result = json.loads(cached)

            solicitations, awards = _rows_from_extraction(buyer_id, month, result)
            with conn:
                if awards:
                    db.rebuild_rows(
                        conn,
                        awards,
                        scope="buyer_id = ? AND source = 'waterfront' AND publication_date = ?",
                        params=(buyer_id, month),
                    )
                for sol in solicitations:
                    db.upsert_row(conn, sol, overwrite=False)
            accepted += len(awards)
            processed.append(digest)
            log(f"Waterfront {month}: {len(blocks)} blocks, {len(awards)} awards")
        except ExtractionPending:
            pending += 1
            log(f"Waterfront {month}: extraction pending")
        except Exception as exc:
            if conn.in_transaction:
                conn.rollback()
            failed.append(digest)
            failures.append((f"waterfront:{month}", str(exc)))
            log(f"Waterfront {month}: FAILED {exc}")

    return {
        "blocks": len(rows),
        "months": len(by_month),
        "awards": accepted,
        "requests": requests,
        "failures": failures,
        "pending": pending,
        "processed": processed,
        "failed": failed,
    }


def replay_cached_awards(conn, *, data_dir=None, only_extractions=None, log=print) -> dict:
    """Replay cached extractions against the latest stored Waterfront HTML snapshot."""
    root = Path(data_dir or config.DATA_DIR) / "waterfront"
    sha = (root / "latest").read_text().strip()
    if not re.fullmatch(r"[a-f0-9]{64}", sha):
        raise ValueError("Invalid held Waterfront snapshot pointer")
    content = (root / f"{sha}.html").read_bytes()
    if hashlib.sha256(content).hexdigest() != sha:
        raise ValueError("Held Waterfront snapshot failed hash verification")

    class _HeldPage:
        def get_bytes(self, _url):
            return content

    return capture_awards(
        conn,
        _HeldPage(),
        data_dir=data_dir,
        cached_only=True,
        only_extractions=only_extractions,
        log=log,
    )

"""Fetch and extract Waterfront Toronto's monthly awarded-contracts page into agency_award."""

from collections import Counter, defaultdict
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
from toronto_bids.extract import EXTRACTOR_VERSION, ExtractionClient, validate_extraction
from toronto_bids.linking.agency_reference import normalize_agency_reference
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


def _recipient(month, blocks, title, award):
    name = _clean(award.get("supplier_name") or "")
    # The March 2023 dashboard identifies WJ Groundwater for TPBR182 / CM#2023-03
    # (see docs/agencies.md). Ellis Don awarded this work on Waterfront's behalf.
    if (month == "2023-03" and name == "Ellis Don Civil Ltd"
            and title == "Dewatering System for Chamber CC6567 Rebuild Operations for Port Lands Flood Protection"
            and award.get("amount_raw") == "$313,750"):
        line = f"{title} ($313,750) (Contract awarded by Ellis Don Civil Ltd on behalf of Waterfront Toronto)"
        if sum(block["raw_text"] == line for block in blocks) == 1:
            return "WJ Groundwater"
    return name


def _rows_from_extraction(
    buyer_id: int, month: str, result: dict, blocks: list[dict],
) -> tuple[list[AgencySolicitation], list[AgencyAward], dict[str, str]]:
    solicitations, awards, replacements = [], [], {}
    for idx, contract in enumerate(result["contracts"], 1):
        award_list = contract.get("awards", [])
        if not award_list:
            continue
        title = _clean(contract.get("title") or "") or None
        # Keep printed references verbatim. Placeholders use the existing
        # missing-number convention, one position per contract across suppliers.
        ref = _clean(contract.get("reference") or "")
        if not normalize_agency_reference("waterfront-toronto", ref):
            key = f"{month}#{idx}"
            if ref:
                replacements[key] = ref
            ref = key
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
            name = _recipient(month, blocks, title, award)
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
    return solicitations, awards, replacements


def _move_placeholder_awards(conn, month, solicitations, awards, replacements):
    """Retain IDs and supplier links only for exact matches in this month's ledger."""
    counts = Counter(s.native_ref for s in solicitations)
    for sol in solicitations:
        if sol.native_ref not in replacements:
            continue
        conflict = conn.execute(
            """SELECT 1 FROM agency_solicitation WHERE buyer_id=? AND native_ref=?
               AND (source IS NOT 'waterfront' OR (title IS NOT NULL AND title IS NOT ?))
               UNION ALL
               SELECT 1 FROM agency_award WHERE buyer_id=? AND native_ref=?
               AND (source IS NOT 'waterfront' OR publication_date IS NOT ?)""",
            (sol.buyer_id, sol.native_ref, sol.title, sol.buyer_id, sol.native_ref, month),
        ).fetchone()
        if counts[sol.native_ref] != 1 or conflict:
            raise ValueError(f"Conflicting Waterfront ledger reference {sol.native_ref}")
    destinations = defaultdict(set)
    for a in awards:
        if a.native_ref in replacements:
            prior = (a.buyer_id, replacements[a.native_ref], a.report_url, a.publication_date,
                     a.award_date, a.supplier_name_raw, a.award_amount, a.value_confidential)
            destinations[prior].add(a.native_ref)
    match = """buyer_id=? AND native_ref=? AND source='waterfront' AND report_url=?
               AND publication_date=? AND award_date=? AND staff_report_url IS NULL
               AND supplier_name_raw=? AND award_amount IS ? AND value_confidential=?"""
    for prior, refs in destinations.items():
        if len(refs) > 1:
            # Separate source positions can share a supplier and price. An old
            # placeholder's ID cannot safely follow just the first position.
            if conn.execute("SELECT 1 FROM agency_award WHERE " + match, prior).fetchone():
                raise ValueError(f"Ambiguous Waterfront placeholder in {month}: {sorted(refs)}")
            continue
        ref, = refs
        conn.execute("UPDATE agency_award SET native_ref=? WHERE " + match, (ref, *prior))


def _retire_placeholders(conn, buyer, months, replaced):
    """An old heading can span many months. Retire it only after a complete replay."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        held = conn.execute(
            "SELECT DISTINCT publication_date FROM agency_award WHERE buyer_id=? AND source='waterfront'", (buyer,),
        )
        if any(month not in months for month, in held):
            return
        conn.executemany(
            """DELETE FROM agency_solicitation AS s
               WHERE buyer_id=? AND source='waterfront' AND native_ref=? AND title=? AND status='awarded'
                 AND portal_url IS NULL AND posted_date IS NULL AND closing_date IS NULL
                 AND NOT EXISTS (SELECT 1 FROM agency_bid WHERE buyer_id=s.buyer_id AND native_ref=s.native_ref)
                 AND NOT EXISTS (SELECT 1 FROM agency_award WHERE buyer_id=s.buyer_id AND native_ref=s.native_ref)""",
            [(buyer, ref, title) for ref, title in replaced],
        )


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
    from toronto_bids.sources.waterfront_review import check_design_awards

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
    replaced = set()

    for month, blocks in by_month.items():
        text = extraction_text(month, blocks)
        digest = _sha(text)
        if only_extractions is not None and digest not in only_extractions:
            continue
        cached = db.get_extraction(conn, digest, EXTRACTOR_VERSION)
        try:
            if cached is None:
                if db.is_extracted(conn, digest, EXTRACTOR_VERSION):
                    raise ValueError("Missing Waterfront extraction result in cache")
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
            else:
                result = json.loads(cached)

            # Reject a malformed recipient before the monthly sweep can remove a previous award.
            validate_extraction(result)
            solicitations, awards, replacements = _rows_from_extraction(buyer_id, month, result, blocks)
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                check_design_awards(conn, buyer_id, month, solicitations, awards)
                if replacements:
                    _move_placeholder_awards(conn, month, solicitations, awards, replacements)
                # Empty positions preserve ordinal references in partial ledgers.
                # They cannot establish that a prior recipient has disappeared.
                if not awards or len(solicitations) != len(result["contracts"]):
                    prior = conn.execute(
                        "SELECT native_ref,supplier_name_raw,award_amount FROM agency_award "
                        "WHERE buyer_id=? AND source='waterfront' AND publication_date=?",
                        (buyer_id, month),
                    )
                    current = {(a.native_ref, a.supplier_name_raw, a.award_amount) for a in awards}
                    if any(tuple(row) not in current for row in prior):
                        raise ValueError(f"Incomplete Waterfront result would remove recipients in {month}")
                if awards:
                    db.rebuild_rows(
                        conn,
                        awards,
                        scope="buyer_id = ? AND source = 'waterfront' AND publication_date = ?",
                        params=(buyer_id, month),
                    )
                for sol in solicitations:
                    db.upsert_row(conn, sol, overwrite=False)
                if cached is None:
                    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps(result, ensure_ascii=False))
            replaced.update((replacements[s.native_ref], s.title) for s in solicitations if s.native_ref in replacements)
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

    if replaced and len(processed) == len(by_month):
        _retire_placeholders(conn, buyer_id, by_month, replaced)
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

"""Reviewed TTC contract and purchase-order approvals in management expenditure reports."""

from importlib import resources
from pathlib import Path
import re
import tomllib

from toronto_bids.linking.supplier import supplier_key
from toronto_bids.models import AgencyAward, AgencySolicitation
from toronto_bids.sources.reviewed import missing_rows, verify_pdf
from toronto_bids.sources.ttc_confirmations import fingerprint
from toronto_bids.sources.ttc_review import BOARD
from toronto_bids.store import db

SOURCE = "ttc_expenditures"
KIND = "ttc_archive_document"


def reports():
    data = resources.files("toronto_bids.data").joinpath("ttc_expenditures.toml")
    return tomllib.loads(data.read_text(encoding="utf-8"))["reports"]


def documents(review):
    """The exact public report URLs, digests and archive role for staging."""
    for item in review:
        yield item["url"], item["sha256"], KIND


def _pages(conn, directory, item):
    url, digest = item["url"], item["sha256"]
    verify_pdf(directory / (digest + ".pdf"), digest)
    row = conn.execute("""
        SELECT text FROM background_pdf
        WHERE url=? AND kind=? AND sha256=? AND http_status IS NULL AND text IS NOT NULL
    """, (url, KIND, digest)).fetchone()
    if not url.startswith(BOARD) or not row:
        raise ValueError(f"Missing or conflicting TTC expenditure report at {url}")
    pages = row[0].split("\f")
    if item["approval"] not in " ".join(pages[0].split()):
        raise ValueError(f"Missing TTC management approval at {url}")
    return pages


def _rows(conn, buyer, directory, item):
    pages = _pages(conn, directory, item)
    passages = []
    for field in ("contracts", "orders"):
        for page, first, last, ref, name, amount, scope in item.get(field, []):
            url = item["url"] + f"#page={page}"
            lines = pages[page - 1].splitlines() if 1 < page <= len(pages) else []
            passage = " ".join(" ".join(lines[first - 1:last]).split())
            passages.append(passage)
            alias = item.get("order_numbers", {}).get(ref)
            order = field == "orders"
            identified = order or re.search(r"\bContract\b", passage, re.I)
            if order or alias:
                header = " ".join(" ".join(lines[:first - 1]).split())
                identified = identified and re.search(r"\bPURCHASE\b.*\bORDER NO\.", header)
            # The supplier column may wrap around other columns on consecutive lines.
            supplier = ".*?".join(map(re.escape, name.split()))
            if (not 1 <= first <= last <= len(lines) or not identified or not scope or not name
                    or not re.search(supplier, passage) or ref not in passage
                    or re.findall(r"\$[\d,]+\.\d\d", passage) != ([amount] if amount else [])
                    or (not amount and not alias) or (alias and (order or alias not in passage.split()))
                    or re.search(r"\b(cancel\w*|amendment|superseded)\b", passage, re.I)):
                raise ValueError(f"Changed TTC expenditure row for {ref} at {url}")
            # Some reports print USPET instead of UPSET or split the words across lines.
            limit = re.search(r"\b(?:UPSET|USPET)\b.*\bLIMIT\b", passage)
            label = "Upset limit" if limit else "Authorized amount"
            method = re.search(r"\b(?:Single|Sole) Source\b", passage, re.I)
            if method:
                label += ", " + method[0].lower()
            if alias:
                label = f"PO {alias}, {label if amount else 'amount unavailable'}"
            key = f"PO {ref}" if order else ref
            title = f"Purchase order {ref} — {scope}" if order else scope
            yield (
                AgencySolicitation(buyer, key, title, status="awarded", source=SOURCE),
                AgencyAward(buyer, key, name, amount or None, report_url=url, source=SOURCE, lot=label),
                alias,
            )
    if not passages or fingerprint(item, passages) != item["review"]:
        raise ValueError(f"Changed TTC expenditure evidence at {item['url']}")


def _vendor(name):
    # Flag possible repeats (e.g. Electro Sonic Inc. / Incorporated) without
    # changing the supplier's stored name, identity or links.
    key = re.sub(r"\s+(?:inc|incorporated|corp|corporation|limited|ltd)$", "", supplier_key(name))
    return key.removeprefix("the ").replace(" ", "")


def _conflicts(conn, buyer, awards, refs):
    prices = {(_vendor(row.supplier_name_raw), row.award_amount_numeric) for row in awards}
    if len(prices) != len(awards):
        raise ValueError("Possible duplicate TTC expenditure in review")
    # Portal titles sometimes include the real contract under an unrelated listing ID.
    patterns = [ref.replace("-", r"[\s‐‑–—-]*") for ref in sorted(refs)]
    ids = re.compile(r"\b(?:" + "|".join(patterns) + r")\b", re.I)
    for table in ("portal_listing", "agency_solicitation"):
        for ref, title in conn.execute(
            f"SELECT native_ref, title FROM {table} WHERE buyer_id=? AND source<>?", (buyer, SOURCE),
        ):
            if ids.search(ref or "") or ids.search(title or ""):
                raise ValueError(f"Possible existing TTC expenditure in {table} at {ref}")
    for table, party, price in (("agency_bid", "bidder_name_raw", "bid_price_numeric"),
                                ("agency_award", "supplier_name_raw", "award_amount_numeric")):
        for ref, name, value in conn.execute(
            f"SELECT native_ref, {party}, {price} FROM {table} WHERE buyer_id=? AND source<>?",
            (buyer, SOURCE),
        ):
            if ids.search(ref) or (_vendor(name), value) in prices:
                raise ValueError(f"Possible existing TTC expenditure in {table} at {ref}")

    # Any cancellation or replacement mentioning one of these exact IDs needs review.
    for url, text in conn.execute("""
        SELECT url, text FROM background_pdf WHERE http_status IS NULL
          AND (url GLOB ? OR url GLOB 'https://www.toronto.ca/legdocs/mmis/*/ttc/*')
          AND (text LIKE '%cancel%' OR text LIKE '%supersed%' OR text LIKE '%rescind%')
    """, (BOARD + "*",)):
        # Some monthly reports list unrelated cancelled tenders on another page.
        # Exempt only the single occurrence of each verified row in its own report.
        for ref, source in refs.items():
            if source == url:
                text = text.replace(ref, "", 1)
        if match := ids.search(text):
            raise ValueError(f"Possible cancelled TTC expenditure {match[0]} at {url}")


def import_history(conn, data_dir):
    """Validate the full set of approved purchases before adding any missing facts."""
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-transit-commission'").fetchone()
    if not buyer:
        raise ValueError("The TTC buyer is missing")
    directory = Path(data_dir) / "agencies/ttc_history/documents"
    headings, awards, refs = [], [], {}
    for item in reports():
        for heading, award, alias in _rows(conn, buyer[0], directory, item):
            for ref in (heading.native_ref.removeprefix("PO "), alias):
                if ref:
                    if ref in refs:
                        raise ValueError(f"Duplicate TTC expenditure ID {ref}")
                    refs[ref] = item["url"]
            headings.append(heading)
            awards.append(award)
    if not awards:
        raise ValueError("Missing TTC expenditures")
    _conflicts(conn, buyer[0], awards, refs)
    missing = {
        table: missing_rows(conn, table, rows, "buyer_id=? AND source=?", (buyer[0], SOURCE))
        for table, rows in (("agency_solicitation", headings), ("agency_award", awards))
    }
    for rows in missing.values():
        for row in rows:
            db.upsert_row(conn, row, overwrite=False)
    return {table: len(rows) for table, rows in missing.items()}

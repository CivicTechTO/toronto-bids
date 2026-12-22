"""Compare City consulting expenditures with Waterfront Toronto's ledger, without writing to it."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
import csv
from datetime import date, timedelta
import hashlib
from importlib import resources
import io
import json
from pathlib import Path
import re
import sqlite3
import sys
import tomllib
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from toronto_bids.sources import consulting_registers, waterfront

DATA = tomllib.loads(resources.files("toronto_bids.data").joinpath("waterfront_consulting.toml").read_text("utf-8"))
_BUYER = "Toronto Waterfront Revitalization Corporation"
_SHEET_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def _verified(path, expected):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Different Waterfront consulting evidence at {path}")
    return data


def _text(cell):
    return "".join(t.text or "" for t in cell.findall(".//{*}t"))


def _worksheet_rows(content):
    """Read only the division, contract date, reference, payee and project from pinned XLSX files."""
    with ZipFile(io.BytesIO(content)) as book:
        strings = [_text(x) for x in ET.fromstring(book.read("xl/sharedStrings.xml"))]
        paths = {x.get("Id"): x.get("Target") for x in ET.fromstring(book.read("xl/_rels/workbook.xml.rels"))}
        for sheet in ET.fromstring(book.read("xl/workbook.xml")).findall(".//{*}sheet"):
            target = paths[sheet.attrib[_SHEET_ID]]
            path = target.lstrip("/") if target.startswith("/xl/") else "xl/" + target
            for row in ET.fromstring(book.read(path)).findall(".//{*}row"):
                fields = {}
                for cell in row.findall("{*}c"):
                    column = cell.get("r").rstrip("0123456789")
                    if column not in ("E", "F", "G", "H", "I"):
                        continue
                    text = cell.findtext("{*}v") or ""
                    if cell.get("t") == "inlineStr":
                        text = _text(cell)
                    elif text and cell.get("t") == "s":
                        text = strings[int(text)]
                    fields[column] = " ".join(text.split())
                if fields.get("E") in (_BUYER, "Waterfront Secretariat"):
                    yield sheet.attrib["name"], int(row.attrib["r"]), fields


def ledger_rows(conn):
    return list(map(tuple, conn.execute("""
        SELECT a.native_ref,s.title,a.supplier_name_raw,a.publication_date,a.award_date,
               a.award_amount,a.value_confidential,a.lot,a.report_url,a.award_amount_numeric
        FROM agency_award a JOIN agency_solicitation s USING (buyer_id,native_ref)
        JOIN buyer b ON b.id=a.buyer_id
        WHERE b.slug='waterfront-toronto' AND a.source='waterfront' AND s.source='waterfront'
        ORDER BY 1,2,3,4,5,6,7,8,9,10
    """)))


def digest_rows(rows):
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()


def _ledger(conn, data_dir):
    sha = DATA["ledger_sha256"]
    html = _verified(data_dir / "waterfront" / (sha + ".html"), sha)
    rows = ledger_rows(conn)
    if len(waterfront.parse_publication(html)) != DATA["blocks"] or digest_rows(rows) != DATA["ledger_rows_sha256"]:
        raise ValueError("Monthly ledger differs from the reviewed publication or extraction")
    by_ref = defaultdict(list)
    for ref, title, recipient, month, *_ in rows:
        by_ref[ref].append((title, recipient, month))
    return by_ref


def _comparison(key, ledger):
    if key in DATA["comparisons"]:
        ref, reason = DATA["comparisons"][key]
        if len(ledger.get(ref, [])) != 1:
            raise ValueError(f"Ambiguous or absent comparison record {ref}")
        title, recipient, month = ledger[ref][0]
        return dict(review="Comparison only", reason=reason, candidate_reference=ref,
                    ledger_month=month, ledger_recipient=recipient, ledger_title=title)
    if key in DATA["conflicts"]:
        label = "Conflicting payees"
    elif "," in key or " and " in key or " & " in key or "-R" in key:
        label = "Grouped references"
    elif key in DATA["holds"]:
        label = "Hold for review"
    elif not key.isdigit():
        label = "Unresolved suffix"
    else:
        label = "No ledger link established"
    return dict(review=label, reason=DATA["holds"].get(key, ""), candidate_reference="",
                ledger_month="", ledger_recipient="", ledger_title="")


def export(conn, data_dir, out):
    """Emit annual observations, never assigning a supplier's expenditure to a bid or award."""
    data_dir = Path(data_dir)
    ledger = _ledger(conn, data_dir)
    rows, counts, keys = [], Counter(), set()
    excluded = 0
    for url, sha in DATA["workbooks"].values():
        path = consulting_registers.workbook(data_dir, sha)
        for sheet, row, cells in _worksheet_rows(_verified(path, sha)):
            if cells["E"] != _BUYER:
                excluded += 1
                continue
            counts[sheet[:4]] += 1
            keys.add(cells["G"])
            # Column F is the workbook's contract or order date. J is annual expenditure.
            day = date(1899, 12, 30) + timedelta(days=int(cells["F"]))
            rows.append(dict(workbook_url=url, workbook_sha256=sha, sheet=sheet, sheet_row=row,
                             buyer=cells["E"], workbook_date=day.isoformat(), contract_cell=cells["G"],
                             consultant=cells["H"], project=cells["I"], ledger_url=waterfront.URL,
                             ledger_sha256=DATA["ledger_sha256"], **_comparison(cells["G"], ledger)))
    reviewed = set(DATA["comparisons"]) | set(DATA["holds"]) | set(DATA["conflicts"])
    if (counts != DATA["counts"] or excluded != DATA["secretariat"] or len(keys) != DATA["distinct_cells"]
            or not reviewed <= keys or set(DATA["comparisons"]) & (set(DATA["holds"]) | set(DATA["conflicts"]))):
        raise ValueError("Waterfront workbook coverage differs from the review")
    writer = csv.DictWriter(out, fieldnames=rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)
    return dict(workbook_rows=len(rows), distinct_cells=len(keys), secretariat_excluded=excluded,
                ledger_awards=sum(map(len, ledger.values())),
                candidate_rows=sum(bool(r["candidate_reference"]) for r in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_dir", type=Path)
    args = parser.parse_args()
    uri = (args.data_dir / "bids.sqlite").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        conn.execute("BEGIN")
        print(json.dumps(export(conn, args.data_dir, sys.stdout)), file=sys.stderr)


if __name__ == "__main__":
    main()

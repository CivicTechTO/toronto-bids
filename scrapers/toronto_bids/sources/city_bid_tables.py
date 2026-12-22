"""Restore City submissions from the reviewed competition tables in Council reports."""

from collections import defaultdict
from dataclasses import astuple, fields
from importlib import resources
from pathlib import Path
import tomllib

from toronto_bids.models import Bid
from toronto_bids.sources.reviewed import verify_council_reports
from toronto_bids.store import db


def tables():
    manifest = resources.files("toronto_bids.data").joinpath("city_bid_tables.toml")
    return tomllib.loads(manifest.read_text(encoding="utf-8"))["tables"]


def _rows(table, version):
    doc = table["document"] if table.get("direct") else None
    rows = {}
    for name, *values in table[version]:
        row = Bid(name, table["reference"], doc, *(v or None for v in values), source="bid_award_panel")
        key = (row.reference, name, row.bid_price)
        if key in rows:
            raise ValueError(f"Duplicate City bid key at {row.reference}")
        rows[key] = row
    return rows


def _verify(conn, folder, table):
    ref, doc = table["reference"], table["document"]
    item = conn.execute("SELECT title, decision_text FROM council_item WHERE reference=?", (ref,)).fetchone()
    spine = conn.execute("""
        SELECT odata_id, rfx_type, issue_date, submission_deadline, source, status
        FROM solicitation WHERE document_number=?
    """, (doc,)).fetchone()
    expected = (*table["odata"], "odata", "Awarded") if "odata" in table else ()
    # Recheck the external decisions if Council ever supplies a local disposition.
    if tuple(item or ()) != (table["title"], None) or tuple(spine or ()) != expected:
        raise ValueError(f"Conflicting City call at {ref}")

    verify_council_reports(conn, folder, ref, doc, table["files"])


def _plan(conn, doc, reports):
    # The September and October reports describe one competition. Compare
    # both rosters and their links together before retiring the duplicate.
    refs = [table["reference"] for table in reports]
    where = "reference IN (" + ",".join("?" for _ in refs) + ") OR document_number=?"
    params = (*refs, doc)
    columns = ", ".join(f.name for f in fields(Bid))
    bids = conn.execute(f"SELECT id, {columns} FROM bid WHERE {where}", params).fetchall()
    ids = {tuple(row[1:]): row[0] for row in bids}
    links = set(map(tuple, conn.execute(
        f"SELECT reference, document_number, method FROM solicitation_link WHERE {where}", params,
    )))
    original_links = {(t["reference"], doc, "city_call_crosswalk") for t in reports if t.get("crosswalk")}
    additions = [(t["reference"], doc, "city_bid_table_review") for t in reports if t.get("link")]
    original = {k: v for table in reports for k, v in _rows(table, "original").items()}
    reviewed = {k: v for table in reports for k, v in _rows(table, "reviewed").items()}
    if len(ids) == len(bids) and ids.keys() == {astuple(r) for r in reviewed.values()} and (
        links == original_links.union(additions)
    ):
        return [], [], [], []
    if (len(ids) != len(bids) or ids.keys() != {astuple(r) for r in original.values()}
            or links != original_links):
        raise ValueError(f"Conflicting City bids or links at {', '.join(refs)}")

    removed, revised = [], []
    for key, row in original.items():
        row_id = ids[astuple(row)]
        if key not in reviewed:
            removed.append((row_id,))
        elif row != reviewed[key]:
            bid = reviewed[key]
            revised.append((bid.hst_basis, bid.price_header, bid.status, row_id))
    return removed, revised, [row for key, row in reviewed.items() if key not in original], additions


def import_review(conn, data_dir):
    """Check the entire release before making any changes in the caller's transaction."""
    calls = defaultdict(list)
    for table in tables():
        _verify(conn, Path(data_dir) / "documents/council", table)
        calls[table["document"]].append(table)

    removed, revised, added, links = [], [], [], []
    for doc, reports in calls.items():
        deletes, updates, inserts, new_links = _plan(conn, doc, reports)
        removed.extend(deletes)
        revised.extend(updates)
        added.extend(inserts)
        links.extend(new_links)

    conn.executemany("DELETE FROM bid WHERE id=?", removed)
    conn.executemany("UPDATE bid SET hst_basis=?, price_header=?, status=? WHERE id=?", revised)
    for bid in added:
        db.upsert_row(conn, bid, overwrite=False)
    conn.executemany("INSERT INTO solicitation_link (reference, document_number, method) VALUES (?,?,?)", links)
    return {"removed_bids": len(removed), "revised_bids": len(revised), "bid": len(added),
            "solicitation_link": len(links)}

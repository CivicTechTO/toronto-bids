"""Correct table labels misread as bids by the retired City panel importer."""

from dataclasses import astuple, fields, replace
from importlib import resources
from pathlib import Path
import tomllib

from toronto_bids.models import Bid
from toronto_bids.sources.reviewed import verify_pdf


def calls():
    source = resources.files("toronto_bids.data").joinpath("city_panel.toml")
    return tomllib.loads(source.read_text(encoding="utf-8"))["calls"]


def _verify(conn, folder, call):
    doc, ref = call["document"], call["reference"]
    for url, digest in call["files"]:
        verify_pdf(folder / url.rsplit("/", 1)[1], digest)
    if not conn.execute("""
        SELECT 1 FROM solicitation s JOIN council_item c ON c.reference=?
        WHERE s.document_number=? AND s.source='odata' AND s.status='Awarded'
          AND s.odata_id=? AND s.rfx_type='RFQ' AND s.issue_date=? AND s.submission_deadline=? AND c.title=?
          AND NOT EXISTS (SELECT 1 FROM solicitation_link
                          WHERE reference=c.reference OR document_number=s.document_number)
    """, (ref, doc, call["odata_id"], call["issued"], call["closed"], call["title"])).fetchone():
        raise ValueError(f"Conflicting City panel identity for {ref}")

    # The release holds these links without bytes. Any subsequently indexed
    # copy must agree with the exact report or supporting attachment.
    expected = dict(call["files"])
    held = conn.execute("""
        SELECT url,sha256,kind,http_status,document_number FROM background_pdf
        WHERE reference=? OR document_number=?
    """, (ref, doc)).fetchall()
    if (len(held) != len(expected)
            or any(url not in expected or digest not in (None, expected[url])
                   or kind != "bgrd" or status is not None or linked is not None
                   for url, digest, kind, status, linked in held)):
        raise ValueError(f"Conflicting City panel sources for {ref}")


def _plan(conn, call):
    """Accept the complete original or the complete reviewed table, independent of row order."""
    doc, ref = call["document"], call["reference"]
    header = call["header"]

    def original(name, price=None):
        return Bid(name, ref, doc, price, hst_basis=call.get("basis"), price_header=header, source="bid_award_panel")

    changes = {original(label): None for label in call["remove"]}
    for name, price, *scope in call["bids"]:
        row = original(name, price)
        changes[row] = replace(
            row, status="non_compliant" if name == call["non_compliant"] else None,
            price_header=f"{header}, {scope[0]}, first-year annual quantity" if scope else header,
        )
    columns = ", ".join(f.name for f in fields(Bid))
    rows = conn.execute(
        f"SELECT id, {columns} FROM bid WHERE reference=? OR document_number=?", (ref, doc),
    ).fetchall()
    ids = {tuple(row[1:]): row[0] for row in rows}
    revised = {astuple(row) for row in changes.values() if row is not None}
    if (len(ids) != len(rows) or len(revised) != len(call["bids"])
            or len(changes) != len(revised) + len(call["remove"])):
        raise ValueError(f"Duplicate City panel bid at {ref}")
    if ids.keys() == revised:
        return [], []
    if ids.keys() != {astuple(row) for row in changes}:
        raise ValueError(f"Conflicting City panel bids at {ref}")
    deletes, updates = [], []
    for old, new in changes.items():
        key = ids[astuple(old)]
        if new is None:
            deletes.append((key,))
        elif new != old:
            updates.append((new.status, new.price_header, key))
    return deletes, updates


def import_review(conn, data_dir):
    """Verify every receipt and roster before removing the three exact non-supplier rows."""
    folder = Path(data_dir) / "documents/council"
    deletes, updates = [], []
    for call in calls():
        _verify(conn, folder, call)
        removed, changed = _plan(conn, call)
        deletes.extend(removed)
        updates.extend(changed)
    conn.executemany("DELETE FROM bid WHERE id=?", deletes)
    conn.executemany("UPDATE bid SET status=?, price_header=? WHERE id=?", updates)
    return {"removed_bids": len(deletes), "revised_bids": len(updates)}

"""Restore price columns for verified City participation rows from the same report."""

from importlib import resources
from pathlib import Path
import tomllib

from toronto_bids.amount import parse_bid_price
from toronto_bids.sources.reviewed import verify_pdf


def reports():
    data = resources.files("toronto_bids.data").joinpath("city_bid_prices.toml")
    return tomllib.loads(data.read_text("utf-8"))["reports"]


def _changes(conn, report):
    doc = report["document"]
    files = conn.execute("""
        SELECT p.url, p.sha256, p.kind, p.document_number, p.http_status, s.odata_id, s.source
        FROM background_pdf p LEFT JOIN solicitation s USING (document_number)
        WHERE p.url=? OR (p.kind='city_bulk' AND p.document_number=?)
    """, (report["url"], doc))
    wanted = (report["url"], report["sha256"], "city_bulk", doc, None, report["odata_id"], "odata")
    if list(map(tuple, files)) != [wanted]:
        raise ValueError(f"City source differs for {doc}")

    yield from _table_changes(conn, report)
    # A PDF has one archived document key even when it publishes multiple calls.
    # Require each additional tender's own City identity and an unclaimed PDF slot.
    for table in report.get("tables", []):
        other = table["document"]
        if not conn.execute("""
            SELECT 1 FROM solicitation s
            WHERE s.document_number=? AND s.odata_id=? AND s.source='odata'
              AND NOT EXISTS (SELECT 1 FROM background_pdf p
                              WHERE p.kind='city_bulk' AND p.document_number=s.document_number)
        """, (other, table["odata_id"])).fetchone():
            raise ValueError(f"City source differs for {other}")
        yield from _table_changes(conn, table)


def _table_changes(conn, report):
    doc = report["document"]
    # The bid key includes the raw price. Match by name only after checking
    # that the entire roster has exactly one row per bidder for this call.
    rows = conn.execute("""
        SELECT id, bidder_name_raw, reference, bid_price, bid_price_numeric, hst_basis, price_header, status
        FROM bid WHERE document_number=? AND source='city_bulk'
    """, (doc,)).fetchall()
    roster = {name: (price, status) for name, price, status in report["rows"]}
    # Verify the complete roster even where a cost envelope was unopened
    # or several printed prices cannot be assigned to a single bid.
    held = report.get("held", [])
    names = roster.keys() | set(held)
    columns = report.get("columns")
    if (not roster or len(names) != len(report["rows"]) + len(held)
            or len(rows) != len(names) or {row[1] for row in rows} != names
            or (columns is not None and (columns.keys() != roster.keys() or not all(columns.values())))):
        raise ValueError(f"City bid roster differs for {doc}")
    for row_id, name, ref, *current in rows:
        if name in held:
            if ref is not None or any(value is not None for value in current):
                raise ValueError(f"Conflicting City bid for {doc} and {name}")
            continue
        price, status = roster[name]
        amount = parse_bid_price(price) if price else None
        if price and amount is None:
            raise ValueError(f"Invalid reviewed price for {doc} and {name}")
        header = report["header"] + (", " + columns[name] if columns else "")
        fields = [price or None, amount, report["basis"] if price else None, header if price else None, status]
        if ref is not None or (current != fields and any(value is not None for value in current)):
            raise ValueError(f"Conflicting City bid for {doc} and {name}")
        if current != fields:
            yield (*fields, row_id)


def import_prices(conn, data_dir):
    """Validate every report before updating the existing rows in the caller's transaction."""
    folder = Path(data_dir) / "documents/city_bulk"
    changes = []
    for report in reports():
        digest = report["sha256"]
        verify_pdf(folder / f"{digest}.pdf", digest)
        changes.extend(_changes(conn, report))
    conn.executemany("""
        UPDATE bid SET bid_price=?, bid_price_numeric=?, hst_basis=?, price_header=?, status=?
        WHERE id=? AND source='city_bulk'
    """, changes)
    return {"revised_bids": len(changes)}

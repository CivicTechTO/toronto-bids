"""Source and conflict checks shared by reviewed historical records."""

from dataclasses import astuple, fields
import hashlib

from toronto_bids.store import db


def verify_pdf(path, digest):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError(f"Reviewed PDF hash mismatch at {path}")


def retire_empty_alias(conn, buyer_id, source, ref, title, posted=None, closed=None):
    """After verifying the source, remove only the matching unused heading and preserve linked records."""
    conn.execute(
        """DELETE FROM agency_solicitation AS s
           WHERE buyer_id=? AND source=? AND native_ref=? AND title=?
             AND portal_url IS NULL AND posted_date IS ? AND closing_date IS ?
             AND NOT EXISTS (SELECT 1 FROM agency_bid b
                             WHERE b.buyer_id=s.buyer_id AND b.native_ref=s.native_ref)
             AND NOT EXISTS (SELECT 1 FROM agency_award a
                             WHERE a.buyer_id=s.buyer_id AND a.native_ref=s.native_ref)""",
        (buyer_id, source, ref, title, posted, closed),
    )


def missing_rows(conn, table, rows, where, params):
    """Return absent records and reject conflicts, ignoring generated supplier IDs."""
    db.check_distinct_keys(table, rows)
    missing = {astuple(row): row for row in rows}
    columns = ", ".join(f.name for f in fields(rows[0]))
    for row in conn.execute(f"SELECT {columns} FROM {table} WHERE {where}", params):
        if missing.pop(tuple(row), None) is None:
            raise ValueError(f"Conflicting reviewed records in {table}")
    return list(missing.values())


def import_agency_rows(conn, buyer_id, documents, groups, normalize_ref):
    """Validate reviewed rows before writing. An empty group forbids any matching fact."""
    additions = list(documents)
    refs = {row.native_ref for row in groups["agency_solicitation"]}
    counts = {}
    for table, rows in groups.items():
        db.check_distinct_keys(table, rows)
        missing = {astuple(r): r for r in rows}
        columns = ", ".join(f.name for f in fields(rows[0])) if rows else "native_ref"
        for row in conn.execute(f"SELECT {columns} FROM {table} WHERE buyer_id=?", (buyer_id,)):
            try:
                ref = normalize_ref(row["native_ref"])
            except ValueError:
                if any(ref.casefold() in row["native_ref"].casefold() for ref in refs):
                    raise
                continue
            if ref in refs and missing.pop(tuple(row), None) is None:
                raise ValueError(f"Conflicting reviewed reference {ref} in {table}")
        if rows:
            counts[table] = len(missing)
        additions.extend(missing.values())
    for row in additions:
        db.upsert_row(conn, row, overwrite=False)
    return counts

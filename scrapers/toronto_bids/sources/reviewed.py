"""Source and conflict checks shared by reviewed historical records."""

from dataclasses import astuple, fields
import hashlib


def verify_pdf(path, digest):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError(f"Reviewed PDF hash mismatch at {path}")


def missing_rows(conn, table, rows, where, params):
    """Return absent records and reject conflicts, ignoring generated supplier IDs."""
    missing = {astuple(row): row for row in rows}
    columns = ", ".join(f.name for f in fields(rows[0]))
    for row in conn.execute(f"SELECT {columns} FROM {table} WHERE {where}", params):
        if missing.pop(tuple(row), None) is None:
            raise ValueError(f"Conflicting reviewed records in {table}")
    return list(missing.values())

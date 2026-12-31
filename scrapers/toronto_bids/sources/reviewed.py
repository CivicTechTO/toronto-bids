"""Source and conflict checks shared by reviewed historical records."""

from dataclasses import astuple, fields
import hashlib
import re

from toronto_bids.models import BackgroundPdf
from toronto_bids.store import db


def verify_pdf(path, digest):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError(f"Reviewed PDF hash mismatch at {path}")


def verify_council_reports(conn, folder, ref, doc, files):
    """Match the complete City panel file set, including links awaiting indexing."""
    expected = dict(files)
    held = conn.execute("""
        SELECT url, sha256, kind, http_status, document_number FROM background_pdf
        WHERE reference=? OR document_number=?
    """, (ref, doc)).fetchall()
    if ({row[0] for row in held} != expected.keys() or len(held) != len(files)
            or any(digest not in (None, expected[url]) or kind != "bgrd" or status is not None or linked is not None
                   for url, digest, kind, status, linked in held)):
        raise ValueError(f"Conflicting City panel sources for {ref}")
    for url, digest in files:
        verify_pdf(folder / url.rsplit("/", 1)[1], digest)


def verified_reports(conn, folder, reports, source):
    """Stage signed-off PDFs only if the held bytes and any archive record agree."""
    for url, digest in reports.items():
        path = folder / (digest + ".pdf")
        verify_pdf(path, digest)
        held = conn.execute(
            "SELECT kind, sha256, http_status, document_number FROM background_pdf WHERE url=?", (url,)
        ).fetchone()
        if not held:
            yield BackgroundPdf(url, kind=source, sha256=digest, local_path=str(path))
        elif tuple(held) != (source, digest, None, None):
            raise ValueError(f"Conflicting {source} report at {url}")


def report_urls(*links):
    """Compare underlying documents while retaining the original page anchors in the archive."""
    return {url.strip().partition("#")[0] for url in links if url}


def report_references(conn, buyer):
    """Include the native key because some reviewed calls use their staff report as the reference."""
    for table, links in (
        ("agency_solicitation", "portal_url"),
        ("agency_award", "report_url, staff_report_url"),
        ("agency_bid", "report_url"),
    ):
        for ref, source, *urls in conn.execute(
            f"SELECT native_ref, source, {links} FROM {table} WHERE buyer_id=?", (buyer,)
        ):
            yield table, ref, source, report_urls(ref, *urls)


def check_report_aliases(conn, buyer, refs, reports, reviewed_source):
    """Do not double count the same report under different procurement keys."""
    for table, ref, source, urls in report_references(conn, buyer):
        if ref in refs:
            continue  # import_agency_rows checks all fields on the reviewed keys.
        if source == reviewed_source or not urls.isdisjoint(reports):
            raise ValueError(f"Conflicting {reviewed_source} reference {ref} in {table}")


def remove_orphan(conn, buyer_id, source, ref, url, digest):
    """Retire a reviewed derived key only when its original PDF is present and nothing uses the key."""
    conn.execute(
        """DELETE FROM agency_solicitation AS s
           WHERE s.buyer_id=? AND s.source=? AND s.native_ref=?
             AND EXISTS (SELECT 1 FROM background_pdf WHERE url=? AND sha256=? AND http_status IS NULL)
             AND NOT EXISTS (SELECT 1 FROM agency_bid
                             WHERE buyer_id=s.buyer_id AND native_ref=s.native_ref)
             AND NOT EXISTS (SELECT 1 FROM agency_award
                             WHERE buyer_id=s.buyer_id AND native_ref=s.native_ref)""",
        (buyer_id, source, ref, url, digest),
    )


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


def retire_empty_meetings(conn, buyer_id, source, committee):
    """Earlier imports mistook whole TMMIS meetings for awarded procurements."""
    candidates = conn.execute(
        """SELECT native_ref, title FROM agency_solicitation
           WHERE buyer_id=? AND source=? AND status='awarded'
             AND posted_date IS NULL AND closing_date IS NULL AND portal_url IS NULL""",
        (buyer_id, source),
    ).fetchall()
    for ref, title in candidates:
        if not re.fullmatch(rf"20\d{{2}}\.{committee}[1-9]\d*", ref):
            continue  # A specific agenda item like 2018.ZB24.4 is a valid reference.
        folder = f"https://www.toronto.ca/legdocs/mmis/{ref[:4]}/{committee.lower()}/bgrd/"
        reports = conn.execute(
            """SELECT url, sha256, text FROM background_pdf
               WHERE reference=? AND kind='agency_board' AND http_status IS NULL
                 AND url LIKE ? AND sha256 IS NOT NULL AND text IS NOT NULL""",
            (ref, folder + "backgroundfile-%.pdf"),
        )
        # Require an archived meeting report and match any recorded title.
        fragment = " ".join((title or "").casefold().split())
        for url, digest, text in reports:
            if not fragment or fragment in " ".join(text.casefold().split()):
                remove_orphan(conn, buyer_id, source, ref, url, digest)
                break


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

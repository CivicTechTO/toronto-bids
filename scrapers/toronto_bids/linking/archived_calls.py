"""Match held panel submissions to the City's archived call and award notices."""

from collections import Counter
from dataclasses import astuple, fields
import hashlib
from importlib import resources
from pathlib import Path
import tomllib

from toronto_bids.models import Bid

METHOD = "archived_call_notice"


def manifest():
    source = resources.files("toronto_bids.data").joinpath("archived_calls.toml")
    return tomllib.loads(source.read_text(encoding="utf-8"))


def _matches(conn, ref, call, report):
    """Check both ends of the link, including the complete original bidder list."""
    target = call["document_number"]
    panel = call.get("panel_number")
    if not conn.execute("""
        SELECT 1 FROM solicitation
        WHERE document_number=? AND odata_id=? AND source='odata' AND status='Awarded'
          AND rfx_type=? AND division=? AND issue_date=? AND submission_deadline=?
          AND NOT EXISTS (SELECT 1 FROM solicitation WHERE document_number=?)
    """, (target, call["odata_id"], call["rfx_type"], call["division"], call["issue_date"],
          call["submission_deadline"], panel)).fetchone():
        return False
    awards = conn.execute("""
        SELECT supplier_name_raw, award_amount, award_amount_numeric, award_date
        FROM award WHERE document_number=? AND source='odata'
    """, (target,))
    if list(map(tuple, awards)) != [
        (call["supplier_name_raw"], call["award_amount"], float(call["award_amount"]), call["award_date"])
    ]:
        return False

    # The public archive retains these three report URLs without the PDF bytes.
    # The import verifies the PDFs separately. Reject a later, different version.
    reports = conn.execute("""
        SELECT c.title, p.url, p.sha256, p.http_status, p.document_number
        FROM council_item c JOIN background_pdf p USING (reference)
        WHERE c.reference=? AND p.kind='bgrd'
    """, (ref,)).fetchall()
    if len(reports) != 1:
        return False
    title, url, digest, error, document = reports[0]
    if (title != call["title"] or url != report["url"] or digest not in (None, report["sha256"])
            or error is not None or document is not None):
        return False

    columns = ", ".join(f.name for f in fields(Bid))
    held = conn.execute(f"""
        SELECT {columns} FROM bid WHERE reference=? OR document_number IN (?, ?)
    """, (ref, target, panel))
    expected = [
        Bid(name, reference=ref, document_number=panel, bid_price=price[0] if price else None,
            price_header=call.get("price_header"), source="bid_award_panel")
        for name, *price in call["bids"]
    ]
    return Counter(map(tuple, held)) == Counter(map(astuple, expected))


def _links(conn, ref, call):
    return list(map(tuple, conn.execute("""
        SELECT reference, document_number, method FROM solicitation_link
        WHERE reference=? OR document_number IN (?, ?)
    """, (ref, call["document_number"], call.get("panel_number")))))


def verified_links(conn):
    """Suspend a previously reviewed link if its records have since diverged."""
    active = dict(conn.execute("SELECT reference,document_number FROM solicitation_link WHERE method=?", (METHOD,)))
    if not active:
        return
    data = manifest()
    for ref, target in active.items():
        call = data["calls"].get(ref)
        if (call and target == call["document_number"]
                and _links(conn, ref, call) == [(ref, target, METHOD)]
                and _matches(conn, ref, call, data["files"][call["report"]])):
            yield ref, target


def import_links(conn, data_dir):
    """Validate all supporting sources before recording any reference. No result rows change."""
    folder = Path(data_dir) / "documents/archived_calls"
    data = manifest()
    for filename, evidence in data["files"].items():
        with (folder / filename).open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != evidence["sha256"]:
                raise ValueError(f"Archived City notice hash mismatch at {filename}")

    additions = []
    for ref, call in data["calls"].items():
        link = (ref, call["document_number"], METHOD)
        existing = _links(conn, ref, call)
        if existing not in ([], [link]) or not _matches(conn, ref, call, data["files"][call["report"]]):
            raise ValueError(f"Conflicting archived City call at {ref}")
        if not existing:
            additions.append(link)
    conn.executemany("INSERT INTO solicitation_link (reference,document_number,method) VALUES (?,?,?)", additions)
    return {"solicitation_link": len(additions)}

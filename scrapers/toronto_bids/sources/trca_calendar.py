"""Reconcile public eSCRIBE meeting calendars with archived minutes and supplements."""

from contextlib import closing
import hashlib
import json
import re
import sqlite3

from toronto_bids.sources import trca_board

# Two March 2022 meetings link their own minutes as supplements. A draft
# under another meeting (e.g. 8729) cannot count as that meeting's minutes.
_SUPPLEMENTARY_MINUTES = {
    8657: ("939024da-10ec-4dff-98fa-98ad9eecec1e", "2022-03-11", "Executive Committee",
           "March 11, 2022 Executive Committee Minutes"),
    9554: ("b842711e-d289-4199-982a-c3b358eaf51b", "2022-03-22",
           "Partners in Project Green Executive Management Committee",
           "Partners in Project Green Committee Minutes March 22, 2022"),
}


def _document(conn, folder, number):
    url = trca_board._absolute(f"FileStream.ashx?DocumentId={number}")
    rows = conn.execute("""
        SELECT kind,sha256,http_status,text
        FROM background_pdf WHERE url=? COLLATE NOCASE
    """, (url,)).fetchall()
    if not rows:
        return "not_indexed", None
    if len(rows) != 1:
        return "conflict", None
    kind, digest, status, text = rows[0]
    if kind not in ("agency_board", "trca_minutes", "trca_minutes_attachment") or status is not None:
        return "unavailable", None
    if not digest or not re.fullmatch("[0-9a-f]{64}", digest):
        return "invalid_digest", None
    path = folder / (digest + ".pdf")
    if not path.is_file() or path.is_symlink():
        return "missing_file", digest
    with path.open("rb") as handle:
        if handle.read(5) != b"%PDF-":
            return "invalid_pdf", digest
        handle.seek(0)
        if hashlib.file_digest(handle, "sha256").hexdigest() != digest:
            return "changed_file", digest
    return ("verified" if isinstance(text, str) and text.strip() else "missing_transcript"), digest


def _load(path):
    raw = path.read_bytes()
    match = re.fullmatch(r"(?:calendar-)?([0-9]{4})", path.stem)
    year = int(match[1]) if match else None
    entries = trca_board.calendar_entries(json.loads(raw), year=year)
    return entries, dict(file=path.name, sha256=hashlib.sha256(raw).hexdigest(), meetings=len(entries))


def verify(calendars, database, folder, *, compare=()):
    """Report the exact calendars and all available minutes, including packet-only meetings."""
    report = {"calendars": [], "meetings": 0, "without_minutes": [], "documents": []}
    seen = set()
    meetings = []
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        for path in calendars:
            entries, source = _load(path)
            meetings.extend(entries)
            report["calendars"].append(source)
            for meeting in entries:
                mid = meeting["ID"]
                if mid in seen:
                    raise ValueError(f"Duplicate meeting in {path.name}")
                seen.add(mid)
                start = trca_board.meeting_start(meeting)
                detail = dict(meeting_id=mid, date=start.date().isoformat(), name=meeting["MeetingName"])
                standalone, packets, extras = trca_board.calendar_pdfs(meeting)
                minutes = standalone or packets
                has_minutes = bool(minutes)
                for link in standalone + packets + extras:
                    number = trca_board._trca_document_id(trca_board._absolute(link["Url"]))
                    if link in packets and standalone:
                        continue
                    supplementary = (link["Type"] == "AdditionalDocuments" and _SUPPLEMENTARY_MINUTES.get(number)
                                     == (mid, detail["date"], detail["name"], link.get("Title")))
                    has_minutes |= supplementary
                    state, digest = _document(conn, folder, number)
                    report["documents"].append(dict(detail, id=number, type=link["Type"], title=link.get("Title"),
                                                    supplementary_minutes=supplementary, sha256=digest, state=state))
                if not has_minutes:
                    report["without_minutes"].append(detail)
    for earlier in compare:
        entries, source = _load(earlier)
        trca_board.check_calendar_coverage(entries, meetings)
        report.setdefault("compared_with", []).append(source)
    report["meetings"] = len(seen)
    report["verified"] = (bool(seen) and all(item["meetings"] for item in report["calendars"])
                          and not report["without_minutes"]
                          and all(doc["state"] == "verified" for doc in report["documents"]))
    return report

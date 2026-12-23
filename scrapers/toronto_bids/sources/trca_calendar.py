"""Reconcile public eSCRIBE meeting calendars with archived minutes and supplements."""

from collections import defaultdict
from contextlib import closing
from datetime import date
from functools import partial
import hashlib
import json
import re
import sqlite3
import subprocess

from toronto_bids.sources import trca_board, trca_meeting_pages

# Two March 2022 meetings link their own minutes as supplements. A draft
# under another meeting (e.g. 8729) cannot count as that meeting's minutes.
_SUPPLEMENTARY_MINUTES = {
    8657: ("939024da-10ec-4dff-98fa-98ad9eecec1e", "2022-03-11", "Executive Committee",
           "March 11, 2022 Executive Committee Minutes"),
    9554: ("b842711e-d289-4199-982a-c3b358eaf51b", "2022-03-22",
           "Partners in Project Green Executive Management Committee",
           "Partners in Project Green Committee Minutes March 22, 2022"),
}


def _document(conn, folder, number, *, index_only=False):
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
    if index_only:
        return "indexed", digest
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


_MONTHS = ("January", "February", "March", "April", "May", "June",
           "July", "August", "September", "October", "November", "December")
_DATE = re.compile(r"\b(" + "|".join(_MONTHS) + r") (\d{1,2})(?:st|nd|rd|th)?[.,]? (\d{4})\b", re.I)


def _first_page(path):
    """Read just the opening of the verified file, independently of the saved transcript."""
    try:
        return subprocess.check_output(
            ["pdftotext", "-layout", "-f", "1", "-l", "1", "-enc", "UTF-8", str(path), "-"],
            stderr=subprocess.PIPE, timeout=30).decode()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None


def _minutes_date(path, expected):
    page = _first_page(path)
    if page is None:
        return None, "unreadable"
    # A later resolution often gives the date of the *previous* meeting.
    opening = re.split(r"\b(?:(?:approval|adoption|confirmation) of|minutes of|previous|prior|"
                       r"last meeting|pursuant to)\b", " ".join(page.split()), maxsplit=1, flags=re.I)[0]
    headings = []
    if re.match(r"Date: |(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), ", opening, re.I):
        headings.append(re.split(r"\b(?:present|absent|attendance|call to order)\b",
                                 opening, maxsplit=1, flags=re.I)[0])
    held = re.search(r"\bwas held\b", opening, re.I)
    if held:
        # Some minutes print a full stop in place of the comma after the day.
        sentence = re.sub(r"(\d)\. (\d{4})\b", r"\1, \2", opening[held.end():])
        headings.append(sentence.split(". ")[0])
    dates = set()
    for heading in headings:
        if "??" in heading or re.search(r"\b20\d\?", heading):
            return None, "placeholder"
        for month, day, year in _DATE.findall(heading):
            try:
                dates.add(date(int(year), _MONTHS.index(month.title()) + 1, int(day)).isoformat())
            except ValueError:
                return None, "invalid"
    if not dates:
        return None, "undated"
    if len(dates) > 1:
        return None, "ambiguous"
    printed, = dates
    return printed, "match" if printed == expected else "mismatch"


def _review_minutes(documents, other_packets, folder):
    minutes = [d for d in documents if d["type"] != "AdditionalDocuments" or d["supplementary_minutes"]]
    minutes.extend(other_packets)
    by_id, by_hash = defaultdict(set), defaultdict(set)
    for item in minutes:
        by_id[item["id"]].add(item["meeting_id"])
        if item["sha256"]:
            by_hash[item["sha256"]].add(item["meeting_id"])
    for item in minutes:
        owners = by_id[item["id"]] | by_hash.get(item["sha256"], set())
        item["shared_with"] = sorted(owners - {item["meeting_id"]})
        if item.get("state") == "verified":
            path = folder / (item["sha256"] + ".pdf")
            item["minutes_date"], item["date_check"] = _minutes_date(path, item["date"])


def _meeting_detail(meeting):
    return dict(meeting_id=meeting["ID"], date=trca_board.meeting_start(meeting).date().isoformat(),
                name=meeting["MeetingName"])


def verify(calendars, database, folder, *, compare=(), attachments_dir=None, compare_attachments_dir=None):
    """Report the exact calendars and all available minutes, including packet-only meetings."""
    report = {"calendars": [], "meetings": 0, "without_minutes": [], "documents": []}
    seen = {}
    report["meeting_changes"] = []
    other_packets = []
    meetings = []
    baseline = [_load(path) for path in compare]
    if compare_attachments_dir is not None and (attachments_dir is None or not baseline):
        raise ValueError("--compare-attachments-dir requires --attachments-dir and --compare")
    if compare_attachments_dir is not None and attachments_dir.resolve() == compare_attachments_dir.resolve():
        raise ValueError("Use different directories for earlier and later attachment pages")
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        for path in calendars:
            entries, source = _load(path)
            meetings.extend(entries)
            report["calendars"].append(source)
            for meeting in entries:
                mid = meeting["ID"]
                if mid in seen:
                    raise ValueError(f"Duplicate meeting in {path.name}")
                detail = _meeting_detail(meeting)
                seen[mid] = detail
                standalone, packets, extras = trca_board.calendar_pdfs(meeting)
                minutes = standalone or packets
                has_minutes = bool(minutes)
                for link in standalone + packets + extras:
                    number = trca_board._trca_document_id(trca_board._absolute(link["Url"]))
                    if link in packets and standalone:
                        # The short minutes take precedence for file checks. A
                        # separate meeting still cannot claim this packet.
                        _, digest = _document(conn, folder, number, index_only=True)
                        other_packets.append(dict(detail, id=number, sha256=digest))
                        continue
                    supplementary = (link["Type"] == "AdditionalDocuments" and _SUPPLEMENTARY_MINUTES.get(number)
                                     == (mid, detail["date"], detail["name"], link.get("Title")))
                    has_minutes |= supplementary
                    state, digest = _document(conn, folder, number)
                    report["documents"].append(dict(detail, id=number, type=link["Type"], title=link.get("Title"),
                                                    supplementary_minutes=supplementary, sha256=digest, state=state))
                if not has_minutes:
                    report["without_minutes"].append(detail)
        if attachments_dir is not None:
            earlier = [m for entries, _ in baseline for m in entries]
            report["attachments"] = trca_meeting_pages.verify(
                meetings, attachments_dir, partial(_document, conn, folder),
                earlier=earlier, earlier_folder=compare_attachments_dir,
            )
    for entries, source in baseline:
        trca_board.check_calendar_coverage(entries, meetings)
        for prior in entries:
            before = _meeting_detail(prior)
            after = seen[prior["ID"]]
            if before != after:
                report["meeting_changes"].append(dict(file=source["file"], meeting_id=prior["ID"],
                                                       before=before, after=after))
        report.setdefault("compared_with", []).append(source)
    _review_minutes(report["documents"], other_packets, folder)
    report["shared_packets"] = [p for p in other_packets if p["shared_with"]]
    report["meetings"] = len(seen)
    report["verified"] = (bool(seen) and all(item["meetings"] for item in report["calendars"])
                          and (attachments_dir is None or report["attachments"]["verified"])
                          and not report["without_minutes"] and not report["meeting_changes"] and not report["shared_packets"]
                          and all(doc["state"] == "verified" and not doc.get("shared_with")
                                  and doc.get("date_check", "match") == "match" for doc in report["documents"]))
    return report

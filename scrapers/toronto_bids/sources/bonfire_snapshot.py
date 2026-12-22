"""Check a saved Bonfire listing capture against the buyer profile and an optional release."""

from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import re
import sqlite3

from toronto_bids import config
from toronto_bids.sources import bonfire


FIELDS = ("native_ref", "title", "status", "posted_date", "closing_date", "buyer_label", "result_notice")


@dataclass(frozen=True)
class Response:
    manifest: str
    capture: str | None
    at: datetime
    url: str
    status: int
    digest: str
    retry_after: str | None

    def content(self, folder):
        data = (folder / (self.digest + ".bin")).read_bytes()
        if hashlib.sha256(data).hexdigest() != self.digest:
            raise ValueError(f"Bonfire response hash differs for {self.manifest}")
        return data


def _read(folder):
    for path in sorted(folder.glob("*.json")):
        if not re.fullmatch("[0-9a-f]{64}", path.stem):
            continue
        raw = path.read_bytes().removesuffix(b"\n")
        if hashlib.sha256(raw).hexdigest() != path.stem:
            raise ValueError(f"Invalid Bonfire manifest {path.name}")
        entry = json.loads(raw, object_pairs_hook=bonfire._unique_object)
        at = datetime.fromisoformat(entry["captured_at"])
        retry_after = entry.get("retry_after")
        if (retry_after is not None and not isinstance(retry_after, str)
                or at.tzinfo is None or type(entry["status"]) is not int or not isinstance(entry["url"], str)
                or not re.fullmatch("[0-9a-f]{64}", entry["sha256"])
                or "capture_id" in entry and not re.fullmatch("[0-9a-f]{32}", entry["capture_id"])):
            raise ValueError(f"Invalid Bonfire observation {path.name}")
        yield Response(path.stem, entry.get("capture_id"), at.astimezone(UTC), entry["url"],
                       entry["status"], entry["sha256"], retry_after)


def _database(path, slug, rows):
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        stored = {url: tuple(fields) for url, *fields in conn.execute("""
            SELECT portal_url, native_ref, title, status, posted_date, closing_date, buyer_label, result_notice
            FROM portal_listing p JOIN buyer b ON b.id=p.buyer_id
            WHERE b.slug=? AND p.source='bonfire'
        """, (slug,))}
    for url, row in rows.items():
        if url not in stored:
            raise ValueError(f"Database listing missing at {url}")
        different = [key for key, value in zip(FIELDS, stored[url], strict=True) if getattr(row, key) != value]
        if different:
            raise ValueError(f"Database listing differs at {url} ({', '.join(different)})")
    return len(stored) - len(rows)


def _recorded_run(folder, group, urls):
    if {r.url for r in group} != set(urls):
        raise ValueError("Bonfire capture is incomplete or contains foreign responses")
    ordered = []
    for url in urls:
        replies = [r for r in group if r.url == url]
        successful = [r for r in replies if r.status == 200]
        if len(successful) != 1 or len(replies) > bonfire.LISTING_RETRIES + 1:
            raise ValueError("Missing or duplicate success or too many Bonfire retries")
        completed, = successful
        failures = sorted((r for r in replies if r.status != 200), key=lambda r: r.at)
        attempts = [*failures, completed]
        if ordered and attempts[0].at < ordered[-1].at:
            raise ValueError("Bonfire capture timestamps are out of sequence")
        for failure, following in zip(failures, attempts[1:], strict=True):
            delay = bonfire.listing_retry_delay(failure.status, failure.retry_after, failure.at)
            if (delay is None or delay > bonfire.MAX_RETRY_WAIT
                    or (following.at - failure.at).total_seconds() < delay):
                raise ValueError("Unexpected or deferred Bonfire retry")
            failure.content(folder)
        ordered.append(completed)
    return ordered, min(r.at for r in group)


def _sequence(folder, records, landing, urls):
    """Older manifests have no run ID. Only accept consecutive observations before the next landing."""
    if landing.capture:
        return _recorded_run(folder, [r for r in records if r.capture == landing.capture], urls)

    boundary = min((r.at for r in records if r.url == landing.url and r.at > landing.at), default=None)
    group = []
    for r in sorted(records, key=lambda r: r.at):
        if r.at < landing.at or r.at.date() != landing.at.date():
            continue
        if boundary and r.at >= boundary:
            break
        if r.capture or r.status != 200 or group and r.at == group[-1].at:
            raise ValueError("Mixed or ambiguous Bonfire observations")
        group.append(r)
    if [r.url for r in group] != urls:
        raise ValueError("Incomplete or out-of-order Bonfire observation sequence")
    return group, landing.at


def _snapshot(folder, portal, records, on, database=None):
    base = portal["portal_url"].rstrip("/")
    landings = [r for r in records if r.url == base + bonfire.LANDING and r.status == 200
                and on in (r.manifest, r.at.date().isoformat())]
    if len(landings) != 1:
        choices = ", ".join(r.manifest for r in landings)
        raise ValueError(f"Select one Bonfire landing response by UTC date or manifest hash. Matches: {choices or 'none'}")
    landing, = landings
    sections = bonfire.listing_sections(landing.content(folder), portal)
    urls = [landing.url, *(base + bonfire.SECTIONS[key] for key in sections)]
    ordered, started = _sequence(folder, records, landing, urls)
    batches = [bonfire.parse_section(r.content(folder)) for r in ordered[1:]]
    at = ordered[-1].at
    rows, unrecognized = bonfire.listing_rows(portal, batches, 0, at)
    report = {
        "buyer": folder.name, "started_utc": started.isoformat(), "captured_utc": at.isoformat(),
        "grouping": "capture_id" if landing.capture else "legacy_sequence",
        "manifests": {key: r.manifest for key, r in zip(("landing", *sections), ordered, strict=True)},
        "sections": list(sections), "listings": len(rows),
        "references": len({r.native_ref for r in rows.values() if r.native_ref}),
        "buyer_labels": dict(Counter(r.buyer_label for r in rows.values() if r.buyer_label)),
        "unrecognized_departments": unrecognized,
        "unlabelled": sum(r.buyer_label is None for r in rows.values()),
        "statuses": dict(Counter(r.status for r in rows.values())),
        "result_notices": dict(Counter(r.result_notice or "unspecified" for r in rows.values())),
    }
    if database is not None:
        report["database_only"] = _database(database, folder.name, rows)
    fields = {url: {key: getattr(row, key) for key in FIELDS} for url, row in rows.items()}
    for url, department in unrecognized.items():
        fields[url]["unrecognized_department"] = department
    return report, fields


def verify_snapshot(folder, on, database=None, *, compare=None):
    """Compare verified captures of one profile. Only the later one must agree with the saved release."""
    folder = Path(folder)
    portal = next((p for p in config.BONFIRE_PORTALS if p["slug"] == folder.name), None)
    if portal is None:
        raise ValueError("Expected the archive directory for one configured Bonfire buyer")
    records = list(_read(folder))
    report, current = _snapshot(folder, portal, records, on, database)
    if compare is None:
        return report
    baseline, previous = _snapshot(folder, portal, records, compare)
    if datetime.fromisoformat(baseline["captured_utc"]) >= datetime.fromisoformat(report["started_utc"]):
        raise ValueError("The comparison must be an earlier, non-overlapping capture")

    # Printed references can repeat. A different opportunity URL remains a different listing.
    changed = {}
    for url in sorted(previous.keys() & current.keys()):
        if previous[url] == current[url]:
            continue
        changed[url] = {}
        for key in (*FIELDS, "unrecognized_department"):
            old, new = previous[url].get(key), current[url].get(key)
            if old != new:
                changed[url][key] = {"before": old, "after": new}
    added = {url: current[url] for url in sorted(current.keys() - previous.keys())}
    removed = {url: previous[url] for url in sorted(previous.keys() - current.keys())}
    return {**report, "baseline": baseline, "added": added, "removed": removed, "changed": changed}

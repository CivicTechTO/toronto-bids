"""Fill missing listing labels and result indicators from archived public responses."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import parse_qs
import warnings

from toronto_bids import config
from toronto_bids.sources import bonfire, merx


def _responses(root):
    for path in root.glob("*.json"):
        if not re.fullmatch("[0-9a-f]{64}", path.stem):
            continue  # Exclude MERX capture summaries.
        raw = path.read_bytes().removesuffix(b"\n")
        if hashlib.sha256(raw).hexdigest() != path.stem:
            raise ValueError(f"Invalid portal response manifest: {path.name}")
        entry = json.loads(raw)
        if entry["status"] == 200:
            yield entry


def _content(root, url, digest):
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError(f"Invalid response hash for {url}")
    content = (root / (digest + ".bin")).read_bytes()
    if hashlib.sha256(content).hexdigest() != digest:
        raise ValueError(f"Archived response hash mismatch for {url}")
    return content


def _held(root, urls, entries=None):
    """Most recent successful response per requested URL, using the archive's content hashes."""
    latest = {}
    for entry in _responses(root) if entries is None else entries:
        url = entry["url"].split("?", 1)[0]
        if url not in urls:
            continue
        at = datetime.fromisoformat(entry["captured_at"])
        # A timestamp tie must not let directory iteration choose a different
        # record. A later observation supersedes even a conflicting older pair.
        if url not in latest or at > latest[url][0]:
            latest[url] = at, {entry["sha256"]}
        elif at == latest[url][0]:
            latest[url][1].add(entry["sha256"])
    for url, (at, digests) in sorted(latest.items()):
        if len(digests) != 1:
            raise ValueError(f"Conflicting portal responses at {at} for {url}")
        digest, = digests
        yield url, at, _content(root, url, digest)


def _merx_indexes(root, portal, buyer_id, entries):
    """An older notice can leave the first page while the URL stays the same."""
    base = portal["portal_url"] + "/solicitations/"
    sections = {base + merx.SECTIONS[s][0]: s for s in ("results", "awarded")}
    seen = set()
    for entry in entries:
        url, _, query = entry["url"].partition("?")
        section = sections.get(url)
        if not section or parse_qs(query, keep_blank_values=True).get("selectedContent") != ["BUYER"]:
            continue
        key = (section, entry["sha256"])
        if key in seen:
            continue
        seen.add(key)
        content = _content(root, url, entry["sha256"])
        if not content:
            continue  # MERX archives empty HTTP attempts before retrying.
        page = merx.parse_page(content, portal, section, buyer_id)
        yield from page["listings"].values()


def _merx(root, portal, urls, entries):
    for url in urls:
        if "/public/supplier/interception/" in url:
            merx.notice_identity(url, profile_url=portal["portal_url"])
            yield url, None, "legacy_gated"
    for url, _, content in _held(root, urls, entries):
        if "/public/supplier/interception/" in url:
            continue
        try:
            _, owner, notice, _ = merx.detail_metadata(
                content, merx.notice_identity(url, profile_url=portal["portal_url"]),
                owner_labels=portal.get("owner_labels", ()), expected_issuer=portal["body"]
            )
        except merx.NoticeScopeError as exc:
            warnings.warn(f"Skipping {portal['slug']} notice {url}: {exc}", stacklevel=2)
            continue
        yield url, owner, notice


def _bonfire(root, portal, buyer_id):
    base = portal["portal_url"].rstrip("/")
    sections = ("open",) if portal.get("open_only") else ("open", "past")
    urls = {base + bonfire.SECTIONS[key] for key in sections}
    # A project can move between sections. Use the most recent observation.
    by_url = {}
    for _, at, content in _held(root, urls):
        projects, payload = bonfire.parse_section(content)
        seen = set()
        for record in projects:
            row = bonfire._listing(record, payload, base, buyer_id, at,
                                   department_labels=portal.get("department_labels", ()))
            if row.portal_url in seen:
                raise ValueError("Bonfire repeated project within one collection")
            seen.add(row.portal_url)
            previous = by_url.get(row.portal_url)
            if previous is None or at > previous[0]:
                by_url[row.portal_url] = at, row
            elif at == previous[0] and (
                row.buyer_label != previous[1].buyer_label or row.result_notice != previous[1].result_notice
            ):
                raise ValueError(f"Conflicting Bonfire sections at {at} for {row.portal_url}")
    for _, row in by_url.values():
        yield row.portal_url, row.buyer_label, row.result_notice


def backfill(conn, *, data_dir=None):
    """Update only missing fields on exact buyer/source/URL matches. Keep observation dates."""
    root = Path(data_dir or config.DATA_DIR) / "agencies"
    changes = {}
    for source, portals in (("merx", config.MERX_PORTALS), ("bonfire", config.BONFIRE_PORTALS)):
        for portal in portals:
            slug = portal["slug"]
            if not portal["enabled"] or not portal.get("permission"):
                continue
            rows = {r["portal_url"]: r for r in conn.execute(
                """SELECT p.id, p.buyer_id, p.portal_url, p.buyer_label, p.result_notice
                   FROM portal_listing p JOIN buyer b ON p.buyer_id=b.id
                   WHERE b.slug=? AND p.source=?""", (slug, source)
            )}
            if not rows:
                continue
            folder = root / source / slug
            buyer_id = next(iter(rows.values()))["buyer_id"]
            if source == "merx":
                entries = list(_responses(folder))
                observed = _merx(folder, portal, rows, entries)
            else:
                observed = _bonfire(folder, portal, buyer_id)
            updates = []
            for url, label, notice in observed:
                row = rows.get(url)
                if row and ((label and not row["buyer_label"]) or (notice and not row["result_notice"])):
                    updates.append((label, notice, buyer_id, source, url))
            with conn:
                conn.executemany(
                    """UPDATE portal_listing SET buyer_label=coalesce(nullif(buyer_label, ''), ?, buyer_label),
                              result_notice=coalesce(nullif(result_notice, ''), ?, result_notice)
                       WHERE buyer_id=? AND source=? AND portal_url=?""", updates
                )
                changed = {u[-1] for u in updates}
                if source == "merx":
                    listings = _merx_indexes(folder, portal, buyer_id, entries)
                    changed.update(merx.store_publications(conn, buyer_id, listings))
            changes[f"{source}:{slug}"] = len(changed)
    return changes

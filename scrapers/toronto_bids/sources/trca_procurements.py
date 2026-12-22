"""Complete TRCA's reviewed 2019–23 procurement tables without pricing the bids."""

from functools import cache
import hashlib
from importlib import resources
import json
import tomllib

from toronto_bids.extract import cached_contracts
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation
from toronto_bids.sources.reviewed import retire_empty_alias
from toronto_bids.sources.trca_annual import SCHEDULES
from toronto_bids.store.db import RETRYABLE_PDF


@cache
def register():
    path = resources.files("toronto_bids.data").joinpath("trca_procurements.toml")
    return tomllib.loads(path.read_text(encoding="utf-8"))


def response_digest(contracts):
    """Bind omissions to the ordered extractions that were compared to the published rows."""
    payload = json.dumps(contracts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def _urls(primary):
    for first, second, _ in SCHEDULES:
        if primary == first:
            return first, second
    return (primary,)


def _references(documents, link):
    doc, ref, name, value, date = link
    primary, sha = documents[str(doc)]
    for url in _urls(primary):
        key = url + ref if ref.startswith("#") else ref
        yield key, url, sha, name, value, date or None


def _verified(conn, summary, urls, digest, current):
    """Accept the first available copy. Both copies use the same extraction cache."""
    for url in urls:
        if url not in current:
            continue
        row = current[url]
        report = conn.execute(
            "SELECT text FROM background_pdf WHERE url=? AND kind='agency_board' AND http_status IS NULL", (url,)
        ).fetchone()
        if not report or not report[0]:
            # A partial archive may contain only the extraction. It cannot
            # support additions or revoke previously reviewed positions.
            if conn.execute("""
                SELECT 1 FROM agency_award WHERE source='trca_board' AND native_ref LIKE ?
            """, (urls[0] + "#page=%&row=%",)).fetchone():
                raise RuntimeError(f"Missing TRCA procurement summary text at {url}")
            continue
        if (row["sha256"] != digest or hashlib.sha256(report[0].encode()).hexdigest() != summary["text_sha256"]
                or response_digest(cached_contracts(row)) != summary["response_sha256"]):
            raise RuntimeError(f"Changed TRCA procurement summary or extraction at {url}")
        return url
    return None


def _retained(conn, buyer, pending, table, column):
    if not pending:
        return set()
    return set(map(tuple, conn.execute(f"""
        SELECT native_ref, {column} FROM {table}
        WHERE buyer_id=? AND source='trca_board' AND report_url IN ({','.join('?' for _ in pending)})
    """, (buyer, *pending))))


def _prior_joins(conn, buyer, pending):
    """A pending original protects only bids already paired with its exact award."""
    if not pending:
        return set()
    return set(map(tuple, conn.execute(f"""
        SELECT a.native_ref, a.report_url, a.supplier_name_raw, a.award_amount, a.award_date,
               b.report_url, b.bidder_name_raw
        FROM agency_award a JOIN agency_bid b USING (buyer_id, native_ref, source)
        WHERE a.buyer_id=? AND a.source='trca_board' AND a.staff_report_url IS NULL
          AND a.lot IS NULL AND a.value_confidential=0 AND b.status='not_stated'
          AND b.bid_price IS NULL AND b.lot IS NULL AND b.result_stage IS NULL
          AND a.report_url IN ({','.join('?' for _ in pending)})
    """, (buyer, *pending))))


class Review:
    """The printed 'Awarded Bidder' and 'Contract Cost' columns support different facts."""

    def __init__(self, conn, buyer, rows, solicitations, bids, awards):
        self.unused = set()
        self.retired_bids = []
        self.retired_awards = []
        data = register()
        documents = data["documents"]
        current = {row["url"]: row for row in rows}
        urls = [url for primary, _ in documents.values() for url in _urls(primary)]
        reports = conn.execute(f"""
            SELECT url,sha256,http_status,{RETRYABLE_PDF} FROM background_pdf
            WHERE kind='agency_board' AND url IN ({','.join('?' for _ in urls)})
        """, urls).fetchall()
        active = {url: sha for url, sha, status, _ in reports if status is None and url in current}
        pending = {url for url, _, _, retry in reports if retry and url not in current}
        prior_joins = _prior_joins(conn, buyer, pending)
        prior_bids = _retained(conn, buyer, pending, "agency_bid", "bidder_name_raw")
        prior_costs = _retained(conn, buyer, pending, "agency_award", "supplier_name_raw")
        targets = {
            (a.native_ref, a.report_url, active.get(a.report_url), a.supplier_name_raw, a.award_amount, a.award_date)
            for a in awards if not (a.value_confidential or a.lot or a.staff_report_url)
        }
        existing = {b.native_ref for b in bids}
        for summary in data["summary"]:
            primary, expected = documents[str(summary["document"])]
            copies = _urls(primary)
            url = _verified(conn, summary, copies, expected, current)
            for page, index, selection, project, scope, name, cost, *links in summary["rows"]:
                if links:
                    # An exact award can come from a revision, the summary itself
                    # or a numbered Board decision. Never match on price alone.
                    claims = list(_references(documents, links[0]))
                    ref = next((claim[0] for claim in claims if claim in targets), None)
                    if not ref:
                        ref = next((key for key, source, _, supplier, amount, date in claims
                                    if (key, source, supplier, amount, date, url, name) in prior_joins), None)
                    if not ref:
                        self.retired_bids.extend((key, name, copy) for key, *_ in claims
                                                 for copy in copies if copy not in pending)
                        continue
                    if ref in existing:
                        continue
                else:
                    ref = f"{primary}#page={page}&row={index}"
                    title = f"{project} — {scope}" if scope else project
                    # A vendor-of-record row gives a single shared ceiling.
                    # Keep the appointees together without inventing an allocation.
                    names, amount = (name, None) if selection == "roster" else ([name], cost)
                    if not url:
                        self.unused.add((ref, title))
                        self.retired_awards.extend((ref, supplier, copy, amount)
                                                   for copy in copies if copy not in pending for supplier in names)
                    elif fresh := [supplier for supplier in names if (ref, supplier) not in prior_costs]:
                        solicitations.append(AgencySolicitation(buyer, ref, title, "awarded", source="trca_board"))
                        awards.extend(AgencyAward(buyer, ref, supplier, amount, report_url=url, source="trca_board")
                                      for supplier in fresh)
                if selection in ("limited", "roster"):
                    continue
                if url and (ref, name) not in prior_bids:
                    bids.append(AgencyBid(buyer, ref, name, report_url=url, source="trca_board", status="not_stated"))
                elif not url:
                    self.retired_bids.extend((ref, name, copy) for copy in copies if copy not in pending)

    def cleanup(self, conn, buyer, bids, awards):
        # No general sweep runs for an empty result set. Revoke only our own
        # positions and leave pending replacements and linked headings intact.
        if not bids:
            conn.executemany("""
                DELETE FROM agency_bid WHERE buyer_id=? AND source='trca_board'
                  AND native_ref=? AND bidder_name_raw=? AND report_url=?
                  AND bid_price IS NULL AND lot IS NULL AND result_stage IS NULL AND status='not_stated'
            """, ((buyer, *key) for key in self.retired_bids))
        if not awards:
            conn.executemany("""
                DELETE FROM agency_award WHERE buyer_id=? AND source='trca_board'
                  AND native_ref=? AND supplier_name_raw=? AND report_url=? AND award_amount IS ?
                  AND staff_report_url IS NULL AND award_date IS NULL AND lot IS NULL AND value_confidential=0
            """, ((buyer, *key) for key in self.retired_awards))
        if self.unused:
            aliases = conn.execute("""
                SELECT native_ref, title FROM agency_solicitation
                WHERE buyer_id=? AND source='trca_board' AND native_ref LIKE '%#page=%&row=%'
            """, (buyer,)).fetchall()
            for ref, title in aliases:
                if (ref, title) in self.unused:
                    retire_empty_alias(conn, buyer, "trca_board", ref, title)

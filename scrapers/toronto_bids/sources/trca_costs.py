"""Reconcile TRCA annual schedules with the original authorizations."""

from toronto_bids.extract import EXTRACTOR_VERSION, cached_contracts
from toronto_bids.linking.agency_reference import normalize_agency_reference
from toronto_bids.sources.reviewed import retire_empty_alias
from toronto_bids.sources.trca_annual import SCHEDULES, cost_register, schedule_rows
from toronto_bids.store.db import RETRYABLE_PDF


def _originals(conn, buyer_id, awards):
    # Include the separately imported minute books and any earlier fact
    # protected by the sweep while its primary document is being replaced.
    originals = set(map(tuple, conn.execute(f"""
        SELECT native_ref, report_url, award_date, supplier_name_raw, award_amount, lot FROM agency_award a
        WHERE buyer_id=? AND value_confidential=0 AND (
            source='trca_history' OR (source='trca_board' AND EXISTS (
                SELECT 1 FROM background_pdf p WHERE p.url=COALESCE(a.staff_report_url,a.report_url)
                  AND p.kind='agency_board' AND {RETRYABLE_PDF} AND NOT EXISTS (
                      SELECT 1 FROM extraction_cache e WHERE e.sha256=p.sha256 AND e.extractor_version=?
                  )
            ))
        )
    """, (buyer_id, EXTRACTOR_VERSION))))
    originals.update((a.native_ref, a.report_url, a.award_date, a.supplier_name_raw, a.award_amount, a.lot)
                     for a in awards if not a.value_confidential)
    return originals


def schedules(purchase):
    """Follow a reviewed group through each year and packet where the cost reappears."""
    yield from purchase["schedules"]
    if "individual" in purchase:
        key = purchase["individual"]
        group, = (group for group in cost_register()["individual"] if group["rows"][0][:2] == key)
        for n, pos, page, raw, title, name, amount, _ in group["rows"]:
            yield [n, pos, [page], raw, title, [[name, amount]]]


def _schedule_claims(row, contracts, schedule):
    _, position, _, raw, title, claims = schedule
    url = row["url"]
    if position > len(contracts) or not contracts[position - 1]:
        if any(c.get("title") == title and (c.get("reference") or "") == raw
               and any([a["supplier_name"], a.get("amount_raw") or ""] in claims
                       for a in c.get("awards", [])) for c in contracts):
            raise RuntimeError(f"Moved TRCA schedule at {url} position {position}")
        return
    entry = contracts[position - 1]
    reviewed = schedule_rows().get(url, {}).get(position)
    shared = reviewed if reviewed and not reviewed.individual else None
    actual = [(a["supplier_name"], a.get("amount_raw") or "") for a in entry.get("awards", [])
              if not a.get("value_confidential")]
    if ((entry.get("reference") or "") != raw or entry.get("title") != title
            or entry.get("decision_date") != (reviewed.date if reviewed else None)
            or (entry.get("bids") or []) != (reviewed.expected_bids() if reviewed else [])
            or any(entry.get(k) for k in ("posted_date", "closed_date", "award_date"))
            or any(actual.count(tuple(pair)) != 1 for pair in claims)):
        raise RuntimeError(f"Changed TRCA schedule at {url} position {position}")
    # A combined schedule can include other suppliers in the same slot.
    alias = normalize_agency_reference("trca", raw) or (url if len(contracts) == 1 else f"{url}#{position}")
    if shared and shared.joined:
        if tuple(map(tuple, claims)) != shared.claims:
            raise RuntimeError(f"Different TRCA roster at {url} position {position}")
        for name in shared.joined:
            yield (alias, url, name, None), title
    else:
        for name, value in claims:
            yield (alias, url, name, None if shared else value or None), title


class Review:
    """Match the exact authorized supplier set before retiring a repeated cost."""

    def __init__(self, conn, buyer_id, rows, awards, *, history_only=False):
        evidence = cost_register()
        documents = evidence["documents"]
        urls = [v[0] for v in documents.values()]
        verified = set(map(tuple, conn.execute(
            f"SELECT url,sha256,kind FROM background_pdf WHERE http_status IS NULL "
            f"AND url IN ({','.join('?' for _ in urls)})", urls,
        )))
        originals = _originals(conn, buyer_id, awards)
        active = {r["url"]: r for r in rows}
        decoded = {}
        self.repeated = {}
        self.winners = {}
        copies = {first: second for first, second, _ in SCHEDULES}
        for item in evidence["purchase"]:
            if history_only and not item.get("history"):
                continue
            doc, _, date, amount, names = item["original"]
            documents_to_check = [documents[str(doc)]]
            if "alternate" in item:
                documents_to_check.append(documents[str(item["alternate"][0])])
            sources = [(row[0], date or None) for row in documents_to_check if tuple(row) in verified]
            if "undated_summary" in item:
                summary = documents[str(item["undated_summary"][0])]
                if tuple(summary) in verified:
                    sources.append((summary[0], None))
            lots = item.get("lots", [item.get("term")] * len(names))
            if not sources:
                continue
            if item.get("provincial_arrangement"):
                # B132/19 authorizes use of Ontario's arrangement without
                # ordering any vehicles from the eight listed manufacturers.
                if names:
                    continue
            elif not names or not any(
                all((item["ref"], source, when, name, amount or None, lot) in originals
                    for name, lot in zip(names, lots, strict=True))
                for source, when in sources
            ):
                continue
            for schedule in schedules(item):
                first, sha, _ = documents[str(schedule[0])]
                for url in (first, copies.get(first)):
                    if url not in active:
                        continue
                    row = active[url]
                    if (url, sha, "agency_board") not in verified or row["sha256"] != sha:
                        raise RuntimeError(f"Changed TRCA schedule document at {url}")
                    if url not in decoded:
                        decoded[url] = cached_contracts(row)
                    claims = dict(_schedule_claims(row, decoded[url], schedule))
                    self.repeated.update(claims)
                    reviewed = schedule_rows().get(url, {}).get(schedule[1])
                    if reviewed and reviewed.cost_as_bid:
                        # The packet's winner may also appear in the full
                        # proposal list under a different printed spelling.
                        winner, = names
                        for ref, report, name, _ in claims:
                            self.winners[ref, report, name] = item["ref"], winner

    def filter_rows(self, solicitations, bids, awards):
        awards[:] = [
            a for a in awards if a.award_date or a.lot or a.staff_report_url or a.value_confidential
            or (a.native_ref, a.report_url, a.supplier_name_raw, a.award_amount) not in self.repeated
        ]
        if self.winners:
            submitted = {(b.native_ref, b.bidder_name_raw) for b in bids if b.status != "no_bid"}
            bids[:] = [
                b for b in bids if b.bid_price or b.lot or b.result_stage or b.status != "not_stated"
                or self.winners.get((b.native_ref, b.report_url, b.bidder_name_raw)) not in submitted
            ]
        remaining = {a.native_ref for a in awards} | {b.native_ref for b in bids}
        unused = {(key[0], title) for key, title in self.repeated.items() if key[0] not in remaining}
        solicitations[:] = [s for s in solicitations if (s.native_ref, s.title) not in unused]

    def cleanup(self, conn, buyer_id, *, remove_existing=False):
        if remove_existing:
            # Imports and partial archives with no remaining awards do not run
            # a general sweep. Delete only the corroborated rows in those paths.
            conn.executemany("""
                DELETE FROM agency_award AS a WHERE buyer_id=? AND source='trca_board'
                  AND native_ref=? AND report_url=? AND supplier_name_raw=? AND award_amount IS ?
                  AND staff_report_url IS NULL AND award_date IS NULL AND lot IS NULL AND value_confidential=0
                  AND EXISTS (
                      SELECT 1 FROM agency_solicitation s WHERE s.buyer_id=a.buyer_id
                        AND s.native_ref=a.native_ref AND s.source=a.source AND s.title=?
                        AND s.portal_url IS NULL AND s.posted_date IS NULL AND s.closing_date IS NULL
                  )
            """, ((buyer_id, *key, title) for key, title in self.repeated.items()))
        for alias, title in {(key[0], title) for key, title in self.repeated.items()}:
            retire_empty_alias(conn, buyer_id, "trca_board", alias, title)


def reconcile_import(conn, buyer_id):
    """Check annual recaps after a separately reviewed minute book becomes available."""
    data = cost_register()
    urls = {data["documents"][str(s[0])][0] for entry in data["purchase"]
            if entry.get("history") for s in entry["schedules"]}
    urls.update(second for first, second, _ in SCHEDULES if first in urls)
    rows = conn.execute(f"""
        SELECT p.url,p.sha256,e.result_json FROM background_pdf p JOIN extraction_cache e USING (sha256)
        WHERE p.kind='agency_board' AND p.http_status IS NULL AND e.extractor_version=?
          AND p.url IN ({','.join('?' for _ in urls)})
    """, (EXTRACTOR_VERSION, *urls))
    Review(conn, buyer_id, rows, [], history_only=True).cleanup(conn, buyer_id, remove_existing=True)

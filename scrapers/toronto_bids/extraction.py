"""Orchestrate corpus PDF extraction, classifier gating, caching, and store backfill."""

import copy
from functools import partial
import json

import httpx

from toronto_bids.batch_extraction import ExtractionPending
from toronto_bids.extract import EXTRACTOR_VERSION, cached_contracts, validate_extraction
from toronto_bids.store.db import RETRYABLE_PDF, get_extraction, is_extracted, mark_extracted

CORPORA = {
    "ttc_tmmis": "kind='agency_board' AND url LIKE '%/legdocs/mmis/%/ttc/%'",
    "trca": "kind='agency_board' AND url LIKE '%escribemeetings%'",
    "ep": "kind='agency_board' AND url LIKE '%/ep/%'",
    "zoo": "kind='agency_board' AND url LIKE '%/zb/%'",
    "tpa": "kind='agency_board' AND url LIKE '%/pa/%'",
    "tchc": "kind='agency_board' AND url LIKE '%torontohousing.ca%'",
    "tpl": "kind='agency_board' AND url LIKE '%bibliocms.com/wp-content/uploads/sites/164/%'",
    "tpsb": "kind='agency_board' AND url LIKE '%tpsb.ca%'",
    "award_summary": "kind='award_summary'",
    "committee": "kind='committee_award'",
}

_CORPUS_SOURCE = {
    "ttc_tmmis": "ttc_tmmis_board",
    "trca": "trca_board",
    "ep": "ep_board",
    "zoo": "zoo_board",
    "tpa": "tpa_board",
    "tchc": "tchc_board",
    "tpl": "tpl_board",
    "tpsb": "tpsb_board",
    "award_summary": "award_summary",
    "committee": "committee_award",
}

_CORPUS_BUYER_SLUG = {
    "ttc_tmmis": "toronto-transit-commission",
    "trca": "trca",
    "ep": "exhibition-place",
    "zoo": "toronto-zoo",
    "tpa": "toronto-parking-authority",
    "tchc": "toronto-community-housing",
    "tpl": "toronto-public-library",
    "tpsb": "toronto-police-service",
}

# Corpora containing non-procurement board PDFs that the offline classifier skips before LLM calls.
_CLASSIFIER_GATED_CORPORA = frozenset(_CORPUS_BUYER_SLUG)

_DEFAULT_MAX_CHARS = 400_000
_DEFAULT_CLASSIFIER = object()
_MIN_SWAP_COVERAGE = 0.5

# Map prompt amount_basis to hst_basis ('net_of_taxes' stays NULL because it includes non-rebated HST).
_HST_BASIS_FROM_AMOUNT_BASIS = {
    "including_HST": "including",
    "plus_HST": "excluding",
}


def split_document(text: str, max_chars: int = _DEFAULT_MAX_CHARS) -> list[str]:
    """Split long document text on blank-line boundaries while keeping chunks within max_chars."""
    if max_chars < 1:
        raise ValueError("max_chars must be positive")
    chunks = []
    start = 0
    while len(text) - start > max_chars:
        end = start + max_chars
        boundary = text.rfind("\n\n", start, end)
        if boundary > start:
            end = boundary + 2
        chunks.append(text[start:end])
        start = end
    chunks.append(text[start:])
    return chunks


def _norm_val(value):
    return " ".join(value.split()) if isinstance(value, str) else value


def _same_val(a, b) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    return _norm_val(a) == _norm_val(b)


def _is_placeholder(field: str, value, *, kind: str) -> bool:
    if value is None or (isinstance(value, str) and not value.strip()):
        return True
    if kind == "contract" and field == "solicitation_type" and value == "unknown":
        return True
    if kind in ("bid", "award") and field == "amount_basis" and value == "unknown":
        return True
    if kind == "bid" and field == "status" and value == "not_stated":
        return True
    return False


def _canonical_record(item: dict) -> str:
    return json.dumps({k: _norm_val(v) for k, v in item.items()}, sort_keys=True, ensure_ascii=False)


def _append_conflict(conflicts: list[dict], entry: dict) -> None:
    sig = json.dumps(entry, sort_keys=True, ensure_ascii=False)
    if all(json.dumps(c, sort_keys=True, ensure_ascii=False) != sig for c in conflicts):
        conflicts.append(entry)


def _merge_fact_list(existing: list[dict], incoming: list[dict], *, kind: str, conflicts: list[dict]) -> None:
    """Merge bid or award facts from another chunk into existing without double-counting."""
    used: set[int] = set()
    unmatched: list[dict] = []

    existing_canon = [_canonical_record(item) for item in existing]
    for item in incoming:
        canon = _canonical_record(item)
        match = next((i for i, c in enumerate(existing_canon) if i not in used and c == canon), None)
        if match is not None:
            used.add(match)
        else:
            unmatched.append(item)

    still_unmatched: list[dict] = []
    for item in unmatched:
        sup = _norm_val(item.get("supplier_name") or "")
        match = None
        for i, prev in enumerate(existing):
            if i in used or _norm_val(prev.get("supplier_name") or "") != sup:
                continue
            keys = set(prev) | set(item)
            if all(
                _is_placeholder(k, prev.get(k), kind=kind)
                or _is_placeholder(k, item.get(k), kind=kind)
                or _same_val(prev.get(k), item.get(k))
                for k in keys
            ):
                match = i
                break
        if match is not None:
            used.add(match)
            target = existing[match]
            for k, v in item.items():
                if _is_placeholder(k, target.get(k), kind=kind) and not _is_placeholder(k, v, kind=kind):
                    target[k] = copy.deepcopy(v)
            existing_canon[match] = _canonical_record(target)
        else:
            still_unmatched.append(item)

    for item in still_unmatched:
        sup = _norm_val(item.get("supplier_name") or "")
        conflict_idx = next(
            (i for i, prev in enumerate(existing) if i not in used and _norm_val(prev.get("supplier_name") or "") == sup),
            None,
        )
        if conflict_idx is not None:
            used.add(conflict_idx)
            kept = existing[conflict_idx]
            diff = sorted(
                k
                for k in (set(kept) | set(item))
                if not _is_placeholder(k, kept.get(k), kind=kind)
                and not _is_placeholder(k, item.get(k), kind=kind)
                and not _same_val(kept.get(k), item.get(k))
            )
            _append_conflict(
                conflicts,
                {
                    "kind": kind,
                    "supplier_name": kept.get("supplier_name"),
                    "kept": copy.deepcopy(kept),
                    "conflicting": copy.deepcopy(item),
                    "differing_fields": diff,
                },
            )
        else:
            existing.append(copy.deepcopy(item))


def _merge_contract(target: dict, incoming: dict) -> None:
    """Combine compatible contract metadata, bids, and awards from incoming into target."""
    conflicts: list[dict] = target.setdefault("_merge_conflicts", [])

    for list_key in ("prequalified", "invited_to_tender"):
        if list_key in incoming and isinstance(incoming[list_key], list):
            cur = target.setdefault(list_key, [])
            seen = {_norm_val(x) for x in cur}
            for name in incoming[list_key]:
                norm = _norm_val(name)
                if norm not in seen:
                    cur.append(name)
                    seen.add(norm)

    target.setdefault("bids", [])
    target.setdefault("awards", [])
    _merge_fact_list(target["bids"], incoming.get("bids", []), kind="bid", conflicts=conflicts)
    _merge_fact_list(target["awards"], incoming.get("awards", []), kind="award", conflicts=conflicts)

    skip = {"reference", "bids", "awards", "prequalified", "invited_to_tender", "_merge_conflicts"}
    for key in set(target) | set(incoming):
        if key in skip:
            continue
        cur_val = target.get(key)
        inc_val = incoming.get(key)
        if _is_placeholder(key, inc_val, kind="contract"):
            continue
        if _is_placeholder(key, cur_val, kind="contract"):
            target[key] = copy.deepcopy(inc_val)
        elif not _same_val(cur_val, inc_val):
            _append_conflict(
                conflicts,
                {"kind": "field", "field": key, "kept": copy.deepcopy(cur_val), "conflicting": copy.deepcopy(inc_val)},
            )

    if not conflicts:
        target.pop("_merge_conflicts", None)


def dedup_contracts(contracts: list[dict]) -> list[dict]:
    """Merge contracts sharing a non-empty reference across chunks while preserving unreferenced ones."""
    by_ref: dict[str, dict] = {}
    no_ref = []
    for contract in contracts:
        ref = contract.get("reference")
        ref_key = ref.strip() if isinstance(ref, str) else ""
        if not ref_key:
            no_ref.append(copy.deepcopy(contract))
            continue
        existing = by_ref.get(ref_key)
        if existing is None:
            by_ref[ref_key] = copy.deepcopy(contract)
        else:
            _merge_contract(existing, contract)
    return list(by_ref.values()) + no_ref


def _resolve_classifier(corpus, classifier):
    if classifier is not _DEFAULT_CLASSIFIER:
        return classifier
    if corpus not in _CLASSIFIER_GATED_CORPORA:
        return None
    from toronto_bids.classify import default_classifier

    return default_classifier()


def _skip_reason(text, url, labels=None, classifier=None) -> str | None:
    if not text or not text.strip():
        return "no_text"
    if labels and url in labels:
        return None if labels[url] else "skipped_classification"
    if classifier is not None and classifier.is_confidently_non_procurement(text):
        return "skipped_classifier"
    return None


def _as_count(value) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def check_declared_counts(extraction: dict) -> list[dict]:
    """Flag contracts whose extracted bid count is below declared_submissions."""
    flags = []
    for contract in extraction.get("contracts", []):
        declared = _as_count(contract.get("declared_submissions"))
        if declared is None:
            continue
        actual = len(contract.get("bids", []))
        if actual < declared:
            flags.append(
                {
                    "reference": contract.get("reference", ""),
                    "declared": declared,
                    "actual": actual,
                    "delta": actual - declared,
                }
            )
    return flags


def extract_corpus(
    conn,
    corpus,
    *,
    client,
    labels=None,
    where=None,
    limit=None,
    max_chars=_DEFAULT_MAX_CHARS,
    log=lambda _m: None,
    classifier=_DEFAULT_CLASSIFIER,
):
    """Extract bids and awards from uncached documents in a corpus and return summary stats."""
    labels = labels or {}
    classifier = _resolve_classifier(corpus, classifier)
    sql_where = where or CORPORA.get(corpus)
    if sql_where is None:
        raise ValueError(f"Unknown corpus {corpus!r}, expected one of: {', '.join(sorted(CORPORA))}")

    rows = conn.execute(
        f"SELECT * FROM background_pdf WHERE {sql_where} AND sha256 IS NOT NULL ORDER BY url"
    ).fetchall()

    stats = {
        "total": len(rows),
        "no_text": 0,
        "skipped_classification": 0,
        "skipped_classifier": 0,
        "cached": 0,
        "extracted": 0,
        "errors": 0,
        "pending": 0,
        "count_flags": 0,
        "split": 0,
        "chunks": 0,
    }

    extracted_count = 0
    for row in rows:
        if limit is not None and extracted_count >= limit:
            break

        sha256, url, text = row["sha256"], row["url"], row["text"]
        skip = _skip_reason(text, url, labels, classifier)
        if skip is not None:
            stats[skip] += 1
            if skip == "skipped_classifier":
                log(f"  classifier: skipped {url} (non-procurement)")
            continue

        if is_extracted(conn, sha256, EXTRACTOR_VERSION):
            stats["cached"] += 1
            continue

        extracted_count += 1
        try:
            chunks = split_document(text, max_chars=max_chars)
            if len(chunks) > 1:
                stats["split"] += 1
                stats["chunks"] += len(chunks)
                log(f"  splitting {url} into {len(chunks)} chunks")
            if hasattr(client, "extract_document"):
                result = client.extract_document(sha256, chunks)
            elif len(chunks) > 1:
                all_contracts = []
                for chunk in chunks:
                    all_contracts.extend(validate_extraction(client.extract(chunk))["contracts"])
                result = {"contracts": dedup_contracts(all_contracts)}
            else:
                result = client.extract(text)
            validate_extraction(result)
            flags = check_declared_counts(result)
            if flags:
                result["_flags"] = flags
                stats["count_flags"] += len(flags)
                for f in flags:
                    log(f"  FLAG {url}: {f['reference']} declared {f['declared']}, got {f['actual']}")
            mark_extracted(conn, sha256, EXTRACTOR_VERSION, result_json=json.dumps(result))
            stats["extracted"] += 1
            log(f"  extracted {url}")
        except ExtractionPending as exc:
            stats["pending"] += 1
            log(f"  PENDING {url}: {exc}")
        except (ValueError, TypeError, httpx.HTTPError) as exc:
            stats["errors"] += 1
            log(f"  FAILED {url}: {exc}")

    return stats


def _hst_basis(bid: dict) -> str | None:
    return _HST_BASIS_FROM_AMOUNT_BASIS.get(bid.get("amount_basis"))


def _contract_document_number(contract: dict, fallback: str | None) -> str | None:
    """Extract a 10-digit document number from contract.reference, rejecting Call Numbers."""
    from toronto_bids.linking.call_number import normalize_call_number
    from toronto_bids.linking.document_number import normalize_document_number

    ref = contract.get("reference")
    if not ref or normalize_call_number(ref):
        return fallback
    return normalize_document_number(ref) or fallback


def _report_column(table):
    # A decision may be shared by several staff reports, each with its own cache.
    return "COALESCE(staff_report_url, report_url)" if table == "agency_award" else "report_url"


def _pending_pdfs(corpus):
    return (
        f"FROM background_pdf bp WHERE {CORPORA[corpus]} AND {RETRYABLE_PDF} AND NOT EXISTS "
        "(SELECT 1 FROM extraction_cache ec WHERE ec.sha256=bp.sha256 AND ec.extractor_version=?)"
    )


def _sweep_scope(corpus, source, table):
    """Only retire old facts where the replacement document has finished extraction."""
    missing = _pending_pdfs(corpus)
    params = (source, EXTRACTOR_VERSION)
    if corpus == "tpa" and table == "agency_bid":
        from toronto_bids.sources.tpa_review import scanned_appendices

        # These image-only appendices are reviewed with their summary reports.
        # Any change in the scan keeps its old bids protected during extraction.
        for key in sorted(scanned_appendices()):
            missing += " AND NOT (bp.url=? AND bp.sha256 IS ? AND bp.http_status IS NULL)"
            params += key
    if corpus == "committee":
        # The individual contracts can belong to different Doc numbers from their parent report.
        condition = f"NOT EXISTS (SELECT 1 {missing})"
    else:
        column, parent = ("document_number", "document_number") if corpus == "award_summary" else (_report_column(table), "url")
        condition = f"{column} NOT IN (SELECT bp.{parent} {missing} AND bp.{parent} IS NOT NULL)"
    return f"source = ? AND {condition}", params


def _report_check(conn, corpus, rows, buyer_id):
    """Distinguish a missing primary source from pending evidence retained by the sweep."""
    cached = {row["url"]: row["sha256"] for row in rows}

    def available(url, digest, *, award=None, bids=False, combined_with=None, cached_only=False):
        if url in cached:
            if cached[url] != digest:
                label = {"tchc": "TCHC report", "zoo": "Zoo source", "ep": "Exhibition Place report",
                         "ttc_tmmis": "TTC report"}[corpus]
                raise RuntimeError(f"Reviewed {label} changed at {url}")
            return True
        if cached_only:
            return False
        # A replacement without a current extraction protects just the existing
        # facts from this document. A genuinely missing report, or one with no
        # retained evidence of this role, still needs the fallback.
        # Status from a supplement can be stored on the primary bid rows.
        # Require the previously reviewed supplement as well as those rows.
        if combined_with and not is_extracted(conn, digest, EXTRACTOR_VERSION):
            return False
        table = "agency_bid" if bids else "agency_award"
        # An unrelated line on the same procurement committee agenda cannot
        # justify suppressing the only surviving copy of this purchase.
        claim = "AND supplier_name_raw=? AND award_amount IS ?" if award else ""
        return conn.execute(
            f"""SELECT 1 FROM background_pdf WHERE url=? AND {CORPORA[corpus]}
                AND EXISTS (SELECT 1 FROM {table}
                            WHERE buyer_id=? AND source=? AND {_report_column(table)}=? {claim})""",
            (url, buyer_id, _CORPUS_SOURCE[corpus], combined_with or url, *(award or ())),
        ).fetchone() is not None

    return available


def _check_plain_rebuild(conn, source):
    """A generic extraction cannot reproduce a Board review's lots, stages or decision links."""
    for table, fields in (
        ("agency_bid", ("lot", "result_stage")),
        ("agency_award", ("lot", "staff_report_url")),
    ):
        for field in fields:
            if conn.execute(
                f"SELECT 1 FROM {table} WHERE source=? AND {field} IS NOT NULL AND {field} != '' LIMIT 1",
                (source,),
            ).fetchone():
                raise RuntimeError(
                    f"backfill {source}: refusing to discard reviewed {table}.{field} values. "
                    "Replay with the source review that produced them."
                )


def _agency_review(corpus, conn, rows, solicitations, buyer_id):
    """Pair each document review with its post-rebuild solicitation corrections."""
    from toronto_bids.sources import (
        ep_review, tchc_review, tpa_review, tpl_review, tpsb_review, trca_decisions, trca_review, ttc_tmmis_review, zoo_review,
    )

    if corpus == "trca":
        decisions = trca_decisions.Review(conn, rows)
        return (partial(trca_review.review_contracts, conn=conn, decisions=decisions),
                partial(trca_review.cleanup_solicitations, solicitations=solicitations, rows=rows, decisions=decisions))

    available = _report_check(conn, corpus, rows, buyer_id) if corpus in ("tchc", "zoo", "ep", "ttc_tmmis") else None
    reviews = {
        "zoo": (partial(zoo_review.review_contracts, available=available, conn=conn), zoo_review.cleanup_solicitations),
        "tchc": (partial(tchc_review.review_contracts, available=available), tchc_review.cleanup_solicitations),
        "tpl": (partial(tpl_review.review_contracts, rows=rows, conn=conn),
                partial(tpl_review.cleanup_solicitations, rows=rows)),
        "tpsb": (partial(tpsb_review.review_contracts, conn=conn), tpsb_review.clean_solicitations),
        "tpa": (partial(tpa_review.review_contracts, conn=conn), tpa_review.clean_solicitations),
        "ep": (partial(ep_review.review_contracts, available=available), ep_review.cleanup_solicitations),
        "ttc_tmmis": (partial(ttc_tmmis_review.review_contracts, conn=conn, buyer_id=buyer_id, available=available),
                      partial(ttc_tmmis_review.cleanup_solicitations, rows=rows)),
    }
    if corpus in reviews:
        return reviews[corpus]

    if rows:
        _check_plain_rebuild(conn, _CORPUS_SOURCE[corpus])
    return None, None


def backfill_from_extraction(conn, corpus, *, log=lambda _m: None) -> dict:
    """Rebuild derived bid/award tables from cached extractions via mark-and-sweep."""
    from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, Bid
    from toronto_bids.store.db import rebuild_rows, upsert_row

    if corpus == "award_summary":
        from toronto_bids.sources.summary_review import reviewed_contracts as cached_contracts
    else:
        from toronto_bids.extract import cached_contracts

    sql_where = CORPORA.get(corpus)
    if sql_where is None:
        raise ValueError(f"Unknown corpus {corpus!r}")
    source = _CORPUS_SOURCE[corpus]

    # Repeated reports can contribute to the same row. Keep the original
    # archive sequence for first titles and subsequent evidence regardless of
    # the query plan. Source reviews resolve disagreements before the merge.
    rows = conn.execute(
        f"SELECT bp.sha256, bp.url, bp.document_number, bp.reference, ec.result_json "
        f"FROM background_pdf bp "
        f"JOIN extraction_cache ec ON ec.sha256 = bp.sha256 "
        f"WHERE {sql_where} AND bp.sha256 IS NOT NULL AND ec.extractor_version = ? ORDER BY bp.id",
        (EXTRACTOR_VERSION,),
    ).fetchall()

    ever_extracted = conn.execute(
        f"SELECT COUNT(*) FROM background_pdf bp "
        f"WHERE {sql_where} AND bp.sha256 IS NOT NULL "
        f"AND EXISTS (SELECT 1 FROM extraction_cache ec WHERE ec.sha256 = bp.sha256)"
    ).fetchone()[0]
    if ever_extracted and len(rows) < _MIN_SWAP_COVERAGE * ever_extracted:
        raise RuntimeError(
            f"backfill {corpus}: only {len(rows)} of {ever_extracted} extracted documents "
            f"are cached at {EXTRACTOR_VERSION}; refusing partial rebuild"
        )

    if corpus == "tpl":
        from toronto_bids.sources.tpl_history import supplemental_rows

        rows.extend(supplemental_rows(conn))
    elif corpus == "zoo":
        from toronto_bids.sources.zoo_review import supplemental_rows

        rows.extend(supplemental_rows(conn))

    buyer_id = None
    if corpus in _CORPUS_BUYER_SLUG:
        buyer_row = conn.execute(
            "SELECT id FROM buyer WHERE slug = ?", (_CORPUS_BUYER_SLUG[corpus],)
        ).fetchone()
        if buyer_row:
            buyer_id = buyer_row["id"]
        elif rows:
            raise RuntimeError(f"backfill {corpus}: buyer is not seeded")

    deferred = set()
    deferred_shas = set()
    if corpus == "tpa" and buyer_id is not None:
        from toronto_bids.sources.tpa_review import pending_groups

        deferred = pending_groups(conn, buyer_id, rows)
    elif corpus in ("award_summary", "committee"):
        # Price is part of a City bid's key. Protecting the old row from deletion
        # alone would insert the new price beside it and publish both. Committee
        # schedules can include other document numbers than the parent report.
        pending = {r[0] for r in conn.execute(
            f"SELECT bp.document_number {_pending_pdfs(corpus)}", (EXTRACTOR_VERSION,),
        )}
        if pending:
            deferred = {r["url"] for r in rows if corpus == "committee" or r["document_number"] in pending}
    if deferred:
        log(f"  backfill {corpus}: retaining related reports while replacements are pending: {sorted(deferred)}")
        for row in rows:
            if row["url"] in deferred:
                cached_contracts(row)  # A malformed response still stops the rebuild.
                deferred_shas.add(row["sha256"])
        rows = [row for row in rows if row["url"] not in deferred]

    solicitations, bids, awards = [], [], []
    contracts_skipped = 0
    cleanup = None
    removed = {"agency_bid": [], "agency_award": []}
    annual_costs = None
    procurements = None

    if corpus in _CORPUS_BUYER_SLUG:
        from toronto_bids.linking.agency_reference import normalize_agency_reference, report_reference

        buyer_slug = _CORPUS_BUYER_SLUG[corpus]
        review, cleanup = _agency_review(corpus, conn, rows, solicitations, buyer_id)
        for row in rows:
            supplemental = isinstance(row, dict) and (row.get("_tpl_history") or row.get("_zoo_history"))
            contracts = [] if supplemental else cached_contracts(row)
            # Only a source review can point a result at a different document.
            for contract in contracts:
                contract.pop("award_report_url", None)
                if corpus == "tpa":
                    contract.pop("bid_report_url", None)
                for award in contract.get("awards", []):
                    award.pop("lot", None)
                for bid in contract.get("bids", []):
                    bid.pop("result_stage", None)
                    bid.pop("lot", None)
            if review:
                roles = {"agency_bid": "bids", "agency_award": "awards"}
                present = [table for table, role in roles.items() if any(c.get(role) for c in contracts)]
                contracts = review(row, contracts)
                for table in present:
                    if not any(c.get(roles[table]) for c in contracts):
                        removed[table].append(row["url"])
            for index, contract in enumerate(contracts):
                if not (contract.get("bids") or contract.get("awards")):
                    continue
                try:
                    ref = normalize_agency_reference(buyer_slug, contract.get("reference"))
                except ValueError:
                    ref = None
                if not ref:
                    base_ref = report_reference(row["reference"], row["url"])
                    ref = base_ref if len(contracts) == 1 else f"{base_ref}#{index + 1}"
                award_list = contract.get("awards", [])
                solicitations.append(
                    AgencySolicitation(
                        buyer_id=buyer_id,
                        native_ref=ref,
                        title=contract.get("title"),
                        status="awarded" if award_list else None,
                        posted_date=contract.get("posted_date"),
                        closing_date=contract.get("closed_date"),
                        portal_url=None,
                        source=source,
                    )
                )
                for bid in contract.get("bids", []):
                    name = bid.get("supplier_name")
                    if not name:
                        continue
                    bids.append(
                        AgencyBid(
                            buyer_id=buyer_id,
                            native_ref=ref,
                            bidder_name_raw=name,
                            bid_price=bid.get("amount_raw"),
                            hst_basis=_hst_basis(bid),
                            price_header=bid.get("price_header"),
                            status=bid.get("status"),
                            result_stage=bid.get("result_stage"),
                            lot=bid.get("lot"),
                            report_url=contract.get("bid_report_url", row["url"]) if corpus == "tpa" else row["url"],
                            source=source,
                        )
                    )
                for award in award_list:
                    name = award.get("supplier_name")
                    if not name:
                        continue
                    awards.append(
                        AgencyAward(
                            buyer_id=buyer_id,
                            native_ref=ref,
                            supplier_name_raw=name,
                            award_amount=award.get("amount_raw"),
                            value_confidential=1 if award.get("value_confidential") else 0,
                            award_date=contract.get("decision_date") or contract.get("award_date"),
                            report_url=contract.get("award_report_url", row["url"]),
                            staff_report_url=row["url"] if "award_report_url" in contract else None,
                            lot=award.get("lot"),
                            source=source,
                        )
                    )
        if corpus == "zoo" and buyer_id is not None:
            from toronto_bids.sources.zoo_review import unnamed_solicitations

            solicitations.extend(unnamed_solicitations(conn, buyer_id, rows, solicitations))
        if corpus == "trca" and buyer_id is not None:
            from toronto_bids.sources import trca_costs, trca_humber_bay, trca_procurements

            trca_humber_bay.add_tender(conn, buyer_id, solicitations, bids, awards)
            annual_costs = trca_costs.Review(conn, buyer_id, rows, awards)
            annual_costs.filter_rows(solicitations, bids, awards)
            procurements = trca_procurements.Review(conn, buyer_id, rows, solicitations, bids, awards)
        rebuilt = [("agency_bid", bids), ("agency_award", awards)]

    elif corpus in ("award_summary", "committee"):
        for row in rows:
            contracts = cached_contracts(row)
            for contract in contracts:
                doc_num = (
                    _contract_document_number(contract, row["document_number"])
                    if corpus == "committee"
                    else row["document_number"]
                )
                for bid in contract.get("bids", []):
                    name = bid.get("supplier_name")
                    if not name:
                        continue
                    bids.append(
                        Bid(
                            bidder_name_raw=name,
                            document_number=doc_num,
                            bid_price=bid.get("amount_raw"),
                            hst_basis=_hst_basis(bid),
                            price_header=bid.get("price_header"),
                            status=bid.get("status"),
                            source=source,
                        )
                    )
        rebuilt = [("bid", bids)]

    conn.commit()
    aliases = {"normalized": 0, "merged": 0}
    try:
        if corpus in _CORPUS_BUYER_SLUG and buyer_id is not None:
            from toronto_bids.linking.agency_reference import normalize_stored_references

            deferred_refs = ()
            if corpus == "tchc":
                from toronto_bids.sources.tchc_review import align_site_lots

                deferred_refs = align_site_lots(conn, buyer_id, bids, awards)
            aliases = normalize_stored_references(
                conn, _CORPUS_BUYER_SLUG[corpus], buyer_id, source, deferred_refs=deferred_refs,
            )
            if corpus == "tpl":
                from toronto_bids.sources.tpl_history import upgrade_extensions

                upgrade_extensions(conn, buyer_id, rows)
            elif corpus == "ttc_tmmis":
                from toronto_bids.sources.ttc_tmmis_review import align_sap_reference

                align_sap_reference(conn, buyer_id, bids, awards)
        for table, derived in rebuilt:
            if derived:
                scope, params = _sweep_scope(corpus, source, table)
                if corpus == "tpa" and deferred:
                    scope += f" AND {_report_column(table)} NOT IN ({','.join('?' for _ in deferred)})"
                    params += tuple(deferred)
                rebuild_rows(conn, derived, scope=scope, params=params)
            elif removed.get(table):
                # A review can disqualify the sole result in a partial archive.
                # Revoke just the reviewed reports, never an empty corpus.
                conn.executemany(
                    f"DELETE FROM {table} WHERE buyer_id=? AND source=? AND {_report_column(table)}=?",
                    [(buyer_id, source, url) for url in removed[table]],
                )
            else:
                log(f"  backfill {corpus}: nothing derived for {table}, skipping general sweep")
        for r in solicitations:
            upsert_row(conn, r, overwrite=False)
        # An expression of interest with zero responses can still identify a
        # TRCA solicitation. Its reviewed minutes need no derived supplier rows.
        # A completed TPA summary can also withdraw a previously reviewed scan.
        if (cleanup and buyer_id is not None
                and (solicitations or any(removed.values()) or corpus == "tpl"
                     or (corpus in ("trca", "tpa") and rows))):
            cleanup(conn, buyer_id)
        if annual_costs:
            annual_costs.cleanup(conn, buyer_id, remove_existing=not awards)
        if procurements:
            procurements.cleanup(conn, buyer_id, bids, awards)
        if solicitations:
            from toronto_bids.linking.agency_portal import apply_reviewed_links

            apply_reviewed_links(conn, buyer_id, source)
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    return {
        "corpus": corpus,
        "docs_processed": len(rows),
        "deferred_sha256": sorted(deferred_shas),
        "contracts_skipped": contracts_skipped,
        "aliases_normalized": aliases["normalized"],
        "aliases_merged": aliases["merged"],
        "solicitations_written": len(solicitations),
        "bids_written": len(bids),
        "awards_written": len(awards),
    }


def extract_and_backfill(conn, corpus, *, log=lambda _m: None, failures=None) -> dict:
    """Extract uncached documents via LLM and backfill derived store tables."""
    from toronto_bids.extract import ExtractionClient

    try:
        client = ExtractionClient()
        stats = extract_corpus(conn, corpus, client=client, log=log)
        log(
            f"  extraction: {stats['extracted']} new, {stats['cached']} cached, "
            f"{stats['pending']} pending, {stats['skipped_classifier']} skipped by classifier, "
            f"{stats['errors']} errors, {stats['count_flags']} count flags"
        )
        if stats["errors"] and failures is not None:
            attempted = stats["extracted"] + stats["errors"]
            failures.append((f"extract:{corpus}", f"{stats['errors']} of {attempted} documents failed extraction"))
    except ValueError:
        if _count_uncached(conn, corpus) > 0:
            raise
        log("  extraction: all documents cached, skipping API call")

    return backfill_from_extraction(conn, corpus, log=log)


def _count_uncached(conn, corpus, labels=None, classifier=_DEFAULT_CLASSIFIER) -> int:
    classifier = _resolve_classifier(corpus, classifier)
    sql_where = CORPORA[corpus]
    rows = conn.execute(
        f"SELECT sha256, url, text FROM background_pdf WHERE {sql_where} AND sha256 IS NOT NULL"
    ).fetchall()
    return sum(
        1
        for row in rows
        if _skip_reason(row["text"], row["url"], labels, classifier) is None
        and not is_extracted(conn, row["sha256"], EXTRACTOR_VERSION)
    )

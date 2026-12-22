"""Reviewed Library Board competitions with a staff report and a carried motion."""

from dataclasses import astuple, fields, replace
import hashlib
from importlib import resources
import json
from pathlib import Path
import tomllib

from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.linking.agency_reference import normalize_agency_reference
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf
from toronto_bids.sources.reviewed import import_agency_rows, missing_rows, remove_orphan, retire_empty_alias, verify_pdf
from toronto_bids.sources.trca_board import _pdftotext
from toronto_bids.store import db

_BASE = "https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/"
_BUYER = "toronto-public-library"
_SOURCE = "tpl_board"
_DATA = tomllib.loads(resources.files("toronto_bids.data").joinpath("tpl_history.toml").read_text())
_REPORTS = {_BASE + file: report for file, report in _DATA["reports"].items()}
_EXTENSIONS = {_BASE + file: ext for file, ext in _DATA["extensions"].items()}


def documents():
    """Yield the public URLs, expected digests and archive roles for offline staging."""
    for url, report in _REPORTS.items():
        yield url, report["sha256"], "agency_board"
    for file, digest in _DATA["minutes"].items():
        yield _BASE + file, digest, "tpl_minutes"


# A previously indexed copy of the same minutes may already have a Board role.
MINUTE_ROLES = ("tpl_minutes", "agency_board")


def _held(conn, url, digest, kind):
    row = conn.execute("SELECT sha256, kind, http_status FROM background_pdf WHERE url=?", (url,)).fetchone()
    if not row:
        return False
    roles = MINUTE_ROLES if kind == "tpl_minutes" else (kind,)
    return row[0] == digest and row[1] in roles and row[2] is None


def _verified(conn, url, report):
    minutes = report["minutes"]
    return (_held(conn, url, report["sha256"], "agency_board")
            and _held(conn, _BASE + minutes, _DATA["minutes"][minutes], "tpl_minutes"))


def supplemental_rows(conn):
    """Include each complete reviewed pair exactly once, even before model extraction."""
    from toronto_bids.sources import tpl_archives

    yield from tpl_archives.supplemental_rows(conn)
    for url, report in _REPORTS.items():
        digest = report["sha256"]
        if _verified(conn, url, report) and not db.is_extracted(conn, digest, EXTRACTOR_VERSION):
            yield dict(url=url, sha256=digest, reference=None, document_number=None,
                       result_json=None, _tpl_history=True)


def _contract(url, report):
    bids = [dict(supplier_name=name, status="not_stated", result_stage="Prequalification application")
            for name in report.get("applicants", [])]
    awards = []
    for supplier in report["suppliers"]:
        name = supplier["name"]
        lot = supplier.get("lot")
        # The Board's approved construction amounts include contingency. Only
        # the staff reports separate this from the actual submitted tenders.
        if "bid" in supplier:
            bids.append(dict(supplier_name=name, amount_raw=supplier["bid"], amount_basis="plus_HST",
                             result_stage="Tender submissions", status="compliant"))
        else:
            bids.append(dict(supplier_name=name, result_stage=supplier.get("stage", "RFP evaluation"),
                             status="not_stated", lot=lot))
            for other in report.get("submitted_lots", []):
                if other != lot:
                    bids.append(dict(supplier_name=name, result_stage="RFP submission", status="not_stated", lot=other))
        awards.append(dict(supplier_name=name, amount_raw=supplier["award"], lot=lot))
    return dict(reference=report.get("ref", url), title=report["title"], posted_date=report["issued"],
                closed_date=report.get("closed"), decision_date=report["decision"],
                award_report_url=_BASE + report["minutes"], bids=bids, awards=awards)


def _consultant(url, report):
    """Page two identifies the Library's earlier RFQ separately from the tender."""
    office = report["consultant"]
    return dict(reference=url + "#2", title=office["title"], decision_date=office.get("date"),
                bids=[], awards=[dict(supplier_name=office["name"], amount_raw=None, lot=None)])


def _replace_exact(conn, table, old, new):
    """Change only a complete match, retaining IDs, supplier links and observation times."""
    columns = [field.name for field in fields(old)]
    match = " AND ".join(f"{col} IS ?" for col in columns)
    if new is None:
        conn.execute(f"DELETE FROM {table} WHERE {match}", astuple(old))
    else:
        assignments = ", ".join(f"{col}=?" for col in columns)
        conn.execute(f"UPDATE {table} SET {assignments} WHERE {match}", (*astuple(new), *astuple(old)))


def _published_contracts(conn, report):
    row = conn.execute("SELECT result_json FROM extraction_cache WHERE sha256=? AND extractor_version=?",
                       (report["sha256"], EXTRACTOR_VERSION)).fetchone()
    if not row or not row[0] or hashlib.sha256(row[0].encode()).hexdigest() != report["response_sha256"]:
        return []
    return json.loads(row[0])["contracts"]


def _upgrade_cached(conn, buyer, url, report, call, bids, awards):
    """Recognize the exact staff-only projections published before the minutes were indexed."""
    if not _held(conn, url, report["sha256"], "agency_board"):
        return
    contracts = _published_contracts(conn, report)
    for number, entry in enumerate(contracts, start=1):
        if number == 2:
            # Already keyed by #2. The separate RFQ must pass the full import checks.
            continue
        ref = normalize_agency_reference(_BUYER, entry.get("reference"))
        if not ref:
            ref = url if len(contracts) == 1 else f"{url}#{number}"
        # The first of three contracts on 11-65 is a City assessment, not Library work.
        city = len(contracts) == 3 and number == 1
        old = AgencySolicitation(buyer, ref, entry["title"], "awarded", entry.get("posted_date"),
                                 entry.get("closed_date"), source=_SOURCE)
        _replace_exact(conn, "agency_solicitation", old, None if city else call)
        for bid in entry.get("bids", []):
            name = bid["supplier_name"]
            before = AgencyBid(buyer, ref, name, bid.get("amount_raw"), report_url=url, source=_SOURCE,
                               status=bid.get("status"))
            # 15-26 mentions one disqualification without identifying the proponent.
            after = None if name == "Not stated in document" else next(
                b for b in bids if b.bidder_name_raw == name and b.result_stage != "RFP submission"
            )
            _replace_exact(conn, "agency_bid", before, after)
        for award in entry["awards"]:
            name = award["supplier_name"]
            before = AgencyAward(buyer, ref, name, award.get("amount_raw"), source=_SOURCE,
                                 report_url=url, award_date=entry.get("decision_date"))
            after = None if city else next(a for a in awards if a.supplier_name_raw == name)
            _replace_exact(conn, "agency_award", before, after)


def _extension_contract(conn, url, ext):
    original = _BASE + ext["original"]
    if _held(conn, url, ext["sha256"], "agency_board") and _verified(conn, original, _REPORTS[original]):
        return _contract(original, _REPORTS[original])
    return None


def review_contracts(conn, row, contracts):
    """Use the identical reviewed facts on a later cache replay, preserving the cache itself."""
    url = row["url"]
    ext = _EXTENSIONS.get(url)
    if ext and row["sha256"] == ext["sha256"]:
        if not _held(conn, url, ext["sha256"], "agency_board"):
            return contracts
        original = _extension_contract(conn, url, ext)
        if len(contracts) != 1:
            raise RuntimeError(f"Ambiguous TPL extension at {url}")
        [contract] = contracts
        awards = contract.get("awards", [])
        if (contract.get("reference") or contract.get("bids") or len(awards) != 1
                or contract.get("posted_date") or contract.get("closed_date")
                or (contract.get("decision_date") or contract.get("award_date")) != ext.get("cached_date")
                or awards[0].get("supplier_name") != ext["supplier"] or awards[0].get("value_confidential")
                or awards[0].get("amount_raw") != ext["amount"]):
            raise RuntimeError(f"Conflicting TPL extension at {url}")
        # The vote identifies the renewal independently. Only a verified earlier
        # competition can supply its original call number, title and dates.
        reviewed = dict(contract, decision_date=ext["decision"], award_report_url=_BASE + ext["minutes"],
                        awards=[dict(awards[0], lot=ext["lot"])])
        if original:
            reviewed.update({k: original[k] for k in ("reference", "title", "posted_date", "closed_date")})
        return [reviewed]
    report = _REPORTS.get(url)
    if not report or row["sha256"] != report["sha256"] or not _verified(conn, url, report):
        return contracts
    result = [_contract(url, report)]
    if "consultant" in report:
        result.append(_consultant(url, report))
    return result


def cleanup_approvals(conn, buyer_id):
    """Retire linked report keys and withdraw only observations missing their evidence."""
    for url, ext in _EXTENSIONS.items():
        if _extension_contract(conn, url, ext):
            remove_orphan(conn, buyer_id, _SOURCE, url, url, ext["sha256"])
    for url, report in _REPORTS.items():
        if _verified(conn, url, report):
            if "consultant" in report and (contracts := _published_contracts(conn, report)):
                # When minutes were indexed first, the sweep has already moved
                # the tender. The earlier City assessment also used slot one.
                first = contracts[0]
                retire_empty_alias(conn, buyer_id, _SOURCE, url + "#1", first["title"],
                                   first.get("posted_date"), first.get("closed_date"))
            if "submitted_lots" in report:
                # These verified reports can still be pending model extraction.
                # The general sweep therefore protects the previous lotless rows.
                bids, awards = _observations(buyer_id, url, _contract(url, report))
                for table, records in (("agency_bid", bids), ("agency_award", awards)):
                    _assign_lots(conn, table, _existing_lots(conn, table, records, paired_only=True))
            continue
        contract = _contract(url, report)
        key = (buyer_id, contract["reference"], _SOURCE)
        conn.executemany("""
            DELETE FROM agency_award
            WHERE buyer_id=? AND native_ref=? AND source=? AND report_url=? AND award_date=?
              AND supplier_name_raw=? AND award_amount=? AND value_confidential=0 AND publication_date IS NULL
              AND (lot IS ? OR lot IS NULL)
        """, [(*key, contract["award_report_url"], contract["decision_date"], a["supplier_name"], a["amount_raw"],
               a["lot"])
              for a in contract["awards"]])
        # The staff report independently supports the tender or proposal, even
        # when the minutes supporting its eventual award are no longer held.
        if not _held(conn, url, report["sha256"], "agency_board"):
            if "consultant" in report:
                rfq = _consultant(url, report)
                [decision] = _observations(buyer_id, url, rfq)[1]
                _replace_exact(conn, "agency_award", decision, None)
                retire_empty_alias(conn, buyer_id, _SOURCE, rfq["reference"], rfq["title"])
            conn.executemany("""
                DELETE FROM agency_bid
                WHERE buyer_id=? AND native_ref=? AND source=? AND report_url=? AND bidder_name_raw=?
                  AND bid_price IS ? AND result_stage=? AND status=? AND price_header IS NULL AND hst_basis IS ?
                  AND (lot IS ? OR lot IS NULL)
            """, [(*key, url, b["supplier_name"], b.get("amount_raw"), b["result_stage"], b["status"],
                   "excluding" if "amount_raw" in b else None, b.get("lot"))
                  for b in contract["bids"]])
        conn.execute("""
            UPDATE agency_solicitation SET status=NULL
            WHERE buyer_id=? AND native_ref=? AND source=? AND title=? AND status='awarded'
              AND posted_date=? AND closing_date IS ? AND portal_url IS NULL
              AND NOT EXISTS (SELECT 1 FROM agency_award WHERE buyer_id=? AND native_ref=?)
        """, (*key, contract["title"], contract["posted_date"], contract["closed_date"],
              buyer_id, contract["reference"]))


def _reviewed_reference(value):
    # An earlier cache may have used a report URL or numbered fallback instead
    # of the printed call. Treat that as a conflict before adding any rows.
    base = value.partition("#")[0]
    if base in _REPORTS:
        if "consultant" in _REPORTS[base] and value == base + "#2":
            return value
        return _REPORTS[base].get("ref", base)
    return normalize_agency_reference(_BUYER, value)


def _upgrade_extension(conn, buyer_id, ref, url, ext):
    legacy = AgencyAward(buyer_id, ref, ext["supplier"], ext["amount"],
                         source=_SOURCE, award_date=ext.get("cached_date"), report_url=url)
    award = replace(legacy, report_url=_BASE + ext["minutes"], staff_report_url=url,
                    award_date=ext["decision"], lot=ext["lot"])
    _replace_exact(conn, "agency_award", legacy, award)
    return award


def upgrade_extensions(conn, buyer_id, rows):
    """Move only exact existing renewals before the ordinary sweep changes their keys."""
    from toronto_bids.sources import tpl_archives

    tpl_archives.upgrade_sanderson(conn, buyer_id)
    tpl_archives.upgrade_iti(conn, buyer_id)
    for row in rows:
        url = row["url"]
        ext = _EXTENSIONS.get(url)
        if not ext or row["sha256"] != ext["sha256"] or not _held(conn, url, ext["sha256"], "agency_board"):
            continue
        original = _BASE + ext["original"]
        ref = _REPORTS[original].get("ref", original)
        prior = _upgrade_extension(conn, buyer_id, url, url, ext)
        linked = _upgrade_extension(conn, buyer_id, ref, url, ext)
        if _verified(conn, original, _REPORTS[original]):
            _replace_exact(conn, "agency_award", prior, linked)
        else:
            _replace_exact(conn, "agency_award", linked, prior)


def _existing_extensions(conn, buyer_id, awards):
    """Validate already linked extensions and plan moves of exact report-only rows."""
    moves = []
    for url, ext in _EXTENSIONS.items():
        if not _held(conn, url, ext["sha256"], "agency_board"):
            continue
        original = _BASE + ext["original"]
        ref = _REPORTS[original].get("ref", original)
        award = _upgrade_extension(conn, buyer_id, ref, url, ext)
        _upgrade_extension(conn, buyer_id, url, url, ext)
        linked = conn.execute(
            "SELECT 1 FROM agency_award WHERE buyer_id=? AND native_ref=? AND staff_report_url=?",
            (buyer_id, ref, url),
        ).fetchone()
        if linked:
            awards.append(award)
        if missing_rows(conn, "agency_award", [replace(award, native_ref=url)],
                        "buyer_id=? AND source=? AND native_ref=?", (buyer_id, _SOURCE, url)):
            continue
        if linked or conn.execute("""
            SELECT 1 FROM agency_solicitation s WHERE buyer_id=? AND native_ref=?
              AND (portal_url IS NOT NULL OR posted_date IS NOT NULL OR closing_date IS NOT NULL
                   OR EXISTS (SELECT 1 FROM agency_bid WHERE buyer_id=s.buyer_id AND native_ref=s.native_ref))
        """, (buyer_id, url)).fetchone():
            raise ValueError(f"Conflicting TPL extension at {url}")
        moves.append((ref, url, ext["sha256"]))
    return moves


def _observations(buyer_id, url, contract):
    ref = contract["reference"]
    bids = [
        AgencyBid(
            buyer_id, ref, bid["supplier_name"], bid.get("amount_raw"), report_url=url, source=_SOURCE,
            hst_basis="excluding" if bid.get("amount_basis") == "plus_HST" else None,
            price_header=bid.get("price_header"), status=bid["status"],
            result_stage=bid["result_stage"], lot=bid.get("lot"),
        ) for bid in contract["bids"]
    ]
    awards = [
        AgencyAward(
            buyer_id, ref, award["supplier_name"], award["amount_raw"], source=_SOURCE,
            award_date=contract["decision_date"], report_url=contract.get("award_report_url", url),
            staff_report_url=url if "award_report_url" in contract else None,
            lot=award["lot"],
        ) for award in contract["awards"]
    ]
    return bids, awards


def _existing_lots(conn, table, records, *, paired_only=False):
    """Plan an upgrade of the exact previous RFID evaluations and awards."""
    updates = []
    for i, record in enumerate(records.copy()):
        if not record.lot or (table == "agency_bid" and record.result_stage == "RFP submission"):
            continue
        old = replace(record, lot=None)
        match = " AND ".join(f"{field.name} IS ?" for field in fields(old))
        sql = f"SELECT id FROM {table} WHERE {match}"
        prior = conn.execute(sql, astuple(old)).fetchone()
        if not prior:
            continue
        scoped = conn.execute(sql, astuple(record)).fetchone()
        if scoped:
            # Both copies must also pass the direct importer's conflict check.
            records.append(old)
            updates.append((prior[0], record.lot, scoped[0]))
        elif not paired_only:
            records[i] = old
            updates.append((prior[0], record.lot, None))
    return updates


def _assign_lots(conn, table, updates):
    for prior, lot, scoped in updates:
        if scoped is not None:
            # Keep the older ID and first_seen when an earlier backfill left both copies.
            conn.execute(f"DELETE FROM {table} WHERE id=?", (max(prior, scoped),))
            if prior > scoped:
                continue
        conn.execute(f"UPDATE {table} SET lot=? WHERE id=? AND lot IS NULL", (lot, prior))


def _documents_to_add(conn, data_dir, records, to_text):
    """Verify every local PDF before either Library archive can publish a record."""
    folder = Path(data_dir) / "agencies/tpl"
    additions = []
    for url, digest, kind in records:
        path = folder / (digest + ".pdf")
        verify_pdf(path, digest)
        if _held(conn, url, digest, kind):
            continue
        prior = conn.execute(
            "SELECT kind, sha256, http_status, local_path, text FROM background_pdf WHERE url=?", (url,),
        ).fetchone()
        if prior and tuple(prior) != (kind, None, None, None, None):
            raise ValueError(f"Conflicting TPL document at {url}")
        additions.append(BackgroundPdf(url, kind=kind, sha256=digest, local_path=str(path), text=to_text(path)))
    return additions


def import_history(conn, data_dir):
    """Add only verified historical facts. The caller owns the transaction."""
    buyer = conn.execute("SELECT id FROM buyer WHERE slug=?", (_BUYER,)).fetchone()
    if not buyer:
        raise ValueError("The Toronto Public Library buyer is missing")
    buyer_id = buyer[0]
    additions = _documents_to_add(conn, data_dir, documents(), _pdftotext)

    # A later conflicting claim must undo every earlier in-place correction.
    if not conn.in_transaction:
        conn.execute("BEGIN")
    conn.execute("SAVEPOINT tpl_history")
    try:
        return _import_verified(conn, buyer_id, additions)
    except Exception:
        conn.execute("ROLLBACK TO tpl_history")
        raise
    finally:
        conn.execute("RELEASE tpl_history")


def _import_verified(conn, buyer_id, additions):
    solicitations, bids, awards, restore = [], [], [], []
    for url, report in _REPORTS.items():
        contract = _contract(url, report)
        ref = contract["reference"]
        call = AgencySolicitation(buyer_id, ref, contract["title"], "awarded", contract["posted_date"],
                                  contract["closed_date"], source=_SOURCE)
        original_bids, original_awards = _observations(buyer_id, url, contract)
        _upgrade_cached(conn, buyer_id, url, report, call, original_bids, original_awards)
        allowed = {ref}
        if "consultant" in report:
            rfq = _consultant(url, report)
            allowed.add(rfq["reference"])
            solicitations.append(AgencySolicitation(buyer_id, rfq["reference"], rfq["title"], "awarded",
                                                     source=_SOURCE))
            awards.extend(_observations(buyer_id, url, rfq)[1])
        for table in ("agency_bid", "agency_award"):
            stored = conn.execute(f"SELECT native_ref FROM {table} WHERE buyer_id=? AND report_url=?",
                                  (buyer_id, url))
            if any(row[0] not in allowed for row in stored):
                raise ValueError(f"Conflicting TPL procurement at {url}")
        pending = conn.execute(
            "SELECT id FROM agency_solicitation WHERE buyer_id=? AND native_ref=? AND source=? AND status IS NULL",
            (buyer_id, ref, _SOURCE),
        ).fetchone()
        if pending:
            restore.append((pending[0],))
        solicitations.append(replace(call, status=None) if pending else call)
        bids.extend(original_bids)
        awards.extend(original_awards)
    moves = _existing_extensions(conn, buyer_id, awards)
    bid_lots = _existing_lots(conn, "agency_bid", bids)
    award_lots = _existing_lots(conn, "agency_award", awards)
    counts = import_agency_rows(
        conn, buyer_id, additions,
        {"agency_solicitation": solicitations, "agency_bid": bids, "agency_award": awards},
        _reviewed_reference,
    )
    _assign_lots(conn, "agency_bid", bid_lots)
    _assign_lots(conn, "agency_award", award_lots)
    conn.executemany("UPDATE agency_solicitation SET status='awarded' WHERE id=? AND status IS NULL", restore)
    # Backfill may precede the first import. Once all original reports and
    # minutes have passed verification, preserve the existing extension IDs.
    for ref, url, digest in moves:
        conn.execute("UPDATE agency_award SET native_ref=? "
                     "WHERE buyer_id=? AND source=? AND native_ref=? AND staff_report_url=?",
                     (ref, buyer_id, _SOURCE, url, url))
        remove_orphan(conn, buyer_id, _SOURCE, url, url, digest)
    return counts

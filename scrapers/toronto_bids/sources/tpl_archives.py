"""Additional Library Board reports and awards made under delegated authority."""

from dataclasses import fields, replace
from importlib import resources
import tomllib

from toronto_bids.extract import EXTRACTOR_VERSION, cached_contracts
from toronto_bids.linking.agency_portal import apply_reviewed_links, reviewed_links
from toronto_bids.linking.agency_reference import normalize_agency_reference
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation
from toronto_bids.sources import tpl_history
from toronto_bids.sources.reviewed import import_agency_rows, remove_orphan, retire_empty_alias
from toronto_bids.sources.trca_board import _pdftotext
from toronto_bids.store import db

_BASE = "https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/"


def _register(file):
    data = tomllib.loads(resources.files("toronto_bids.data").joinpath(file).read_text(encoding="utf-8"))
    records = {_BASE + record["path"]: record for record in data["reports"]}
    return records, data.get("agreements"), data.get("minutes", {})


_REPORTS, _AGREEMENTS, _MINUTES = _register("tpl_archives.toml")
_TENDERS, _, _ = _register("tpl_tenders.toml")
_ALL = _REPORTS | _TENDERS
_SOURCE = "tpl_board"
_BUYER = "toronto-public-library"


def documents():
    """Yield staff reports, supporting minutes and later confirmation records."""
    return _documents(_REPORTS)


def tender_documents():
    """Yield the separate historical tender collection and its supporting minutes."""
    return _documents(_TENDERS)


def _documents(records):
    minutes = _MINUTES.copy() if records is _REPORTS else {}
    for url, report in records.items():
        yield url, report["sha256"], "agency_board"
        if "minutes" in report:
            path, digest = report["minutes"], report["minutes_sha256"]
            if minutes.setdefault(path, digest) != digest:
                raise ValueError(f"Conflicting TPL minutes at {path}")
    for path, digest in minutes.items():
        yield _BASE + path, digest, "tpl_minutes"


def _confirmed(conn, report):
    # A negotiation mandate alone cannot establish an eventual contract.
    if "confirmed_by" in report:
        url = _BASE + report["confirmed_by"]
        if not tpl_history._held(conn, url, _ALL[url]["sha256"], "agency_board"):
            return False
    return "minutes" not in report or tpl_history._held(
        conn, _BASE + report["minutes"], report["minutes_sha256"], "tpl_minutes"
    )


def _headings(call):
    """Possible headings in order of increasing evidence, including the standalone receipt."""
    choices = [(None, [])]
    if "continues" in call:
        url, _, entry = (_BASE + call["continues"]).partition("#")
        report = _ALL[url]
        [earlier] = [item for item in report["calls"] if str(item.get("entry", "")) == entry]
        choices.append(((url, earlier), [(url, report["sha256"])]))
    if "agreement" in call:
        # The verified March 2014 report identifies separate design and construction
        # keys. Each keeps its own earlier title and dates only with the original.
        path, digest = _AGREEMENTS["related"][0]
        url = _BASE + path
        for prior, evidence in choices.copy():
            header = prior[1] if prior else call
            choices.append(((url, dict(header, entry=call["agreement"])), [*evidence, (url, digest)]))
    return choices


def _original(conn, call, staged=()):
    for heading, evidence in reversed(_headings(call)):
        if all(url in staged or tpl_history._held(conn, url, digest, "agency_board") for url, digest in evidence):
            return heading


def _agreement_titles(conn, buyer_id, staged=()):
    """Update only the exact, unlinked heading when original dates become available or disappear."""
    path, digest = _AGREEMENTS["related"][0]
    if not tpl_history._held(conn, _BASE + path, digest, "agency_board"):
        return
    for number, item in enumerate(_AGREEMENTS["calls"], 1):
        url = _BASE + item["original"]
        report = _TENDERS[url]
        first = report["calls"][0]
        ref = f"{_BASE}{path}#{number}"
        prior = AgencySolicitation(buyer_id, ref, item["prior_title"], "awarded", source=_SOURCE)
        full = AgencySolicitation(buyer_id, ref, first["title"], "awarded",
                                  first.get("issued"), first.get("closed"), source=_SOURCE)
        if url in staged or tpl_history._held(conn, url, report["sha256"], "agency_board"):
            tpl_history._replace_exact(conn, "agency_solicitation", prior, full)
            # An ordinary cache replay can fill the empty posting date while
            # retaining the earlier, narrower title on the same reference.
            tpl_history._replace_exact(conn, "agency_solicitation", replace(full, title=prior.title), full)
        else:
            tpl_history._replace_exact(conn, "agency_solicitation", full, prior)


def _contract(url, report, call, *, confirmed=True, original=None):
    staff_award = call.get("staff_award", False)
    base, header = original or (url, call)
    ref = header.get("ref", base + (f"#{header['entry']}" if "entry" in header else ""))
    contract = dict(
        reference=ref, title=header["title"], posted_date=header.get("issued"), closed_date=header.get("closed"),
        decision_date=report.get("decision") if confirmed and not staff_award else None, bids=[], awards=[],
    )
    for name, price, status, *lot in call.get("bids", []):
        contract["bids"].append(dict(
            supplier_name=name, amount_raw=price or None, status=status,
            amount_basis="plus_HST" if price and price in call.get("excluding_hst", ()) else None,
            price_header=call.get("price_header") if price and len(lot) < 2 else None,
            result_stage=lot[1] if len(lot) > 1 else call["stage"], lot=lot[0] if lot else None,
        ))
    if confirmed or staff_award:
        if "minutes" in report and not staff_award:
            contract["award_report_url"] = _BASE + report["minutes"]
        for name, amount, *lot in call.get("awards", []):
            contract["awards"].append(dict(supplier_name=name, amount_raw=amount or None, lot=lot[0] if lot else None))
    return contract


def supplemental_rows(conn):
    """A verified staff report identifies bidders even before its award is confirmed."""
    for url, report in _ALL.items():
        digest = report["sha256"]
        if tpl_history._held(conn, url, digest, "agency_board") and not db.is_extracted(conn, digest, EXTRACTOR_VERSION):
            yield dict(url=url, sha256=digest, reference=None, document_number=None,
                       result_json=None, _tpl_history=True)


def _check_cache(url, report, contracts):
    """A cached extraction can omit headings or lots. Require any named observations to agree."""
    for contract in contracts:
        ref = contract.get("reference")
        candidates = [call for call in report["calls"] if not ref or call.get("ref") == ref]
        for role in ("bids", "awards"):
            for item in contract.get(role, []):
                name, amount = item.get("supplier_name"), item.get("amount_raw")
                # A proposal can appear as an award in a cache of a staff
                # report. Accept its known figures for replay only. The
                # report's reviewed calls determine what gets published.
                pending = report.get("pending")
                if (pending and (not ref or pending.get("ref") == ref) and pending.get(role)
                        and name == pending["supplier"] and (not amount or amount in pending[role])):
                    continue
                if not any(n == name and (not amount or price == amount)
                           for call in candidates for n, price, *_ in call.get(role, [])):
                    raise ValueError(f"Conflicting cached TPL {role} at {url}")


def reviewed_contracts(conn, row, contracts):
    url = row["url"]
    report = _ALL.get(url)
    if report is None or row["sha256"] != report["sha256"]:
        return None
    _check_cache(url, report, contracts)
    confirmed = _confirmed(conn, report)
    return [_contract(url, report, call, confirmed=confirmed, original=_original(conn, call))
            for call in report["calls"]]


def cleanup(conn, buyer_id):
    """An empty rebuild cannot sweep all awards. Withdraw only the exact unsupported rows."""
    for url, report in _ALL.items():
        held = tpl_history._held(conn, url, report["sha256"], "agency_board")
        complete = held and _confirmed(conn, report)
        if held and not report["calls"]:
            remove_orphan(conn, buyer_id, _SOURCE, url, url, report["sha256"])
        for call in report["calls"]:
            active = _contract(url, report, call, original=_original(conn, call))
            for original, _ in _headings(call):
                contract = _contract(url, report, call, original=original)
                supported = held and contract["reference"] == active["reference"]
                if supported and (complete or call.get("staff_award")):
                    continue
                _withdraw(conn, buyer_id, url, contract, keep_bids=supported)
    _agreement_titles(conn, buyer_id)


def _withdraw(conn, buyer_id, url, contract, *, keep_bids):
    ref = contract["reference"]
    bids, awards = tpl_history._observations(buyer_id, url, contract)
    for award in awards:
        tpl_history._replace_exact(conn, "agency_award", award, None)
    if not keep_bids:
        for bid in bids:
            tpl_history._replace_exact(conn, "agency_bid", bid, None)
    retire_empty_alias(conn, buyer_id, _SOURCE, ref, contract["title"],
                       contract["posted_date"], contract["closed_date"])
    conn.execute("""
        UPDATE agency_solicitation SET status=NULL
        WHERE buyer_id=? AND native_ref=? AND source=? AND title=? AND status='awarded'
          AND NOT EXISTS (SELECT 1 FROM agency_award WHERE buyer_id=? AND native_ref=?)
    """, (buyer_id, ref, _SOURCE, contract["title"], buyer_id, ref))


def _join_prior_approval(conn, buyer_id, url, report, call, contract):
    """Move an exact standalone approval to a newly verified original without changing IDs."""
    if not tpl_history._held(conn, url, report["sha256"], "agency_board"):
        return
    new = tpl_history._observations(buyer_id, url, contract)
    for original, _ in _headings(call):
        prior = _contract(url, report, call, original=original, confirmed=bool(contract["awards"]))
        ref = prior["reference"]
        if ref == contract["reference"]:
            continue
        old = tpl_history._observations(buyer_id, url, prior)
        for table, before, after in zip(("agency_bid", "agency_award"), old, new, strict=True):
            for a, b in zip(before, after, strict=True):
                tpl_history._replace_exact(conn, table, a, b)
        retire_empty_alias(conn, buyer_id, _SOURCE, ref, prior["title"], prior["posted_date"], prior["closed_date"])


def upgrade_sanderson(conn, buyer_id, *, staged=()):
    """Preserve the published MJK row when its exact earlier receipt arrives or disappears."""
    from toronto_bids.sources import tpl_review

    doc = tpl_review._REPORTS["sanderson_increase"]
    url = _BASE + doc["path"]
    if not tpl_history._held(conn, url, doc["sha256"], "agency_board"):
        return
    [claim] = doc["claims"]
    legacy = AgencyAward(buyer_id, url, *claim["award"], report_url=url, source=_SOURCE)
    standalone = replace(legacy, award_date=claim["date"].isoformat(),
                         report_url=_BASE + claim["minutes"], staff_report_url=url)
    original, _ = _headings(claim)[-1]
    linked = replace(standalone, native_ref=original[1]["ref"])
    if _original(conn, claim, staged):
        tpl_history._replace_exact(conn, "agency_award", legacy, linked)
        tpl_history._replace_exact(conn, "agency_award", standalone, linked)
        remove_orphan(conn, buyer_id, _SOURCE, url, url, doc["sha256"])
    else:
        tpl_history._replace_exact(conn, "agency_award", linked, standalone)


def upgrade_iti(conn, buyer_id):
    """Retain the existing Bell renewal when adding its estimate qualifier and earlier term."""
    from toronto_bids.sources import tpl_review

    doc = tpl_review._REPORTS["telecommunications"]
    url = _BASE + doc["path"]
    if not tpl_history._held(conn, url, doc["sha256"], "agency_board"):
        return
    [claim] = doc["agreements"]
    prior = AgencyAward(buyer_id, doc["reference"], *claim["award"], award_date=doc["date"].isoformat(),
                        report_url=url, source=_SOURCE)
    cited = replace(prior, report_url=_BASE + doc["minutes"], staff_report_url=url)
    approved = replace(cited, award_amount=claim["approved"])
    for old in (prior, cited):
        tpl_history._replace_exact(conn, "agency_award", old, approved)
    tpl_review._agreement_headings(conn, buyer_id, doc)


def _check_sources(conn, buyer_id, refs):
    """Refuse a cached fallback or a different interpretation of a reviewed attachment."""
    for (ref,) in conn.execute("SELECT native_ref FROM agency_solicitation WHERE buyer_id=?", (buyer_id,)):
        url = ref.partition("#")[0]
        if url in refs and ref not in refs[url]:
            raise ValueError(f"Conflicting TPL record at {url}")
    for table, column in (("agency_bid", "report_url"), ("agency_award", "COALESCE(staff_report_url,report_url)")):
        for ref, url in conn.execute(f"SELECT native_ref,{column} FROM {table} WHERE buyer_id=?", (buyer_id,)):
            if url in refs and ref not in refs[url]:
                raise ValueError(f"Conflicting TPL record at {url}")


def _include_related(conn, buyer_id, call, ref, bids, awards, included):
    """Keep other decisions on the same reference only with their own staff receipts."""
    sources = _AGREEMENTS["related"] if "agreement" in call else call.get("related")
    if not sources:
        return
    related = {_BASE + path: digest for path, digest in sources}
    for table, model, rows in (("agency_bid", AgencyBid, bids), ("agency_award", AgencyAward, awards)):
        stored = conn.execute(f"SELECT * FROM {table} WHERE buyer_id=? AND native_ref=? AND source=?",
                              (buyer_id, ref, _SOURCE))
        for row in stored:
            url = (row["staff_report_url"] if table == "agency_award" else None) or row["report_url"]
            if url not in related:
                continue  # The ordinary importer checks our own rows and rejects unfamiliar ones.
            if not tpl_history._held(conn, url, related[url], "agency_board"):
                raise ValueError(f"Conflicting earlier TPL report at {url}")
            # Several tenders can cite the same earlier decision. Carry each
            # stored row once, while still validating every report digest.
            key = table, row["id"]
            if key not in included:
                rows.append(model(**{f.name: row[f.name] for f in fields(model) if f.init}))
                included.add(key)


def import_history(conn, data_dir):
    """Import verified records without running an extractor. The caller controls the transaction."""
    return _import(conn, data_dir, _REPORTS)


def import_tenders(conn, data_dir):
    """Import historical bid schedules and their separately attested award decisions."""
    return _import(conn, data_dir, _TENDERS)


def _import(conn, data_dir, records):
    buyer = conn.execute("SELECT id FROM buyer WHERE slug=?", (_BUYER,)).fetchone()
    if not buyer:
        raise ValueError("The Toronto Public Library buyer is missing")
    buyer_id = buyer[0]
    additions = tpl_history._documents_to_add(conn, data_dir, _documents(records), _pdftotext)
    # Roll back earlier alias changes if any later report or prior record conflicts.
    if not conn.in_transaction:
        conn.execute("BEGIN")
    conn.execute("SAVEPOINT tpl_archives")
    try:
        return _import_verified(conn, buyer_id, records, additions)
    except Exception:
        conn.execute("ROLLBACK TO tpl_archives")
        raise
    finally:
        conn.execute("RELEASE tpl_archives")


def _with_continuations(conn, records):
    """An import can meet its original or renewal in the other collection."""
    combined = records.copy()
    for url, report in _ALL.items():
        for call in report["calls"]:
            if "continues" not in call:
                continue
            original = _BASE + call["continues"].partition("#")[0]
            if (url in records) == (original in records):
                continue
            other = original if url in records else url
            if tpl_history._held(conn, other, _ALL[other]["sha256"], "agency_board"):
                combined[other] = _ALL[other]
    return combined


def _import_verified(conn, buyer_id, records, additions):
    if records is _REPORTS:
        upgrade_sanderson(conn, buyer_id, staged=records)
    if records is _TENDERS:
        upgrade_iti(conn, buyer_id)
    linked = dict(conn.execute("SELECT native_ref, portal_url FROM agency_solicitation "
                               "WHERE buyer_id=? AND source=? AND portal_url IS NOT NULL", (buyer_id, _SOURCE)))
    expected = {link["native_ref"]: link["portal_url"] for link in reviewed_links(_SOURCE)}
    headings = {}
    bids, awards = [], []
    refs = {}
    included = set()
    for url, report in _with_continuations(conn, records).items():
        # A related report can be present without its own supporting minutes.
        confirmed = url in records or _confirmed(conn, report)
        cached = conn.execute("SELECT result_json FROM extraction_cache WHERE sha256=? AND extractor_version=?",
                              (report["sha256"], EXTRACTOR_VERSION)).fetchone()
        if cached:
            _check_cache(url, report, cached_contracts({"url": url, "result_json": cached[0]}))
        refs[url] = set()
        for call in report["calls"]:
            original = _original(conn, call, records)
            contract = _contract(url, report, call, original=original, confirmed=confirmed)
            ref = contract["reference"]
            refs[url].add(ref)
            if not contract["bids"] and not contract["awards"]:
                continue
            if "continues" in call or "agreement" in call:
                _join_prior_approval(conn, buyer_id, url, report, call, contract)
            header = (contract["title"], contract["posted_date"], contract["closed_date"])
            if headings.setdefault(ref, header) != header:
                raise ValueError(f"Conflicting TPL headings for {ref}")
            _include_related(conn, buyer_id, call, ref, bids, awards, included)
            b, a = tpl_history._observations(buyer_id, url, contract)
            bids.extend(b)
            awards.extend(a)
    _check_sources(conn, buyer_id, refs)
    _agreement_titles(conn, buyer_id, records)
    awarded = {row.native_ref for row in awards}
    calls, restore = [], set()
    for ref, (title, posted, closed) in headings.items():
        portal = linked.get(ref)
        if portal and portal != expected.get(ref):
            raise ValueError(f"Conflicting TPL notice for {ref}")
        status = "awarded" if ref in awarded else None
        # A prior staff-only replay can have published the exact bidders
        # without any approval. Let the full comparison check every field.
        if status and conn.execute("""
            SELECT 1 FROM agency_solicitation
            WHERE buyer_id=? AND native_ref=? AND source=? AND status IS NULL
        """, (buyer_id, ref, _SOURCE)).fetchone():
            status = None
            restore.add(ref)
        calls.append(AgencySolicitation(buyer_id, ref, title, status, posted, closed, portal_url=portal, source=_SOURCE))
    counts = import_agency_rows(
        conn, buyer_id, additions, {"agency_solicitation": calls, "agency_bid": bids, "agency_award": awards},
        lambda value: normalize_agency_reference(_BUYER, value),
    )
    conn.executemany("""
        UPDATE agency_solicitation SET status='awarded'
        WHERE buyer_id=? AND native_ref=? AND source=? AND status IS NULL
    """, [(buyer_id, ref, _SOURCE) for ref in restore])
    apply_reviewed_links(conn, buyer_id, _SOURCE)
    return counts

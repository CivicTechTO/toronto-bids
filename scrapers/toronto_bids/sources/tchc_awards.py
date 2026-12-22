"""Import named TCHC awards and work orders from the annual procurement tables."""

from collections import defaultdict
from dataclasses import astuple, fields, replace
from importlib import resources
from pathlib import Path
import re
import tomllib

from toronto_bids.linking.agency_reference import comparison_reference, normalize_agency_reference
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf
from toronto_bids.sources.reviewed import missing_rows, verify_pdf
from toronto_bids.store import db

_BUYER = "toronto-community-housing"
_SOURCE = "tchc_awards"
_HISTORY = "tchc_history"
_NUMBER = re.compile(r"(?<!\d)\d{5}(?!\d)")
_DATA = tomllib.loads(resources.files("toronto_bids.data").joinpath("tchc_awards.toml").read_text())
AWARDS = _DATA["awards"]
WINNING = _DATA["winning"]["entries"]
HISTORY = _DATA["history"]
APPROVALS = _DATA["orders"]["approvals"]
REPORTS = {item["year"]: _DATA["reports"][item["year"]] for item in AWARDS}
LEGACY_REPORTS = _DATA["reports"]


def url(year):
    return "https://torontohousing.ca/sites/default/files/2023-03/" + _DATA["reports"][year]["file"]


def _buyer_id(conn):
    buyer = conn.execute("SELECT id FROM buyer WHERE slug=?", (_BUYER,)).fetchone()
    if not buyer:
        raise ValueError("The shared housing buyer is missing")
    return buyer[0]


def _portal_url(item):
    return "https://torontohousing.bonfirehub.ca/opportunities/" + item["notice"]


def _documents(conn, data_dir, reports):
    folder = Path(data_dir) / "agencies/tchc_awards"
    for year, doc in reports.items():
        digest = doc["sha256"]
        path = folder / (digest + ".pdf")
        if not path.is_file():
            raise FileNotFoundError(f"Missing {year} TCHC public procurement awards PDF at {path}")
        verify_pdf(path, digest)
        held = conn.execute(
            "SELECT kind,sha256,http_status FROM background_pdf WHERE url=?", (url(year),)
        ).fetchone()
        if not held:
            yield BackgroundPdf(url(year), kind=_SOURCE, sha256=digest, local_path=str(path))
        elif tuple(held) != (_SOURCE, digest, None):
            raise ValueError(f"Conflicting TCHC awards report at {url(year)}")


def _lines(buyer_id, ref, item, source):
    """Retain separate prices, leaving shared totals on the review record only."""
    if "roster" in item:
        names = item["roster"]
        if (not isinstance(names, list) or not names
                or len({name.strip().casefold() for name in names if name.strip()}) != len(names)
                or any(key in item for key in ("supplier", "allocations", "amount", "total", "shared"))):
            raise ValueError(f"Ambiguous TCHC roster for {item['reference']}")
        for name in names:
            yield AgencyAward(
                buyer_id, ref, name, source=source, report_url=f"{url(item['year'])}#page={item['page']}",
            )
        return
    if "shared" in item:
        group = item["shared"]
        names = group["suppliers"]
        distinct = {name.strip().casefold() for name in names}
        if (len(names) < 2 or "" in distinct or len(distinct) != len(names)
                or not group.get("total") or "amount" in group or "amount" in item or "supplier" in item
                or ("allocations" in item and not group.get("lot"))):
            raise ValueError(f"Ambiguous TCHC shared amount for {item['reference']}")
        for name in names:
            yield AgencyAward(
                buyer_id, ref, name, source=source, lot=group.get("lot"),
                report_url=f"{url(item['year'])}#page={group['page']}",
            )
        if "allocations" not in item:
            return
    allocated = item.get("allocations", [item])
    lots = [row.get("lot") for row in allocated]
    suppliers = {row["supplier"].casefold() for row in allocated}
    if any(lots):
        distinct = all(lots) and len(set(lots)) == len(lots)
    else:
        distinct = len(suppliers) == len(allocated)
    if not allocated or not distinct or ("allocations" in item and "amount" in item):
        raise ValueError(f"Ambiguous TCHC allocation for {item['reference']}")
    for row in allocated:
        yield AgencyAward(
            buyer_id, ref, row["supplier"], row["amount"], source=source, lot=row.get("lot"),
            report_url=f"{url(item['year'])}#page={row['page']}",
        )


def _awards(conn, buyer_id):
    listings = defaultdict(list)
    for row in conn.execute(
        """SELECT native_ref, portal_url, title, closing_date, buyer_label, source, status
           FROM portal_listing WHERE buyer_id=?""", (buyer_id,)
    ):
        for number in set(_NUMBER.findall(row["native_ref"] or "")):
            listings[number].append(row)

    for item in AWARDS:
        number, = _NUMBER.findall(item["reference"])
        portal_url = _portal_url(item)
        expected = (item["portal_ref"], portal_url, item["portal_title"], item["closing_date"],
                    "Toronto Community Housing", "bonfire")
        matches = listings[number]
        if (len(matches) != 1 or matches[0][:-1] != expected
                or matches[0]["status"] not in ("Closed", "Awarded")):
            raise ValueError(f"Missing, ambiguous or changed TCHC listing for {item['reference']}")
        # Use the stable notice key directly. Keep the printed RFx in portal_listing.
        yield from _lines(buyer_id, portal_url, item, _SOURCE)


def _winning_prices(buyer_id, awards):
    """Keep each 2019 winning bid beside its separately reported 2020 award."""
    references = {_portal_url(item): item["reference"] for item in AWARDS if item["year"] == "2020"}
    priced = defaultdict(list)
    for award in awards:
        if award.native_ref in references and award.award_amount_numeric is not None:
            key = (references[award.native_ref], award.lot, award.supplier_name_raw, award.award_amount)
            priced[key].append(award.native_ref)
    seen = set()
    for page, ref, lot, winner, price, supplier, amount in WINNING:
        urls = priced.pop((ref, lot or None, supplier, amount), [])
        identity = (ref, lot, winner.strip().casefold())
        if len(urls) != 1 or identity in seen or not identity[-1] or page not in (7, 8):
            raise ValueError(f"Ambiguous TCHC winning bid for {ref}")
        seen.add(identity)
        bid = AgencyBid(
            buyer_id, urls[0], winner, price, source=_SOURCE, lot=lot or None,
            report_url=f"{url('2019')}#page={page}", price_header="Total of Winning Bids",
            result_stage="Winning bid (2019 public procurement awards)", status="not_stated",
        )
        if bid.bid_price_numeric is None:
            raise ValueError(f"Invalid TCHC winning price for {ref}")
        yield bid


def _check_overlaps(conn, buyer_id, additions, *, bids=False):
    """Guard new imports only. A later Board entry can be an extension of the contract."""
    urls = {row.native_ref for row in additions}
    calls = {comparison_reference(_BUYER, item["reference"]) for item in AWARDS if _portal_url(item) in urls}
    numbers = {number for call in calls for number in _NUMBER.findall(call)}
    if bids:
        table, columns = "agency_bid", "a.bidder_name_raw, a.bid_price_numeric"
        amounts = {(a.bidder_name_raw, a.bid_price_numeric) for a in additions}
    else:
        table, columns = "agency_award", "a.supplier_name_raw, a.award_amount_numeric"
        # Unpriced work with a common supplier on a different call is not a price match.
        amounts = {(a.supplier_name_raw, a.award_amount_numeric) for a in additions if a.award_amount_numeric is not None}
    for ref, linked, supplier, amount in conn.execute(
        f"""SELECT a.native_ref, s.portal_url, {columns}
            FROM {table} a LEFT JOIN agency_solicitation s
              ON s.buyer_id=a.buyer_id AND s.native_ref=a.native_ref
            WHERE a.buyer_id=? AND a.source IS NOT ?""", (buyer_id, _SOURCE)
    ):
        # A VAC or PP call can share five digits with another competition.
        same_call = numbers.intersection(_NUMBER.findall(ref)) and comparison_reference(_BUYER, ref) in calls
        if ref in urls or linked in urls or ref in numbers or same_call or (supplier, amount) in amounts:
            raise ValueError(f"Possible overlap with an existing TCHC {table} at {ref}")


def _apply(conn, rows, corrections=()):
    """Keep an interrupted upgrade from leaving only some of the changes."""
    if not conn.in_transaction:
        conn.execute("BEGIN")
    conn.execute("SAVEPOINT tchc_annual")
    try:
        for row in rows:
            db.upsert_row(conn, row, overwrite=False)
        for old, new in corrections:
            # Keep the original ID and supplier association. Recheck every
            # source field in case the incumbent changed since validation.
            fields_match = " AND ".join(f"{f.name} IS ?" for f in fields(old))
            result = conn.execute(
                f"""UPDATE agency_award SET award_amount=?, award_amount_numeric=?, award_date=?, report_url=?,
                    staff_report_url=?
                    WHERE {fields_match}""",
                (new.award_amount, new.award_amount_numeric, new.award_date, new.report_url, new.staff_report_url, *astuple(old)),
            )
            if result.rowcount != 1:
                raise ValueError(f"Changed TCHC annual entry for {old.native_ref}")
    except Exception:
        conn.execute("ROLLBACK TO tchc_annual")
        raise
    finally:
        conn.execute("RELEASE tchc_annual")


def _approval(conn, awards, prior, approved):
    """Accept either the exact incumbent or its documented replacement on replay."""
    ref = prior.native_ref
    if awards.count(prior) != 1:
        raise ValueError(f"Changed TCHC annual evidence for {ref}")
    columns = ", ".join(f.name for f in fields(AgencyAward))
    held = [tuple(row) for row in conn.execute(
        f"SELECT {columns} FROM agency_award WHERE buyer_id=? AND source=? AND native_ref=?",
        (prior.buyer_id, prior.source, ref),
    )]
    if held == [astuple(prior)]:
        # The full collection check below still expects the old row.
        return [(prior, approved)]
    if held and held != [astuple(approved)]:
        raise ValueError(f"Conflicting TCHC annual approval for {ref}")
    awards[awards.index(prior)] = approved
    return []


def _west_approval(conn, buyer, awards):
    """The exact OUW approval includes an option. Preserve the named annual supplier."""
    from toronto_bids.sources import tchc_decisions

    pest = tchc_decisions.EVIDENCE["pest"]
    path, digest, *_ = pest["report"]
    staff = tchc_decisions.BASE + path
    report = conn.execute(
        "SELECT kind,sha256,http_status FROM background_pdf WHERE url=?", (staff,),
    ).fetchone()
    if not report or tuple(report) != ("agency_board", digest, None):
        raise ValueError(f"Missing or changed TCHC west pest management report at {staff}")
    item = pest["west"]
    matches = [a for a in AWARDS if a["reference"] == item["ref"] and a["notice"] == item["notice"]]
    if len(matches) != 1:
        raise ValueError("Changed TCHC west pest management notice")
    year, page, amount = item["annual"]
    prior = AgencyAward(
        buyer, _portal_url(item), item["supplier"], amount, source=_SOURCE, report_url=f"{url(year)}#page={page}",
    )
    approved = replace(prior, award_amount=item["amount"], award_date=item["date"].isoformat(), staff_report_url=staff)
    return _approval(conn, awards, prior, approved)


def import_awards(conn, data_dir):
    """Verify the complete collection and all archived notices before adding any records."""
    buyer_id = _buyer_id(conn)
    documents = list(_documents(conn, data_dir, REPORTS))
    awards = list(_awards(conn, buyer_id))
    bids = list(_winning_prices(buyer_id, awards))
    corrections = _west_approval(conn, buyer_id, awards)
    where = "buyer_id=? AND source=?"
    params = (buyer_id, _SOURCE)
    awards = missing_rows(conn, "agency_award", awards, where, params)
    if awards or corrections:
        _check_overlaps(conn, buyer_id, awards + [row for correction in corrections for row in correction])
    if bids:
        bids = missing_rows(conn, "agency_bid", bids, where, params)
    elif conn.execute(f"SELECT 1 FROM agency_bid WHERE {where}", params).fetchone():
        raise ValueError("Missing TCHC winning bid evidence")
    if bids:
        _check_overlaps(conn, buyer_id, bids, bids=True)
    _apply(conn, documents + awards + bids, corrections)
    return {"agency_award": len(awards) + len(corrections), "agency_bid": len(bids)}


def _history_numbers(value):
    """The after-hours change prints its 2014 call with a slash."""
    return _NUMBER.findall(re.sub(r"(?<!\d)167\s*[/–-]\s*14(?!\d)", "16714", value))


def _check_history(conn, buyer_id, awards, increases):
    """Exclude overlaps apart from independently checked increases under the same call."""
    numbers = {number for a in awards for number in _history_numbers(a.native_ref)}
    amounts = {(a.supplier_name_raw, a.award_amount_numeric) for a in awards if a.award_amount_numeric is not None}
    for ref, title, supplier, amount, source, linked, status in conn.execute(
        """SELECT native_ref, title, NULL, NULL, source, portal_url, status FROM portal_listing WHERE buyer_id=:buyer
           UNION ALL SELECT native_ref, title, NULL, NULL, source, portal_url, status FROM agency_solicitation
             WHERE buyer_id=:buyer AND source IS NOT :history
           UNION ALL SELECT native_ref, NULL, NULL, NULL, source, NULL, NULL FROM agency_bid
             WHERE buyer_id=:buyer AND source IS NOT :history
           UNION ALL SELECT native_ref, NULL, supplier_name_raw, award_amount_numeric, source, NULL, NULL
             FROM agency_award WHERE buyer_id=:buyer AND source IS NOT :history""", {"buyer": buyer_id, "history": _HISTORY}
    ):
        # The heading and the single voted increase were checked against their
        # original reports. Any other bid or notice under either call is a conflict.
        if ref in increases and source == "tchc_board" and not linked and (title or supplier):
            continue
        # The 2020 spending increase cites the 2019 roster's parent call.
        if (ref, title, source, linked, status) == (
            "TCHC:2020-60", "Additional spending for demand general repairs, VAC 20315 under RFP 18036",
            "tchc_votes", None, "awarded",
        ):
            continue
        # A report or listing URL can contain an unrelated five-digit database ID.
        reference = "" if (ref or "").startswith("http") else ref or ""
        if (numbers.intersection(_history_numbers(reference + " " + (title or "")))
                or (supplier, amount) in amounts):
            raise ValueError(f"Possible overlap with a historical Housing call at {ref or title}")


def _original_contracts(conn, buyer_id):
    """Match the annual winning totals to the original terms behind two later increases."""
    from toronto_bids.sources import tchc_decisions

    decisions = tchc_decisions.EVIDENCE["decision"]
    for change in decisions:
        if "original" not in change:
            continue
        ref = change["ref"]
        original = change["original"]
        proof = change
        if "confirmation" in original:
            proof, = (d for d in decisions if d["ref"] == original["confirmation"])
        staff = tchc_decisions.BASE + change["reports"][0][0]
        path, digest, *_ = proof["reports"][0]
        approval = tchc_decisions.BASE + path
        heading = conn.execute("""
            SELECT title,status,portal_url,source FROM agency_solicitation WHERE buyer_id=? AND native_ref=?
        """, (buyer_id, ref)).fetchone()
        if not heading:
            # Standalone annual archives may predate these Board reports. An existing
            # increase or previously recorded original must still have a heading.
            if conn.execute("""
                SELECT 1 FROM agency_award WHERE buyer_id=? AND native_ref=?
                UNION ALL SELECT 1 FROM background_pdf WHERE url=?
            """, (buyer_id, ref, staff)).fetchone():
                raise ValueError(f"Missing TCHC heading for {ref}. Run the TCHC Board backfill first.")
            continue
        titles = {change["title"], *(report[5]["title"] for report in change["reports"])}
        if heading[0] not in titles or tuple(heading[1:]) != ("awarded", None, "tchc_board"):
            raise ValueError(f"Changed TCHC heading for {ref}")
        allowed = {tchc_decisions.BASE + r[0]: r[1] for r in change["reports"]}
        day = change["date"].isoformat()
        minutes = tchc_decisions.BASE + tchc_decisions.EVIDENCE["minutes"][day][0]
        (name, amount), = change["awards"]
        rows = conn.execute("""
            SELECT supplier_name_raw,award_amount,award_date,report_url,lot,staff_report_url
            FROM agency_award WHERE buyer_id=? AND native_ref=? AND source='tchc_board'
        """, (buyer_id, ref)).fetchall()
        expected = (name, amount, day, f"{minutes}#page={change['page']}", None)
        if len(rows) != 1 or rows[0][:-1] != expected or rows[0][-1] not in allowed:
            raise ValueError(f"Changed TCHC increase for {ref}")
        for url_, sha in {staff: allowed[staff], approval: digest, rows[0][-1]: allowed[rows[0][-1]]}.items():
            report = conn.execute(
                "SELECT kind,sha256,http_status FROM background_pdf WHERE url=?", (url_,)
            ).fetchone()
            if not report or tuple(report) != ("agency_board", sha, None):
                raise ValueError(f"Missing or changed TCHC contract evidence for {ref} at {url_}")
        award = AgencyAward(
            buyer_id, ref, original["supplier"], original["amount"], source=_HISTORY, lot=original["lot"],
            award_date=original["date"].isoformat(), report_url=f"{approval}#page={original['page']}",
            staff_report_url=staff,
        )
        page, winner, price, stage = original["winning"]
        bid = AgencyBid(
            buyer_id, ref, winner, price, source=_HISTORY, price_header="Total of Winning Bids",
            report_url=f"{url('2018')}#page={page}", result_stage=stage, status="not_stated",
        )
        yield award, bid


def _torbolton(conn, buyer_id):
    """The annual award alone omits the termination and subsequent direct appointment."""
    item = _DATA["torbolton"]
    report = conn.execute(
        "SELECT kind,sha256,http_status FROM background_pdf WHERE url=?", (item["report"],)
    ).fetchone()
    if not report or report["http_status"] is not None:
        return []
    if (report["kind"] != "agency_board" or report["sha256"] != item["sha256"]
            or item["reference"] != "RFP-19077" or "allocations" in item):
        raise ValueError("Changed TCHC evidence for RFP 19077")
    return [AgencyBid(
        buyer_id, "RFP 19077", item["second"], source=_HISTORY, status="not_stated",
        result_stage="Second-ranked proponent", report_url=item["report"] + "#page=2",
    )]


def _orders():
    """Keep each VAC or change number distinct from similarly numbered RFx notices."""
    orders = _DATA["orders"]
    yield from orders["additional"]
    for page, key, amount, scope, *package in orders["turner"]:
        lot = f"Turner tender package {package[0]}" if package else None
        yield dict(year="2020", page=page, reference=key.replace("VAC-", "VAC "),
                   amount=amount, supplier=orders["turner_supplier"], lot=lot,
                   scope=f"{lot} – {scope}" if lot else scope)
    for year, page, key, amount, supplier, scope in orders["changes"]:
        yield dict(year=year, page=page, reference=key.replace("CO-VAC-", "VAC "),
                   amount=amount, supplier=supplier, scope=f"Change order – {scope}")


def _change_approvals(conn, data_dir, buyer, awards, documents):
    """Use the dated motion where it identifies the exact annual change."""
    from toronto_bids.sources import tchc_votes

    if len({row[0] for row in APPROVALS}) != len(APPROVALS):
        raise ValueError("Repeated TCHC change approval")
    keys = {day.strftime("board_%Y_%m_%d") for _, _, _, _, _, day, _, _ in APPROVALS}
    documents.extend(tchc_votes.minute_receipts(conn, data_dir, keys=sorted(keys)))
    corrections = []
    for ref, year, page, supplier, original, day, limit, _ in APPROVALS:
        prior = AgencyAward(buyer, ref, supplier, original, source=_HISTORY, report_url=f"{url(year)}#page={page}")
        motion = tchc_votes.MINUTES[day.strftime("board_%Y_%m_%d")][0]
        approved = replace(prior, award_date=day.isoformat(), award_amount=limit, report_url=motion)
        corrections.extend(_approval(conn, awards, prior, approved))
    return corrections


def import_legacy(conn, data_dir):
    """Keep the public call or order and its scope where there is no archived notice."""
    buyer_id = _buyer_id(conn)
    documents = list(_documents(conn, data_dir, LEGACY_REPORTS))
    bids = _torbolton(conn, buyer_id)
    headings, awards = [], []
    items = [*HISTORY, *_orders()]
    if bids:
        items.append(_DATA["torbolton"])
    for item in items:
        ref = normalize_agency_reference(_BUYER, item["reference"])
        headings.append(AgencySolicitation(buyer_id, ref, title=item["scope"], status="awarded", source=_HISTORY))
        awards.extend(_lines(buyer_id, ref, item, _HISTORY))
    corrections = _change_approvals(conn, data_dir, buyer_id, awards, documents)
    increases = set()
    for original, winning in _original_contracts(conn, buyer_id):
        increases.add(original.native_ref)
        awards.append(original)
        bids.append(winning)
    _check_history(conn, buyer_id, awards + [new for _, new in corrections], increases)
    where = "buyer_id=? AND source=?"
    params = (buyer_id, _HISTORY)
    headings = missing_rows(conn, "agency_solicitation", headings, where, params)
    awards = missing_rows(conn, "agency_award", awards, where, params)
    if bids:
        bids = missing_rows(conn, "agency_bid", bids, where, params)
    elif conn.execute(f"SELECT 1 FROM agency_bid WHERE {where}", params).fetchone():
        raise ValueError("Missing TCHC bid evidence for RFP 19077")
    _apply(conn, documents + headings + awards + bids, corrections)
    return {"agency_solicitation": len(headings), "agency_award": len(awards) + len(corrections), "agency_bid": len(bids)}

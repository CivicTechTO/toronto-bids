"""Published Exhibition Place tabulations and original approvals predating the TMMIS capture."""

from dataclasses import astuple, fields, replace
from importlib import resources
import re
import tomllib

from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation


_DATA = tomllib.loads(resources.files("toronto_bids.data").joinpath("ep_schedules.toml").read_text(encoding="utf-8"))
REPORTS = {key: tuple(value) for key, value in _DATA["files"].items()}
CALLS = _DATA["calls"]
_SOURCE = "ep_history"
_ITEM = "https://secure.toronto.ca/council/agenda-item.do?item="


def _page(reports, key, page):
    return f"{reports[key][0]}#page={page}"


def comparison_numbers(item):
    """Possible City identifiers and both printed identifiers when a tender also names a contract."""
    return set(item.get("city_checks", [])) | {
        re.sub(r"\D", "", item[field]) for field in ("reference", "contract") if field in item
    }


def _check_city(conn, checks, bids, awards):
    # A recovered Council link may itself be wrong, as for sewer tender 69-2016.
    # Check the named firm before treating that indirect link as a possible overlap.
    numbers = set().union(*checks.values())
    names = {(n, b.bidder_name_raw.casefold()) for b in bids for n in checks.get(b.native_ref, ())}
    for doc, ref, linked, firm in conn.execute("""
        SELECT b.document_number, b.reference, l.document_number, b.bidder_name_raw
        FROM bid b LEFT JOIN solicitation_link l USING(reference)
    """):
        if (any(re.sub(r"\D", "", field or "") in numbers for field in (doc, ref))
                or (linked, firm.casefold()) in names):
            raise ValueError("Conflicting City bid for an Exhibition Place schedule")

    # The City can already report a different lot under the same number.
    amounts = {(n, a.award_amount_numeric) for a in awards if a.award_amount_numeric is not None
               for n in checks.get(a.native_ref, ())}
    if any(tuple(r) in amounts for r in conn.execute("SELECT document_number, award_amount_numeric FROM award")):
        raise ValueError("Conflicting City award for an Exhibition Place schedule")


def _check_bids(conn, buyer, bids, calls):
    # Tender opening is a useful collision check, never proof of the submission deadline.
    dates = {c.native_ref: c.closing_date for c in calls}
    dates.update({item["reference"]: item["opened"] for item in CALLS.values() if "opened" in item})
    pairs = {(dates[b.native_ref], b.bidder_name_raw.casefold()) for b in bids if dates[b.native_ref]}
    for ref, day, bidder in conn.execute("""
        SELECT s.native_ref, s.closing_date, b.bidder_name_raw
        FROM agency_solicitation s JOIN agency_bid b USING (buyer_id, native_ref)
        WHERE s.buyer_id=?
    """, (buyer,)):
        if ref not in dates and (day, bidder.casefold()) in pairs:
            raise ValueError(f"Conflicting Exhibition Place bidder on {day}")


def _quotes(buyer, ref, report, item):
    for supplier, status, *prices in item.get("bids", []):
        for year, price in enumerate(prices or [None]):
            lot = item.get("lot")
            header = item.get("header")
            if "years" in item:
                lot = header = item["years"][year]
            elif len(prices) > 1:
                lot = f"Option year {year}" if year else "Initial term"
                if year:
                    header = lot
            no_bid = price == "No Bid"
            yield AgencyBid(
                buyer, ref, supplier, None if no_bid else price,
                report_url=f"{report}#page={item['bid_page']}", source=_SOURCE,
                hst_basis=item.get("hst"), price_header=header,
                status="no_bid" if no_bid else status, result_stage=item["stage"], lot=lot,
            )


def _approval(reports, key, item):
    if "minutes" in item:
        date = item["minutes"]
        return date, _page(reports, date, item["decision_page"])
    if "engaged" in item:
        return item["engaged"], _page(reports, key, item["decision_page"])
    if item.get("adopted"):
        return None, _ITEM + item["item"]
    return None, None


def _expected(conn, old, new, updates):
    """Upgrade only the exact former history after the whole batch passes the usual checks."""
    if old == new:
        return new
    table = "agency_solicitation" if isinstance(old, AgencySolicitation) else "agency_award"
    conditions = " AND ".join(f"{field.name} IS ?" for field in fields(old))
    row = conn.execute(f"SELECT id FROM {table} WHERE {conditions}", astuple(old)).fetchone()
    if not row:
        return new
    updates.append((row[0], new))
    return old


def upgrade(conn, updates):
    """Preserve IDs and supplier assignments on previously imported unpriced histories."""
    for row_id, row in updates:
        if isinstance(row, AgencySolicitation):
            conn.execute("""
                UPDATE agency_solicitation SET title=?, posted_date=?, closing_date=? WHERE id=?
            """, (row.title, row.posted_date, row.closing_date, row_id))
        else:
            conn.execute("""
                UPDATE agency_award SET award_date=?, award_amount=?, award_amount_numeric=?,
                    report_url=?, staff_report_url=? WHERE id=?
            """, (row.award_date, row.award_amount, row.award_amount_numeric,
                  row.report_url, row.staff_report_url, row_id))


def add_schedules(conn, buyer, reports, histories, calls, bids, awards):
    """Attach the original records to the existing keys, keeping prior service terms separate."""
    updates = []
    checks = {}
    call_index = {call.native_ref: i for i, call in enumerate(calls)}
    by_ref = {}
    for i, award in enumerate(awards):
        by_ref.setdefault(award.native_ref, []).append(i)
    for key, item in CALLS.items():
        report = reports[key][0]
        if "history" in item:
            date, vote = _approval(reports, key, item)
            doc = item["history"]
            ref = _page(reports, doc, histories[doc][0])
            idx = call_index[ref]
            old = calls[idx]
            new = replace(old, title=item.get("title", old.title), posted_date=item.get("issued"),
                          closing_date=item.get("closed"))
            calls[idx] = _expected(conn, old, new, updates)
            for i in by_ref[ref]:
                prior = awards[i]
                revised = replace(
                    prior, award_date=None if item.get("withhold_date") else date or prior.award_date,
                    award_amount=item.get("amount"), report_url=vote or prior.report_url, staff_report_url=report,
                )
                awards[i] = _expected(conn, prior, revised, updates)
        else:
            ref = item.get("reference", report)
            calls.append(AgencySolicitation(buyer, ref, item["title"], "awarded", item.get("issued"),
                                            item.get("closed"), source=_SOURCE))

        checks[ref] = comparison_numbers(item)
        for table in (item, *item.get("tables", [])):
            source = table.get("file", key)
            bids.extend(_quotes(buyer, ref, reports[source][0], table))
            # Overlapping City awards contribute only the Board tabulation. An extension
            # can have a separate award for an additional lot of the original tender.
            if "winner" in table:
                day, decision = _approval(reports, source, table)
                awards.append(AgencyAward(buyer, ref, table["winner"], table.get("amount"), award_date=day,
                                          report_url=decision, staff_report_url=reports[source][0],
                                          source=_SOURCE, lot=table.get("lot")))
        if "cancelled" in item:
            page, issued, closed, title = item["cancelled"]
            calls.append(AgencySolicitation(buyer, _page(reports, key, page), title, "cancelled",
                                            issued, closed, source=_SOURCE))
        if "earlier" in item:
            page, approved, title, name = item["earlier"]
            earlier = _page(reports, key, page)
            source = _page(reports, *item["earlier_minutes"]) if "earlier_minutes" in item else earlier
            calls.append(AgencySolicitation(buyer, earlier, title, "awarded", source=_SOURCE))
            awards.append(AgencyAward(buyer, earlier, name, award_date=approved or None,
                                      report_url=source, source=_SOURCE))

    # Compare against the reviewed values, even when upgrading an older unpriced history.
    revised = {row.native_ref: row for _, row in updates if isinstance(row, AgencySolicitation)}
    _check_bids(conn, buyer, bids, [revised.get(c.native_ref, c) for c in calls])
    _check_city(conn, checks, bids, [*awards, *(row for _, row in updates if isinstance(row, AgencyAward))])
    return updates

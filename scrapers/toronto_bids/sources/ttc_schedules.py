"""Replace combined TTC bid prices with the published items in the same report."""

from dataclasses import astuple, fields, replace
from importlib import resources
from pathlib import Path
import tomllib

from toronto_bids.models import AgencyBid
from toronto_bids.sources.reviewed import verify_pdf
from toronto_bids.sources.ttc_review import BOARD
from toronto_bids.store import db


def reports():
    source = resources.files("toronto_bids.data").joinpath("ttc_schedules.toml")
    return tomllib.loads(source.read_text(encoding="utf-8"))["reports"]


def _prices(original, report, bid):
    if "prices" not in bid:
        return [original]
    lots = report["lots"]
    stages = report.get("stages", [original.result_stage] * len(lots))
    rows = []
    for price, lot, header, stage in zip(bid["prices"], lots, report["headers"], stages, strict=True):
        if not price:
            continue
        declined = price == "No Bid"
        rows.append(replace(
            original, lot=lot, result_stage=stage, price_header=header,
            bid_price=None if declined else price, status="no_bid" if declined else original.status,
            hst_basis=None if declined else original.hst_basis,
        ))
    if not any(row.bid_price for row in rows):
        raise ValueError(f"Empty TTC price schedule at {original.report_url}")
    # Preserve the original bid ID on a submitted price, even if the first cell says No Bid.
    return sorted(rows, key=lambda row: row.status == "no_bid")


def _changes(conn, buyer, report):
    url = report["url"]
    ref = report.get("reference", url)
    if not url.startswith(BOARD) or not conn.execute("""
        SELECT 1 FROM background_pdf p, agency_solicitation s
        WHERE p.url=? AND p.kind='ttc_board' AND p.sha256=? AND p.http_status IS NULL
          AND s.buyer_id=? AND s.source='ttc_board' AND s.native_ref=? AND s.title=?
    """, (url, report["sha256"], buyer, ref, report["title"])).fetchone():
        raise ValueError(f"Missing or conflicting TTC schedule evidence at {url}")

    lots = report["lots"]
    bids = report["bids"]
    if (not lots or not all(lots) or len(lots) != len(set(lots)) or not bids
            or len({b["name"] for b in bids}) != len(bids)):
        raise ValueError(f"Ambiguous TTC schedule at {url}")
    original = {}
    for bid in bids:
        prior = AgencyBid(
            buyer, ref, bid["name"], bid.get("old"), report_url=url, source="ttc_board",
            hst_basis=bid.get("basis"), status=bid["status"], result_stage="Board report",
        )
        original[astuple(prior)] = _prices(prior, report, bid)

    return _replacements(conn, buyer, ref, url, original)


def _replacements(conn, buyer, ref, url, original, *, allow_new=False):
    # A partial or changed projection needs review before any prices can move.
    columns = ", ".join(f.name for f in fields(AgencyBid))
    existing = {tuple(row)[1:]: row[0] for row in conn.execute(f"""
        SELECT id, {columns} FROM agency_bid
        WHERE buyer_id=? AND (native_ref=? OR report_url=?)
    """, (buyer, ref, url))}
    if not existing and allow_new and not conn.execute(
        "SELECT 1 FROM agency_solicitation WHERE buyer_id=? AND native_ref=?", (buyer, ref),
    ).fetchone():
        return []
    if existing.keys() == {astuple(row) for rows in original.values() for row in rows}:
        return []
    if existing.keys() != original.keys():
        raise ValueError(f"Conflicting TTC bid schedule at {url}")
    return [(existing[old], rows) for old, rows in original.items() if astuple(rows[0]) != old]


def supplemental_prices(conn, bids, schedule):
    """Accept a new call, the entire prior submission list or its complete price schedule."""
    if not bids:
        raise ValueError("Missing TTC schedule bidders")
    first = bids[0]
    lots = schedule["lots"]
    prices = schedule["prices"]
    names = {b.bidder_name_raw for b in bids}
    if (len(names) != len(bids) or not prices or not prices.keys() <= names
            or not lots or not all(lots) or len(lots) != len(set(lots))):
        raise ValueError(f"Ambiguous TTC schedule at {first.report_url}")
    original = {}
    for bid in bids:
        cells = prices.get(bid.bidder_name_raw)
        rows = _prices(bid, schedule, {"prices": cells}) if cells is not None else [bid]
        if bid.bid_price is not None and rows[0].bid_price != bid.bid_price:
            raise ValueError(f"Changed TTC original price at {first.report_url}")
        original[astuple(bid)] = rows
    changes = _replacements(conn, first.buyer_id, first.native_ref, first.report_url, original, allow_new=True)
    if changes:
        # The submissions import verifies the earlier rows before applying these replacements.
        return bids, changes
    return [row for rows in original.values() for row in rows], []


def import_history(conn, data_dir):
    """Verify all reports and projections before writing. The caller owns the transaction."""
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-transit-commission'").fetchone()
    if not buyer:
        raise ValueError("The TTC buyer is missing")
    folder = Path(data_dir) / "agencies/ttc_history/documents"
    scheduled = set()
    changes = []
    for report in reports():
        ref = report.get("reference", report["url"])
        if ref in scheduled:
            raise ValueError(f"Duplicate TTC schedule for {ref}")
        scheduled.add(ref)
        verify_pdf(folder / (report["sha256"] + ".pdf"), report["sha256"])
        changes.extend(_changes(conn, buyer[0], report))

    return {"revised_bids": len(changes), "agency_bid": apply_changes(conn, changes)}


def apply_changes(conn, changes):
    """Preserve the existing bid ID on its first price and insert the other lots."""
    added = 0
    for row_id, (first, *rest) in changes:
        conn.execute("""
            UPDATE agency_bid SET lot=?, bid_price=?, bid_price_numeric=?, hst_basis=?,
                status=?, price_header=?, result_stage=?, last_seen=datetime('now') WHERE id=?
        """, (first.lot, first.bid_price, first.bid_price_numeric, first.hst_basis,
              first.status, first.price_header, first.result_stage, row_id))
        for row in rest:
            db.upsert_row(conn, row, overwrite=False)
            added += 1
    return added

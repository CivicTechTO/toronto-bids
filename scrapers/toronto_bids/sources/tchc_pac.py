"""The Q3 2020 TCHC Procurement Awards Committee table, including the winning prices by site."""

from importlib import resources
import re
import tomllib

from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation
from toronto_bids.sources import tchc_awards, tchc_decisions, tchc_votes
from toronto_bids.sources.reviewed import missing_rows
from toronto_bids.store import db


DATA = tomllib.loads(resources.files("toronto_bids.data").joinpath("tchc_pac.toml").read_text("utf-8"))
PACKET = DATA["packet"]
REPORTS = DATA["reports"]
NOTICES = DATA["notices"]
COMMITTEE = DATA["committee"]
_SOURCE = "tchc_pac"
_HUB = COMMITTEE["hubs"]["reference"]
_NUMBER = re.compile(r"(?<!\d)\d{5}(?!\d)")


def documents(data_dir):
    """Reuse the November packet containing both the September minutes and this quarterly attachment."""
    yield from tchc_votes.documents(data_dir, keys=[PACKET])


def _check_history(conn, buyer):
    for url, digest in REPORTS.values():
        report = conn.execute(
            "SELECT kind,sha256,http_status FROM background_pdf WHERE url=?", (url,),
        ).fetchone()
        if not report or tuple(report) != ("agency_board", digest, None):
            raise ValueError(f"Missing or changed TCHC PAC supporting report at {url}")
    # Both the public release and the reviewed Board rebuild already carry
    # the RFP heading. Keep it there, alongside the later changes in scope.
    heading = conn.execute("""
        SELECT title,source,portal_url FROM agency_solicitation WHERE buyer_id=? AND native_ref=?
    """, (buyer, _HUB)).fetchone()
    history = tchc_decisions.EVIDENCE["purchase"]["hub_construction"]
    titles = {history["title"], *history["prior_titles"]}
    if not heading or heading[0] not in titles or tuple(heading[1:]) != ("tchc_board", None):
        raise ValueError("Missing or conflicting TCHC Board heading for RFP 20123-PP")


def _check_notices(conn, buyer):
    rows = conn.execute("""
        SELECT portal_url,native_ref,title,closing_date,status,result_notice,buyer_label,source
        FROM portal_listing WHERE buyer_id=?
    """, (buyer,)).fetchall()
    for number, expected in NOTICES.items():
        matches = [row for row in rows if row[0] == expected[0] or number in _NUMBER.findall(
            (row[1] or "") + " " + (row[2] or ""),
        )]
        if len(matches) != 1:
            raise ValueError(f"Missing or ambiguous TCHC PAC notice for {number}")
        url, ref, title, close, status, result, label, source = matches[0]
        if ([url, ref, (title or "").rstrip(), close, status, result] != expected
                or label != "Toronto Community Housing" or source != "bonfire"):
            raise ValueError(f"Conflicting TCHC PAC notice for {number}")


def _rows(buyer):
    packet = tchc_votes.MINUTES[PACKET][0]
    calls, bids, awards = [], [], []

    def winner(page, date, ref, price, firm, lot, *, stage="Winning bid", award=True):
        url = f"{packet}#page={page}"
        bids.append(AgencyBid(
            buyer, ref, firm, price, report_url=url, status="not_stated", source=_SOURCE,
            lot=lot, price_header=DATA["price_header"], result_stage=f"{stage} (Procurement Awards Committee)",
        ))
        if award:
            awards.append(AgencyAward(
                buyer, ref, firm, price, award_date=date, source=_SOURCE, report_url=url, lot=lot,
            ))

    for page, date, ref, submitted, opened, price, firm, title, lot in COMMITTEE["single"]:
        if not 0 < opened <= submitted:
            raise ValueError(f"Unexpected TCHC PAC counts at {ref}")
        number, = _NUMBER.findall(ref)
        portal = NOTICES[number][0] if number in NOTICES else None
        if number in COMMITTEE["annual"]:
            # The annual collection uses the notice URL as its key. The
            # committee records the winning bid to cents for this one lot.
            winner(page, date, portal, price, firm, lot or None, award=False)
        else:
            calls.append(AgencySolicitation(buyer, ref, title, "awarded", portal_url=portal, source=_SOURCE))
            winner(page, date, ref, price, firm, lot or None)
    hubs = COMMITTEE["hubs"]
    sites = [s[1] for s in hubs["sites"]]
    if len(sites) != len(set(sites)) or hubs["recorded"] not in sites:
        raise ValueError("Ambiguous TCHC PAC site in RFP 20123")
    for page, site, price, firm in hubs["sites"]:
        winner(page, hubs["date"], _HUB, price, firm, site,
               stage=f"Winning bid, {hubs['printed']} as printed", award=site != hubs["recorded"])

    # The 2022 history supplies the exact VAC for this September 2020 change.
    change = COMMITTEE["change"]
    ref = change["reference"]
    calls.append(AgencySolicitation(buyer, ref, change["scope"], "awarded", source=_SOURCE))
    awards.append(AgencyAward(
        buyer, ref, change["supplier"], change["amount"], award_date=change["date"], source=_SOURCE,
        report_url=f"{packet}#page={change['page']}", staff_report_url=REPORTS["pegasus"][0],
    ))
    return {"agency_solicitation": calls, "agency_bid": bids, "agency_award": awards}


def _check_overlaps(conn, buyer, groups):
    # Accept only exact annual facts under these notice keys. Running before
    # the annual collection is safe because it inserts awards and no bids.
    annual = {NOTICES[n][0] for n in COMMITTEE["annual"]}
    expected = [a for item in tchc_awards.AWARDS if (url := tchc_awards._portal_url(item)) in annual
                for a in tchc_awards._lines(buyer, url, item, "tchc_awards")]
    missing_rows(conn, "agency_award", expected,
                 f"buyer_id=? AND native_ref IN ({','.join('?' for _ in annual)})", (buyer, *annual))
    refs = {row.native_ref for row in groups["agency_solicitation"]}
    urls = {v[0] for v in NOTICES.values()}
    numbers = {n for ref in refs for n in _NUMBER.findall(ref)} | NOTICES.keys()
    for table, column in (("agency_solicitation", "portal_url"), ("agency_bid", "report_url"),
                          ("agency_award", "report_url")):
        for ref, source, url in conn.execute(
            f"SELECT native_ref,source,{column} FROM {table} WHERE buyer_id=? AND source IS NOT ?", (buyer, _SOURCE),
        ):
            if table == "agency_award" and ref in annual:
                continue
            if ref in urls or url in urls:
                raise ValueError(f"Conflicting TCHC PAC notice use at {ref}")
            if ref.startswith("http"):
                continue
            # VAC 20033 is an unrelated bulk-repair change. Compare the
            # order number only when a VAC is printed.
            vac = re.search(r"\bVAC[\s#-]*(\d{5})\b", ref, re.I)
            if vac and vac[1] not in COMMITTEE["change"]["reference"]:
                continue
            tokens = set(_NUMBER.findall(ref))
            if ("20123" in tokens and (source != "tchc_board" or ref not in (_HUB, "20123-PP", "RFQ 20123-PP"))
                    or tokens & numbers):
                raise ValueError(f"Conflicting TCHC PAC reference at {ref}")
    for table, column, supplier in (("agency_bid", "bid_price_numeric", "bidder_name_raw"),
                                    ("agency_award", "award_amount_numeric", "supplier_name_raw")):
        existing = conn.execute(
            f"SELECT native_ref,{column},{supplier},lot FROM {table} WHERE buyer_id=? AND source IS NOT ?",
            (buyer, _SOURCE),
        )
        prices = {(tchc_votes._firm(getattr(row, supplier)), getattr(row, column)) for row in groups[table]}
        locations = {(row.lot or "").casefold() for row in groups[table] if row.native_ref == _HUB}
        hub_amounts = {getattr(row, column) for row in groups[table] if row.native_ref == _HUB}
        for ref, value, name, lot in existing:
            if ((tchc_votes._firm(name), value) in prices or
                    ("20123" in ref and (value in hub_amounts or (lot or "").casefold() in locations))):
                raise ValueError(f"Possible repeated TCHC PAC price or site at {ref}")


def import_pac(conn, data_dir):
    """Check the whole committee return and all overlaps before adding any purchases."""
    buyer = tchc_awards._buyer_id(conn)
    receipts = list(tchc_votes.minute_receipts(conn, data_dir, keys=[PACKET]))
    _check_history(conn, buyer)
    _check_notices(conn, buyer)
    groups = _rows(buyer)
    _check_overlaps(conn, buyer, groups)
    additions = {table: missing_rows(conn, table, rows, "buyer_id=? AND source=?", (buyer, _SOURCE))
                 for table, rows in groups.items()}
    if not conn.in_transaction:
        conn.execute("BEGIN")
    conn.execute("SAVEPOINT tchc_pac")
    try:
        for row in receipts:
            db.upsert_row(conn, row, overwrite=False)
        for rows in additions.values():
            for row in rows:
                db.upsert_row(conn, row, overwrite=False)
    except Exception:
        conn.execute("ROLLBACK TO tchc_pac")
        raise
    finally:
        conn.execute("RELEASE tchc_pac")
    return {table: len(rows) for table, rows in additions.items()}

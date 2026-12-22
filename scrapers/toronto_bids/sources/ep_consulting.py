"""Consulting orders of Exhibition Place in the City's annual spending registers."""

from importlib import resources
import re
import tomllib

from toronto_bids.models import AgencyAward, AgencySolicitation
from toronto_bids.sources import consulting_registers
from toronto_bids.sources.reviewed import import_agency_rows

_DATA = tomllib.loads(resources.files("toronto_bids.data").joinpath("ep_consulting.toml").read_text("utf-8"))
WORKBOOKS = _DATA["workbooks"]
_ORDERS = _DATA["orders"]
_SOURCE = "ep_consulting"


def documents(data_dir):
    for url, digest in WORKBOOKS.values():
        yield url, consulting_registers.workbook(data_dir, digest), digest


def _numbers(ref):
    # An alternative spelling or one member of a grouped order blocks a
    # duplicate. Never use this as a replacement for the printed order key.
    text = re.sub(r"(?:PURCHASE ORDER|P\.?\s*O\.?|RPGS)(?:\s*NO\.?)?", "", ref, flags=re.I)
    if not re.fullmatch(r"(?:[\d\s#.,/&+-]|SC|FIN|R)+", text, re.I):
        return set()
    return {part.lstrip("0") for part in re.findall(r"\d{4,}", text)}


def _scope(title, firm):
    return tuple(re.sub(r"\W", "", (v or "").casefold()) for v in (title, firm))


def _check_existing(conn, buyer):
    refs = {row[2] for row in _ORDERS}
    numbers = {n for ref in refs for n in _numbers(ref)}
    projects = {_scope(title, firm) for _, _, _, firm, title, _ in _ORDERS}
    titles = {title for title, _ in projects}
    sources = {url for url, _ in WORKBOOKS.values()}
    for ref, title, firm in conn.execute("""
        SELECT s.native_ref,s.title,a.supplier_name_raw FROM agency_solicitation s
        LEFT JOIN agency_award a USING (buyer_id,native_ref) WHERE s.buyer_id=?
    """, (buyer,)):
        scope = _scope(title, firm)
        if ref not in refs and (scope in projects or (firm is None and scope[0] in titles)):
            raise ValueError(f"Conflicting Exhibition Place consulting project at {ref}")
    for table, columns in (
        ("agency_solicitation", "portal_url"),
        ("agency_bid", "report_url"),
        ("agency_award", "report_url,staff_report_url"),
    ):
        for ref, source, *urls in conn.execute(
            f"SELECT native_ref,source,{columns} FROM {table} WHERE buyer_id=?", (buyer,),
        ):
            if ref in refs:
                continue  # import_agency_rows verifies all fields on an exact order match.
            same_file = any(url and url.partition("#")[0] in sources for url in (ref, *urls))
            if source == _SOURCE or same_file or _numbers(ref) & numbers:
                raise ValueError(f"Conflicting Exhibition Place consulting order at {ref}")


def import_orders(conn, data_dir):
    """Record each verified numbered engagement once. Payment columns supply no award values."""
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='exhibition-place'").fetchone()
    if not buyer:
        raise ValueError("The Exhibition Place buyer is missing")
    buyer = buyer[0]
    receipts = [entry for url, path, digest in documents(data_dir)
                if (entry := consulting_registers.receipt(conn, url, path, digest))]
    _check_existing(conn, buyer)
    calls, awards = [], []
    for _, _, ref, firm, title, workbook in _ORDERS:
        calls.append(AgencySolicitation(buyer, ref, title, "awarded", source=_SOURCE))
        awards.append(AgencyAward(buyer, ref, firm, report_url=WORKBOOKS[workbook][0], source=_SOURCE))
    return import_agency_rows(
        conn, buyer, receipts,
        {"agency_solicitation": calls, "agency_bid": [], "agency_award": awards}, lambda ref: ref,
    )

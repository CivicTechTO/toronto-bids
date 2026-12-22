"""Housing orders in City consulting expenditure workbooks, separate from competition results."""

from importlib import resources
from pathlib import Path
import re
import tomllib

from toronto_bids.models import AgencyAward, AgencySolicitation, BackgroundPdf
from toronto_bids.sources import consulting_registers
from toronto_bids.sources.reviewed import import_agency_rows, verify_pdf


_DATA = tomllib.loads(resources.files("toronto_bids.data").joinpath("tchc_consulting.toml").read_text(encoding="utf-8"))
WORKBOOKS = _DATA["workbooks"]
PACKAGES = _DATA["packages"]
NOTICES = _DATA["notices"]
_ORDERS = {
    "tchc_consulting": _DATA["tchc"],
    "tshc_consulting": _DATA["tshc"],
}
_NUMBERS = {row[2] for rows in _ORDERS.values() for row in rows}
# The last two are possible matches by project name. They block duplicates but
# carry no notice link without a printed cross-reference.
_CALLS = {"RFQ250135", "RFP23234", "RFS24-002", "RFP22335", "RFP24112"}


def documents(data_dir):
    """Yield the published URL, local archive path and digest for each source."""
    for url, digest in WORKBOOKS.values():
        yield url, consulting_registers.workbook(data_dir, digest), digest
    for url, digest, _ in PACKAGES.values():
        yield url, Path(data_dir) / "agencies/tshc" / (digest + ".pdf"), digest


def _receipts(conn, data_dir):
    for url, path, digest in documents(data_dir):
        if path.suffix == ".xlsx":
            if item := consulting_registers.receipt(conn, url, path, digest):
                yield item
            continue
        verify_pdf(path, digest)
        held = conn.execute("""
            SELECT kind,sha256,http_status,reference,document_number FROM background_pdf WHERE url=?
        """, (url,)).fetchone()
        if not held:
            yield BackgroundPdf(url, kind="tshc_board", sha256=digest, local_path=str(path))
        elif tuple(held) != ("tshc_board", digest, None, None, None):
            raise ValueError(f"Conflicting TSHC Board package at {url}")


def _calls(raw):
    # Keep the dash in the TSHC number. TCHC has a separate RFP 24002 PP.
    return {prefix + number for prefix, number in re.findall(
        r"\b(RFP|RFQ|RFS)[\s-]*(?:NO\.?\s*|#\s*)?(\d{5,6}|\d{2}-\d{3})\b", (raw or "").upper(),
    )}


def _links(conn, buyer):
    links = {}
    for order, (url, ref, title, close) in NOTICES.items():
        for row in conn.execute("""
            SELECT portal_url,native_ref,title,closing_date,status,source,buyer_label,result_notice
            FROM portal_listing WHERE buyer_id=?
        """, (buyer,)):
            if row[0] == url:
                if (tuple(row[:6]) != (url, ref, title, close, "Awarded", "bonfire")
                        or row[6] not in (None, "Toronto Community Housing") or row[7] != "public_award"):
                    raise ValueError(f"Conflicting Housing notice at {url}")
                if row[6] is not None:
                    links[order] = url
            elif _calls(row[1]) & _calls(ref) or (row[2] or "").strip().casefold() == title.casefold():
                raise ValueError(f"Conflicting Housing notice for {ref}")
    return links


def _matching_number(ref):
    digits = re.sub(r"(?:PURCHASE ORDER|D?P\.?\s*O\.?|CONTRACT)(?:\s*NO\.?)?", "", ref, flags=re.I)
    return re.fullmatch(r"[\d\s#.,/-]+", digits) and any(
        n.lstrip("0") in _NUMBERS for n in re.findall(r"\d{5,}", digits)
    )


def _scope(title, firm):
    return tuple(re.sub(r"\W", "", (part or "").casefold()) for part in (title, firm))


def _check_existing(conn, buyer):
    reviewed = {_scope(row[4], row[3]) for rows in _ORDERS.values() for row in rows}
    for ref, title, firm in conn.execute("""
        SELECT s.native_ref,s.title,a.supplier_name_raw FROM agency_solicitation s
        JOIN agency_award a USING (buyer_id,native_ref) WHERE s.buyer_id=?
    """, (buyer,)):
        if ref not in _NUMBERS and _scope(title, firm) in reviewed:
            raise ValueError(f"Conflicting Housing consulting project at {ref}")
    urls = {r[0] for r in NOTICES.values()}
    for table, link in (("agency_solicitation", "portal_url"), ("agency_bid", "report_url"),
                        ("agency_award", "report_url")):
        for ref, source, url in conn.execute(
            f"SELECT native_ref,source,{link} FROM {table} WHERE buyer_id=?", (buyer,),
        ):
            if ref in _NUMBERS:
                continue  # import_agency_rows checks every field of an exact key.
            if (source in _ORDERS or url in urls or ref in urls or _matching_number(ref)
                    or _calls(ref) & _CALLS):
                raise ValueError(f"Conflicting Housing consulting order at {ref}")


def import_orders(conn, data_dir):
    """Keep the printed contract/order number and payee, leaving award dates and values unknown."""
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-community-housing'").fetchone()
    if not buyer:
        raise ValueError("The shared Housing buyer is missing")
    buyer = buyer[0]
    documents_to_add = list(_receipts(conn, data_dir))
    _check_existing(conn, buyer)
    links = _links(conn, buyer)
    calls, awards, upgrades = [], [], []
    for source, rows in _ORDERS.items():
        for _, _, ref, firm, title, workbook in rows:
            url = links.get(ref)
            if url and conn.execute("""
                SELECT 1 FROM agency_solicitation WHERE buyer_id=? AND native_ref=? AND portal_url IS NULL
            """, (buyer, ref)).fetchone():
                upgrades.append((url, buyer, ref))
                url = None  # Verify the complete unlinked row before upgrading it in place.
            calls.append(AgencySolicitation(buyer, ref, title, "awarded", portal_url=url, source=source))
            awards.append(AgencyAward(buyer, ref, firm, source=source, report_url=WORKBOOKS[workbook][0],
                                      staff_report_url=PACKAGES[ref][0] if ref in PACKAGES else None))
    if not conn.in_transaction:
        conn.execute("BEGIN")
    conn.execute("SAVEPOINT housing_consulting")
    try:
        counts = import_agency_rows(
            conn, buyer, documents_to_add,
            {"agency_solicitation": calls, "agency_bid": [], "agency_award": awards}, lambda ref: ref,
        )
        conn.executemany(
            "UPDATE agency_solicitation SET portal_url=? WHERE buyer_id=? AND native_ref=?", upgrades,
        )
        return counts
    except Exception:
        conn.execute("ROLLBACK TO housing_consulting")
        raise
    finally:
        conn.execute("RELEASE housing_consulting")

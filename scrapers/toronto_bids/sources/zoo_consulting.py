"""Toronto Zoo orders identified in published City consulting expenditure registers."""

from dataclasses import replace
from importlib import resources
from pathlib import Path
import re
import tomllib

from toronto_bids.models import AgencyAward, AgencySolicitation, BackgroundPdf
from toronto_bids.sources import consulting_registers
from toronto_bids.sources.reviewed import import_agency_rows, verify_pdf


_DATA = tomllib.loads(resources.files("toronto_bids.data").joinpath("zoo_consulting.toml").read_text(encoding="utf-8"))
FILES = {key: tuple(value) for key, value in _DATA["files"].items()}
BOARD = _DATA["board"]
NOTICES = _DATA["notices"]
_ORDERS = _DATA["orders"]
_SOURCE = "zoo_consulting"


def documents(data_dir):
    """Yield (public URL, local path, SHA-256), preserving each published file format."""
    folder = Path(data_dir) / "agencies/zoo"
    for url, digest in FILES.values():
        if url.endswith(".xlsx"):
            yield url, consulting_registers.workbook(data_dir, digest), digest
        else:
            yield url, folder / (digest + ".pdf"), digest


def _receipts(conn, data_dir):
    additions = []
    for url, path, digest in documents(data_dir):
        if path.suffix == ".xlsx":
            if item := consulting_registers.receipt(conn, url, path, digest):
                additions.append(item)
            continue
        verify_pdf(path, digest)
        held = conn.execute("""
            SELECT kind, sha256, http_status, reference, document_number FROM background_pdf WHERE url=?
        """, (url,)).fetchone()
        if held and tuple(held) != (_SOURCE, digest, None, None, None):
            raise ValueError(f"Conflicting Zoo consulting register at {url}")
        if not held:
            additions.append(BackgroundPdf(url, kind=_SOURCE, sha256=digest, local_path=str(path)))
    return additions


def _number(raw):
    # The workbooks use both numeric cells and printed PO prefixes. Preserve the
    # latter in storage. A single member of a grouped cell can only block a match.
    return re.sub(r"\D", "", raw).lstrip("0")


_NUMBERS = {_number(part) for _, _, key, *_ in _ORDERS for part in key.split()}


def _order_overlap(ref):
    digits = re.sub(r"(?:PURCHASE ORDER|P\.?\s*O\.?|P(?=0))(?:\s*NO\.?)?", "", ref, flags=re.I)
    if not re.fullmatch(r"[\d\s#.,/-]+", digits):
        return False
    return any(_number(n) in _NUMBERS for n in re.findall(r"\d{5,}", digits))


def _rfp(raw):
    match = re.fullmatch(r"RFP\s*(?:NO\.?|[-#])?\s*0*(19|26|38)", raw.strip(), re.I)
    return match[1] if match else None


def _verified_notices(conn, buyer):
    """Confirm exact listings and distinguish the two RFP-38s, even with the same consultant."""
    expected = {entry[0]: (key, tuple(entry)) for key, entry in NOTICES.items()}
    titles = {data[2].strip().casefold() for data in NOTICES.values()}
    links = {}
    for row in conn.execute("""
        SELECT portal_url,native_ref,title,posted_date,closing_date,status,source,buyer_label,result_notice
        FROM portal_listing WHERE buyer_id=?
    """, (buyer,)):
        if row[0] not in expected:
            if _rfp(row[1] or "") in ("26", "38") or (row[2] or "").strip().casefold() in titles:
                raise ValueError(f"Conflicting Zoo consulting notice {row[1]}")
            continue
        key, data = expected[row[0]]
        if tuple(row) != (*data, "Awarded", "bids_tenders", None, None):
            raise ValueError(f"Conflicting Zoo consulting notice {row[0]}")
        if key != "red-panda":
            links[key] = row[0]
    return links


def _scope(title, supplier):
    return tuple(re.sub(r"\W", "", (value or "").casefold()) for value in (title, supplier))


def _check_existing(conn, buyer, refs):
    for doc, in conn.execute("SELECT document_number FROM award UNION ALL SELECT workspace_number FROM noncompetitive"):
        if _order_overlap(doc):
            raise ValueError(f"Conflicting City order {doc}")

    reviewed = {_scope(title, firm) for _, _, _, firm, title, *_ in _ORDERS}
    for ref, title, supplier in conn.execute("""
        SELECT s.native_ref, s.title, a.supplier_name_raw FROM agency_solicitation s
        JOIN agency_award a USING (buyer_id,native_ref) WHERE s.buyer_id=?
    """, (buyer,)):
        if ref not in refs and _scope(title, supplier) in reviewed:
            raise ValueError(f"Conflicting Zoo consulting engagement at {ref}")

    # The older RFP38 is red panda design. The 2025 order names the orangutan habitat.
    prior = conn.execute("""
        SELECT native_ref FROM agency_solicitation WHERE buyer_id=? AND source='zoo_board' AND native_ref='RFP38'
            AND title='Design Consulting and Construction Contract Administration for Red Panda Habitat Project'
            AND portal_url=?
    """, (buyer, NOTICES["red-panda"][0])).fetchone()
    proof = {url for url, _ in FILES.values()} | {n[0] for k, n in NOTICES.items() if k != "red-panda"}
    for table, columns in (
        ("agency_solicitation", "portal_url"),
        ("agency_bid", "report_url"),
        ("agency_award", "report_url,staff_report_url"),
    ):
        for ref, source, *urls in conn.execute(
            f"SELECT native_ref,source,{columns} FROM {table} WHERE buyer_id=?", (buyer,),
        ):
            if ref in refs:
                continue  # import_agency_rows will check every column of these records.
            other_rfp = _rfp(ref) and not (prior and ref == prior[0] and source == "zoo_board")
            same_proof = any(value and value.partition("#")[0] in proof for value in (ref, *urls))
            if source == _SOURCE or other_rfp or same_proof or _order_overlap(ref):
                raise ValueError(f"Conflicting Zoo consulting order {ref} in {table}")


def _board_source(conn, ref):
    url, digest = BOARD[ref]
    receipt = conn.execute("SELECT kind,sha256,http_status FROM background_pdf WHERE url=?", (url,)).fetchone()
    if not receipt:
        return None
    if tuple(receipt) != ("agency_board", digest, None):
        raise ValueError(f"Conflicting Zoo consulting confirmation at {url}")
    return url


def import_orders(conn, data_dir):
    """Keep reported orders separate from competitive bids, order dates and annual payments."""
    row = conn.execute("SELECT id FROM buyer WHERE slug='toronto-zoo'").fetchone()
    if not row:
        raise ValueError("The Toronto Zoo buyer is missing")
    buyer = row[0]
    documents_to_add = _receipts(conn, data_dir)
    links = _verified_notices(conn, buyer)
    calls, awards, upgrades = [], [], []
    for _, _, ref, firm, title, file, *_ in _ORDERS:
        staff = None
        if ref in BOARD:
            staff = _board_source(conn, ref)
            if not staff:
                continue
        call = AgencySolicitation(buyer, ref, title, "awarded", source=_SOURCE)
        if ref in links:
            # Permit an exact unlinked import to acquire its notice in place.
            if conn.execute("""
                SELECT 1 FROM agency_solicitation WHERE buyer_id=? AND native_ref=? AND portal_url IS NULL
            """, (buyer, ref)).fetchone():
                upgrades.append((links[ref], buyer, ref))
            else:
                call = replace(call, portal_url=links[ref])
        calls.append(call)
        awards.append(AgencyAward(buyer, ref, firm, source=_SOURCE, report_url=FILES[file][0], staff_report_url=staff))

    _check_existing(conn, buyer, {r.native_ref for r in calls})
    if not conn.in_transaction:
        conn.execute("BEGIN")
    conn.execute("SAVEPOINT zoo_consulting")
    try:
        counts = import_agency_rows(
            conn, buyer, documents_to_add,
            {"agency_solicitation": calls, "agency_bid": [], "agency_award": awards},
            lambda ref: ref,
        )
        conn.executemany(
            "UPDATE agency_solicitation SET portal_url=? WHERE buyer_id=? AND native_ref=?", upgrades,
        )
        return counts
    except Exception:
        conn.execute("ROLLBACK TO zoo_consulting")
        raise
    finally:
        conn.execute("RELEASE zoo_consulting")

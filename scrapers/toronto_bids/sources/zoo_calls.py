"""Identify early Zoo calls from archived invitations, amendments and closed listings."""

from importlib import resources
from pathlib import Path
import re
import tomllib

from toronto_bids.linking.agency_reference import normalize_agency_reference
from toronto_bids.models import AgencyAward, AgencySolicitation, BackgroundPdf
from toronto_bids.sources import zoo_review
from toronto_bids.sources.reviewed import import_agency_rows, verify_pdf


_DATA = tomllib.loads(resources.files("toronto_bids.data").joinpath("zoo_calls.toml").read_text(encoding="utf-8"))
FILES = _DATA["files"]
CALLS = _DATA["calls"]
_REPORTS = {call["report"]: ref for ref, call in CALLS.items() if "report" in call}
_AUDIT = "2015/83331"


def _dates(call):
    return (call["posted"].isoformat() if "posted" in call else None, call["closed"].isoformat())


def _recorded(conn, url, digest, kind):
    record = conn.execute("SELECT kind,sha256,http_status FROM background_pdf WHERE url=?", (url,)).fetchone()
    if record and tuple(record) != (kind, digest, None):
        raise ValueError(f"Conflicting Zoo evidence for {url}")
    return bool(record)


def selection(conn, key):
    """Use the reviewed reference on future Board replays, including after extraction."""
    ref = _REPORTS.get(key)
    if not ref or conn is None:
        return {}
    call = CALLS[ref]
    present = [_recorded(conn, *FILES[name], "zoo_calls") for name in call["evidence"]]
    if all(present):
        posted, closed = _dates(call)
        return dict(reference=ref, posted_date=posted, closed_date=closed)
    if any(present) or conn.execute(
        """SELECT 1 FROM agency_solicitation s JOIN buyer b ON s.buyer_id=b.id
           WHERE b.slug='toronto-zoo' AND native_ref=? AND s.source='zoo_board'""", (ref,),
    ).fetchone():
        raise ValueError(f"Incomplete Zoo call evidence for {ref}")
    return {}


def _documents(conn, root):
    # The two capital updates give the same audit award. Their dates
    # describe progress. Neither dates the selection or quotes its price.
    for key in (*_REPORTS, "2016/90659"):
        url = zoo_review._url(key)
        digest = zoo_review._DOCUMENTS[key]["sha256"]
        if not _recorded(conn, url, digest, "agency_board"):
            raise ValueError(f"Missing Zoo Board report {url}")
        verify_pdf(root / f"{digest}.pdf", digest)
    for name, (url, digest) in FILES.items():
        suffix = ".html" if name.startswith("list-") else ".pdf"
        path = root / (digest + suffix)
        verify_pdf(path, digest)
        if not _recorded(conn, url, digest, "zoo_calls"):
            yield BackgroundPdf(url, kind="zoo_calls", sha256=digest, local_path=str(path))


def _reference(raw):
    ref = normalize_agency_reference("toronto-zoo", raw)
    if not ref:
        return None
    return re.sub(r"^(RFPQ?|RFQ)\s*#?\s*(?=\d)", r"\1 ", ref)


def import_history(conn, data_dir):
    """Check the entire file set and every affected key before changing any rows."""
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-zoo'").fetchone()
    if not buyer:
        raise ValueError("The Toronto Zoo buyer is missing")
    buyer = buyer[0]
    documents = list(_documents(conn, Path(data_dir) / "agencies/zoo"))
    headings, awards, aliases = [], [], {}
    for ref, call in CALLS.items():
        key = call.get("report")
        source = "zoo_calls"
        status = call.get("status")
        posted, closed = _dates(call)
        current = ref
        if key:
            url = zoo_review._url(key)
            status = "awarded"
            supplier = "CCI Group"
            if key != _AUDIT:
                source = "zoo_board"
                supplier = zoo_review._DOCUMENTS[key]["prior_supplier"]
                # Validate the original URL-keyed facts in their exact prior shape.
                # The in-place reference change keeps IDs and first_seen intact.
                if conn.execute("SELECT 1 FROM agency_solicitation WHERE buyer_id=? AND native_ref=?",
                                (buyer, url)).fetchone():
                    aliases[ref] = url
                    current, posted, closed = url, None, None
            awards.append(AgencyAward(buyer, current, supplier, report_url=url, source=source))
        headings.append(AgencySolicitation(buyer, current, title=call["title"], status=status,
                                           posted_date=posted, closing_date=closed, source=source))

    # Also reject a second representation under a former report position.
    conflicts = {
        zoo_review._url(_AUDIT) + "#2": _REPORTS[_AUDIT],
        zoo_review._url("2016/90659") + "#1": _REPORTS[_AUDIT],
    }
    for key, ref in _REPORTS.items():
        if key != _AUDIT:
            conflicts[zoo_review._url(key)] = aliases.get(ref, ref)

    def normalize(raw):
        ref = _reference(raw)
        return aliases.get(ref, conflicts.get(ref, ref))

    counts = import_agency_rows(
        conn, buyer, documents,
        {"agency_solicitation": headings, "agency_bid": [], "agency_award": awards}, normalize,
    )
    for ref, old in aliases.items():
        posted, closed = _dates(CALLS[ref])
        conn.execute(
            """UPDATE agency_solicitation SET native_ref=?, posted_date=?, closing_date=?
               WHERE buyer_id=? AND native_ref=?""", (ref, posted, closed, buyer, old),
        )
        conn.execute("UPDATE agency_award SET native_ref=? WHERE buyer_id=? AND native_ref=?", (ref, buyer, old))
    return {**counts, "updated_references": len(aliases)}

"""TRCA minute books with independently reviewed tender tables and resolutions."""

from importlib import resources
from pathlib import Path
import re
import tomllib

from toronto_bids.linking.agency_reference import normalize_agency_reference
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf
from toronto_bids.sources.reviewed import import_agency_rows, verify_pdf

_SOURCE = "trca_history"


def _minute_books(filename):
    resource = resources.files("toronto_bids.data").joinpath(filename)
    return tomllib.loads(resource.read_text(encoding="utf-8"))


def _url(doc):
    return f"https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid={doc}&dbid=0"


def _new_documents(conn, directory, documents):
    for doc, entry in documents.items():
        sha = entry["sha256"]
        path = directory / (sha + ".pdf")
        verify_pdf(path, sha)
        prior = conn.execute(
            "SELECT kind, sha256, http_status FROM background_pdf WHERE url=?", (_url(doc),)
        ).fetchone()
        if prior:
            if tuple(prior) != (_SOURCE, sha, None):
                raise ValueError(f"Conflicting archive record for TRCA minute book {doc}")
            continue
        yield BackgroundPdf(_url(doc), kind=_SOURCE, sha256=sha, local_path=str(path))


def _history_rows(buyer_id, data):
    def report_url(doc):
        if doc not in data["documents"]:
            raise ValueError(f"Undeclared TRCA minute book {doc}")
        return _url(doc)

    solicitations, bids, awards = [], [], []
    for ref, item in data["items"].items():
        doc = item["document"]
        if "award" in item:
            name, amount = item["award"]
            decisions = [{"name": name, "amount": amount, "lot": None}]
        elif "lot_awards" in item:
            decisions = item["lot_awards"]
        else:
            decisions = [{"name": name, "lot": None} for name in item.get("roster", [])]
        solicitations.append(AgencySolicitation(
            buyer_id, ref, title=item["title"], status="awarded" if decisions else None,
            posted_date=item.get("posted"), closing_date=item.get("closed"), source=_SOURCE,
        ))
        default_doc = item.get("award_document", doc)
        for decision in decisions:
            award_doc = decision.get("document", default_doc)
            url = report_url(award_doc)
            # A later resolution can replace just one phase. It cannot inherit
            # the date of the first vote from a different minute book.
            timing = item if award_doc == default_doc else {}
            date = decision.get("date", timing.get("date"))
            if decision.get("award_date_unreported"):
                date = None
            elif not date and not timing.get("award_date_unreported"):
                date = data["documents"][award_doc]["date"]
            awards.append(AgencyAward(
                buyer_id, ref, decision["name"], decision.get("amount"), award_date=date, lot=decision.get("lot"),
                report_url=url, source=_SOURCE,
            ))
        if change := item.get("change"):
            awards.append(AgencyAward(
                buyer_id, ref, change.get("name") or item["award"][0], change.get("amount"),
                award_date=None if change.get("award_date_unreported") else change["date"], lot=change["lot"],
                report_url=report_url(doc), source=_SOURCE,
            ))
        # Some opening prices include HST alongside reviewed pre-tax prices.
        basis = None if item.get("hst_unspecified") else "excluding"
        for bid in item.get("bids", []):
            bids.append(AgencyBid(
                buyer_id, ref, bid["name"], bid.get("amount"), source=_SOURCE,
                hst_basis=bid.get("hst_basis", basis) if "amount" in bid else None,
                price_header=bid.get("header", item["header"]),
                result_stage=bid.get("stage", item.get("stage", "Tender submissions")),
                status=bid.get("status", "not_stated"), lot=bid.get("lot"),
                report_url=report_url(bid.get("document", item.get("bid_document", doc))),
            ))
    return {"agency_solicitation": solicitations, "agency_bid": bids, "agency_award": awards}


def _history_years():
    for path in resources.files("toronto_bids.data").iterdir():
        match = re.fullmatch(r"trca_history_([0-9]{4})\.toml", path.name)
        if match and path.is_file():
            yield int(match[1])


HISTORY_YEARS = tuple(sorted(_history_years(), reverse=True))


def import_year(conn, data_dir, *, year):
    """Load just one year's books."""
    if year not in HISTORY_YEARS:
        raise ValueError(f"No reviewed TRCA minute books for {year}")
    return _import_books(conn, data_dir, [year])


def import_minute_books(conn, data_dir):
    """Verify the 30 independent collections together before adding any rows."""
    return _import_books(conn, data_dir, range(1983, 2013))


def _import_books(conn, data_dir, years):
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='trca'").fetchone()
    if not buyer:
        raise ValueError("The TRCA buyer is missing")
    directory = Path(data_dir) / "agencies" / _SOURCE
    documents = {}
    groups = {"agency_solicitation": [], "agency_bid": [], "agency_award": []}
    for year in years:
        data = _minute_books(f"trca_history_{year}.toml")
        for doc, entry in data["documents"].items():
            if documents.setdefault(doc, entry) != entry:
                raise ValueError(f"Conflicting TRCA minute book {doc} in {year}")
        # Resolve references inside the year that cites them. Overlapping
        # documents are normal, but a year must declare all of its own sources.
        for table, rows in _history_rows(buyer[0], data).items():
            groups[table].extend(rows)
    return import_agency_rows(
        conn, buyer[0], _new_documents(conn, directory, documents), groups,
        lambda ref: normalize_agency_reference("trca", ref),
    )

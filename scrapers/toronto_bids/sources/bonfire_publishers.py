"""Public issuer documents associated with reviewed, exact Bonfire listings."""

from importlib import resources
import json
from pathlib import Path
import tomllib
from typing import NamedTuple

from toronto_bids.sources.bonfire import archive_document
from toronto_bids.sources.reviewed import verify_pdf
from toronto_bids.sources.tpl_history import MINUTE_ROLES

DATA = resources.files("toronto_bids.data")
FILES = json.loads(DATA.joinpath("bonfire_publishers.json").read_text())
SUPPORTING = tomllib.loads(DATA.joinpath("bonfire_supporting.toml").read_text())
DECISIONS = tomllib.loads(DATA.joinpath("bonfire_decisions.toml").read_text(encoding="utf-8"))["documents"]
BOARD_BUYERS = {"ep": "exhibition-place", "tpl": "toronto-public-library", "tchc": "toronto-community-housing"}


class _Listing(NamedTuple):
    buyer: str
    reference: str
    title: str
    closing_date: str
    label: str | None


class _File(NamedTuple):
    portal: str
    url: str
    kind: str
    path: Path
    digest: str


def _check_listing(conn, portal, expected):
    row = conn.execute(
        """SELECT b.slug,p.native_ref,p.title,p.closing_date,p.buyer_label
           FROM portal_listing p JOIN buyer b ON b.id=p.buyer_id
           WHERE p.source='bonfire' AND p.portal_url=?""", (portal,)
    ).fetchone()
    if not row or tuple(row) != expected:
        raise ValueError(f"Missing or conflicting Bonfire listing for {portal}")


def _verify_source(conn, path, url, digest, *roles):
    verify_pdf(path, digest)
    held = conn.execute("SELECT kind, sha256, http_status FROM background_pdf WHERE url=?", (url,)).fetchone()
    if held and (tuple(held[1:]) != (digest, None) or (roles and held[0] not in roles)):
        raise ValueError(f"Conflicting publisher report at {url}")


def _archive(conn, data_dir, sources):
    before = conn.total_changes
    for file in sources:
        receipt = archive_document(conn, data_dir, file.portal, file.url, file.kind, file.path, publisher_filename=True)
        if receipt["sha256"] != file.digest:
            raise ValueError(f"Source changed during archive of {file.url}")
    return {"bonfire_document": conn.total_changes - before}


def import_files(conn, data_dir):
    root = Path(data_dir) / "agencies/bonfire/publisher"
    sources = []
    for entry in FILES:
        digest = entry["sha256"]
        portal, url = entry["opportunity"], entry["source_url"]
        path = root / digest / url.rsplit("/", 1)[1]
        _verify_source(conn, path, url, digest)
        notice = _Listing(entry["buyer"], entry["reference"], entry["title"],
                          entry["closing_date"], entry["buyer_label"])
        _check_listing(conn, portal, notice)
        sources.append(_File(portal, url, entry["kind"], path, digest))
    return _archive(conn, data_dir, sources)


def _annual_schedule(year):
    from toronto_bids.sources import tchc_awards

    return "tchc_awards", tchc_awards.url(year), tchc_awards.REPORTS[year]["sha256"]


def _board_reports(conn, targets=None):
    from toronto_bids.linking.agency_portal import _without_reposts, reviewed_links

    for folder, slug in BOARD_BUYERS.items():
        links = reviewed_links(folder + "_board")
        if targets is not None:
            links = [link for link in links if link["portal_url"] in targets]
            if not links:
                continue
        buyer = conn.execute("SELECT id FROM buyer WHERE slug=?", (slug,)).fetchone()
        if not buyer or len(list(_without_reposts(conn, buyer[0], links))) != len(links):
            raise ValueError(f"Missing or conflicting Bonfire listings for {slug}")
        for link in links:
            notice = _Listing(slug, link["portal_ref"], link["portal_title"], link["portal_closing_date"],
                              link["portal_buyer_label"])
            yield notice, link["portal_url"], folder, link["report_url"], link["sha256"]
            if original := link.get("original_report"):
                yield notice, link["portal_url"], folder, original["url"], original["sha256"]


def _reports(conn):
    """Use the reviewed portal identities and publisher hashes, including shared schedules."""
    from toronto_bids.sources import tchc_awards

    yield from _board_reports(conn)
    for item in tchc_awards.AWARDS:
        notice = _Listing("toronto-community-housing", item["portal_ref"], item["portal_title"],
                          item["closing_date"], "Toronto Community Housing")
        portal = "https://torontohousing.bonfirehub.ca/opportunities/" + item["notice"]
        yield notice, portal, *_annual_schedule(item["year"])

    # Some reports identify an earlier roster or cancellation. Linking the file
    # to that stage must not carry over a later award or an incumbent's price.
    for item in SUPPORTING["notices"]:
        folder = item["folder"]
        notice = _Listing(BOARD_BUYERS[folder], item["reference"], item["title"],
                          item["closing_date"], item.get("buyer_label"))
        portal = item["opportunity"]
        if "year" in item:
            if "reports" in item or folder != "tchc" or notice.label != "Toronto Community Housing":
                raise ValueError(f"Conflicting Bonfire annual schedule for {portal}")
            yield notice, portal, *_annual_schedule(item["year"])
            continue
        if not item.get("reports"):
            raise ValueError(f"Missing Bonfire report for {portal}")
        for key in item["reports"]:
            report = SUPPORTING["reports"][key]
            if report["folder"] != folder:
                raise ValueError(f"Conflicting Bonfire publisher for {portal}")
            yield notice, portal, folder, report["url"], report["sha256"]


def import_reports(conn, data_dir):
    paths = {}
    sources = []
    for expected, portal, folder, url, digest in _reports(conn):
        _check_listing(conn, portal, expected)
        path = Path(data_dir) / "agencies" / folder / (digest + ".pdf")
        if url not in paths:
            kind = "tchc_awards" if folder == "tchc_awards" else "agency_board"
            _verify_source(conn, path, url, digest, kind)
            paths[url] = path
        elif paths[url] != path:
            raise ValueError(f"Inconsistent publisher report for {url}")
        sources.append(_File(portal, url, "supporting", path, digest))
    return _archive(conn, data_dir, sources)


class _DecisionSource(NamedTuple):
    folder: str
    report_folder: str
    publisher: str
    roles: tuple[str, ...] = ("agency_board",)


_TPL = "https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/"
_HOUSING = "https://torontohousing.ca/"
_DECISION_SOURCES = {
    "tpl_minutes": _DecisionSource("tpl", "tpl", _TPL, MINUTE_ROLES),
    "tpl": _DecisionSource("tpl", "tpl", _TPL),
    "ep": _DecisionSource("ep", "ep", "https://www.toronto.ca/legdocs/mmis/"),
    "tchc": _DecisionSource("tchc", "tchc", _HOUSING),
    "tchc_votes": _DecisionSource("tchc_votes", "tchc", _HOUSING, ("tchc_votes",)),
}


def import_decisions(conn, data_dir):
    """Retain the publisher's decision separately from the staff report and portal award."""
    targets = {n["opportunity"] for doc in DECISIONS for n in doc["notices"]}
    reports = {(portal, digest): (notice, folder, url)
               for notice, portal, folder, url, digest in _board_reports(conn, targets)}
    base = Path(data_dir) / "agencies"
    sources = []
    seen = set()
    for doc in DECISIONS:
        collection = doc["collection"]
        url, digest = doc["url"], doc["sha256"]
        if collection not in _DECISION_SOURCES or not doc["notices"] or url in seen:
            raise ValueError(f"Invalid or duplicate Bonfire evidence at {url}")
        seen.add(url)
        source = _DECISION_SOURCES[collection]
        if not url.startswith(source.publisher):
            raise ValueError(f"Wrong Bonfire publisher at {url}")
        path = base / source.folder / (digest + ".pdf")
        _verify_source(conn, path, url, digest, *source.roles)
        notices = set()
        for vote in doc["notices"]:
            portal, staff = vote["opportunity"], vote["report_sha256"]
            if (portal, staff) not in reports:
                raise ValueError(f"Missing Bonfire report for {portal}")
            notice, report_folder, report_url = reports[portal, staff]
            if portal in notices or source.report_folder != report_folder or report_url == url or staff == digest:
                raise ValueError(f"Conflicting Bonfire decision for {portal}")
            notices.add(portal)
            _check_listing(conn, portal, notice)
            _verify_source(conn, base / report_folder / (staff + ".pdf"), report_url, staff, "agency_board")
            sources.append(_File(portal, url, "supporting", path, digest))
    return _archive(conn, data_dir, sources)

"""Link reviewed Board competitions to their original portal notices."""

from collections import defaultdict
from functools import cache
from importlib import resources
import re
import tomllib

from toronto_bids.linking.agency_reference import comparison_reference


_PORTALS = {
    "ep_board": "bonfire",
    "tchc_board": "bonfire",
    "tpa_board": "merx",
    "tpl_board": "bonfire",
    "tpsb_board": "merx",
    "trca_board": "bids_tenders",
    "ttc_board": "merx",
    "ttc_tmmis_board": "merx",
    "zoo_board": "bids_tenders",
}

_TTC_NUMBER = re.compile(r"\b[A-Z]\d{2}[\s–—-]*[A-Z]{2}[\s–—-]*\d{5}\b", re.I)


_TTC_PROJECT = re.compile(r"\b([A-Z]\d{2})[\s-]*(\d{2})\b", re.I)


def ttc_identifiers(text):
    """Find potential competing references. Positive links still need the literal notice."""
    normalized = re.sub(r"[_\u00ad\u2010-\u2015\u2212]", "-", text or "").upper()
    codes = {re.sub(r"[\s-]", "", code) for code in _TTC_NUMBER.findall(normalized)}
    codes.update(f"ABYS{section}-{contract}" for section, contract in re.findall(
        r"\bABYS[\s-]*(\d+)[\s-]+(\d+)\b", normalized))
    return codes | {f"{prefix}-{number}" for prefix, number in _TTC_PROJECT.findall(normalized)}


def _ttc_notice_identity(link):
    """Check the printed purchasing code or a gated title that also names the project."""
    ref = link["native_ref"]
    if "title_ref" not in link:
        return link.get("portal_ref") == ref and _TTC_NUMBER.findall(link["portal_title"]) == [ref]
    if ref == "ABYS1-1":
        return ("kind" not in link and link["title_ref"] == "T14PM12867"
                and link["portal_title"].startswith(f"{ref} - {link['title_ref']} - "))
    return (link.get("kind") == "ttc_archive_report"
            and re.fullmatch(r"[A-Z]\d{2}-\d{2}", ref)
            and link["portal_title"] == f"{link['title_ref']} - {ref} - {link['title'].upper()}")


@cache
def reviewed_links(source):
    """Verified pairs and their source checks, shared with agency title repairs."""
    if source not in _PORTALS:
        return []
    filename = source.removesuffix("_board") + "_links.toml"
    data = resources.files("toronto_bids.data").joinpath(filename)
    links = tomllib.loads(data.read_text(encoding="utf-8"))["links"]
    for field in ("native_ref", "portal_url"):
        if len({link[field] for link in links}) != len(links):
            raise ValueError(f"Duplicate {field} in {filename}")
    for link in links:
        if "kind" in link and (source != "ttc_board" or link["kind"] not in {
            "ttc_archive_report", "ttc_archive_document",
        }):
            raise ValueError(f"Unexpected report type for {link['native_ref']}")
        # Some archived MERX notices print the purchasing reference only in
        # the title. Require the exact title, posting date and a unique number.
        if "title_ref" in link:
            if (source != "ttc_board" or "portal_ref" in link
                    or not (link.get("posted_date") or link.get("notice_dates_only"))
                    or _TTC_NUMBER.findall(link["portal_title"]) != [link["title_ref"]]):
                raise ValueError(f"Invalid MERX title reference for {link['native_ref']}")
            link["portal_ref"] = None
        # Police pages are extracted sections. A replaced meeting package
        # can leave an otherwise matching section in the archive.
        parent, page, _ = link["report_url"].partition("#page=")
        link["parent_url"] = parent if page else None
        link.setdefault("parent_sha256", None)
        if bool(page) != bool(link["parent_sha256"]):
            raise ValueError(f"Missing or unexpected parent digest for {link['native_ref']}")
        closing = link["closing_date"]
        link.setdefault("portal_closing_date", closing)
        if link["portal_closing_date"][:10] != closing:
            raise ValueError(f"Conflicting closing dates for {link['native_ref']}")
        # A report with conflicting identifiers also requires the issue date.
        link.setdefault("portal_posted_date", None)
        link.setdefault("posted_date", None)
        if link.setdefault("notice_dates_only", False):
            # A later register or cancellation can identify the original by its
            # exact procurement number while giving no precise Board dates.
            if (source != "ttc_board" or not _ttc_notice_identity(link)
                    or link["posted_date"] or not link["portal_posted_date"]
                    or not link.get("missing_board_date") or link.get("confirmation_url")):
                raise ValueError(f"Invalid TTC notice dates for {link['native_ref']}")
        elif "first_closing_date" in link:
            # One payment-card competition ran across two MERX windows.
            if (source != "ttc_board" or link.get("kind") != "ttc_archive_report"
                    or link["native_ref"] != link["report_url"] or not link.get("title_ref")
                    or link["portal_title"] != f"{link['title_ref']} - {link['title'].upper()}"
                    or not link.get("other_notice_url") or link["other_notice_url"] == link["portal_url"]
                    or not (link["posted_date"] and link["portal_posted_date"]
                            and link["posted_date"] < link["first_closing_date"] < link["portal_posted_date"] < closing)):
                raise ValueError(f"Invalid TTC notice windows for {link['native_ref']}")
        elif (link["portal_posted_date"] or "")[:10] != (link["posted_date"] or ""):
            raise ValueError(f"Conflicting posting dates for {link['native_ref']}")
        # The FM 2023-04 report gives both an issue date and an earlier
        # posting date. Keep the notice pinned to the issue date in either case.
        if link.setdefault("alternate_posted_date", None) and not link["posted_date"]:
            raise ValueError(f"Missing primary posting date for {link['native_ref']}")
        if source == "tchc_board" and not link.get("portal_buyer_label"):
            raise ValueError(f"Missing housing buyer for {link['native_ref']}")
        if link.get("missing_board_date") and "revised_board_date" in link:
            raise ValueError(f"Ambiguous closing date for {link['native_ref']}")
        # A report may explicitly identify a revised deadline after an addendum.
        link["board_date"] = (None if link.get("missing_board_date")
                              else link.get("revised_board_date", closing))
        # Where the Board gives only the year, require the exact printed
        # proposal code and an award corroborated by two distinct reports.
        link.setdefault("confirmation_url", None)
        link.setdefault("confirmation_sha256", None)
        link.setdefault("confirmation_supplier", None)
        if link["confirmation_url"] or link["confirmation_sha256"] or link["confirmation_supplier"]:
            if (source != "ttc_board" or link.get("title_ref") != link["native_ref"]
                    or not link.get("missing_board_date") or link.get("kind") != "ttc_archive_report"
                    or not link["confirmation_url"] or link["confirmation_url"] == link["report_url"]
                    or not link["confirmation_supplier"]
                    or not link["confirmation_sha256"] or link["confirmation_sha256"] == link["sha256"]):
                raise ValueError(f"Invalid TTC award confirmation for {link['native_ref']}")
        link.setdefault("portal_buyer_label", None)
        link.setdefault("alternate_title", None)
        # Two Zoo tenders can share the printed number. Only disregard a
        # second URL after both notices have been checked against the reports.
        link.setdefault("other_notice_url", None)
    return links


def _without_reposts(conn, buyer_id, links):
    """A differently formatted notice can block a match but cannot establish one."""
    slug, = conn.execute("SELECT slug FROM buyer WHERE id=?", (buyer_id,)).fetchone()

    def key(raw):
        try:
            return comparison_reference(slug, raw) or raw
        except ValueError:
            # Ambiguous printed references must still pass the literal check.
            return raw

    notices = defaultdict(set)
    for ref, url, title in conn.execute(
        "SELECT native_ref, portal_url, title FROM portal_listing WHERE buyer_id=?", (buyer_id,)
    ):
        notices[key(ref)].add(url)
        if slug == "toronto-transit-commission":
            for code in ttc_identifiers(title) | ttc_identifiers(ref):
                notices[code].add(url)
    for link in links:
        reviewed = {link["portal_url"], link["other_notice_url"]}
        candidates = notices[key(link.get("title_ref", link["portal_ref"]))]
        if link.get("notice_dates_only") and "title_ref" in link:
            # A different purchasing number can be a repost of the same contract.
            candidates = candidates | notices[link["native_ref"]]
        if slug in ("toronto-parking-authority", "toronto-public-library"):
            # Board reports can name a call differently. A competing notice
            # under either spelling needs review before assigning a URL.
            candidates = candidates | notices[key(link["native_ref"])]
        if slug == "toronto-public-library" and link["native_ref"] == link["report_url"]:
            # Without a printed identifier, the scope and closing day must be unique.
            if conn.execute("""SELECT 1 FROM portal_listing WHERE buyer_id=? AND portal_url<>?
                               AND title=? COLLATE NOCASE AND substr(closing_date, 1, 10)=?""",
                            (buyer_id, link["portal_url"], link["portal_title"], link["closing_date"])).fetchone():
                continue
        if "first_closing_date" in link and not conn.execute("""
            SELECT 1 FROM portal_listing p WHERE buyer_id=:buyer AND source='merx'
              AND portal_url=:other_notice_url AND native_ref IS NULL AND title=:portal_title
              AND posted_date=:posted_date AND closing_date=:first_closing_date AND buyer_label IS NULL
              AND NOT EXISTS (SELECT 1 FROM agency_solicitation s
                              WHERE s.buyer_id=p.buyer_id AND s.portal_url=p.portal_url)
        """, dict(link, buyer=buyer_id)).fetchone():
            continue
        if link.get("unique_window"):
            # Gated notices lack a detail page corroborating the project number.
            dates = buyer_id, link["posted_date"], link["closing_date"]
            if any(conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE buyer_id=? AND posted_date=? AND closing_date=?", dates,
            ).fetchone()[0] != 1 for table in ("agency_solicitation", "portal_listing")):
                continue
        if candidates <= reviewed:
            yield link


def _supporting_reports(links):
    """A later recap and the original can support one notice under different headings."""
    for link in links:
        yield link
        if "deadline_report" in link:
            # PS2023-03 can also carry the deadline established by its
            # attachment. Require both PDFs for the dated version.
            attachment = link["deadline_report"]
            yield dict(link, board_date=link["closing_date"],
                       parent_url=attachment["url"], parent_sha256=attachment["sha256"])
        if "original_report" in link:
            original = link["original_report"]
            yield dict(link, report_url=original["url"], sha256=original["sha256"],
                       alternate_title=original["title"])


def apply_reviewed_links(conn, buyer_id, source):
    """Fill empty URLs inside the backfill transaction. Never join by number alone.

    Both descriptions, the notice and a supporting Board report must still
    match. A repost using the same printed number needs a new review.
    """
    links = reviewed_links(source)
    if not links:
        return 0
    kind = "ttc_board" if source == "ttc_board" else "agency_board"
    match = """buyer_id=:buyer AND source=:source AND native_ref=:native_ref
             AND title IN (:title, :alternate_title) AND closing_date IS :board_date
             AND (:notice_dates_only=0 OR posted_date IS NULL)
             AND ((:confirmation_url IS NULL
                   AND (:posted_date IS NULL OR posted_date IN (:posted_date, :alternate_posted_date)))
                  OR (:confirmation_url IS NOT NULL AND posted_date IS NULL AND EXISTS (
                      SELECT 1 FROM agency_award a JOIN background_pdf d ON d.url=a.report_url
                      WHERE a.buyer_id=:buyer AND a.source=:source AND a.native_ref=:native_ref
                        AND a.staff_report_url=:report_url AND a.report_url=:confirmation_url
                        AND a.supplier_name_raw=:confirmation_supplier AND a.award_date IS NULL
                        AND a.award_amount IS NULL AND a.award_amount_numeric IS NULL
                        AND a.lot IS NULL AND a.value_confidential=0
                        AND NOT EXISTS (SELECT 1 FROM agency_award extra
                                        WHERE extra.buyer_id=a.buyer_id AND extra.native_ref=a.native_ref
                                          AND extra.id!=a.id)
                        AND d.kind='ttc_board' AND d.sha256=:confirmation_sha256 AND d.http_status IS NULL
                  )))
             AND NOT EXISTS (SELECT 1 FROM agency_solicitation taken
                             WHERE taken.buyer_id=:buyer AND taken.portal_url=:portal_url
                               AND taken.id<>agency_solicitation.id)
             AND EXISTS (
                 SELECT 1 FROM portal_listing p
                 WHERE p.buyer_id=:buyer AND p.source=:portal AND p.portal_url=:portal_url
                   AND p.native_ref IS :portal_ref AND p.title=:portal_title
                   AND p.closing_date=:portal_closing_date AND p.buyer_label IS :portal_buyer_label
                   AND (:portal_posted_date IS NULL OR p.posted_date=:portal_posted_date)
             )
             AND EXISTS (
                 SELECT 1 FROM background_pdf
                 WHERE url=:report_url AND sha256=:sha256 AND kind=:kind AND http_status IS NULL
             )
             AND (:parent_url IS NULL OR EXISTS (
                 SELECT 1 FROM background_pdf
                 WHERE url=:parent_url AND sha256=:parent_sha256 AND kind=:kind AND http_status IS NULL
             ))
             AND (
                 EXISTS (SELECT 1 FROM agency_bid
                         WHERE buyer_id=:buyer AND source=:source AND native_ref=:native_ref
                           AND report_url=:report_url)
                 OR EXISTS (SELECT 1 FROM agency_award
                            WHERE buyer_id=:buyer AND source=:source AND native_ref=:native_ref
                              AND COALESCE(staff_report_url, report_url)=:report_url)
             )"""
    candidates = [
        dict(link, buyer=buyer_id, source=source, portal=_PORTALS[source], kind=link.get("kind", kind))
        for link in _supporting_reports(_without_reposts(conn, buyer_id, links))
    ]
    if source == "ttc_board":
        # Check previous matches before filling any blank URL. A newly ambiguous window
        # needs review, even if the Board facts would otherwise replay without changes.
        held = set(map(tuple, conn.execute(
            "SELECT native_ref,portal_url FROM agency_solicitation "
            "WHERE buyer_id=? AND source=? AND portal_url IS NOT NULL", (buyer_id, source),
        )))
        stale = held.intersection((link["native_ref"], link["portal_url"]) for link in links)
        for candidate in candidates:
            pair = candidate["native_ref"], candidate["portal_url"]
            if pair in stale and conn.execute(
                "SELECT 1 FROM agency_solicitation WHERE portal_url=:portal_url AND " + match, candidate,
            ).fetchone():
                stale.remove(pair)
        if stale:
            raise ValueError(f"Changed evidence for TTC notice {min(stale)[1]}")
    return conn.executemany(
        "UPDATE agency_solicitation SET portal_url=:portal_url WHERE portal_url IS NULL AND " + match, candidates,
    ).rowcount

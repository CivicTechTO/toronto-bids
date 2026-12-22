"""Named TPL decisions in early Board meeting summaries published as HTML."""

from datetime import date
from hashlib import sha256
from importlib import resources
import json
from pathlib import Path
import tomllib

from lxml import html

from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation
from toronto_bids.sources.reviewed import import_agency_rows

SOURCE = "tpl_highlights"
_BOARD = "https://tpl.ca/about-the-library/board/meetings/"
_BIDS = {"lowest": "Lowest bidder", "negotiation": "Bid evaluation, authority to negotiate"}


def meetings():
    path = resources.files("toronto_bids.data").joinpath("tpl_highlights.toml")
    return tomllib.loads(path.read_text(encoding="utf-8"))["meetings"]


def documents():
    """The staged receipts are complete HTML pages outside the PDF corpus."""
    for item in meetings():
        yield item["url"], item["sha256"], "inline"


def fingerprint(meeting, passages):
    """Bind the source, meeting date and interpretation of each reviewed paragraph."""
    item = {k: v for k, v in meeting.items() if k != "review"}
    return sha256(json.dumps([item, passages], sort_keys=True).encode()).hexdigest()


def _verify(directory, meeting):
    url, digest = meeting["url"], meeting["sha256"]
    page = (directory / (digest + ".html")).read_bytes()
    day = date.fromisoformat(meeting["date"])
    if url != _BOARD + day.strftime("%Y-%b-%d/").lower() or sha256(page).hexdigest() != digest:
        raise ValueError(f"Changed TPL meeting archive at {url}")
    doc = html.fromstring(page.decode("utf-8"))
    title = f"Toronto Public Library Board - {day:%B} {day.day}, {day.year} Meeting Highlights"
    headings = [" ".join(h.text_content().split()) for h in doc.xpath("//main//h2")]
    if headings != [title] or doc.xpath('//link[@rel="canonical"]/@href') != [url]:
        raise ValueError(f"Unexpected TPL meeting page at {url}")
    paragraphs = doc.xpath("//main//p")
    passages = []
    for call in meeting["calls"]:
        position = call["paragraph"]
        if not 1 <= position <= len(paragraphs):
            raise ValueError(f"Missing TPL paragraph at {url}")
        text = " ".join(paragraphs[position - 1].text_content().split())
        if call["supplier"] not in text or call.get("amount", "") not in text:
            raise ValueError(f"Changed TPL supplier or amount at {url}")
        passages.append(text)
    if not passages or fingerprint(meeting, passages) != meeting["review"]:
        raise ValueError(f"Changed TPL decision evidence at {url}")


def import_history(conn, data_dir):
    """Require each HTML receipt and check existing records before inserting any results."""
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-public-library'").fetchone()
    if not buyer:
        raise ValueError("The Toronto Public Library buyer is missing")
    buyer_id = buyer[0]
    directory = Path(data_dir) / "agencies/tpl/pages"
    rows = {"agency_solicitation": [], "agency_bid": [], "agency_award": []}
    refs = set()
    urls = set()
    for meeting in meetings():
        _verify(directory, meeting)
        url = meeting["url"]
        urls.add(url)
        for call in meeting["calls"]:
            ref = f"{url}#{call['paragraph']}"
            name, kind = call["supplier"], call["kind"]
            if ref in refs or kind not in ("award", "engagement", "lowest", "negotiation"):
                raise ValueError(f"Unexpected TPL decision at {ref}")
            refs.add(ref)
            awarded = kind != "negotiation"
            rows["agency_solicitation"].append(AgencySolicitation(
                buyer_id, ref, call["title"], status="awarded" if awarded else None, source=SOURCE,
            ))
            # The Bendale cost is for the authorized contract. The summary gives
            # no submitted price. Xerox was selected only for negotiations.
            if kind in _BIDS:
                rows["agency_bid"].append(AgencyBid(
                    buyer_id, ref, name, result_stage=_BIDS[kind], status="not_stated", report_url=url, source=SOURCE,
                ))
            if awarded:
                rows["agency_award"].append(AgencyAward(
                    buyer_id, ref, name, call.get("amount"), award_date=meeting["date"], lot=call.get("terms"),
                    report_url=url, source=SOURCE,
                ))
    for table in rows:
        report = "NULL" if table == "agency_solicitation" else "report_url"
        for ref, source, url in conn.execute(
            f"SELECT native_ref,source,{report} FROM {table} WHERE buyer_id=?", (buyer_id,)
        ):
            if (source == SOURCE or url in urls or ref.partition("#")[0] in urls) and ref not in refs:
                raise ValueError(f"Unexpected TPL highlights reference in {table}")
    return import_agency_rows(conn, buyer_id, [], rows, str.strip)

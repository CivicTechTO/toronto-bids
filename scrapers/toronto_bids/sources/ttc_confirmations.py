"""Additional historical TTC awards corroborated by independent approvals or contract records."""

from datetime import date
import hashlib
from importlib import resources
import json
from pathlib import Path
import re
import tomllib

from lxml import html

from toronto_bids.amount import parse_agency_amount
from toronto_bids.linking import agency_portal
from toronto_bids.linking.supplier import supplier_key
from toronto_bids.models import AgencyAward, AgencyBid
from toronto_bids.sources import ttc_minutes, ttc_review
from toronto_bids.sources.reviewed import missing_rows, verify_pdf


def confirmations():
    data = resources.files("toronto_bids.data").joinpath("ttc_confirmations.toml")
    return tomllib.loads(data.read_text(encoding="utf-8"))["items"]


def _url(evidence):
    if "article" in evidence:
        url = evidence["article"]
        if not url.startswith("https://canada.constructconnect.com/dcn/news/infrastructure/"):
            raise ValueError("Unexpected TTC construction report URL")
        return url
    if "completion" in evidence:
        url = evidence["completion"]
        if not url.startswith("https://canada.constructconnect.com/dcn/certificates-and-notices/"):
            raise ValueError("Unexpected TTC completion certificate URL")
        return url
    if "certificate" in evidence:
        url = evidence["certificate"]
        if not url.startswith("https://canada.constructconnect.com/dcn/certificate-attachments/"):
            raise ValueError("Unexpected TTC certificate URL")
        return url
    if "pdf" in evidence:
        return ttc_review.BOARD + evidence["pdf"]
    return ttc_minutes.ARCHIVE + evidence["page"]


def documents(review):
    """Public URL, SHA-256 and archive role of every required PDF."""
    sources = {}
    for item in review:
        sources[ttc_review.BOARD + item["report"], item["sha256"], "ttc_board"] = None
        for source in item["evidence"]:
            if "certificate" in source:
                if "linked" not in item:
                    raise ValueError("Unexpected TTC certificate")
                sources[_url(source), source["sha256"], "ttc_certificate"] = None
            elif "pdf" in source:
                if source["kind"] == "ttc_certificate":
                    raise ValueError("Unexpected TTC document role")
                sources[_url(source), source["sha256"], source["kind"]] = None
    yield from sources


def _snapshots(review, kind):
    for item in review:
        for source in item["evidence"]:
            if kind in source:
                digest = source["sha256"]
                yield _url(source), f"pages/{digest}.html", digest


def certificates(review):
    """Public URL, archive-relative path and SHA-256 for each HTML completion certificate."""
    yield from _snapshots(review, "completion")


def articles(review):
    """Independent reports identifying the winning bidder after a conditional approval."""
    yield from _snapshots(review, "article")


def pages(review):
    """Public URL, archived filename stem and date for staging the inline minutes."""
    yield from dict.fromkeys(
        (_url(source), source["archive"], source["meeting_date"])
        for item in review for source in item["evidence"] if "page" in source
    )


def fingerprint(item, passages):
    """Bind each supplier allocation to the reviewed passages, source digests and approval date."""
    record = {k: v for k, v in item.items() if k != "review"}
    return hashlib.sha256(json.dumps([record, passages], sort_keys=True).encode()).hexdigest()


def _confirm(directory, item, report):
    passages = []
    for source in item["evidence"]:
        if "page" in source:
            path = directory / "pages" / (source["archive"] + ".html")
            if not path.exists():
                path = directory / "pages" / (source["meeting_date"] + ".html")
            tree = ttc_minutes._meeting(path.read_text(encoding="utf-8"), source["meeting_date"])
            # Later votes on changes need not link the initial staff paper.
            if not source.get("change") and report not in tree.xpath("//a/@href"):
                raise ValueError(f"Missing TTC agenda link for {report}")
            passages.append(ttc_minutes._passage(tree, source["heading"], source["paragraphs"]))
        elif source["sha256"] == item["sha256"] or _url(source) == report:
            raise ValueError(f"Missing independent TTC confirmation for {report}")
    if not item["evidence"] or fingerprint(item, passages) != item["review"]:
        raise ValueError(f"Changed TTC confirmation for {report}")
    return _url(item["evidence"][0])


def _check_bidders(conn, buyer, ref, report, item):
    bidders = item.get("bidders", [award[0] for award in item["awards"]])
    for bidder, (name, amount, *_) in zip(bidders, item["awards"], strict=True):
        if not conn.execute("""
            SELECT 1 FROM agency_bid WHERE buyer_id=? AND native_ref=? AND source='ttc_board'
            AND report_url=? AND bidder_name_raw=?
        """, (buyer, ref, report, bidder)).fetchone():
            raise ValueError(f"Missing TTC bidder {bidder} for {ref}")
        # Preserve foreign limits as text. When there is no single CAD amount,
        # also check for the same supplier and decision day, including undated awards.
        numeric = parse_agency_amount(amount)
        if conn.execute("""
            SELECT 1 FROM agency_award WHERE buyer_id=? AND native_ref<>?
              AND (staff_report_url=? OR report_url=? OR
                   (supplier_name_raw COLLATE NOCASE IN (?, ?) AND
                    (award_amount_numeric=? OR award_amount=? OR (? IS NULL AND award_date IS ?))))
        """, (buyer, ref, report, report, name, bidder, numeric, amount or None,
              numeric, item.get("award_date"))).fetchone():
            raise ValueError(f"Possible duplicate TTC award for {ref}")


def _require_passage(conn, report, notice):
    text, = conn.execute("SELECT text FROM background_pdf WHERE url=?", (report,)).fetchone()
    page, quote = notice
    pages = (text or "").split("\f")
    if not 1 <= page <= len(pages) or not quote or quote not in " ".join(pages[page - 1].split()):
        raise ValueError(f"Missing TTC approval in {report}")
    return quote


def _check_notice(conn, report, ref, contractor, amount, notice):
    quote = _require_passage(conn, report, notice)
    if ref not in quote or contractor not in quote or amount not in quote:
        raise ValueError(f"Missing TTC approval in {report}")


def _snapshot(directory, source):
    url, relative_path, digest = source
    body = (directory / relative_path).read_bytes()
    if hashlib.sha256(body).hexdigest() != digest:
        raise ValueError(f"Changed TTC supporting page at {url}")
    return html.fromstring(body)


def _check_conditional_award(directory, item, contractor):
    """The Lawrence vote required a bid review. The later certificate varies the contractor name."""
    page, proof, article = item["evidence"]
    if "page" not in page or "completion" not in proof or "article" not in article:
        raise ValueError("Missing TTC motion, certificate or award report")
    source, = articles([item])
    tree = _snapshot(directory, source)
    captions = [" ".join(c.text_content().split()) for c in tree.xpath("//main//figcaption")]
    scope = (article["work"], article["subject"])
    if (tree.xpath("//link[@rel='canonical']/@href") != [source[0]]
            or tree.xpath("(//main//time)[1]/@datetime") != [article["published"]]
            or not page["meeting_date"] < article["published"] < proof["performance"]
            or len(captions) != 1
            or f"was awarded to {contractor}." not in captions[0]
            or any(term not in captions[0] or term.casefold() not in proof["description"].casefold()
                   for term in scope)):
        raise ValueError(f"Changed TTC conditional award evidence for {item['reference']}")


def _check_site(conn, buyer, tree, item, proof):
    """A certificate without a number needs a unique site and scope on an explicit delegated award."""
    ref, site = item["reference"], proof["site"]
    (contractor, amount), = item["awards"]
    bidder, = item.get("bidders", [contractor])
    notice = proof["notice"][1]
    meeting = date.fromisoformat(site["meeting_date"])
    day = f"MEETING DATE: {meeting:%B} {meeting.day}, {meeting.year}"
    printed = proof.get("contractor", contractor)
    parties = (contractor, bidder, printed)
    if (not notice.startswith(day) or "Commission receive the notice of award of" not in notice
            or "Chair" not in notice or "Chief" not in notice
            or not site["posted_date"] < site["meeting_date"] < proof["performance"]
            or len({p.removesuffix(" Limited").removesuffix(" Ltd.") for p in parties}) != 1
            or parse_agency_amount(site.get("bid_price", amount)) != parse_agency_amount(amount)):
        raise ValueError(f"Changed TTC delegated award for {ref}")

    premises = tree.xpath("//main//section[h3='Identification of Premises']/div")
    locations = tree.xpath("//main//section[h3='Location of premises']/div/p")
    addresses = {" ".join(p.text_content().split()) for p in locations}
    detail = " ".join(" ".join(p.text_content().split()) for p in premises)
    if "premises" in site:
        # The W4-9 publication identifies both stations in this section only.
        if len(premises) != 1 or any(station not in detail for station in site["premises"]):
            raise ValueError(f"Missing TTC work sites for {ref}")
        location = detail
    else:
        if addresses != {site["address"]}:
            raise ValueError(f"Changed TTC work site for {ref}")
        location = site["address"]

    def key(text):
        return re.sub(r"\W+", " ", text.casefold()).strip()

    terms = [key(term) for term in site["terms"]]

    def matches(title):
        normalized = key(title or "")
        return all(term in normalized for term in terms)

    descriptions = (notice, proof["title"], proof["description"] + " " + location)
    if (not terms or not all(matches(text) for text in descriptions)
            or re.search(r"\b[A-Z]+\d+-\d+\b", detail)):
        raise ValueError(f"Changed TTC work description for {ref}")
    postings = conn.execute("""
        SELECT s.posted_date, s.portal_url, b.hst_basis
        FROM agency_solicitation s JOIN agency_bid b USING (buyer_id, native_ref)
        WHERE s.buyer_id=? AND s.native_ref=? AND b.bidder_name_raw=?
    """, (buyer, ref, bidder))
    if list(map(tuple, postings)) != [(site["posted_date"], None, site.get("hst_basis"))]:
        raise ValueError(f"Changed TTC posting or tax basis for {ref}")

    if conn.execute("""
        SELECT 1 FROM agency_award WHERE buyer_id=? AND native_ref<>?
          AND supplier_name_raw COLLATE NOCASE=? AND award_amount_numeric=?
    """, (buyer, ref, printed, parse_agency_amount(amount))).fetchone():
        raise ValueError(f"Possible duplicate TTC certificate contractor for {ref}")

    # A future procurement cannot explain earlier performance. A comparable
    # heading with an unknown posting date still needs review.
    others = conn.execute("""
        SELECT title FROM agency_solicitation
        WHERE buyer_id=:buyer AND native_ref<>:ref AND (posted_date IS NULL OR posted_date<=:performed)
        UNION ALL
        SELECT title FROM portal_listing
        WHERE buyer_id=:buyer AND (posted_date IS NULL OR posted_date<=:performed)
    """, dict(buyer=buyer, ref=ref, performed=proof["performance"]))
    if any(matches(title) for title, in others):
        raise ValueError(f"Ambiguous TTC work site for {ref}")


def _check_completion(conn, buyer, directory, item, report):
    """Check the original authorization against a separately published completion certificate."""
    ref = item["reference"]
    # The original Woodbine Beach bid key includes CONTRACT. Keep that key,
    # but check the number printed on both documents and possible aliases.
    number = ref.removeprefix("CONTRACT ")
    alias = number.replace("-", "")
    (contractor, amount), = item["awards"]
    bidder, = item.get("bidders", [contractor])
    proof, = [source for source in item["evidence"] if "completion" in source]
    if "execution" not in item:
        _check_notice(conn, report, number, contractor, amount, proof["notice"])
        if "receive the notice of award" not in proof["notice"][1]:
            _check_conditional_award(directory, item, contractor)
    source, = certificates([item])
    url = source[0]
    tree = _snapshot(directory, source)
    owner = proof.get("owner", "Toronto Transit Commission")
    expected = {
        "//main//h1": proof.get("heading", "Certificate of Completion"),
        "//main//section[h3='Publication date']/time": proof["published"],
        "//main//section[h3='Certificate']//p": proof["description"],
        "//main//dt[.='Name of Owner']/following-sibling::*[1][self::dd]": owner,
        "//main//dt[.='Name of Contractor']/following-sibling::*[1][self::dd]": proof.get("contractor", contractor),
        "//main//dt[.='Date substantially performed:']/following-sibling::*[1][self::dd]": proof["performance"],
        "//main//dt[.='Date certificate signed:']/following-sibling::*[1][self::dd]": proof.get("signed"),
    }
    # D8-13 and B3-10 print the reference under Identification of Premises.
    # The exact prefix suffices. The rest of the paragraph lists land parcels.
    if "premises" in proof:
        premises = tree.xpath("//main//section[h3='Identification of Premises']/div")
        if len(premises) != 1 or not " ".join(premises[0].text_content().split()).startswith(proof["premises"]):
            raise ValueError(f"Changed TTC premises for {ref}")
    statement = " ".join([proof["description"], proof.get("premises", "")])
    numbers = re.findall(r"\b[A-Z]+[0-9]+(?:-[0-9]+)?\b", statement)
    if "site" in proof:
        if numbers:
            raise ValueError(f"Unexpected contract number on TTC site record for {ref}")
        _check_site(conn, buyer, tree, item, proof)
    elif numbers not in ([number], [alias]):
        raise ValueError(f"Changed TTC certificate reference for {ref}")
    if (owner.removesuffix(".") != "Toronto Transit Commission"
            or tree.xpath("//meta[@property='og:url']/@content") != [url]
            or any([" ".join(el.text_content().split()) for el in tree.xpath(path)] != ([] if value is None else [value])
                   for path, value in expected.items())
            or not proof["performance"] <= proof.get("signed", proof["published"]) <= proof["published"]
            or "award_date" in item):
        raise ValueError(f"Changed TTC completion evidence for {ref}")

    if "execution" not in item and not conn.execute("""
        SELECT 1 FROM agency_solicitation s JOIN agency_bid b USING (buyer_id, native_ref)
        WHERE s.buyer_id=? AND s.native_ref=? AND s.source='ttc_board' AND s.title=?
          AND b.source='ttc_board' AND b.report_url=? AND b.bidder_name_raw=? AND b.status='compliant'
          AND b.bid_price_numeric=? AND replace(b.bid_price,' ','')=?
    """, (buyer, ref, proof["title"], report, bidder,
          parse_agency_amount(amount), proof.get("site", {}).get("bid_price", amount))).fetchone():
        raise ValueError(f"Changed TTC completion contract or bid for {ref}")
    if conn.execute("""
        SELECT 1 FROM agency_award WHERE buyer_id=? AND native_ref<>? AND (
            report_url=? OR replace(replace(upper(native_ref),'CONTRACT ',''),'-','')=?)
        UNION ALL
        SELECT 1 FROM agency_solicitation WHERE buyer_id=? AND native_ref<>?
            AND replace(replace(upper(native_ref),'CONTRACT ',''),'-','')=?
    """, (buyer, ref, url, alias, buyer, ref, alias)).fetchone():
        raise ValueError(f"Possible duplicate TTC completed contract for {ref}")


def _check_early_work(conn, buyer, item, report):
    """Match the delegated notice to the independently reported Tangiers Road award."""
    ref, early = item["reference"], item["early_work"]
    (name, amount), = item["awards"]
    schedule, minutes = item["evidence"]
    if (ref != "A35-19" or "award_date" in item or schedule["kind"] != "ttc_archive_document"
            or minutes["kind"] != "ttc_archive_minutes" or schedule["sha256"] == minutes["sha256"]):
        raise ValueError(f"Missing separate TTC award schedule for {ref}")
    _check_notice(conn, report, ref, name, amount, early["notice"])
    notice = early["notice"][1]
    _require_passage(conn, _url(minutes), [minutes["receipt_page"], notice + " RECEIVED"])
    scope = _require_passage(conn, report, early["scope"])
    history = _require_passage(conn, _url(schedule), schedule["schedule"])
    if ("receive the notice of award of Chair" not in notice or early["title"] not in notice
            or f"authorizing the award of a contract to {name}" not in notice
            or "relocation of watermains and sewers" not in scope or "Finch West Station" not in scope
            or "extending Tangiers Road" not in scope
            or not history.startswith("To date several early contracts have been awarded")
            or "• Tangiers Road extension and utility work at Finch West Station •" not in history):
        raise ValueError(f"Unconfirmed TTC project scope for {ref}")

    bids = [
        AgencyBid(buyer, ref, bidder, price, report_url=report, source="ttc_board",
                  status="compliant", result_stage="Board report")
        for bidder, price in early["offers"]
    ]
    if (len(bids) != 3 or [name, amount] not in early["offers"] or missing_rows(
            conn, "agency_bid", bids, "buyer_id=? AND (native_ref=? OR report_url=?)", (buyer, ref, report))):
        raise ValueError(f"Incomplete TTC schedule for {ref}")
    if not conn.execute("""
        SELECT 1 FROM agency_solicitation WHERE buyer_id=? AND native_ref=? AND source='ttc_board'
            AND title=? AND posted_date=? AND closing_date IS NULL AND portal_url IS NULL
    """, (buyer, ref, early["title"], early["posted_date"])).fetchone():
        raise ValueError(f"Changed TTC call for {ref}")
    if conn.execute("""
        SELECT 1 FROM agency_award WHERE buyer_id=? AND native_ref<>?
          AND (award_amount_numeric=? OR staff_report_url=? OR report_url=?)
    """, (buyer, ref, parse_agency_amount(amount), _url(schedule), _url(schedule))).fetchone():
        raise ValueError(f"Conflicting TTC award for {ref}")

    # The schedule names the road and work but no contract number. Check even undated notices.
    headings = conn.execute("""
        SELECT native_ref,title FROM agency_solicitation WHERE buyer_id=? AND native_ref<>?
        UNION ALL SELECT native_ref,title FROM portal_listing WHERE buyer_id=?
    """, (buyer, ref, buyer))
    for other, title in headings:
        words = re.sub(r"\W+", " ", (title or "").lower())
        if (re.search(r"\bA35\W*19\b", f"{other} {title}", re.I)
                or ("tangiers" in words and "exten" in words)
                or ("finch west" in words and re.search(r"utilit|road ?work|water ?main|sewer", words))):
            raise ValueError(f"Competing TTC early works for {ref}")


def _check_execution(conn, buyer, item, report):
    """A35-26 has a confirmed performing contractor, distinct from the three printed bidders."""
    ref, original = item["reference"], item["execution"]
    (contractor, amount), = item["awards"]
    first, second, certificate = item["evidence"]
    if ("bidders" in item or "completion" not in certificate or contractor != certificate["contractor"]
            or contractor != first["contractor"] or first["sha256"] == second["sha256"]
            or any("pdf" not in proof for proof in (first, second)) or _url(first) == _url(second)):
        raise ValueError(f"Missing independent TTC contract histories for {ref}")
    for proof in (first, second):
        if "was awarded the contract" not in proof["notice"][1]:
            raise ValueError(f"Missing TTC contract award for {ref}")
        _check_notice(conn, _url(proof), ref, proof["contractor"], amount, proof["notice"])

    # The appendix inserts a space in "(OHL, SA)" where page 1 prints "(OHL,SA)".
    offers = original["offers"]
    if (len(offers) != 3 or offers[0][1] != amount
            or supplier_key(contractor) in {supplier_key(bidder) for bidder, _ in offers}):
        raise ValueError(f"Changed TTC execution or bid identities for {ref}")
    _check_notice(conn, report, ref, offers[0][0].replace("(OHL, SA)", "(OHL,SA)"), amount, original["notice"])
    bids = [
        AgencyBid(buyer, ref, bidder, price, report_url=report, source="ttc_board",
                  hst_basis="including" if i == 0 else None, status="compliant", result_stage="Board report")
        for i, (bidder, price) in enumerate(offers)
    ]
    if missing_rows(conn, "agency_bid", bids, "buyer_id=? AND native_ref=?", (buyer, ref)):
        raise ValueError(f"Incomplete TTC bid schedule for {ref}")
    if not conn.execute("""
        SELECT 1 FROM agency_solicitation WHERE buyer_id=? AND native_ref=? AND source='ttc_board'
            AND title=? AND posted_date=? AND closing_date IS NULL AND portal_url IS NULL
    """, (buyer, ref, certificate["title"], original["posted_date"])).fetchone():
        raise ValueError(f"Changed TTC contract heading for {ref}")

    # A published commitment at the same value or on the same reports must be
    # reconciled before another source can be added. Never alias a bidder to the LP.
    if conn.execute("""
        SELECT 1 FROM agency_award WHERE buyer_id=:buyer AND (
            (native_ref<>:ref AND (award_amount_numeric=:amount
                OR report_url IN (:first,:second,:report) OR staff_report_url IN (:first,:second,:report)))
            OR (native_ref=:ref AND supplier_id IN (
                SELECT supplier_id FROM agency_bid WHERE buyer_id=:buyer AND native_ref=:ref)))
    """, dict(buyer=buyer, ref=ref, amount=parse_agency_amount(amount), first=_url(first),
              second=_url(second), report=report)).fetchone():
        raise ValueError(f"Duplicate TTC commitment or merged parties for {ref}")


def _linked_award(conn, buyer, item, report):
    """Confirm a performed contract under a reviewed MERX link without adding a second award."""
    ref, record = item["reference"], item["linked"]
    certificate, = item["evidence"]
    if "certificate" not in certificate:
        raise ValueError(f"Missing TTC certificate for {ref}")
    (contractor, amount), = item["awards"]
    links = [row for row in agency_portal.reviewed_links("ttc_board") if row["native_ref"] == ref]
    links = list(agency_portal._without_reposts(conn, buyer, links))
    if (not links or links[0]["portal_url"] != record["portal"] or links[0]["report_url"] != report
            or links[0]["sha256"] != item["sha256"] or certificate["contractor"] != contractor
            or not item["award_date"] < certificate["performance"] <= certificate["signed"]):
        raise ValueError(f"Changed TTC contract or portal evidence for {ref}")
    link, = links
    portal = link["portal_url"]
    # The certificate names the performing contractor. The approval date and
    # amount come from the original TTC notice, not the later certificate.
    _check_notice(conn, report, ref, contractor, amount, record["notice"])

    if not conn.execute("""
        SELECT 1 FROM agency_solicitation s JOIN portal_listing p ON p.buyer_id=s.buyer_id
        WHERE s.buyer_id=:buyer AND s.source='ttc_board' AND s.native_ref=:native_ref
          AND s.title=:title AND s.posted_date=:posted_date AND s.closing_date=:closing_date
          AND (s.status IS NULL OR s.status='awarded') AND (s.portal_url IS NULL OR s.portal_url=:portal_url)
          AND p.source='merx' AND p.native_ref IS :portal_ref AND p.portal_url=:portal_url
          AND p.title=:portal_title AND p.posted_date=:portal_posted_date AND p.closing_date=:portal_closing_date
          AND p.status='Closed' AND p.buyer_label IS :portal_buyer_label
          AND NOT EXISTS (SELECT 1 FROM agency_solicitation other
                          WHERE other.buyer_id=s.buyer_id AND other.portal_url=p.portal_url AND other.id<>s.id)
    """, dict(link, buyer=buyer)).fetchone():
        raise ValueError(f"Changed TTC linked solicitation for {ref}")

    # Preserve both raw supplier names, the price and both original schedules.
    for key, source, url, col in ((ref, "ttc_board", report, 0), (portal, "merx", record["bids"], 1)):
        bids = list(conn.execute("""
            SELECT bidder_name_raw, bid_price, bid_price_numeric, source, report_url
            FROM agency_bid WHERE buyer_id=? AND native_ref=? ORDER BY bid_price_numeric
        """, (buyer, key)))
        expected = [(bid[col], bid[2], parse_agency_amount(bid[2]), source, url) for bid in record["offers"]]
        if list(map(tuple, bids)) != expected:
            raise ValueError(f"Changed TTC bid schedule for {ref}")
    awards = conn.execute("""
        SELECT native_ref, source, supplier_name_raw, award_amount, award_amount_numeric,
               award_date, publication_date, report_url, lot, staff_report_url
        FROM agency_award WHERE buyer_id=? AND (
            native_ref IN (?, ?) OR report_url IN (?, ?) OR staff_report_url=? OR
            (supplier_name_raw IN (?, ?) AND award_amount_numeric=?))
    """, (buyer, ref, portal, record["award"], report, report, contractor,
          record["supplier"], parse_agency_amount(amount)))
    if list(map(tuple, awards)) != [(
        portal, "merx", record["supplier"], amount, parse_agency_amount(amount),
        record["date"], record["date"], record["award"], None, None,
    )]:
        raise ValueError(f"Missing or conflicting linked TTC award for {ref}")
    return portal, buyer, ref


def _hybrid_change(conn, buyer, item, report):
    """Confirm the priced conversion separately from the original unpriced 325-bus vote."""
    ref = item["reference"]
    month, units, amount = item["hybrid_change"]
    (name, price, lot), = item["awards"]
    evidence = [s for s in item["evidence"] if "passage" in s]
    vote, issued, later = [
        _require_passage(conn, _url(s), (int(s["pages"]), s["passage"])) for s in evidence
    ]
    if (ref != "P32PL17757" or price or lot != "325 low floor clean diesel buses"
            or not name.startswith("Nova Bus, ") or item["award_date"] != "2017-09-05"
            or [s["kind"] for s in evidence] != ["ttc_archive_decision", "ttc_archive_report", "ttc_archive_report"]
            or "September 5, 2017 to award up to 325 low floor clean diesel buses to Nova" not in vote
            or "delegate authority to the CEO to negotiate a contract change with Nova Bus" not in vote
            or (f"In {month}, TTC issued a contract change with Nova changing {units} clean diesel buses "
                f"to hybrid electric buses at a total cost of {amount}") != issued
            or "recently approved changes (55 hybrid electric buses" not in later):
        raise ValueError(f"Unconfirmed TTC diesel conversion for {ref}")
    names = {supplier_key(alias) for alias in (name, "Nova Bus", "Nova Bus Inc.", "Nova", name + " (Nova)")}
    for (supplier,) in conn.execute("""
        SELECT supplier_name_raw FROM agency_award
        WHERE buyer_id=? AND native_ref<>? AND award_amount_numeric=?
    """, (buyer, ref, parse_agency_amount(amount))):
        if supplier_key(supplier) in names:
            raise ValueError(f"Possible duplicate TTC conversion for {ref}")
    # The 55th conversion was still pending at the quoted price. The later
    # approval covers all 55 without stating the final price of that one bus.
    return AgencyAward(
        buyer, ref, name, amount, lot=f"{month} change – {units} of 325 diesel buses to hybrids",
        report_url=_url(evidence[1]) + "#page=" + evidence[1]["pages"], staff_report_url=report, source="ttc_board",
    )


def import_history(conn, data_dir):
    """Verify the complete batch before filling awards for the existing TTC bid references."""
    review = confirmations()
    directory = Path(data_dir) / "agencies/ttc_history"
    for url, digest, kind in documents(review):
        verify_pdf(directory / "documents" / (digest + ".pdf"), digest)
        if kind == "ttc_certificate":
            continue  # Independent public Form 9, outside the TTC Board PDF collection.
        if not conn.execute("""
            SELECT 1 FROM background_pdf WHERE url=? AND sha256=? AND kind=? AND http_status IS NULL
        """, (url, digest, kind)).fetchone():
            raise ValueError(f"Missing or conflicting TTC document at {url}")

    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-transit-commission'").fetchone()
    if not buyer:
        raise ValueError("The TTC buyer is missing")
    decisions, linked, changes = [], [], {}
    for item in review:
        report = ttc_review.BOARD + item["report"]
        ref = item.get("reference", report)
        source = _confirm(directory, item, report)
        if any("completion" in proof for proof in item["evidence"]):
            _check_completion(conn, buyer[0], directory, item, report)
        if "linked" in item:
            linked.append(_linked_award(conn, buyer[0], item, report))
            continue
        if "early_work" in item:
            _check_early_work(conn, buyer[0], item, report)
        if "execution" in item:
            _check_execution(conn, buyer[0], item, report)
        else:
            _check_bidders(conn, buyer[0], ref, report, item)
        decisions.append((ref, report, item.get("award_date"), source, item["awards"]))
        if "hybrid_change" in item:
            changes[ref] = _hybrid_change(conn, buyer[0], item, report)
    result = ttc_review._import_decisions(conn, decisions, changes=changes)
    conn.executemany("""
        UPDATE agency_solicitation SET status='awarded', portal_url=?
        WHERE buyer_id=? AND native_ref=? AND source='ttc_board' AND (status IS NULL OR portal_url IS NULL)
    """, linked)
    return result

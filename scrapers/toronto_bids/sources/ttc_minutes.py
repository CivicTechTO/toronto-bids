"""Extract decisions from historical TTC meeting pages that publish minutes inline."""

import datetime
import hashlib
from importlib import resources
import json
import re
import tomllib

from lxml import etree, html

from toronto_bids.amount import parse_amount
from toronto_bids.sources.reviewed import verify_pdf

ARCHIVE = "https://www.ttc.ca/All-public-meetings/board/"
_AMOUNT = r"\$\s*\d+(?:,\d{3})*(?:\.\d\d)?(?: million)?"
_MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"


def meetings():
    data = resources.files("toronto_bids.data").joinpath("ttc_minutes.toml")
    review = tomllib.loads(data.read_text(encoding="utf-8"))
    for meeting in review.values():
        meeting["reports"].extend(item["sha256"] for item in meeting.get("items", []))
    return review


def _allocations(body, itemized):
    """Read one award or a complete itemized inventory order."""
    if not re.search(r"(Commission|Board).{0,20}(authorize|approve)\b", body, re.I):
        return []
    if re.search(r"notice of award|receive\b|subject to|additional funds|conditional|amendment|"
                 r"contract change|combined|USD|foreign currency", body, re.I):
        return []
    if itemized and not any("including applicable taxes" in row for row in itemized):
        # Committee tables and lists supply one name and price per row.
        rows = []
        for line in itemized:
            if line == "Firm Upset Limit Amount":
                continue
            pair = re.fullmatch(rf"(?:\d+\. )?(.+?) (?:/\s*)?({_AMOUNT})", line)
            if not pair:
                return []
            name, amount = pair.groups()
            if name in {"Total", "For a total upset limit of", "Total Upset Limit Amount"}:
                values = [parse_amount(price) for _, price in rows]
                if line != itemized[-1] or None in values or round(sum(values), 2) != parse_amount(amount):
                    return []
            else:
                rows.append((name, amount))
        return rows if len(re.findall(_AMOUNT, body)) == len(re.findall(_AMOUNT, " ".join(itemized))) else []
    body, _, total = body.partition("The total award would be")
    prices = re.findall(_AMOUNT, body)
    if len(prices) == 1 and not total and "following companies" not in body.lower():
        prefix = body.partition("$")[0]
        parts = re.split(rf"submitted by | to (?!{_MONTH} )", prefix, flags=re.I)
        if len(parts) < 2:
            parts = body.split(prices[0] + " to ", 1)
            if len(parts) < 2:
                return []
        name = re.split(r",? (?:in the |for |and (?:the )?(?:issuance|award) )", parts[1],
                        flags=re.I)[0].rstrip(" ,")
        name = re.sub(r",? \([A-Za-z][^()]*\)$", "", name)
        return [(name, prices[0])] if name and re.search(r"[a-z]", name, re.I) else []

    rows = []
    for line in re.split(r"\s+including applicable taxes\.?", body.rpartition(":")[2], flags=re.I):
        if not line.strip():
            continue
        pair = re.fullmatch(
            rf"(.{{1,100}}) for (?:an upset limit of )?({_AMOUNT})(?: \(CDN\))?", line.strip(" -•"),
        )
        if not pair:
            return []
        rows.append(pair.groups())
    if total:
        stated = re.findall(_AMOUNT, total)
        amounts = [parse_amount(price) for _, price in rows]
        if len(stated) != 1 or None in amounts or round(sum(amounts), 2) != parse_amount(stated[0]):
            return []
    return rows if len(rows) == len(prices) else []


def _outcomes(root):
    """An approval can be a paragraph or its own line following a break."""
    for node in root.iter("p", "br"):
        if node.tag == "p":
            if node.text_content().strip().casefold() == "approved":
                yield node, []
            elif (node.text or "").strip().casefold() == "approved" and node.find("strong") is not None:
                # The next numbered heading shares this paragraph.
                yield node, []
        elif (node.tail or "").strip().casefold() == "approved":
            parent = node.getparent()
            if parent.tag == "p":
                words = list(parent.itertext())
                yield parent, [" ".join(" ".join(words[:words.index(node.tail)]).split())]
            else:
                yield node, []


def _meeting(page, meeting_date):
    try:
        root = html.fromstring(page)
    except etree.ParserError as error:
        raise ValueError("Invalid TTC meeting page") from error
    if meeting_date:
        day = datetime.date.fromisoformat(meeting_date)
        title = " ".join((root.findtext(".//title") or "").split())
        if re.findall(rf"{_MONTH} \d{{1,2}}, \d{{4}}", title) != [f"{day:%B} {day.day}, {day.year}"]:
            raise ValueError(f"Unexpected TTC meeting date for {meeting_date}")
    return root


def approved_items(page, *, meeting_date=None):
    """Require an explicit approval immediately after the recommendation."""
    yield from _approvals(_meeting(page, meeting_date))


def _approvals(root):
    for outcome, lines in _outcomes(root):
        itemized = []
        if lines and re.search("it is recommended", lines[0], re.I):
            body = lines[0]
            awards = _allocations(body, itemized)
            if awards:
                yield body, awards
            continue
        for prev in outcome.itersiblings(preceding=True):
            if prev.tag not in ("p", "ol", "ul", "table"):
                break
            line = " ".join(" ".join(prev.itertext()).split())
            if prev.tag == "ol" and len(prev) == 1:
                line = "1. " + line
            if prev.tag in ("ul", "table"):
                itemized = [" ".join(" ".join(r.itertext()).split()) for r in prev.xpath(".//tr|./li")]
            if line.casefold() in {"approved", "received", "deferred", "carried", "rejected"}:
                break
            lines.append(line)
            start = re.search("it is recommended", line, re.I)
            if start:
                lines[-1] = line[start.start():]
                if len(lines) > 2 and all(re.search(r" /\s*\$", s) for s in lines[:-1]):
                    itemized = list(reversed(lines[:-1]))
                body = " ".join(reversed(lines))
                awards = _allocations(body, itemized)
                if awards:
                    yield body, awards
                break


def _key(text):
    # Ignore layout and punctuation but preserve decimal points in monetary amounts.
    return "".join(re.findall(r"[a-z0-9$]+|(?<=\d)\.(?=\d)", text.lower()))


def _staff(conn, directory, digest):
    verify_pdf(directory / "documents" / (digest + ".pdf"), digest)
    held = conn.execute("""
        SELECT DISTINCT b.native_ref, p.url, p.text
        FROM background_pdf p JOIN agency_bid b ON p.url=b.report_url JOIN buyer t ON b.buyer_id=t.id
        WHERE p.sha256=? AND p.kind='ttc_board' AND p.http_status IS NULL
        AND b.source='ttc_board' AND t.slug='toronto-transit-commission'
    """, (digest,)).fetchall()
    if len(held) != 1 or not held[0][2]:
        raise ValueError(f"Missing or ambiguous TTC report {digest}")
    return held[0]


def decision(conn, directory, digest, approved):
    """An approved passage must identify one held report, with its existing TTC bid reference."""
    ref, report, text = _staff(conn, directory, digest)
    # A recommendation can span a page boundary with a running title and page number.
    text = _key(re.sub(r"(?m)^.+[ \t]{4,}\d+\n\f", "", text))
    matches = {body: rows for body, rows in approved if _key(body) in text}
    if len(matches) != 1:
        raise ValueError(f"Expected one TTC approval for {ref}")
    body, rows = next(iter(matches.items()))
    return ref, report, body, rows


def _passage(root, heading, count):
    paragraphs = [" ".join(" ".join(p.itertext()).split()) for p in root.xpath("//p|//li[not(.//p)]")]
    starts = [i for i, text in enumerate(paragraphs) if text.startswith(heading)]
    if len(starts) != 1 or starts[0] + count > len(paragraphs):
        raise ValueError(f"Missing or ambiguous TTC decision: {heading}")
    return " ".join(paragraphs[starts[0]:starts[0] + count])


def _reviewed(conn, directory, item, root, pages):
    """Check specific votes whose language or allocation layout differs from the report."""
    ref, report, text = _staff(conn, directory, item["sha256"])
    body = _passage(root, item["heading"], item["paragraphs"])
    outcome = item.get("outcome", "Approved")
    if not body.endswith(outcome):
        raise ValueError(f"Missing TTC approval for {ref}")
    rows = item.get("awards") or _allocations(body.removesuffix(outcome).strip(), [])
    staff = _key(text)
    if not rows or any(_key(name) not in staff or _key(price.lstrip("$")) not in staff
                       for name, price in rows):
        raise ValueError(f"Unconfirmed TTC allocation for {ref}")

    # Two later votes adopt a deferred report by its exact date and title.
    # Include both passages in the review, with the original staff link.
    agenda = root
    if "deferred" in item:
        if item["deferred"] not in pages:
            raise ValueError(f"Missing earlier TTC meeting for {ref}")
        prior_url, agenda = pages[item["deferred"]]
        prior = _passage(agenda, item["earlier_heading"], 3)
        body = " ".join((prior_url, prior, body))
    if report not in agenda.xpath("//a/@href"):
        raise ValueError(f"Missing TTC agenda link for {ref}")
    if "attachment" in item:
        digest = item["attachment"]
        verify_pdf(directory / "documents" / (digest + ".pdf"), digest)
        follow_up = conn.execute("""
            SELECT url, text FROM background_pdf
            WHERE kind='ttc_archive_document' AND sha256=? AND http_status IS NULL
        """, (digest,)).fetchall()
        if len(follow_up) != 1 or follow_up[0][0] not in root.xpath("//a/@href"):
            raise ValueError(f"Unconfirmed TTC attachment for {ref}")
        recommendation = text.split("RECOMMENDATION", 1)[-1].split("FUNDING", 1)[0]
        if not recommendation.strip() or _key(recommendation) not in _key(follow_up[0][1] or ""):
            raise ValueError(f"Changed TTC attachment for {ref}")
        body = " ".join((body, follow_up[0][0], digest))
    return ref, report, body, rows


def fingerprint(date, url, results):
    """Bind the approved text, source links and parsed awards independently of site chrome."""
    return hashlib.sha256(json.dumps([date, url, results]).encode()).hexdigest()


def _read_minutes(directory, date, meeting):
    path = directory / "pages" / (meeting["archive"] + ".html")
    if not path.exists():
        path = directory / "pages" / (date + ".html")
    return _meeting(path.read_text(encoding="utf-8"), date)


def corrections(conn, directory, review):
    """Verify a later vote rescinding one allocation and authorizing its replacement."""
    changes = {}
    for date, meeting in review.items():
        for item in meeting.get("corrections", []):
            prior = item["prior"]
            if prior >= date or item["original"] not in review[prior]["reports"]:
                raise ValueError(f"Missing original TTC approval for {date}")
            _, original, _ = _staff(conn, directory, item["original"])
            digest = item["sha256"]
            verify_pdf(directory / "documents" / (digest + ".pdf"), digest)
            report, = conn.execute("""
                SELECT url, text FROM background_pdf WHERE sha256=? AND kind='ttc_archive_document'
                AND http_status IS NULL
            """, (digest,)).fetchall()
            root = _read_minutes(directory, date, meeting)
            body = _passage(root, item["heading"], 3)
            motion = body.removeprefix(item["heading"]).removesuffix(" Approved").strip()
            old, new = item["rescinded"], item["approved"]
            if (not body.endswith(" Approved") or report[0] not in root.xpath("//a/@href")
                    or _key(motion) not in _key(report[1] or "")
                    or f"rescind the authorization for award to {old[0]} in the amount of {old[1]} and "
                       "authorize the award" not in motion
                    or f" to {new[0]} for {new[1]} including applicable taxes" not in motion
                    or (original, prior) in changes):
                raise ValueError(f"Unconfirmed TTC correction for {original}")
            changes[original, prior] = (tuple(old), new, report[0], date, ARCHIVE + meeting["page"])
    return changes


def decisions(conn, directory, review):
    earlier = {item["deferred"] for m in review.values() for item in m.get("items", []) if "deferred" in item}
    pages = {}
    for date, meeting in sorted(review.items()):
        url = ARCHIVE + meeting["page"]
        root = _read_minutes(directory, date, meeting)
        if date in earlier:
            pages[date] = url, root
        items = list(_approvals(root))
        reviewed = {item["sha256"]: item for item in meeting.get("items", [])}
        results = [
            _reviewed(conn, directory, reviewed[digest], root, pages) if digest in reviewed
            else decision(conn, directory, digest, items)
            for digest in meeting["reports"]
        ]
        if fingerprint(date, url, results) != meeting["review"]:
            raise ValueError(f"Changed TTC minutes or extracted awards for {date}")
        for ref, report, _, rows in results:
            yield ref, report, date, url, rows

"""Compare the attachments listed on successive public eSCRIBE meeting pages offline."""

import hashlib
import re
from urllib.parse import urljoin

from lxml import etree, html

from toronto_bids.sources import trca_board


STAGES = ("Agenda", "PostAgenda", "Merged", "PostMinutes")


def _page(folder, mid, stage, links):
    path = folder / f"{mid}-{stage}.html"
    page = dict(meeting_id=mid, stage=stage, file=path.name)
    urls = [trca_board._absolute(link["Url"]) for link in links if link["Format"] == "HTML"]
    if not urls:
        return dict(page, state="unlisted"), {}
    expected = trca_board._absolute(f"Meeting.aspx?Id={mid}&Agenda={stage}&lang=English")
    if urls != [expected]:
        return dict(page, state="invalid_link", urls=urls), {}
    page["url"] = expected
    if not path.is_file() or path.is_symlink():
        return dict(page, state="missing_page"), {}
    raw = path.read_bytes()
    page["sha256"] = hashlib.sha256(raw).hexdigest()
    try:
        text = raw.decode("utf-8")
        tree = html.fromstring(text)
        forms = tree.xpath("//form")
        if (len(forms) != 1 or urljoin(trca_board._absolute("/"), forms[0].get("action", "")) != expected
                or not forms[0].find_class("AgendaItem") or "</html>" not in text.lower()):
            raise ValueError("Unexpected meeting form or incomplete page")
        anchors = list(trca_board.attachment_links(tree))
        # Numbered panels still identify attachments if both the visible
        # filename and sequence markup change. Empty placeholders have no ID.
        panels = [node for node in tree.xpath("//*[@class]")
                  if re.search(r"\bAgendaItemAttachment\d+\b", node.get("class"))]
        if (len(anchors) != len(panels) or len(anchors) != len(tree.find_class("Sequence"))
                or any(len(node.xpath("./a[@href]")) != 1 for node in panels)
                # Placeholders may contain nested panels, but only numbered
                # panels have direct attachment links.
                or any(node not in panels and node.xpath("./a")
                       for node in tree.find_class("AgendaItemAttachment"))
                or any(slot is None or not slot[1].strip() for _, slot in anchors)):
            raise ValueError("Unrecognized attachment link, item or sequence")
        # Mobile and desktop copies must agree. A map can still appear under several items.
        entries = dict.fromkeys(anchors)
        if len({slot[:2] for _, slot in entries}) != len(entries):
            raise ValueError("Conflicting attachments at the same item and sequence")
    except (ValueError, etree.ParserError) as exc:
        return dict(page, state="invalid_page", error=str(exc)), {}
    return dict(page, state="observed"), {slot: number for number, slot in entries}


def _position_state(documents):
    digests = {doc["sha256"] for doc in documents if doc["state"] == "verified"}
    if len(digests) > 1:
        return "changed"
    if all(doc["state"] == "not_indexed" for doc in documents):
        return "not_indexed"
    if all(doc["state"] == "verified" for doc in documents):
        return "verified"
    return "partial" if digests else "unverified"


def _links(meetings):
    for meeting in meetings:
        for link in meeting.get("MeetingDocumentLink") or []:
            if link["Type"] in (*STAGES, "AgendaCover") and link["Format"] in ("HTML", ".pdf"):
                yield dict(meeting_id=meeting["ID"], stage=link["Type"], format=link["Format"],
                           url=trca_board._absolute(link["Url"]), title=link.get("Title"))


def _read_pages(meetings, folder):
    pages, observed = [], {}
    for meeting in meetings:
        mid = meeting["ID"]
        for stage in STAGES:
            links = [link for link in meeting.get("MeetingDocumentLink") or []
                     if link["Type"] == stage and link["Format"] in (".pdf", "HTML")]
            if not links and not (stage == "Agenda" and meeting.get("HasAgenda")):
                continue
            page, entries = _page(folder, mid, stage, links)
            pages.append(page)
            if page["state"] == "observed":
                observed[mid, stage] = entries
    return pages, observed


def _changes(before, after, document):
    for (mid, stage), old in before.items():
        if (mid, stage) not in after:
            continue  # Unseen pages cannot establish the removal of a position.
        new = after[mid, stage]
        for slot in sorted(old.keys() | new.keys()):
            previous, current = old.get(slot), new.get(slot)
            if previous == current:
                continue
            if previous and current:
                state = _position_state([document(previous), document(current)])
                if state == "verified":
                    state = "identical"
            else:
                state = "removed" if previous else "added"
            item, sequence, title = slot
            yield dict(meeting_id=mid, stage=stage, item=item, sequence=sequence, title=title,
                       before=previous, after=current, state=state)


def verify(meetings, folder, check_pdf, *, earlier, earlier_folder):
    """Report every observed attachment position, including items added after the agenda."""
    files = {}

    def document(number):
        if number not in files:
            state, digest = check_pdf(number)
            files[number] = dict(id=number, state=state, sha256=digest)
        return files[number]

    pages, observed = _read_pages(meetings, folder)
    old_pages, before = _read_pages(earlier, earlier_folder) if earlier_folder is not None else ([], {})
    # A removed link may be the only record of a file. Retain its check
    # even when the replacement page is missing and cannot be compared.
    for entries in before.values():
        for number in entries.values():
            document(number)
    changes = list(_changes(before, observed, document))
    positions, without_pages = [], []
    for meeting in meetings:
        mid = meeting["ID"]
        stages = [stage for stage in STAGES if (mid, stage) in observed]
        if not stages:
            without_pages.append(mid)
            continue
        slots = {}
        for stage in stages:
            for slot, number in observed[mid, stage].items():
                slots.setdefault(slot, {})[stage] = number
        for (item, sequence, title), ids in slots.items():
            state = _position_state([document(number) for number in ids.values()])
            first = stages.index(next(iter(ids)))
            # A Post Agenda can be supplementary. Count its own additions
            # without assuming that it republishes the original agenda.
            missing = [stage for stage in stages[first:] if stage != "PostAgenda" and stage not in ids]
            positions.append(dict(meeting_id=mid, item=item, sequence=sequence, title=title, ids=ids,
                                  state=state, missing_from=missing))
    links = list(_links(meetings))
    lost = [link for link in _links(earlier) if link not in links]
    return dict(pages=pages, without_pages=without_pages, earlier_pages=old_pages, changes=changes, positions=positions,
                documents=list(files.values()), links=links, lost_links=lost,
                verified=bool(pages) and not lost and not without_pages
                and all(page["state"] == "observed" for page in pages + old_pages)
                and all(change["state"] in ("added", "identical") for change in changes)
                and all(row["state"] == "verified" and not row["missing_from"] for row in positions))

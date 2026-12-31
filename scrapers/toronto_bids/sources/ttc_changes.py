"""TTC contract histories, approved increases and an award withdrawn before its replacement tender."""

from datetime import date
from decimal import Decimal
from importlib import resources
from pathlib import Path
import re
import tomllib

from toronto_bids.amount import parse_agency_amount
from toronto_bids.linking.supplier import supplier_key
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation
from toronto_bids.sources import ttc_confirmations, ttc_minutes, ttc_submissions
from toronto_bids.sources.reviewed import missing_rows
from toronto_bids.store import db

BUYER = "toronto-transit-commission"
SOURCE = "ttc_board"


def reports():
    data = resources.files("toronto_bids.data").joinpath("ttc_changes.toml")
    return tomllib.loads(data.read_text(encoding="utf-8"))["reports"]


def documents(review):
    """Include the cancellation, replacement award and complete contract histories."""
    yield from ttc_submissions.documents(review)


def _vote(conn, root, item):
    staff = item["staff"]
    _, digest, kind = item["decision"]
    page = (root / "pages" / (digest + ".html")).read_text(encoding="utf-8")
    tree = ttc_minutes._meeting(page, item["date"])
    passage = ttc_minutes._passage(tree, item["heading"], 3)
    motion = passage.removeprefix(item["heading"] + " ").removesuffix(" Approved")
    amounts = [item["amount"]] + ([item["limit"]] if "limit" in item else [])
    if (kind != "inline" or staff[0] not in tree.xpath("//a/@href")
            or not passage.endswith(" Approved") or not motion.startswith("It is recommended")
            or item["supplier"] not in motion or re.findall(ttc_minutes._AMOUNT, motion) != amounts
            or ttc_confirmations.fingerprint(item, [passage]) != item["review"]):
        raise ValueError(f"Changed TTC vote for {staff[0]}")
    if item["change"] == "extension":
        # The motion is printed in the minutes. There is no proven 2005 contract or lot ID.
        ttc_submissions._passage(conn, staff, item["record"])
        approval = ttc_submissions._passage(conn, staff, item["authority"])
        if (staff[2] != "ttc_archive_minutes" or "increase the upset limit by " + item["amount"] not in motion
                or passage.removesuffix(" Approved") + " APPROVED" not in approval):
            raise ValueError(f"Unconfirmed TTC extension for {staff[0]}")
        return staff[0] + "#page=" + str(item["authority"][0])
    if staff[2] != SOURCE:
        raise ValueError(f"Unexpected TTC staff report for {staff[0]}")
    ttc_submissions._passage(conn, staff, [1, motion])
    if item["change"] == "increase":
        history = ttc_submissions._passage(conn, staff, item["authority"])
        if (re.findall(ttc_minutes._AMOUNT, history) != [item["prior"], *amounts]
                or "additional funds in the amount of " + item["amount"] not in motion
                or parse_agency_amount(item["prior"]) + parse_agency_amount(item["amount"])
                != parse_agency_amount(item["limit"])):
            raise ValueError(f"Unconfirmed TTC increase for {staff[0]}")
    elif item["change"] != "cancellation":
        raise ValueError(f"Unexpected TTC change for {staff[0]}")
    return staff[0]


def _schedule(conn, buyer, ref, item):
    """Require each published row, including rejections and no-bids, before changing a status."""
    bids = [AgencyBid(
        buyer, ref, name, price or None, report_url=ref, source=SOURCE, hst_basis=basis or None,
        status=status, result_stage="Board report",
    ) for name, status, price, basis in item["offers"]]
    if missing_rows(conn, "agency_bid", bids, "buyer_id=? AND (native_ref=? OR report_url=?)", (buyer, ref, ref)):
        raise ValueError(f"Incomplete TTC schedule for {ref}")


def _rebid(conn, buyer, item):
    later, decision = item["related"]
    rebid = item["rebid"]
    ref = later[0]
    history = ttc_submissions._passage(conn, later, item["cancellation"])
    approval = ttc_submissions._passage(conn, decision, rebid["approval"])
    original, replacement = (date.fromisoformat(call["date"]) for call in (item, rebid))
    if (later[2] != SOURCE or decision[2] != "ttc_archive_decision"
            or item["staff"][0] == ref or not item["date"] < rebid["posted_date"] < rebid["date"]
            or f"{original:%B %d, %Y} and a contract was awarded to {item['supplier']}" not in history
            or "Staff cancelled the Contract and re-bid the work" not in history
            or f"{replacement:%B %d, %Y} adopted the recommendation" not in approval
            or f"to {rebid['supplier']} in the amount of {rebid['amount']}" not in approval):
        raise ValueError(f"Unconfirmed TTC cancellation or replacement for {ref}")
    _schedule(conn, buyer, ref, rebid)
    call = AgencySolicitation(buyer, ref, rebid["title"], "awarded", rebid["posted_date"], source=SOURCE)
    award = AgencyAward(
        buyer, ref, rebid["supplier"], rebid["amount"], award_date=rebid["date"], report_url=ref, source=SOURCE,
    )
    if (missing_rows(conn, "agency_solicitation", [call], "buyer_id=? AND native_ref=?", (buyer, ref))
            or missing_rows(conn, "agency_award", [award],
                            "buyer_id=? AND (native_ref=? OR report_url=? OR staff_report_url=?)",
                            (buyer, ref, ref, ref))):
        raise ValueError(f"Missing TTC replacement for {ref}")


def _check_overlap(conn, buyer, ref, item):
    """A matching amount or authorization under a different key requires another review."""
    report = item["staff"][0]
    values = {parse_agency_amount(item[k]) for k in ("amount", "limit") if k in item}
    names = {supplier_key(name) for name in [item["supplier"], *item.get("check_names", [])]}
    for other, supplier, price, amount, day, staff, decision in conn.execute("""
        SELECT native_ref,supplier_name_raw,award_amount,award_amount_numeric,award_date,staff_report_url,report_url
        FROM agency_award WHERE buyer_id=? AND native_ref<>?
    """, (buyer, ref)):
        # The same meeting awarded DaimlerChrysler $293,000 under a distinct bearings report.
        if ([other, price] == item.get("separate") and other == staff and supplier == item["supplier"]
                and day == item["date"] and decision == item["decision"][0] and amount == parse_agency_amount(price)):
            continue
        if (report in (staff, decision)
                or ((amount in values or day == item["date"]) and supplier_key(supplier) in names)):
            raise ValueError(f"Possible duplicate TTC decision for {ref}")


def _on_call_rows(conn, buyer, item):
    """Two successive reports distinguish the original single-source order from each increase."""
    first, second = item["staff"], item["related"][0]
    decisions = [item["decision"], item["related"][1]]
    supplier, ref, original = item["supplier"], item["reference"], item["amount"]
    if (ref != "C13SB17600" or len(set(doc[1] for doc in documents([item]))) != 4
            or len(item["amendments"]) != 2 or ttc_confirmations.fingerprint(item, []) != item["review"]):
        raise ValueError("Changed TTC on-call review")

    initial = date.fromisoformat(item["date"])
    rows = [AgencyAward(
        buyer, ref, supplier, original, award_date=item["date"], lot="Original contract",
        source=SOURCE, report_url=first[0],
    )]
    for staff, decision, terms, authority, table, adoption in zip(
        [first, second], decisions, item["amendments"], item["authority"], item["tables"], item["votes"], strict=True,
    ):
        day, previous, increase, limit, expiry = terms
        approved = date.fromisoformat(day)
        history = ttc_submissions._passage(conn, staff, authority)
        amounts = ttc_submissions._passage(conn, staff, table)
        vote = ttc_submissions._passage(conn, decision, adoption)
        order = (f"On {initial:%B} {initial.day}, {initial.year}, single source approval was sought and received "
                 f"by the CEO to retain the services of {supplier}")
        if (staff[2] != "ttc_archive_report" or decision[2] != "ttc_archive_decision"
                or order not in history or "split into two separate packages" not in history
                or "on an on-call basis" not in history or ref not in amounts
                or re.findall(ttc_minutes._AMOUNT, amounts) != [original, previous, increase, limit]
                or sum(map(parse_agency_amount, terms[1:3])) + parse_agency_amount(original) != parse_agency_amount(limit)
                or day <= rows[-1].award_date or f"{approved:%B} {approved.day}, {approved.year}" not in vote
                or not re.search(r"Board (?:approved|adopted) the recommendations", vote)
                or f"amendment to {supplier}" not in vote or f"Contract {ref} – On-Call Miscellaneous Services" not in vote
                or f"increasing the contract upset limit amount by {increase}" not in vote
                or f"total upset limit amount to {limit}" not in vote
                or f"extending the contract expiry date to {expiry}" not in vote):
            raise ValueError(f"Conflicting TTC contract history for {ref}")
        rows.append(AgencyAward(
            buyer, ref, supplier, increase, award_date=day, lot=f"Increase and extension to {expiry}",
            source=SOURCE, staff_report_url=staff[0], report_url=decision[0],
        ))
    return rows


def _dollars(value):
    return Decimal(value.removeprefix("$").replace(",", ""))


def _train_door_rows(conn, buyer, item):
    """The contract prices exclude taxes the TTC separately authorized for self-assessment."""
    staff, decision = item["staff"], item["decision"]
    ref, supplier = item["reference"], item["supplier"]
    if (ref != "C31PA15794" or staff[2] != "ttc_archive_report" or decision[2] != "ttc_archive_decision"
            or staff[1] == decision[1] or len(item["history"]) != 3
            or ttc_confirmations.fingerprint(item, []) != item["review"]):
        raise ValueError("Changed TTC train door review")

    rows = []
    prior = Decimal(0)
    for index, (terms, passage) in enumerate(zip(item["history"], item["approvals"], strict=True)):
        day, price, tax, lot = terms
        issued = date.fromisoformat(day)
        history = ttc_submissions._passage(conn, staff, passage)
        action = (f"Contract Amendment No. {index}, in the amount of {price} was issued to {supplier} contract"
                  if index else f"contract {ref} was awarded to {supplier}")
        if (f"{action} on {issued:%B} {issued.day}, {issued.year}" not in history
                or re.findall(ttc_minutes._AMOUNT, history) != [price, tax]
                or "self-assessed by" not in history or (rows and day <= rows[-1].award_date)):
            raise ValueError(f"Unconfirmed TTC train door history for {ref}")
        prior += _dollars(price) + _dollars(tax)
        rows.append(AgencyAward(buyer, ref, supplier, price, award_date=day, lot=lot, source=SOURCE,
                                report_url=staff[0] + f"#page={passage[0]}"))

    extension = ttc_submissions._passage(conn, staff, item["extension"])
    day, name, price, tax, increase, previous, limit = item["option"]
    approved = date.fromisoformat(day)
    page, vote = item["adoption"]
    motion = ttc_submissions._passage(conn, staff, item["motion"])
    # The recommendation must belong to the text the Board adopted.
    ttc_submissions._passage(conn, decision, (page, f"{vote} It is recommended that the TTC Board: 1. {motion}"))
    # The decision prints one cent more prior authority than the three pairs
    # of components. Preserve each amount as printed. Amendment 3 adds time.
    if ("Amendment No. 3 was issued on June 26, 2017 to extend contract completion date" not in extension
            or f"{approved:%B} {approved.day}, {approved.year}, the Board approved the recommendations" not in vote
            or "exercise the contract specified option" not in motion or "OPTO on Line 1" not in motion
            or f"Contract No. {ref}, Train Door Monitoring Equipment with {name}" not in motion
            or f"in the amount of {price} plus {tax} in self-assessed taxes" not in motion
            or re.findall(ttc_minutes._AMOUNT, motion) != [price, tax, increase, previous, limit]
            or _dollars(previous) - prior != Decimal("0.01")
            or _dollars(price) + _dollars(tax) != _dollars(increase)
            or _dollars(previous) + _dollars(increase) != _dollars(limit)):
        raise ValueError(f"Unconfirmed TTC train door option for {ref}")
    rows.append(AgencyAward(buyer, ref, name, price, award_date=day, lot="Line 1 option", source=SOURCE,
                            report_url=decision[0], staff_report_url=staff[0]))
    return rows


def _check_order_overlap(conn, buyer, item, rows):
    """Compare report references, order numbers and supplier limits without merging names."""
    def document_path(value):
        # Conflict check only. Verification above still needs the precise URL and digest.
        return (value or "").strip().partition("?")[0].partition("#")[0].rstrip("/")

    doors = item["change"] == "train_doors"
    urls = {document_path(doc[0]) for doc in documents([item])}
    ref = item["reference"]
    for other, field, title, kind in conn.execute("""
        SELECT native_ref,title,'','heading' FROM agency_solicitation WHERE buyer_id=?
        UNION ALL SELECT native_ref,report_url,'','bid' FROM agency_bid WHERE buyer_id=?
        UNION ALL SELECT native_ref,portal_url,title,'listing' FROM portal_listing WHERE buyer_id=?
    """, (buyer,) * 3):
        text = re.sub("[^A-Z0-9]", "", f"{other} {field} {title}".upper())
        if kind == "heading" and other == ref:
            continue  # The exact row will be checked by missing_rows.
        if (any(document_path(value) in urls for value in (other, field)) or ref in text
                or doors and kind == "heading" and "TRAINDOORMONITORING" in text
                or not doors and "ONCALLMISCELLANEOUS" in text and ("TYSSE" in text or "SPADINA" in text)):
            raise ValueError(f"Possible duplicate TTC {kind} for {ref}")

    prices = {row.award_amount_numeric for row in rows}
    if doors:
        # A previous import may have included the separate TTC taxes.
        prices.update(float(_dollars(price) + _dollars(tax)) for _, price, tax, _ in item["history"])
        prices.update(map(parse_agency_amount, item["option"][4:]))
    else:
        prices.update(parse_agency_amount(ch[3]) for ch in item["amendments"])
    dates = {row.award_date for row in rows}
    for other, supplier, price, day, staff, decision in conn.execute("""
        SELECT native_ref,supplier_name_raw,award_amount_numeric,award_date,staff_report_url,report_url
        FROM agency_award WHERE buyer_id=? AND native_ref<>?
    """, (buyer, ref)):
        name = re.sub("[^a-z]", "", (supplier or "").lower())
        pattern = r"systems?integrated(?:lp)?" if doors else r"(?:black(?:and)?ma?cdonald|bm)(?:ltd|limited)?"
        same_name = re.fullmatch(pattern, name)
        separate = day and day not in dates and staff and decision and staff != decision
        if (ref in re.sub("[^A-Z0-9]", "", other.upper())
                or any(document_path(value) in urls for value in (other, staff, decision))
                or same_name and (price in prices and not separate or price is None and day in dates)):
            raise ValueError(f"Possible duplicate TTC approval for {ref}")


def import_history(conn, data_dir):
    """Check the complete chain before adding an approval or updating any call."""
    buyer, = conn.execute("SELECT id FROM buyer WHERE slug=?", (BUYER,)).fetchone() or (None,)
    if not buyer:
        raise ValueError("The TTC buyer is missing")
    review = reports()
    root = Path(data_dir) / "agencies/ttc_history"
    ttc_submissions._check_archive(conn, root, review)
    headings, awards, statuses = [], [], []
    where = "buyer_id=? AND native_ref=?"
    for item in review:
        if item["change"] in {"on_call", "train_doors"}:
            ref = item["reference"]
            key = (buyer, ref)
            row = AgencySolicitation(buyer, ref, item["title"], "awarded", source=SOURCE)
            build = _on_call_rows if item["change"] == "on_call" else _train_door_rows
            additions = build(conn, buyer, item)
            _check_order_overlap(conn, buyer, item, additions)
            headings.extend(missing_rows(conn, "agency_solicitation", [row], where, key))
            awards.extend(missing_rows(conn, "agency_award", additions, where, key))
            continue
        ref = _vote(conn, root, item)
        _check_overlap(conn, buyer, ref, item)
        key = (buyer, ref)
        status = "cancelled" if item["change"] == "cancellation" else "awarded"
        if item["change"] == "extension":
            if conn.execute("SELECT 1 FROM agency_bid WHERE buyer_id=? AND (native_ref=? OR report_url=?)",
                            (*key, item["staff"][0])).fetchone():
                raise ValueError(f"Unexpected TTC extension bid for {ref}")
            row = AgencySolicitation(buyer, ref, item["title"], status, source=SOURCE)
            headings.extend(missing_rows(conn, "agency_solicitation", [row], where, key))
        else:
            _schedule(conn, buyer, ref, item)
            held = conn.execute(
                "SELECT status FROM agency_solicitation WHERE buyer_id=? AND native_ref=?", key,
            ).fetchone()
            if held and held[0] is None:
                statuses.append((status, *key))
                status = None
            row = AgencySolicitation(buyer, ref, item["title"], status, item.get("posted_date"), source=SOURCE)
            if missing_rows(conn, "agency_solicitation", [row], where, key):
                raise ValueError(f"Missing TTC call for {ref}")
        if item["change"] == "cancellation":
            _rebid(conn, buyer, item)
            if conn.execute("SELECT 1 FROM agency_award WHERE buyer_id=? AND native_ref=?", key).fetchone():
                raise ValueError(f"Conflicting TTC award for cancelled call {ref}")
        else:
            award = AgencyAward(
                buyer, ref, item["supplier"], item["amount"], award_date=item["date"], source=SOURCE,
                lot=item["lot"], report_url=item["decision"][0],
                staff_report_url=item["staff"][0] if item["change"] == "increase" else None,
            )
            awards.extend(missing_rows(conn, "agency_award", [award], where, key))
    for row in [*headings, *awards]:
        db.upsert_row(conn, row, overwrite=False)
    conn.executemany("""
        UPDATE agency_solicitation SET status=?
        WHERE buyer_id=? AND native_ref=? AND source='ttc_board' AND status IS NULL
    """, statuses)
    return {"agency_solicitation": len(headings), "agency_award": len(awards), "updated_statuses": len(statuses)}

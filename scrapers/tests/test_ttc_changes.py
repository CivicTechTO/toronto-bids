"""An increase, an extension and a cancelled award have separate effects on the archive."""

import hashlib
from html import escape

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf, PortalListing
from toronto_bids.sources import ttc_changes as changes, ttc_confirmations
from toronto_bids.store import db


def _paper(conn, root, doc, pages):
    url, _, kind = doc
    body = b"%PDF-test " + url.encode()
    doc[1] = hashlib.sha256(body).hexdigest()
    (root / "documents" / (doc[1] + ".pdf")).write_bytes(body)
    text = "\f".join(pages.get(i, "") for i in range(1, max(pages) + 1))
    db.upsert_row(conn, BackgroundPdf(url, kind=kind, sha256=doc[1], text=text), overwrite=False)


def _existing(conn, buyer, call, ref, *, awarded=False):
    db.upsert_row(conn, AgencySolicitation(
        buyer, ref, call["title"], "awarded" if awarded else None, call.get("posted_date"), source="ttc_board",
    ), overwrite=False)
    for name, status, price, basis in call["offers"]:
        db.upsert_row(conn, AgencyBid(
            buyer, ref, name, price or None, source="ttc_board", report_url=ref, hst_basis=basis or None,
            status=status, result_stage="Board report",
        ), overwrite=False)


@pytest.fixture
def staged(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["toronto-transit-commission"]
    root = tmp_path / "agencies/ttc_history"
    (root / "documents").mkdir(parents=True)
    (root / "pages").mkdir()
    all_reports = changes.reports()
    assert len(list(changes.documents(all_reports))) == 14
    review = [r for r in all_reports if r["change"] not in {"on_call", "train_doors"}]
    more, extension, cancelled = review
    assert [case["change"] for case in review] == ["increase", "extension", "cancellation"]
    _existing(conn, buyer, more, more["staff"][0])
    _existing(conn, buyer, cancelled, cancelled["staff"][0])
    rebid = cancelled["rebid"]
    later, decision = cancelled["related"]
    _existing(conn, buyer, rebid, later[0], awarded=True)
    db.upsert_row(conn, AgencyAward(
        buyer, later[0], "Cummins Eastern Canada LP", "$5,150,472.43", award_date="2014-05-28",
        report_url=later[0], source="ttc_board",
    ), overwrite=False)
    _paper(conn, root, later, {1: cancelled["cancellation"][1]})
    _paper(conn, root, decision, {1: rebid["approval"][1]})
    for item, day, body in zip(review, ["April 18, 2007", "March 26, 2008", "November 18, 2013"], [
        "It is recommended that the Commission approve for inventory, additional funds in the amount of "
        "$139,000 for the purchase order with DaimlerChrysler Commercial Buses North America Limited "
        "for the supply of Mobile Climate Control parts resulting in a revised total upset limit of $150,000.",
        extension["authority"][1].split(extension["heading"] + " ")[1].removesuffix(" APPROVED"),
        "It is recommended that the Board authorize the award of a contract for the supply of 324 Cummins "
        "ISB 6.7L diesel engines to U.S. Engine Production MI, Inc. in the amount of $6,544,232.28 CDN "
        "including applicable taxes for a period of 26 months.",
    ], strict=True):
        pages = {1: body}
        if item is extension:
            pages = {1: item["record"][1], 8: item["authority"][1]}
        elif item is more:
            pages[2] = item["authority"][1]
        _paper(conn, root, item["staff"], pages)
        text = (f'<title>Board Meeting - {day}</title><a href="{escape(item["staff"][0])}">Report</a>'
                f'<p>{escape(item["heading"])}</p><p>{escape(body)}</p><p>Approved</p>')
        doc = item["decision"]
        doc[1] = hashlib.sha256(text.encode()).hexdigest()
        (root / "pages" / (doc[1] + ".html")).write_text(text, encoding="utf-8")
        item["review"] = ttc_confirmations.fingerprint(item, [item["heading"] + " " + body + " Approved"])
    monkeypatch.setattr(changes, "reports", lambda: review)
    return buyer, review


def test_increments_only_and_cancelled_call_preserves_bids_and_rebid(conn, staged, tmp_path):
    buyer, (more, extension, cancelled) = staged
    old = "2005 staff report"
    db.upsert_row(conn, AgencySolicitation(buyer, old, "Data entry", source="ttc_board"), overwrite=False)
    db.upsert_row(conn, AgencyBid(
        buyer, old, "Uptown Data Services Inc.", "$388,367.64", lot="B", source="ttc_board",
    ), overwrite=False)
    before = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    later = conn.execute("SELECT * FROM agency_award").fetchone()
    assert changes.import_history(conn, tmp_path) == {
        "agency_solicitation": 1, "agency_award": 2, "updated_statuses": 2,
    }
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == before
    assert conn.execute("SELECT * FROM agency_award WHERE id=?", (later["id"],)).fetchone() == later
    status = dict(conn.execute("SELECT native_ref,status FROM agency_solicitation"))
    assert status == {
        more["staff"][0]: "awarded", extension["staff"][0] + "#page=8": "awarded",
        cancelled["staff"][0]: "cancelled", later["native_ref"]: "awarded", old: None,
    }
    awards = conn.execute("""
        SELECT native_ref, supplier_name_raw, award_amount_numeric, award_date, lot, report_url, staff_report_url
        FROM agency_award WHERE id<>? ORDER BY award_date
    """, (later["id"],))
    assert list(map(tuple, awards)) == [
        (more["staff"][0], "DaimlerChrysler Commercial Buses North America Limited", 139000, "2007-04-18",
         "Increase for 11 additional Mobile Climate Control part types", more["decision"][0], more["staff"][0]),
        (extension["staff"][0] + "#page=8", "Uptown Data Services", 332550, "2008-03-26",
         "Increase for a two-year extension to March 31, 2010", extension["decision"][0], None),
    ]
    count = conn.total_changes
    assert not any(changes.import_history(conn, tmp_path).values())
    assert count == conn.total_changes


def test_restore_only_missing_authority(conn, staged, tmp_path):
    _, (more, extension, _) = staged
    changes.import_history(conn, tmp_path)
    conn.execute("DELETE FROM agency_award WHERE native_ref=?", (more["staff"][0],))
    conn.execute("DELETE FROM agency_solicitation WHERE native_ref=?", (extension["staff"][0] + "#page=8",))
    assert changes.import_history(conn, tmp_path) == {
        "agency_solicitation": 1, "agency_award": 1, "updated_statuses": 0,
    }


@pytest.mark.parametrize("case", [
    "missing minutes", "changed PDF", "vote", "pending rebid", "new amount", "new bidder",
    "missing bidder", "wrong approval", "withdrawn approval", "earlier ceiling", "cancelled tender award",
    "rebid amount", "rebid supplier", "conflicting status", "new bid", "scope", "duplicate amendment",
    "revised extension", "cancelled disclosure", "live award elsewhere", "old lot", "suffix",
    "other vote", "changed bearings", "unavailable report", "unrecognized change",
])
def test_conflicts_abort_before_any_change(conn, staged, tmp_path, case):
    buyer, (more, extension, cancelled) = staged
    folder = tmp_path / "agencies/ttc_history"
    rebid, approval = cancelled["related"]
    if case == "missing minutes":
        (folder / "pages" / (extension["decision"][1] + ".html")).unlink()
    elif case == "unavailable report":
        conn.execute("DELETE FROM background_pdf WHERE url=?", (more["staff"][0],))
    elif case == "unrecognized change":
        extension["amount"] = extension["limit"]
    elif case == "changed PDF":
        (folder / "documents" / (approval[1] + ".pdf")).write_bytes(b"%PDF-other")
    elif case == "vote":
        path = folder / "pages" / (more["decision"][1] + ".html")
        path.write_text(path.read_text().replace("<p>Approved", "<p>Deferred"))
    elif case == "pending rebid":
        conn.execute("UPDATE background_pdf SET http_status=429 WHERE url=?", (rebid[0],))
    elif case == "new amount":
        conn.execute("UPDATE agency_bid SET bid_price_numeric=139000 WHERE native_ref=?", (more["staff"][0],))
    elif case == "new bidder":
        conn.execute("UPDATE agency_bid SET bidder_name_raw='Another' WHERE bidder_name_raw='Baker Transit Parts'")
    elif case == "missing bidder":
        conn.execute("DELETE FROM agency_bid WHERE native_ref=?", (cancelled["staff"][0],))
    elif case in ("wrong approval", "withdrawn approval", "earlier ceiling", "cancelled disclosure"):
        doc = {"wrong approval": extension["staff"], "withdrawn approval": approval,
               "earlier ceiling": more["staff"], "cancelled disclosure": rebid}[case]
        conn.execute("UPDATE background_pdf SET text='withdrawn' WHERE url=?", (doc[0],))
    elif case in ("cancelled tender award", "live award elsewhere"):
        ref = cancelled["staff"][0] if case == "cancelled tender award" else "different"
        db.upsert_row(conn, AgencyAward(
            buyer, ref, cancelled["supplier"], cancelled["amount"], source="ttc_board",
        ), overwrite=False)
    elif case == "rebid amount":
        conn.execute("UPDATE agency_award SET award_amount_numeric=6544232.28")
    elif case == "rebid supplier":
        conn.execute("UPDATE agency_award SET supplier_name_raw='U.S. Engine Production MI, Inc.'")
    elif case == "conflicting status":
        conn.execute("UPDATE agency_solicitation SET status='awarded' WHERE native_ref=?", (cancelled["staff"][0],))
    elif case == "new bid":
        db.upsert_row(conn, AgencyBid(
            buyer, extension["staff"][0] + "#page=8", "Uptown Data Services", source="ttc_board",
        ), overwrite=False)
    elif case in ("other vote", "changed bearings"):
        ref = more["staff"][0].split("Supply_Of_Mobile")[0] + "Supply_Of_Bearings_A.pdf"
        if case == "changed bearings":
            ref = more["separate"][0]
        db.upsert_row(conn, AgencyAward(
            buyer, ref, more["supplier"], "$293,000" if case == "other vote" else "$284,000",
            award_date=more["date"], report_url=more["decision"][0], staff_report_url=ref, source="ttc_board",
        ), overwrite=False)
    elif case == "scope":
        conn.execute("UPDATE agency_solicitation SET title='Other scope' WHERE native_ref=?", (more["staff"][0],))
    else:
        item = more if case == "duplicate amendment" else extension
        db.upsert_row(conn, AgencyAward(
            buyer, "ambiguous", "Uptown Data Services Inc." if case == "suffix" else item["supplier"],
            item["limit"] if case == "revised extension" else item["amount"], source="ttc_board",
        ), overwrite=False)
    count = conn.total_changes
    with pytest.raises((ValueError, FileNotFoundError)):
        changes.import_history(conn, tmp_path)
    assert count == conn.total_changes


def test_distinct_vote_same_day_and_supplier(conn, staged, tmp_path):
    buyer, (more, _, _) = staged
    ref = more["separate"][0]
    db.upsert_row(conn, AgencyAward(
        buyer, ref, more["supplier"], "$293,000", award_date=more["date"], report_url=more["decision"][0],
        staff_report_url=ref, source="ttc_board",
    ), overwrite=False)
    assert changes.import_history(conn, tmp_path)["agency_award"] == 2
    assert dict(conn.execute(
        "SELECT native_ref,award_amount FROM agency_award WHERE supplier_name_raw=?", (more["supplier"],),
    )) == {ref: "$293,000", more["staff"][0]: "$139,000"}


@pytest.fixture
def on_call(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["toronto-transit-commission"]
    item, = [r for r in changes.reports() if r["change"] == "on_call"]
    assert ttc_confirmations.fingerprint(item, []) == item["review"]
    root = tmp_path / "agencies/ttc_history"
    (root / "documents").mkdir(parents=True)
    documents = [item["staff"], item["decision"], *item["related"]]
    for i in range(2):
        _paper(conn, root, documents[2 * i], dict([item["authority"][i], item["tables"][i]]))
        _paper(conn, root, documents[2 * i + 1], dict([item["votes"][i]]))
    item["review"] = ttc_confirmations.fingerprint(item, [])
    monkeypatch.setattr(changes, "reports", lambda: [item])
    return buyer, item


def test_on_call_approval_and_increases_are_separate_from_the_competition(conn, tmp_path, on_call):
    buyer, item = on_call
    db.upsert_row(conn, AgencyBid(
        buyer, "A35-17", "Black and McDonald Limited", "$17,212,024.68", source="ttc_board",
        lot="Lump sum work only",
    ), overwrite=False)
    db.upsert_row(conn, AgencyAward(
        buyer, "C1-51", "Black and McDonald Limited", "$35,685,400.00", source="ttc_board",
        award_date="2018-03-20", report_url="Wilson Bus Garage decision", staff_report_url="Wilson Bus Garage report",
    ), overwrite=False)
    bids = list(conn.execute("SELECT * FROM agency_bid"))
    other, = conn.execute("SELECT * FROM agency_award")
    assert changes.import_history(conn, tmp_path) == {
        "agency_solicitation": 1, "agency_award": 3, "updated_statuses": 0,
    }
    assert tuple(conn.execute("""
        SELECT native_ref,status,posted_date,closing_date FROM agency_solicitation
    """).fetchone()) == ("C13SB17600", "awarded", None, None)
    assert list(conn.execute("SELECT * FROM agency_bid")) == bids
    assert conn.execute("SELECT * FROM agency_award WHERE native_ref='C1-51'").fetchone() == other
    assert list(map(tuple, conn.execute("""
        SELECT award_date,award_amount_numeric,lot,report_url,staff_report_url FROM agency_award
        WHERE native_ref='C13SB17600' AND supplier_name_raw='Black and McDonald Limited' ORDER BY award_date
    """))) == [
        ("2017-01-04", 2000000, "Original contract", item["staff"][0], None),
        ("2017-10-16", 10000000, "Increase and extension to June 2018", item["decision"][0], item["staff"][0]),
        ("2018-03-20", 8300000, "Increase and extension to July 2018", item["related"][1][0], item["related"][0][0]),
    ]
    ids = list(conn.execute("SELECT id FROM agency_award WHERE award_date='2017-01-04'"))
    conn.execute("DELETE FROM agency_award WHERE award_date='2017-10-16'")
    assert changes.import_history(conn, tmp_path)["agency_award"] == 1
    assert ids == list(conn.execute("SELECT id FROM agency_award WHERE award_date='2017-01-04'"))
    count = conn.total_changes
    assert not any(changes.import_history(conn, tmp_path).values())
    assert conn.total_changes == count


@pytest.mark.parametrize("case", [
    "missing", "altered", "pending", "authority", "second authority", "first vote", "second vote",
    "initial", "term", "amount", "rolled", "interim", "table", "supplier", "day",
    "proponent", "alias", "portal", "existing receipt", "Black & McDonald Limited",
    "Black & Macdonald", "B&M", "Black and Mc Donald Ltd.", "publication date",
])
def test_on_call_requires_each_authority_and_no_duplicate(conn, tmp_path, on_call, case):
    buyer, item = on_call
    staff, decision = item["staff"], item["decision"]
    later, approval = item["related"]
    if case == "missing":
        conn.execute("DELETE FROM background_pdf WHERE url=?", (decision[0],))
    elif case == "altered":
        (tmp_path / "agencies/ttc_history/documents" / (approval[1] + ".pdf")).write_bytes(b"changed")
    elif case == "pending":
        conn.execute("UPDATE background_pdf SET http_status=429 WHERE url=?", (later[0],))
    elif case in {"authority", "second authority"}:
        url = staff[0] if case == "authority" else later[0]
        conn.execute("UPDATE background_pdf SET text=replace(text,'sought and received','sought') WHERE url=?", (url,))
    elif case in {"first vote", "second vote"}:
        url = decision[0] if case == "first vote" else approval[0]
        conn.execute("UPDATE background_pdf SET text='Deferred' WHERE url=?", (url,))
    elif case == "initial":
        item["date"] = "2016-12-20"
    elif case == "day":
        item["amendments"][0][0] = "2018-03-20"
    elif case == "term":
        item["amendments"][1][4] = "August 2018"
    elif case == "amount":
        item["amount"] = "$5,000,000.00"
    elif case == "rolled":
        item["amendments"][0][2] = "$15,000,000.00"
    elif case == "interim":
        item["amendments"][1][2] = "$19,500,000.00"
    elif case == "table":
        conn.execute("UPDATE background_pdf SET text=replace(text,'$2,000,000.00','$3,000,000.00') WHERE url=?",
                     (later[0],))
    elif case == "supplier":
        item["supplier"] = "Grascan Construction Ltd."
    elif case == "proponent":
        db.upsert_row(conn, AgencyBid(
            buyer, item["reference"], item["supplier"], "$20,596,526.14", source="ttc_board",
        ), overwrite=False)
    elif case == "alias":
        db.upsert_row(conn, AgencySolicitation(
            buyer, "Contract C13SB-17600", "On-call work", source="merx",
        ), overwrite=False)
    elif case == "portal":
        conn.execute("INSERT INTO portal_listing (buyer_id,portal_url,native_ref) VALUES (?, 'other', 'C13SB17600')",
                     (buyer,))
    elif case == "existing receipt":
        db.upsert_row(conn, AgencyAward(
            buyer, "other", "recipient", report_url=approval[0], source="ttc_board",
        ), overwrite=False)
    elif case == "publication date":
        db.upsert_row(conn, AgencyAward(
            buyer, "prior", "Black & McDonald Limited", "$2,000,000", source="ttc_board", award_date="2017-10-17",
        ), overwrite=False)
    else:
        db.upsert_row(conn, AgencyAward(
            buyer, "other", case, "$2,000,000", source="ttc_board",
        ), overwrite=False)
    item["review"] = ttc_confirmations.fingerprint(item, [])
    count = conn.total_changes
    with pytest.raises((FileNotFoundError, ValueError)):
        changes.import_history(conn, tmp_path)
    assert conn.total_changes == count


def test_other_dated_approval_at_the_same_amount_remains_separate(conn, tmp_path, on_call):
    buyer, _ = on_call
    db.upsert_row(conn, AgencyAward(
        buyer, "unrelated", "Black & McDonald Limited", "$2,000,000", source="ttc_board",
        award_date="2005-02-01", staff_report_url="other report", report_url="other decision",
    ), overwrite=False)
    assert changes.import_history(conn, tmp_path)["agency_award"] == 3
    assert conn.execute("SELECT count(*) FROM agency_award WHERE award_amount_numeric=2000000").fetchone()[0] == 2


@pytest.fixture
def doors(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["toronto-transit-commission"]
    item, = [r for r in changes.reports() if r["change"] == "train_doors"]
    assert ttc_confirmations.fingerprint(item, []) == item["review"]
    root = tmp_path / "agencies/ttc_history"
    (root / "documents").mkdir(parents=True)
    staff, vote = item["staff"], item["decision"]
    issued = item["approvals"]
    _paper(conn, root, staff, {1: item["motion"][1], 2: issued[0][1] + " " + issued[1][1],
                               3: issued[2][1] + " " + item["extension"][1]})
    bridge = " It is recommended that the TTC Board: 1. "
    _paper(conn, root, vote, {1: item["adoption"][1] + bridge + item["motion"][1]})
    item["review"] = ttc_confirmations.fingerprint(item, [])
    monkeypatch.setattr(changes, "reports", lambda: [item])
    return buyer, item


def test_train_doors_preserve_supplier_amounts_and_keep_the_inconclusive_listing_separate(conn, tmp_path, doors):
    buyer, item = doors
    ref = "C31PA15794"
    notice = "https://www.merx.com/public/supplier/interception/view-notice/879704787"
    db.upsert_row(conn, PortalListing(buyer, notice, title="P31PA14890 - TRAIN DOOR MONITORING EQUIPMENT",
                                     source="merx", closing_date="2015-02-27"), overwrite=False)
    previous = list(conn.execute("SELECT * FROM portal_listing"))
    assert changes.import_history(conn, tmp_path) == {
        "agency_solicitation": 1, "agency_award": 4, "updated_statuses": 0,
    }
    call, = conn.execute("SELECT * FROM agency_solicitation")
    assert call["native_ref"] == ref and call["status"] == "awarded" and call["portal_url"] is None
    assert list(conn.execute("SELECT * FROM portal_listing")) == previous
    assert not conn.execute("SELECT 1 FROM agency_bid").fetchone()
    rows = list(conn.execute("SELECT * FROM agency_award WHERE native_ref=? ORDER BY award_date", (ref,)))
    assert [(r["award_date"], r["award_amount_numeric"]) for r in rows] == [
        ("2015-07-15", 1429489.32), ("2016-10-14", 203347.68), ("2017-01-17", 439846.40), ("2017-10-16", 3882334.39),
    ]
    assert [r["supplier_name_raw"] for r in rows] == ["Systems Integrated L.P."] * 3 + ["System Integrated, L.P."]
    assert all(r["report_url"].startswith(item["staff"][0] + "#page=") for r in rows[:3])
    assert rows[-1]["staff_report_url"] == item["staff"][0] and rows[-1]["report_url"] == item["decision"][0]
    assert not any(changes.import_history(conn, tmp_path).values())


@pytest.mark.parametrize("case", [
    "includes_tax", "option_tax", "prior_cent", "later_date", "wrong_buyer", "swap_supplier",
    "swapped_rows", "time_only", "motion_only", "withdrawn", "renumbered", "old_award", "bid", "shifted_report",
])
def test_train_doors_require_decision_prices_and_internal_taxes_to_reconcile(conn, tmp_path, doors, case):
    buyer, item = doors
    ref, option = item["reference"], item["option"]
    if case == "includes_tax":
        item["history"][0][1] = "$1,570,224.72"
    elif case == "option_tax":
        option[2] = option[4]
    elif case == "prior_cent":
        option[5] = "$2,283,176.58"
    elif case == "later_date":
        item["history"][1][0] = "2016-10-15"
    elif case == "wrong_buyer":
        item["reference"] = "P31PA14890"
    elif case == "swap_supplier":
        option[1] = item["supplier"]
    elif case == "swapped_rows":
        item["approvals"][1], item["approvals"][2] = item["approvals"][2], item["approvals"][1]
    elif case in {"time_only", "motion_only"}:
        doc = item["staff" if case == "time_only" else "decision"][0]
        phrase = item["extension" if case == "time_only" else "adoption"][1]
        conn.execute("UPDATE background_pdf SET text=replace(text,?, 'Deferred') WHERE url=?", (phrase, doc))
    elif case == "withdrawn":
        conn.execute("UPDATE background_pdf SET text=replace(text,'1. Authorize','1. Withdrawn. Authorize') WHERE url=?",
                     (item["decision"][0],))
    elif case == "renumbered":
        db.upsert_row(conn, AgencySolicitation(buyer, "C31-PA-15794", "Other", source="other"), overwrite=False)
    elif case == "old_award":
        db.upsert_row(conn, AgencyAward(buyer, "Other", "Systems Integrated LP", "$4,183,407.71", source="other"),
                      overwrite=False)
    elif case == "bid":
        db.upsert_row(conn, AgencyBid(buyer, ref, "Systems Integrated", "$1,429,489.32", source="other"),
                      overwrite=False)
    else:
        db.upsert_row(conn, AgencyAward(buyer, "Other", "Unknown", report_url=item["staff"][0] + "#page=3",
                                        source="other"), overwrite=False)
    item["review"] = ttc_confirmations.fingerprint(item, [])
    before = conn.total_changes
    with pytest.raises(ValueError):
        changes.import_history(conn, tmp_path)
    assert conn.total_changes == before


@pytest.mark.parametrize("day, total", [
    ("2015-07-15", "$1,570,224.72"), ("2016-10-14", "$218,840.83"), ("2017-01-17", "$494,111.03"),
])
def test_train_doors_detect_previous_approvals_including_ttc_tax(conn, tmp_path, doors, day, total):
    buyer, item = doors
    db.upsert_row(conn, AgencyAward(buyer, "other", item["supplier"], total, award_date=day, source="other"),
                  overwrite=False)
    with pytest.raises(ValueError, match="duplicate"):
        changes.import_history(conn, tmp_path)
    assert not conn.execute("SELECT 1 FROM agency_solicitation").fetchone()


@pytest.mark.parametrize("kind", ["award", "bid", "ref"])
def test_train_doors_alternate_links_to_the_same_ttc_report_stop_import(conn, tmp_path, doors, kind):
    buyer, item = doors
    path = item["staff"][0].partition("?")[0]
    if kind == "award":
        row = AgencyAward(buyer, "Other", "Unknown", "$1,429,489.32", report_url=path + "#page=2", source="other")
    elif kind == "bid":
        row = AgencyBid(buyer, "Other", "Unknown", report_url=path + "/?view=single", source="other")
    else:
        row = AgencySolicitation(buyer, " " + path + "/  ", "Different title", source="other")
    db.upsert_row(conn, row, overwrite=False)
    with pytest.raises(ValueError, match="duplicate"):
        changes.import_history(conn, tmp_path)
    assert not conn.execute("SELECT 1 FROM agency_award WHERE native_ref='C31PA15794'").fetchone()


def test_train_doors_check_intercepted_titles_for_the_exact_order_number(conn, tmp_path, doors):
    buyer, item = doors
    db.upsert_row(conn, PortalListing(buyer, "https://www.merx.com/public/supplier/interception/view-notice/1",
                                     title="C31PA15794 - TRAIN DOOR MONITORING EQUIPMENT", source="merx"),
                  overwrite=False)
    with pytest.raises(ValueError, match="duplicate"):
        changes.import_history(conn, tmp_path)
    assert not conn.execute("SELECT 1 FROM agency_solicitation").fetchone()

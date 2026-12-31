"""TTC direct purchases retain actual offers, approved supplier limits and dated decisions."""

from datetime import date
import hashlib
from html import escape

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf
from toronto_bids.sources import ttc_confirmations, ttc_direct as direct
from toronto_bids.store import db


def _stage_minutes(folder, review):
    for day in {item["date"] for item in review if "meeting" in item}:
        items = [item for item in review if item["date"] == day]
        meeting = date.fromisoformat(day)
        text = f"<html><head><title>Board Meeting - {meeting:%B} {meeting.day}, {meeting.year}</title></head><body>"
        for item in items:
            for link in (item["staff"], item["decision"]):
                text += f'<a href="{escape(link[0])}">link</a>'
            vote = item["approval"][1]
            motion = vote[vote.index("1. "):].rstrip(".”") + "."
            if item["meeting"][1] == 2:
                text += f"<p>{escape(motion)}</p><p>Approved</p>"
            else:
                text += f"<p>{item['meeting'][0]} {escape(motion)} Approved</p>"
        body = (text + "</body></html>").encode()
        digest = hashlib.sha256(body).hexdigest()
        folder.mkdir(exist_ok=True)
        (folder / (digest + ".html")).write_bytes(body)
        for item in items:
            item["related"][0][1] = digest
            item["review"] = ttc_confirmations.fingerprint(item, [])


def _inline_contract(folder, item, link=None):
    day = date.fromisoformat(item["date"])
    text = f"<html><head><title>Board Meeting - {day:%B} {day.day}, {day.year}</title></head><body>"
    text += f'<a href="{escape(link or item["staff"][0])}">Staff</a>'
    heading, count = item["motion"]
    words = item["approval"].removeprefix(heading).strip().split(" ", count - 2)
    text += "".join(f"<p>{escape(line)}</p>" for line in (heading, *words))
    body = (text + "</body></html>").encode()
    digest = hashlib.sha256(body).hexdigest()
    folder.mkdir(exist_ok=True)
    (folder / (digest + ".html")).write_bytes(body)
    item["decision"][1] = digest


def _bell_votes(folder, item):
    voice, data, both, amendment, decision, _ = item["related"]
    history = item["bell"]
    limits = history["limits"]
    groups = [
        (voice, limits[0][0], history["votes"][0]),
        (data, limits[1][0], history["votes"][1]),
        (both, limits[2][0], [*history["votes"][2], *history["votes"][3]]),
        (decision, history["date"], history["motion"]),
    ]
    for doc, day, lines in groups:
        meeting = date.fromisoformat(day)
        text = f"<html><head><title>Board Meeting - {meeting:%B} {meeting.day}, {meeting.year}</title></head><body>"
        if doc is decision:
            text += f'<a href="{escape(amendment[0])}">Staff</a>'
        text += "".join(f"<p>{escape(line)}</p>" for line in lines)
        body = (text + "</body></html>").encode()
        doc[1] = hashlib.sha256(body).hexdigest()
        (folder / (doc[1] + ".html")).write_bytes(body)


@pytest.fixture
def staged(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["toronto-transit-commission"]
    review = direct.reports()
    assert len(review) == 30 and len(list(direct.documents(review))) == 72
    folder = tmp_path / "agencies/ttc_history/documents"
    folder.mkdir(parents=True)
    for item in review:
        assert ttc_confirmations.fingerprint(item, []) == item["review"]
        sources = [(item["staff"], item["support"])]
        if item["decision"][2] == "inline":
            _inline_contract(folder.parent / "pages", item)
            if "bell" in item:
                _bell_votes(folder.parent / "pages", item)
                proof = item["bell"]
                sources = [
                    (item["staff"], [*item["support"], proof["earlier"]]),
                    (item["related"][3], [proof[key] for key in ("extension", "original", "bridge", "table")]),
                ]
            if "corroboration" in item:
                sources.append((item["related"][0], item["corroboration"]))
        else:
            sources.append((item["decision"], [item["approval"]]))
        if "wheel_trans" in item:
            sources.extend(zip(item["related"], ([item["statement"]], [item["minutes"]]), strict=True))
        if "deferred" in item:
            for doc, quote in zip(item["related"], item["deferred"], strict=True):
                sources.append((doc, [quote]))
        for doc, extracts in sources:
            url, _, kind = doc
            body = b"%PDF-test " + url.encode()
            doc[1] = hashlib.sha256(body).hexdigest()
            (folder / (doc[1] + ".pdf")).write_bytes(body)
            pages = [""] * max(n for n, _ in extracts)
            for n, passage in extracts:
                pages[n - 1] += " " + passage
            db.upsert_row(conn, BackgroundPdf(
                url, sha256=doc[1], kind=kind, text="\f".join(pages),
            ), overwrite=False)
        item["review"] = ttc_confirmations.fingerprint(item, [])
    bell, = [item for item in review if "bell" in item]
    later = bell["related"][-1]
    later[1], text = conn.execute("SELECT sha256,text FROM background_pdf WHERE url=?", (later[0],)).fetchone()
    pages = text.split("\f")
    pages[1] += " " + bell["bell"]["history"][1]
    conn.execute("UPDATE background_pdf SET text=? WHERE url=?", ("\f".join(pages), later[0]))
    bell["review"] = ttc_confirmations.fingerprint(bell, [])
    _stage_minutes(folder.parent / "pages", review)
    monkeypatch.setattr(direct, "reports", lambda: review)
    return buyer, {item["date"]: item for item in review}


def test_direct_awards_exclude_options_and_do_not_generate_bids(conn, tmp_path, staged, monkeypatch):
    review = direct.reports()
    first = [item for item in review if item["date"] >= "2020"]
    monkeypatch.setattr(direct, "reports", lambda: first)
    assert direct.import_history(conn, tmp_path) == {
        "agency_solicitation": 8, "agency_bid": 4, "agency_award": 9,
    }
    assert conn.execute("""
        SELECT count(*) FROM agency_solicitation WHERE status='awarded' AND source='ttc_board'
          AND posted_date IS NULL AND closing_date IS NULL AND portal_url IS NULL
    """).fetchone()[0] == 8
    awarded = conn.execute("""
        SELECT award_date,supplier_name_raw,award_amount_numeric FROM agency_award
        WHERE native_ref=staff_report_url AND staff_report_url<>report_url ORDER BY award_date,supplier_name_raw
    """)
    assert list(map(tuple, awarded)) == [
        ("2020-12-15", "Prevost, a Division of Volvo Group Canada Inc.", 15150000),
        ("2021-04-14", "Softchoice LP", 9519000),
        ("2023-09-26", "Prevost, a Division of Volvo Group Canada Inc.", 8200000),
        ("2023-11-22", "CDW Canada Corp.", 5660000),
        ("2023-11-22", "Microsoft Canada", 15959000),
        ("2024-01-25", "CompuCom Canada Company", 7650000),
        ("2024-05-16", "March Networks Corporation", 11412000),
        ("2024-07-17", "Bell Canada", 18159000),
        ("2024-12-03", "SAP Canada Inc.", 20498000),
    ]
    assert dict(conn.execute("SELECT supplier_name_raw,lot FROM agency_award WHERE lot IS NOT NULL")) == {
        "CDW Canada Corp.": "Select Plus Agreement – software",
        "Microsoft Canada": "Enterprise Subscription Agreement – cloud subscriptions",
    }
    received = conn.execute("""
        SELECT a.award_date,b.status,b.bid_price FROM agency_bid b JOIN agency_award a USING (buyer_id,native_ref)
        WHERE b.bidder_name_raw=a.supplier_name_raw AND b.native_ref=b.report_url ORDER BY award_date
    """)
    assert list(map(tuple, received)) == [
        ("2020-12-15", "not_stated", None), ("2023-09-26", "compliant", None),
        ("2024-01-25", "compliant", None), ("2024-05-16", "not_stated", None),
    ]
    build_supplier_dimension(conn)
    ids = list(conn.execute("SELECT id,supplier_name_raw,supplier_id FROM agency_award ORDER BY id"))
    monkeypatch.setattr(direct, "reports", lambda: review)
    assert direct.import_history(conn, tmp_path) == {
        "agency_solicitation": 26, "agency_bid": 28, "agency_award": 52,
    }
    assert ids == list(conn.execute("SELECT id,supplier_name_raw,supplier_id FROM agency_award ORDER BY id LIMIT 9"))
    build_supplier_dimension(conn)
    count = conn.total_changes
    assert not any(direct.import_history(conn, tmp_path).values())
    assert count == conn.total_changes


def test_direct_preserves_previous_terms_and_replaces_only_missing_facts(conn, tmp_path, staged):
    buyer, _ = staged
    db.upsert_row(conn, AgencyAward(
        buyer, "prior agreement", "Bell Canada", "$98,000", award_date="2010-01-12", source="ttc_board",
    ), overwrite=False)
    direct.import_history(conn, tmp_path)
    ids = list(conn.execute("SELECT id,supplier_name_raw FROM agency_award ORDER BY id"))
    conn.execute("DELETE FROM agency_bid WHERE bidder_name_raw='CompuCom Canada Company'")
    assert direct.import_history(conn, tmp_path) == {
        "agency_solicitation": 0, "agency_bid": 1, "agency_award": 0,
    }
    assert ids == list(conn.execute("SELECT id,supplier_name_raw FROM agency_award ORDER BY id"))


@pytest.mark.parametrize("case", [
    "missing", "retitled", "pending", "altered", "expired", "support", "no vote", "wrong date", "option",
    "another award", "earlier quote", "extra bid", "issuer", "lost supplier", "alternative", "duplicate",
    "other document", "second source", "reference",
])
def test_direct_requires_distinct_reports_and_completed_votes(conn, tmp_path, staged, case):
    buyer, items = staged
    item = items["2024-07-17"]
    staff, decision = item["staff"], item["decision"]
    path = tmp_path / "agencies/ttc_history/documents" / (staff[1] + ".pdf")
    if case == "missing":
        path.unlink()
    elif case == "altered":
        path.write_bytes(b"%PDF-different")
    elif case == "retitled":
        conn.execute("UPDATE background_pdf SET kind='ttc_archive_report' WHERE url=?", (staff[0],))
    elif case == "pending":
        conn.execute("UPDATE background_pdf SET http_status=429 WHERE url=?", (decision[0],))
    elif case == "expired":
        conn.execute("DELETE FROM background_pdf WHERE url=?", (staff[0],))
    elif case == "support":
        conn.execute("UPDATE background_pdf SET text=NULL WHERE url=?", (items["2024-01-25"]["staff"][0],))
    elif case == "no vote":
        item["approval"][1] = item["approval"][1].replace("adopted", "deferred")
        conn.execute("UPDATE background_pdf SET text=? WHERE url=?", (item["approval"][1], decision[0]))
        item["review"] = ttc_confirmations.fingerprint(item, [])
    elif case == "wrong date":
        item["date"] = "2024-07-18"
        item["review"] = ttc_confirmations.fingerprint(item, [])
    elif case == "reference":
        item["reference"] = "prior agreement"
    elif case == "option":
        item["awards"][0][1] = "$25,531,000"
    elif case == "issuer":
        items["2023-11-22"]["awards"][1][0] = "Microsoft Canada"
    elif case == "lost supplier":
        items["2023-11-22"]["awards"].pop()
    elif case == "alternative":
        item["bids"].append(["Bell Canada", "compliant", "$18,159,000"])
    elif case == "earlier quote":
        db.upsert_row(conn, AgencyBid(
            buyer, "old call", "Bell Canada", report_url=staff[0], source="ttc_board",
        ), overwrite=False)
    elif case == "extra bid":
        db.upsert_row(conn, AgencyBid(buyer, staff[0], "Bell Canada", source="ttc_board"), overwrite=False)
    elif case == "second source":
        db.upsert_row(conn, AgencySolicitation(buyer, staff[0], item["title"], source="merx"), overwrite=False)
    else:
        ref = staff[0] if case == "another award" else "other agreement"
        db.upsert_row(conn, AgencyAward(
            buyer, ref, "BELL CANADA", "$18,159,000" if case == "duplicate" else None,
            report_url=decision[0] if case == "other document" else None, source="merx",
        ), overwrite=False)
    count = conn.total_changes
    with pytest.raises((FileNotFoundError, ValueError)):
        direct.import_history(conn, tmp_path)
    assert conn.total_changes == count


def test_multicurrency_orders_and_revised_quotes_keep_original_scope(conn, tmp_path, staged, monkeypatch):
    review = [item for item in direct.reports() if item["date"] >= "2015" and not "2016-11" <= item["date"] <= "2018-05-08"]
    monkeypatch.setattr(direct, "reports", lambda: review)
    assert direct.import_history(conn, tmp_path) == {
        "agency_solicitation": 15, "agency_bid": 16, "agency_award": 17,
    }
    assert tuple(conn.execute("""
        SELECT count(award_amount_numeric), sum(award_amount_numeric), count(award_date) FROM agency_award
    """).fetchone()) == (12, 185832000, 16)
    rows = conn.execute("""
        SELECT award_date,supplier_name_raw,award_amount,lot FROM agency_award
        WHERE award_amount_numeric IS NULL ORDER BY award_date
    """)
    assert list(map(tuple, rows)) == [
        (None, "Luminator Holding, L.P.", "$331,343.75 USD ($431,641.50 CAD)",
         "CEO authorization for 125 Orion VII kits"),
        ("2015-11-23", "Luminator Holding, L.P.", "$4,271,934.75 USD ($5,565,049.40 CAD)",
         "Balance of the kit order"),
        ("2016-01-21", "Bombardier Transportation (Holdings) USA, Inc.",
         "$6,825,000 USD (approximately $8,891,000 CAD)", None),
        ("2016-02-25", "Irwin Transportation Products", "$5,154,000 USD (approximately $6,910,000 CAD)", None),
        ("2016-07-11", "BAE Systems Control Inc.", "$32,810,500 USD (approximately $43,178,600 CDN)", None),
    ]
    assert tuple(conn.execute("""
        SELECT count(*),count(bid_price),count(bid_price_numeric),count(price_header),count(hst_basis)
        FROM agency_bid WHERE status <> 'no_bid'
    """).fetchone()) == (15, 9, 5, 9, 0)
    assert [tuple(row) for row in conn.execute("""
        SELECT lot,status,bid_price FROM agency_bid WHERE bidder_name_raw='BAE Systems Control Inc.' ORDER BY lot
    """)] == [
        ("Original request of November 11, 2014", "no_bid", None),
        ("Revised quantities requested May 2, 2016", "not_stated", None),
    ]
    assert [tuple(row) for row in conn.execute("""
        SELECT bidder_name_raw,lot,bid_price,bid_price_numeric,status FROM agency_bid
        WHERE bid_price IS NOT NULL ORDER BY bidder_name_raw,lot
    """)] == [
        ("Bombardier Transportation (Holdings) USA, Inc.", "Initial bid", "$6,080,096.90 USD", None, "compliant"),
        ("Bombardier Transportation (Holdings) USA, Inc.", "Negotiated bid", "$5,686,929.53 USD", None, "compliant"),
        ("Irwin Transportation Products", "Initial bid", "$4,373,013.33 USD", None, "compliant"),
        ("Irwin Transportation Products", "Negotiated bid", "$4,295,139.55 USD", None, "compliant"),
        ("New Flyer Industries Canada ULC", "Initial bid", "$8,326,281.65", 8326281.65, "compliant"),
        ("New Flyer Industries Canada ULC", "Initial bid for 815 parts", "$25,613,046.30", 25613046.30, "not_stated"),
        ("New Flyer Industries Canada ULC", "Negotiated bid", "$8,307,182.89", 8307182.89, "compliant"),
        ("Wajax Power Systems", "Initial bid", "$30,668,566.30", 30668566.30, "compliant"),
        ("Wajax Power Systems", "Negotiated bid", "$28,606,696.94", 28606696.94, "compliant"),
    ]


def test_different_order_with_same_limit_is_retained(conn, tmp_path, staged):
    buyer, _ = staged
    db.upsert_row(conn, AgencyAward(
        buyer, "prior parts order", "New Flyer Industries Canada ULC", "$9,969,000",
        award_date="2011-12-15", report_url="earlier decision", staff_report_url="earlier report", source="ttc_board",
    ), overwrite=False)
    assert direct.import_history(conn, tmp_path)["agency_award"] == 61
    assert conn.execute("""
        SELECT count(*) FROM agency_award WHERE supplier_name_raw='New Flyer Industries Canada ULC'
    """).fetchone()[0] == 3


@pytest.mark.parametrize("case", [
    "missing deferral", "changed deferral", "deferral counted", "unsupported prior", "redated prior",
    "initial offer changed", "no original failure", "currency", "same day and price",
])
def test_prior_approvals_and_submissions_require_specific_proof(conn, tmp_path, staged, case):
    buyer, items = staged
    bomb = items["2016-01-21"]
    kit = items["2015-11-23"]
    bae = items["2016-07-11"]
    if case == "missing deferral":
        conn.execute("DELETE FROM background_pdf WHERE url=?", (bomb["related"][0][0],))
    elif case == "changed deferral":
        bomb["deferred"][1][1] = bomb["deferred"][1][1].replace("deferred", "approved")
        conn.execute("UPDATE background_pdf SET text=? WHERE url=?",
                     (bomb["deferred"][1][1], bomb["related"][1][0]))
    elif case == "deferral counted":
        db.upsert_row(conn, AgencyAward(
            buyer, "previous", "Bombardier", source="ttc_board", report_url=bomb["related"][1][0],
        ), overwrite=False)
    elif case == "unsupported prior":
        kit["prior"][1] = "$331,344.75 USD ($431,641.50 CAD)"
    elif case == "redated prior":
        db.upsert_row(conn, AgencyAward(
            buyer, kit["staff"][0], *kit["prior"][:2], lot=kit["prior"][2],
            staff_report_url=kit["staff"][0], report_url=kit["decision"][0], source="ttc_board",
            award_date=kit["date"],
        ), overwrite=False)
    elif case == "initial offer changed":
        bomb["bids"][0][2] = "$6,825,000 USD"
    elif case == "currency":
        bomb["awards"][0][1] = "$6,825,000 CAD"
    elif case == "no original failure":
        bae["support"][0][1] = "The RFB requested firm pricing for 34 items out of which 33 items were quoted."
    else:
        db.upsert_row(conn, AgencyAward(
            buyer, "other", "New Flyer Industries Canada ULC", "$9,969,000", source="ttc_board",
            award_date="2016-03-23", report_url="other decision", staff_report_url="other report",
        ), overwrite=False)
    for item in (bomb, kit, bae):
        item["review"] = ttc_confirmations.fingerprint(item, [])
    before = conn.total_changes
    with pytest.raises(ValueError):
        direct.import_history(conn, tmp_path)
    assert conn.total_changes == before


def test_dated_purchases_keep_unit_rates_and_cardholder_spending_separate(conn, tmp_path, staged):
    direct.import_history(conn, tmp_path)
    limits = conn.execute("""
        SELECT award_date,supplier_name_raw,award_amount,award_amount_numeric FROM agency_award
        WHERE award_date BETWEEN '2016-11-30' AND '2018-05-08' ORDER BY award_date,supplier_name_raw
    """)
    assert list(map(tuple, limits)) == [
        ("2016-11-30", "Knorr Brake Limited", "$6,080,000 CDN", 6080000),
        ("2016-11-30", "Westcode", "$4,869,081.13 USD (approximately $6,380,930.81 CDN)", None),
        ("2017-03-16", "Creative Carriage Ltd.", None, None),
        ("2017-07-12", "Bell Canada", "$19.5 million", 19500000),
        ("2017-09-05", "Creative Carriage Ltd.", "$11,400,000.00", 11400000),
        ("2017-10-16", "Wabtec Passenger Transit", "$8,942,722.77 CDN ($7,045,397.28 USD)", None),
        ("2017-12-11", "Bombardier Transportation Canada Inc.", "$18,760,013.07", 18760013.07),
        ("2018-01-18", "Bank of Montreal", None, None),
        ("2018-02-15", "Bechtel Canada Co.", "$3,000,000 plus HST", 3000000),
        ("2018-05-08", "Arva Industries Inc.", "$6,766,871.66", 6766871.66),
    ]
    rates = conn.execute("""
        SELECT lot,bid_price FROM agency_bid
        WHERE bidder_name_raw='Bell Canada' AND status='not_stated' AND result_stage='Negotiated proposal'
          AND bid_price_numeric IS NULL AND price_header='Final Proposal' ORDER BY lot
    """)
    assert list(map(tuple, rates)) == [
        ("Centrex 1.0 (Legacy)", "$21.00 per month per line"),
        ("Centrex 2.0 (VoIP)", "$14.00 per month per line"),
        ("Legacy 1FL", "$25.00 per month per line"),
        ("MegaLink", "$500.00 per month per T1 voice line"),
        ("Voice Mail", "$0.75 per month per line"),
    ]
    assert tuple(conn.execute("""
        SELECT bid_price,bid_price_numeric,hst_basis,price_header FROM agency_bid WHERE bidder_name_raw='Westcode'
    """).fetchone()) == ("$4,869,081.13 USD", None, "including", "Total Bid USD (HST Included)")
    assert not conn.execute("""
        SELECT 1 FROM agency_bid WHERE bidder_name_raw IN ('Bank of Montreal','Bechtel Canada Co.','Arva Industries Inc.')
    """).fetchone()


@pytest.mark.parametrize("case", [
    "missing minute", "wrong day", "other report", "missing approval", "wrong motion", "missing item",
    "unverified name", "another supplier", "prior price", "spending", "wrong tax", "option",
])
def test_approvals_beyond_2016_require_correct_minutes_rates_and_authority(conn, tmp_path, staged, case):
    _, items = staged
    card = items["2018-01-18"]
    bell = items["2017-07-12"]
    brakes = next(x for x in direct.reports() if x.get("short_name") == "Knorr")
    west = next(x for x in direct.reports() if x["awards"][0][0] == "Westcode")
    if case == "unverified name":
        brakes["awards"][0][0] = "Knorr Brake Company"
    elif case == "another supplier":
        brakes["short_name"] = "Westcode"
    elif case == "prior price":
        bell["bids"][0][2] = "$23.88 per month per line"
    elif case == "spending":
        card["awards"][0][1] = "$16,000,000"
    elif case == "wrong tax":
        west["hst_basis"] = "excluding"
    elif case == "option":
        items["2018-02-15"]["awards"][0][1] = "$3,000,000"
    else:
        path = tmp_path / "agencies/ttc_history/pages" / (card["related"][0][1] + ".html")
        updates = {
            "wrong day": ("January 18", "January 17"),
            "other report": (escape(card["decision"][0]), "other"),
            "missing approval": ("Approved", "Deferred"),
            "wrong motion": ("$16,000,000", "$17,000,000"),
            "missing item": ("9. Purchasing Cards", "9. Other"),
        }
        if case == "missing minute":
            path.unlink()
        else:
            content = path.read_text().replace(*updates[case]).encode()
            digest = hashlib.sha256(content).hexdigest()
            path.with_name(digest + ".html").write_bytes(content)
            card["related"][0][1] = digest
    for item in direct.reports():
        item["review"] = ttc_confirmations.fingerprint(item, [])
    count = conn.total_changes
    with pytest.raises((FileNotFoundError, ValueError)):
        direct.import_history(conn, tmp_path)
    assert conn.total_changes == count


def test_earlier_competitions_are_separate_from_the_locomotive(conn, tmp_path, staged):
    buyer, items = staged
    earlier = AgencyAward(buyer, "C31PJ06914", "Arva Industries Inc.", "$2,447,072.70", source="ttc_board")
    db.upsert_row(conn, earlier, overwrite=False)
    direct.import_history(conn, tmp_path)
    staff = items["2018-05-08"]["staff"][0]
    awarded = conn.execute("""
        SELECT s.native_ref,s.title,b.bidder_name_raw,a.supplier_name_raw FROM agency_solicitation s
        JOIN agency_bid b USING(buyer_id, native_ref) JOIN agency_award a USING(buyer_id, native_ref)
        WHERE s.status='awarded' AND b.report_url=? AND a.report_url=? AND a.staff_report_url IS NULL
          AND s.posted_date IS NULL AND s.closing_date IS NULL AND b.bid_price IS NULL
          AND b.status='not_stated' AND b.result_stage='Prior competitive procurement'
          AND a.award_amount IS NULL AND a.award_date IS NULL ORDER BY s.native_ref
    """, (staff, staff))
    assert list(map(tuple, awarded)) == [
        ("C31PW14835", "Dual Cab Electric Flatcar", "Arva", "Arva"),
        ("C31PW16794", "Vacuum Excavator Workcar", "Arva", "Arva"),
        ("C32PZ15730", "Track Vacuum Car", "Arva", "Arva"),
    ]
    assert not conn.execute("SELECT 1 FROM agency_bid WHERE native_ref=?", (staff,)).fetchone()
    assert dict(conn.execute("""
        SELECT native_ref,award_amount FROM agency_award WHERE supplier_name_raw='Arva Industries Inc.'
    """)) == {"C31PJ06914": "$2,447,072.70", staff: "$6,766,871.66"}


@pytest.mark.parametrize("case", [
    "reference", "swapped", "not awarded", "supplier", "scope", "missing page",
    "other bid", "other award", "alias", "existing portal",
])
def test_prior_workcar_results_cannot_be_reassigned_or_duplicated(conn, tmp_path, staged, case):
    buyer, items = staged
    arva = items["2018-05-08"]
    if case == "reference":
        arva["previous"][0][0] = "C32PZ15731"
    elif case == "swapped":
        arva["previous"].reverse()
    elif case == "not awarded":
        arva["support"][2][1] = arva["support"][2][1].replace("successful", "unsuccessful")
    elif case == "supplier":
        arva["previous_supplier"] = "Arva Industries Inc."
    elif case == "scope":
        arva["previous"][1][1] = "Dual Cab Electric Flatcar"
    elif case == "missing page":
        arva["support"].pop()
    elif case == "other bid":
        db.upsert_row(conn, AgencyBid(buyer, "C31PW16794", "Arva", source="merx"), overwrite=False)
    elif case == "other award":
        db.upsert_row(conn, AgencyAward(buyer, "C31PW14835", "Arva", "$1,887,829.00", source="merx"), overwrite=False)
    elif case == "alias":
        db.upsert_row(conn, AgencySolicitation(
            buyer, "Contract #C32PZ15730", "Track Vacuum Car", source="ttc_board",
        ), overwrite=False)
    else:
        conn.execute("INSERT INTO portal_listing (buyer_id,portal_url,native_ref) VALUES (?, 'test', 'C32PZ15730')",
                     (buyer,))
    arva["review"] = ttc_confirmations.fingerprint(arva, [])
    count = conn.total_changes
    with pytest.raises(ValueError):
        direct.import_history(conn, tmp_path)
    assert conn.total_changes == count


def test_ttc_contracts_from_city_selections_do_not_transfer_city_bidders(conn, tmp_path, staged):
    _, items = staged
    direct.import_history(conn, tmp_path)
    records = list(conn.execute("""
        SELECT award_date,supplier_name_raw,award_amount_numeric,lot,report_url FROM agency_award
        WHERE award_date < '2012' AND staff_report_url=native_ref ORDER BY award_date,id
    """))
    assert [tuple(r)[:4] for r in records[:5]] == [
        ("2003-12-17", "Bell Canada", 12370000, "Voice communication services"),
        ("2003-12-17", "Bell Canada", 4020000, "Data telecommunication services"),
        ("2011-06-08", "Bell Canada", 20582000, "Voice telecommunication services"),
        ("2011-06-08", "Bell Canada", 3404000, "Data telecommunication services"),
        ("2011-06-08", "Bell Canada", 1625000, "Legacy data telecommunication services"),
    ]
    assert all(item["report_url"] == items[item["award_date"]]["decision"][0] for item in records)
    roster = {item["supplier_name_raw"]: (item["award_amount_numeric"], item["lot"]) for item in records[5:]}
    assert len(records) == 22 and len(roster) == 17
    assert sum(amount for amount, _ in roster.values()) == 14999000
    assert sum(len(lot.split(", ")) for _, lot in roster.values()) == 33
    assert roster["KPMG"] == (182000, "Document and information management, Data warehousing and business intelligence")
    assert roster["S.I. Systems Partnership"] == (1275000, "Standard services")
    assert roster["Sani International Technology Advisors Inc."] == (125000, "Geospatial services")
    assert roster["T.E.S. Contract Services Inc."][0] == 1457000
    assert not conn.execute("""
        SELECT 1 FROM agency_bid b JOIN agency_award a USING(buyer_id,native_ref) WHERE a.award_date < '2012'
    """).fetchone()


@pytest.mark.parametrize("case", [
    "old limits", "data swap", "city bid", "staff absent", "other date", "other item",
    "tabled", "amount", "category", "selections", "unconfirmed history", "later terms", "extra supplier",
])
def test_city_contracts_require_original_votes_and_contract_limits(conn, tmp_path, staged, case):
    _, items = staged
    bell = items["2011-06-08"]
    it = items["2011-07-06"]
    if case == "old limits":
        bell["awards"][0][1] = "$12,370,000"
    elif case == "data swap":
        bell["awards"][2][2] = "Data telecommunication services"
    elif case == "city bid":
        bell["bids"].append(["Bell Canada", "compliant"])
    elif case == "staff absent":
        _inline_contract(tmp_path / "agencies/ttc_history/pages", bell, link="missing")
    elif case == "other date":
        bell["date"] = "2011-06-09"
    elif case == "other item":
        it["motion"][0] = "c) Procurement Authorization"
    elif case == "tabled":
        it["approval"] = it["approval"].removesuffix("Approved") + "Deferred"
        _inline_contract(tmp_path / "agencies/ttc_history/pages", it)
    elif case == "amount":
        it["awards"][10][1] = "$183,000"
    elif case == "category":
        it["awards"][10][2] = "Standard services"
    elif case == "selections":
        it["awards"].pop()
    elif case == "unconfirmed history":
        conn.execute("UPDATE background_pdf SET http_status=503 WHERE url=?", (it["related"][0][0],))
    elif case == "later terms":
        it["corroboration"][-1][1] = "$31,717,000"
    elif case == "extra supplier":
        it["awards"][0][0] = "Inteqna"
    for item in (bell, it):
        item["review"] = ttc_confirmations.fingerprint(item, [])
    count = conn.total_changes
    with pytest.raises(ValueError):
        direct.import_history(conn, tmp_path)
    assert conn.total_changes == count


def test_later_roster_amendment_is_not_the_original_contract(conn, tmp_path, staged):
    buyer, items = staged
    report = items["2011-07-06"]["related"][0][0]
    db.upsert_row(conn, AgencyAward(
        buyer, "later change", "Bevertec", "$750,000", staff_report_url=report,
        report_url="later authority", source="ttc_board",
    ), overwrite=False)
    assert direct.import_history(conn, tmp_path)["agency_award"] == 61
    assert conn.execute("SELECT award_amount FROM agency_award WHERE native_ref='later change'").fetchone()[0] == "$750,000"


def test_bell_historical_approvals_retain_dates_and_do_not_invent_a_second_tender(conn, staged, tmp_path, monkeypatch):
    _, items = staged
    primary, replacement = items["2003-12-17"], items["2011-06-08"]
    old = {key: value for key, value in primary.items() if key not in ("bell", "related")}
    old["review"] = ttc_confirmations.fingerprint(old, [])
    monkeypatch.setattr(direct, "reports", lambda: [old, replacement])
    assert direct.import_history(conn, tmp_path)["agency_award"] == 5
    build_supplier_dimension(conn)
    original = list(conn.execute("SELECT * FROM agency_award ORDER BY id"))
    monkeypatch.setattr(direct, "reports", lambda: [replacement, primary])
    assert direct.import_history(conn, tmp_path) == {
        "agency_solicitation": 1, "agency_bid": 0, "agency_award": 6,
    }
    build_supplier_dimension(conn)
    assert list(conn.execute("SELECT * FROM agency_award ORDER BY id LIMIT 5")) == original
    assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 0
    ref = primary["staff"][0]
    earlier = ref + "#page=1"
    voice, data, extension, staff, vote, _ = primary["related"]
    rows = conn.execute("""
        SELECT native_ref,award_date,award_amount,lot,report_url,staff_report_url FROM agency_award
        WHERE native_ref<>staff_report_url ORDER BY award_date,id
    """)
    assert list(map(tuple, rows)) == [
        (earlier, "2000-10-18", "$2,290,500", "Voice communications, January 1, 2001 to January 14, 2002",
         voice[0], ref),
        (earlier, "2000-11-22", "$671,650", "Data communications, January 1, 2001 to January 14, 2002",
         data[0], ref),
        (earlier, "2001-12-19", "$4,568,800", "Voice extension, January 15, 2002 to January 14, 2004",
         extension[0], ref),
        (earlier, "2001-12-19", "$1,152,000", "Data extension, January 15, 2002 to January 14, 2004",
         extension[0], ref),
        (ref, "2009-05-28", "$4,865,000", "Voice extension, June 15, 2009 to January 14, 2011", vote[0], staff[0]),
        (ref, "2009-05-28", "$1,336,264", "Data extension, June 15, 2009 to January 14, 2011", vote[0], staff[0]),
    ]
    assert list(map(tuple, conn.execute("""
        SELECT count(*),sum(award_amount_numeric) FROM agency_award WHERE native_ref<>staff_report_url
    """))) == [(6, 14884214)]
    count = conn.total_changes
    assert not any(direct.import_history(conn, tmp_path).values())
    assert conn.total_changes == count


@pytest.mark.parametrize("case", [
    "earlier", "history", "decrease", "original", "end", "wrong date", "swapped", "unsupported period",
    "gross", "estimate", "service", "missing", "vote", "false date", "overlap", "bid", "report",
])
def test_bell_extension_requires_the_prior_contract_and_individual_votes(conn, staged, tmp_path, case):
    buyer, items = staged
    item = items["2003-12-17"]
    history = item["bell"]
    voice, data, both, report, vote, later = item["related"]
    if case in {"earlier", "history", "decrease", "original", "end"}:
        doc, term = {
            "earlier": (item["staff"], "In 1996"), "history": (later, "May 28, 2009"),
            "decrease": (report, "500,000"), "original": (report, "In 2003"),
            "end": (report, "June 14, 2009"),
        }[case]
        conn.execute("UPDATE background_pdf SET text=replace(text,?,'changed') WHERE url=?", (term, doc[0]))
    elif case == "wrong date":
        history["limits"][1][0] = history["limits"][0][0]
    elif case == "swapped":
        history["limits"][3][1] = history["limits"][2][1]
    elif case == "unsupported period":
        history["limits"][2][2] = history["limits"][3][2]
    elif case == "gross":
        history["increases"][0][0] = "$5,365,000"
    elif case == "estimate":
        history["increases"][1][0] = "$695,948"
    elif case == "service":
        history["increases"][1][1] = history["increases"][0][1]
    elif case == "missing":
        (tmp_path / "agencies/ttc_history/pages" / (both[1] + ".html")).unlink()
    elif case == "vote":
        path = tmp_path / "agencies/ttc_history/pages"
        body = (path / (vote[1] + ".html")).read_bytes().replace(b"Approved", b"Deferred")
        vote[1] = hashlib.sha256(body).hexdigest()
        (path / (vote[1] + ".html")).write_bytes(body)
    elif case == "false date":
        history["date"] = "2011-06-08"
    elif case == "overlap":
        db.upsert_row(conn, AgencyAward(
            buyer, "another", "Bell Canada", "$1,152,000", source="ttc_board",
        ), overwrite=False)
    elif case == "bid":
        db.upsert_row(conn, AgencyBid(
            buyer, item["staff"][0] + "#page=1", "Bell Canada", source="ttc_board",
        ), overwrite=False)
    elif case == "report":
        db.upsert_row(conn, AgencyAward(
            buyer, "other", "Other", "$5,365,000", source="ttc_board", report_url=report[0],
        ), overwrite=False)
    item["review"] = ttc_confirmations.fingerprint(item, [])
    count = conn.total_changes
    with pytest.raises((ValueError, FileNotFoundError)):
        direct.import_history(conn, tmp_path)
    assert count == conn.total_changes


def test_single_source_parts_preserve_initial_errors_and_only_the_approved_limits(conn, staged, tmp_path, monkeypatch):
    orders = [item for item in direct.reports() if "2012" <= item["date"] < "2014"]
    monkeypatch.setattr(direct, "reports", lambda: orders)
    assert direct.import_history(conn, tmp_path) == {
        "agency_solicitation": 3, "agency_bid": 4, "agency_award": 3,
    }
    limits = conn.execute("""
        SELECT award_date,supplier_name_raw,award_amount_numeric FROM agency_award
        WHERE report_url <> staff_report_url AND staff_report_url = native_ref ORDER BY award_date
    """)
    assert list(map(tuple, limits)) == [
        ("2012-06-29", "Daimler Buses North America Limited", 20921600),
        ("2012-11-21", "Daimler Buses North America Limited", 7400000),
        ("2013-04-24", "Bombardier Transportation Canada Inc.", 13700000),
    ]
    proposals = conn.execute("""
        SELECT a.award_date,b.bid_price,b.price_header,b.lot
        FROM agency_bid b JOIN agency_award a USING (buyer_id,native_ref)
        WHERE b.bidder_name_raw=a.supplier_name_raw AND b.status='not_stated'
          AND b.hst_basis IS NULL AND b.report_url=a.staff_report_url ORDER BY 1,4
    """)
    assert list(map(tuple, proposals)) == [
        ("2012-06-29", "$17,576,865.20", "Initial total proposed value", "Initial proposal, 1,119 types, superseded"),
        ("2012-06-29", None, None, "Revised bid"),
        ("2012-11-21", None, None, None),
        ("2013-04-24", None, None, None),
    ]
    assert conn.execute("""
        SELECT count(*) FROM agency_solicitation
        WHERE portal_url IS NULL AND posted_date IS NULL AND closing_date IS NULL AND status='awarded'
    """).fetchone()[0] == 3
    before = conn.total_changes
    assert not any(direct.import_history(conn, tmp_path).values())
    assert before == conn.total_changes


@pytest.mark.parametrize("change", [
    "lost correction", "wrong original", "limit as proposal", "tax transfer", "missing bid", "swapped supplier",
    "wrong inventory", "wrong limit", "withdrawn", "missing link", "wrong date", "wrong decision",
    "missing proposal", "unrelated vote", "claim reused", "offer as award",
])
def test_inventory_orders_require_both_the_proposal_and_an_independent_limit(conn, tmp_path, staged, change):
    buyer, items = staged
    first, second, rail = (items[day] for day in ("2012-06-29", "2012-11-21", "2013-04-24"))
    if change == "lost correction":
        first["support"].pop()
    elif change == "wrong original":
        first["bids"][0][2] = "$1.00"
    elif change == "limit as proposal":
        first["bids"][1][2] = first["awards"][0][1]
    elif change == "tax transfer":
        first["hst_basis"] = "including"
    elif change == "missing bid":
        second["bids"] = []
    elif change == "swapped supplier":
        second["bids"][0][0] = "Other"
    elif change == "wrong inventory":
        first["inventory"] = 118
    elif change == "wrong limit":
        second["awards"][0][1] = first["awards"][0][1]
    elif change == "withdrawn":
        second["approval"] = second["approval"].removesuffix("Approved") + "Withdrawn"
        _inline_contract(tmp_path / "agencies/ttc_history/pages", second)
    elif change == "missing link":
        _inline_contract(tmp_path / "agencies/ttc_history/pages", first, link=second["staff"][0])
    elif change == "wrong date":
        rail["date"] = "2013-04-25"
    elif change == "wrong decision":
        rail["decision"][2] = "ttc_archive_decision"
        conn.execute("UPDATE background_pdf SET kind='ttc_archive_decision' WHERE url=?", (rail["decision"][0],))
    elif change == "missing proposal":
        rail["support"].pop()
    elif change == "unrelated vote":
        rail["approval"][1] = rail["approval"][1].replace("adopted", "deferred")
        conn.execute("UPDATE background_pdf SET text=? WHERE url=?", (rail["approval"][1], rail["decision"][0]))
    elif change == "claim reused":
        db.upsert_row(conn, AgencyAward(
            buyer, "other", first["awards"][0][0], first["awards"][0][1], source="ttc_board",
        ), overwrite=False)
    else:
        first["awards"][0][1] = first["bids"][0][2]
    for item in first, second, rail:
        item["review"] = ttc_confirmations.fingerprint(item, [])
    before = conn.total_changes
    with pytest.raises(ValueError):
        direct.import_history(conn, tmp_path)
    assert conn.total_changes == before


def test_metrolinx_agreement_documents_two_ttc_orders_and_no_ttc_bidders(conn, staged, tmp_path, monkeypatch):
    orders = [item for item in direct.reports() if item["date"] == "2017-09-05"]
    monkeypatch.setattr(direct, "reports", lambda: orders)
    assert direct.import_history(conn, tmp_path) == {
        "agency_solicitation": 1, "agency_bid": 0, "agency_award": 2,
    }
    item, = orders
    statement, minutes = item["related"]
    assert tuple(conn.execute(
        "SELECT native_ref,posted_date,closing_date,portal_url FROM agency_solicitation"
    ).fetchone()) == (item["staff"][0], None, None, None)
    rows = conn.execute("""
        SELECT award_date, award_amount_numeric, lot, report_url FROM agency_award
        WHERE supplier_name_raw='Creative Carriage Ltd.' AND native_ref=staff_report_url ORDER BY award_date
    """)
    assert list(map(tuple, rows)) == [
        ("2017-03-16", None, "20 Wheel-Trans mini-buses", statement[0]),
        ("2017-09-05", 11400000, "60 Wheel-Trans mini-buses including change allowance",
         item["decision"][0]),
    ]
    assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 0
    before = conn.total_changes
    assert not any(direct.import_history(conn, tmp_path).values())
    assert before == conn.total_changes


@pytest.mark.parametrize("change", [
    "total", "allowance", "unapproved", "other order", "earlier date", "missing award", "swap years",
    "borrow master bid", "wrong supplier", "statement role", "newer contract", "missing terms",
])
def test_wheel_trans_orders_need_their_own_sources(conn, staged, tmp_path, change):
    buyer, items = staged
    item = items["2017-09-05"]
    statement, minutes = item["related"]
    if change == "total":
        item["awards"][0][1] = "$14.8 million"
    elif change == "allowance":
        item["awards"].append(["Creative Carriage Ltd.", "$300,000.00"])
    elif change == "unapproved":
        page, motion = item["minutes"]
        item["minutes"][1] = motion.removesuffix(" Approved") + " Deferred"
        conn.execute("UPDATE background_pdf SET text=? WHERE url=?",
                     ("\f" * (page - 1) + item["minutes"][1], minutes[0]))
    elif change == "other order":
        item["support"].pop()
    elif change == "earlier date":
        item["wheel_trans"][0] = "2016-12-29"
    elif change == "missing award":
        item["statement"][1] = item["statement"][1].partition("and the contract was awarded")[0]
    elif change == "swap years":
        item["wheel_trans"][1] = item["awards"][0][2]
    elif change == "borrow master bid":
        item["bids"] = [["Creative Carriage Ltd.", "non_compliant"]]
    elif change == "wrong supplier":
        item["awards"][0][0] = "Other"
    elif change == "statement role":
        statement[2] = "ttc_archive_minutes"
        conn.execute("UPDATE background_pdf SET kind=? WHERE url=?", (statement[2], statement[0]))
    elif change == "newer contract":
        db.upsert_row(conn, AgencyAward(
            buyer, "other", "Creative Carriage Ltd.", None, award_date="2017-03-16", source="ttc_board",
        ), overwrite=False)
    else:
        item["support"].pop(2)
    item["review"] = ttc_confirmations.fingerprint(item, [])
    before = conn.total_changes
    with pytest.raises(ValueError):
        direct.import_history(conn, tmp_path)
    assert conn.total_changes == before


@pytest.mark.parametrize("case", [
    "rounded total", "short name", "historical spelling", "minutes", "source alias", "wrong vendor",
    "same document", "proposal", "changed delivery",
])
def test_direct_orders_guard_only_overlapping_statement_and_report_evidence(conn, staged, tmp_path, case):
    buyer, items = staged
    item = items["2017-09-05"]
    statement, minutes = [doc[0] for doc in item["related"]]
    rail = items["2013-04-24"]
    page = statement + "#page=45"
    if case == "rounded total":
        row = AgencyAward(buyer, page, "Creative Carriage Ltd.", "$14.8 million",
                          report_url=statement, source="ttc_board")
    elif case == "short name":
        row = AgencyAward(buyer, statement, "Creative Carriage", None, award_date="2017-03-16",
                          report_url=statement, source="ttc_board")
    elif case == "historical spelling":
        row = AgencyAward(buyer, "other", "Creative Carriage Limited", "$11,400,000",
                          staff_report_url=page, source="ttc_board")
    elif case == "minutes":
        row = AgencyAward(buyer, "other", "Creative Carriage", None,
                          report_url=minutes + "#page=5", source="ttc_board")
    elif case == "wrong vendor":
        row = AgencyAward(buyer, page, "Other", "$100", report_url=statement, source="ttc_board")
    elif case == "source alias":
        row = AgencySolicitation(buyer, rail["staff"][0] + "#page=1", source="ttc_board")
    elif case == "same document":
        row = AgencyAward(buyer, "other", "Bombardier", None,
                          report_url=rail["decision"][0] + "#page=1", source="ttc_board")
    elif case == "proposal":
        row = AgencyBid(buyer, "other", "Bombardier", None,
                        report_url=rail["staff"][0] + "#page=2", source="ttc_board")
    else:
        item["statement"][1] = item["statement"][1].partition(" with 11 buses delivered")[0]
        item["review"] = ttc_confirmations.fingerprint(item, [])
        row = None
    if row is not None:
        db.upsert_row(conn, row, overwrite=False)
    if case == "wrong vendor":
        assert direct.import_history(conn, tmp_path)["agency_award"] > 0
        return
    before = conn.total_changes
    with pytest.raises(ValueError):
        direct.import_history(conn, tmp_path)
    assert conn.total_changes == before

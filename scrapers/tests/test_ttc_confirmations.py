"""Reviewed TTC approvals must have independent evidence and retain their existing bidders."""

from collections import defaultdict
from datetime import date
import hashlib
from html import escape

import pytest

from toronto_bids.amount import parse_agency_amount, parse_amount
from toronto_bids.buyers import seed_buyers
from toronto_bids.linking import agency_portal
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf, PortalListing
from toronto_bids.sources import ttc_confirmations as confirmations, ttc_minutes, ttc_review
from toronto_bids.store import db


@pytest.fixture
def staged(conn, tmp_path, monkeypatch):
    seed_buyers(conn)
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-transit-commission'").fetchone()[0]
    review = [
        r for r in confirmations.confirmations()
        if "linked" not in r and "early_work" not in r and not any("completion" in p for p in r["evidence"])
    ]
    assert len(review) == 29
    assert len(list(confirmations.documents(review))) == 63
    assert len(list(confirmations.pages(review))) == 19
    root = tmp_path / "agencies/ttc_history"
    (root / "documents").mkdir(parents=True)
    (root / "pages").mkdir()
    content = defaultdict(list)

    # Stand-ins for the reviewed PDFs and the exact passages, including two votes
    # sharing the same page. Exercise the real document kinds, aliases and allocations.
    for item in review:
        report = ttc_review.BOARD + item["report"]
        ref = item.get("reference", report)
        db.upsert_row(conn, AgencySolicitation(buyer, ref, source="ttc_board"), overwrite=False)
        for name in item.get("bidders", [award[0] for award in item["awards"]]):
            db.upsert_row(conn, AgencyBid(
                buyer, ref, name, report_url=report, source="ttc_board",
            ), overwrite=False)
        passages = []
        for source in [item, *item["evidence"]]:
            if "page" in source:
                parts = [source["heading"], *(["Reviewed"] * (source["paragraphs"] - 2)), "Approved"]
                page = content[source["archive"]]
                if not source.get("change"):
                    page.append(f'<a href="{escape(report)}">Report</a>')
                page.extend(f"<p>{escape(p)}</p>" for p in parts)
                passages.append(" ".join(parts))
            else:
                body = b"%PDF-test " + (source.get("pdf") or source["report"]).encode()
                source["sha256"] = hashlib.sha256(body).hexdigest()
                (root / "documents" / (source["sha256"] + ".pdf")).write_bytes(body)
        item["review"] = confirmations.fingerprint(item, passages)
    for _, archive, day in confirmations.pages(review):
        meeting = date.fromisoformat(day)
        title = f"<title>Board Meeting - {meeting:%B} {meeting.day}, {meeting.year}</title>"
        (root / "pages" / (archive + ".html")).write_text(title + "".join(content[archive]), encoding="utf-8")
    texts = {ttc_review.BOARD + s["pdf"]: "\f" * (int(s["pages"]) - 1) + s["passage"]
             for item in review for s in item["evidence"] if "passage" in s}
    for url, digest, kind in confirmations.documents(review):
        db.upsert_row(conn, BackgroundPdf(url, sha256=digest, kind=kind, text=texts.get(url)), overwrite=False)
    conn.commit()
    monkeypatch.setattr(confirmations, "confirmations", lambda: review)
    return tmp_path


def test_hybrid_conversion_keeps_the_unpriced_325_bus_vote_and_separate_tender_prices(conn, staged):
    ref = "P32PL17757"
    original = list(conn.execute("SELECT * FROM agency_bid WHERE native_ref=?", (ref,)))
    confirmations.import_history(conn, staged)
    rows = list(conn.execute("SELECT * FROM agency_award WHERE native_ref=? ORDER BY id", (ref,)))
    assert len(rows) == 2
    purchase, conversion = rows
    assert purchase["award_date"] == "2017-09-05" and purchase["award_amount"] is None
    assert purchase["lot"] == "325 low floor clean diesel buses"
    assert conversion["supplier_name_raw"] == purchase["supplier_name_raw"]
    assert conversion["award_amount"] == "$15.9 million" and conversion["award_amount_numeric"] == 15_900_000
    assert conversion["award_date"] is None
    assert conversion["lot"] == "January 2018 change – 54 of 325 diesel buses to hybrids"
    assert conversion["report_url"].endswith("#page=12") and "2018/June-12" in conversion["report_url"]
    assert conversion["staff_report_url"] == purchase["staff_report_url"]
    # A previous import can already contain the original approval.
    conn.execute("DELETE FROM agency_award WHERE id=?", (conversion["id"],))
    assert confirmations.import_history(conn, staged) == {"agency_award": 1}
    assert conn.execute("SELECT * FROM agency_award WHERE id=?", (purchase["id"],)).fetchone() == purchase
    assert list(conn.execute("SELECT * FROM agency_bid WHERE native_ref=?", (ref,))) == original


def test_original_award_dates_limits_and_evidence(conn, staged):
    assert confirmations.import_history(conn, staged) == {"agency_award": 46}
    assert conn.execute("SELECT count(*) FROM agency_solicitation WHERE status='awarded'").fetchone()[0] == 29
    assert conn.execute("SELECT count(*) FROM agency_award WHERE award_date IS NULL").fetchone()[0] == 17
    assert conn.execute("""
        SELECT count(*) FROM agency_award a WHERE a.staff_report_url<>a.report_url AND EXISTS (
            SELECT 1 FROM agency_bid b WHERE b.buyer_id=a.buyer_id AND b.native_ref=a.native_ref
              AND b.report_url=a.staff_report_url
        )
    """).fetchone()[0] == 46
    named = {ref: (amount, day) for ref, amount, day in conn.execute("""
        SELECT native_ref, award_amount_numeric, award_date FROM agency_award WHERE native_ref NOT LIKE 'https:%'
          AND lot IS NOT 'January 2018 change – 54 of 325 diesel buses to hybrids'
    """)}
    assert named == {
        "SH-00-Z01": (4370000, "2001-05-14"),
        "SH-00-C6": (3470000, "2001-07-18"),
        "B3-9": (1094999.92, None),
        "X1-4": (3751000, None),
        "G85-211": (35000000, "2006-01-25"),
        "P31PV08752": (52056498.59, "2009-05-01"),
        "BC5-2": (1644000, None),
        "A35-25": (279078688, None),
        "U2-7": (161550000, "2011-01-16"),
        "A27-1": (125630118, None),
        "A31-1": (165925000, None),
        "ABYS1-1": (104727250.54, "2013-03-27"),
        "W45-11": (13991660, "2018-09-27"),
        "U85-12": (7000000, "2009-08-26"),
        "9105-10-7033": (None, "2011-06-08"),
        "P32PL17757": (None, "2017-09-05"),
    }
    assert "2009/July-9/" in conn.execute(
        "SELECT report_url FROM agency_award WHERE native_ref='P31PV08752'"
    ).fetchone()[0]
    build_supplier_dimension(conn)
    before = conn.total_changes
    assert confirmations.import_history(conn, staged) == {"agency_award": 0}
    assert conn.total_changes == before


def test_station_awards_keep_base_values_and_the_original_walsh_bid(conn, staged):
    conn.execute("UPDATE agency_bid SET bid_price='$165,925.000.00' WHERE native_ref='A31-1'")
    original = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    confirmations.import_history(conn, staged)
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == original
    rows = conn.execute("""
        SELECT native_ref, supplier_name_raw, award_amount, substr(report_url, ?, 4)
        FROM agency_award WHERE native_ref IN ('A35-25', 'A27-1', 'A31-1', 'A35-26') ORDER BY native_ref
    """, (len(ttc_review.BOARD) + 1,))
    assert list(map(tuple, rows)) == [
        ("A27-1", "BONDFIELD CONSTRUCTION COMPANY LIMITED", "$125,630,118.00", "2012"),
        ("A31-1", "Walsh Construction Company Canada", "$165,925,000.00", "2016"),
        ("A35-25", "Aecon Buildings, a Division of Aecon Construction Group Inc.", "$279,078,688.00", "2019"),
    ]


@pytest.mark.parametrize("change", ["amended value", "unverified day", "missing chronology"])
def test_station_confirmation_rejects_unsupported_changes_before_import(conn, staged, change):
    items = {i.get("reference"): i for i in confirmations.confirmations()}
    if change == "amended value":
        items["A35-25"]["awards"][0][1] = "$318,389,055.90"
    elif change == "unverified day":
        items["A27-1"]["award_date"] = "2011-06-02"
    else:
        items["A31-1"]["evidence"].pop()
    before = conn.total_changes
    with pytest.raises(ValueError, match="Changed TTC confirmation"):
        confirmations.import_history(conn, staged)
    assert conn.total_changes == before


def test_approved_limits_exclude_order_increases(conn, staged):
    confirmations.import_history(conn, staged)
    awards = dict(conn.execute("""
        SELECT supplier_name_raw, award_amount_numeric FROM agency_award WHERE native_ref LIKE 'https:%'
    """))
    assert len(awards) == 29
    assert awards["Nova Bus, a Division of Volvo Group Canada Inc."] == 24392745
    assert awards["Guillevin International Company"] == 272000
    assert awards["MCI Service Parts, Incorporated"] == 247000
    assert awards["New Flyer Industries Canada ULC"] == 17000
    assert awards["Donway Ford Sales Limited"] == 286000
    assert awards["Orion Bus Industries Limited"] == 147000
    assert awards["Canadian Bearings Limited"] == 3950000
    assert awards["TSS Incorporated"] == 4992000
    assert not any(name.startswith("Thorncrest") for name in awards)
    limits = conn.execute("""
        SELECT count(*), sum(award_amount_numeric) FROM agency_award
        WHERE staff_report_url LIKE '%2006/December-13/%' AND award_date IS NULL
    """).fetchone()
    assert tuple(limits) == (5, 2000000)


def test_foreign_orders_preserve_both_currencies_without_numeric_conversion(conn, staged):
    confirmations.import_history(conn, staged)
    foreign = dict(conn.execute("""
        SELECT supplier_name_raw, award_amount FROM agency_award
        WHERE award_amount IS NOT NULL AND award_amount_numeric IS NULL
    """))
    assert foreign == {
        "Midwest Bus Corporation": "$202,000 USD (approximately $235,000 CAD)",
        "Penn Machine Company": "$504,000 USD ($598,000 CAD)",
        "ZF Friedrichshafen AF": "€218,000 (EURO) or $334,000 (CAD)",
        "Electronic Keyboards Inc.": "$255,600 U.S. ($295,729 CAD) excluding applicable taxes",
    }
    for raw in foreign.values():
        assert parse_amount(raw) is None and parse_agency_amount(raw) is None


def test_approved_suppliers_without_individual_limits(conn, staged):
    confirmations.import_history(conn, staged)
    unpriced = {name: (day, lot) for name, day, lot in conn.execute("""
        SELECT supplier_name_raw, award_date, lot FROM agency_award
        WHERE award_amount IS NULL AND award_amount_numeric IS NULL AND value_confidential=0
    """)}
    assert unpriced == {
        "Neopart": ("2000-12-13", None),
        "MCI Service Parts Co.": ("2000-12-13", None),
        "Stuart M. Reid": (None, None),
        "Strategic Mapping Inc.": (None, "one prototype GPS unit"),
        "The Manufacturers Life Assurance Company (Manulife)": ("2011-06-08", None),
        "Nova Bus, a Division of Volvo Group Canada Inc.": ("2017-09-05", "325 low floor clean diesel buses"),
    }
    artist, = conn.execute("SELECT * FROM agency_award WHERE supplier_name_raw='Stuart M. Reid'")
    assert "2011/July-6/Reports/Summary_of_AE_" in artist["report_url"]
    assert "2008/February-27/" in artist["staff_report_url"]
    assert not conn.execute("SELECT 1 FROM agency_award WHERE supplier_name_raw LIKE 'NGI%'").fetchone()
    prototype, = conn.execute("SELECT * FROM agency_award WHERE supplier_name_raw='Strategic Mapping Inc.'")
    assert "2006/board-meetings-dec-13" in prototype["report_url"]
    assert "2006/October-25/" in prototype["staff_report_url"]


def test_fill_only_missing_foreign_orders_without_modifying_the_cad_awards(conn, staged):
    confirmations.import_history(conn, staged)
    conn.execute("DELETE FROM agency_award WHERE supplier_name_raw IN "
                 "('Midwest Bus Corporation', 'Penn Machine Company', 'ZF Friedrichshafen AF')")
    original = list(conn.execute("SELECT * FROM agency_award ORDER BY id"))
    assert confirmations.import_history(conn, staged) == {"agency_award": 3}
    assert list(conn.execute("SELECT * FROM agency_award WHERE id<=? ORDER BY id", (original[-1]["id"],))) == original


@pytest.mark.parametrize("supplier, change", [
    ("Nova Bus, a Division of Volvo Group Canada Inc.", ["$315,525,000.00", "440 buses"]),
    ("Strategic Mapping Inc.", ["$879,497.46", "1,546 production units"]),
    ("Stuart M. Reid", ["$498,104.00"]),
    ("Hatch Mott MacDonald Ltd.", ["$11,000,000"]),
    ("MCI Service Parts Co.", ["$261,000.00"]),
    ("Midwest Bus Corporation", ["$235,000"]),
])
def test_reject_substituted_prices_or_quantities_before_writing(conn, staged, supplier, change):
    award, = [a for i in confirmations.confirmations() for a in i["awards"]
              if a[0] == supplier and len(a) == len(change) + 1]
    award[1:] = change
    before = conn.total_changes
    with pytest.raises(ValueError, match="Changed TTC confirmation"):
        confirmations.import_history(conn, staged)
    assert conn.total_changes == before


def test_original_27_buses_exclude_the_allowance_and_later_126_buses(conn, staged):
    confirmations.import_history(conn, staged)
    award, = conn.execute("""
        SELECT * FROM agency_award WHERE supplier_name_raw LIKE 'Nova Bus%' AND native_ref LIKE 'https:%'
    """)
    assert award["native_ref"] == award["staff_report_url"]
    assert "2012/September-27/Reports/Notice_of_Award_-_Pr5.pdf" in award["native_ref"]
    assert "2013/March-27/Reports/Procurement_Authoriz2.pdf" in award["report_url"]
    assert award["award_date"] is None and award["award_amount"] == "$24,392,745.00"
    item = next(i for i in confirmations.confirmations() if i["report"].startswith("2012/September-27/"))
    item["awards"][0][1] = "$25,070,000.00"  # Includes the optional $677,255 allowance.
    with pytest.raises(ValueError, match="Changed TTC confirmation"):
        confirmations.import_history(conn, staged)


@pytest.mark.parametrize("change", [
    "UPDATE background_pdf SET http_status=410 WHERE kind='ttc_archive_report'",
    "UPDATE background_pdf SET sha256='other' WHERE kind='ttc_archive_document'",
    "UPDATE background_pdf SET kind='ttc_archive_report' WHERE kind='ttc_board'",
    "UPDATE agency_bid SET bidder_name_raw='Different firm' WHERE native_ref='W45-11'",
    "UPDATE agency_solicitation SET status='cancelled' WHERE native_ref='U2-7'",
    "INSERT INTO agency_award (buyer_id, native_ref, supplier_name_raw, award_amount_numeric, source) "
    "SELECT buyer_id, 'different', 'Duron Ontario Ltd.', 13991660, 'merx' "
    "FROM agency_solicitation WHERE native_ref='W45-11'",
    "INSERT INTO agency_award (buyer_id, native_ref, supplier_name_raw, award_amount, source) "
    "SELECT buyer_id, 'different', 'Penn Machine Company', '$504,000 USD ($598,000 CAD)', 'merx' "
    "FROM agency_solicitation WHERE native_ref='U85-12'",
    "INSERT INTO agency_award (buyer_id, native_ref, supplier_name_raw, award_date, award_amount, source) "
    "SELECT buyer_id, 'different', 'Manulife', '2011-06-08', '$24,000,000', 'merx' "
    "FROM agency_solicitation WHERE native_ref='9105-10-7033'",
])
def test_conflicts_leave_the_complete_collection_untouched(conn, staged, change):
    conn.execute(change)
    before = conn.total_changes
    with pytest.raises(ValueError):
        confirmations.import_history(conn, staged)
    assert conn.total_changes == before


@pytest.mark.parametrize("change", ["confirmation_pdf", "motion", "duplicate_heading", "agenda", "amount", "date"])
def test_reject_changed_evidence_or_allocations(conn, staged, change):
    root = staged / "agencies/ttc_history"
    item = next(i for i in confirmations.confirmations() if i.get("reference") == "P31PV08752")
    if change == "confirmation_pdf":
        path = root / "documents" / (item["evidence"][0]["sha256"] + ".pdf")
        path.write_bytes(b"%PDF-other")
    elif change == "amount":
        item["awards"][0][1] = "$50,757,369.60"  # The unapproved proposal.
    elif change == "date":
        item["award_date"] = "2009-04-27"  # Delegation only.
    else:
        motion = next(entry for entry in item["evidence"] if "page" in entry)
        path = root / "pages" / (motion["archive"] + ".html")
        page = path.read_text(encoding="utf-8")
        if change == "duplicate_heading":
            page += f"<p>{escape(motion['heading'])}</p>"
        elif change == "agenda":
            page = page.replace("href=", "other=")
        else:
            page = page.replace("Approved", "Received")
        path.write_text(page, encoding="utf-8")
    before = conn.total_changes
    with pytest.raises(ValueError):
        confirmations.import_history(conn, staged)
    assert conn.total_changes == before


def test_leslie_connection_track_approval_preserves_the_unpriced_initial_bid(conn, staged):
    confirmations.import_history(conn, staged)
    rows = conn.execute("""
        SELECT b.bidder_name_raw,b.bid_price,a.supplier_name_raw,a.award_amount,
               a.award_date,a.report_url,a.staff_report_url
        FROM agency_bid b JOIN agency_award a USING(buyer_id,native_ref)
        WHERE b.native_ref='ABYS1-1' AND b.report_url=a.staff_report_url
    """)
    decision, = rows
    assert tuple(decision[:5]) == ("Pomerleau", None, "Pomerleau Inc.", "$104,727,250.54", "2013-03-27")
    assert "2013/March-27/Minutes/" in decision["report_url"]
    assert "2013/February-25/Reports/" in decision["staff_report_url"]


@pytest.fixture
def wilson(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["toronto-transit-commission"]
    review = confirmations.confirmations()
    assert len(review) == 48
    assert len(list(confirmations.documents(review))) == 87
    assert len(list(confirmations.certificates(review))) == 17
    assert len(list(confirmations.articles(review))) == 1
    assert len(list(confirmations.pages(review))) == 20
    item, = [entry for entry in review if "linked" in entry]
    certificate, = item["evidence"]
    assert (certificate["certificate"], certificate["sha256"], "ttc_certificate") in confirmations.documents(review)
    assert confirmations.fingerprint(item, []) == item["review"]
    ref, record = item["reference"], item["linked"]
    link, = [dict(x) for x in agency_portal.reviewed_links("ttc_board") if x["native_ref"] == ref]
    monkeypatch.setattr(agency_portal, "reviewed_links", lambda source: [link])
    monkeypatch.setattr(confirmations, "confirmations", lambda: [item])

    folder = tmp_path / "agencies/ttc_history/documents"
    folder.mkdir(parents=True)
    for target, content in ((item, b"%PDF-notice"), (item["evidence"][0], b"%PDF-Form 9")):
        target["sha256"] = hashlib.sha256(content).hexdigest()
        (folder / (target["sha256"] + ".pdf")).write_bytes(content)
    link["sha256"] = item["sha256"]
    item["review"] = confirmations.fingerprint(item, [])
    db.upsert_row(conn, BackgroundPdf(
        link["report_url"], kind="ttc_board", sha256=item["sha256"], text=record["notice"][1],
    ), overwrite=False)
    db.upsert_row(conn, AgencySolicitation(
        buyer, ref, link["title"], posted_date=link["posted_date"],
        closing_date=link["closing_date"], source="ttc_board",
    ), overwrite=False)
    db.upsert_row(conn, PortalListing(
        buyer, record["portal"], title=link["portal_title"], source="merx",
        posted_date=link["posted_date"], closing_date=link["closing_date"], status="Closed",
    ), overwrite=False)
    for ttc, merx, price in record["offers"]:
        db.upsert_row(conn, AgencyBid(
            buyer, ref, ttc, price, source="ttc_board", status="compliant", report_url=link["report_url"],
        ), overwrite=False)
        db.upsert_row(conn, AgencyBid(
            buyer, record["portal"], merx, price, source="merx", report_url=record["bids"],
        ), overwrite=False)
    db.upsert_row(conn, AgencyAward(
        buyer, record["portal"], record["supplier"], item["awards"][0][1], source="merx",
        report_url=record["award"], award_date=record["date"], publication_date=record["date"],
    ), overwrite=False)
    return item


def test_wilson_uses_the_existing_award_and_keeps_both_source_names(conn, wilson, tmp_path):
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    awards = list(conn.execute("SELECT * FROM agency_award"))
    assert confirmations.import_history(conn, tmp_path) == {"agency_award": 0}
    assert tuple(conn.execute("SELECT status, portal_url FROM agency_solicitation").fetchone()) == (
        "awarded", wilson["linked"]["portal"],
    )
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert list(conn.execute("SELECT * FROM agency_award")) == awards
    assert len(awards) == 1 and awards[0]["supplier_name_raw"] == "EllisDon Corporation"
    assert (awards[0]["award_date"], wilson["award_date"]) == ("2018-09-28", "2018-09-27")
    assert (wilson["evidence"][0]["contractor"], wilson["evidence"][0]["performance"]) == (
        "EllisDon Civil Ltd.", "2020-12-18",
    )
    before = conn.total_changes
    confirmations.import_history(conn, tmp_path)
    assert conn.total_changes == before


@pytest.mark.parametrize("change", [
    "missing proof", "changed proof", "changed notice", "wrong bidder", "reposted",
    "changed approval", "missing MERX", "duplicate award", "changed status", "wrong portal",
    "wrong title", "false certificate",
])
def test_wilson_refuses_incomplete_or_inconsistent_evidence(conn, wilson, tmp_path, change):
    cert = wilson["evidence"][0]
    path = tmp_path / "agencies/ttc_history/documents" / (cert["sha256"] + ".pdf")
    if change == "missing proof":
        path.unlink()
    elif change == "changed proof":
        path.write_bytes(b"changed")
    elif change == "wrong title":
        conn.execute("UPDATE portal_listing SET title='T11PF18870 Different scope'")
    elif change == "false certificate":
        cert.pop("certificate")
        cert.update(pdf="other.pdf", kind="ttc_certificate")
        wilson["review"] = confirmations.fingerprint(wilson, [])
    elif change == "changed notice":
        conn.execute("UPDATE background_pdf SET text='revised' WHERE kind='ttc_board'")
    elif change == "wrong bidder":
        conn.execute("UPDATE agency_bid SET bid_price=NULL WHERE bidder_name_raw LIKE 'Maystar%'")
    elif change == "reposted":
        buyer = conn.execute("SELECT buyer_id FROM agency_solicitation").fetchone()[0]
        db.upsert_row(conn, PortalListing(
            buyer, "https://example.org/repost", title="T11-PF18870 reissue", source="merx",
        ), overwrite=False)
    elif change == "changed approval":
        wilson["award_date"] = "2018-09-28"
    elif change == "missing MERX":
        conn.execute("DELETE FROM agency_award")
    elif change == "duplicate award":
        buyer = conn.execute("SELECT buyer_id FROM agency_solicitation").fetchone()[0]
        db.upsert_row(conn, AgencyAward(buyer, "A45-10", cert["contractor"], source="ttc_board"), overwrite=False)
    elif change == "changed status":
        conn.execute("UPDATE agency_solicitation SET status='cancelled'")
    else:
        conn.execute("UPDATE agency_solicitation SET portal_url='https://example.org'")
    before = conn.total_changes
    with pytest.raises((ValueError, FileNotFoundError)):
        confirmations.import_history(conn, tmp_path)
    assert conn.total_changes == before


@pytest.fixture
def patten(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["toronto-transit-commission"]
    review = confirmations.confirmations()
    item, = [r for r in review if r.get("reference") == "M1-89"]
    proof, = item["evidence"]
    url, digest = proof["completion"], proof["sha256"]
    assert (url, f"pages/{digest}.html", digest) in confirmations.certificates(review)
    assert confirmations.fingerprint(item, []) == item["review"]
    monkeypatch.setattr(confirmations, "confirmations", lambda: [item])
    root = tmp_path / "agencies/ttc_history"
    (root / "pages").mkdir(parents=True)
    (root / "documents").mkdir()
    body = b"%PDF-notice"
    item["sha256"] = hashlib.sha256(body).hexdigest()
    (root / "documents" / (item["sha256"] + ".pdf")).write_bytes(body)
    report = ttc_review.BOARD + item["report"]
    db.upsert_row(conn, BackgroundPdf(
        report, kind="ttc_board", sha256=item["sha256"], text=proof["notice"][1],
    ), overwrite=False)
    db.upsert_row(conn, AgencySolicitation(
        buyer, "M1-89", "Patten Building Structural Rehabilitation", source="ttc_board",
    ), overwrite=False)
    db.upsert_row(conn, AgencyBid(
        buyer, "M1-89", "Aplus General Contractors Corp.", "$ 778,000.00",
        source="ttc_board", status="compliant", report_url=report,
    ), overwrite=False)
    text = f"""
        <meta property="og:url" content="{url}">
        <main><h1>Certificate of Completion</h1>
        <section><h3>Publication date</h3><time>2010-05-05</time></section>
        <section><h3>Certificate</h3>
        <p>Contract M189: Patten Building - Structural Rehabilitation</p>
        <dl><dt>Date substantially performed:</dt><dd>2010-03-31</dd>
        <dt>Date certificate signed:</dt><dd>2010-04-26</dd></dl></section>
        <section><h3>Participants</h3>
        <dl><dt>Name of Owner</dt><dd>Toronto Transit Commission</dd>
        <dt>Name of Contractor</dt><dd>Aplus General Contractors Corp.</dd></dl>
        </section></main>
    """

    def stage(value):
        proof["sha256"] = hashlib.sha256(value.encode()).hexdigest()
        path = root / "pages" / (proof["sha256"] + ".html")
        path.write_text(value, encoding="utf-8")
        item["review"] = confirmations.fingerprint(item, [])
        return path

    return item, stage(text), stage


def test_patten_m189_matches_m1_89_without_borrowing_a_certificate_date(conn, patten, tmp_path):
    item, _, _ = patten
    bids = list(conn.execute("SELECT * FROM agency_bid"))
    assert confirmations.import_history(conn, tmp_path) == {"agency_award": 1}
    award, = conn.execute("""
        SELECT native_ref,supplier_name_raw,award_amount,award_amount_numeric,award_date,report_url,staff_report_url
        FROM agency_award
    """)
    assert tuple(award) == (
        "M1-89", "Aplus General Contractors Corp.", "$778,000.00", 778000, None,
        item["evidence"][0]["completion"], ttc_review.BOARD + item["report"],
    )
    assert list(conn.execute("SELECT * FROM agency_bid")) == bids
    before = conn.total_changes
    assert confirmations.import_history(conn, tmp_path) == {"agency_award": 0}
    assert conn.total_changes == before


@pytest.mark.parametrize("original,replacement", [
    ("M189", "M1-92"),
    ("Structural Rehabilitation", "Roof Renewal"),
    ("Aplus General Contractors Corp.", "Aplus"),
    ("Toronto Transit Commission", "Another owner"),
    ("2010-04-26", "2011-04-26"),
    ('property="og:url"', 'property="other"'),
])
def test_patten_requires_exact_completion_details_even_after_a_new_snapshot(
    conn, patten, tmp_path, original, replacement,
):
    _, path, stage = patten
    stage(path.read_text().replace(original, replacement))
    before = conn.total_changes
    with pytest.raises(ValueError):
        confirmations.import_history(conn, tmp_path)
    assert conn.total_changes == before


@pytest.mark.parametrize("change", ["notice", "bid", "raw", "missing", "changed", "date", "alias"])
def test_patten_rejects_incomplete_or_conflicting_evidence(conn, patten, tmp_path, change):
    item, path, _ = patten
    if change == "notice":
        conn.execute("UPDATE background_pdf SET text='Approved without a project reference'")
    elif change == "bid":
        conn.execute("UPDATE agency_bid SET bid_price_numeric=780000")
    elif change == "raw":
        conn.execute("UPDATE agency_bid SET bid_price='$ 800,000.00'")
    elif change == "missing":
        path.unlink()
    elif change == "changed":
        path.write_text(path.read_text() + "<!-- changed -->")
    elif change == "date":
        item["award_date"] = "2010-03-31"
        item["review"] = confirmations.fingerprint(item, [])
    else:
        buyer = conn.execute("SELECT buyer_id FROM agency_solicitation").fetchone()[0]
        db.upsert_row(conn, AgencyAward(
            buyer, "M189", "Aplus General Contractors Corp.", source="ttc_board",
        ), overwrite=False)
    before = conn.total_changes
    with pytest.raises((ValueError, FileNotFoundError)):
        confirmations.import_history(conn, tmp_path)
    assert conn.total_changes == before


# TTC award name and amount, followed by the certificate's printed contractor
# only where it differs. These are local comparisons, never supplier aliases.
COMPLETED = {
    "A13-4": ("Land Construction Company Ltd.", "$594,400.00", None),
    "A17-14": ("G.C. Romano Sons (Toronto) Limited", "$577,000.00", "G.C. Romano Sons (Toronto) Limited."),
    "S5-30": ("Jeviso Contracting Ltd.", "$1,198,910.80", None),
    "J35-7": ("Bridgecon Construction Ltd.", "$4,398,562.03", None),
    "D8-13": ("Torbridge Construction Ltd.", "$339,500.00", "Torbridge Construction Limited"),
    "B3-10": ("Ross Clair a Division of R.O.M. Contractors Inc.", "$323,800.00", "Ross Clair"),
    "CONTRACT DC9-2": ("Warren Bitulithic Limited", "$495,020.11", None),
    "D5-18": ("Struct-Con Construction Ltd.", "$19,704,314.00", None),
    "A75-22": ("Powell Canada Inc.", "$23,243,097.00", None),
    "Y60-6": ("Walsh Construction Company Canada", "$24,364,691.62", "Walsh Canada Company Canada"),
    "W4-9": ("Bob Hendricksen Construction Ltd.", "$1,068,380.00", "Bob Hendricksen Construction Limited"),
    "F35-3": ("Torbridge Construction Ltd.", "$644,000.00", "Torbridge Construction Limited"),
    "W2-2": ("Anscon Contracting Inc.", "$456,000.00", None),
    "C1-26": ("Dig-Con International Limited", "$1,053,756", "Dig-Con International"),
    "H1-13": ("Triumph Roofing & Sheet Metal Inc.", "$5,240,957.52", None),
}

SITES = {
    "W4-9": ("2001-08-14", "Islington Station, 1240 Islington Avenue. Eglinton West Station, 1300 Eglinton Ave."),
    "F35-3": ("2002-01-09", "Queensway LRT Bridge at Parkside Drive"),
    "W2-2": ("2002-07-24", "15 Jane St., Toronto, Ontario."),
    "C1-26": ("2007-07-16", "Wilson Bus Garage, 160 Transit Road, 2nd Floor, Downsview, Ontario M3H 1T8"),
    "H1-13": ("2012-05-23", "5050 Sheppard Avenue East, Toronto, Ontario"),
}


def _completed(conn, tmp_path, monkeypatch, ref, *, alter=None):
    buyer = seed_buyers(conn)["toronto-transit-commission"]
    item, = [r for r in confirmations.confirmations() if r.get("reference") == ref]
    if ref != "Y60-6":
        assert confirmations.fingerprint(item, []) == item["review"]
    proof, = [p for p in item["evidence"] if "completion" in p]
    name, amount, printed = COMPLETED[ref]
    assert item["awards"] == [[name, amount]]
    assert "award_date" not in item
    assert ("signed" in proof) == (ref != "A13-4")
    bidder = {
        "B3-10": "Ross Clair/Division of R.O.M. Contractors Inc.",
        "C1-26": "Dig-Con International Ltd.",
    }.get(ref, name)
    posted, address = SITES.get(ref, (None, ""))
    assert ("site" in proof) == bool(posted)
    report = ttc_review.BOARD + item["report"]
    root = tmp_path / "agencies/ttc_history"
    (root / "documents").mkdir(parents=True)
    (root / "pages").mkdir()
    body = b"%PDF-notice"
    item["sha256"] = hashlib.sha256(body).hexdigest()
    (root / "documents" / (item["sha256"] + ".pdf")).write_bytes(body)
    db.upsert_row(conn, BackgroundPdf(
        report, kind="ttc_board", sha256=item["sha256"], text=proof["notice"][1],
    ), overwrite=False)
    db.upsert_row(conn, AgencySolicitation(
        buyer, ref, proof["title"], posted_date=posted, source="ttc_board",
    ), overwrite=False)
    db.upsert_row(conn, AgencyBid(
        buyer, ref, bidder, "$1,053,756.00" if ref == "C1-26" else amount,
        source="ttc_board", status="compliant", report_url=report, hst_basis="including" if ref == "H1-13" else None,
    ), overwrite=False)
    if ref == "B3-10":
        db.upsert_row(conn, AgencyBid(
            buyer, ref, "Teperman Contracting Inc.", "$287,723.00", source="ttc_board",
            status="non_compliant", report_url=report,
        ), overwrite=False)

    if alter:
        alter(proof)
    signed = f'<dt>Date certificate signed:</dt><dd>{proof["signed"]}</dd>' if "signed" in proof else ""
    heading = "Certificates and Notices" if ref in ("A75-22", "Y60-6") else "Certificate of Completion"
    premises = address if ref == "W4-9" else proof.get("premises", "")
    owner = "Toronto Transit Commission." if ref == "W2-2" else "Toronto Transit Commission"
    text = f"""
        <meta property="og:url" content="{proof['completion']}">
        <main><h1>{heading}</h1>
        <section><h3>Publication date</h3><time>{proof['published']}</time></section>
        <section><h3>Certificate</h3><p>{escape(proof['description'])}</p>
        <dl><dt>Date substantially performed:</dt><dd>{proof['performance']}</dd>{signed}</dl></section>
        <section><h3>Participants</h3>
        <dl><dt>Name of Owner</dt><dd>{owner}</dd>
        <dt>Name of Contractor</dt><dd>{escape(printed or name)}</dd></dl></section>
        <section><h3>Location of premises</h3><div><p>{escape(address)}</p></div></section>
        <section><h3>Identification of Premises</h3><div>{escape(premises)}</div></section>
        </main>
    """
    proof["sha256"] = hashlib.sha256(text.encode()).hexdigest()
    (root / "pages" / (proof["sha256"] + ".html")).write_text(text, encoding="utf-8")
    if ref == "Y60-6":
        url = _stage_lawrence(item, report, root)
    else:
        url = proof["completion"]
        item["review"] = confirmations.fingerprint(item, [])
    monkeypatch.setattr(confirmations, "confirmations", lambda: [item])
    return buyer, report, url


@pytest.mark.parametrize("ref", COMPLETED)
def test_completed_contract_preserves_the_notice_and_bid_schedule(conn, tmp_path, monkeypatch, ref):
    _, report, certificate = _completed(conn, tmp_path, monkeypatch, ref)
    name, amount, _ = COMPLETED[ref]
    bids = list(conn.execute("SELECT * FROM agency_bid"))
    assert confirmations.import_history(conn, tmp_path) == {"agency_award": 1}
    winner, = conn.execute("""
        SELECT native_ref, supplier_name_raw, award_amount, award_amount_numeric,
               award_date, staff_report_url, report_url FROM agency_award
    """)
    assert tuple(winner) == (ref, name, amount, parse_agency_amount(amount), None, report, certificate)
    assert list(conn.execute("SELECT * FROM agency_bid")) == bids
    before = conn.total_changes
    assert confirmations.import_history(conn, tmp_path) == {"agency_award": 0}
    assert before == conn.total_changes


@pytest.mark.parametrize("ref,change", [
    ("A75-22", {"description": "Contract A7523: Traction Power Substations Equipment Installation"}),
    ("D5-18", {"description": "D5-180, Pape Station Modernization"}),
    ("D8-13", {"premises": "Contract D8-11: Structural paving at Coxwell Station"}),
    ("B3-10", {"premises": "Lansdowne Garage Demolition"}),
    ("B3-10", {"description": "Contract B3-11, Lansdowne Garage Demolition"}),
    ("S5-30", {"signed": "2000-01-01"}),
])
def test_completed_contract_rejects_other_scopes_even_if_repinned(conn, tmp_path, monkeypatch, ref, change):
    _completed(conn, tmp_path, monkeypatch, ref, alter=lambda proof: proof.update(change))
    before = conn.total_changes
    with pytest.raises(ValueError):
        confirmations.import_history(conn, tmp_path)
    assert before == conn.total_changes


def test_woodbine_contract_prefix_does_not_hide_an_existing_heading(conn, tmp_path, monkeypatch):
    buyer, _, _ = _completed(conn, tmp_path, monkeypatch, "CONTRACT DC9-2")
    db.upsert_row(conn, AgencySolicitation(buyer, "DC9-2", "Woodbine Beach", source="ttc_board"), overwrite=False)
    with pytest.raises(ValueError):
        confirmations.import_history(conn, tmp_path)
    assert not conn.execute("SELECT 1 FROM agency_award").fetchone()


def _stage_lawrence(item, report, root):
    page, _, article = item["evidence"]
    assert page["meeting_date"] == "2012-06-29" and page["paragraphs"] == 5
    parts = [
        page["heading"], "Review the bid", "Carried", "Adopt as amended", "Carried",
    ]
    minutes = ('<title>Board Meeting - June 29, 2012</title>'
               f'<a href="{escape(report)}">Report</a>'
               + "".join(f"<p>{escape(p)}</p>" for p in parts))
    (root / "pages" / (page["archive"] + ".html")).write_text(minutes, encoding="utf-8")
    article_body = f"""
        <link rel="canonical" href="{article['article']}">
        <main><h1>Lawrence Station upgrades</h1>
        <time datetime="2013-02-11">February 11, 2013</time>
        <figcaption>More fire ventilation at Lawrence Station.
        The project was awarded to Walsh Construction Company Canada.</figcaption></main>
    """
    _stage_article(root, item, article_body)
    assert list(confirmations.articles([item])) == [
        (article["article"], f"pages/{article['sha256']}.html", article["sha256"]),
    ]
    return ttc_minutes.ARCHIVE + page["page"]


def _stage_article(root, item, text):
    page, _, article = item["evidence"]
    article["sha256"] = hashlib.sha256(text.encode()).hexdigest()
    (root / "pages" / (article["sha256"] + ".html")).write_text(text, encoding="utf-8")
    item["review"] = confirmations.fingerprint(item, [
        page["heading"] + " Review the bid Carried Adopt as amended Carried",
    ])


@pytest.mark.parametrize("change", [
    "vote", "review", "work", "contractor", "site", "article", "missing", "page", "premature",
])
def test_lawrence_requires_both_motions_and_independent_contractor_identification(
    conn, tmp_path, monkeypatch, change,
):
    _completed(conn, tmp_path, monkeypatch, "Y60-6")
    item, = confirmations.confirmations()
    page, certificate, article = item["evidence"]
    root = tmp_path / "agencies/ttc_history"
    minutes = root / "pages" / (page["archive"] + ".html")
    notice = root / "pages" / (article["sha256"] + ".html")
    if change == "vote":
        minutes.write_text(minutes.read_text().replace("Adopt as amended", "Withdrawn"))
    elif change == "review":
        minutes.write_text(minutes.read_text().replace("Review the bid", "Vote only"))
    elif change == "article":
        notice.write_text(notice.read_text() + "<!-- changed -->")
    elif change == "missing":
        notice.unlink()
    elif change == "page":
        item["evidence"] = [certificate]
        item["review"] = confirmations.fingerprint(item, [])
    else:
        original, replacement = {
            "contractor": ("Walsh Construction Company Canada", "Walsh Canada Company Canada"),
            "site": ("Lawrence Station", "Lawrence West Station"),
            "work": ("fire ventilation", "track installation"),
            "premature": ("2013-02-11", "2012-06-12"),
        }[change]
        if change == "premature":
            article["published"] = replacement
        _stage_article(root, item, notice.read_text().replace(original, replacement))
    before = conn.total_changes
    with pytest.raises((ValueError, FileNotFoundError)):
        confirmations.import_history(conn, tmp_path)
    assert before == conn.total_changes


_CANADIAN_LP = "OHL Construction Canada and Fomento de Construcciones y Contratas Canada Limited Partnership"
_SPANISH_JV = "Obrascon Huarte Lain, S.A. (OHL, SA) and FCC Construccion, S.A. Joint Venture"


@pytest.fixture
def highway(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["toronto-transit-commission"]
    item, = [i for i in confirmations.confirmations() if i.get("reference") == "A35-26"]
    assert confirmations.fingerprint(item, []) == item["review"]
    assert item["awards"] == [[_CANADIAN_LP, "$404,387,479.00"]]
    assert "bidders" not in item and "award_date" not in item
    first, second, certificate = item["evidence"]
    assert first["contractor"] == certificate["contractor"] == _CANADIAN_LP
    assert first["pdf"].startswith("2017/May-18/") and second["pdf"].startswith("2017/December-11/")
    root = tmp_path / "agencies/ttc_history"
    (root / "documents").mkdir(parents=True)
    (root / "pages").mkdir()
    report = ttc_review.BOARD + item["report"]
    for source in (item, first, second):
        path = source.get("pdf") or source["report"]
        body = b"%PDF-notice " + path.encode()
        source["sha256"] = hashlib.sha256(body).hexdigest()
        (root / "documents" / (source["sha256"] + ".pdf")).write_bytes(body)
        notice = item["execution"]["notice"] if source is item else source["notice"]
        db.upsert_row(conn, BackgroundPdf(
            ttc_review.BOARD + path, kind=source.get("kind", "ttc_board"), sha256=source["sha256"], text=notice[1],
        ), overwrite=False)
    text = f"""
        <meta property="og:url" content="{certificate['completion']}">
        <main><h1>Certificates and Notices</h1>
        <section><h3>Publication date</h3><time>2017-09-06</time></section>
        <section><h3>Certificate</h3>
        <p>Toronto York Spadina Subway Extension A35-26 Highway 407 Station and Northern Tunnels</p>
        <dl><dt>Date substantially performed:</dt><dd>2017-08-15</dd>
        <dt>Date certificate signed:</dt><dd>2017-08-22</dd></dl></section>
        <section><h3>Participants</h3>
        <dl><dt>Name of Owner</dt><dd>Toronto Transit Commission</dd>
        <dt>Name of Contractor</dt><dd>{_CANADIAN_LP}</dd></dl></section></main>
    """
    certificate["sha256"] = hashlib.sha256(text.encode()).hexdigest()
    (root / "pages" / (certificate["sha256"] + ".html")).write_text(text, encoding="utf-8")
    db.upsert_row(conn, AgencySolicitation(
        buyer, "A35-26", certificate["title"], posted_date="2010-09-10", source="ttc_board",
    ), overwrite=False)
    for bidder, price in [
        (_SPANISH_JV, "$404,387,479.00"),
        ("Dragados Canada Inc. and Ellis Don Civil Ltd., Joint Venture", "$409,870,000.00"),
        ("Toronto Spadina Constructors", "$459,721,977.00"),
    ]:
        db.upsert_row(conn, AgencyBid(
            buyer, "A35-26", bidder, price, source="ttc_board", status="compliant", report_url=report,
            hst_basis="including" if bidder == _SPANISH_JV else None, result_stage="Board report",
        ), overwrite=False)
    item["review"] = confirmations.fingerprint(item, [])
    monkeypatch.setattr(confirmations, "confirmations", lambda: [item])
    return item, buyer


def test_highway_awards_the_documented_contract_without_turning_the_bidder_into_the_lp(conn, highway, tmp_path):
    item, _ = highway
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert confirmations.import_history(conn, tmp_path) == {"agency_award": 1}
    build_supplier_dimension(conn)
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    award, = conn.execute("SELECT * FROM agency_award")
    assert (award["native_ref"], award["supplier_name_raw"], award["award_amount_numeric"], award["award_date"]) == (
        "A35-26", _CANADIAN_LP, 404387479.0, None,
    )
    assert award["supplier_id"] and award["supplier_id"] not in {b["supplier_id"] for b in bids}
    assert award["report_url"] == ttc_review.BOARD + item["evidence"][0]["pdf"]
    assert award["staff_report_url"] == ttc_review.BOARD + item["report"]
    before = conn.total_changes
    assert confirmations.import_history(conn, tmp_path) == {"agency_award": 0}
    assert before == conn.total_changes


@pytest.mark.parametrize("change", [
    "assignment", "alias", "winner", "missing bidder", "tax", "site", "notice", "first history",
    "second history", "certificate", "date", "prior award", "duplicate", "supplier merge",
])
def test_highway_requires_independent_histories_and_distinct_parties(conn, highway, tmp_path, change):
    item, buyer = highway
    if change == "assignment":
        item["awards"][0][0] = _SPANISH_JV
    elif change == "alias":
        item["bidders"] = [_SPANISH_JV]
    elif change == "winner":
        conn.execute("UPDATE agency_bid SET status='awarded' WHERE bidder_name_raw=?", (_SPANISH_JV,))
    elif change == "missing bidder":
        conn.execute("DELETE FROM agency_bid WHERE bidder_name_raw='Toronto Spadina Constructors'")
    elif change == "tax":
        conn.execute("UPDATE agency_bid SET hst_basis=NULL")
    elif change == "site":
        conn.execute("UPDATE agency_solicitation SET title='Highway 407 Station fit-out'")
    elif change in ("notice", "first history", "second history"):
        index = ("notice", "first history", "second history").index(change)
        held = [item, *item["evidence"]][index]
        conn.execute("UPDATE background_pdf SET text='Omitted' WHERE sha256=?", (held["sha256"],))
    elif change == "certificate":
        item["evidence"].pop()
    elif change == "date":
        item["award_date"] = "2011-02-02"
    elif change == "supplier merge":
        confirmations.import_history(conn, tmp_path)
        build_supplier_dimension(conn)
        conn.execute("UPDATE agency_award SET supplier_id=(SELECT supplier_id FROM agency_bid LIMIT 1)")
    else:
        ref = "A35-26" if change == "prior award" else "other reference"
        db.upsert_row(conn, AgencyAward(buyer, ref, _SPANISH_JV, "$404,387,479.00", source="ttc_board"),
                      overwrite=False)
    item["review"] = confirmations.fingerprint(item, [])
    before = conn.total_changes
    with pytest.raises(ValueError):
        confirmations.import_history(conn, tmp_path)
    assert before == conn.total_changes


@pytest.mark.parametrize("ref,other_work", [
    ("W4-9", "Islington Station bus transfer facility structural rehabilitation"),
    ("F35-3", "Queensway Bus Garage paving and culvert replacement"),
    ("W2-2", "Key Station Accessibility – Jane Station"),
    ("C1-26", "Wilson Garage – Traffic Separation and Parking Modifications"),
    ("C1-26", "Wilson Bus Garage – Drainage Modifications"),
    ("H1-13", "Malvern Garage On-Grade Paving Rehabilitation"),
])
def test_numberless_record_must_distinguish_the_other_work(conn, tmp_path, monkeypatch, ref, other_work):
    _completed(conn, tmp_path, monkeypatch, ref, alter=lambda p: p.update(description=other_work))
    before = conn.total_changes
    with pytest.raises(ValueError):
        confirmations.import_history(conn, tmp_path)
    assert conn.total_changes == before


@pytest.mark.parametrize("ref", SITES)
@pytest.mark.parametrize("record", ["board", "listing"])
def test_numberless_record_fails_on_a_competing_call(conn, tmp_path, monkeypatch, ref, record):
    buyer, _, _ = _completed(conn, tmp_path, monkeypatch, ref)
    title, = conn.execute("SELECT title FROM agency_solicitation").fetchone()
    title = title.replace(ref, "OTHER").replace("-", " ").upper()
    if record == "listing":
        row = PortalListing(buyer, "https://www.merx.com/other", title=title, source="merx")
    else:
        row = AgencySolicitation(buyer, "OTHER", title, source="ttc_board")
    db.upsert_row(conn, row, overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError):
        confirmations.import_history(conn, tmp_path)
    assert conn.total_changes == before


@pytest.mark.parametrize("ref,change", [
    ("W4-9", "station"), ("W2-2", "posted"), ("F35-3", "address"), ("H1-13", "tax"),
    ("C1-26", "traffic"), ("C1-26", "earlier"), ("H1-13", "another contract"),
])
def test_numberless_record_requires_the_right_site_time_and_basis(conn, tmp_path, monkeypatch, ref, change):
    def alter(proof):
        if change == "address":
            proof["site"]["address"] = "Queensway Bus Garage"
        elif change == "station":
            proof["site"]["premises"] = ["Islington Station", "Islington West Station"]
        elif change == "earlier":
            proof["performance"] = "2006-12-01"
        elif change == "another contract":
            proof["description"] += " Contract H1-14"
    _completed(conn, tmp_path, monkeypatch, ref, alter=alter)
    if change == "posted":
        conn.execute("UPDATE agency_solicitation SET posted_date='2004-03-01'")
    elif change == "tax":
        conn.execute("UPDATE agency_bid SET hst_basis='excluding'")
    elif change == "traffic":
        conn.execute("UPDATE agency_bid SET bidder_name_raw='NEI Construction Corp.'")
    before = conn.total_changes
    with pytest.raises(ValueError):
        confirmations.import_history(conn, tmp_path)
    assert conn.total_changes == before


@pytest.mark.parametrize("change", ["request", "alias award", "portal", "date", "certificate number"])
def test_site_match_requires_a_distinct_delegated_award(conn, tmp_path, monkeypatch, change):
    buyer, report, _ = _completed(conn, tmp_path, monkeypatch, "C1-26")
    item, = confirmations.confirmations()
    site, = item["evidence"]
    if change == "request":
        site["notice"][1] = site["notice"][1].replace(
            "Commission receive the notice of award of Chair", "Commission approve the recommendation of Chair",
        )
        conn.execute("UPDATE background_pdf SET text=? WHERE url=?", (site["notice"][1], report))
    elif change == "alias award":
        db.upsert_row(conn, AgencyAward(
            buyer, "OTHER", "Dig-Con International", "$1,053,756.00", source="merx",
        ), overwrite=False)
    elif change == "portal":
        conn.execute("UPDATE agency_solicitation SET portal_url='https://www.merx.com/other'")
    elif change == "date":
        site["site"]["meeting_date"] = "2007-09-20"
    else:
        page = tmp_path / "agencies/ttc_history/pages" / (site["sha256"] + ".html")
        body = page.read_bytes().replace(b"<div></div>", b"<div>Contract C1-20</div>")
        site["sha256"] = hashlib.sha256(body).hexdigest()
        page.with_name(site["sha256"] + ".html").write_bytes(body)
    item["review"] = confirmations.fingerprint(item, [])
    before = conn.total_changes
    with pytest.raises(ValueError):
        confirmations.import_history(conn, tmp_path)
    assert conn.total_changes == before


@pytest.fixture
def finch(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["toronto-transit-commission"]
    root = tmp_path / "agencies/ttc_history/documents"
    root.mkdir(parents=True)
    item, = [i for i in confirmations.confirmations() if i.get("reference") == "A35-19"]
    schedule, minutes = item["evidence"]
    early = item["early_work"]
    notice, scope = early["notice"][1], early["scope"][1]
    for doc, text in [
        (item, notice + "\n" + scope),
        (schedule, schedule["schedule"][1]),
        (minutes, "\f" * 9 + notice + " RECEIVED"),
    ]:
        url = ttc_review.BOARD + (doc.get("pdf") or doc["report"])
        body = b"%PDF-test " + url.encode()
        doc["sha256"] = hashlib.sha256(body).hexdigest()
        (root / (doc["sha256"] + ".pdf")).write_bytes(body)
        db.upsert_row(conn, BackgroundPdf(
            url, sha256=doc["sha256"], kind=doc.get("kind", "ttc_board"), text=text,
        ), overwrite=False)
    ref = "A35-19"
    report = ttc_review.BOARD + item["report"]
    db.upsert_row(conn, AgencySolicitation(
        buyer, ref, early["title"], posted_date="2010-04-22", source="ttc_board",
    ), overwrite=False)
    for name, amount in [
        ("VARCON Construction Corporation", "$12,469,413.00"),
        ("Clearway Construction Inc.", "$17,995,000.00"),
        ("Drainstar Contracting Ltd.", "$22,961,000.00"),
    ]:
        db.upsert_row(conn, AgencyBid(
            buyer, ref, name, amount, source="ttc_board", report_url=report,
            status="compliant", result_stage="Board report",
        ), overwrite=False)
    item["review"] = confirmations.fingerprint(item, [])
    monkeypatch.setattr(confirmations, "confirmations", lambda: [item])
    return buyer, item


def test_finch_early_work_separate_from_station_and_other_utilities(conn, tmp_path, finch):
    buyer, item = finch
    for ref, title in [
        ("A27-1", "Toronto-York Spadina Subway Extension, Finch West Station, Contract A27-1"),
        ("fire", "Construction and relocation of Fire Hall No. 141 at Finch West Station"),
        ("bridge", "Highway 407 Station bridge and utilities relocation"),
    ]:
        db.upsert_row(conn, AgencySolicitation(buyer, ref, title, source="ttc_board"), overwrite=False)
    before = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert confirmations.import_history(conn, tmp_path) == {"agency_award": 1}
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == before
    award, = conn.execute("""
        SELECT native_ref,supplier_name_raw,award_amount_numeric,award_date,report_url,staff_report_url
        FROM agency_award
    """)
    assert tuple(award) == (
        "A35-19", "VARCON Construction Corporation", 12469413, None,
        ttc_review.BOARD + "2010/July-14/Reports/TYSSE_Major_Contract.pdf", ttc_review.BOARD + item["report"],
    )
    changed, = conn.execute("SELECT native_ref FROM agency_solicitation WHERE status='awarded'")
    assert changed[0] == "A35-19"
    count = conn.total_changes
    assert confirmations.import_history(conn, tmp_path) == {"agency_award": 0}
    assert conn.total_changes == count


@pytest.mark.parametrize("case", [
    "pending", "no delegation", "other work", "schedule", "different report", "missing receipt",
    "conflicting posting", "changed supplier", "missing bidder", "another bid", "other award",
    "same work", "same road", "portal", "same number", "wrong project", "inferred date",
])
def test_finch_requires_distinct_awarded_scope_and_notice(conn, tmp_path, finch, case):
    buyer, item = finch
    decision, minutes = item["evidence"]
    proof = item["early_work"]
    if case == "pending":
        conn.execute("UPDATE background_pdf SET http_status=429 WHERE kind='ttc_archive_document'")
    elif case in ("no delegation", "other work", "schedule", "missing receipt"):
        key, old, new = {
            "no delegation": ("notice", "authorizing the award of", "recommending"),
            "other work": ("scope", "Tangiers Road", "York Street"),
            "schedule": ("schedule", "have been awarded", "will be tendered"),
            "missing receipt": ("receipt", "RECEIVED", "DEFERRED"),
        }[case]
        conn.execute("UPDATE background_pdf SET text=replace(text,?,?)", (old, new))
        if key != "receipt":
            quote = (decision if key == "schedule" else proof)[key]
            quote[1] = quote[1].replace(old, new)
    elif case == "different report":
        (tmp_path / "agencies/ttc_history/documents" / (decision["sha256"] + ".pdf")).write_bytes(b"%PDF-other")
    elif case == "conflicting posting":
        conn.execute("UPDATE agency_solicitation SET posted_date='2010-05-01'")
    elif case == "changed supplier":
        conn.execute("UPDATE agency_bid SET bidder_name_raw='Other' WHERE bid_price_numeric=17995000")
    elif case == "missing bidder":
        conn.execute("DELETE FROM agency_bid WHERE bid_price_numeric=22961000")
    elif case == "another bid":
        db.upsert_row(conn, AgencyBid(
            buyer, "other reference", "Other", report_url=ttc_review.BOARD + item["report"], source="ttc_board",
        ), overwrite=False)
    elif case == "other award":
        db.upsert_row(conn, AgencyAward(
            buyer, "other reference", "VARCON", "$12,469,413", source="merx",
        ), overwrite=False)
    elif case in ("same work", "same road"):
        title = "Finch West station utilities relocation" if case == "same work" else "Tangiers Rd extension"
        db.upsert_row(conn, AgencySolicitation(buyer, "another", title, source="ttc_board"), overwrite=False)
    elif case in ("portal", "same number"):
        db.upsert_row(conn, PortalListing(
            buyer, "https://www.merx.com/other", native_ref="A35-19" if case == "same number" else None,
            title="Utility work at FINCH WEST Station" if case == "portal" else None, source="merx",
        ), overwrite=False)
    elif case == "wrong project":
        conn.execute("UPDATE agency_solicitation SET title='Different project'")
    else:
        item["award_date"] = "2010-07-14"
    item["review"] = confirmations.fingerprint(item, [])
    before = conn.total_changes
    with pytest.raises(ValueError):
        confirmations.import_history(conn, tmp_path)
    assert conn.total_changes == before


@pytest.mark.parametrize("change", [
    "extra_bus", "pending_price", "delegation", "other_name", "before", "later", "split", "different_call", "short",
])
def test_hybrid_conversion_rejects_wrong_price_or_authority_before_any_writes(conn, staged, change):
    item = next(i for i in confirmations.confirmations() if i.get("reference") == "P32PL17757")
    name = item["awards"][0][0]
    buyer, = conn.execute("SELECT id FROM buyer WHERE slug='toronto-transit-commission'").fetchone()
    if change == "extra_bus":
        item["hybrid_change"][1] = 55
    elif change == "pending_price":
        item["hybrid_change"][2] = "$295,000"
    elif change == "delegation":
        item["evidence"][-2]["kind"] = "ttc_archive_decision"
    elif change == "other_name":
        item["awards"][0][0] = "Another firm"
    elif change in ("before", "later"):
        proof = item["evidence"][-3 if change == "before" else -1]
        conn.execute("UPDATE background_pdf SET text='' WHERE sha256=?", (proof["sha256"],))
    else:
        ref = item["reference"] if change == "split" else "C32PL17757"
        if change == "short":
            name = "Nova Bus Inc."
        db.upsert_row(conn, AgencyAward(buyer, ref, name, "$15,900,000",
                                        report_url="different", source="other"), overwrite=False)
    item["review"] = confirmations.fingerprint(item, [])
    before = conn.total_changes
    with pytest.raises(ValueError):
        confirmations.import_history(conn, staged)
    assert conn.total_changes == before

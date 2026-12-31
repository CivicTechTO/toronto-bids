"""TTC archive evidence must support both the submitted bids and the final action."""

import datetime
import hashlib
from html import escape

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.linking.agency_portal import reviewed_links
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf, PortalListing
from toronto_bids.sources import council, ttc_confirmations, ttc_submissions
from toronto_bids.store import db


def _roster_minutes(proof):
    text = "<html><head><title>Board Meeting - August 30, 2006</title></head><body>"
    text += "".join(f"<p>{escape(line)}</p>" for line in proof["motion"])
    return (text + "</body></html>").encode()


@pytest.fixture
def staged(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["toronto-transit-commission"]
    reports = ttc_submissions.reports()
    root = tmp_path / "agencies/ttc_history"
    (root / "documents").mkdir(parents=True)
    (root / "pages").mkdir()
    meetings = {report["decision"][0]: _roster_minutes(report["original_roster"])
                for report in reports if "original_roster" in report}

    def add_minutes(doc, date, lines, staff=None):
        day = datetime.date.fromisoformat(date)
        heading = f"<html><head><title>Board Meeting - {day:%B} {day.day}, {day.year}</title></head><body>"
        page = meetings.get(doc[0], (heading + "</body></html>").encode())
        part = f'<a href="{escape(staff)}">Staff</a>' if staff else ""
        part += "".join(f"<p>{escape(line)}</p>" for line in lines)
        meetings[doc[0]] = page.replace(b"</body>", part.encode() + b"</body>")

    for report in reports:
        for field in ("medical", "salt", "refurbishment"):
            if field in report:
                staff = None if field == "refurbishment" else report["staff"][0]
                add_minutes(report["decision"], report["date"], report[field]["motion"], staff)
        if "propulsion" in report:
            meeting, clause, _ = report["related"]
            proof = report["propulsion"]
            add_minutes(meeting, proof["conditional"], proof["motion"], report["staff"][0])
            meetings[clause[0]] = (
                "19 Request for City Council Funding Approval - CLRV Life Extension Program Contract Commitments "
                "This Clause, as amended, was adopted by City Council.\f"
                "commitment of $35,505,000 on project CTT050 for the purchase of 102 car-sets of three major "
                "vehicle systems (Propulsion Control, Air Conditioning, Low Voltage Power Supply)\f\f\f"
                "The RFP for propulsion control closed on March 17, 2005. The lowest compliant bid was "
                "for the two prototype units in the amount of $8,784,000 ($4,392,000/unit). "
                "The only commercially compliant vendor entered negotiations."
            ).encode()
        if "salt" in report:
            clause, = report["related"]
            title = report["salt"]["recommendation"][1].split("“")[1].split("”")[0]
            body = (
                f"29 Request for Quotation (RFQ) 6619-05-3277 - {title.replace('(3 years)', '(Three Years)')} "
                "City Council on September 28, 29 and 30, 2005, adopted this Clause without amendment.\f"
                "RFQ 6619-05-3277, supply to be awarded to The Canadian Salt Company Limited in the total amount of "
                "$38,143,804.19 including all charges and applicable taxes. The RFQ closed and the price was "
                "read out at the public opening on July 25, 2005."
            )
            meetings[clause[0]] = body.encode()
            monkeypatch.setattr(council, "validate_pdf_file", lambda path, **options: path.read_text())
        if "works_vote" in report:
            proof = report["works_vote"]
            add_minutes(report["decision"], report["date"], [*proof["motion"], proof.get("highlight", "")],
                        report["staff"][0])
            add_minutes(report["related"][0], proof["confirmed"], proof["adoption"])
    for report in reports:
        docs = [report["staff"], *report.get("related", [])]
        if "review" in report:
            assert report["review"] == ttc_confirmations.fingerprint(report, [])
        if "decision" in report:
            docs.append(report["decision"])
        for doc in docs:
            url, _, kind = doc
            body = meetings.get(url, url.encode())
            doc[1] = hashlib.sha256(body).hexdigest()
            if kind == "inline":
                (root / "pages" / (doc[1] + ".html")).write_bytes(body)
            else:
                (root / "documents" / (doc[1] + ".pdf")).write_bytes(body)
                if kind != "city_clause":
                    db.upsert_row(conn, BackgroundPdf(url, kind=kind, sha256=doc[1]), overwrite=False)
    for report in reports:
        if "capacity" in report or "fleet" in report:
            docs = [report["staff"], report["decision"], *report["related"]]
            evidence = report["fleet_evidence"] if "fleet" in report else report["capacity"]["evidence"]
            for doc, excerpts in zip(docs, evidence, strict=True):
                pages = [""] * max(page for page, _ in excerpts)
                for page, quote in excerpts:
                    pages[page - 1] += " " + quote
                conn.execute("UPDATE background_pdf SET text=? WHERE url=?", ("\f".join(pages), doc[0]))
        if report.get("recess"):
            pages = [""] * 8
            pages[4] = "All contracts were approved by the Chief Executive Officer"
            for page, title in [(7, "Awards"), (8, "Amendments")]:
                lines = [""] * 62
                lines[0] = "Summary of Contract " + title
                for call in report["calls"]:
                    if call["lines"][0] == page:
                        day = datetime.date.fromisoformat(call["approved"]).strftime("%B %d, %Y")
                        suppliers = " ".join(" ".join(award) for award in call["awards"])
                        bid = "only compliant bid received" if call["bids"] else ""
                        lines[call["lines"][1] - 1] = " ".join([call["reference"], call["total"], day, suppliers, bid])
                pages[page - 1] = "\n".join(lines)
            conn.execute("UPDATE background_pdf SET text=? WHERE url=?", ("\f".join(pages), report["staff"][0]))
        for call in report["calls"]:
            if "review" in report:
                report["review"] = ttc_confirmations.fingerprint(report, [])
            if "qualification" in report:
                page, quote = report["qualification"]["evidence"]
                conn.execute("UPDATE background_pdf SET text=? WHERE url=?",
                             ("\f" * (page - 1) + quote, report["staff"][0]))
            if "cancellation" in report or "prior" in call:
                page, quote = report["cancellation"] if "cancellation" in report else call["prior"]["evidence"]
                if "original_round" in report:
                    later, outcome = report["original_round"]
                    quote += "\f" * (later - page) + outcome
                conn.execute("UPDATE background_pdf SET text=? WHERE url=?",
                             ("\f" * (page - 1) + quote, report["staff"][0]))
            if "propulsion" in report:
                proof = report["propulsion"]
                for doc, fields in [
                    (report["staff"], ["recommendation", "response", "selection", "negotiation", "options", "terms"]),
                    (report["decision"], ["award"]),
                    (report["related"][2], ["stopped"]),
                ]:
                    pages = [""] * 4
                    for key in fields:
                        page, quote = proof[key]
                        pages[page - 1] += " " + quote
                    conn.execute("UPDATE background_pdf SET text=? WHERE url=?", ("\f".join(pages), doc[0]))
            if "refurbishment" in report:
                page, quote = report["refurbishment"]["cancellation"]
                conn.execute("UPDATE background_pdf SET text=? WHERE url=?",
                             ("\f" * (page - 1) + quote, report["staff"][0]))
            if "salt" in report or "medical" in report:
                pages = [""] * 4
                kind = "salt" if "salt" in report else "medical"
                keys = ("recommendation", "shared", "allowance") if kind == "salt" else (
                    "vote", "original", "contract", "performance", "extension",
                )
                for key in (*keys, "table"):
                    page, quote = report[kind][key]
                    pages[page - 1] += " " + quote
                conn.execute("UPDATE background_pdf SET text=? WHERE url=?", ("\f".join(pages), report["staff"][0]))
            if "works_vote" in report:
                proof = report["works_vote"]
                text = proof["recommendation"][1] + "\f\f" + proof["table"][1]
                conn.execute("UPDATE background_pdf SET text=? WHERE url=?", (text, report["staff"][0]))
                if "policy" in proof:
                    page, quote = proof["policy"]
                    conn.execute("UPDATE background_pdf SET text=? WHERE url=?",
                                 ("\f" * (page - 1) + quote, report["related"][1][0]))
            if "completion" in report:
                proof = report["completion"]
                for document, fields in [
                    (report["staff"], ["summary", "scope", "procedure", "reduced", "table"]),
                    (report["decision"], ["approval"]),
                    (report["related"][0], ["motion", "day"]),
                ]:
                    pages = [""] * 5
                    for key in fields:
                        page, quote = proof[key]
                        pages[page - 1] += " " + quote
                    conn.execute("UPDATE background_pdf SET text=? WHERE url=?", ("\f".join(pages), document[0]))
            if "benefits" in report:
                proof = report["benefits"]
                for document, fields in [
                    (report["staff"], ["scope", "offers", "failed", "projections", "declines"]),
                    (report["decision"], ["approval", "options"]),
                    (report["related"][0], ["incumbents", "contracts"]),
                ]:
                    pages = [""] * 8
                    for key in fields:
                        passages = proof[key] if key == "projections" else [proof[key]]
                        for page, quote in passages:
                            pages[page - 1] += " " + quote
                    conn.execute("UPDATE background_pdf SET text=? WHERE url=?", ("\f".join(pages), document[0]))
            if "original_roster" in report:
                proof = report["original_roster"]
                pages = [""] * 4
                for key in ("original", "table"):
                    page, quote = proof[key]
                    pages[page - 1] += " " + quote
                conn.execute("UPDATE background_pdf SET text=? WHERE url=?",
                             ("\f".join(pages), report["staff"][0]))
            if "roster" in report:
                proof = report["roster"]
                pages = [""] * 11
                for key in ("joint", "terms", "timeline", "rejections", "categories"):
                    page, quote = proof[key]
                    pages[page - 1] += " " + quote
                # Only Appendix C has two columns. Simulate extraction in row order.
                names = [n for n, status in call["bids"] if status == "compliant"]
                pairs = zip(names[:23], names[23:], strict=True)
                pages[9] = "COMPLIANT RESPONSES " + " ".join(a + " " + b for a, b in pairs)
                conn.execute("UPDATE background_pdf SET text=? WHERE url=?", ("\f".join(pages), report["staff"][0]))
                amounts = " ".join(f"{n} {p}" for n, p, _ in call["awards"])
                vote = proof["approval"][1] + " " + amounts + " Total Upset Limit Amount all Contracts $60,000,000"
                conn.execute("UPDATE background_pdf SET text=? WHERE url=?", (vote, report["decision"][0]))
            if "history" in report:
                pages = [""] * max(page for page, _ in report["history"])
                for page, quote in report["history"]:
                    pages[page - 1] += " " + quote
                conn.execute("UPDATE background_pdf SET text=? WHERE url=?",
                             ("\f".join(pages), report["decision"][0]))
            for doc, (page, quote) in zip(report.get("related", []), report.get("corroboration", [])):
                conn.execute("UPDATE background_pdf SET text=? WHERE url=?", ("\f" * (page - 1) + quote, doc[0]))
            if "earlier_contract" in call:
                for doc, (page, quote) in zip((report["staff"], report["decision"]), call["earlier_contract"], strict=True):
                    old, = conn.execute("SELECT text FROM background_pdf WHERE url=?", (doc[0],)).fetchone()
                    pages = (old or "").split("\f")
                    pages.extend([""] * (page - len(pages)))
                    pages[page - 1] += " " + quote
                    conn.execute("UPDATE background_pdf SET text=? WHERE url=?", ("\f".join(pages), doc[0]))
            if "confirmation" in call:
                sources = [report["decision"], *report["related"]]
                for doc, (page, quote) in zip(sources, call["confirmation"], strict=True):
                    conn.execute("UPDATE background_pdf SET text=? WHERE url=?", ("\f" * (page - 1) + quote, doc[0]))
            if "delegated" in call:
                proof = call["delegated"]
                minutes, later = report["related"]
                for doc, parts in [
                    (report["staff"], [proof["submissions"]]),
                    (minutes, [proof["authority"]]),
                    (later, [proof["contractors"]]),
                    (report["decision"], [proof["award"], proof["limits"]]),
                ]:
                    pages = [""] * max(page for page, _ in parts)
                    for page, quote in parts:
                        pages[page - 1] = quote
                    conn.execute("UPDATE background_pdf SET text=? WHERE url=?", ("\f".join(pages), doc[0]))
    conn.commit()
    monkeypatch.setattr(ttc_submissions, "reports", lambda: reports)
    return buyer


def rows(conn, query):
    return list(map(tuple, conn.execute(query)))


def test_archive_decisions_do_not_turn_recommendations_or_options_into_bids(conn, staged, tmp_path):
    result = ttc_submissions.import_history(conn, tmp_path)
    assert result == {"agency_solicitation": 259, "agency_bid": 1549, "agency_award": 499, "portal_links": 0}
    assert rows(conn, "SELECT count(bid_price_numeric),count(DISTINCT native_ref) FROM agency_bid") == [(988, 248)]
    assert rows(conn, "SELECT count(*) FROM agency_bid WHERE status='no_bid' AND bid_price IS NULL") == [(89,)]
    assert rows(conn, """SELECT bid_price_numeric,award_amount_numeric FROM agency_bid b
                       JOIN agency_award USING(native_ref) WHERE native_ref IN ('A70-14','A70-18')
                       AND bidder_name_raw LIKE 'Thales%' ORDER BY native_ref""") == [
        (15683989.81, 11755189.81), (11324846.44, 24354732.44),
    ]
    assert rows(conn, """SELECT bid_price_numeric,hst_basis,price_header,award_amount_numeric FROM agency_bid b
                       JOIN agency_award USING(native_ref) WHERE b.report_url LIKE '%/2022/July-14/16_%'
                       AND bidder_name_raw LIKE 'City View%'""") == [
        (5399875.64, "including", "Total Quoted Value for 103 Engines (including HST)", 6182889.37),
    ]
    assert rows(conn, "SELECT count(*) FROM agency_award WHERE native_ref='A35-17'") == [(1,)]
    assert rows(conn, """SELECT supplier_name_raw,award_date,award_amount_numeric FROM agency_award
                       WHERE native_ref='DC9-4'""") == [
        ("Aecon Buildings, a division of Aecon Construction Group Inc.", "2013-11-18", 19682340.0),
    ]
    assert rows(conn, "SELECT count(*),count(bid_price) FROM agency_bid WHERE native_ref='C25PW15793'") == [(7, 0)]
    assert rows(conn, """SELECT award_date, count(*) FROM agency_award
                       WHERE native_ref='P34PZ13766' AND report_url LIKE '%/May_28/%'
                       AND staff_report_url LIKE '%/April-30/%' GROUP BY award_date""") == [("2014-05-28", 2)]
    build_supplier_dimension(conn)
    before = conn.total_changes
    assert not any(ttc_submissions.import_history(conn, tmp_path).values())
    assert conn.total_changes == before


def test_parts_and_benefit_categories_preserve_repeated_suppliers(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT lot,count(*) FROM agency_bid WHERE native_ref='3518771019'
                       GROUP BY lot ORDER BY lot""") == [
        ("Category A", 3), ("Category B", 2), ("Category C", 3), ("Category D", 4), ("Category E", 4),
    ]
    assert rows(conn, """SELECT lot,award_amount_numeric FROM agency_award
                       WHERE native_ref='3518771019' ORDER BY lot""") == [
        ("Categories A and E", 18500000), ("Categories B and C", 40360000), ("Category D", 7790000),
    ]
    assert rows(conn, """SELECT lot,bid_price_numeric FROM agency_bid
                       WHERE native_ref='M1-115' AND bidder_name_raw LIKE 'Black%' ORDER BY lot""") == [
        ("M1-94 and M35-2", 36725000), ("M60-78", 4842050),
    ]
    assert rows(conn, """SELECT count(*),count(DISTINCT lot) FROM agency_bid
                       WHERE bidder_name_raw='M. F. Wirth Rail Corporation'""") == [(3, 3)]
    # Later histories itemize medical approvals, tunnel amendments and two
    # Bloor-Yonge changes without separate votes. Pin those exact rows.
    capacity, = [item["staff"][0] for item in ttc_submissions.reports() if "capacity" in item]
    history, = [item["staff"][0] for item in ttc_submissions.reports() if "medical" in item]
    changes, = [item["related"][0][0] for item in ttc_submissions.reports() if "tunnel_changes" in item]
    # The CEO's dated approvals are itemized in the December 2022 register.
    # Require all 21, and keep every other exception pinned separately.
    register, = [item["staff"][0] for item in ttc_submissions.reports() if item.get("recess")]
    assert conn.execute("SELECT count(*) FROM agency_award WHERE report_url=? AND staff_report_url IS NULL",
                        (register,)).fetchone()[0] == 21
    assert list(map(tuple, conn.execute("""
        SELECT native_ref,report_url,staff_report_url,supplier_name_raw,award_amount,award_date
        FROM agency_award WHERE (report_url IS NULL OR staff_report_url IS NULL OR report_url=staff_report_url)
          AND report_url IS NOT ?
        ORDER BY award_amount_numeric
    """, (register,)))) == [
        (history, history, None, "MDS Executive Health Services", "$30,000", None),
        ("FE85-2", changes, None, "Hatch Corporation", "$ 118,650.00", None),
        (history, history, None, "MDS Executive Health Services", "$125,000", None),
        ("FE85-2", changes, None, "Hatch Corporation", "$ 477,388.35", None),
        ("S85-42", capacity, None, "AECOM Canada Ltd.", "$1,700,000.00", "2020-01-31"),
        ("S85-42", capacity, None, "AECOM Canada Ltd.", "$1,996,700.26", "2022-02-15"),
        ("FE85-2", changes, None, "Hatch Corporation", "$ 2,000,000.00", None),
    ]
    assert rows(conn, """SELECT lot, count(*) FROM agency_bid
                       WHERE native_ref='TC85-1' GROUP BY lot ORDER BY lot""") == [("Category 1", 6), ("Category 2", 7)]
    assert rows(conn, """SELECT count(*),sum(award_amount_numeric) FROM agency_award
                       WHERE native_ref='TC85-1'""") == [(4, 2750000)]
    assert rows(conn, """SELECT status,bid_price_numeric FROM agency_bid
                       WHERE native_ref='M31T01010' AND bidder_name_raw='Schindler' ORDER BY status""") == [
        ("compliant", 417932.86), ("non_compliant", 187712.44),
    ]
    assert rows(conn, """SELECT bid_price_numeric,award_amount_numeric FROM agency_bid
                       JOIN agency_award USING(native_ref) WHERE native_ref='X1-1'
                       AND bidder_name_raw LIKE 'Vanbots%'""") == [(53427250.3, 53177250.3)]


def test_additional_orders_and_price_schedules_are_not_totalled_twice(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT count(*),sum(award_amount_numeric) FROM agency_award
                       WHERE lot='Additional parts on January orders'""") == [(8, 712900)]
    assert rows(conn, """SELECT count(DISTINCT bidder_name_raw),count(DISTINCT lot),count(bid_price_numeric)
                       FROM agency_bid WHERE native_ref IN
                       (SELECT native_ref FROM agency_award WHERE lot='Seven-year lease')""") == [(3, 4, 12)]
    assert rows(conn, """SELECT count(*),count(bid_price_numeric) FROM agency_bid
                       WHERE native_ref IN (SELECT native_ref FROM agency_award WHERE lot='Primary'
                       AND supplier_name_raw='The Wolf Group')""") == [(23, 0)]
    assert rows(conn, """SELECT count(*),count(DISTINCT lot),count(bid_price_numeric)
                       FROM agency_bid WHERE native_ref IN
                       (SELECT native_ref FROM agency_award WHERE award_amount_numeric=857625.84)""") == [(10, 5, 10)]
    assert rows(conn, """SELECT count(*) FROM agency_bid
                       WHERE lot='' OR (status='no_bid' AND bid_price IS NOT NULL)""") == [(0,)]


def test_ranked_design_proposals_keep_approved_limits_out_of_the_bids(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT b.native_ref, bidder_name_raw, bid_price, award_amount_numeric, award_date
                       FROM agency_bid b JOIN agency_award a USING (buyer_id, native_ref)
                       WHERE b.native_ref IN ('G85-365','G85-381')
                         AND b.report_url=a.staff_report_url AND a.report_url LIKE '%_Decision.pdf?%'
                         AND b.bidder_name_raw=a.supplier_name_raw AND b.status='not_stated'
                       ORDER BY b.native_ref, bidder_name_raw""") == [
        ("G85-365", "AECOM Canada Ltd.", None, 2000000, "2018-05-08"),
        ("G85-365", "HDR Corporation", None, 2000000, "2018-05-08"),
        ("G85-365", "LEA Consulting Ltd.", None, 2000000, "2018-05-08"),
        ("G85-365", "Morrison Hershfield Limited", None, 2000000, "2018-05-08"),
        ("G85-365", "Parsons Inc.", None, 2000000, "2018-05-08"),
        ("G85-365", "SNC-Lavalin Inc.", None, 2000000, "2018-05-08"),
        ("G85-381", "Chisholm Fleming and Associates", None, 5000000, "2019-12-12"),
        ("G85-381", "HDR Corporation", None, 5000000, "2019-12-12"),
        ("G85-381", "Morrison Hershfield Limited", None, 5000000, "2019-12-12"),
    ]
    assert rows(conn, """SELECT s.native_ref,posted_date,closing_date,count(*),count(bid_price)
                       FROM agency_solicitation s JOIN agency_bid b USING (buyer_id,native_ref)
                       WHERE b.result_stage='Highest total weighted scores'
                       GROUP BY s.native_ref ORDER BY s.native_ref""") == [
        ("G85-365", "2018-03-09", "2018-04-05", 6, 0),
        ("G85-381", "2019-06-19", "2019-07-25", 3, 0),
    ]


def test_design_call_links_one_matching_notice_and_preserves_merx_results(conn, staged, tmp_path, monkeypatch):
    link = next(x.copy() for x in reviewed_links("ttc_board") if x["native_ref"] == "G85-381")
    link["sha256"], = conn.execute("SELECT sha256 FROM background_pdf WHERE url=?", (link["report_url"],)).fetchone()
    monkeypatch.setattr("toronto_bids.linking.agency_portal.reviewed_links", lambda source: [link])
    url = link["portal_url"]
    db.upsert_row(conn, PortalListing(
        staged, url, "P11PF19804", "P11PF19804 - G85-381 - DESIGN SERVICES STREETCAR AND BUS INFRASTRUCTURE",
        posted_date="2019-06-19", closing_date="2019-07-26", source="merx",
    ), overwrite=False)
    db.upsert_row(conn, AgencyBid(staged, url, "Chisholm, Fleming and Associates", source="merx"), overwrite=False)
    assert ttc_submissions.import_history(conn, tmp_path)["portal_links"] == 0
    conn.execute("UPDATE portal_listing SET closing_date='2019-07-25'")
    assert ttc_submissions.import_history(conn, tmp_path)["portal_links"] == 1
    assert rows(conn, "SELECT native_ref FROM agency_solicitation WHERE portal_url IS NOT NULL") == [("G85-381",)]
    assert rows(conn, "SELECT native_ref,bidder_name_raw FROM agency_bid WHERE source='merx'") == [
        (url, "Chisholm, Fleming and Associates"),
    ]
    assert not any(ttc_submissions.import_history(conn, tmp_path).values())


def test_accessible_taxis_keep_only_three_submissions_and_original_limits(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT bidder_name_raw,bid_price,posted_date,closing_date,s.status
                       FROM agency_solicitation s JOIN agency_bid b USING (buyer_id,native_ref)
                       WHERE s.native_ref=b.report_url AND b.report_url LIKE '%Accessible_Taxi_Service.pdf'
                       ORDER BY bidder_name_raw""") == [
        ("Associated Toronto Taxi-Cab Co-Operative Ltd.", None, "2007-12-04", None, "awarded"),
        ("Royal Taxi", None, "2007-12-04", None, "awarded"),
        ("Scarborough City Cab", None, "2007-12-04", None, "awarded"),
    ]
    # The Commission delegated the award in July. Later reports confirm each
    # original limit but give no precise date for the exercise of that authority.
    assert rows(conn, """SELECT supplier_name_raw,award_amount_numeric,award_date FROM agency_award
                       WHERE staff_report_url LIKE '%Accessible_Taxi_Service.pdf' AND native_ref=staff_report_url
                         AND report_url LIKE '%/2012/December-19/Reports/Wheel-Trans_Taxi_Con.pdf?%'
                       ORDER BY supplier_name_raw""") == [
        ("Associated Toronto Taxi-Cab Co-operative Ltd.", 35000000, None),
        ("Royal Taxi Inc.", 35000000, None),
        ("Scarborough City Cab", 35000000, None),
    ]


@pytest.mark.parametrize("error", [
    "date", "combined", "amendment", "truncated", "duplicate", "lost", "proposed", "moved", "copied", "missing",
])
def test_delegation_requires_matching_later_awards_and_original_limits(conn, staged, tmp_path, error):
    item = next(r for r in ttc_submissions.reports() if r["staff"][0].endswith("Accessible_Taxi_Service.pdf"))
    call, = item["calls"]
    minutes, later = item["related"]
    if error == "date":
        item["date"] = "2008-07-10"
    elif error == "combined":
        call["awards"][0][1] = "$105,000,000"
    elif error == "amendment":
        call["awards"][0][1] = "$18,000,000"
    elif error == "truncated":
        call["bids"][0][0] = "Royal"
    elif error == "duplicate":
        call["awards"][0] = call["awards"][1]
    elif error == "lost":
        conn.execute("UPDATE background_pdf SET text=replace(text,'CARRIED','LOST') WHERE url=?", (minutes[0],))
    elif error == "proposed":
        conn.execute("UPDATE background_pdf SET text=replace(text,'awarded','proposed') WHERE url=?", (later[0],))
    elif error == "moved":
        conn.execute("UPDATE background_pdf SET text=char(12)||text WHERE url=?", (item["decision"][0],))
    elif error == "copied":
        item["decision"] = later
    else:
        conn.execute("UPDATE background_pdf SET text=NULL WHERE url=?", (item["staff"][0],))
    before = conn.total_changes
    with pytest.raises(ValueError, match="TTC"):
        ttc_submissions.import_history(conn, tmp_path)
    assert conn.total_changes == before


def test_city_fuel_call_uses_only_the_physical_offers_for_ttc(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT bidder_name_raw,bid_price_numeric FROM agency_bid
                       WHERE native_ref='6902-10-3153' ORDER BY bidder_name_raw""") == [
        ("Suncor Energy Products Partnership", 314861000), ("Ultramar Ltd.", 318754250),
    ]
    assert rows(conn, """SELECT posted_date,closing_date,award_date,award_amount_numeric
                       FROM agency_solicitation JOIN agency_award USING(buyer_id,native_ref)
                       WHERE native_ref='6902-10-3153'""") == [
        ("2010-10-28", "2010-11-12", "2011-03-01", 513000000),
    ]
    conn.execute("UPDATE background_pdf SET http_status=404 WHERE url LIKE '%backgroundfile-33945.pdf'")
    before = conn.total_changes
    with pytest.raises(ValueError):
        ttc_submissions.import_history(conn, tmp_path)
    assert conn.total_changes == before


def test_newly_found_approval_upgrades_a_matching_bid_only_call(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    before = rows(conn, "SELECT id FROM agency_bid WHERE native_ref='G85-288' ORDER BY id")
    assert before
    conn.execute("DELETE FROM agency_award WHERE native_ref='G85-288'")
    conn.execute("UPDATE agency_solicitation SET status=NULL WHERE native_ref='G85-288'")
    assert ttc_submissions.import_history(conn, tmp_path)["agency_award"] == 4
    assert rows(conn, "SELECT id FROM agency_bid WHERE native_ref='G85-288' ORDER BY id") == before
    assert rows(conn, """SELECT status,award_date,count(*),sum(award_amount_numeric) FROM agency_solicitation
                       JOIN agency_award USING(buyer_id,native_ref) WHERE native_ref='G85-288'
                       GROUP BY status,award_date""") == [("awarded", "2011-05-11", 4, 12000000)]
    conn.execute("UPDATE agency_solicitation SET status='cancelled' WHERE native_ref='G85-288'")
    with pytest.raises(ValueError, match="Conflicting reviewed reference"):
        ttc_submissions.import_history(conn, tmp_path)


def test_station_rent_and_metals_revenue_keep_their_scope(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT lot,status,bid_price_numeric FROM agency_bid
                       WHERE bidder_name_raw='The Daily Perk Coffee Company Ltd.' ORDER BY lot""") == [
        ("Kipling", "non_compliant", None), ("Spadina", "compliant", 1260000), ("Warden", "not_stated", 312000),
    ]
    assert rows(conn, """SELECT count(*),count(award_amount) FROM agency_award
                       WHERE lot LIKE 'Scrap metal revenue%'""") == [(12, 0)]


def test_foreign_offer_and_mixed_currency_limit_stay_out_of_cad_totals(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT b.bid_price_numeric,a.award_amount,a.award_amount_numeric,a.award_date
                       FROM agency_bid b JOIN agency_award a USING(buyer_id,native_ref)
                       WHERE b.bid_price='$3,742,595.48 USD'""") == [
        (None, "$4,491,200 USD ($4,583,200 CDN)", None, "2008-08-27"),
    ]
    assert rows(conn, """SELECT count(*) FROM agency_bid
                       WHERE bidder_name_raw='Gillig Corporation' AND bid_price_numeric IN (6271832.08,24793.21)
                       AND report_url LIKE '%/2005/%'""") == [(0,)]
    assert rows(conn, """SELECT bid_price FROM agency_bid WHERE bid_price_numeric IS NULL
                       AND bid_price IS NOT NULL ORDER BY bid_price""") == [
        ("$129,763.,70",), ("$3,742,595.48 USD",),
    ]
    assert rows(conn, "SELECT award_amount FROM agency_award WHERE award_amount_numeric IS NULL AND award_amount IS NOT NULL") == [
        ("$4,491,200 USD ($4,583,200 CDN)",),
    ]


def test_hybrid_base_prices_and_later_confirmation_of_the_original_contract(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT bid_price_numeric FROM agency_bid WHERE native_ref='C32PY08704'
                       ORDER BY bid_price_numeric""") == [(89299538.95,), (102763050.0,)]
    assert rows(conn, """SELECT award_date,award_amount_numeric FROM agency_award WHERE native_ref='C32PY08704'
                       AND staff_report_url LIKE '%/2007/December-6/%' AND report_url LIKE '%/2008/August-27/%'""") == [
        ("2007-12-06", 89992616.94),
    ]
    (vote,) = conn.execute("SELECT report_url FROM agency_award WHERE native_ref='C32PY08704'").fetchone()
    for change in ("replace(text,'approved','deferred')", "replace(text,'$89,992,616.94','$89,992,617.94')",
                   "char(12) || text"):
        conn.execute("SAVEPOINT changed")
        conn.execute(f"UPDATE background_pdf SET text={change} WHERE url=?", (vote,))
        before = conn.total_changes
        with pytest.raises(ValueError, match="confirmation"):
            ttc_submissions.import_history(conn, tmp_path)
        assert conn.total_changes == before
        conn.execute("ROLLBACK TO changed")
        conn.execute("RELEASE changed")


def test_later_confirmation_names_only_one_hybrid_supplier(conn, staged, tmp_path):
    call = next(c for r in ttc_submissions.reports() for c in r["calls"] if "confirmation" in c)
    call["awards"][0][0] = call["bids"][1][0]
    with pytest.raises(ValueError, match="confirmation"):
        ttc_submissions.import_history(conn, tmp_path)
    assert not conn.execute("SELECT 1 FROM agency_award").fetchone()


def test_cancelled_tenders_and_conditional_quantities_keep_their_own_bids(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT s.native_ref,s.status,count(*),count(b.bid_price)
                       FROM agency_solicitation s JOIN agency_bid b USING(buyer_id,native_ref)
                       WHERE s.native_ref IN ('C1-29','P34PX07850') AND b.status!='no_bid'
                       GROUP BY s.native_ref ORDER BY s.native_ref""") == [
        ("C1-29", "cancelled", 1, 0), ("P34PX07850", None, 2, 0),
    ]
    assert rows(conn, "SELECT count(*) FROM agency_award WHERE native_ref IN ('C1-29','P34PX07850')") == [(0,)]
    assert rows(conn, """SELECT b.status,b.result_stage,b.bid_price,a.award_amount_numeric FROM agency_bid b
                       JOIN agency_award a USING(buyer_id,native_ref)
                       WHERE b.bidder_name_raw='American Bus Products Inc.'""") == [
        ("compliant", "Negotiated procurement", None, 33064804.30),
    ]
    assert rows(conn, """SELECT b.lot,b.bid_price_numeric,a.award_amount_numeric FROM agency_bid b
                       LEFT JOIN agency_award a USING(buyer_id,native_ref,lot)
                       WHERE b.bidder_name_raw='Strategic Mapping Inc.' AND b.lot IS NOT NULL ORDER BY b.lot""") == [
        ("Full deployment (2,228 units)", 2483292.52, None), ("Pilot (22 units)", 46452.04, 46452.04),
    ]
    assert rows(conn, """SELECT b.bid_price_numeric,a.award_amount_numeric FROM agency_bid b
                       JOIN agency_award a USING(buyer_id,native_ref)
                       WHERE b.bidder_name_raw='Crowe Foundry Limited' AND a.award_amount_numeric=372329.75""") == [
        (372329.72, 372329.75),
    ]


@pytest.mark.parametrize("error", ["wrong role", "replaced", "missing", "copied", "changed page", "changed bid"])
def test_conflicting_evidence_aborts_before_writes(conn, staged, tmp_path, error):
    reports = ttc_submissions.reports()
    item = next(r for r in reports if r["calls"][0].get("reference") == "P34PZ13766")
    if error == "wrong role":
        conn.execute("UPDATE background_pdf SET kind='ttc_board' WHERE url=?", (item["decision"][0],))
    elif error == "replaced":
        conn.execute("UPDATE background_pdf SET sha256='different' WHERE url=?", (item["staff"][0],))
    elif error == "missing":
        conn.execute("UPDATE background_pdf SET http_status=404 WHERE url=?", (item["related"][0][0],))
    elif error == "copied":
        item["decision"] = item["staff"]
    elif error == "changed page":
        next((tmp_path / "agencies/ttc_history/pages").glob("*.html")).write_text("changed")
    else:
        db.upsert_row(conn, AgencyBid(staged, "P34PZ13766", "Other", source="ttc_board"), overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError):
        ttc_submissions.import_history(conn, tmp_path)
    assert conn.total_changes == before


@pytest.mark.parametrize("role", ["bid", "recommendation", "award"])
def test_existing_use_of_the_same_staff_report_under_another_key_blocks_import(conn, staged, tmp_path, role):
    report = next(r for r in ttc_submissions.reports() if r["calls"][0].get("reference") == "P34PZ13766")
    staff = report["staff"][0]
    if role == "bid":
        row = AgencyBid(staged, "earlier reference", "Other", report_url=staff, source="ttc_board")
    else:
        row = AgencyAward(
            staged, "earlier reference", "Other", "$1", source="ttc_board",
            report_url=staff if role == "recommendation" else report["decision"][0],
            staff_report_url=staff if role == "award" else None,
        )
    db.upsert_row(conn, row, overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError, match="TTC report"):
        ttc_submissions.import_history(conn, tmp_path)
    assert conn.total_changes == before


def test_gated_merx_title_needs_matching_dates_and_no_reposts(conn, staged, tmp_path, monkeypatch):
    link = next(link.copy() for link in reviewed_links("ttc_board") if link["native_ref"] == "S5-59")
    link["sha256"], = conn.execute("SELECT sha256 FROM background_pdf WHERE url=?", (link["report_url"],)).fetchone()
    monkeypatch.setattr("toronto_bids.linking.agency_portal.reviewed_links", lambda source: [link])
    db.upsert_row(conn, PortalListing(
        staged, link["portal_url"], title=link["portal_title"], posted_date="2016-09-03",
        closing_date=link["closing_date"], source="merx",
    ), overwrite=False)
    assert not ttc_submissions.import_history(conn, tmp_path).get("portal_links")
    conn.execute("UPDATE portal_listing SET posted_date=?", (link["posted_date"],))
    db.upsert_row(conn, PortalListing(
        staged, "https://www.merx.com/repost", title="Reposted t11pz16842", source="merx",
    ), overwrite=False)
    assert not ttc_submissions.import_history(conn, tmp_path).get("portal_links")
    for title, ref in [("Repost T11-PZ-16842", None), ("Repost", "RFT T11 PZ 16842")]:
        conn.execute("UPDATE portal_listing SET title=?, native_ref=? WHERE portal_url LIKE '%/repost'", (title, ref))
        assert not ttc_submissions.import_history(conn, tmp_path).get("portal_links")
    conn.execute("DELETE FROM portal_listing WHERE portal_url LIKE '%/repost'")
    assert ttc_submissions.import_history(conn, tmp_path)["portal_links"] == 1
    assert not any(ttc_submissions.import_history(conn, tmp_path).values())
    conn.execute("UPDATE agency_solicitation SET portal_url='unrelated' WHERE native_ref='S5-59'")
    with pytest.raises(ValueError):
        ttc_submissions.import_history(conn, tmp_path)


def test_tunnel_lining_uses_the_voted_reference_and_preserves_the_boring_machine_call(conn, staged, tmp_path):
    db.upsert_row(conn, AgencyBid(staged, "A35-16", "LOVAT Inc.", "$58,446,480.60", source="ttc_board"),
                  overwrite=False)
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """
        SELECT bidder_name_raw,bid_price,status FROM agency_bid WHERE native_ref='A35-18' ORDER BY bid_price_numeric
    """) == [
        ("Armtec Holdings Ltd.", "$43,632,163.00", "compliant"),
        ("CSI – Hanson TTC, J.V.", "$43,999,900.00", "compliant"),
        ("Technopref – Traylor, Limited Partnership", "$50,191,808.67", "compliant"),
        ("Munro Concrete Products Ltd.", "$73,464,701.30", "not_stated"),
    ]
    assert rows(conn, """
        SELECT supplier_name_raw,award_amount,award_date FROM agency_award WHERE native_ref='A35-18'
          AND report_url LIKE '%/Minutes/1915M_December_16_09.pdf%' AND staff_report_url LIKE '%/Contract_A35_18_%'
    """) == [("Armtec Holdings Ltd.", "$43,632,163", "2009-12-16")]
    assert rows(conn, "SELECT bidder_name_raw FROM agency_bid WHERE native_ref='A35-16'") == [("LOVAT Inc.",)]


def test_earlier_rock_salt_calls_keep_district_prices_separate_from_the_ttc_limits(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """
        SELECT a.award_date,a.award_amount,count(*),count(DISTINCT b.bidder_name_raw),
               count(DISTINCT b.lot),count(b.bid_price_numeric)
        FROM agency_award a JOIN agency_bid b USING(buyer_id,native_ref)
        WHERE a.supplier_name_raw='Canadian Salt Company Limited' AND a.award_date<'2005'
        GROUP BY 1,2 ORDER BY 1
    """) == [
        ("2001-08-29", "$475,000.00", 24, 3, 8, 23),
        ("2003-09-22", "$510,000.00", 4, 1, 4, 4),
    ]
    assert rows(conn, """
        SELECT bidder_name_raw,bid_price,bid_price_numeric FROM agency_bid
        WHERE lot='2002-2003, District 1, Additional Shipments' ORDER BY 1
    """) == [
        ("Canadian Salt Company", "$129,763.,70", None),
        ("Cargill Salt", "$137,024.80", 137024.80),
        ("Sifto Canada Inc.", "$140,364.40", 140364.40),
    ]
    assert rows(conn, """
        SELECT round(sum(bid_price_numeric),2) FROM agency_bid
        WHERE report_url LIKE '%2003/September-22/Other/Supply_Of_Rock_Salt_%'
    """) == [(488198,)]


def test_mixed_metal_calls_keep_respondents_and_revenue_estimates_out_of_purchase_prices(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """
        SELECT substr(report_url,instr(report_url,'Board/')+6,4),count(*),count(bid_price),
               sum(status='non_compliant'),sum(status='compliant')
        FROM agency_bid WHERE result_stage='Scrap metal sale, revenue to TTC' GROUP BY 1 ORDER BY 1
    """) == [
        ("2001", 4, 0, 4, 0), ("2002", 5, 0, 0, 0), ("2003", 5, 0, 0, 0),
        ("2004", 4, 0, 0, 0), ("2005", 6, 0, 1, 5), ("2006", 6, 0, 0, 6),
    ]
    assert rows(conn, """
        SELECT b.bidder_name_raw,a.lot FROM agency_bid b JOIN agency_award a USING (buyer_id,native_ref)
        WHERE a.award_date='2003-09-22' AND b.bidder_name_raw='Inland Iron and Metal'
          AND b.bidder_name_raw=a.supplier_name_raw
    """) == [("Inland Iron and Metal", "Scrap metal revenue, groups 1, 2")]
    assert rows(conn, """
        SELECT supplier_name_raw,lot FROM agency_award
        WHERE lot LIKE 'Scrap metal revenue%' AND award_date='2006-10-25' ORDER BY 1
    """) == [
        ("Inland and Marine Salvage", "Scrap metal revenue, groups 1, 2, 4"),
        ("RAM Iron and Metal", "Scrap metal revenue, group 3"),
    ]


def test_independent_histories_confirm_the_original_amount_and_leave_disputed_dates_open(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT native_ref, supplier_name_raw, award_amount_numeric, award_date
                       FROM agency_award WHERE native_ref IN ('Y3-5','A37-1','A65-29','WM1-1','A29-1')
                       AND staff_report_url<>report_url ORDER BY native_ref""") == [
        ("A29-1", "EllisDon Civil Ltd.", 117983679, None),
        ("A37-1", "Carillion Construction Inc.", 197821000, None),
        ("A65-29", "Herzog/Delta, a Joint Venture", 36529000, "2011-11-02"),
        ("WM1-1", "Pomerleau Inc.", 237389600, "2012-01-31"),
        ("Y3-5", "Anscon Contracting Inc.", 2423788.54, None),
    ]
    assert rows(conn, """SELECT bidder_name_raw, b.status, bid_price_numeric, award_amount_numeric, award_date
                       FROM agency_bid b JOIN agency_award a USING(buyer_id,native_ref)
                       WHERE b.report_url=a.staff_report_url AND b.report_url<>a.report_url AND (
                       (native_ref='WM1-1' AND bidder_name_raw='Pomerleau Inc.')
                       OR (b.report_url LIKE '%/2001/November-28/%' AND bidder_name_raw='Orion Bus Industries')
                       OR (b.report_url LIKE '%/2003/July-16/%' AND bidder_name_raw='IFS North America Inc.')
                       OR (b.report_url LIKE '%/2018/April-11/%' AND bidder_name_raw='Selco Elevators Ltd.'))
                       ORDER BY bidder_name_raw""") == [
        ("IFS North America Inc.", "non_compliant", 7360349.50, 7902000, "2003-07-16"),
        ("Orion Bus Industries", "compliant", 113421246.88, 113421246.88, "2001-11-28"),
        ("Pomerleau Inc.", "compliant", 238339600, 237389600, "2012-01-31"),
        ("Selco Elevators Ltd.", "compliant", None, 6796195, "2018-04-11"),
    ]


@pytest.mark.parametrize("change", ["page", "same_source", "bidder", "amount", "date"])
def test_historical_approval_requires_the_reviewed_supplier_and_passages(conn, staged, tmp_path, change):
    report = next(r for r in ttc_submissions.reports() if r["calls"][0].get("reference") == "A37-1")
    if change == "page":
        conn.execute("UPDATE background_pdf SET text=char(12)||text WHERE url=?", (report["decision"][0],))
    elif change == "same_source":
        report["decision"] = report["staff"]
        report["review"] = ttc_confirmations.fingerprint(report, [])
    elif change == "bidder":
        report["calls"][0]["bids"][0][0] = "Unrelated supplier"
        report["review"] = ttc_confirmations.fingerprint(report, [])
    elif change == "amount":
        report["calls"][0]["awards"][0][1] = "$5,000,000.00"
        report["review"] = ttc_confirmations.fingerprint(report, [])
    else:
        report["date"] = "2011-06-21"
    with pytest.raises(ValueError, match="TTC confirmation"):
        ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, "SELECT count(*) FROM agency_solicitation") == [(0,)]


def test_cancelled_union_station_round_keeps_different_ellisdon_names_and_dates(conn, staged, tmp_path):
    report = next(r for r in ttc_submissions.reports() if r.get("reissued_as") == "U2-7")
    url = report["staff"][0]
    db.upsert_row(conn, AgencyBid(staged, "U2-7", "EllisDon Corporation", report_url=url, source="ttc_board"),
                  overwrite=False)
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT s.status,posted_date,closing_date,bidder_name_raw,b.status,bid_price
                       FROM agency_solicitation s JOIN agency_bid b USING(native_ref)
                       WHERE native_ref='U2-1' ORDER BY bidder_name_raw""") == [
        ("cancelled", "2010-03-31", "2010-07-26", "EllisDon Civil Ltd.", "non_compliant", None),
        ("cancelled", "2010-03-31", "2010-07-26", "Kenaidan Contracting Ltd.", "compliant", None),
    ]
    assert rows(conn, "SELECT bidder_name_raw FROM agency_bid WHERE native_ref='U2-7'") == [("EllisDon Corporation",)]
    assert rows(conn, "SELECT count(*) FROM agency_award WHERE native_ref='U2-1'") == [(0,)]
    db.upsert_row(conn, AgencyBid(staged, "U2-8", "Other", report_url=url, source="ttc_board"), overwrite=False)
    with pytest.raises(ValueError, match="Conflicting use"):
        ttc_submissions.import_history(conn, tmp_path)


def test_advertising_guarantees_are_revenue_and_extension_offers_are_separate(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT lot, count(*), sum(status='no_bid'), count(bid_price_numeric), max(bid_price_numeric)
                       FROM agency_bid WHERE result_stage='Guaranteed advertising revenue to TTC'
                       GROUP BY lot ORDER BY lot""") == [
        ("12-year base term", 4, 0, 4, 324000000),
        ("5-year extension 1", 4, 2, 1, 167750000),
        ("5-year extension 2", 4, 2, 1, 205500000),
    ]
    assert rows(conn, """SELECT lot,bid_price_numeric FROM agency_bid WHERE bidder_name_raw='Pattison Outdoor Advertising'
                       AND result_stage='Guaranteed advertising revenue to TTC' ORDER BY lot""") == [
        ("12-year base term", 324000000), ("5-year extension 1", None), ("5-year extension 2", None),
    ]
    assert rows(conn, """SELECT supplier_name_raw,lot,award_amount,award_date FROM agency_award
                       WHERE staff_report_url LIKE '%/2011/July-6/Reports/PA_Advertising%'""") == [
        ("Pattison Outdoor Advertising", "Guaranteed advertising revenue to TTC for 12 years", None, "2011-07-06"),
    ]


def test_snow_schedule_prices_only_the_readable_zones_and_excludes_duplicate_totals(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT lot,count(*),sum(status='non_compliant'),count(bid_price_numeric)
                       FROM agency_bid WHERE report_url LIKE '%/2007/July-11/Other/Supply_Of_Snow%'
                       GROUP BY lot ORDER BY lot""") == [
        (None, 1, 1, 0), ("Option A, all locations", 2, 0, 2),
        ("Option B, zone 1", 5, 3, 5), ("Option B, zone 2", 6, 3, 6),
        ("Option B, zone 3", 3, 1, 3), ("Option B, zone 4", 2, 0, 2),
        ("Option B, zone 5", 4, 2, 4), ("Option B, zone 6", 6, 2, 6),
        ("Option C, east", 2, 0, 2), ("Option C, west", 3, 1, 3),
    ]
    assert rows(conn, """SELECT bidder_name_raw,bid_price_numeric FROM agency_bid
                       WHERE report_url LIKE '%/2007/July-11/Other/Supply_Of_Snow%'
                       AND (lot IS NULL OR lot='Option C, west') ORDER BY bidder_name_raw""") == [
        ("614128 Ont. Ltd. o/a Trisan Construction", 7075765), ("Art LoFranco Ltd.", 4951096.01),
        ("Peter Young Ltd. o/a IPS", 3007536.93), ("Tri-Nacc Construction Ltd.", None),
    ]


@pytest.mark.parametrize("changed", [None, "price", "partial", "empty"])
def test_snow_upgrade_preserves_ids_and_refuses_altered_submissions(conn, staged, tmp_path, changed):
    report = next(r for r in ttc_submissions.reports() if "Supply_Of_Snow_Clear" in r["staff"][0]
                  and "/2007/" in r["staff"][0])
    call, = report["calls"]
    schedule = call.pop("schedule")
    ttc_submissions.import_history(conn, tmp_path)
    call["schedule"] = schedule
    url = report["staff"][0]
    before = list(map(tuple, conn.execute(
        "SELECT id,first_seen,bidder_name_raw,status FROM agency_bid WHERE native_ref=? ORDER BY id", (url,)
    )))
    assert len(before) == 9
    if changed:
        if changed == "price":
            conn.execute("UPDATE agency_bid SET bid_price='Unknown' WHERE id=?", (before[-1][0],))
        elif changed == "partial":
            conn.execute("DELETE FROM agency_bid WHERE id=?", (before[-1][0],))
        else:
            conn.execute("DELETE FROM agency_bid WHERE native_ref=?", (url,))
        writes = conn.total_changes
        with pytest.raises(ValueError, match="Conflicting TTC bid schedule"):
            ttc_submissions.import_history(conn, tmp_path)
        assert writes == conn.total_changes
        return
    assert ttc_submissions.import_history(conn, tmp_path)["agency_bid"] == 25
    assert list(map(tuple, conn.execute(
        "SELECT id,first_seen,bidder_name_raw,status FROM agency_bid WHERE native_ref=? ORDER BY id LIMIT 9", (url,)
    ))) == before
    assert not any(ttc_submissions.import_history(conn, tmp_path).values())


def test_single_source_fluid_offers_keep_negotiations_and_contingency_out_of_bids(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT bidder_name_raw,bid_price_numeric,award_amount_numeric,award_date
                       FROM agency_bid JOIN agency_award USING(native_ref)
                       WHERE result_stage='Single-source proposal' AND bidder_name_raw LIKE 'Harper%'
                       ORDER BY award_date""") == [
        ("Harper Detroit Diesel Ltd.", None, 1553443, "2004-02-25"),
        ("Harper Power Products Inc.", 4139995.80, 5200000, "2007-03-21"),
    ]


def test_brake_drum_competition_keeps_the_increment_and_both_signed_submissions(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT count(DISTINCT bidder_name_raw), count(*), count(bid_price_numeric)
                       FROM agency_bid WHERE report_url LIKE '%/2008/August-27/%Bus_Brake_Drums%'""") == [(5, 6, 5)]
    assert rows(conn, """SELECT bidder_name_raw,status,bid_price_numeric FROM agency_bid
                       WHERE report_url LIKE '%/2008/August-27/%Bus_Brake_Drums%'
                       AND (bidder_name_raw LIKE 'Bartlett%' OR bidder_name_raw LIKE 'New Flyer%')
                       ORDER BY bidder_name_raw,bid_price_numeric""") == [
        ("Bartlett-Provincial Brake Incorporated", "not_stated", None),
        ("Bartlett-Provincial Brake Incorporated", "not_stated", 1003139.78),
        ("New Flyer Industries Canada ULC", "non_compliant", 1177906.08),
    ]
    assert rows(conn, """SELECT award_date,award_amount_numeric,lot FROM agency_award
                       WHERE staff_report_url LIKE '%/2008/August-27/%Bus_Brake_Drums%'""") == [
        ("2008-08-27", 1155000, "Additional authority for one new part type"),
    ]


def test_flatcars_keep_the_original_vote_and_the_five_vehicle_increment_separate(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT b.lot, b.bid_price_numeric, a.award_date, a.award_amount_numeric,
                       a.report_url LIKE '%2007/board-meetings-feb-27',
                       a.report_url LIKE '%1903M-November_26-08.pdf%'
                       FROM agency_bid b JOIN agency_award a USING(native_ref,lot)
                       WHERE native_ref='C31PJ06914' AND a.staff_report_url=b.report_url
                       ORDER BY a.award_date""") == [
        ("Original five flatcars", None, "2007-02-27", 2447072.70, 1, 0),
        ("Option for five additional flatcars", 2889542.85, "2008-11-26", 2889542.85, 0, 1),
    ]
    assert rows(conn, "SELECT count(*) FROM agency_award WHERE native_ref='C31PJ06914'") == [(2,)]


def test_flatcar_original_vote_rejects_the_revised_limit(conn, staged, tmp_path):
    report = next(r for r in ttc_submissions.reports() if r["calls"][0].get("reference") == "C31PJ06914")
    report["calls"][0]["prior"]["award"][1] = "$5,412,771.93"
    report["review"] = ttc_confirmations.fingerprint(report, [])
    with pytest.raises(ValueError, match="TTC original award"):
        ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, "SELECT count(*) FROM agency_award") == [(0,)]


def test_clrv_initial_and_negotiated_prices_and_later_contract_history(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT lot,count(*),sum(status='non_compliant'),max(bid_price_numeric)
                       FROM agency_bid WHERE report_url LIKE '%/2005/September-21/Other/DesignSupplyOfC%'
                       GROUP BY lot ORDER BY lot""") == [
        ("Cancelled RFP", 4, 3, None),
        ("Negotiated option 1, 102 units", 1, 0, 26146639.20),
        ("Negotiated option 2, 102 units", 1, 0, 28147073.40),
    ]
    assert rows(conn, """
        SELECT supplier_name_raw,lot,award_amount,award_date FROM agency_award
        WHERE staff_report_url LIKE '%/2005/September-21/Other/DesignSupplyOfC%'
        AND report_url LIKE '%/2006/April-19/Other/Contract_Cost-Guaran%'
    """) == [("Siemens Canada Limited", "Negotiated option 1, 102 units", "$26,146,639", "2005-10-26")]
    assert rows(conn, """
        SELECT bidder_name_raw,bid_price,lot FROM agency_bid WHERE report_url LIKE '%pof8rpt/cl019.pdf'
    """) == [("Siemens Canada Limited", "$8,784,000", "Cancelled RFP, two prototypes")]
    assert rows(conn, """
        SELECT s.status,b.bidder_name_raw,b.bid_price,s.posted_date,s.closing_date
        FROM agency_bid b JOIN agency_solicitation s USING(buyer_id,native_ref)
        WHERE s.native_ref='P32PD06771' AND b.report_url LIKE '%/2006/board-meetings-oct-25'
    """) == [("cancelled", "Bombardier Inc., Bombardier Transportation", None, None, None)]
    assert not rows(conn, "SELECT 1 FROM agency_award WHERE native_ref='P32PD06771'")


def test_partial_declines_and_prior_wireless_responses_do_not_add_suppliers(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT count(DISTINCT bidder_name_raw),sum(status='no_bid'),count(bid_price_numeric)
                       FROM agency_bid WHERE report_url LIKE '%/2004/July-14/Other/Snow_Clearing%'
                       OR report_url LIKE '%/2006/October-25/Other/Purchase_Of_Steel_Wh%'
                       OR report_url LIKE '%/2007/Mar-21/Other/Supply_Of_Corporate%'
                       GROUP BY report_url ORDER BY report_url""") == [(4, 7, 4), (10, 9, 8), (3, 2, 7)]
    assert rows(conn, """SELECT count(*),count(bid_price) FROM agency_bid
                       WHERE lot='Original wireless RFP, cancelled'""") == [(3, 0)]


def test_single_source_offers_keep_submission_and_authorization_amounts_separate(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """
        SELECT native_ref, bidder_name_raw, result_stage, lot, bid_price_numeric, price_header
        FROM agency_bid WHERE native_ref IN ('C31PA12738','A80-16') ORDER BY native_ref, lot
    """) == [
        ("A80-16", "Futurecom Systems Group Inc.", "Single-source bid", None, 7872944.61, "Bid Price"),
        ("C31PA12738", "Thales Canada, Transportation Solutions", "Single-source proposal",
         "Initial proposal, April 27, 2012", None, None),
        ("C31PA12738", "Thales Canada, Transportation Solutions", "Single-source proposal",
         "Revised proposal, September 4, 2012", None, None),
    ]
    assert rows(conn, """
        SELECT native_ref, award_amount_numeric, award_date, report_url<>staff_report_url
        FROM agency_award WHERE native_ref IN ('C31PA12738','A80-16') ORDER BY native_ref
    """) == [
        ("A80-16", 7872944.61, "2013-12-19", 1),
        ("C31PA12738", 7859150, "2012-09-27", 1),
    ]


def test_cancelled_streetcar_call_and_replacement_base_order(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """
        SELECT s.status, b.bidder_name_raw, b.status, b.bid_price_numeric, b.hst_basis
        FROM agency_bid b JOIN agency_solicitation s USING (buyer_id, native_ref)
        WHERE b.report_url LIKE '%2009/April-27/Reports/Commission_Report_Lo.pdf'
        ORDER BY s.status, b.bidder_name_raw
    """) == [
        ("awarded", "Alstom Transportation Inc.", "no_bid", None, None),
        ("awarded", "Bombardier Transportation Canada Inc.", "compliant", 993008166, "including"),
        ("awarded", "Siemens Canada Limited", "compliant", 1525832084, "including"),
        ("cancelled", "Bombardier Transportation Canada Inc.", "non_compliant", None, None),
        ("cancelled", "Tram Power Limited", "non_compliant", None, None),
    ]
    assert rows(conn, """
        SELECT native_ref, supplier_name_raw, award_amount_numeric, award_date, lot
        FROM agency_award WHERE staff_report_url LIKE '%2009/April-27/Reports/Commission_Report_Lo.pdf'
    """) == [
        ("C32PD08863", "Bombardier Transportation Canada Inc.", 993008166, None,
         "Base order for 204 streetcars, including taxes, before exchange and escalation adjustments"),
    ]


@pytest.mark.parametrize("change", ["missing award", "missing funding", "wrong scope", "invented date"])
def test_streetcar_award_requires_independent_confirmation_of_the_base_order(conn, staged, tmp_path, change):
    item = next(r for r in ttc_submissions.reports() if any(
        row.get("reference") == "C32PD08863" for row in r["calls"]
    ))
    if change == "missing award":
        conn.execute("UPDATE background_pdf SET text='' WHERE url=?", (item["decision"][0],))
    elif change == "missing funding":
        conn.execute("UPDATE background_pdf SET text='' WHERE url=?", (item["related"][0][0],))
    elif change == "wrong scope":
        item["calls"][1]["awards"][0][1] = "$1,286,108,166"
    else:
        item["date"] = "2009-04-27"
    before = conn.total_changes
    with pytest.raises(ValueError):
        ttc_submissions.import_history(conn, tmp_path)
    assert conn.total_changes == before


def test_joint_roster_preserves_the_two_columns_and_supplier_limits(conn, staged, tmp_path):
    report, = [r for r in ttc_submissions.reports() if "roster" in r]
    ref = report["staff"][0]
    ttc_submissions.import_history(conn, tmp_path)
    assert tuple(conn.execute("""
        SELECT posted_date,closing_date,status FROM agency_solicitation WHERE native_ref=?
    """, (ref,)).fetchone()) == ("2013-09-26", "2013-11-01", "awarded")
    bids = list(conn.execute("""
        SELECT id,bidder_name_raw,status,bid_price,lot,result_stage FROM agency_bid WHERE native_ref=? ORDER BY id
    """, (ref,)))
    assert len(bids) == 51
    assert all(p is None and lot is None and stage == "Joint City and TTC REOI – mandatory requirements"
               for _, _, _, p, lot, stage in bids)
    assert [name for _, name, status, *_ in bids if status == "non_compliant"] == [
        "Dytrem", "IVedha Inc.", "TEKsystems Canada Inc.", "Tundra Temporary Services known as Technical Solutions",
        "SAP Canada Inc.",
    ]
    names = {n for _, n, s, *_ in bids if s == "compliant"}
    assert len(names) == 46
    assert {"KPMG LLP", "TES Contract Services Inc. o/a The Employment Solution",
            "GSI International Consulting Group", "Asset Computer Personnel Corporation",
            "Randstad Technologies, a division of Randstad Interim Inc.", "01 Millennium Consulting"} <= names
    awards = {name: (lot, price) for name, lot, price in conn.execute("""
        SELECT supplier_name_raw,lot,award_amount_numeric FROM agency_award WHERE native_ref=?
        AND staff_report_url=native_ref AND report_url=? AND award_date='2014-03-26'
    """, (ref, report["decision"][0]))}
    assert len(awards) == 14
    assert sum(price for _, price in awards.values()) == 60000000
    assert awards["KMPG LLP"] == ("SAP", 2700000)
    assert "KMPG LLP" not in names and "KPMG LLP" not in awards
    assert awards["PricewaterhouseCoopers LLP"] == ("Standard, IMS/BIS, SAP", 8200000)
    assert awards["Calian Ltd."] == ("Standard, SAP", 5500000)
    before = list(conn.execute("SELECT * FROM agency_award ORDER BY id"))
    conn.execute("DELETE FROM agency_bid WHERE id=?", (bids[4][0],))
    assert ttc_submissions.import_history(conn, tmp_path)["agency_bid"] == 1
    assert before == list(conn.execute("SELECT * FROM agency_award ORDER BY id"))
    assert not any(ttc_submissions.import_history(conn, tmp_path).values())


@pytest.mark.parametrize("case", [
    "approval", "joint", "terms", "date", "last bid", "sixth", "priced", "aliased", "duplicate",
    "unused source", "wrong scope", "rolled amount", "rejected", "categories",
])
def test_joint_roster_requires_documented_submissions_and_limits(conn, staged, tmp_path, case):
    item, = [r for r in ttc_submissions.reports() if "roster" in r]
    call, = item["calls"]
    staff, decision = item["staff"][0], item["decision"][0]
    if case in ("approval", "joint", "terms", "last bid", "rejected", "categories"):
        old = {"approval": "adopted", "joint": "joint REOI", "terms": "Purchase Orders",
               "last bid": "Veritaaq", "rejected": "Dytrem", "categories": "APPENDIX"}[case]
        conn.execute("UPDATE background_pdf SET text=replace(text,?, 'other') WHERE url=?",
                     (old, decision if case == "approval" else staff))
    elif case == "aliased":
        call["awards"][-3][0] = "KPMG LLP"
    elif case == "priced":
        call["bids"][3].append("$5,500,000")
    elif case == "sixth":
        call["bids"].append(["Tundra", "non_compliant"])
    elif case == "date":
        call["posted_date"] = "2013-11-01"
    elif case == "rolled amount":
        call["awards"][0][1] = "$60,000,000"
    elif case == "wrong scope":
        call["awards"][5][2] = "Standard, IMS/BIS"
    else:
        db.upsert_row(conn, AgencyAward(
            staged, "earlier", "Calian Ltd.", "$5,500,000", source="ttc_board",
            award_date="2014-03-26" if case == "duplicate" else None,
            report_url=decision if case == "unused source" else None,
        ), overwrite=False)
    count = conn.total_changes
    with pytest.raises(ValueError):
        ttc_submissions.import_history(conn, tmp_path)
    assert conn.total_changes == count


def test_original_roster_preserves_qualified_proponents_and_initial_limits(conn, staged, tmp_path):
    report, = [r for r in ttc_submissions.reports() if "original_roster" in r]
    ref = report["staff"][0] + "#page=2"
    meeting = report["decision"][0]
    ttc_submissions.import_history(conn, tmp_path)
    assert tuple(conn.execute("""
        SELECT posted_date,closing_date,status FROM agency_solicitation WHERE native_ref=?
    """, (ref,)).fetchone()) == (None, None, "awarded")
    selections = conn.execute("""
        SELECT bidder_name_raw FROM agency_bid b
        JOIN agency_award a USING(native_ref, buyer_id)
        JOIN background_pdf doc ON doc.url=a.staff_report_url AND doc.sha256=?
        WHERE b.native_ref=? AND b.status='compliant' AND b.result_stage='Qualified proposals selected in August 2006'
          AND bidder_name_raw=supplier_name_raw AND bid_price IS NULL AND a.award_amount_numeric=5100000
          AND b.report_url=? AND a.report_url=b.report_url AND a.award_date='2006-08-30'
          AND a.staff_report_url || '#page=2'=b.native_ref ORDER BY b.id
    """, (report["staff"][1], ref, meeting))
    assert [name for name, in selections] == [
        "Bevertec CST Inc.", "Computer Horizons (Canada) Corp.", "Design Group Staffing Inc. (Operating as INTEQNA)",
        "GSI International Consulting Group", "IT/Net Toronto Inc.", "Ian Martin Limited",
        "Procom (Procom Consultants Group Limited)", "TES Contract Services inc. O/S The Employment Solution",
    ]
    prior = conn.execute("SELECT * FROM agency_bid WHERE native_ref=? ORDER BY id", (ref,)).fetchall()
    conn.execute("DELETE FROM agency_award WHERE native_ref=? AND supplier_name_raw='Ian Martin Limited'", (ref,))
    assert ttc_submissions.import_history(conn, tmp_path)["agency_award"] == 1
    assert prior == conn.execute("SELECT * FROM agency_bid WHERE native_ref=? ORDER BY id", (ref,)).fetchall()
    assert not any(ttc_submissions.import_history(conn, tmp_path).values())


@pytest.mark.parametrize("case", [
    "approval", "applicant", "count", "new name", "all", "amount", "later", "qualified", "estimated",
    "previous amendments", "amount in history", "wrong date", "other call", "mandate", "missing history",
])
def test_original_roster_requires_vote_and_separate_contract_history(conn, staged, tmp_path, case):
    item, = [r for r in ttc_submissions.reports() if "original_roster" in r]
    call, = item["calls"]
    proof = item["original_roster"]
    if case in {"approval", "applicant"}:
        if case == "approval":
            proof["motion"][-1] = "Referred"
        else:
            proof["motion"][2] = proof["motion"][2].replace("Bevertec CST Inc.", "Other")
        body = _roster_minutes(proof)
        digest = hashlib.sha256(body).hexdigest()
        (tmp_path / "agencies/ttc_history/pages" / (digest + ".html")).write_bytes(body)
        item["decision"][1] = digest
    elif case == "count":
        call["bids"].pop()
    elif case == "new name":
        call["awards"][1][0] = "Teksystems Canada Inc."
    elif case == "all":
        call["bids"].append(["Unknown", "non_compliant"])
    elif case == "amount":
        call["bids"][2].append("$5,100,000")
    elif case == "later":
        call["awards"][0][1] = "$5,277,000"
    elif case == "qualified":
        call["bids"][0][1] = "non_compliant"
    elif case == "estimated":
        call["posted_date"] = "2005-10-01"
    elif case == "wrong date":
        item["date"] = "2010-07-14"
    elif case == "other call":
        db.upsert_row(conn, AgencyAward(
            staged, "earlier", "Bevertec CST Inc.", "$5,100,000", source="ttc_board", award_date="2006-08-30",
        ), overwrite=False)
    elif case == "mandate":
        call["reference"] = item["staff"][0]
    elif case == "missing history":
        conn.execute("UPDATE background_pdf SET http_status=429 WHERE url=?", (item["staff"][0],))
    else:
        old = "Twenty-Three" if case == "previous amendments" else "$ 5,100,000.00"
        conn.execute("UPDATE background_pdf SET text=replace(text,?, 'other') WHERE url=?", (old, item["staff"][0]))
    item["review"] = ttc_confirmations.fingerprint(item, [])
    before = conn.total_changes
    with pytest.raises(ValueError):
        ttc_submissions.import_history(conn, tmp_path)
    assert conn.total_changes == before


def test_three_employer_award_keeps_original_responses_and_separate_later_term(conn, staged, tmp_path, monkeypatch):
    review = ttc_submissions.reports()
    item, = [r for r in review if "benefits" in r]
    original = {"staff": item["staff"], "calls": [dict(item["calls"][0])]}
    del original["calls"][0]["awards"]
    monkeypatch.setattr(ttc_submissions, "reports", lambda: [original if r is item else r for r in review])
    ttc_submissions.import_history(conn, tmp_path)
    ref = "9105-16-7020"
    heading, status = conn.execute("SELECT id,status FROM agency_solicitation WHERE native_ref=?", (ref,)).fetchone()
    assert status is None
    bids = rows(conn, "SELECT * FROM agency_bid ORDER BY id")
    later = rows(conn, "SELECT * FROM agency_award WHERE native_ref='3518771019' ORDER BY id")
    assert len(later) == 3
    monkeypatch.setattr(ttc_submissions, "reports", lambda: review)
    assert ttc_submissions.import_history(conn, tmp_path) == {
        "agency_solicitation": 0, "agency_bid": 0, "agency_award": 2, "portal_links": 0,
    }
    assert rows(conn, "SELECT * FROM agency_bid ORDER BY id") == bids
    assert rows(conn, "SELECT * FROM agency_award WHERE native_ref='3518771019' ORDER BY id") == later
    assert rows(conn, "SELECT id,status FROM agency_solicitation WHERE native_ref='9105-16-7020'") == [(heading, "awarded")]
    assert list(map(tuple, conn.execute("""
        SELECT supplier_name_raw,lot FROM agency_award
        WHERE native_ref=? AND award_date='2016-07-11' AND award_amount IS NULL
        AND report_url=? AND staff_report_url=? ORDER BY lot
    """, (ref, item["decision"][0], item["staff"][0])))) == [
        ("Green Shield Canada", "Category A"),
        ("The Manufacturers Life Insurance Company", "Category B"),
    ]
    assert rows(conn, "SELECT count(*), count(bid_price) FROM agency_bid WHERE native_ref='9105-16-7020'") == [(5, 0)]
    build_supplier_dimension(conn)
    count = conn.total_changes
    assert not any(ttc_submissions.import_history(conn, tmp_path).values())
    assert conn.total_changes == count


@pytest.mark.parametrize("case", [
    "no contract", "interview", "revised", "incumbent", "different vendors", "option", "estimate",
    "switched", "omitted", "future", "price", "other report", "duplicate",
])
def test_benefit_awards_require_all_participants_and_matching_categories(conn, staged, tmp_path, case):
    item, = [r for r in ttc_submissions.reports() if "benefits" in r]
    call, = item["calls"]
    history, = item["related"]
    if case == "no contract":
        conn.execute("UPDATE background_pdf SET http_status=404 WHERE url=?", (history[0],))
    elif case == "interview":
        conn.execute("UPDATE background_pdf SET text=replace(text,'the adjusted scores','other') WHERE url=?",
                     (item["staff"][0],))
    elif case == "revised":
        conn.execute("UPDATE background_pdf SET text=replace(text,'The Board approved','Deferred') WHERE url=?",
                     (item["decision"][0],))
    elif case == "incumbent":
        conn.execute("UPDATE background_pdf SET text=replace(text,'incumbent','other') WHERE url=?", (history[0],))
    elif case == "different vendors":
        text = item["benefits"]["contracts"][1].replace("same recommended vendors", "other suppliers")
        item["benefits"]["contracts"][1] = text
        conn.execute("UPDATE background_pdf SET text=replace(text,'same recommended vendors','other suppliers') WHERE url=?",
                     (history[0],))
    elif case == "option":
        item["date"] = "2022-01-01"
    elif case == "estimate":
        call["awards"][0][1] = "$15,141,000"
    elif case == "switched":
        call["awards"][0][0] = "The Manufacturers Life Insurance Company"
    elif case == "omitted":
        call["awards"].pop()
    elif case == "future":
        call["awards"][1][2] = "Categories B and C"
    elif case == "price":
        call["bids"][2][2] = "$23,786,000"
    elif case == "other report":
        item["related"][0] = item["staff"]
    else:
        db.upsert_row(conn, AgencyAward(
            staged, "other", "Green Shield Canada", source="ttc_board", report_url=item["decision"][0],
        ), overwrite=False)
    item["review"] = ttc_confirmations.fingerprint(item, [])
    count = conn.total_changes
    with pytest.raises(ValueError):
        ttc_submissions.import_history(conn, tmp_path)
    assert conn.total_changes == count


def test_completion_retains_both_price_columns_and_the_chosen_scope(conn, staged, tmp_path, monkeypatch):
    review = ttc_submissions.reports()
    item, = [r for r in review if "completion" in r]
    original = {"staff": item["staff"], "calls": [dict(item["calls"][0])]}
    for key in ("lump_sum", "awards"):
        del original["calls"][0][key]
    monkeypatch.setattr(ttc_submissions, "reports", lambda: [original if r is item else r for r in review])
    ttc_submissions.import_history(conn, tmp_path)
    build_supplier_dimension(conn)
    before = rows(conn, "SELECT * FROM agency_bid WHERE native_ref='A35-17' ORDER BY id")
    assert len(before) == 3
    heading, = conn.execute("SELECT id FROM agency_solicitation WHERE native_ref='A35-17'").fetchone()
    monkeypatch.setattr(ttc_submissions, "reports", lambda: review)
    assert ttc_submissions.import_history(conn, tmp_path) == {
        "agency_solicitation": 0, "agency_bid": 3, "agency_award": 1, "portal_links": 0,
    }
    assert rows(conn, "SELECT id,status FROM agency_solicitation WHERE native_ref='A35-17'") == [(heading, "awarded")]
    assert before == rows(conn, "SELECT * FROM agency_bid WHERE native_ref='A35-17' AND lot IS NULL ORDER BY id")
    assert rows(conn, """
        SELECT a.bidder_name_raw,a.bid_price,b.bid_price,b.status
        FROM agency_bid a JOIN agency_bid b USING(buyer_id,native_ref,bidder_name_raw)
        WHERE a.native_ref='A35-17' AND a.price_header='TOTAL BID PRICE' AND a.lot IS NULL
          AND b.price_header='LUMP SUM BID PRICE' AND b.lot='Lump sum work only'
          AND a.report_url=b.report_url AND a.result_stage<>b.result_stage ORDER BY a.id
    """) == [
        ("Grascan Construction Ltd", "$20,500,082.00", "$14,745,109.13", "compliant"),
        ("The State Group", "$21,668,940.98", "$15,498,461.00", "not_stated"),
        ("Black and McDonald Limited", "$20,596,526.14", "$17,212,024.68", "not_stated"),
    ]
    build_supplier_dimension(conn)
    assert rows(conn, """
        SELECT DISTINCT a.supplier_name_raw,a.award_amount,a.award_amount_numeric,a.award_date,a.lot
        FROM agency_award a JOIN agency_bid b USING(buyer_id,native_ref,supplier_id,lot)
        WHERE a.native_ref='A35-17' AND b.report_url=a.staff_report_url AND a.report_url<>b.report_url
    """) == [("Grascan Construction Ltd.", "$14,745,109.13 including HST", 14745109.13, "2016-12-20",
             "Lump sum work only")]
    ids = rows(conn, "SELECT id FROM agency_award WHERE native_ref='A35-17'")
    conn.execute("DELETE FROM agency_bid WHERE native_ref='A35-17' AND lot IS NOT NULL AND status='compliant'")
    assert ttc_submissions.import_history(conn, tmp_path)["agency_bid"] == 1
    assert ids == rows(conn, "SELECT id FROM agency_award WHERE native_ref='A35-17'")
    assert not any(ttc_submissions.import_history(conn, tmp_path).values())


@pytest.mark.parametrize("case", [
    "decision", "motion", "table", "scope", "date", "entire", "duplicate", "stated",
    "price", "reversed", "reduced", "missing", "supplier", "another contract", "unknown",
])
def test_completion_needs_matched_reduced_price_and_dated_adoption(conn, staged, tmp_path, case):
    item, = [r for r in ttc_submissions.reports() if "completion" in r]
    call, = item["calls"]
    if case in ("decision", "motion", "table", "scope"):
        key, term = {
            "decision": ("decision", "approved the recommendation"),
            "motion": ("related", "Approved"),
            "table": ("staff", "$15,498,461.00"),
            "scope": ("staff", "not being considered for award"),
        }[case]
        url = item["related"][0][0] if key == "related" else item[key][0]
        conn.execute("UPDATE background_pdf SET text=replace(text,?, 'other') WHERE url=?", (term, url))
    elif case == "date":
        item["date"] = "2017-01-18"
    elif case == "entire":
        call["awards"][0][1] = "$20,500,082.00"
    elif case == "duplicate":
        db.upsert_row(conn, AgencyAward(
            staged, "other", "Grascan Construction Ltd", "$14,745,109.13", source="ttc_board",
            report_url=item["decision"][0],
        ), overwrite=False)
    elif case == "stated":
        call["bids"][1][1] = "compliant"
    elif case == "price":
        call["bids"][0][2] = "$14,745,109.13"
    elif case == "reversed":
        call["lump_sum"].reverse()
    elif case == "reduced":
        call["lump_sum"][1][2] = "$14,745,109.13"
    elif case == "missing":
        call["lump_sum"].pop()
    elif case == "supplier":
        call["awards"][0][0] = "Black and McDonald Limited"
    elif case == "another contract":
        call["reference"] = "C13SB17600"
    elif case == "unknown":
        call["lump_sum"][1][1] = "compliant"
    item["review"] = ttc_confirmations.fingerprint(item, [])
    before = conn.total_changes
    with pytest.raises(ValueError):
        ttc_submissions.import_history(conn, tmp_path)
    assert conn.total_changes == before


def test_approved_works_keep_bid_prices_and_leave_disputed_contract_price_open(conn, staged, tmp_path, monkeypatch):
    review = [r for r in ttc_submissions.reports() if "works_vote" in r]
    initial = []
    for report in review:
        call = dict(report["calls"][0])
        del call["awards"]
        initial.append({"staff": report["staff"], "calls": [call]})
    monkeypatch.setattr(ttc_submissions, "reports", lambda: initial)
    assert ttc_submissions.import_history(conn, tmp_path)["agency_bid"] == 10
    build_supplier_dimension(conn)
    bids = rows(conn, "SELECT * FROM agency_bid ORDER BY id")
    ids = rows(conn, "SELECT id FROM agency_solicitation ORDER BY id")
    monkeypatch.setattr(ttc_submissions, "reports", lambda: review)
    assert ttc_submissions.import_history(conn, tmp_path) == {
        "agency_solicitation": 0, "agency_bid": 0, "agency_award": 2, "portal_links": 0,
    }
    build_supplier_dimension(conn)
    assert rows(conn, "SELECT * FROM agency_bid ORDER BY id") == bids
    assert rows(conn, "SELECT id FROM agency_solicitation WHERE status='awarded' ORDER BY id") == ids
    assert rows(conn, """
        SELECT a.native_ref,supplier_name_raw,award_date,bid_price,award_amount,award_amount_numeric
        FROM agency_award a JOIN agency_bid b USING(buyer_id,native_ref,supplier_id)
        WHERE a.staff_report_url=b.report_url AND a.report_url LIKE '%/board-meetings-%'
        ORDER BY a.native_ref
    """) == [
        ("A45-14", "Buttcon Limited", "2012-11-21", "$5,921,200.00", "$5,921,200.00", 5921200.0),
        ("H1-15", "Matheson Constructors", "2013-01-21", "$2,836,300.00", None, None),
    ]
    assert rows(conn, "SELECT count(*) FROM agency_bid WHERE status='non_compliant'") == [(2,)]
    before = conn.total_changes
    assert not any(ttc_submissions.import_history(conn, tmp_path).values())
    assert conn.total_changes == before


@pytest.mark.parametrize("case", [
    "staff", "table", "policy", "adoption", "elevator", "amendment", "date", "price", "rounding",
    "lower", "offer", "garage", "disputed", "vote", "bid", "duplicate", "signature",
])
def test_works_vote_requires_the_specific_contract_and_adoption(conn, staged, tmp_path, monkeypatch, case):
    ref = "H1-15" if case in ("garage", "vote", "offer", "disputed", "bid", "duplicate") else "A45-14"
    item, = [r for r in ttc_submissions.reports() if "works_vote" in r and r["calls"][0]["reference"] == ref]
    monkeypatch.setattr(ttc_submissions, "reports", lambda: [item])
    call, = item["calls"]
    proof = item["works_vote"]
    if case in ("staff", "table", "policy"):
        term = {"staff": "authorize the award", "table": "TENDERED PRICE", "policy": "Referred to"}[case]
        doc = item["related"][1] if case == "policy" else item["staff"]
        conn.execute("UPDATE background_pdf SET text=replace(text,?,'other') WHERE url=?", (term, doc[0]))
    elif case in ("adoption", "elevator", "amendment", "garage", "vote"):
        doc = item["related"][0] if case == "adoption" else item["decision"]
        pages = tmp_path / "agencies/ttc_history/pages"
        term = {
            "adoption": "1953", "elevator": "Buttcon Limited", "amendment": "review the procurement process",
            "garage": "$2,386,300.00", "vote": "Approved",
        }[case]
        text = (pages / (doc[1] + ".html")).read_text()
        assert term in text
        data = text.replace(term, "other").encode()
        doc[1] = hashlib.sha256(data).hexdigest()
        (pages / (doc[1] + ".html")).write_bytes(data)
    elif case == "date":
        item["date"] = "2012-12-19"
    elif case == "price":
        call["awards"][0][1] = "$5,932,500.00"
    elif case == "rounding":
        call["awards"][0][1] = "$5.9 million"
    elif case == "lower":
        call["bids"][1][1] = "not_stated"
    elif case == "offer":
        call["awards"][0][1] = "$2,836,300.00"
    elif case == "disputed":
        call["awards"][0][1] = proof["minute_amount"]
    elif case == "bid":
        call["bids"][1][2] = proof["minute_amount"]
    elif case == "duplicate":
        db.upsert_row(conn, AgencyAward(
            staged, "other", "Matheson Constructors", "$2,386,300.00", source="ttc_board",
        ), overwrite=False)
    elif case == "signature":
        proof["confirmed"] = item["date"]
    item["review"] = ttc_confirmations.fingerprint(item, [])
    before = conn.total_changes
    with pytest.raises(ValueError):
        ttc_submissions.import_history(conn, tmp_path)
    assert conn.total_changes == before


def test_salt_condition_keeps_original_ttc_bid_and_council_total_separate(conn, staged, tmp_path, monkeypatch):
    item, = [r for r in ttc_submissions.reports() if "salt" in r]
    original = dict(item["calls"][0])
    del original["awards"], original["closing_date"]
    monkeypatch.setattr(ttc_submissions, "reports", lambda: [{"staff": item["staff"], "calls": [original]}])
    ttc_submissions.import_history(conn, tmp_path)
    build_supplier_dimension(conn)
    before = rows(conn, "SELECT * FROM agency_bid")
    heading, = conn.execute("SELECT id FROM agency_solicitation").fetchone()
    monkeypatch.setattr(ttc_submissions, "reports", lambda: [item])
    assert ttc_submissions.import_history(conn, tmp_path)["agency_award"] == 1
    assert rows(conn, "SELECT * FROM agency_bid") == before
    assert rows(conn, """
        SELECT s.id,s.native_ref,s.status,s.posted_date,s.closing_date,b.bid_price,a.supplier_name_raw,
               a.award_amount,a.award_date,a.report_url
        FROM agency_solicitation s JOIN agency_bid b USING(buyer_id,native_ref)
        JOIN agency_award a USING(buyer_id,native_ref) WHERE a.staff_report_url=b.report_url
    """) == [(
        heading, item["staff"][0], "awarded", "2005-07-14", "2005-07-25", "$679,500.00",
        "Canadian Salt Company Limited", "$748,000", "2005-09-21", item["decision"][0],
    )]
    assert not rows(conn, "SELECT 1 FROM background_pdf WHERE url LIKE '%/cc050928/%'")
    count = conn.total_changes
    assert not any(ttc_submissions.import_history(conn, tmp_path).values())
    assert conn.total_changes == count


@pytest.mark.parametrize("case", [
    "missing", "new digest", "foreign", "conflict", "approval", "staff", "table", "party", "price", "day",
    "scope", "closed", "vote", "total", "reversal", "bid", "duplicate", "other close", "city reference",
])
def test_salt_condition_needs_the_matching_council_clause_and_ttc_limit(conn, staged, tmp_path, monkeypatch, case):
    item, = [r for r in ttc_submissions.reports() if "salt" in r]
    monkeypatch.setattr(ttc_submissions, "reports", lambda: [item])
    call, = item["calls"]
    city, = item["related"]
    staff = item["staff"][0]
    root = tmp_path / "agencies/ttc_history"
    path = root / "documents" / (city[1] + ".pdf")
    if case == "missing":
        path.unlink()
    elif case == "new digest":
        path.write_bytes(b"changed")
    elif case == "foreign":
        city[0] = city[0].replace("cl029", "cl028")
    elif case == "conflict":
        db.upsert_row(conn, BackgroundPdf(city[0], kind="other", sha256="b" * 64), overwrite=False)
    elif case in ("approval", "party", "price", "day", "closed", "scope"):
        term = {
            "approval": "without amendment", "party": "Canadian Salt Company", "price": "$38,143,804.19",
            "day": "September 28", "closed": "July 25", "scope": "Non-Caking Agent",
        }[case]
        text = path.read_text()
        assert term in text
        data = text.replace(term, "unknown").encode()
        city[1] = hashlib.sha256(data).hexdigest()
        (path.parent / (city[1] + ".pdf")).write_bytes(data)
    elif case in ("staff", "table"):
        term = "3,750" if case == "staff" else "$144,375.00"
        conn.execute("UPDATE background_pdf SET text=replace(text,?,'missing') WHERE url=?", (term, staff))
    elif case == "vote":
        doc = item["decision"]
        path = root / "pages" / (doc[1] + ".html")
        data = path.read_bytes().replace(b"Approved", b"Deferred")
        doc[1] = hashlib.sha256(data).hexdigest()
        (path.parent / (doc[1] + ".html")).write_bytes(data)
    elif case == "total":
        call["awards"][0][1] = item["salt"]["city_amount"]
    elif case == "reversal":
        call["awards"][0][1] = "$679,500.00"
    elif case == "bid":
        call["bids"][0][2] = "$748,000"
    elif case == "duplicate":
        db.upsert_row(conn, AgencyAward(staged, "6619-05-3277", "Canadian Salt Company Limited",
                                        "$748,000", source="ttc_board"), overwrite=False)
    elif case == "other close":
        ttc_submissions.import_history(conn, tmp_path)
        conn.execute("UPDATE agency_solicitation SET closing_date='2005-07-26'")
    elif case == "city reference":
        call["reference"] = "6619-05-3277"
    item["review"] = ttc_confirmations.fingerprint(item, [])
    before = conn.total_changes
    with pytest.raises((ValueError, FileNotFoundError)):
        ttc_submissions.import_history(conn, tmp_path)
    assert conn.total_changes == before


def test_medical_order_preserves_three_year_offers_and_distinct_prior_approvals(conn, staged, tmp_path, monkeypatch):
    item, = [r for r in ttc_submissions.reports() if "medical" in r]
    call = dict(item["calls"][0])
    del call["awards"]
    monkeypatch.setattr(ttc_submissions, "reports", lambda: [{"staff": item["staff"], "calls": [call]}])
    ttc_submissions.import_history(conn, tmp_path)
    build_supplier_dimension(conn)
    bids = rows(conn, "SELECT * FROM agency_bid ORDER BY id")
    heading, = conn.execute("SELECT id FROM agency_solicitation").fetchone()
    monkeypatch.setattr(ttc_submissions, "reports", lambda: [item])
    assert ttc_submissions.import_history(conn, tmp_path) == {
        "agency_solicitation": 0, "agency_bid": 0, "agency_award": 3, "portal_links": 0,
    }
    build_supplier_dimension(conn)
    assert rows(conn, "SELECT id,status FROM agency_solicitation") == [(heading, "awarded")]
    assert rows(conn, "SELECT * FROM agency_bid ORDER BY id") == bids
    assert rows(conn, "SELECT bid_price_numeric FROM agency_bid ORDER BY id") == [
        (342000,), (363150,), (481320,), (486900,),
    ]
    report = item["staff"][0]
    assert rows(conn, """
        SELECT a.lot,award_amount,award_date,a.report_url,staff_report_url FROM agency_award a
        JOIN agency_bid b USING(buyer_id,native_ref,supplier_id) WHERE b.bidder_name_raw='MDS Executive Health Services'
        AND b.bid_price_numeric=342000 ORDER BY a.award_amount_numeric
    """) == [
        ("Interim extension through April 30, 2005", "$30,000", None, report, None),
        ("Original one-year limit", "$125,000", None, report, None),
        ("Extension from May 1, 2005 to April 30, 2007", "$352,000", "2005-04-06", item["decision"][0], report),
    ]
    assert rows(conn, "SELECT count(*),sum(award_amount_numeric) FROM agency_award") == [(3, 507000.0)]
    ids = rows(conn, "SELECT id FROM agency_award WHERE award_date IS NULL ORDER BY id")
    conn.execute("DELETE FROM agency_award WHERE award_date IS NOT NULL")
    assert ttc_submissions.import_history(conn, tmp_path)["agency_award"] == 1
    assert rows(conn, "SELECT id FROM agency_award WHERE award_date IS NULL ORDER BY id") == ids
    count = conn.total_changes
    assert not any(ttc_submissions.import_history(conn, tmp_path).values())
    assert conn.total_changes == count


@pytest.mark.parametrize("case", [
    "original", "interim", "performed", "extension", "table", "vote", "day", "name", "aggregate", "sum",
    "option", "first", "intermediate", "proposal", "incomplete", "different key", "repeat", "report",
])
def test_medical_approval_requires_the_named_previous_amounts_and_option_vote(conn, staged, tmp_path, monkeypatch, case):
    item, = [r for r in ttc_submissions.reports() if "medical" in r]
    monkeypatch.setattr(ttc_submissions, "reports", lambda: [item])
    proof = item["medical"]
    call, = item["calls"]
    staff = item["staff"][0]
    if case in ("original", "interim", "performed", "extension", "table"):
        term = {"original": "February 2004", "interim": "approved by staff", "performed": "591",
                "extension": "$102,000", "table": "$ 342,000.00"}[case]
        conn.execute("UPDATE background_pdf SET text=replace(text,?,'other') WHERE url=?", (term, staff))
    elif case == "vote":
        doc = item["decision"]
        pages = tmp_path / "agencies/ttc_history/pages"
        data = (pages / (doc[1] + ".html")).read_bytes().replace(b"Approved", b"Received")
        doc[1] = hashlib.sha256(data).hexdigest()
        (pages / (doc[1] + ".html")).write_bytes(data)
    elif case == "day":
        item["date"] = "2005-05-01"
    elif case == "name":
        call["awards"][0][0] = "Medisys Health Group"
    elif case == "aggregate":
        call["awards"][0][1] = "$507,000"
    elif case == "sum":
        proof["ceiling"] = "$352,000"
    elif case == "option":
        call["awards"][0][1] = "$228,000"
    elif case == "first":
        proof["previous"][0][0] = "$125,400"
    elif case == "intermediate":
        proof["previous"][1][0] = "$155,000"
    elif case == "proposal":
        call["bids"][0][2] = "$ 125,000.00"
    elif case == "incomplete":
        call["bids"].append(["Unknown", "not_stated", "$ 675,000"])
    elif case == "different key":
        call["reference"] = "medical"
    elif case in ("repeat", "report"):
        db.upsert_row(conn, AgencyAward(
            staged, "other", "MDS Executive Health Services", "$30,000" if case == "repeat" else "$2,000",
            source="ttc_board", report_url=staff if case == "report" else None,
        ), overwrite=False)
    item["review"] = ttc_confirmations.fingerprint(item, [])
    before = conn.total_changes
    with pytest.raises(ValueError):
        ttc_submissions.import_history(conn, tmp_path)
    assert conn.total_changes == before


def test_clrv_upgrade_preserves_the_cancelled_bids_and_negotiated_options(conn, staged, tmp_path, monkeypatch):
    work = [r for r in ttc_submissions.reports() if "refurbishment" in r or "propulsion" in r]
    item, = [r for r in work if "propulsion" in r]
    initial = dict(item["calls"][0])
    del initial["closing_date"], initial["awards"]
    monkeypatch.setattr(ttc_submissions, "reports", lambda: [{"staff": item["staff"], "calls": [initial]}])
    ttc_submissions.import_history(conn, tmp_path)
    build_supplier_dimension(conn)
    heading, = conn.execute("SELECT id FROM agency_solicitation").fetchone()
    original = rows(conn, "SELECT * FROM agency_bid ORDER BY id")
    monkeypatch.setattr(ttc_submissions, "reports", lambda: list(reversed(work)))
    assert ttc_submissions.import_history(conn, tmp_path) == {
        "agency_solicitation": 1, "agency_bid": 2, "agency_award": 1, "portal_links": 0,
    }
    build_supplier_dimension(conn)
    assert original == rows(conn, "SELECT * FROM agency_bid ORDER BY id LIMIT 6")
    assert rows(conn, "SELECT id,posted_date,closing_date FROM agency_solicitation WHERE status='awarded'") == [
        (heading, "2004-08-26", "2005-03-17"),
    ]
    assert rows(conn, """
        SELECT a.award_amount_numeric,b.bid_price_numeric FROM agency_award a JOIN agency_bid b
        USING(buyer_id,native_ref,supplier_id,lot)
    """) == [(26146639, 26146639.20)]
    monkeypatch.setattr(ttc_submissions, "reports", lambda: work)
    count = conn.total_changes
    assert not any(ttc_submissions.import_history(conn, tmp_path).values())
    assert conn.total_changes == count


@pytest.mark.parametrize("case", [
    "option", "authority", "price", "close", "date", "day", "prototype", "bidder", "second compliant", "missing",
    "duplicate", "city", "phase", "conditions", "vote", "city close", "negotiation", "units", "cover", "table",
])
def test_propulsion_requires_city_commitment_and_dated_execution(conn, staged, tmp_path, monkeypatch, case):
    item, = [r for r in ttc_submissions.reports() if "propulsion" in r]
    monkeypatch.setattr(ttc_submissions, "reports", lambda: [item])
    meeting, clause, status = item["related"]
    call, = item["calls"]
    proof = item["propulsion"]
    root = tmp_path / "agencies/ttc_history"
    if case in ("option", "authority", "price", "bidder"):
        idx, value = {
            "option": (2, "Negotiated option 2, 102 units"),
            "authority": (1, proof["limit"]),
            "price": (1, "$26,146,639.20"),
            "bidder": (0, "Bombardier Inc."),
        }[case]
        call["awards"][0][idx] = value
    elif case == "close":
        call["closing_date"] = "2005-10-26"
    elif case == "date":
        item["date"] = "2005-09-21"
    elif case == "prototype":
        proof["prototype"] = "$26,146,639"
    elif case == "second compliant":
        call["bids"][1][1] = "compliant"
    elif case == "missing":
        (root / "documents" / (clause[1] + ".pdf")).unlink()
    elif case == "duplicate":
        db.upsert_row(conn, AgencyAward(
            staged, "other", "Siemens Canada Limited", "$26,146,639.20", source="ttc_board",
        ), overwrite=False)
    elif case == "city":
        clause[0] = "https://www.toronto.ca/legdocs/2005/agendas/council/cc050928/pof8rpt/cl029.pdf"
    elif case in ("conditions", "vote", "city close", "units"):
        doc, term = {
            "conditions": (clause, "was adopted"), "vote": (meeting, "Approved"),
            "city close": (clause, "March 17"), "units": (clause, "102 car-sets"),
        }[case]
        folder, ext = ("documents", ".pdf") if doc is clause else ("pages", ".html")
        body = (root / folder / (doc[1] + ext)).read_bytes()
        assert term.encode() in body
        data = body.replace(term.encode(), b"missing")
        doc[1] = hashlib.sha256(data).hexdigest()
        (root / folder / (doc[1] + ext)).write_bytes(data)
    else:
        doc, term = {
            "phase": (status, "prototyping"), "negotiation": (item["staff"], "cancel the RFP"),
            "cover": (item["staff"], "$3,500,000"), "day": (item["decision"], "October 26, 2005"),
            "table": (item["decision"], "102 $26,146,639"),
        }[case]
        conn.execute("UPDATE background_pdf SET text=replace(text,?,'unknown') WHERE url=?", (term, doc[0]))
    item["review"] = ttc_confirmations.fingerprint(item, [])
    before = conn.total_changes
    with pytest.raises((ValueError, FileNotFoundError)):
        ttc_submissions.import_history(conn, tmp_path)
    assert conn.total_changes == before


@pytest.mark.parametrize("case", [
    "estimate", "approval amount", "live award", "vote", "cancellation", "another reference", "duplicate", "changed",
])
def test_refurbishment_preserves_the_superseded_authority_only_as_context(conn, staged, tmp_path, monkeypatch, case):
    item, = [r for r in ttc_submissions.reports() if "refurbishment" in r]
    monkeypatch.setattr(ttc_submissions, "reports", lambda: [item])
    call, = item["calls"]
    proof = item["refurbishment"]
    if case in ("estimate", "approval amount"):
        call["bids"][0].append(proof["estimate"] if case == "estimate" else proof["authorization"])
    elif case == "live award":
        del call["cancelled"]
        call["awards"] = [[call["bids"][0][0], proof["authorization"]]]
    elif case == "vote":
        doc = item["decision"]
        pages = tmp_path / "agencies/ttc_history/pages"
        data = (pages / (doc[1] + ".html")).read_bytes().replace(b"p32pd06771", b"other")
        doc[1] = hashlib.sha256(data).hexdigest()
        (pages / (doc[1] + ".html")).write_bytes(data)
    elif case == "cancellation":
        conn.execute("UPDATE background_pdf SET text=replace(text,'P32PD06771','other') WHERE url=?",
                     (item["staff"][0],))
    elif case == "another reference":
        call["reference"] = "P32PJ04832"
    elif case == "duplicate":
        db.upsert_row(conn, AgencyAward(
            staged, "other", call["bids"][0][0], "$41,983,432.00", source="ttc_board", award_date=item["date"],
        ), overwrite=False)
    elif case == "changed":
        call["bids"][0][0] = "Bombardier Inc."
    item["review"] = ttc_confirmations.fingerprint(item, [])
    before = conn.total_changes
    with pytest.raises(ValueError):
        ttc_submissions.import_history(conn, tmp_path)
    assert conn.total_changes == before


def test_scarborough_consultants_link_the_two_notices_and_keep_pricing_out_of_the_proposals(
    conn, staged, tmp_path, monkeypatch,
):
    base = "https://www.merx.com/public/supplier/interception/view-notice/"
    for number, title, posted, closing in [
        ("879703465", "P11PT14862 - FE85-2 - SCARBOROUGH SUBWAY EXTENSION TUNNEL DESIGN", "2014-09-23", "2014-10-28"),
        ("879555137", "P11PN15883 - FE85-7 - Scarborough Subway Extension - Project Controls", "2015-10-05", "2015-10-29"),
    ]:
        db.upsert_row(conn, PortalListing(staged, base + number, source="merx", title=title,
                                         posted_date=posted, closing_date=closing), overwrite=False)
    notices = list(conn.execute("SELECT * FROM portal_listing"))
    links = [link.copy() for link in reviewed_links("ttc_board") if link["native_ref"] in ("FE85-2", "FE85-7")]
    for link in links:
        link["sha256"], = conn.execute("SELECT sha256 FROM background_pdf WHERE url=?", (link["report_url"],)).fetchone()
    monkeypatch.setattr("toronto_bids.linking.agency_portal.reviewed_links", lambda source: links)
    assert ttc_submissions.import_history(conn, tmp_path)["portal_links"] == 2
    assert rows(conn, """SELECT native_ref,portal_url FROM agency_solicitation
                         WHERE native_ref IN ('FE85-2','FE85-7') ORDER BY native_ref""") == [
        ("FE85-2", base + "879703465"), ("FE85-7", base + "879555137"),
    ]
    assert rows(conn, """SELECT native_ref,count(*),count(bid_price) FROM agency_bid
                         WHERE native_ref IN ('FE85-2','FE85-7') GROUP BY native_ref ORDER BY native_ref""") == [
        ("FE85-2", 3, 0), ("FE85-7", 4, 0),
    ]
    assert rows(conn, """SELECT bidder_name_raw,status FROM agency_bid WHERE native_ref IN ('FE85-2','FE85-7')
                         AND status='not_stated' ORDER BY bidder_name_raw""") == [
        ("MMM Group – Jacobs Associates Joint Venture", "not_stated"), ("RCM Technologies Canada Corp.", "not_stated"),
    ]
    assert rows(conn, """SELECT supplier_name_raw,award_amount_numeric,award_date FROM agency_award
                         WHERE native_ref IN ('FE85-2','FE85-7') AND lot LIKE '%upset limit%'
                         ORDER BY native_ref,supplier_name_raw""") == [
        ("Hatch Mott MacDonald Limited", 30000000, "2014-12-09"),
        ("Comtech Group Inc.", 10000000, "2016-10-27"),
        ("Stantec Consulting Ltd.", 10000000, "2016-10-27"),
        ("Turner & Townsend cm2r Inc., operating as Turner & Townsend", 10000000, "2016-10-27"),
    ]
    assert list(conn.execute("SELECT * FROM portal_listing")) == notices
    assert not any(ttc_submissions.import_history(conn, tmp_path).values())


def test_fe85_2_applies_each_increase_once_without_reissuing_the_balance(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT award_amount_numeric,award_date FROM agency_award
                          WHERE native_ref='FE85-2' ORDER BY award_amount_numeric""") == [
        (118650, None), (477388.35, None), (2000000, None), (7500000, "2019-04-11"), (30000000, "2014-12-09"),
    ]
    assert rows(conn, """SELECT supplier_name_raw FROM agency_award
                         WHERE native_ref='FE85-2' AND award_date='2019-04-11'""") == [("Hatch Corporation",)]
    assert rows(conn, "SELECT count(*) FROM agency_bid WHERE native_ref='FE85-2'") == [(3,)]
    assert not any(ttc_submissions.import_history(conn, tmp_path).values())


def test_earlier_sap_contracts_keep_the_original_providers_and_separate_the_implementation_budget(
    conn, staged, tmp_path,
):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT native_ref,supplier_name_raw,award_amount,award_date
                         FROM agency_award WHERE native_ref IN ('P25PW12844','P25PL14793','P25PX15779')
                         ORDER BY native_ref""") == [
        ("P25PL14793", "itelligence Business Solutions Canada, Inc.", None, None),
        ("P25PW12844", "Software AG (Canada) Inc.", None, None),
        ("P25PX15779", "IBM", "$9,095,370.00", "2016-03-23"),
    ]
    assert rows(conn, """SELECT native_ref,status,posted_date,closing_date,portal_url FROM agency_solicitation
                         WHERE native_ref IN ('P25PL14793','P25PW12844') ORDER BY native_ref""") == [
        ("P25PL14793", "awarded", None, None, None),
        ("P25PW12844", "awarded", None, None, None),
    ]
    assert not rows(conn, "SELECT 1 FROM agency_bid WHERE native_ref IN ('P25PL14793','P25PW12844')")
    assert sum(ttc_submissions.import_history(conn, tmp_path).values()) == 0


def test_exact_sap_proposal_number_needs_both_reports_and_one_unchanged_merx_notice(
    conn, staged, tmp_path, monkeypatch,
):
    url = "https://www.merx.com/public/supplier/interception/view-notice/879549598"
    title = "P25PL14793 - CONSULTANT ADVISOR - SAP PROGRAM"
    db.upsert_row(conn, PortalListing(staged, url, source="merx", title=title,
                                     posted_date="2014-06-12", closing_date="2014-07-29"), overwrite=False)
    links = [link.copy() for link in reviewed_links("ttc_board") if link["native_ref"] == "P25PL14793"]
    for link in links:
        for key in ("report", "confirmation"):
            digest, = conn.execute("SELECT sha256 FROM background_pdf WHERE url=?", (link[key + "_url"],)).fetchone()
            link["sha256" if key == "report" else "confirmation_sha256"] = digest
    monkeypatch.setattr("toronto_bids.linking.agency_portal.reviewed_links", lambda source: links)
    db.upsert_row(conn, PortalListing(staged, "repost", title="P25-PL-14793 amended", source="merx"), overwrite=False)
    assert ttc_submissions.import_history(conn, tmp_path)["portal_links"] == 0
    conn.execute("DELETE FROM portal_listing WHERE portal_url='repost'")
    for statement in (
        "UPDATE agency_solicitation SET posted_date='2014-06-12'",
        "UPDATE agency_solicitation SET closing_date='2014-07-29'",
        "UPDATE portal_listing SET posted_date='2014-06-11'",
        "UPDATE portal_listing SET closing_date='2014-07-30'",
        "UPDATE portal_listing SET title='P25PL14793 - DIFFERENT PROJECT'",
        "UPDATE agency_award SET report_url='unrelated' WHERE native_ref='P25PL14793'",
        "UPDATE agency_award SET supplier_name_raw='Different' WHERE native_ref='P25PL14793'",
        "UPDATE agency_award SET award_amount='$1' WHERE native_ref='P25PL14793'",
        "UPDATE agency_award SET award_date='2024-01-01' WHERE native_ref='P25PL14793'",
        "UPDATE agency_award SET lot='Other contract' WHERE native_ref='P25PL14793'",
        "INSERT INTO agency_award(buyer_id,native_ref,source,supplier_name_raw,report_url) "
        "SELECT buyer_id, native_ref, source, 'Other', report_url FROM agency_award WHERE native_ref='P25PL14793'",
        "UPDATE background_pdf SET sha256='replaced' WHERE url IN "
        "(SELECT report_url FROM agency_award WHERE native_ref='P25PL14793')",
    ):
        conn.execute("SAVEPOINT changed")
        conn.execute(statement)
        assert ttc_submissions.agency_portal.apply_reviewed_links(conn, staged, "ttc_board") == 0
        conn.execute("ROLLBACK TO changed")
        conn.execute("RELEASE changed")
    assert ttc_submissions.import_history(conn, tmp_path)["portal_links"] == 1
    assert rows(conn, """SELECT portal_url,posted_date,closing_date FROM agency_solicitation
                         WHERE native_ref='P25PL14793'""") == [(url, None, None)]
    assert sum(ttc_submissions.import_history(conn, tmp_path).values()) == 0


@pytest.mark.parametrize("pattern", ["%Program_Management_Services_for_SA.pdf%", "%System_Integrator_Services%"])
def test_two_earlier_sap_contracts_require_both_accounts(conn, staged, tmp_path, pattern):
    conn.execute("UPDATE background_pdf SET text=replace(text,'P25PL14793','OTHER') WHERE url LIKE ?", (pattern,))
    before = conn.total_changes
    with pytest.raises(ValueError, match="Missing TTC confirmation"):
        ttc_submissions.import_history(conn, tmp_path)
    assert conn.total_changes == before


def test_mcnicoll_cancellation_preserves_the_replacement_and_its_four_bidders(conn, staged, tmp_path):
    report = next(r for r in ttc_submissions.reports() if r.get("reissued_as") == "P31ZA20258")
    staff = report["staff"][0]
    later = "P31ZA20258"
    for vendor in ["Bouygues Energies & Services", "Dexterra", "ENGIE Services Inc.", "TEAM Group"]:
        db.upsert_row(conn, AgencyBid(staged, later, vendor, source="ttc_board", report_url=staff), overwrite=False)
    db.upsert_row(conn, AgencyAward(staged, later, "ENGIE Services Inc.", "$28.6 million", source="ttc_board",
                                    award_date="2021-09-15", report_url=staff), overwrite=False)
    for n in range(2):
        ttc_submissions.import_history(conn, tmp_path)
        build_supplier_dimension(conn)
        assert rows(conn, """SELECT s.status, posted_date, closing_date, b.bidder_name_raw, b.supplier_id,
                                     b.bid_price, b.result_stage FROM agency_solicitation s
                             JOIN agency_bid b USING(native_ref) WHERE native_ref='P31PE19964'""") == [
            ("cancelled", None, None, "[unnamed bidder]", None, None, "Cancelled request for proposals"),
        ]
        assert rows(conn, "SELECT count(*) FROM agency_bid WHERE native_ref='P31ZA20258'") == [(4,)]
        assert rows(conn, """SELECT native_ref, supplier_name_raw, award_amount FROM agency_award
                             WHERE report_url LIKE '%McNicoll_Bus_Garage_Facility_Maintenance%'""") == [
            (later, "ENGIE Services Inc.", "$28.6 million"),
        ]
    conn.execute("UPDATE background_pdf SET text=replace(text, 'one bid', 'several bids') WHERE url=?", (staff,))
    with pytest.raises(ValueError, match="TTC"):
        ttc_submissions.import_history(conn, tmp_path)


def test_eam_prequalification_is_distinct_from_final_proposals(conn, staged, tmp_path):
    for _ in range(2):
        ttc_submissions.import_history(conn, tmp_path)
        assert rows(conn, """SELECT result_stage, status, count(*), count(bid_price)
                             FROM agency_bid WHERE native_ref='P25PU22310'
                             GROUP BY result_stage, status ORDER BY 1, 2""") == [
            ("Board report", "compliant", 1, 0), ("Board report", "non_compliant", 1, 0),
            ("Prequalification passed", "not_stated", 4, 0),
        ]
        assert rows(conn, """SELECT bidder_name_raw FROM agency_bid WHERE native_ref='P25PU22310'
                             AND lot='RFSQ issued June 30, 2022' ORDER BY 1""") == [
            ("Jacobs Consulting Canada Inc. (Jacobs)",), ("KPMG LLP (KPMG)",),
            ("SNC-Lavalin Operations and Maintenance Inc. (SNC)",), ("WSP Canada Inc. (WSP)",),
        ]
        assert rows(conn, """SELECT count(*),sum(award_amount_numeric) FROM agency_award
                             WHERE native_ref='P25PU22310'""") == [(1, 7155703)]
    conn.execute("UPDATE background_pdf SET text=replace(text, 'WSP Canada', 'Other') WHERE url LIKE '%TTC_EAM_%'")
    with pytest.raises(ValueError, match="TTC"):
        ttc_submissions.import_history(conn, tmp_path)


def test_recess_register_keeps_supplier_limits_separate_from_prior_awards(conn, staged, tmp_path):
    for _ in range(2):
        ttc_submissions.import_history(conn, tmp_path)
        assert rows(conn, """
            SELECT native_ref, count(*), round(sum(award_amount_numeric), 2), award_date
            FROM agency_award WHERE report_url LIKE '%Delegation_of_Authority_Exercised_during_the_Board_Recess%'
            GROUP BY native_ref, award_date ORDER BY 1
        """) == [
            ("C25PZ21472", 1, 3585000, "2022-09-20"),
            ("M06BF22330", 7, 8325000, "2022-11-11"),
            ("M06BL22332", 7, 21027000, "2022-11-30"),
            ("P01PA18856", 1, 1524993, "2022-11-30"),
            ("P08BK17389", 1, 1010000, "2022-11-30"),
            ("P76SG20934", 1, 5221983.39, "2022-11-24"),
            ("P81AD22504", 1, 15100000, "2022-11-29"),
            ("T03CB18255", 1, 564498.26, "2022-11-30"),
            ("T06AE22241", 1, 6380902.48, "2022-10-19"),
        ]
        assert rows(conn, """SELECT supplier_name_raw, award_amount, lot FROM agency_award
                             WHERE native_ref='P01PA18856'""") == [
            ("Publicis Canada Inc.", "$1,524,993", "PU396655 increase"),
        ]
        assert rows(conn, """SELECT award_amount, lot FROM agency_award
                             WHERE native_ref='M06BL22332' AND supplier_name_raw='Neopart Transit LLC'""") == [
            ("$104,000 CAD", "Printed equivalent of $76,000 USD"),
        ]
        assert rows(conn, """SELECT native_ref, bidder_name_raw, status, bid_price FROM agency_bid
                             WHERE report_url LIKE '%Delegation_of_Authority_Exercised_during_the_Board_Recess%'""") == [
            ("T06AE22241", "Bombardier", "compliant", None),
        ]
        assert not rows(conn, "SELECT 1 FROM agency_award WHERE native_ref IN ('P52CF22476','OSS-00559105')")


@pytest.mark.parametrize("change", ["approval", "amount", "allocation", "date", "conflict"])
def test_recess_approvals_require_the_reviewed_cells_and_clean_references(conn, staged, tmp_path, change):
    report = next(item for item in ttc_submissions.reports() if item.get("recess"))
    url = report["staff"][0]
    if change in ("approval", "amount", "date"):
        old = {"approval": "approved by the Chief Executive Officer", "amount": "$1,524,993",
               "date": "November 30, 2022"}[change]
        conn.execute("UPDATE background_pdf SET text=replace(text, ?, 'removed') WHERE url=?", (old, url))
    elif change == "allocation":
        call = next(c for c in report["calls"] if c["reference"] == "M06BF22330")
        call["awards"][0][1], call["awards"][1][1] = call["awards"][1][1], call["awards"][0][1]
    else:
        db.upsert_row(conn, AgencyAward(staged, "P01PA18856", "Other", "$1", source="ttc_board"), overwrite=False)
    total = conn.total_changes
    with pytest.raises(ValueError):
        ttc_submissions.import_history(conn, tmp_path)
    assert conn.total_changes == total


def test_ttc_printed_references_preserve_the_distinct_merx_and_board_dates(conn, staged, tmp_path, monkeypatch):
    refs = {"P31PE19964", "T03CB18255", "P08BK17389", "P01PA18856"}
    review = [l.copy() for l in reviewed_links("ttc_board") if l["native_ref"] in refs]
    assert {l["native_ref"] for l in review} == refs
    for link in review:
        url = link["report_url"]
        link["sha256"], = conn.execute("SELECT sha256 FROM background_pdf WHERE url=?", (url,)).fetchone()
        db.upsert_row(conn, PortalListing(staged, link["portal_url"], link["native_ref"], link["portal_title"],
                                          posted_date=link["portal_posted_date"],
                                          closing_date=link["portal_closing_date"], source="merx"), overwrite=False)
    monkeypatch.setattr("toronto_bids.linking.agency_portal.reviewed_links", lambda source: review)
    for change in (
        "UPDATE portal_listing SET posted_date='2010-01-01'",
        "UPDATE portal_listing SET closing_date=NULL",
        "UPDATE portal_listing SET title='similar'",
        "UPDATE portal_listing SET native_ref='old'",
    ):
        conn.execute("SAVEPOINT trial")
        conn.execute(change)
        assert ttc_submissions.import_history(conn, tmp_path)["portal_links"] == 0
        conn.execute("ROLLBACK TO trial")
        conn.execute("RELEASE trial")
    # A second notice with the same reference blocks just the one match.
    db.upsert_row(conn, PortalListing(staged, "duplicate", "P01PA18856", "Duplicate", source="merx"), overwrite=False)
    assert ttc_submissions.import_history(conn, tmp_path)["portal_links"] == 3
    conn.execute("DELETE FROM portal_listing WHERE portal_url='duplicate'")
    original = rows(conn, "SELECT * FROM portal_listing ORDER BY id")
    assert ttc_submissions.import_history(conn, tmp_path)["portal_links"] == 1
    assert ttc_submissions.import_history(conn, tmp_path)["portal_links"] == 0
    assert rows(conn, "SELECT * FROM portal_listing ORDER BY id") == original
    assert rows(conn, """SELECT s.native_ref, s.posted_date, s.closing_date, s.status
                         FROM agency_solicitation s JOIN portal_listing p USING(portal_url)
                         WHERE p.native_ref=s.native_ref ORDER BY 1""") == [
        ("P01PA18856", None, None, "awarded"), ("P08BK17389", None, None, "awarded"),
        ("P31PE19964", None, None, "cancelled"), ("T03CB18255", None, None, "awarded"),
    ]


def test_bloor_yonge_separates_the_award_and_increases_without_double_counting_limits(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT title,status,posted_date,closing_date,portal_url FROM agency_solicitation
                         WHERE native_ref='S85-42'""") == [
        ("Bloor-Yonge Station Capacity Enhancement", "awarded", None, None, None),
    ]
    assert rows(conn, """SELECT award_date,award_amount,lot FROM agency_award
                         WHERE native_ref='S85-42' AND supplier_name_raw='AECOM Canada Ltd.'
                         ORDER BY award_date""") == [
        ("2016-04-15", "$4,000,000.00", "Original contract"),
        ("2020-01-31", "$1,700,000.00", "Amendment 6"),
        ("2020-02-25", "$12,000,000.00", "Amendment 7"),
        ("2022-02-15", "$1,996,700.26", "Amendment 9"),
        ("2022-07-14", "$4,000,000", "July 2022 increase"),
    ]
    assert rows(conn, """SELECT count(*),round(sum(award_amount_numeric),2) FROM agency_award
                         WHERE native_ref='S85-42'""") == [(5, 23696700.26)]
    assert not rows(conn, "SELECT 1 FROM agency_bid WHERE native_ref='S85-42'")
    assert not any(ttc_submissions.import_history(conn, tmp_path).values())


@pytest.mark.parametrize("problem", ["supplier", "schedule", "vote", "total", "narrative", "duplicate"])
def test_bloor_yonge_needs_both_decisions_and_the_itemized_limits(conn, staged, tmp_path, problem):
    item, = (r for r in ttc_submissions.reports() if "capacity" in r)
    if problem == "supplier":
        item["calls"][0]["awards"][0][0] = "Other"
    elif problem == "schedule":
        conn.execute("UPDATE background_pdf SET text=replace(text,'Feb 18/22','Feb 18/21') WHERE url=?",
                     (item["staff"][0],))
    elif problem == "vote":
        conn.execute("UPDATE background_pdf SET text='' WHERE url=?", (item["related"][1][0],))
    elif problem in ("total", "narrative"):
        if problem == "total":
            item["capacity"]["final_limit"] = "$19,696,700.26"
        else:
            item["capacity"]["history"][-1][1] = "$1,996,799.26"
        item["review"] = ttc_confirmations.fingerprint(item, [])
    else:
        db.upsert_row(conn, AgencyAward(staged, "P11PZ15871", "AECOM Canada Ltd.", "$4,000,000.00",
                                       source="merx", award_date="2016-04-15"), overwrite=False)
    with pytest.raises(ValueError, match="TTC"):
        ttc_submissions.import_history(conn, tmp_path)
    assert not rows(conn, "SELECT 1 FROM agency_award WHERE native_ref='S85-42'")


def test_bloor_yonge_links_only_the_unique_ttc_contract_and_merx_number(conn, staged, tmp_path, monkeypatch):
    url = "https://www.merx.com/public/supplier/interception/view-notice/879542662"
    title = "P11PZ15871 - S85-42 - BLOOR-YONGE STATION CAPACITY ENHANCEMENT"
    db.upsert_row(conn, PortalListing(staged, url, source="merx", title=title, posted_date="2015-10-06",
                                     closing_date="2015-11-17"), overwrite=False)
    link, = (r.copy() for r in reviewed_links("ttc_board") if r["native_ref"] == "S85-42")
    link["sha256"], = conn.execute("SELECT sha256 FROM background_pdf WHERE url=?", (link["report_url"],)).fetchone()
    monkeypatch.setattr("toronto_bids.linking.agency_portal.reviewed_links", lambda source: [link])
    db.upsert_row(conn, PortalListing(staged, "repost", title="Other work under S85–42", source="merx"),
                  overwrite=False)
    assert ttc_submissions.import_history(conn, tmp_path)["portal_links"] == 0
    conn.execute("DELETE FROM portal_listing WHERE portal_url='repost'")
    for statement in (
        "INSERT INTO portal_listing(buyer_id,portal_url,source,title) SELECT buyer_id,'copy','merx',"
        "'S85‑42_REPOST' FROM portal_listing",
        "INSERT INTO portal_listing(buyer_id,portal_url,source,title) SELECT buyer_id,'copy','merx',"
        "'P11‑PZ‑15871_REPOST' FROM portal_listing",
        "UPDATE portal_listing SET title='P11PZ15871 - S85-45 - BLOOR-YONGE STATION CAPACITY ENHANCEMENT'",
        "UPDATE portal_listing SET native_ref='P11PZ15871'",
        "UPDATE portal_listing SET closing_date='2015-11-18'",
        "UPDATE portal_listing SET posted_date='2015-10-07'",
        "UPDATE agency_solicitation SET posted_date='2015-10-06'",
        "UPDATE agency_solicitation SET closing_date='2015-11-17'",
        "UPDATE background_pdf SET sha256='replaced'",
        "INSERT INTO portal_listing(buyer_id,portal_url,source,title) SELECT buyer_id,'copy','merx',"
        "'P11-PZ-15871 repost' FROM portal_listing",
        "INSERT INTO portal_listing(buyer_id,portal_url,source,native_ref) SELECT buyer_id,'copy','merx',"
        "'S85-42' FROM portal_listing",
    ):
        conn.execute("SAVEPOINT revised")
        conn.execute(statement)
        assert ttc_submissions.agency_portal.apply_reviewed_links(conn, staged, "ttc_board") == 0
        conn.execute("ROLLBACK TO revised")
        conn.execute("RELEASE revised")
    assert ttc_submissions.import_history(conn, tmp_path)["portal_links"] == 1
    assert rows(conn, """SELECT portal_url,posted_date,closing_date FROM agency_solicitation
                         WHERE native_ref='S85-42'""") == [(url, None, None)]
    assert not any(ttc_submissions.import_history(conn, tmp_path).values())


@pytest.mark.parametrize("change", [
    "original_day", "original_title", "number", "supplier", "increase_and_total",
    "earlier_day", "committee_day", "final_day", "blank_vote", "wrong_stage",
])
def test_bloor_yonge_revised_register_still_requires_the_printed_votes(conn, staged, tmp_path, change):
    item, = (r for r in ttc_submissions.reports() if "capacity" in r)
    call, = item["calls"]
    review = item["capacity"]
    if change == "original_day":
        review["history"][0][2] = "2014-04-15"
    if change == "original_title":
        call["title"] = "Different station"
    if change == "number":
        call["reference"] = "S85-45"
    if change == "supplier":
        call["awards"][0][0] = "Another consultant"
    if change == "increase_and_total":
        call["awards"][0][1] = "$5,000,000"
        review["final_limit"] = "$24,696,700.26"
    if change == "earlier_day":
        review["history"][2][2] = "2020-03-03"
    if change == "committee_day":
        review["history"][3][2] = "2022-02-18"
    if change == "final_day":
        item["date"] = "2022-07-15"
    if change == "blank_vote":
        review["evidence"][1] = []
        review["evidence"][3] = []
    if change == "wrong_stage":
        review["history"][2][0] = "Amendment 8"
    item["review"] = ttc_confirmations.fingerprint(item, [])
    with pytest.raises(ValueError, match="TTC"):
        ttc_submissions.import_history(conn, tmp_path)
    assert not rows(conn, "SELECT 1 FROM agency_award")


@pytest.mark.parametrize("ref, url", [
    ("other", "https://www.merx.com/public/supplier/interception/view-notice/879542662"),
    ("P11PZ15871", "https://example.org/report"),
    ("P11-PZ-15871", "https://example.org/report"),
    ("S85‑42", "https://example.org/report"),
    ("https://www.merx.com/public/supplier/interception/view-notice/879542662", "unrelated"),
])
def test_bloor_yonge_blocks_an_existing_result_under_either_identifier(conn, staged, tmp_path, ref, url):
    db.upsert_row(conn, AgencyAward(staged, ref, "AECOM Canada Ltd.", "$23,696,700.26",
                                   source="merx", report_url=url), overwrite=False)
    with pytest.raises(ValueError, match="TTC"):
        ttc_submissions.import_history(conn, tmp_path)
    assert not rows(conn, "SELECT 1 FROM agency_award WHERE source='ttc_board'")


def test_bloor_yonge_does_not_block_an_independent_equal_limit_in_another_year(conn, staged, tmp_path):
    db.upsert_row(conn, AgencyAward(staged, "OTHER", "AECOM Canada Ltd.", "$4,000,000",
                                   source="merx", award_date="2025-05-20"), overwrite=False)
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """SELECT count(*) FROM agency_award WHERE native_ref IN ('OTHER','S85-42')
                         AND award_amount_numeric=4000000""") == [(3,)]


def test_fleet_increases_stay_with_the_two_original_merx_calls(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    bus, = [r[0] for r in conn.execute(
        "SELECT native_ref FROM agency_award WHERE award_date='2014-04-30' AND award_amount_numeric=32638072.50"
    )]
    query = """
        SELECT native_ref,award_date,supplier_name_raw,award_amount_numeric FROM agency_award
        WHERE native_ref IN (?,?) AND award_date > '2014-06-01' AND staff_report_url<>report_url
        ORDER BY award_date, supplier_name_raw
    """
    assert list(map(tuple, conn.execute(query, (bus, "P34PZ13766")))) == [
        (bus, "2015-02-25", "Nova Bus, a Division of Volvo Group Canada Inc. (Nova)", 30010975),
        (bus, "2015-07-29", "Nova Bus, a Division of Volvo Group Canada Inc. (Nova)", 67215995.56),
        (bus, "2016-05-31", "Nova Bus, a Division of Volvo Group Canada Inc. (Nova)", 65203067.68),
        (bus, "2016-11-30", "Nova Bus, a Division of Volvo Group Canada Inc. (Nova)", None),
        ("P34PZ13766", "2017-07-12", "Associated Toronto Taxi-Cab Co-operative Limited", 26000000),
        ("P34PZ13766", "2017-07-12", "Beck Taxi Ltd.", 41000000),
    ]
    assert conn.execute(
        "SELECT count(*) FROM agency_bid WHERE native_ref IN (?,?)", (bus, "P34PZ13766")
    ).fetchone()[0] == 6
    assert conn.execute("""
        SELECT count(*) FROM agency_award WHERE native_ref IN (?,?)
        AND award_amount_numeric IN (66000000,81000000,96000000,216000000,185602800.97,185422800.97,170505800.97)
    """, (bus, "P34PZ13766")).fetchone()[0] == 0
    assert rows(conn, """
        SELECT award_amount, value_confidential, lot FROM agency_award
        WHERE award_date='2016-11-30' AND lot LIKE 'C32PM13774%'
    """) == [(None, 0, "C32PM13774 amendment, 285 additional buses (published amounts disagree)")]
    existing = rows(conn, "SELECT id, first_seen FROM agency_award ORDER BY id")
    conn.execute("DELETE FROM agency_award WHERE award_date='2017-07-12' AND native_ref='P34PZ13766'")
    assert ttc_submissions.import_history(conn, tmp_path)["agency_award"] == 2
    assert len(set(existing) & set(rows(conn, "SELECT id, first_seen FROM agency_award"))) == len(existing) - 2


@pytest.mark.parametrize("issue", [
    "total", "extra increase", "wrong option", "lost allowance", "wrong date", "wrong supplier",
    "withdrawn", "earlier deferral", "missing contract", "reassigned", "pooled amount",
    "reused vote", "repeated supplier", "C32PM13774", "C34PZ14798", "other supplier spelling",
    "unfunded", "unconfirmed", "unreceived", "override", "wrong conditional date", "missing conditional",
    "second amount", "second printed", "second unpriced", "new solicitation", "repeat bid", "other bid reference", "omitted schedule", "omitted evidence",
])
def test_fleet_changes_stop_on_reused_or_conflicting_evidence(conn, staged, tmp_path, issue):
    bus, taxi = (i for i in ttc_submissions.reports()
                 if "fleet" in i and i["calls"][0].get("reference") != "C31PA16912")
    if issue == "total":
        bus["fleet"][1][2] = "$63,447,995.56"
    elif issue == "extra increase":
        bus["fleet"].append(bus["fleet"][0])
    elif issue == "wrong option":
        bus["fleet"][1][1] = 50
    elif issue == "lost allowance":
        bus["fleet"][2][3].pop()
    elif issue == "wrong date":
        bus["fleet"][0][0] = "2015-02-24"
    elif issue == "wrong supplier":
        bus["calls"][0]["awards"][0][0] = "Other"
    elif issue == "withdrawn":
        bus["fleet_evidence"][3][0][1] = bus["fleet_evidence"][3][0][1].split("adopted ")[1]
    elif issue == "earlier deferral":
        taxi["fleet_evidence"][3].pop(0)
    elif issue == "missing contract":
        taxi["fleet"].pop()
    elif issue == "reassigned":
        taxi["fleet"][1][2] = taxi["fleet"][0][2]
    elif issue == "pooled amount":
        taxi["fleet"][1][3] = "$96,000,000"
    elif issue == "unfunded":
        bus["fleet_evidence"][9].pop()
    elif issue == "unconfirmed":
        bus["fleet_evidence"][10].clear()
    elif issue == "unreceived":
        bus["fleet_evidence"][12].clear()
    elif issue == "override":
        bus["conditional"][2] = "$185,422,800.97"
    elif issue == "wrong conditional date":
        bus["conditional"][0] = "2017-09-05"
    elif issue == "missing conditional":
        del bus["conditional"]
    elif issue.startswith("second "):
        value = {"second printed": "$185,602,800.97", "second amount": "$185,422,800.97",
                 "second unpriced": None}[issue]
        db.upsert_row(conn, AgencyAward(
            staged, "other reference", "Nova Bus", value, award_date="2016-11-30", source="ttc_board",
        ), overwrite=False)
    elif issue == "omitted schedule":
        del taxi["fleet"]
    elif issue == "omitted evidence":
        del bus["fleet_evidence"]
    elif issue == "new solicitation":
        db.upsert_row(conn, AgencySolicitation(
            staged, "Contract C34PZ14797", source="ttc_board",
        ), overwrite=False)
    elif issue in ("repeat bid", "other bid reference"):
        db.upsert_row(conn, AgencyBid(
            staged, "P34PZ13766" if issue == "repeat bid" else "C34PZ14798", "Beck",
            report_url=taxi["related"][-2][0] if issue == "repeat bid" else "unrelated", source="ttc_board",
        ), overwrite=False)
    elif issue == "reused vote":
        db.upsert_row(conn, AgencyAward(
            staged, "other reference", "Other", "$1", report_url=bus["related"][1][0], source="ttc_board",
        ), overwrite=False)
    elif issue == "repeated supplier":
        db.upsert_row(conn, AgencyAward(
            staged, "other reference", "Beck Taxi Ltd.", "$41,000,000", award_date="2017-07-12", source="ttc_board",
        ), overwrite=False)
    elif issue == "other supplier spelling":
        db.upsert_row(conn, AgencyAward(
            staged, "earlier reference", "Beck Taxi Limited (Beck)", "$41,000,000", award_date="2017-07-12",
            source="ttc_board",
        ), overwrite=False)
    else:
        item = bus if issue == "C32PM13774" else taxi
        award = item["fleet"][0 if item is bus else 1]
        db.upsert_row(conn, AgencyAward(
            staged, issue, "Nova" if item is bus else "Beck Taxi", award[2 if item is bus else 3],
            award_date=award[0], source="ttc_board",
        ), overwrite=False)
    for item in bus, taxi:
        item["review"] = ttc_confirmations.fingerprint(item, [])
    before = conn.total_changes
    with pytest.raises(ValueError):
        ttc_submissions.import_history(conn, tmp_path)
    assert before == conn.total_changes


def test_fleet_repairs_keep_the_sole_quote_separate_from_both_changes(conn, staged, tmp_path):
    ttc_submissions.import_history(conn, tmp_path)
    assert rows(conn, """
        SELECT title,status,posted_date,closing_date,portal_url FROM agency_solicitation
        WHERE native_ref='C31PA16912'
    """) == [("Repair and Replacement of SRT Carbody (XL5004)", "awarded", None, None, None)]
    assert rows(conn, """
        SELECT bidder_name_raw, bid_price, result_stage, status FROM agency_bid WHERE native_ref='C31PA16912'
    """) == [("Bombardier", None, "Sole-source RFQ for 26 SRT vehicles", "not_stated")]
    assert rows(conn, """
        SELECT supplier_name_raw,award_date,award_amount_numeric,lot FROM agency_award
        WHERE native_ref='C31PA16912' AND report_url<>staff_report_url ORDER BY award_date
    """) == [
        ("Bombardier", "2017-04-20", 6040671.52, "XL5004 increase, 26 SRT vehicles including allowance"),
        ("Bombardier Transportation", "2018-05-08", 5303979.88, "XL5004 increase, 58 trucks including HST"),
    ]
    before = conn.total_changes
    assert not any(ttc_submissions.import_history(conn, tmp_path).values())
    assert before == conn.total_changes


@pytest.mark.parametrize("mistake", [
    "base", "resulting total", "other PO", "different contract", "second vendor", "without quote",
    "missing component", "other date", "XL5004", "other reference", "wrong date on call",
])
def test_fleet_repair_review_has_one_order_and_two_verified_votes(conn, staged, tmp_path, mistake):
    item, = [i for i in ttc_submissions.reports() if i["calls"][0].get("reference") == "C31PA16912"]
    call, = item["calls"]
    if mistake == "base":
        call["bids"][0].append("$4,996,211.38")
    elif mistake == "resulting total":
        item["fleet"][0][2] = "$13,942,448.33"
    elif mistake == "other PO":
        call["reference"] = "C31PA16913"
    elif mistake == "different contract":
        call["title"] = call["title"].replace("XL5004", "XL5003")
    elif mistake == "second vendor":
        call["bids"].append(["Other", "not_stated"])
    elif mistake == "without quote":
        item["fleet_evidence"][0].pop(-2)
    elif mistake == "missing component":
        item["fleet_evidence"][2].pop()
    elif mistake == "other date":
        item["date"] = "2017-01-25"
    elif mistake == "wrong date on call":
        call["posted_date"] = "2017-01-25"
    elif mistake == "XL5004":
        db.upsert_row(conn, AgencySolicitation(staged, "OEM XL5004", source="ttc_board"), overwrite=False)
    else:
        db.upsert_row(conn, AgencyAward(
            staged, "C31PA16913", "Bombardier", "$5,303,979.88", award_date="2018-05-08", source="ttc_board",
        ), overwrite=False)
    item["review"] = ttc_confirmations.fingerprint(item, [])
    before = conn.total_changes
    with pytest.raises(ValueError):
        ttc_submissions.import_history(conn, tmp_path)
    assert before == conn.total_changes


@pytest.mark.parametrize("case", [
    "first contract", "first order", "report page", "other bidder", "decision page", "other source",
    "Nova without date", "disputed total", "contract number", "new tender", "early sedan vote",
])
def test_fleet_source_pages_and_contract_numbers_cannot_create_second_results(conn, staged, tmp_path, case):
    bus, taxi, repairs = [item for item in ttc_submissions.reports() if "fleet" in item]
    original = repairs["staff"][0] + "#page=4"
    first = bus["related"][0][0] + "#page=1"
    if case in {"first contract", "first order"}:
        row = AgencyAward(
            staged, repairs["staff"][0] if case == "first contract" else "other", "Bombardier", "$6,040,671.52",
            report_url=repairs["decision"][0] + "#page=1", source="ttc_board",
        )
    elif case in {"report page", "other bidder"}:
        row = AgencyBid(staged, original if case == "report page" else "other", "Bombardier",
                        report_url=original, source="ttc_board")
    elif case == "decision page":
        row = AgencyAward(staged, "other", "Nova", None, report_url=bus["related"][1][0] + "#page=1",
                          source="ttc_board")
    elif case == "other source":
        row = AgencyAward(staged, "other", "Nova", None, staff_report_url=first, source="ttc_board")
    elif case == "Nova without date":
        row = AgencyAward(staged, first, "Nova", "$30,010,975", staff_report_url=first,
                          report_url=bus["related"][1][0] + "#page=1", source="ttc_board")
    elif case == "disputed total":
        row = AgencyAward(staged, bus["related"][6][0] + "#page=1", "Nova Bus", "$185,602,800.97",
                          report_url=bus["related"][7][0] + "#page=1", source="ttc_board")
    elif case == "contract number":
        row = AgencySolicitation(staged, "OEM XL-5004", source="ttc_board")
    elif case == "new tender":
        row = AgencySolicitation(staged, "other", portal_url=first, source="ttc_board")
    else:
        row = AgencyAward(staged, taxi["decision"][0] + "#page=1", "Beck Taxi", "$40,000,000",
                          source="ttc_board")
    db.upsert_row(conn, row, overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError):
        ttc_submissions.import_history(conn, tmp_path)
    assert conn.total_changes == before

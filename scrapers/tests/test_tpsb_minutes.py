"""Exact competition and voting evidence from complete Toronto Police meeting packages."""

from copy import deepcopy
import hashlib
import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf, PortalListing
from toronto_bids.sources import tpsb_minutes as minutes
from toronto_bids.store import db


def rows(conn, sql):
    return list(map(tuple, conn.execute(sql)))


@pytest.fixture
def held(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["toronto-police-service"]
    data = deepcopy(minutes.manifest())
    folder = tmp_path / "agencies/tpsb"
    folder.mkdir(parents=True)
    for name in data["packages"]:
        url = minutes.UPLOADS + name
        digest = hashlib.sha256(url.encode()).hexdigest()
        data["packages"][name] = digest
        for change in data["changes"]:
            if change["path"].split("#")[0] == name:
                change["parent_sha256"] = digest
        (folder / (digest + ".pdf")).write_bytes(url.encode())
        db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
    for item in data["calls"].values():
        if "notice" not in item:
            continue
        posted, closed = item.get("conflicting_dates", (item.get("posted"), item["closed"]))
        db.upsert_row(conn, PortalListing(
            buyer, item["notice"], native_ref=item["portal_ref"], title=item.get("portal_title", item["title"]),
            posted_date=posted, closing_date=closed, source="merx",
        ), overwrite=False)
        day = item.get("portal_award_date", item["date"])
        for name in item.get("portal_awards", []):
            db.upsert_row(conn, AgencyAward(
                buyer, item["notice"], name, item["portal_amount"], source="merx",
                award_date=item.get("portal_award_dates", {}).get(name, day), report_url=item["portal_report"],
            ), overwrite=False)
    monkeypatch.setattr(minutes, "manifest", lambda: data)
    conn.commit()
    return buyer


def changes(conn):
    for change in minutes.manifest()["changes"]:
        url = minutes.UPLOADS + change["path"]
        parent = url.split("#page=")[0]
        db.upsert_row(conn, BackgroundPdf(parent, kind="agency_board", sha256=change["parent_sha256"]), overwrite=False)
        db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=change["sha256"]), overwrite=False)
        contract = dict(reference=change.get("reference"), title=change["title"], bids=[],
                        decision_date=change["date"], awards=[dict(supplier_name=change["supplier"],
                                                                    amount_raw=change["amount"])])
        if change.get("hardware"):
            contract.update(decision_date=None, declared_submissions=2,
                            bids=[dict(supplier_name=change["supplier"], status="compliant")])
        elif change["ref"] == "R.F.P.Q. # 2021-05":
            contract.update(posted_date="2021-11-15", closed_date="2021-12-10",
                            prequalified=["Niche Technology Inc."])
        db.mark_extracted(conn, change["sha256"], EXTRACTOR_VERSION, json.dumps({"contracts": [contract]}))


def test_minutes_report_offers_separately_from_amended_and_unit_values(conn, held, tmp_path):
    assert minutes.import_history(conn, tmp_path) == {
        "agency_solicitation": 53, "agency_bid": 185, "agency_award": 52,
    }
    assert rows(conn, """SELECT supplier_name_raw,award_amount,award_date FROM agency_award
                       WHERE native_ref='1284054-18' AND report_url LIKE '%mar26.pdf#page=8'
                         AND staff_report_url LIKE '%november22.pdf'""") == [
        ("Drs. Schweigert and Dykeman", None, "2019-03-26"),
    ]
    assert rows(conn, "SELECT count(*) FROM agency_bid WHERE native_ref='1284054-18'") == [(5,)]
    assert rows(conn, """SELECT b.bid_price,b.price_header,b.hst_basis,a.award_amount FROM agency_bid b
                       JOIN agency_award a USING(native_ref)
                       WHERE b.native_ref='1233724-17' AND b.bid_price IS NOT NULL""") == [
        ("$477,300", "lump sum net of tax rebate", None, "$530,000"),
    ]
    assert rows(conn, """SELECT native_ref,award_amount,award_amount_numeric FROM agency_award
                       WHERE native_ref IN ('1191330-16','1213911-17') ORDER BY native_ref""") == [
        ("1191330-16", "$754,700", 754700.0), ("1213911-17", "$3.14 per voucher (plus applicable taxes)", None),
    ]
    assert rows(conn, "SELECT award_date FROM agency_award WHERE native_ref='1230502-17'") == [(None,)]
    assert rows(conn, "SELECT count(*),count(award_amount),count(lot) FROM agency_award WHERE native_ref='1262899-18'") == [(2, 0, 2)]
    build_supplier_dimension(conn)
    before = conn.total_changes
    assert not any(minutes.import_history(conn, tmp_path).values())
    assert conn.total_changes == before


def test_52_division_keeps_scored_roster_separate_from_tender_and_increase(conn, held, tmp_path):
    minutes.import_history(conn, tmp_path)
    assert rows(conn, """
        SELECT s.native_ref,s.status,s.posted_date,s.closing_date,s.portal_url IS NOT NULL
        FROM agency_solicitation s WHERE s.native_ref IN ('1152115-15','1159262-15') ORDER BY s.native_ref
    """) == [
        ("1152115-15", None, "2015-04-17", "2015-05-04", 1),
        ("1159262-15", "awarded", None, "2015-09-24", 0),
    ]
    assert rows(conn, """
        SELECT bidder_name_raw FROM agency_bid WHERE native_ref='1152115-15'
          AND result_stage='Selected on prequalification score' AND bid_price IS NULL
          AND report_url LIKE '%682015-07-16.pdf#page=88' ORDER BY bidder_name_raw
    """) == [
        ("Brown Daniels Associates Incorporated",), ("Buttcon Limited",),
        ("DPI Construction Management Incorporated",), ("MJ Dixon Construction Limited",),
        ("Steelcore Construction Limited",), ("Struct-Con Construction Limited",), ("The Atlas Corporation",),
    ]
    assert rows(conn, """
        SELECT bidder_name_raw,bid_price_numeric,price_header,status FROM agency_bid
        WHERE native_ref='1159262-15' AND report_url LIKE '%70minutes_oct19_public.pdf#page=48'
    """) == [("DPI Construction Management Incorporated", 8237945.38, "net of rebate", "compliant")]
    assert rows(conn, """
        SELECT native_ref,award_date,award_amount_numeric,report_url LIKE '%acminutes_june17_public.pdf#page=173'
        FROM agency_award WHERE native_ref IN ('1152115-15','1159262-15') ORDER BY award_date
    """) == [
        ("1159262-15", "2015-10-19", 8237945.38, 0),
        ("1159262-15", "2016-06-17", 400000, 1),
    ]


def test_gartner_second_stage_has_one_named_bid_and_only_the_first_year_approved(conn, held, tmp_path):
    minutes.import_history(conn, tmp_path)
    assert rows(conn, """
        SELECT b.bidder_name_raw,b.bid_price,a.award_amount_numeric,a.award_date,a.lot
        FROM agency_bid b JOIN agency_award a USING (native_ref)
        WHERE b.native_ref='1360462-20' AND b.report_url LIKE '%aapublic_minutes_june19.pdf#page=79'
          AND a.report_url LIKE '%aapublic_minutes_june19.pdf#page=11'
    """) == [("Gartner Canada Co.", None, 237300, "2020-06-19", "April 1, 2020 to March 31, 2021, excluding taxes")]


def test_rosters_record_named_submissions_without_contracts_or_portal_prices(conn, held, tmp_path):
    before = rows(conn, "SELECT * FROM agency_award WHERE source='merx' ORDER BY id")
    minutes.import_history(conn, tmp_path)
    assert rows(conn, """
        SELECT s.native_ref,count(*),count(b.bid_price),count(a.id)
        FROM agency_solicitation s JOIN agency_bid b USING (native_ref)
        LEFT JOIN agency_award a USING (native_ref)
        WHERE s.status IS NULL GROUP BY s.native_ref ORDER BY s.native_ref
    """) == [
        ("1142842-18", 9, 0, 0), ("1145170-14", 9, 0, 0), ("1152115-15", 7, 0, 0),
        ("1180844-17", 6, 0, 0), ("1254865-18", 6, 0, 0), ("1313148-19", 7, 0, 0),
        ("1344302-19", 12, 0, 0), ("1446535-21", 6, 0, 0), ("1453585-21", 7, 0, 0),
        ("1765908-25", 6, 0, 0), ("1831516-25", 10, 0, 0), ("R.F.P.Q. # 2021-05", 1, 0, 0),
        ("R.F.P.Q. # 2022-01", 2, 0, 0), ("R.F.P.Q. # 2023-01", 28, 0, 0),
    ]
    assert rows(conn, """
        SELECT bidder_name_raw FROM agency_bid WHERE native_ref='1453585-21'
        AND report_url LIKE '%18public_minutes_dec13.pdf#page=46' ORDER BY bidder_name_raw
    """) == [
        ("AECOM Canada Ltd.",), ("Bortolotto Design Architect Inc.",), ("Dutra Architect Inc.",),
        ("Kasian Architectural Ontario Inc.",), ("Rebanks Pepper Littlewood Architects Inc.",),
        ("The Ventin Group Limited",), ("W.H.Z.M. Architects",),
    ]
    assert rows(conn, """
        SELECT bidder_name_raw FROM agency_bid WHERE native_ref='1446535-21'
        AND bidder_name_raw='Undisclosed'
    """) == []
    assert rows(conn, "SELECT * FROM agency_award WHERE source='merx' ORDER BY id") == before


def test_short_rfpq_numbers_do_not_capture_unrelated_purchases_or_declines(conn, held, tmp_path):
    db.upsert_row(conn, AgencyBid(
        held, "R.F.P. # 2022-01", "Paladin Technologies Inc.", source="tpsb_board",
    ), overwrite=False)
    db.upsert_row(conn, PortalListing(
        held, "https://www.merx.com/inventory", "2023-01", "Property inventory", source="merx",
    ), overwrite=False)
    minutes.import_history(conn, tmp_path)
    assert rows(conn, """
        SELECT native_ref,bidder_name_raw FROM agency_bid WHERE native_ref LIKE '%2022-01' ORDER BY 1,2
    """) == [
        ("R.F.P. # 2022-01", "Paladin Technologies Inc."),
        ("R.F.P.Q. # 2022-01", "ISA Cybersecurity"), ("R.F.P.Q. # 2022-01", "Packetlabs"),
    ]
    assert rows(conn, """
        SELECT b.report_url LIKE '%#page=140', count(*) FROM agency_bid b
        JOIN agency_solicitation s USING (native_ref)
        WHERE b.native_ref='R.F.P.Q. # 2023-01' AND s.portal_url LIKE '%/0000239592'
          AND b.result_stage='Met the 75 percent prequalification threshold'
        GROUP BY 1 ORDER BY 1
    """) == [(0, 16), (1, 12)]
    assert rows(conn, """
        SELECT award_date, count(*) FROM agency_award WHERE native_ref LIKE '%/0000239592'
        AND award_amount='$1.00' GROUP BY award_date ORDER BY award_date
    """) == [("2023-05-01", 2), ("2023-05-18", 26)]
    for year, submissions in [(2022, 7), (2023, 42)]:
        item = minutes.manifest()["calls"][f"R.F.P.Q. # {year}-01"]
        assert (item["submissions"], item["declines"]) == (submissions, 1)


def test_different_architectural_deadlines_leave_the_notice_unlinked(conn, held, tmp_path):
    minutes.import_history(conn, tmp_path)
    assert rows(conn, """
        SELECT s.posted_date,s.closing_date,s.portal_url,p.posted_date,p.closing_date
        FROM agency_solicitation s JOIN portal_listing p USING (native_ref)
        WHERE s.native_ref='1254865-18'
    """) == [(None, "2018-02-23", None, "2018-02-05", "2018-03-05")]


@pytest.mark.parametrize("problem", ["closing", "title", "owner", "extra", "rfpq", "alias", "portal_date"])
def test_roster_guards_reject_overlap_or_drift_before_writes(conn, held, tmp_path, problem):
    notice = minutes.manifest()["calls"]["1254865-18"]["notice"]
    if problem == "closing":
        conn.execute("UPDATE portal_listing SET closing_date='2018-02-23' WHERE portal_url=?", (notice,))
    elif problem == "title":
        conn.execute("UPDATE portal_listing SET title='different' WHERE portal_url=?", (notice,))
    elif problem == "owner":
        db.upsert_row(conn, AgencySolicitation(held, "Other", portal_url=notice, source="tpsb_board"), overwrite=False)
    elif problem in ("extra", "rfpq"):
        ref = "RFPQ 1254865-18" if problem == "extra" else "R.F.P.Q. # 2022-01"
        db.upsert_row(conn, PortalListing(held, "https://www.merx.com/other", ref, source="merx"), overwrite=False)
    elif problem == "alias":
        db.upsert_row(conn, AgencyBid(held, "RFPQ# 2023-01", "Other bidder", source="tpsb_board"), overwrite=False)
    else:
        conn.execute("UPDATE agency_award SET award_date='2023-05-18' WHERE supplier_name_raw='IT/IQ Group'")
    before = conn.total_changes
    with pytest.raises(ValueError):
        minutes.import_history(conn, tmp_path)
    assert conn.total_changes == before


def test_psychologists_and_auto_parts_use_only_the_existing_merx_awards(conn, held, tmp_path):
    before = rows(conn, "SELECT * FROM agency_award WHERE source='merx' ORDER BY id")
    for _ in range(2):
        minutes.import_history(conn, tmp_path)
        assert rows(conn, "SELECT * FROM agency_award WHERE source='merx' ORDER BY id") == before
        assert not rows(conn, "SELECT 1 FROM agency_award WHERE native_ref IN ('1284963-18B','1295172-19')")
        assert rows(conn, """
            SELECT s.native_ref,a.supplier_name_raw,a.award_date,a.award_amount
            FROM agency_solicitation s JOIN agency_award a ON s.portal_url=a.native_ref
            WHERE s.native_ref IN ('1284963-18B','1295172-19') ORDER BY s.native_ref
        """) == [
            ("1284963-18B", "FVB-Psychologists", "2019-01-15", "Undisclosed"),
            ("1295172-19", "General Auto Parts / Bumper to Bumper", "2019-05-30", "$226,810.55"),
        ]
        assert rows(conn, """
            SELECT native_ref,bidder_name_raw,status FROM agency_bid
            WHERE native_ref IN ('1284963-18B','1295172-19') AND bid_price IS NULL
            ORDER BY native_ref,bidder_name_raw
        """) == [
            ("1284963-18B", "Calian Ltd.", "not_stated"),
            ("1284963-18B", "FVB Psychologists", "not_stated"),
            ("1284963-18B", "North York Rehabilitation Centre", "not_stated"),
            ("1284963-18B", "Sands Psychology Professional Corporation", "not_stated"),
            ("1295172-19", "Avenue Motor Works", "compliant"),
            ("1295172-19", "Davies Auto Electric Limited", "compliant"),
            ("1295172-19", "General Auto Parts", "compliant"),
            ("1295172-19", "NAPA Auto Parts", "compliant"),
            ("1295172-19", "Rhena Auto Parts", "compliant"),
        ]


def test_reissue_joint_proposal_and_superseded_east_towing_offer(conn, held, tmp_path):
    db.upsert_row(conn, PortalListing(
        held, "https://www.merx.com/cancelled", native_ref="1312301-19", source="merx",
    ), overwrite=False)
    before = rows(conn, "SELECT * FROM agency_award ORDER BY id")
    minutes.import_history(conn, tmp_path)
    assert rows(conn, "SELECT * FROM agency_award WHERE source='merx' ORDER BY id") == before
    assert rows(conn, """SELECT native_ref,count(*) FROM agency_bid WHERE native_ref IN
                       ('1312301-19', '1312301-19A', '1423357-20', '1600330-23') GROUP BY native_ref""") == [
        ("1312301-19A", 6), ("1423357-20", 3), ("1600330-23", 1),
    ]
    assert rows(conn, "SELECT count(*) FROM agency_award WHERE native_ref='1600330-23'") == [(2,)]
    assert rows(conn, """SELECT b.status,b.bid_price,a.award_amount,a.lot LIKE '%negotiations%'
                       FROM agency_bid b JOIN agency_award a ON a.native_ref=b.native_ref
                       AND a.supplier_name_raw=b.bidder_name_raw
                       WHERE b.native_ref='1698623-24' AND b.lot='East'""") == [
        ("non_compliant", None, None, 1),
    ]


def test_41_division_uses_two_distinct_references_and_incremental_changes(conn, held, tmp_path):
    minutes.import_history(conn, tmp_path)
    assert rows(conn, """SELECT native_ref,award_date,award_amount FROM agency_award
                       WHERE native_ref IN ('1298428-19','1326331-19')
                       ORDER BY native_ref,award_date""") == [
        ("1298428-19", None, "$2.3M"), ("1298428-19", "2023-05-18", "$2.0M"),
        ("1326331-19", "2020-05-21", "$6.4 Million (M)"), ("1326331-19", "2023-05-18", "$2.51 Million (M)"),
    ]
    assert rows(conn, """SELECT award_date,award_amount FROM agency_award WHERE native_ref='1147312-15'
                       ORDER BY award_date""") == [(None, None), ("2018-05-17", "approximately $335,000 annually")]
    assert rows(conn, """SELECT native_ref FROM agency_solicitation WHERE portal_url IS NULL ORDER BY native_ref""") == [
        ("1116072-11",), ("1121881-11",), ("1154304-15-2",), ("1159262-15",), ("1164121-16",),
        ("1254865-18",), ("1298428-19",), ("1339353-19",), ("1360462-20",),
    ]


@pytest.mark.parametrize("first", ["minutes", "cache"])
def test_parking_and_electrical_extensions_follow_only_their_original_calls(conn, held, tmp_path, first):
    changes(conn)
    if first == "cache":
        for change in minutes.manifest()["changes"]:
            if change.get("hardware"):
                continue
            ref = change.get("reference", minutes.UPLOADS + change["path"])
            db.upsert_row(conn, AgencySolicitation(held, ref, change["title"], "awarded", source="tpsb_board"),
                          overwrite=False)
            db.upsert_row(conn, AgencyAward(
                held, ref, change["supplier"], change["amount"], source="tpsb_board",
                award_date=change["date"], report_url=minutes.UPLOADS + change["path"],
            ), overwrite=False)
        backfill_from_extraction(conn, "tpsb")
    minutes.import_history(conn, tmp_path)
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        assert not any(minutes.import_history(conn, tmp_path).values())
        assert rows(conn, """SELECT native_ref,title,posted_date,closing_date FROM agency_solicitation
                           WHERE title LIKE '%Wireless Parking Ticket%'""") == [
            ("1185778-16", "Vendor for Wireless Parking Ticket Issuance System", "2016-11-21", "2017-01-17"),
        ]
        assert rows(conn, """SELECT award_date,award_amount FROM agency_award WHERE native_ref='1185778-16'
                           ORDER BY award_date,award_amount""") == [
            ("2017-08-24", "$2,898,100"), ("2017-08-24", "approximately $1,094,500"),
            ("2021-06-24", "$1.53M"), ("2023-06-22", "$646K"),
        ]
        assert rows(conn, """SELECT count(*),count(bid_price),sum(result_stage LIKE '%unopened%')
                           FROM agency_bid WHERE native_ref='1185778-16'""") == [(3, 0, 2)]
        assert rows(conn, """SELECT award_date,award_amount FROM agency_award WHERE native_ref='1295458-18'
                           ORDER BY award_date""") == [("2019-03-26", None), ("2024-03-18", "$4.5M")]
        assert rows(conn, """SELECT award_date,award_amount,lot LIKE '%optional%' FROM agency_award
                           WHERE native_ref='10000109-26'""") == [("2026-05-14", "$2.81 Million", 1)]
        assert rows(conn, """
            SELECT s.status,s.source,b.bidder_name_raw,b.bid_price,a.supplier_name_raw,a.award_date,a.award_amount_numeric
            FROM agency_solicitation s JOIN agency_bid b USING (native_ref) JOIN agency_award a USING (native_ref)
            WHERE s.native_ref='R.F.P.Q. # 2021-05' AND s.portal_url LIKE '%/0000212164'
              AND b.report_url LIKE '%10public_minutes_sep13.pdf#page=28'
              AND a.report_url LIKE '%PUBLIC_MINUTES_APRIL28.pdf#page=12'
              AND a.staff_report_url LIKE '%PUBLIC_MINUTES_APRIL28.pdf#page=207'
        """) == [("awarded", "tpsb_board", "Niche Technologies", None, "Niche Technology Inc.", "2023-04-28", 12400000)]
        assert not rows(conn, "SELECT native_ref FROM agency_solicitation WHERE native_ref LIKE 'https:%'")


@pytest.mark.parametrize("problem", ["digest", "role", "file", "notice", "buyer", "dates", "title", "repost",
                                     "alias", "linked", "prior", "absent_award"])
def test_missing_or_changed_evidence_stops_before_writes(conn, held, tmp_path, problem):
    item = minutes.manifest()["calls"]["1185778-16"]
    url = item["notice"]
    package = minutes.UPLOADS + item["package"]
    if problem == "digest":
        conn.execute("UPDATE background_pdf SET sha256='replacement' WHERE url=?", (package,))
    elif problem == "role":
        conn.execute("UPDATE background_pdf SET kind='other' WHERE url=?", (package,))
    elif problem == "file":
        next((tmp_path / "agencies/tpsb").glob("*.pdf")).write_bytes(b"changed")
    elif problem == "notice":
        conn.execute("DELETE FROM portal_listing WHERE portal_url=?", (url,))
    elif problem == "buyer":
        conn.execute("UPDATE portal_listing SET source='other' WHERE portal_url=?", (url,))
    elif problem == "dates":
        conn.execute("UPDATE portal_listing SET closing_date='2017-01-18' WHERE portal_url=?", (url,))
    elif problem == "title":
        conn.execute("UPDATE portal_listing SET title='different' WHERE portal_url=?", (url,))
    elif problem == "repost":
        db.upsert_row(conn, PortalListing(held, "https://www.merx.com/repost", native_ref="RFP 1185778 – 16",
                                         source="merx"), overwrite=False)
    elif problem == "alias":
        db.upsert_row(conn, AgencyBid(held, "RFP 1185778–16", "Other", source="tpsb_board"), overwrite=False)
    elif problem == "linked":
        db.upsert_row(conn, AgencySolicitation(held, "Other", portal_url=url, source="tpsb_board"), overwrite=False)
    elif problem == "absent_award":
        conn.execute("DELETE FROM agency_award WHERE source='merx'")
    else:
        db.upsert_row(conn, AgencyAward(held, "1185778-16", "Other", "$1", source="tpsb_board"), overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError):
        minutes.import_history(conn, tmp_path)
    assert conn.total_changes == before


def test_missing_original_proof_leaves_an_unrelated_extension_separate(conn, held):
    changes(conn)
    report = minutes.manifest()["calls"]["1295458-18"]
    conn.execute("UPDATE background_pdf SET sha256='changed' WHERE url=?", (minutes.UPLOADS + report["package"],))
    backfill_from_extraction(conn, "tpsb")
    assert rows(conn, """SELECT native_ref LIKE '%march18.pdf#page=71',staff_report_url,lot FROM agency_award
                       WHERE award_amount='$4.5M'""") == [(1, None, None)]


@pytest.mark.parametrize("ref,field,value", [
    ("1284963-18B", "award_date", "2018-12-18"),
    ("1284963-18B", "supplier_name_raw", "S.L. Jackson Psychology"),
    ("1295172-19", "award_amount", "$417,000"),
    ("1295172-19", "report_url", None),
    ("1295172-19", "source", "tpsb_board"),
])
def test_changed_portal_award_stops_before_writes(conn, held, tmp_path, ref, field, value):
    notice = minutes.manifest()["calls"][ref]["notice"]
    conn.execute(f"UPDATE agency_award SET {field}=? WHERE native_ref=?", (value, notice))
    before = conn.total_changes
    with pytest.raises(ValueError, match="Changed Police MERX awards"):
        minutes.import_history(conn, tmp_path)
    assert conn.total_changes == before


@pytest.mark.parametrize("problem", ["bids", "award", "new_notice", "amendment"])
def test_new_portal_results_and_missing_amendments_stop_before_writes(conn, held, tmp_path, problem):
    calls = minutes.manifest()["calls"]
    if problem == "bids":
        db.upsert_row(conn, AgencyBid(
            held, calls["1295172-19"]["notice"], "General Auto Parts", source="merx",
        ), overwrite=False)
    elif problem == "award":
        db.upsert_row(conn, AgencyAward(
            held, calls["1152115-15"]["notice"], "DPI Construction Management Incorporated", source="merx",
        ), overwrite=False)
    elif problem == "new_notice":
        db.upsert_row(conn, PortalListing(
            held, "https://www.merx.com/new", native_ref="RFT 1159262-15", source="merx",
        ), overwrite=False)
    else:
        amendment = calls["1159262-15"]["amendment"]
        conn.execute("UPDATE background_pdf SET http_status=404 WHERE url=?", (minutes.UPLOADS + amendment["package"],))
    before = conn.total_changes
    with pytest.raises(ValueError):
        minutes.import_history(conn, tmp_path)
    assert conn.total_changes == before


def test_shared_supplier_does_not_link_separate_electrical_work(conn, held, tmp_path):
    changes(conn)
    for key, ref, amount in [("2022", "Renovation", "$1,045,000"), ("2025", "1726775-25", "$9,000,000")]:
        url = minutes.UPLOADS + f"other-{key}.pdf#page=1"
        db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=key), overwrite=False)
        db.mark_extracted(conn, key, EXTRACTOR_VERSION, json.dumps({"contracts": [{
            "reference": ref, "title": "Electrical repairs", "decision_date": key + "-06-15",
            "awards": [{"supplier_name": "Stevens & Black Electrical Contractors Ltd.", "amount_raw": amount}],
        }]}))
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        minutes.import_history(conn, tmp_path)
    assert rows(conn, """SELECT native_ref,award_amount FROM agency_award
                       WHERE supplier_name_raw LIKE 'Stevens & Black%' ORDER BY award_date""") == [
        ("1295458-18", None), ("RENOVATION", "$1,045,000"), ("1295458-18", "$4.5M"), ("1726775-25", "$9,000,000"),
    ]


def test_changed_amendment_cannot_claim_an_original_contract(conn, held):
    changes(conn)
    conn.execute("""UPDATE extraction_cache SET result_json=replace(result_json,'$646K','$5M')""")
    with pytest.raises(RuntimeError, match="Police decision"):
        backfill_from_extraction(conn, "tpsb")
    assert not rows(conn, "SELECT native_ref FROM agency_award WHERE source='tpsb_board'")


@pytest.mark.parametrize("field,value", [
    ("posted_date", None), ("closed_date", "2021-12-12"), ("prequalified", ["Another firm"]),
    ("reference", "2021-05"), ("decision_date", "2022-09-13"),
])
def test_later_purchase_must_match_the_original_records_management_call(conn, held, field, value):
    changes(conn)
    [change] = [x for x in minutes.manifest()["changes"] if x["ref"] == "R.F.P.Q. # 2021-05"]
    [raw] = conn.execute("SELECT result_json FROM extraction_cache WHERE sha256=?", (change["sha256"],)).fetchone()
    data = json.loads(raw)
    data["contracts"][0][field] = value
    conn.execute("UPDATE extraction_cache SET result_json=? WHERE sha256=?", (json.dumps(data), change["sha256"]))
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="Changed Police"):
        backfill_from_extraction(conn, "tpsb")
    assert conn.total_changes == before


def test_prior_contracts_keep_initial_dates_and_separate_voucher_extensions(conn, held, tmp_path):
    minutes.import_history(conn, tmp_path)
    assert rows(conn, """SELECT native_ref,award_date,award_amount,award_amount_numeric
                       FROM agency_award WHERE native_ref IN ('1116072-11','1121881-11','1133598-13')
                       ORDER BY native_ref,award_date""") == [
        ("1116072-11", "2011-10-20", None, None),
        ("1116072-11", "2014-09-11", None, None),
        ("1116072-11", "2015-09-17", "$2.95 per voucher (plus applicable taxes)", None),
        ("1116072-11", "2016-12-19", "$3.10 per voucher (plus applicable taxes)", None),
        ("1121881-11", "2011-11-24", None, None),
        ("1121881-11", "2014-11-13", None, None),
        ("1121881-11", "2015-09-17", None, None),
        ("1133598-13", "2013-06-20", None, None),
        ("1133598-13", "2016-04-20", None, None),
    ]
    assert rows(conn, """SELECT native_ref,bidder_name_raw,bid_price FROM agency_bid
                       WHERE native_ref IN ('1116072-11','1121881-11','1133598-13')
                       ORDER BY native_ref""") == [
        ("1116072-11", "The Dry Cleaner", None), ("1133598-13", "Morneau Shepell", None),
    ]
    assert rows(conn, """SELECT count(*) FROM agency_solicitation WHERE native_ref='1133598-13'
                       AND portal_url LIKE '%/view-notice/879455394'""") == [(1,)]
    assert rows(conn, """SELECT count(*) FROM agency_award WHERE native_ref='1116072-11'
                       AND award_date='2016-12-19' AND report_url LIKE '%dec19_public.pdf#page=71'
                       AND staff_report_url LIKE '%dec19_public.pdf'""") == [(1,)]


def test_review_reports_bind_notice_years_and_keep_spending_out_of_prior_awards(conn, held, tmp_path):
    minutes.import_history(conn, tmp_path)
    assert rows(conn, """SELECT native_ref,substr(portal_url,-10) FROM agency_solicitation
                       WHERE native_ref IN ('1274522-18','1323392-20','1452763-22') ORDER BY native_ref""") == [
        ("1274522-18", "0000101474"), ("1323392-20", "0000180777"), ("1452763-22", "0000220490"),
    ]
    assert rows(conn, """SELECT native_ref,supplier_name_raw,award_amount_numeric,award_date FROM agency_award
                       WHERE native_ref IN ('1274522-18','1323392-20','1339353-19','1452763-22')
                       ORDER BY native_ref""") == [
        ("1274522-18", "Price Waterhouse Coopers", 1900000, "2020-02-25"),
        ("1323392-20", "MNP LLP", None, None),
        ("1339353-19", "Randstad Technologies", None, None),
    ]
    assert rows(conn, """SELECT native_ref,bidder_name_raw,bid_price FROM agency_bid
                       WHERE native_ref IN ('1274522-18','1323392-20','1339353-19','1452763-22')""") == [
        ("1274522-18", "PwC", None),
    ]
    assert rows(conn, """SELECT award_amount,award_date FROM agency_award WHERE source='merx'
                       AND (native_ref LIKE '%0000101474' OR native_ref LIKE '%0000220490')
                       ORDER BY award_date""") == [("Undisclosed", "2019-07-05"), ("Undisclosed", "2022-06-01")]
    assert not any(minutes.import_history(conn, tmp_path).values())


@pytest.mark.parametrize("problem", ["package", "page", "date", "lot", "two_sources"])
def test_extension_chain_must_have_distinct_verified_decisions(conn, held, tmp_path, problem):
    item = minutes.manifest()["calls"]["1116072-11"]
    first, second, _ = item["extensions"]
    if problem == "package":
        second["package"] = "unverified.pdf"
    elif problem == "page":
        second["vote"] = 0
    elif problem == "date":
        second["date"] = first["date"]
    elif problem == "lot":
        second["lot"] = first["lot"]
    else:
        item["amendment"] = first
    before = conn.total_changes
    with pytest.raises(ValueError, match="Police amendment"):
        minutes.import_history(conn, tmp_path)
    assert conn.total_changes == before


@pytest.mark.parametrize("problem", ["price", "date", "multiple"])
def test_revised_ceiling_requires_one_earlier_unpriced_portal_result(conn, held, tmp_path, problem):
    item = minutes.manifest()["calls"]["1274522-18"]
    if problem == "price":
        item["portal_amount"] = "$1,900,000"
        conn.execute("UPDATE agency_award SET award_amount=? WHERE native_ref=?", (item["portal_amount"], item["notice"]))
    elif problem == "date":
        item["date"] = item["portal_award_date"]
    else:
        item["awards"].append({"name": "Another firm"})
    before = conn.total_changes
    with pytest.raises(ValueError, match="Police contract limit"):
        minutes.import_history(conn, tmp_path)
    assert conn.total_changes == before

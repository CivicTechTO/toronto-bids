"""The 2004 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(214557)
EXECUTIVE = review._url(214566)
OPENING = review._url(214575)
NEXT_AUTHORITY = review._url(214627)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_2004.toml"
    data = review._minute_books(filename)
    root = tmp_path / "agencies" / "trca_history"
    root.mkdir(parents=True)
    for doc, entry in data["documents"].items():
        body = f"%PDF-1.5\n{doc}".encode()
        entry["sha256"] = hashlib.sha256(body).hexdigest()
        (root / (entry["sha256"] + ".pdf")).write_bytes(body)
    monkeypatch.setattr(review, "_minute_books", {filename: data}.__getitem__)
    return tmp_path


def _call(conn, ref):
    return conn.execute("SELECT * FROM agency_solicitation WHERE native_ref=?", (ref,)).fetchone()


def _bids(conn, ref):
    return list(conn.execute("SELECT * FROM agency_bid WHERE native_ref=? ORDER BY id", (ref,)))


def _awards(conn, ref):
    return list(conn.execute("SELECT * FROM agency_award WHERE native_ref=? ORDER BY lot", (ref,)))


def test_2004_port_union_and_fishleigh_use_reviewed_prices_and_approval_bodies(conn, books):
    review.import_year(conn, books, year=2004)
    for num in (5, 6, 7, 8, 10):
        ref = f"ES04-{num:02}"
        rows = _bids(conn, ref)
        assert len(rows) == 5 and all(b["report_url"] == EXECUTIVE for b in rows)
        award, = _awards(conn, ref)
        if num in (7, 10):
            assert (award["award_date"], award["report_url"]) == ("2004-05-07", EXECUTIVE)
        else:
            assert (award["award_date"], award["report_url"]) == ("2004-05-28", AUTHORITY)
    assert _bids(conn, "ES04-05")[2]["bid_price"] == "$28.20"
    assert _bids(conn, "ES04-07")[2]["bid_price"] == "$28.20"
    assert not any(b["bidder_name_raw"] == "Dufferin Aggregate" for b in _bids(conn, "ES04-10"))
    assert _awards(conn, "ES04-10")[0]["award_amount"] == "$67,250"


def test_2004_revised_armour_stone_approval_supersedes_the_suspended_award(conn, books):
    review.import_year(conn, books, year=2004)
    assert [len(_bids(conn, f"ES04-{n}")) for n in range(23, 27)] == [6, 4, 6, 6]
    assert _bids(conn, "ES04-26")[3]["bid_price"] == "$24.41"
    assert _awards(conn, "ES04-23")[0]["award_date"] == "2004-09-24"
    armour = _bids(conn, "ES04-24")
    assert all(b["lot"] is None and b["status"] == "not_stated" for b in armour)
    assert (armour[-1]["bidder_name_raw"], armour[-1]["bid_price"]) == ("Cut Above Natural Stone", "$38.08")
    revised, = _awards(conn, "ES04-24")
    assert (revised["supplier_name_raw"], revised["award_date"], revised["award_amount"]) == (
        "J.C. Rock Ltd.", "2004-10-29", "$198,750",
    )


def test_2004_pavilion_and_bridge_have_distinct_ids_and_pricing(conn, books):
    review.import_year(conn, books, year=2004)
    pavilion = _call(conn, "ES04-01")
    assert (pavilion["posted_date"], pavilion["closing_date"]) == ("2004-04-06", "2004-05-06")
    bids = _bids(conn, "ES04-01")
    assert len(bids) == 12 and all(b["report_url"] == AUTHORITY for b in bids)
    assert bids[0]["bid_price"] == "$1,277,125.06"
    assert _awards(conn, "ES04-01")[0]["award_amount"] == "$1,277,125.06"
    bridge = _bids(conn, "ESS-01-04")
    assert len(bridge) == 4 and all(b["report_url"] == EXECUTIVE for b in bridge)
    assert bridge[-1]["bidder_name_raw"] == "Rutherford Contracting in partnership with Eagle Bridge"
    assert _awards(conn, "ESS-01-04")[0]["award_date"] == "2004-06-04"


def test_2004_lab_total_includes_incompletely_priced_offer(conn, books):
    review.import_year(conn, books, year=2004)
    assert _call(conn, "ESS-03-04") is None
    bids = _bids(conn, "ES04-02")
    assert len(bids) == 4 and all("GST" in b["price_header"] and b["report_url"] == EXECUTIVE for b in bids)
    assert (bids[2]["bid_price"], bids[2]["status"]) == ("$127,035.75", "not_stated")
    award, = _awards(conn, "ES04-02")
    assert (award["report_url"], award["award_amount"]) == (AUTHORITY, "$123,697.35")


def test_2004_only_returned_quotes_count_and_the_prior_book_records_the_award(conn, books):
    review.import_year(conn, books, year=2004)
    dorm = f"{OPENING}#page=2"
    assert len(_bids(conn, dorm)) == 4
    award, = _awards(conn, dorm)
    assert (award["award_date"], award["award_amount"], award["report_url"]) == (
        "2004-01-16", "$29,750.00", review._url(213179),
    )
    assert [b["bid_price"] for b in _bids(conn, "ES04-15")] == ["$115,200.00", "$188,900.00"]
    assert _awards(conn, "ES04-15")[0]["award_date"] == "2004-09-24"
    boiler = f"{EXECUTIVE}#page=719"
    assert len(_bids(conn, boiler)) == 4
    assert _awards(conn, boiler)[0]["award_amount"] == "$25,443.76"


def test_2004_fleet_keeps_two_opening_only_prices_and_printed_motion(conn, books):
    review.import_year(conn, books, year=2004)
    assert [len(_bids(conn, f"FM2004-0{i}")) for i in range(1, 6)] == [3, 5, 5, 6, 6]
    third = _bids(conn, "FM2004-03")
    assert third[0]["bid_price"] == "$33,298.25"
    assert [(b["bid_price"], b["report_url"], b["result_stage"]) for b in third[-2:]] == [
        ("$33,327.00", OPENING, "Tender opening"),
        ("$33,528.25", OPENING, "Tender opening"),
    ]
    irvine, = _awards(conn, "FM2004-03")
    assert irvine["award_amount"] == "$33,29825" and irvine["award_amount_numeric"] is None
    fourth = _bids(conn, "FM2004-04")[1]
    fifth = _bids(conn, "FM2004-05")[0]
    assert fourth["bidder_name_raw"] == fifth["bidder_name_raw"] == "Golden Mile Motors Limited"
    assert (fourth["status"], fifth["status"]) == ("not_stated", "disqualified")
    king, = _awards(conn, "FM2004-05")
    assert (king["supplier_name_raw"], king["award_amount"]) == ("King City Motors", "$36,005.35")


def test_2004_albion_openings_and_maple_approvals(conn, books):
    review.import_year(conn, books, year=2004)
    assert [len(_bids(conn, f"CA04-00{i}")) for i in range(2, 9)] == [3, 3, 4, 2, 2, 1, 5]
    for i in range(2, 6):
        ref = f"CA04-00{i}"
        assert not _awards(conn, ref)
        assert all(b["report_url"] == OPENING and b["status"] == "not_stated" for b in _bids(conn, ref))
    assert _bids(conn, "CA04-004")[0]["bid_price"] == "$28,355.00 (plus hydro fees)"
    assert _call(conn, f"{OPENING}#page=23") is None
    for i in range(6, 9):
        ref = f"CA04-00{i}"
        assert _call(conn, ref)["closing_date"] is None
        award, = _awards(conn, ref)
        assert (award["award_date"], award["report_url"]) == ("2004-12-03", EXECUTIVE)
    assert _awards(conn, "CA04-008")[0]["award_amount"] == "$45,730.00"


def test_2004_don_mouth_keeps_late_interest_and_separate_negotiated_stages(conn, books):
    review.import_year(conn, books, year=2004)
    interest = f"{AUTHORITY}#page=33"
    assert _call(conn, interest)["posted_date"] == "2003-09-04"
    leads = _bids(conn, interest)
    assert len(leads) == 5 and all(b["bid_price"] is None for b in leads)
    assert leads[0]["status"] == "disqualified"
    assert all(b["result_stage"] == "Expressions of interest" for b in leads)
    assert not _awards(conn, interest)
    proposals = f"{AUTHORITY}#page=30"
    assert [b["bid_price"] for b in _bids(conn, proposals)] == [
        "$861,930.00", "$1,399,566.00", "$1,501,464.00", "$1,800,586.00",
    ]
    assert [(a["lot"], a["award_amount"], a["award_date"]) for a in _awards(conn, proposals)] == [
        ("Stage One", "$228,000", "2004-02-27"), ("Stage Two", "$921,400", "2004-02-27"),
    ]


def test_2004_refined_scope_incomplete_design_and_security_fees(conn, books):
    review.import_year(conn, books, year=2004)
    report = f"{AUTHORITY}#page=298"
    assert [b["bid_price"] for b in _bids(conn, report)] == ["$34,998", "$49,475", "$35,025"]
    assert _awards(conn, report)[0]["award_amount"] == "$35,025"
    design = f"{AUTHORITY}#page=335"
    assert _call(conn, design)["closing_date"] == "2004-11-12"
    assert [(b["bid_price"], b["status"]) for b in _bids(conn, design)] == [
        ("$230,500", "compliant"), ("$144,000", "non_compliant"),
        ("$216,400", "compliant"), ("$196,000", "compliant"),
    ]
    assert _awards(conn, design)[0]["award_amount"] == "$196,000"
    security = f"{AUTHORITY}#page=386"
    bids = _bids(conn, security)
    assert len(bids) == 3 and all(b["report_url"] == EXECUTIVE for b in bids)
    assert _awards(conn, security)[0]["award_date"] == "2005-01-07"


def test_2004_banking_withheld_fees_and_joint_audit_prices(conn, books):
    review.import_year(conn, books, year=2004)
    board = review._url(214593)
    bank = f"{AUTHORITY}#page=281"
    assert _call(conn, bank)["closing_date"] == "2004-07-30"
    bids = _bids(conn, bank)
    assert len(bids) == 5 and all(b["bid_price"] is None and b["report_url"] == board for b in bids)
    assert [(a["lot"], a["supplier_name_raw"], a["award_amount"]) for a in _awards(conn, bank)] == [
        ("Basic banking", "RBC Royal Bank", None), ("Merchant services", "TD Canada Trust", None),
        ("Purchasing cards", "Bank of Montreal", None),
    ]
    audit = f"{AUTHORITY}#page=312"
    kpmg, *fees = _bids(conn, audit)
    assert kpmg["bidder_name_raw"] == "KPMG LLP" and kpmg["bid_price"] is None
    assert [(b["lot"], b["bid_price"]) for b in fees] == [
        ("2004", "$28,000"), ("2005", "$28,500"), ("2006", "$29,500"),
        ("2007", "$30,000"), ("2008", "$31,500"),
    ]
    assert all("Foundation" in b["price_header"] and b["report_url"] == board for b in fees)
    grant, = _awards(conn, audit)
    assert grant["award_amount"] is None and grant["award_date"] == "2004-10-29"


def test_2004_hazel_documentary_only_carries_replacement_approval(conn, books):
    review.import_year(conn, books, year=2004)
    documentary = f"{AUTHORITY}#page=182"
    first, replacement = _bids(conn, documentary)
    assert (first["bid_price"], first["report_url"]) == ("$125,000", review._url(214593))
    assert (replacement["bid_price"], replacement["report_url"]) == ("$95,125", review._url(214593))
    award, = _awards(conn, documentary)
    assert (award["supplier_name_raw"], award["award_date"]) == ("Harvest Television", "2004-04-30")


def test_2004_dam_quotes_exclude_declines_and_preserve_exclusions(conn, books):
    review.import_year(conn, books, year=2004)
    investigation, = _bids(conn, f"{EXECUTIVE}#page=143")
    assert (investigation["bid_price"], investigation["status"]) == ("$24,140.00", "compliant")
    fuel = f"{EXECUTIVE}#page=145"
    assert [(b["bid_price"], b["status"]) for b in _bids(conn, fuel)] == [
        ("$10,220.00", "compliant"), ("$8,152.00", "disqualified"), ("$10,890.00", "not_stated"),
    ]
    assert _awards(conn, fuel)[0]["award_amount"] == "$10,220"
    assert len(_bids(conn, f"{EXECUTIVE}#page=147")) == 3
    swamp = _bids(conn, f"{EXECUTIVE}#page=159")
    assert [b["bid_price"] for b in swamp] == ["$22,000", "$22,000"]


def test_2004_consulting_partnerships_and_distinct_wetland_limit(conn, books):
    review.import_year(conn, books, year=2004)
    planning = _bids(conn, f"{EXECUTIVE}#page=233")
    assert len(planning) == 4 and "joint submission" in planning[-1]["bidder_name_raw"]
    assert len(_bids(conn, f"{EXECUTIVE}#page=363")) == 4
    summerlea = _bids(conn, f"{EXECUTIVE}#page=365")
    assert len(summerlea) == 4
    assert summerlea[0]["bidder_name_raw"] == "Aquafor Beech Ltd./Schollen & Co. Inc."
    wetlands = f"{EXECUTIVE}#page=371"
    bids = _bids(conn, wetlands)
    assert len(bids) == 7 and bids[3]["bid_price"] == "29,633.00"
    assert _awards(conn, wetlands)[0]["award_amount"] == "$30,000"


def test_2004_media_assignments_keep_renewal_separate_from_corporate_work(conn, books):
    review.import_year(conn, books, year=2004)
    village = f"{EXECUTIVE}#page=236"
    assert [b["bid_price"] for b in _bids(conn, village)] == [
        "$37,800.00", "$28,800.00", "$30,600.00", "$40,000.00",
    ]
    first, renewal = _awards(conn, village)
    assert (first["award_date"], first["report_url"]) == ("2004-04-02", EXECUTIVE)
    assert (renewal["award_date"], renewal["report_url"], renewal["lot"]) == (
        "2005-04-29", NEXT_AUTHORITY, "2005 season renewal",
    )
    assert first["award_amount"] == renewal["award_amount"] == "$40,000"
    corporate = f"{EXECUTIVE}#page=718"
    assert _bids(conn, corporate)[-1]["bid_price"] == "$87,740.00"
    assert _awards(conn, corporate)[0]["award_amount"] == "$82,000"


def test_2004_bioindicator_parts_and_incomplete_pomona_bid(conn, books):
    review.import_year(conn, books, year=2004)
    database = f"{EXECUTIVE}#page=474"
    bids = _bids(conn, database)
    assert Counter(b["lot"] for b in bids) == {"Part one – watershed": 3, "Part two – waterfront": 3}
    assert _awards(conn, database)[0]["award_amount"] == "$13,375.00"
    steps = f"{EXECUTIVE}#page=477"
    pit = _bids(conn, steps)[-1]
    assert pit["status"] == "disqualified" and pit["bid_price"] is None
    assert _awards(conn, steps)[0]["award_amount"] == "$25,145.00"


def test_2004_mapping_contingencies_hydrology_and_commissioning(conn, books):
    review.import_year(conn, books, year=2004)
    pages = (479, 636, 638, 639, 641, 715)
    refs = [f"{EXECUTIVE}#page={p}" for p in pages]
    assert [len(_bids(conn, ref)) for ref in refs] == [3, 4, 4, 4, 3, 4]
    assert [min(b["bid_price_numeric"] for b in _bids(conn, ref)) for ref in refs] == [
        54825, 30420, 34260, 11000, 27288, 18190,
    ]
    assert [_awards(conn, ref)[0]["award_amount"] for ref in refs] == [
        "$55,000", "$39,995", "$44,275", "$14,000", "$30,000", "$18,190",
    ]
    leed = f"{EXECUTIVE}#page=713"
    assert _bids(conn, leed)[0]["bidder_name_raw"] == "Enemodal Engineering Inc."
    assert _awards(conn, leed)[0]["supplier_name_raw"] == "Enermodal Engineering Inc."


def test_2004_erosion_tied_quotes_and_partial_borehole_scope(conn, books):
    review.import_year(conn, books, year=2004)
    gibraltar = f"{EXECUTIVE}#page=811"
    assert [b["bid_price"] for b in _bids(conn, gibraltar)] == ["$75,619.00", "$35,000.00", "$35,000.00"]
    assert _awards(conn, gibraltar)[0]["supplier_name_raw"] == "Shoreplan Engineering Limited"
    for page in (814, 816):
        bids = _bids(conn, f"{EXECUTIVE}#page={page}")
        assert len(bids) == 3
        assert sum("Terraprobe" in b["bidder_name_raw"] for b in bids) == 2
    lines = f"{EXECUTIVE}#page=819"
    terrapex, golder, shaheen = _bids(conn, lines)
    assert terrapex["status"] == "compliant"
    assert golder["status"] == shaheen["status"] == "non_compliant"
    assert golder["bid_price"] == "$34,450.00" and "partial" in golder["price_header"]
    assert _awards(conn, lines)[0]["award_amount"] == "$36,405.00"


def test_2004_hydrologic_teams_shortlist_and_inspection_costs(conn, books):
    review.import_year(conn, books, year=2004)
    rouge = f"{AUTHORITY}#page=343"
    assert len(_bids(conn, rouge)) == 3 and _bids(conn, rouge)[1]["report_url"] == EXECUTIVE
    assert _awards(conn, rouge)[0]["award_amount"] == "$114,880"
    planning = f"{EXECUTIVE}#page=953"
    assert len(_bids(conn, planning)) == 1
    assert _awards(conn, planning)[0]["award_amount"] == "$25,000.00"
    water = f"{EXECUTIVE}#page=1026"
    assert len(_bids(conn, water)) == 4 and _awards(conn, water)[0]["award_amount"] == "$92,710"
    inspect = f"{EXECUTIVE}#page=1029"
    assert _bids(conn, inspect)[-1]["bid_price"] == "$20,554.00"
    assert _awards(conn, inspect)[0]["award_amount"] == "$20,544"


def test_2004_document_proposals_keep_vendor_list_and_unparseable_ceiling(conn, books):
    review.import_year(conn, books, year=2004)
    ref = f"{AUTHORITY}#page=242"
    bids = _bids(conn, ref)
    assert len(bids) == 7 and all(b["bid_price"] is None and b["report_url"] == EXECUTIVE for b in bids)
    assert bids[5]["bidder_name_raw"] == "Ikon Office Systems"
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_amount_numeric"]) == (
        "IKON Office Solutions, Inc.", "$280;000", None,
    )


def test_2004_office_staff_award_and_other_proposals(conn, books):
    review.import_year(conn, books, year=2004)
    office = f"{EXECUTIVE}#page=642"
    assert [b["bid_price"] for b in _bids(conn, office)] == ["$76,122", "61,401", "72,105"]
    award, = _awards(conn, office)
    assert award["supplier_name_raw"] == "Blair's At Work Office Equipment"
    assert award["award_date"] is None
    mimico = f"{EXECUTIVE}#page=154"
    assert [b["bid_price"] for b in _bids(conn, mimico)] == ["$26,450", "$49,975"]
    humber = f"{AUTHORITY}#page=211"
    assert _bids(conn, humber)[1]["bid_price"] == "$90,800"
    assert _awards(conn, humber)[0]["award_amount"] == "$135,000"
    workshop = f"{EXECUTIVE}#page=1210"
    assert len(_bids(conn, workshop)) == 3
    assert _awards(conn, workshop)[0]["award_date"] == "2005-01-14"


def test_2004_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-2004"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 67, "agency_bid": 268, "agency_award": 66}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 268 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 247
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 255
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 6


@pytest.mark.parametrize("doc", ["214575", "214557", "214566", "214593", "213179", "214627"])
def test_2004_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_2004.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=2004)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

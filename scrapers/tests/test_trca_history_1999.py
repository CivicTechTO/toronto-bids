"""The 1999 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(194654)
EXECUTIVE = review._url(194657)
OPENING = review._url(194783)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_1999.toml"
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


def test_1999_sand_delivery_rates_and_revised_fishway_scope(conn, books):
    review.import_year(conn, books, year=1999)
    sand = _bids(conn, "ES99-01")
    assert Counter(b["lot"] for b in sand) == {"Tandem truck": 2, "Triaxle truck": 4, "Tractor-trailer": 5}
    assert [b["bid_price"] for b in sand if b["bidder_name_raw"] == "Lee Sand & Gravel"] == [
        "$7.20", "$7.20", "$6.20",
    ]
    conditional, = _awards(conn, "ES99-01")
    assert (conditional["award_amount"], conditional["award_date"], conditional["report_url"]) == (
        "$31,000", "1999-02-12", EXECUTIVE,
    )
    fishway = _bids(conn, "ES99-02")
    assert len(fishway) == 6
    assert [(b["bid_price"], b["result_stage"], b["report_url"]) for b in fishway
            if b["bidder_name_raw"] == "Dagmar Construction Inc."] == [
        ("$159,400.81", "Tender opening", OPENING),
        ("$137,750", "Revised quotation", EXECUTIVE),
    ]
    revised, = _awards(conn, "ES99-02")
    assert (revised["award_amount"], revised["award_date"], revised["report_url"]) == (
        "$137,750", "1999-02-26", AUTHORITY,
    )


def test_1999_paper_comparisons_use_both_january_openings_and_each_vote(conn, books):
    review.import_year(conn, books, year=1999)
    for ref, count, prices, day, record in [
        ("F&BD99-01", 37, ["5.40", "6.30", "7.20"], "1999-02-12", EXECUTIVE),
        ("F&BD #01", 39, ["6.15", "7.10", "8.30"], "2000-02-11", review._url(201772)),
    ]:
        offers = _bids(conn, ref)
        assert len(offers) == count and len({b["lot"] for b in offers}) == 15
        assert [b["bid_price"] for b in offers[:3]] == prices
        assert all(b["report_url"] == record for b in offers)
        supplier, = _awards(conn, ref)
        assert (supplier["supplier_name_raw"], supplier["award_date"], supplier["report_url"]) == (
            "Graphic Resources", day, record,
        )
        assert supplier["award_amount"] is None


def test_1999_laboratory_opening_and_review_only_count_total_prices(conn, books):
    review.import_year(conn, books, year=1999)
    labs = _bids(conn, "ES99-03")
    assert [b["bid_price"] for b in labs] == ["$40,375.00", "$71,125.00", "$63,412.50", "$51,580.00"]
    assert labs[0]["bidder_name_raw"] == "Agra Earth & Environmental"
    selected, = _awards(conn, "ES99-03")
    assert (selected["supplier_name_raw"], selected["award_amount"], selected["award_date"]) == (
        "Agra Earth and Environmental", "$40,375", "1999-05-14",
    )


def test_1999_stone_prices_exclude_estimates_and_preserve_delivery_choice(conn, books):
    review.import_year(conn, books, year=1999)
    assert [len(_bids(conn, f"ES99-0{i}")) for i in range(4, 10)] == [2, 2, 3, 2, 2, 12]
    for number in (4, 7):
        assert not _awards(conn, f"ES99-0{number}")
    for number, rate in [(5, "$29.11"), (6, "$17.01"), (8, "$26.74"), (9, "$18.24")]:
        approved, = _awards(conn, f"ES99-0{number}")
        assert (approved["award_amount"], approved["award_date"]) == (rate, "1999-05-14")
    springbank = _bids(conn, "ES99-09")
    assert Counter(b["lot"] for b in springbank) == {"Stone slinger": 3, "Triaxle": 4, "Trailer": 5}
    assert [b["bid_price"] for b in springbank if b["bidder_name_raw"] == "BLUE CIRCLE AGGREGATES"] == [
        "18.24", "14.99", "14.64",
    ]


def test_1999_hourly_rental_review_retains_paired_rates_and_specific_qualifications(conn, books):
    review.import_year(conn, books, year=1999)
    rates = _bids(conn, "ES99-10")
    assert Counter(b["bidder_name_raw"] for b in rates) == {
        "SARTOR & SUSIN": 14, "ELIRPA CONSTRUCTION": 9, "DAGMAR CONSTRUCTION INC.": 11,
        "AMBLER & CO. INC.": 6, "JAMES DICK CONSTR. LTD.": 9,
    }
    assert {b["bid_price"] for b in rates if b["bid_price_numeric"] is None} == {
        None, "$59.00/$68.00", "$76.00/$67.00", "$90.00/$75.00",
    }
    assert [(b["bidder_name_raw"], b["lot"]) for b in rates if b["status"] == "non_compliant"] == [
        ("AMBLER & CO. INC.", "Crawler hydraulic backhoe – 40,000 kg"),
    ]
    winner, = _awards(conn, "ES99-10")
    assert (winner["supplier_name_raw"], winner["award_amount"], winner["award_date"]) == (
        "Sartor and Susin Limited", None, "1999-05-28",
    )


def test_1999_terrace_repricing_and_club_fishway_vote(conn, books):
    review.import_year(conn, books, year=1999)
    offers = _bids(conn, "ES99-12")
    assert len(offers) == 8
    assert [(b["bid_price"], b["report_url"]) for b in offers if b["result_stage"] == "Revised quotation"] == [
        ("$34,400", EXECUTIVE), ("$35,420", EXECUTIVE),
    ]
    agreements = _awards(conn, "ES99-12")
    assert {a["lot"]: a["award_amount"] for a in agreements} == {
        "Weston Terrace": "$34,400", "Governor’s Bridge Terrace": "$35,420",
    }
    assert all(a["award_date"] == "1999-09-10" for a in agreements)
    club = _bids(conn, "ES99-20")
    assert [b["bid_price"] for b in club] == ["$176,966.00", "$226,513.00", "$206,015.00"]
    approval, = _awards(conn, "ES99-20")
    assert (approval["award_date"], approval["supplier_name_raw"], approval["award_amount"]) == (
        "1999-10-29", "Civil Underground & Excavation Company Limited", "$176,966.00",
    )


def test_1999_vehicle_dealers_and_later_dump_truck_range(conn, books):
    review.import_year(conn, books, year=1999)
    amounts = ["$36,193.25", "$46,101.00", "$33,910.50", "$64,056.75", "$25,340.50", "$26,296.35"]
    for i, (count, price) in enumerate(zip([3, 3, 6, 3, 4, 3], amounts, strict=True), 13):
        bids = _bids(conn, f"ES99-{i}")
        assert len(bids) == count
        assert all(b["report_url"] == OPENING for b in bids)
        winner, = _awards(conn, f"ES99-{i}")
        assert (winner["award_amount"], winner["award_date"]) == (
            price, "1999-11-05" if i == 16 else "1999-09-10",
        )
    dump = {b["bidder_name_raw"]: b for b in _bids(conn, "ES99-16")}
    assert dump["Humberview GMC Truck Centre"]["bid_price"] == "$64,056.75"
    assert dump["Alex Irvine Motors Ltd."]["bid_price"] == "$65,090.00 - $69,965.20"
    assert dump["Alex Irvine Motors Ltd."]["bid_price_numeric"] is None


def test_1999_maintenance_dredging_and_later_trucking_keep_different_scopes(conn, books):
    review.import_year(conn, books, year=1999)
    ref = f"{AUTHORITY}#page=77"
    demo, harbour = _bids(conn, ref)
    assert [demo["bid_price"], harbour["bid_price"]] == ["$248,000", "$272,500"]
    assert demo["report_url"] == harbour["report_url"] == review._url(194740)
    assert [(a["lot"], a["award_amount"], a["award_date"]) for a in _awards(conn, ref)] == [
        ("Disposal fees", "$66,000", "1999-04-30"),
        ("Maintenance dredging", "$206,500", "1999-04-30"),
    ]
    bids = _bids(conn, "ES99-22")
    assert all(b["bidder_name_raw"] == "J.C. Rock Ltd." for b in bids)
    assert [b["bid_price"] for b in bids] == ["$65.00"] * 3 + ["$80.00"] + ["$5.00"] * 3 + ["$50.00"]
    assert not _awards(conn, "ES99-22")


def test_1999_maple_and_web_assessments_preserve_distinct_quoted_totals(conn, books):
    review.import_year(conn, books, year=1999)
    syrup = _bids(conn, "CA99-06")
    assert [b["bid_price"] for b in syrup] == ["$99,526.90", "$99,465.45"]
    syrup_award, = _awards(conn, "CA99-06")
    assert (syrup_award["supplier_name_raw"], syrup_award["award_amount"], syrup_award["award_date"]) == (
        "Robinson’s Maple Products", "$100,000", "1999-07-09",
    )
    ref = f"{EXECUTIVE}#page=905"
    assert [b["bid_price"] for b in _bids(conn, ref)] == [
        "$37,000", "$51,000", "$99,500", "$78,200", "$26,100",
    ]
    web_award, = _awards(conn, ref)
    assert (web_award["supplier_name_raw"], web_award["award_amount"], web_award["award_date"]) == (
        "Competitor Communications Incorporated (CCI)", "$45,000", "2000-01-14",
    )


def test_1999_york_peel_groundwater_approval_and_durham_expansion(conn, books):
    review.import_year(conn, books, year=1999)
    ref = f"{AUTHORITY}#page=243"
    bids = _bids(conn, ref)
    assert [b["bid_price"] for b in bids] == ["$24,743", "$24,888 + GST = $26.630", "$26,750", "$24,974"]
    assert all(b["report_url"] == EXECUTIVE for b in bids)
    assert bids[1]["bid_price_numeric"] is None
    assert [(a["award_amount"], a["award_date"], a["report_url"]) for a in _awards(conn, ref)] == [
        ("$25,000", "2000-01-07", AUTHORITY), ("$15,000", "2000-04-07", review._url(201772)),
    ]


def test_1999_pond_studies_and_retrofits_distinguish_bids_from_limits(conn, books):
    review.import_year(conn, books, year=1999)
    concept = f"{EXECUTIVE}#page=65"
    design = f"{AUTHORITY}#page=155"
    assert [b["bid_price"] for b in _bids(conn, concept)] == ["$24,070.00", "$24,655.00", "$24,900.00", "$24,900.00"]
    assert _awards(conn, concept)[0]["award_date"] == "1999-02-12"
    assert [b["bid_price"] for b in _bids(conn, design)] == ["$46,490", "$46,650", "$55,850", "$61,900"]
    assert _bids(conn, design)[1]["bidder_name_raw"] == "Aqaufor Beech Ltd."
    winner, = _awards(conn, design)
    assert (winner["supplier_name_raw"], winner["award_date"]) == ("Aquafor Beech Limited", "1999-09-24")
    for page, totals in [(536, ["$41,295", "$46,000", "$46,716", "$48,404"]), (537, ["$24,972", "$25,000", "$23,567"])]:
        ref = f"{EXECUTIVE}#page={page}"
        assert [b["bid_price"] for b in _bids(conn, ref)] == totals
        agreement, = _awards(conn, ref)
        assert agreement["award_amount"] is None and agreement["award_date"] == "1999-08-13"


def test_1999_interviews_and_black_creek_comparisons(conn, books):
    review.import_year(conn, books, year=1999)
    survey = _bids(conn, f"{EXECUTIVE}#page=119")
    assert [(b["lot"], b["bid_price"]) for b in survey] == [
        ("900 interviews", "$23,500"), ("1,000 interviews", "$36,500"), ("900 interviews", "$57,500"),
    ]
    business = f"{EXECUTIVE}#page=120"
    call = _call(conn, business)
    assert (call["posted_date"], call["closing_date"]) == ("1998-12-10", "1998-12-31")
    forrec, kpmg, msa = _bids(conn, business)
    assert [forrec["bid_price"], msa["bid_price"]] == ["$25,000", "$30,000"]
    assert kpmg["bid_price_numeric"] is None and "$81,000" in kpmg["bid_price"]
    assert {(a["lot"], a["award_amount"], a["report_url"], a["award_date"]) for a in _awards(conn, business)} == {
        ("Initial fee", "$30,000", EXECUTIVE, "1999-03-05"),
        ("Contingent success fee ceiling", "$120,000", AUTHORITY, "1999-06-25"),
    }
    systems = f"{EXECUTIVE}#page=137"
    assert [b["bid_price"] for b in _bids(conn, systems)] == ["$40,918", "$40,308", "$39,065", "$33,985"]
    assert _awards(conn, systems)[0]["supplier_name_raw"] == "Multi Post Retail Systems"


def test_1999_telecom_incomplete_submission_and_fleet_monthly_rates(conn, books):
    review.import_year(conn, books, year=1999)
    system = f"{AUTHORITY}#page=91"
    call = _call(conn, system)
    assert (call["posted_date"], call["closing_date"]) == ("1999-04-09", "1999-04-26")
    assert [(b["bid_price"], b["status"]) for b in _bids(conn, system)] == [
        ("$226,365", "compliant"), ("$255,095", "compliant"), (None, "non_compliant"),
    ]
    wil_tel, = _awards(conn, system)
    assert (wil_tel["award_amount"], wil_tel["award_date"]) == ("$226,365", "1999-05-28")
    fleet = f"{EXECUTIVE}#page=362"
    assert [b["bid_price"] for b in _bids(conn, fleet)] == ["$5.50", "$5.00", "$4.50"]
    rate, = _awards(conn, fleet)
    assert (rate["lot"], rate["award_amount"]) == ("Per vehicle per month", "$4.50")


def test_1999_rental_rates_distinguish_digital_offers_and_one_accepted_rate(conn, books):
    review.import_year(conn, books, year=1999)
    ref = f"{EXECUTIVE}#page=370"
    bidders = _bids(conn, ref)
    assert [(b["lot"], b["bid_price"]) for b in bidders if b["bidder_name_raw"] == "Minolta"] == [
        ("Di520 connected", "475"), ("Di620 connected", "555"),
        ("Di520 not connected", "395"), ("Di620 not connected", "475"),
    ]
    assert [b["lot"] for b in bidders if b["bid_price"] is None] == ["Sharp AR-405", "Kodak 50", "FP-D350"]
    rental, = _awards(conn, ref)
    assert (rental["lot"], rental["award_amount"]) == ("Per Di520 per month", "$475")


def test_1999_hydrogeology_roster_keeps_hourly_terms_and_no_assignment_totals(conn, books):
    review.import_year(conn, books, year=1999)
    ref = f"{EXECUTIVE}#page=738"
    rates = _bids(conn, ref)
    assert [b["bid_price_numeric"] for b in rates] == [98, None, None]
    assert "$125 00" in rates[1]["bid_price"] and "160.00" in rates[2]["bid_price"]
    awards = _awards(conn, ref)
    assert {a["supplier_name_raw"] for a in awards} == {
        "Terraprobe Limited", "Morrison Environmental Limited", "Gartner Lee Limited",
    }
    assert all(a["award_amount"] is None and a["award_date"] == "1999-10-15" for a in awards)


def test_1999_recruitment_comparison_and_revised_renovation_limit(conn, books):
    review.import_year(conn, books, year=1999)
    hiring = f"{EXECUTIVE}#page=734"
    assert [b["bid_price"] for b in _bids(conn, hiring)] == ["$12,816", "$14,420", "$20,000"]
    assert _awards(conn, hiring)[0]["supplier_name_raw"] == "Quantum Management Services Limited"
    changes = f"{AUTHORITY}#page=182"
    assert [b["bid_price"] for b in _bids(conn, changes)] == ["$560,000", "$460,689", "$367,542"]
    approval, = _awards(conn, changes)
    assert (approval["award_amount"], approval["award_date"]) == ("$320,000", "1999-10-29")
    design = _call(conn, f"{AUTHORITY}#page=155")
    assert design["posted_date"] == "1999-09-01" and design["closing_date"] is None


def test_1999_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-1999"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 38, "agency_bid": 270, "agency_award": 41}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 270 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 256
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 127
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 5


@pytest.mark.parametrize("doc", ["194783", "194654", "194657", "194740", "201772"])
def test_1999_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_1999.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=1999)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

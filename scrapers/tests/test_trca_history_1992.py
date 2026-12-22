"""The 1992 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(212502)
EXECUTIVE = review._url(212499)
OPENING = review._url(212503)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_1992.toml"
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


def test_1992_loader_keeps_both_westmetro_prices_and_omits_decline(conn, books):
    review.import_year(conn, books, year=1992)
    ref = "FOD92-07"
    offers = _bids(conn, ref)
    assert [(b["bid_price"], b["status"]) for b in offers] == [
        ("$44,421.05", "non_compliant"), ("$50,370.00", "not_stated"),
        ("$50,215.90", "compliant"), ("$43,966.10", "non_compliant"),
        ("$47,437.50", "non_compliant"), ("$41,030.85", "non_compliant"),
        ("$52,787.30", "not_stated"),
    ]
    assert all(b["report_url"] == OPENING and b["result_stage"] == "Tender opening" for b in offers)
    assert not any("Hutchinson" in b["bidder_name_raw"] for b in offers)
    assert offers[-1]["bidder_name_raw"] == offers[-2]["bidder_name_raw"] == "Westmetro Ford Sales"
    assert offers[-1]["lot"] != offers[-2]["lot"]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"], award["report_url"]) == (
        "Edwards Equipment", "$50,215.90", "1992-04-10", EXECUTIVE,
    )


def test_1992_smith_site_services_preserve_readout_and_corrected_award(conn, books):
    review.import_year(conn, books, year=1992)
    ref = "ED92-01"
    assert _call(conn, ref)["closing_date"] is None
    offers = _bids(conn, ref)
    assert len({b["bidder_name_raw"] for b in offers}) == 15
    assert Counter(b["lot"] for b in offers) == {"Part A": 11, "Part B": 14}
    assert all(b["report_url"] == OPENING and b["bid_price"] != "20,000" for b in offers)
    riveroaks = [b for b in offers if b["bidder_name_raw"] == "Riveroaks Construction"]
    assert [b["bid_price"] for b in riveroaks] == ["151,480.97", "133,025.08"]
    assert all(b["status"] == "non_compliant" for b in riveroaks)
    silvio, = [b for b in offers if b["bidder_name_raw"] == "Silvio"]
    assert silvio["bid_price"] == "192,514.20"
    awards = _awards(conn, ref)
    assert [(a["supplier_name_raw"], a["award_amount"]) for a in awards] == [
        ("Silvio Construction Co. Ltd.", "$192,193.40"), ("Sartor and Susin Ltd.", "$160,557.03"),
    ]
    assert all(a["award_date"] == "1992-04-24" and a["report_url"] == AUTHORITY for a in awards)
    assert all("subject to provincial approval" in a["lot"] for a in awards)


def test_1992_rental_appendix_keeps_machine_rates_and_an_opening_only_name(conn, books):
    review.import_year(conn, books, year=1992)
    ref = "ED92-02"
    offers = _bids(conn, ref)
    priced = [b for b in offers if b["report_url"] == review._url(212510)]
    assert Counter(b["bidder_name_raw"] for b in priced) == {
        "AMBLER-COURTNEY LTD.": 21, "B & L GOTTARDO BROS. EXCAVATING LTD.": 18,
        "MARK O’CONNOR DISPOSAL DEMOLITION LTD.": 19, "MICHAEL BROS. EXCAVATING": 14,
        "M & M EXCAVATING LIMITED": 15, "SARTOR AND SUSIN LIMITED": 15,
        "VIC PRIESTLY CONTRACTING LIMITED": 20, "WILLIAMS CONTRACTING LTD.": 5,
    }
    assert len(offers) == 128 and all(b["price_header"] == "Hourly rate" for b in priced)
    assert [(b["lot"], b["bid_price"]) for b in priced if b["lot"].startswith("Crawler blade – JD 850")] == [
        ("Crawler blade – JD 850, first entry", "95.00"), ("Crawler blade – JD 850, second entry", "90.00"),
    ]
    assert [b["bid_price"] for b in priced if b["lot"].startswith("Tandem Truck,")] == ["38.00", "40.00"]
    assert (priced[0]["bid_price"], priced[-1]["bid_price"]) == ("$90.00", "88.00")
    unpriced, = [b for b in offers if b["report_url"] == OPENING]
    assert unpriced["bidder_name_raw"] == "Glenlion Industries Ltd." and unpriced["bid_price"] is None
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"]) == ("Sartor and Susin Limited", None)


def test_1992_two_lab_calls_identify_the_three_reviewed_offers_in_each(conn, books):
    review.import_year(conn, books, year=1992)
    for ref, count, name, amount, prices in (
        ("ED92-03", 10, "Enviroclean", "$26,536", ["$26,536.00", "$29,104.00", "$29,104.00"]),
        ("RMS92-03", 8, "Enviroclean Ltd.", "$56,500.82", ["$56,500.82", "$57,846.34", "$59,501.63"]),
    ):
        offers = _bids(conn, ref)
        assert len(offers) == count
        assert sorted(b["bid_price"] for b in offers if b["status"] == "compliant") == prices
        assert all(b["report_url"] == OPENING and b["hst_basis"] is None for b in offers)
        assert any(b["bidder_name_raw"] == "EAG Analytical Services" for b in offers) == (ref == "ED92-03")
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
            name, amount, "1992-04-10",
        )


def test_1992_copier_has_alternate_quotes_and_a_separate_purchase_price(conn, books):
    review.import_year(conn, books, year=1992)
    ref = "F&A 92-01"
    offers = _bids(conn, ref)
    assert [b["bid_price"] for b in offers] == [
        "$27,405.65", "$25,105.65", "$23,150.00", "$20,680.45", "$12,650.00", "$21,850.00",
        "$26,789.25", "$18,446.00", "$14,132.50", "$13,442.50", "$26,444.25",
        "$27,019.25", "$52,894.25", "$85,094.25",
    ]
    assert all(b["report_url"] == OPENING and "including all" in b["price_header"] for b in offers)
    assert offers[3]["status"] == "non_compliant"
    assert [b["lot"] for b in offers[-3:]] == ["Model 1065", "Model 1090", "Model 5100"]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_date"], award["award_amount"]) == (
        "Gestetner Inc.", "1992-06-12", "$22,000",
    )


def test_1992_quarry_calls_have_two_site_schedules_and_one_set_of_combined_approvals(conn, books):
    review.import_year(conn, books, year=1992)
    for ref in ["ED92-04", "ED92-05"]:
        bids = _bids(conn, ref)
        assert [b["bid_price"] for b in bids] == [
            "$17.06", "$16.50", "$20.95", "$16.50", "$20.95", "$15.90", "$22.00", "$23.40",
        ]
        assert all(b["report_url"] == OPENING and b["price_header"] == "Price/tonne" for b in bids)
        assert bids[-1]["bidder_name_raw"] == "J.C. Wiles & Sons Co. Ltd."
    assert "ED92-04" in _call(conn, "ED92-05")["title"]
    assert not _awards(conn, "ED92-05")
    awards = _awards(conn, "ED92-04")
    assert [(a["supplier_name_raw"], a["award_amount"]) for a in awards] == [
        ("Steetley Quarry Products", "$117,700"), ("Wiles Transport Company Limited", "$51,039"),
    ]
    assert all("combined ED92-04 and ED92-05" in a["lot"] for a in awards)
    assert all(a["report_url"] == AUTHORITY and a["award_date"] == "1992-05-22" for a in awards)


def test_1992_workstation_unit_prices_are_by_configuration_and_quantity_band(conn, books):
    review.import_year(conn, books, year=1992)
    ref = "MIS 01/92"
    bids = _bids(conn, ref)
    assert len(bids) == 21 and len({b["bidder_name_raw"] for b in bids}) == 6
    assert all(b["report_url"] == EXECUTIVE and b["hst_basis"] is None for b in bids)
    chassels = [b for b in bids if b["bidder_name_raw"] == "CHASSELS COMPUTER SYSTEMS"]
    assert len(chassels) == len({b["lot"] for b in chassels}) == 6
    assert {b["bid_price"] for b in chassels if "EVEREX" in b["lot"]} == {"1656.00", "3436.00", "5328.00"}
    assert [(b["lot"], b["bid_price"]) for b in bids if b["status"] == "compliant"] == [
        ("80386SX, 20–40 units", "1541.00"), ("80386, 10–20 units", "1861.00"),
        ("80486, 6–10 units", "2672.00"),
    ]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"]) == ("Dynasty Computers and Supplies", None)


def test_1992_coatsworth_retains_hourly_offer_and_opening_names(conn, books):
    review.import_year(conn, books, year=1992)
    ref = "ED92-08"
    bids = _bids(conn, ref)
    assert [(b["bidder_name_raw"], b["bid_price"]) for b in bids] == [
        ("Ambler Courtney Ltd.", "$170,130.00"), ("Kay Equipment", "$192,600.00"),
        ("Rutter Marine Services Ltd.", None), ("Canadian Dredge and Dock Ltd.", "$78,068.27"),
    ]
    assert bids[2]["price_header"] == "Hourly rated bid"
    award, = _awards(conn, ref)
    assert (award["award_date"], award["supplier_name_raw"], award["award_amount"]) == (
        "1992-07-10", "Canadian Dredge and Dock Inc.", "$78,068.27",
    )


def test_1992_trails_shed_and_benthic_openings_use_distinct_decision_sources(conn, books):
    review.import_year(conn, books, year=1992)
    for ref, prices, name, amount, day, source in (
        ("P.S.3", ["$25,000.00", "$24,075.00", "$24,314.46", "$25,000.00"],
         "EDA Collaborative Inc.", "$24,075", "1992-07-24", AUTHORITY),
        ("FOD92-45", ["$13,419.05", "$20,615.00"],
         "Dryden Building Systems", "$13,419.05", None, EXECUTIVE),
        ("ED92-10", ["$12,014.75", "$16,317.15", "$15,488.25", "$17,013.00", "$17,334.00"],
         "BII Consulting", "$12,014.75", "1992-11-13", EXECUTIVE),
    ):
        offers = _bids(conn, ref)
        assert [b["bid_price"] for b in offers] == prices
        assert all(b["report_url"] == OPENING for b in offers)
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount"]) == (name, amount)
        assert (award["award_date"], award["report_url"]) == (day, source)


def test_1992_office_and_paper_openings_have_no_contract_values(conn, books):
    review.import_year(conn, books, year=1992)
    supplies, paper = "F&A 93-01", "F&A 93-02"
    bids = _bids(conn, supplies)
    assert [b["bid_price"] for b in bids] == ["$27.90", "$25.23", "$30.85", None]
    assert all(b["report_url"] == OPENING for b in bids[:3])
    assert (bids[-1]["bidder_name_raw"], bids[-1]["result_stage"], bids[-1]["report_url"]) == (
        "Superior Office Products", "Late tender returned", EXECUTIVE,
    )
    entries = _bids(conn, paper)
    assert [b["bidder_name_raw"] for b in entries] == ["Barber Ellis", "Graphic", "Intercity Paper"]
    assert all(b["bid_price"] is None for b in entries)
    for ref, winner in ((supplies, "Markid Business Products"), (paper, "Graphic Papers")):
        award, = _awards(conn, ref)
        assert award["supplier_name_raw"] == winner and award["award_date"] == "1993-02-12"
        assert award["award_amount"] is None and _call(conn, ref)["closing_date"] is None


def test_1992_waste_collection_uses_eighteen_site_lots_without_spreading_estimate(conn, books):
    review.import_year(conn, books, year=1992)
    ref = "FOD92-22"
    bids = _bids(conn, ref)
    awards = _awards(conn, ref)
    assert Counter(a["supplier_name_raw"] for a in awards) == {
        "U - Pak Disposals Ltd.": 8, "Browning-Ferris Industries": 4, "Disposal Services": 3,
        "Laidlaw Waste Systems": 2, "L.W. Sanderson Cartage": 1,
    }
    assert len(awards) == len({a["lot"] for a in awards}) == 18
    assert all(a["award_amount"] is None and a["award_date"] == "1992-06-12" for a in awards)
    assert {(b["bidder_name_raw"], b["lot"]) for b in bids} == {
        (a["supplier_name_raw"], a["lot"]) for a in awards
    }
    assert all(b["bid_price"] is None and b["result_stage"] == "Quotation submissions" for b in bids)


def test_1992_replacement_crane_uses_quotes_instead_of_estimated_repair_cost(conn, books):
    review.import_year(conn, books, year=1992)
    ref = "FOD92-24"
    assert [b["bid_price"] for b in _bids(conn, ref)] == [
        "$25,236.75", "$25,961.25", "$26,395.00", "$25,450.00",
    ]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Atlas Polar Company Limited", "$25,236.75", "1992-06-12",
    )


def test_1992_security_keeps_hourly_rates_and_printed_yearly_totals(conn, books):
    review.import_year(conn, books, year=1992)
    ref = "FOD92-56"
    bids = _bids(conn, ref)
    assert len(bids) == 18
    assert [b["bid_price"] for b in bids if b["lot"] == "Regular time"] == [
        "$10.23", "$10.64", "$10.75", "$10.80", "$10.95", "$11.47",
    ]
    assert [b["bid_price"] for b in bids if b["lot"] == "Statutory holidays"] == [
        "$22.50", "$23.87", "$23.65", "$27.15", "$27.38", "$28.68",
    ]
    assert [b["bid_price"] for b in bids if b["lot"] == "Annual total"] == [
        "$61,314", "$63,831", "$64,431", "$65,165", "$66,051", "$69,188",
    ]
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "Burnes International Security Services Ltd."
    assert (award["award_amount"], award["award_date"], award["lot"]) == ("$61,314", "1993-01-08", "Per year")


def test_1992_solar_exhibit_and_video_have_different_price_evidence(conn, books):
    review.import_year(conn, books, year=1992)
    solar, video = EXECUTIVE + "#page=17", EXECUTIVE + "#page=138"
    bids = _bids(conn, solar)
    assert [b["bid_price"] for b in bids] == ["$15,900", "$11,650", "$11,600", "$14,800"]
    award, = _awards(conn, solar)
    assert (award["supplier_name_raw"], award["award_amount"]) == ("Mayerson Solar Sales Limited", "$15,900")
    bids = _bids(conn, video)
    assert len(bids) == 4 and all(b["bid_price"] is None for b in bids)
    award, = _awards(conn, video)
    assert (award["supplier_name_raw"], award["award_amount"]) == ("Gray Video Productions", "$40,000")


def test_1992_two_slope_engagements_exclude_admin_budget_and_nonresponse(conn, books):
    review.import_year(conn, books, year=1992)
    for page, fees, day, total in (
        (56, ["$69,438", "$69,500", "$70,000", "$64,200"], "1992-05-08", "$64,200"),
        (159, ["$7,200", "$8,945"], "1992-09-11", "$7,200"),
    ):
        ref = EXECUTIVE + f"#page={page}"
        bids = _bids(conn, ref)
        assert [b["bid_price"] for b in bids] == fees
        assert all(b["result_stage"] == "Proposal submissions" for b in bids)
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
            "Terraprobe Limited", total, day,
        )


def test_1992_office_lighting_separates_base_cost_from_conditional_rebate(conn, books):
    review.import_year(conn, books, year=1992)
    ref = EXECUTIVE + "#page=186"
    assert [b["bid_price"] for b in _bids(conn, ref)] == ["$33,544.50", "$34,475.00"]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"]) == ("Retrolight Technology Limited", "$33,544.50")
    assert "subject to Ontario Hydro rebate" in award["lot"]


def test_1992_hydrographic_survey_distinguishes_initial_and_expanded_scope(conn, books):
    review.import_year(conn, books, year=1992)
    ref = EXECUTIVE + "#page=210"
    initial, survey, sonar, video = _bids(conn, ref)
    assert initial["bidder_name_raw"] == "Toronto Harbour Commission" and initial["bid_price"] is None
    assert initial["result_stage"] == "Phase I quotations"
    assert survey["bidder_name_raw"] == sonar["bidder_name_raw"] == video["bidder_name_raw"]
    assert [b["bid_price"] for b in [survey, sonar, video]] == ["$29,275", "$11,500", "$5,000"]
    assert "preliminary" in video["lot"]
    first, second = _awards(conn, ref)
    assert (first["award_amount"], second["award_amount"]) == ("$32,775", "$16,000")
    assert "contingency" in first["lot"] and "subject to committee approval" in second["lot"]
    assert first["award_date"] == second["award_date"] == "1992-11-13"
    assert not _awards(conn, EXECUTIVE + "#page=190")


def test_1992_don_facilitator_has_three_proposals_and_an_uncompeted_second_stage(conn, books):
    review.import_year(conn, books, year=1992)
    ref = EXECUTIVE + "#page=257"
    bids = _bids(conn, ref)
    assert [b["bidder_name_raw"] for b in bids] == [
        "Ogilvie & Ogilvie & Company", "Jim Ward & Associates", "IER Planning, Research & Management",
    ]
    assert all(b["bid_price"] is None for b in bids)
    initial, later = sorted(_awards(conn, ref), key=lambda a: a["award_date"] or "")
    assert initial["award_date"] is None and initial["award_amount"] is None
    assert later["award_date"] == "1993-02-12" and later["award_amount"] == "$25,000"
    assert "$744" in later["lot"] and "Robb Ogilvie" in later["supplier_name_raw"]


def test_1992_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-1992"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 25, "agency_bid": 314, "agency_award": 45}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 314 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 282
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 134
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 4


@pytest.mark.parametrize("doc", ["212503", "212502", "212499", "212510"])
def test_1992_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_1992.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=1992)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

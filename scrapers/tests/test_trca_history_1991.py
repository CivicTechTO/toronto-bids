"""The 1991 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(211753)
EXECUTIVE = review._url(211754)
OPENING = review._url(211762)
NEXT_AUTHORITY = review._url(212502)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_1991.toml"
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


def test_1991_gulls_separates_two_year_opening_from_conditional_second_term(conn, books):
    review.import_year(conn, books, year=1991)
    ref = "RMS91-02"
    assert _call(conn, ref)["closing_date"] == "1991-02-07"
    bids = _bids(conn, ref)
    assert Counter(b["lot"] for b in bids) == {"1991": 4, "1992": 4, "1991 and 1992": 4}
    assert [b["bid_price"] for b in bids if b["report_url"] == OPENING] == [
        "$73,009.52", "$64,456.80", "$53,232.50", "$53,483.95",
    ]
    assert not any("Golden Creek" in b["bidder_name_raw"] for b in bids)
    first, second = _awards(conn, ref)
    assert first["supplier_name_raw"] == second["supplier_name_raw"] == "Intercept Bird Control"
    assert first["award_amount"] == "$25,466.00" and second["award_amount"] is None
    assert "budget" in second["lot"] and "satisfactory" in second["lot"]
    assert first["award_date"] == second["award_date"] == "1991-03-08"


def test_1991_printing_press_preserves_opening_ranges_and_trade_in(conn, books):
    review.import_year(conn, books, year=1991)
    ref = "F&A 91-01"
    bids = _bids(conn, ref)
    assert len(bids) == 8
    assert [b["bid_price"] for b in bids if "to" in b["bid_price"]] == [
        "$38,433 to $32,191.", "$77,038.25 to $45,994.25.", "$62,094.25 to $31,107.50",
    ]
    assert all(b["bid_price_numeric"] is None for b in bids if "to" in b["bid_price"])
    assert [b["bidder_name_raw"] for b in bids if b["status"] == "non_compliant"] == ["Multicare"]
    model, = [b for b in bids if b["report_url"] == review._url(211760)]
    assert model["lot"] == "Ryobi 3300MR" and model["bid_price"] == "$42,550"
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_date"], award["award_amount"]) == (
        "Magnum Graphic Equipment", "1991-04-05", "$42,050",
    )


def test_1991_authority_awards_two_tractors_on_the_same_motion(conn, books):
    review.import_year(conn, books, year=1991)
    for ref, size, winner, price in (
        ("FOD91-08", 4, "Nobleton Farm Service", "$35,073.85"),
        ("FOD91-16", 7, "Westmetro Ford Equipment", "$26,200.45"),
    ):
        bids = _bids(conn, ref)
        assert len(bids) == size and all(b["report_url"] == OPENING for b in bids)
        compliant, = [b for b in bids if b["status"] == "compliant"]
        assert compliant["bidder_name_raw"] == winner and compliant["bid_price"] == price
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount"]) == (winner, price)
        assert (award["report_url"], award["award_date"]) == (AUTHORITY, "1991-03-22")


def test_1991_lakefill_has_three_rates_per_lab_and_different_approved_name(conn, books):
    review.import_year(conn, books, year=1991)
    ref = "ED91-02"
    bids = _bids(conn, ref)
    assert len(bids) == 27 and all(b["report_url"] == OPENING for b in bids)
    assert set(Counter(b["bidder_name_raw"] for b in bids).values()) == {3}
    beak = [b["bid_price"] for b in bids if b["bidder_name_raw"] == "Beak Environmental"]
    assert beak == ["$200.00", "$160.80", "$400.00"]
    assert [b["bidder_name_raw"] for b in bids if b["status"] == "non_compliant"] == ["En Tech"] * 3
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"]) == ("BAS Laboratories Ltd.", "$90,000")
    assert "$200.00" in award["lot"] and "$160.00" in award["lot"]


def test_1991_waterfront_keeps_gst_headings_and_different_opening_amount(conn, books):
    review.import_year(conn, books, year=1991)
    ref = "RMS91-03"
    bids = _bids(conn, ref)
    assert len(bids) == 6 and all(b["hst_basis"] is None for b in bids)
    assert "plus GST" in bids[0]["price_header"]
    assert all("including GST" in b["price_header"] for b in bids[1:])
    assert (bids[1]["bid_price"], bids[1]["status"]) == ("$37,814.40", "compliant")
    award, = _awards(conn, ref)
    assert (award["award_date"], award["award_amount"]) == ("1991-04-19", "$37,814.00")


def test_1991_rental_uses_printed_reference_and_full_equipment_descriptions(conn, books):
    review.import_year(conn, books, year=1991)
    ref = "ED90-03"
    assert _call(conn, "ED91-03") is None
    rates = _bids(conn, ref)
    assert all(b["price_header"] == "Hourly rate" and b["report_url"] == OPENING for b in rates)
    assert Counter(b["bidder_name_raw"] for b in rates) == {
        "MARK O’CONNOR DISPOSAL DEMOLITION LTD.": 16,
        "AURALD ENTERPRISES LIMITED": 16,
        "AMBLER-COURTNEY LIMITED": 17,
        "KAY EQUIPMENT (440630 ONT. INC.)": 5,
        "SARTOR AND SUSIN LIMITED": 15,
        "MICHAEL BROS. EXCAVATING": 14,
    }
    assert [b["bid_price"] for b in rates if "JD850B" in b["lot"]] == ["105.00", "95.00"]
    assert [b["bid_price"] for b in rates if "CAT 225" in b["lot"]] == ["85.00"]
    assert [b["bid_price"] for b in rates if "Tandem Truck" in b["lot"]] == ["40.00", "43.50"]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_date"]) == ("Sartor and Susin Limited", "1991-04-19")
    assert award["award_amount"] is None


def test_1991_quarry_has_two_sites_and_one_combined_authorization(conn, books):
    review.import_year(conn, books, year=1991)
    for ref, first in (("ED91-05", "$33.75"), ("ED91-06", "$34.75")):
        rates = _bids(conn, ref)
        assert Counter(b["lot"] for b in rates) == {"Armour": 3, "RipRap, Tdm": 4, "RipRap, Trail": 6}
        assert rates[0]["bid_price"] == first
        assert [b["bid_price"] for b in rates if b["bidder_name_raw"] == "Wiles Transport Co. Ltd."] == [
            "$22.50", "$15.40",
        ]
    combined, = _awards(conn, "ED91-05")
    assert not _awards(conn, "ED91-06")
    assert "ED91-05" in combined["lot"] and "ED91-06" in combined["lot"]
    assert combined["award_amount"] == "$165,882" and combined["award_date"] == "1991-05-03"


def test_1991_duct_bank_keeps_carried_price_including_contingency(conn, books):
    review.import_year(conn, books, year=1991)
    ref = "ED91-01"
    bids = _bids(conn, ref)
    assert len(bids) == 11
    assert [b["bid_price"] for b in bids[-2:]] == ["$94,023.80", "$98,325.38"]
    assert all(b["status"] == "not_stated" for b in bids)
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"]) == ("Rhucon (1988) Inc.", "$94,023.80")
    assert "contingency" in award["lot"]


def test_1991_mower_omits_three_declines(conn, books):
    review.import_year(conn, books, year=1991)
    bid, = _bids(conn, "FOD91-09")
    assert (bid["bidder_name_raw"], bid["bid_price"], bid["status"]) == (
        "G.C. Duke Equipment Ltd.", "$40,135.00", "compliant",
    )
    award, = _awards(conn, "FOD91-09")
    assert (award["award_date"], award["award_amount"]) == ("1991-05-10", "$40,135")


def test_1991_claireville_keeps_bid_components_and_excludes_authority_estimates(conn, books):
    review.import_year(conn, books, year=1991)
    ref = "PS91-1"
    bids = _bids(conn, ref)
    assert Counter(b["lot"] for b in bids) == {
        "Option A": 9, "Option B": 8, "Foundation": 4, "Interior services": 2, "Interior finish": 4,
    }
    components = [b for b in bids if b["result_stage"] == "Tender submissions"]
    assert [b["bid_price"] for b in components if b["bidder_name_raw"] == "Verne Leonard"] == [
        "$30,250.", "$23,144.", "$20,330.",
    ]
    assert all(b["bid_price_numeric"] is None for b in components)
    assert not any(b["bid_price"] in {"$11,000.", "$39,000.", "$267,604."} for b in bids)
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Verne Leonard Company (1987) Limited", "$256,604", "1991-07-26",
    )


def test_1991_kortright_roof_preserves_flat_section_labels_and_whole_award(conn, books):
    review.import_year(conn, books, year=1991)
    ref = "FOD91-36"
    bids = _bids(conn, ref)
    assert len(bids) == 28
    assert [b["bid_price"] for b in bids if b["bidder_name_raw"] == "Ron Wilson Construction"] == [
        "4,254.25", "4,254.25", "26,442.75", "7,316.75", "8,699.80", "7,316.75", "8,699.80",
    ]
    assert [b["lot"] for b in bids if b["status"] == "compliant" and "Flat" in b["lot"]] == [
        "Flat roof B (i)", "Flat roof B (ii)", "Flat roof B (iii)",
    ]
    assert [b["bid_price"] for b in bids[-7:-5]] == ["22,980.80", "22,982.80"]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"]) == ("Ron Wilson Construction", "$52,350.85")


def test_1991_smith_park_quarry_has_three_rate_columns_and_one_contract(conn, books):
    review.import_year(conn, books, year=1991)
    ref = "ED91-10"
    bids = _bids(conn, ref)
    assert Counter(b["lot"] for b in bids) == {"Rip rap, tandem": 3, "Rip rap, trailer": 5, "Armour": 4}
    assert [b["bid_price"] for b in bids if b["bidder_name_raw"] == "Nelson Aggregates"] == [
        "14.50", "12.85", "18.95",
    ]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"]) == ("Nelson Aggregate Co.", "$63,380")


def test_1991_offset_tractor_uses_executive_report_for_prior_staff_award(conn, books):
    review.import_year(conn, books, year=1991)
    bid, = _bids(conn, "FOD91-37")
    assert bid["status"] == "compliant" and bid["report_url"] == EXECUTIVE
    assert bid["bidder_name_raw"] == "Chas. Richards & Sons Ltd."
    award, = _awards(conn, "FOD91-37")
    assert award["award_amount"] == bid["bid_price"] == "$20,412.50"
    assert award["award_date"] is None


def test_1991_tyndall_marks_three_reviewed_submissions_in_order(conn, books):
    review.import_year(conn, books, year=1991)
    ref = "ED91-11"
    bids = _bids(conn, ref)
    assert [b["bid_price"] for b in bids] == ["$126,432.00", "$161,017.95", "$130,501.48"]
    assert all(b["status"] == "compliant" for b in bids)
    award, = _awards(conn, ref)
    assert (award["award_date"], award["supplier_name_raw"]) == ("1991-09-06", "Emico Contracting Inc.")


def test_1991_black_creek_workshop_retender_has_two_frame_options_and_only_award(conn, books):
    review.import_year(conn, books, year=1991)
    original, reduced = "PS91-5", "PS91-5A"
    assert [b["bid_price"] for b in _bids(conn, original)] == [
        "$84,500.00", "$105,103.00", "$199,191.00", "$119,800.00",
    ]
    assert not _awards(conn, original)
    bids = _bids(conn, reduced)
    assert len(bids) == 5 and all("excluding GST" in b["price_header"] for b in bids)
    assert [(b["bid_price"], b["lot"]) for b in bids if b["bidder_name_raw"] == "Roxson Contractors"] == [
        ("74,098.00", "Wood frame, metal clad"), ("84,000.00", "Steel frame, metal clad"),
    ]
    award, = _awards(conn, reduced)
    assert (award["award_date"], award["award_amount"], award["supplier_name_raw"]) == (
        "1991-11-15", "$61,601.17", "Braunstein Construction",
    )


def test_1991_domtar_separates_original_and_later_revised_contract_total(conn, books):
    review.import_year(conn, books, year=1991)
    ref = "DEMOLITION 7/91"
    assert [b["bid_price"] for b in _bids(conn, ref)] == [
        "$209,195.00", "$198,806.00", "$206,510.00", "$341,998.75",
    ]
    original, change = _awards(conn, ref)
    assert (original["report_url"], original["award_date"], original["award_amount"]) == (
        AUTHORITY, "1991-11-29", "$198,806.00",
    )
    assert (change["report_url"], change["award_date"], change["award_amount"]) == (
        review._url(212499), "1992-04-10", None,
    )
    assert change["supplier_name_raw"] == "Vic Priestly Contracting Limited"
    assert "asbestos" in change["lot"] and "$240,469.66" in change["lot"]


def test_1991_network_omits_decline_and_expenditure_estimate(conn, books):
    review.import_year(conn, books, year=1991)
    ref = "LAN-01/91"
    bids = _bids(conn, ref)
    assert len(bids) == 5 and all(b["bid_price"] is None for b in bids)
    assert not any("Dell" in b["bidder_name_raw"] for b in bids)
    assert [b["bidder_name_raw"] for b in bids if b["status"] == "compliant"] == [
        "Dynasty Computers and Supplies",
    ]
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "Dynasty Computers" and award["award_amount"] is None
    assert award["award_date"] == "1991-11-29"
    assert not _call(conn, OPENING + "#page=37")


def test_1991_vehicle_report_retains_opening_prices_before_tax_corrections(conn, books):
    review.import_year(conn, books, year=1991)
    for ref, size, opened, approved in (
        ("FOD92-01", 4, "$22,702.73", "$22,705.18"),
        ("FOD92-02", 2, "$13,844.47", "$14,271.72"),
        ("FOD92-03", 5, "$18,831.93", "$18,995.83"),
        ("FOD92-04", 5, "$11,902.50", "$11,907.50"),
        ("FOD92-05", 5, "$20,518.70", "$20,518.70"),
        ("FOD92-06", 3, "$11,576.25", "$11,578.00"),
    ):
        bids = _bids(conn, ref)
        assert len(bids) == size and all(b["report_url"] == OPENING for b in bids)
        assert [b["bid_price"] for b in bids if b["status"] == "compliant"] == [opened]
        award, = _awards(conn, ref)
        assert award["award_amount"] == approved and award["report_url"] == EXECUTIVE
        assert award["award_date"] == ("1992-02-07" if ref == "FOD92-05" else None)
    failed = [b["bidder_name_raw"] for b in _bids(conn, "FOD92-05") if b["status"] == "non_compliant"]
    assert failed == ["GMC Truck Centre", "King City Motors"]


def test_1991_last_report_recovers_four_tractor_decisions_from_next_book(conn, books):
    review.import_year(conn, books, year=1991)
    for ref, value in (
        ("FOD92-08", "$57,891.00"), ("FOD92-09", "$26,248.75"),
        ("FOD92-10", "$24,668.00"), ("FOD92-11", "$20,240.00"),
    ):
        bids = _bids(conn, ref)
        assert all(b["report_url"] == NEXT_AUTHORITY for b in bids)
        assert [b["bid_price"] for b in bids if b["status"] == "compliant"] == [value]
        award, = _awards(conn, ref)
        assert (award["award_amount"], award["report_url"]) == (value, NEXT_AUTHORITY)
        assert award["award_date"] == (None if ref == "FOD92-11" else "1992-02-21")
    used, selected = _bids(conn, "FOD92-10")
    assert used["bidder_name_raw"] == selected["bidder_name_raw"] == "Edwards Equipment Sales Ltd."
    assert "rental" in used["lot"] and used["bid_price"] is None
    assert used["lot"] != selected["lot"]


def test_1991_polyresins_keeps_no_cost_arrangement_distinct_from_domtar(conn, books):
    review.import_year(conn, books, year=1991)
    ref = EXECUTIVE + "#page=61"
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"]) == (
        "Greenspoon Bros. Limited", "no cost to the Authority",
    )
    assert award["award_date"] is None and award["award_amount_numeric"] is None
    assert not _bids(conn, ref)


def test_1991_east_point_preserves_submitted_fees_and_only_first_phase_approval(conn, books):
    review.import_year(conn, books, year=1991)
    ref = EXECUTIVE + "#page=92"
    bids = _bids(conn, ref)
    assert [b["bid_price"] for b in bids] == ["$96,107", "113,027", "134,950"]
    assert bids[0]["status"] == "compliant"
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Gore and Storrie Limited", "$107,974", "1991-06-14",
    )
    assert "Phase I" in award["lot"] and award["report_url"] == AUTHORITY


def test_1991_waste_keeps_eighteen_sites_without_annual_program_estimate(conn, books):
    review.import_year(conn, books, year=1991)
    ref = "FOD91-26"
    bids, awards = _bids(conn, ref), _awards(conn, ref)
    assert len(bids) == len(awards) == 18
    assert Counter(a["supplier_name_raw"] for a in awards) == {
        "Sanderson & Sons Ltd.": 11, "Laidlaw Waste Systems": 6, "Browning-Ferris Industries": 1,
    }
    assert {(a["supplier_name_raw"], a["lot"]) for a in awards} == {
        (b["bidder_name_raw"], b["lot"]) for b in bids
    }
    assert all(b["bid_price"] is None for b in bids)
    assert all(a["award_amount"] is None and a["award_date"] == "1991-05-31" for a in awards)


def test_1991_treatability_study_preserves_two_teams_and_mixed_gst_terms(conn, books):
    review.import_year(conn, books, year=1991)
    ref = EXECUTIVE + "#page=208"
    assert _call(conn, ref)["closing_date"] is None
    first, second, third = _bids(conn, ref)
    assert [b["bid_price"] for b in (first, second, third)] == ["$32,040.35", "$33,095.00", "$35,000.00"]
    assert "including GST" in first["price_header"] == second["price_header"]
    assert "excluding GST" in third["price_header"]
    assert "and Beak Consultants Ltd." in second["bidder_name_raw"]
    assert "and Trow, Dames and Moore" in third["bidder_name_raw"]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"]) == ("Natural Environmental Recovery Inc.", "$35,000.00")


def test_1991_monitoring_keeps_diving_and_taxonomy_comparisons_separate(conn, books):
    review.import_year(conn, books, year=1991)
    for page, prices, winner, amount in (
        (210, ["$7,784.60", "$6,259.50", "$9,426.00", "$7,757.50"], "Integrated Explorations Limited", "$6,259.50"),
        (211, ["$14,766.00", "$16,852.50", "$22,470.50", "$11,692.43"], "BII Consultants Limited", "$11,692.43"),
    ):
        ref = EXECUTIVE + f"#page={page}"
        bids = _bids(conn, ref)
        assert [b["bid_price"] for b in bids] == prices
        assert all(b["result_stage"] == "Quotation submissions" for b in bids)
        award, = _awards(conn, ref)
        assert (award["award_date"], award["supplier_name_raw"], award["award_amount"]) == (
            "1991-10-04", winner, amount,
        )


def test_1991_boyd_paving_excludes_nonrespondents_and_keeps_condition(conn, books):
    review.import_year(conn, books, year=1991)
    ref = EXECUTIVE + "#page=234"
    assert [b["bid_price"] for b in _bids(conn, ref)] == ["$40,365.00", "$52,068.80", "$56,943.81"]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"]) == ("Mopal Construction", "$40,365")
    assert "approval of the City of Vaughan" in award["lot"]


def test_1991_don_studies_preserve_separate_teams_and_full_ecosystem_approval(conn, books):
    review.import_year(conn, books, year=1991)
    update, report = EXECUTIVE + "#page=260", EXECUTIVE + "#page=261"
    assert [b["bid_price"] for b in _bids(conn, update)] == ["$24,000", "$24,000", "$24,875"]
    first, = _awards(conn, update)
    assert (first["supplier_name_raw"], first["award_amount"]) == ("Marshall Macklin Monaghan Limited", "$24,875.00")
    bids = _bids(conn, report)
    assert [b["bid_price"] for b in bids] == [
        "$50,000.00", "$49,500.00", "$57,370.00", "$99,425.00", "$50,000.00", "$49,600.00", "$142,900.00",
    ]
    assert "Aqua Four" in bids[0]["bidder_name_raw"] and "Don Weatherbe" in bids[0]["bidder_name_raw"]
    assert all(b["price_header"] == "Project cost (excluding GST)" for b in bids)
    second, = _awards(conn, report)
    assert second["supplier_name_raw"] == "Ecologistics Limited, in association with Paragon Engineering Limited"
    assert second["award_amount"] == "$49,600.00"
    assert first["award_date"] == second["award_date"] == "1991-11-15"


def test_1991_master_plan_letters_do_not_turn_five_invitations_into_submissions(conn, books):
    review.import_year(conn, books, year=1991)
    ref = EXECUTIVE + "#page=149"
    letter, = _bids(conn, ref)
    assert letter["bidder_name_raw"] == "Gartner Lee Limited"
    assert letter["result_stage"] == "Letters of interest" and letter["bid_price"] is None
    original, change = _awards(conn, ref)
    assert (original["award_date"], original["award_amount"]) == ("1991-08-02", "$17,500.00")
    assert (change["award_date"], change["award_amount"]) == ("1991-12-13", "$6,000.00")
    assert "Additional" in change["lot"]


def test_1991_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-1991"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 40, "agency_bid": 349, "agency_award": 58}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 349 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 309
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 170
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 6


@pytest.mark.parametrize("doc", ["211762", "211753", "211754", "211760", "212502", "212499"])
def test_1991_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_1991.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=1991)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

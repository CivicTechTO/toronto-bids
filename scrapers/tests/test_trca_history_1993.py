"""The 1993 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(212482)
EXECUTIVE = review._url(212486)
OPENING = review._url(212487)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_1993.toml"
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


def test_1993_first_fleet_awards_distinguish_staff_and_committee(conn, books):
    review.import_year(conn, books, year=1993)
    for ref, amounts, supplier, total in (
        ("FOD93-02", ["$22,919.90", "$20,680.25", "$23,002.70", "$19,905.51"],
         "Stoneleigh Motors Limited", "$19,905.51"),
        ("FOD93-06", ["$24,233.75", "$24,254.45", "$25,604.00"],
         "King City Motor Products Ltd.", "$24,233.75"),
        ("FOD93-07", ["$15,246.15", "$14,919.35", "$15,640.97", "$15,964.70"],
         "Northtown Ford Sales", "$14,919.35"),
        ("FOD93-10", ["$55,078.10", "$45,448.00", "$53,640.00", "$61,152.40", "$50,979.50"],
         "Nobleton Farm Service Ltd.", "$45,448.00"),
    ):
        bids = _bids(conn, ref)
        assert [b["bid_price"] for b in bids] == amounts
        assert all(b["result_stage"] == "Tender opening" and b["report_url"] == OPENING for b in bids)
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount"], award["report_url"]) == (
            supplier, total, EXECUTIVE,
        )
        assert award["award_date"] == ("1993-03-12" if ref == "FOD93-10" else None)
        assert _call(conn, ref)["closing_date"] is None


def test_1993_single_mower_preserves_tied_low_prices_and_two_models(conn, books):
    review.import_year(conn, books, year=1993)
    bids = _bids(conn, "FOD93-15")
    assert [(b["bidder_name_raw"], b["bid_price"]) for b in bids[:4]] == [
        ("Core Rentals Ltd.", "$18,580.55"), ("Schomber Ford Equipment Sales Ltd.", "$18,852.33"),
        ("Tractor Barn", "$21,233.60"), ("Westmetro Ford Equipment", "$18,580.55"),
    ]
    assert [(b["bidder_name_raw"], b["lot"], b["bid_price"]) for b in bids[4:]] == [
        ("Valance", "F2400", "$21,505.00"), ("Valance", "F2100", "$20,240.00"),
    ]
    award, = _awards(conn, "FOD93-15")
    assert award["supplier_name_raw"] == "Core Rentals Limited" and award["award_date"] is None


def test_1993_final_fleet_report_covers_1994_trade_ins(conn, books):
    review.import_year(conn, books, year=1993)
    for num, supplier, total in (
        (1, "Stoneleigh Motors Ltd.", "$24,930.00"),
        (2, "Northtown Ford Sales", "$31,970.80"),
        (3, "Northtown Ford Sales", "$13,688.10"),
        (4, "King City Motor Products Limited", "$26,657.80"),
    ):
        ref = f"FOD94-{num:02d}"
        bids = _bids(conn, ref)
        assert len(bids) == 5 and min(b["bid_price_numeric"] for b in bids) == float(total[1:].replace(",", ""))
        assert all(b["report_url"] == OPENING for b in bids)
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount"]) == (supplier, total)
        assert award["award_date"] == ("1994-02-11" if num in {2, 4} else None)


def test_1993_equipment_rates_belong_to_ed93_05_despite_appendix_cover(conn, books):
    review.import_year(conn, books, year=1993)
    rows = _bids(conn, "ED93-05")
    rates = [b for b in rows if b["report_url"] == review._url(212493)]
    assert len(rates) == 84 and len({b["lot"] for b in rates}) == 12
    assert all(b["price_header"] == "Rate per hour" for b in rates)
    assert [b["bid_price"] for b in rates if b["bidder_name_raw"] == "Sartor & Susin Limited"] == [
        "56.00", "63.50", "68.00", "56.00", "62.50", "68.75", "93.50", "61.75",
        "42.50", "69.75", "79.00", "38.00",
    ]
    assert [b["bid_price"] for b in rates if b["lot"] == "Rock truck – 14,000 kg"] == [
        "69.75", "75.00", "88.00", "67.95", "85.00", "140.00", "106.00",
    ]
    opening = [b for b in rows if b["report_url"] == OPENING]
    assert len(opening) == 15 and all(b["bid_price"] is None for b in opening)
    assert opening[-1]["bidder_name_raw"] == "Trenco Contraction"
    assert sum(b["bidder_name_raw"] == "Trendco" for b in rates) == 12
    award, = _awards(conn, "ED93-05")
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Sartor and Susin Limited", None, "1993-04-02",
    )


def test_1993_laboratory_competitions_exclude_empty_envelope_and_decline(conn, books):
    review.import_year(conn, books, year=1993)
    lake = _bids(conn, "ED93-01")
    assert [b["bid_price"] for b in lake] == [
        "$23,647.00", "19,126.25", "23,647.00", "28,515.50", "40,339.00",
        "41,451.80", "22,256.00", "26,429.00", "31,297.00",
    ]
    assert not _awards(conn, "ED93-01")
    for ref, amounts, supplier, date in (
        ("RMS93-01", ["$48,459.23", "67,322.26", "51,921.75", "51,160.45", "95,356.26", "60,727.85"],
         "BAS Laboratories Ltd.", "1993-05-07"),
        ("RMS93-02", ["$12,095.25", "$12,786.50", "$13,161.00", "$24,235.50"],
         "BII Consultants Ltd.", "1993-10-08"),
    ):
        bids = _bids(conn, ref)
        assert [b["bid_price"] for b in bids] == amounts
        assert all(b["report_url"] == OPENING for b in bids)
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
            supplier, amounts[0], date,
        )


def test_1993_office_basket_and_letter_paper_cannot_supply_annual_totals(conn, books):
    review.import_year(conn, books, year=1993)
    supplies, paper = "F&A 94-01", "F&A 94-02"
    assert [b["bid_price"] for b in _bids(conn, supplies)] == [None, "$26.65", "$28.57", "$31.05"]
    assert [b["bid_price"] for b in _bids(conn, paper)] == ["$5.50", "$5.42", "$5.50"]
    first, = _awards(conn, supplies)
    assert first["supplier_name_raw"] == "Cambrian Parsons Office Supplies" and first["award_date"] is None
    second, = _awards(conn, paper)
    assert (second["supplier_name_raw"], second["award_date"]) == ("Graphic Papers", "1994-03-04")
    assert all(a["award_amount"] is None and a["report_url"] == review._url(212461) for a in [first, second])


def test_1993_quarry_totals_appear_once_across_two_contracts(conn, books):
    review.import_year(conn, books, year=1993)
    kingsbury = _bids(conn, "ED93-02")
    fishleigh = _bids(conn, "ED93-03")
    assert [b["bid_price"] for b in kingsbury] == ["$24.00", "27.00", "29.00", "22.40"]
    assert [b["bid_price"] for b in fishleigh[:4]] == [b["bid_price"] for b in kingsbury]
    assert [b["bid_price"] for b in fishleigh[4:]] == ["$19.50", "15.25", "19.75", "18.00", "22.20", "16.70"]
    assert all(b["report_url"] == OPENING for b in kingsbury + fishleigh)
    armour, = _awards(conn, "ED93-02")
    riprap, = _awards(conn, "ED93-03")
    assert (armour["supplier_name_raw"], armour["award_amount"], armour["lot"]) == (
        "J. C. Wiles & Sons", "$82,800", "Armour stone – combined ED93-02 and ED93-03",
    )
    assert (riprap["supplier_name_raw"], riprap["award_amount"], riprap["lot"]) == (
        "Nelson Aggregates Co.", "$41,175", "Rip rap stone",
    )
    assert all(a["award_date"] == "1993-06-11" for a in [armour, riprap])


def test_1993_slope_stabilization_distinguishes_delivery_methods(conn, books):
    review.import_year(conn, books, year=1993)
    stone = _bids(conn, "ED93-04")
    gravel = _bids(conn, "ED93-06")
    assert [b["bid_price"] for b in stone] == ["$16.75", "17.95", "$14.50", "14.20", "13.95"]
    assert [b["bid_price"] for b in gravel] == [
        "$19.40", "17.95", "16.50", "$14.70", "14.25", "17.50", "13.95", "13.50",
    ]
    assert {b["lot"] for b in gravel} == {"Clear gravel by stone slingers", "Clear gravel by tandem"}
    assert all(b["price_header"] == "Per metric ton" for b in stone + gravel)
    assert not _awards(conn, "ED93-04") and not _awards(conn, "ED93-06")


def test_1993_boardwalk_and_conditional_bridge_exclude_security(conn, books):
    review.import_year(conn, books, year=1993)
    ref = "ED93-09"
    assert [b["bid_price"] for b in _bids(conn, ref)] == [
        "$319,818.08", "$340,378.22", "$72,000.00", "$196,000.00",
    ]
    awards = _awards(conn, ref)
    assert [(a["lot"], a["award_amount"]) for a in awards] == [
        ("Boardwalk, including GST", "$319,818.08"),
        ("Pedestrian bridge, excluding GST, subject to funding reallocation", "$72,000"),
    ]
    assert all(a["supplier_name_raw"] == "Gateman Milloy" and a["report_url"] == AUTHORITY for a in awards)


def test_1993_retaining_wall_and_roof_keep_deposits_and_unit_rates_out_of_totals(conn, books):
    review.import_year(conn, books, year=1993)
    wall = "ED93-20"
    assert [b["bid_price"] for b in _bids(conn, wall)] == [
        "$256,439.41", "$287,776.50", "$356,096.00", "$287,723.00",
    ]
    roof = "FOD93-35"
    bids = _bids(conn, roof)
    assert [b["bid_price"] for b in bids] == [
        "$32,314.00", "$57,444.71", "$37,940.29", "$39,408.00", "$38,697.00",
        "$24.00", "$30.72", "$3.00", "$16.00", "$4.25",
    ]
    assert all(b["price_header"] == "Individual sheet price (2′ × 4′), plus tax" for b in bids[5:])
    for ref, value, source in ((wall, "$256,439.41", AUTHORITY), (roof, "$32,314", EXECUTIVE)):
        award, = _awards(conn, ref)
        assert (award["award_amount"], award["award_date"], award["report_url"]) == (value, "1993-11-26", source)


def test_1993_islands_study_distinguishes_eoi_fees_and_extra_assignments(conn, books):
    review.import_year(conn, books, year=1993)
    eoi = EXECUTIVE + "#page=7"
    shortlist = _bids(conn, eoi)
    assert [b["bidder_name_raw"] for b in shortlist] == [
        "Atria Engineering Hydraulics Inc.", "W.F. Baird and Associates", "MacLaren Plansearch",
    ]
    assert all(b["bid_price"] is None and b["result_stage"] == "Expressions of interest"
               for b in shortlist)
    assert not _awards(conn, eoi)
    ref = AUTHORITY + "#page=32"
    assert _call(conn, ref)["closing_date"] is None
    offers = _bids(conn, ref)
    assert [b["bid_price"] for b in offers] == ["$189,657", "$240,795", "$299,014"]
    assert all(b["report_url"] == EXECUTIVE and b["result_stage"] == "Proposal submissions"
               for b in offers)
    first, second, third = sorted(_awards(conn, ref), key=lambda a: a["award_date"])
    assert [(a["award_date"], a["award_amount"], a["report_url"]) for a in (first, second, third)] == [
        ("1993-03-26", "$218,000", AUTHORITY),
        ("1993-08-13", "$21,000", EXECUTIVE),
        ("1994-02-11", "$85,000", EXECUTIVE),
    ]
    assert first["supplier_name_raw"] == "W.F. Baird and Associates Coastal Engineers Ltd."
    assert "Ward’s Island" in second["lot"]
    assert "Gibraltar Point" in third["lot"] and "subject to provincial approval" in third["lot"]


def test_1993_smith_design_comparisons_are_independent_of_construction(conn, books):
    review.import_year(conn, books, year=1993)
    for page, fees, name, day, amount in (
        (38, ["$9,200.", "19,560.", "19,900."], "Proctor and Redfern Limited", "1993-04-02", "$12,200"),
        (68, ["$31,600.", "47,850.", "49,000.", "52,450.", "52,500."],
         "Hans Sustronk and Associates Limited", "1993-05-07", "$47,850"),
    ):
        ref = EXECUTIVE + f"#page={page}"
        offers = _bids(conn, ref)
        assert [b["bid_price"] for b in offers] == fees
        assert all(b["result_stage"] == "Proposal submissions" and b["hst_basis"] is None for b in offers)
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_date"], award["award_amount"]) == (name, day, amount)


def test_1993_habitat_workshop_separates_late_submission_and_decline(conn, books):
    review.import_year(conn, books, year=1993)
    ref = EXECUTIVE + "#page=52"
    primary, late, other = _bids(conn, ref)
    assert (primary["bidder_name_raw"], primary["bid_price"]) == ("Gartner Lee Limited", "$11,550")
    assert late["bidder_name_raw"] == "Tarrandus Associates" and late["bid_price"] is None
    assert late["result_stage"] == "Submitted after closing time"
    assert (other["bidder_name_raw"], other["bid_price"]) == ("Beak Consultants Limited", "$12,000")
    award, = _awards(conn, ref)
    assert (award["award_date"], award["award_amount"]) == ("1993-04-02", "$11,550")


def test_1993_don_writer_continuation_has_no_second_competition(conn, books):
    review.import_year(conn, books, year=1993)
    ref = EXECUTIVE + "#page=71"
    offers = _bids(conn, ref)
    assert [b["bidder_name_raw"] for b in offers] == ["Pat Ohlendorf-Moffat", "Mary Rowe", "Ann Silversides"]
    assert all(b["bid_price"] is None and b["result_stage"] == "Letters of interest" for b in offers)
    initial, continuation = sorted(_awards(conn, ref), key=lambda a: a["award_date"] or "")
    assert initial["award_date"] is None and initial["award_amount"] is None
    assert "Vision and Principles" in initial["lot"]
    assert continuation["supplier_name_raw"] == initial["supplier_name_raw"] == "Pat Ohlendorf-Moffat"
    assert (continuation["award_date"], continuation["award_amount"]) == ("1993-05-07", "$25,000")
    assert "subject to funding" in continuation["lot"]
    assert _call(conn, EXECUTIVE + "#page=101") is None  # Direct selection for technical review.


def test_1993_don_management_plans_drop_withdrawal_and_failed_contingency(conn, books):
    review.import_year(conn, books, year=1993)
    ref = EXECUTIVE + "#page=202"
    assert _call(conn, ref)["closing_date"] == "1993-09-29"
    offers = _bids(conn, ref)
    assert [b["bid_price"] for b in offers] == ["$88,010.00", "$89,880.00", "$89,980.00", "$89,209.23"]
    assert all(" with " in b["bidder_name_raw"] and "LGL" not in b["bidder_name_raw"] for b in offers)
    award, = _awards(conn, ref)
    assert (award["award_date"], award["award_amount"]) == ("1993-10-08", "$89,880.00")
    assert award["supplier_name_raw"] == "Gartner Lee Limited, in association with Paul Cosburn and Associates"


def test_1993_aquaria_and_seminar_preserve_non_low_and_tied_quotes(conn, books):
    review.import_year(conn, books, year=1993)
    ref = EXECUTIVE + "#page=123"
    quotes = _bids(conn, ref)
    assert [row["bid_price"] for row in quotes] == ["$10,333.", "$11,379.", "$24,725."]
    assert all(row["result_stage"] == "Quotation submissions" for row in quotes)
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"]) == ("Aquatic Designs", "$11,379")
    ref = EXECUTIVE + "#page=156"
    offers = _bids(conn, ref)
    assert [b["bidder_name_raw"] for b in offers] == [
        "Envired", "Aquafor Engineering Ltd.", "Marshall Macklin Monaghan Ltd.", "Gore and Storrie Ltd.",
    ]
    assert all(b["bid_price"] == "$20,000" and b["hst_basis"] is None for b in offers)
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_date"]) == ("Gore and Storrie Ltd.", "1993-08-13")


def test_1993_book_ends_with_two_survey_comparisons_and_one_limit(conn, books):
    review.import_year(conn, books, year=1993)
    ref = EXECUTIVE + "#page=305"
    assert _call(conn, ref)["closing_date"] is None
    offers = _bids(conn, ref)
    assert [(b["lot"], b["bid_price"], b["status"]) for b in offers] == [
        ("PCB", "$3,650.00", "compliant"), ("PCB", "$4,605.00", "compliant"),
        ("PCB", "$7,350.75", "compliant"), ("Asbestos", "$5,980.00", "not_stated"),
        ("Asbestos", "$7,960.00", "not_stated"),
    ]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Pinchin & Associates", "$11,610.00", "1994-02-11",
    )


def test_1993_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-1993"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 32, "agency_bid": 248, "agency_award": 32}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 248 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 214
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 153
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 5


@pytest.mark.parametrize("doc", ["212487", "212482", "212486", "212493", "212461"])
def test_1993_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_1993.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=1993)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

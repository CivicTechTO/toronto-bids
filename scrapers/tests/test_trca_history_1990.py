"""The 1990 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(211887)
EXECUTIVE = review._url(211890)
OPENING = review._url(211932)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_1990.toml"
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


def test_1990_four_quarry_tenders_share_one_authority_decision(conn, books):
    review.import_year(conn, books, year=1990)
    refs = {"ED90-04": 8, "ED90-05": 8, "ED90-06": 5, "ED90-07": 6}
    for ref, count in refs.items():
        bids = _bids(conn, ref)
        assert len(bids) == count and all(b["report_url"] == OPENING for b in bids)
        assert [(b["lot"], b["bid_price"]) for b in bids if "metric" in b["price_header"]] == [
            ("Rip rap, tandem", "$21.20"), ("Rip rap, trailer", "19.05"),
        ]
        assert all(("metric" in b["price_header"]) == (b["bidder_name_raw"] == "United Aggregates")
                   for b in bids)
    assert all(b["lot"].startswith("Rip rap") for b in _bids(conn, "ED90-06"))
    pooled, = [a for key in refs for a in _awards(conn, key)]
    assert all(key in pooled["lot"] for key in refs)
    assert (pooled["supplier_name_raw"], pooled["award_amount"], pooled["award_date"]) == (
        "Wiles Transport Company Limited", "$263,200", "1990-05-04",
    )
    assert pooled["report_url"] == AUTHORITY


def test_1990_lakefill_keeps_the_opening_rates_before_detection_limit_adjustment(conn, books):
    review.import_year(conn, books, year=1990)
    bids = _bids(conn, "ED90-09")
    assert len(bids) == 18
    assert [b["bid_price"] for b in bids if b["bidder_name_raw"] == "Enviroclean"] == [
        "300.00", "265.00",
    ]
    award, = _awards(conn, "ED90-09")
    assert "$319.50" in award["lot"] and "$265.00" in award["lot"]
    assert award["award_amount"] == "$93,520" and award["report_url"] == EXECUTIVE
    assert award["award_date"] == "1990-03-30"


def test_1990_waterfront_monitoring_surveys_and_analyses_are_distinct(conn, books):
    review.import_year(conn, books, year=1990)
    for ref, count, name, amount in (
        ("RMS90-02", 3, "Tarandus Associates", "$14,387.50"),
        ("ED90-08", 6, "Enviroclean", "$39,539"),
    ):
        bids = _bids(conn, ref)
        assert len(bids) == count and all(b["report_url"] == OPENING for b in bids)
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount"]) == (name, amount)
        assert award["report_url"] == EXECUTIVE and award["award_date"] == "1990-03-30"


def test_1990_sedan_quotes_follow_an_empty_opening_and_keep_both_king_city_offers(conn, books):
    review.import_year(conn, books, year=1990)
    sedan = _bids(conn, "FOD90-15")
    assert len(sedan) == 4 and all(b["report_url"] == EXECUTIVE for b in sedan)
    assert all(b["result_stage"] == "Quotation submissions" for b in sedan)
    assert [(b["bid_price"], b["lot"]) for b in sedan if b["bidder_name_raw"] == "King City Motors"] == [
        ("18,909.32", "First listed offer"), ("19,534.64", "Second listed offer"),
    ]
    truck = _bids(conn, "FOD90-16")
    assert len(truck) == 2 and all(b["report_url"] == OPENING for b in truck)
    for ref, name, price in (
        ("FOD90-15", "Northtown Ford Sales", "$16,528"),
        ("FOD90-16", "GMC Truck Centre", "$15,621.12"),
    ):
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount"]) == (name, price)
        assert award["award_date"] is None and award["report_url"] == EXECUTIVE


def test_1990_weir_and_duct_bank_openings_keep_the_readouts(conn, books):
    review.import_year(conn, books, year=1990)
    weir = _bids(conn, "ED90-01")
    assert len(weir) == 6 and weir[-1]["bid_price"] == "$268,000.00"
    emico, = _awards(conn, "ED90-01")
    assert emico["report_url"] == AUTHORITY and emico["award_date"] == "1990-07-27"
    duct = _bids(conn, "ED90-02")
    assert len(duct) == 11 and duct[-1]["bid_price"] == "$60,900"
    corrected, = _awards(conn, "ED90-02")
    assert corrected["supplier_name_raw"] == duct[-1]["bidder_name_raw"] == "Rhucon (1988) Inc."
    assert corrected["award_amount"] == "$80,900" and corrected["award_date"] == "1990-08-24"


def test_1990_boyd_records_one_response_to_five_invitations(conn, books):
    review.import_year(conn, books, year=1990)
    ref = AUTHORITY + "#page=102"
    bid, = _bids(conn, ref)
    assert bid["report_url"] == OPENING and bid["bid_price"] == "$100,000"
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Marshall Macklin Monaghan Ltd.", "$100,000", "1990-09-07",
    )


def test_1990_dee_avenue_readout_does_not_imply_an_award(conn, books):
    review.import_year(conn, books, year=1990)
    ref = OPENING + "#page=14"
    assert [b["bid_price"] for b in _bids(conn, ref)] == ["$29,300", "$16,950", "$28,300"]
    assert not _awards(conn, ref)


def test_1990_smith_park_stone_distinguishes_trailer_and_tandem_rates(conn, books):
    review.import_year(conn, books, year=1990)
    rows = _bids(conn, "ED90-12")
    assert Counter(b["lot"] for b in rows) == {"Trailer": 4, "Tandem": 1}
    assert all("metric" in b["price_header"] for b in rows)
    assert [(b["bidder_name_raw"], b["bid_price"]) for b in rows if b["lot"] == "Tandem"] == [
        ("Nelson Aggregate Co.", "$19.18"),
    ]
    award, = _awards(conn, "ED90-12")
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "J. C. Wiles and Sons Co. Ltd.", "$44,700", "1990-09-14",
    )


def test_1990_trail_standards_keeps_opening_names_and_the_decision(conn, books):
    review.import_year(conn, books, year=1990)
    ref = EXECUTIVE + "#page=169"
    bids = _bids(conn, ref)
    assert len(bids) == 9 and bids[2]["bidder_name_raw"] == "Eda Collaborative Inc."
    assert min(b["bid_price_numeric"] for b in bids) == 42500
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "E.D.A. Collaborative Ltd."
    assert award["award_amount"] == "$45,000" and award["award_date"] == "1990-09-14"


def test_1990_ajax_walkways_preserves_all_seventeen_opening_prices(conn, books):
    review.import_year(conn, books, year=1990)
    rows = _bids(conn, "ED90-13")
    assert len(rows) == 17 and all(b["report_url"] == OPENING for b in rows)
    assert rows[5]["bid_price"] == "$55,342.05"
    assert {b["bidder_name_raw"] for b in rows if b["status"] == "compliant"} == {
        "Peltar Paving", "Grascan Construction Ltd.", "Empire Paving Ltd.",
    }
    award, = _awards(conn, "ED90-13")
    assert award["award_amount"] == "$54,665" and award["supplier_name_raw"] == "Peltar Paving"


def test_1990_pool_paving_awarded_but_bridge_was_sent_back_for_retender(conn, books):
    review.import_year(conn, books, year=1990)
    pool = _bids(conn, "FOD90-50")
    assert len(pool) == 6 and pool[3]["bid_price"] == "$42,947.08"
    award, = _awards(conn, "FOD90-50")
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Mopal Construction Ltd.", "$27,750", "1990-10-26",
    )
    bridge = _bids(conn, "FOD90-46")
    assert [b["bid_price"] for b in bridge] == ["$88,300", "$130,000"]
    assert "excluding GST" in bridge[0]["price_header"] and "GST" not in bridge[1]["price_header"]
    assert not _awards(conn, "FOD90-46")


def test_1990_last_report_records_four_prior_staff_awards_for_the_1991_fleet(conn, books):
    review.import_year(conn, books, year=1990)
    for ref, count, supplier, price in (
        ("FOD91-03", 4, "Northtown Ford Sales", "$23,757.50"),
        ("FOD91-04", 4, "King City Motor Products Ltd.", "$14,654.09"),
        ("FOD91-05", 4, "Wilson-Niblet Motors Ltd.", "$20,819.30"),
        ("FOD91-06", 3, "Northtown Ford Sales", "$11,803.40"),
    ):
        bids = _bids(conn, ref)
        assert len(bids) == count and all(b["report_url"] == OPENING for b in bids)
        assert sum(b["status"] == "compliant" for b in bids) == 1
        award, = _awards(conn, ref)
        assert award["award_date"] is None and award["report_url"] == EXECUTIVE
        assert (award["supplier_name_raw"], award["award_amount"]) == (supplier, price)
    assert _bids(conn, "FOD91-03")[2]["bid_price"] == "23,634.20"


def test_1990_kortright_cleaning_preserves_monthly_rates_and_the_six_month_term(conn, books):
    review.import_year(conn, books, year=1990)
    rows = _bids(conn, "FOD89-12")
    assert len(rows) == 20 and all(b["report_url"] == review._url(211899) for b in rows)
    assert all(b["price_header"] == "Monthly quote" for b in rows)
    assert [b["bid_price"] for b in rows[:3]] == ["1795.", "1845.", "2250."]
    assert rows[-1]["bid_price"] == "6890."
    assert [b["bidder_name_raw"] for b in rows if b["status"] == "compliant"] == [
        "J-Team Janitorial",
    ]
    award, = _awards(conn, "FOD89-12")
    assert award["lot"] == "Per month for six months"
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "J. Team Janitorial Company", "$2,250", "1990-03-09",
    )


def test_1990_equipment_quotes_keep_seven_schedules_and_one_supplier_on_call(conn, books):
    review.import_year(conn, books, year=1990)
    ref = EXECUTIVE + "#page=54"
    rows = _bids(conn, ref)
    assert Counter(b["bidder_name_raw"] for b in rows) == {
        "CARWELL CONSTRUCTION LTD.": 21, "EAGLE CONTRACTING": 5,
        "KAY EQUIPMENT CONTRACTING AND EQUIPMENT RENTAL": 16,
        "MARDAVE CONSTRUCTION LIMITED": 18, "SARTOR AND SUSIN LTD.": 15,
        "MARK O'CONNOR DISPOSAL DEMOLITION LTD.": 26, "VIC PRIESTLY CONTRACTING LTD.": 21,
    }
    assert all(b["report_url"] == review._url(211899) and b["price_header"] == "Hourly rate"
               for b in rows)
    assert [b["bid_price"] for b in rows if b["bid_price_numeric"] is None] == [
        "125,00", "45,00", "Extra",
    ]
    assert [(b["lot"], b["bid_price"]) for b in rows if b["lot"].startswith("Tandem Truck (")] == [
        ("Tandem Truck (Sartor & Susin)", "40.00"), ("Tandem Truck (Outside Firms)", "43.50"),
    ]
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "Sartor & Susin Limited"
    assert award["award_date"] == "1990-04-20" and award["award_amount"] is None
    assert not _bids(conn, "ED90-03")


def test_1990_unionville_flood_study_caps_only_the_authority_share(conn, books):
    review.import_year(conn, books, year=1990)
    ref = EXECUTIVE + "#page=171"
    assert [b["bid_price"] for b in _bids(conn, ref)] == ["$17,700", "19,950", "20,000"]
    award, = _awards(conn, ref)
    assert "Markham" in award["lot"] and "Authority" in award["lot"]
    assert award["award_amount"] == "$5,000" and award["award_date"] == "1990-09-14"


def test_1990_fill_mapping_traces_the_later_continuation_to_the_original_study(conn, books):
    review.import_year(conn, books, year=1990)
    ref = EXECUTIVE + "#page=192"
    rows = _bids(conn, ref)
    assert [b["bid_price"] for b in rows] == ["$36,600.00", "$43,277.96", "$85,000.00"]
    assert all(b["report_url"] == EXECUTIVE and b["status"] == "compliant" for b in rows)
    awards = sorted(_awards(conn, ref), key=lambda a: a["award_date"])
    assert [(a["award_date"], a["award_amount"], a["report_url"]) for a in awards] == [
        ("1990-10-05", "$36,600", EXECUTIVE), ("1991-10-25", "$16,350.00", review._url(211754)),
    ]
    assert "1992" in awards[1]["lot"] and "Phase I" in awards[1]["lot"]
    assert all(a["supplier_name_raw"] == "R.V. Anderson Associates Limited" for a in awards)


def test_1990_archaeological_assessment_and_benthic_identification(conn, books):
    review.import_year(conn, books, year=1990)
    for page, count, name, price in (
        (193, 2, "Mount McGovern Co. Ltd.", "$10,900"),
        (194, 5, "Mr. Henry Kowalyk", "$8,555"),
    ):
        ref = EXECUTIVE + f"#page={page}"
        rows = _bids(conn, ref)
        assert len(rows) == count and all(b["result_stage"] == "Proposal submissions" for b in rows)
        award, = _awards(conn, ref)
        assert award["award_date"] == "1990-10-05"
        assert (award["supplier_name_raw"], award["award_amount"]) == (name, price)
    assert rows[-1]["bidder_name_raw"] == "Henry E. Kowalyk"


def test_1990_moraine_maps_separate_phase_one_from_the_conditional_balance(conn, books):
    review.import_year(conn, books, year=1990)
    ref = EXECUTIVE + "#page=195"
    assert [b["bid_price"] for b in _bids(conn, ref)] == ["$60,070", "$94,945", "$321,483"]
    first, second = _awards(conn, ref)
    assert first["supplier_name_raw"] == second["supplier_name_raw"] == "Paragon Engineering Ltd."
    assert first["award_amount"] == "$30,000" and first["lot"] == "Phase I"
    assert "1991 funding" in second["lot"] and second["award_amount_numeric"] is None
    assert second["award_amount"] == "$30,070 plus inflationary increase"


def test_1990_cottage_prices_keep_the_labour_assumption(conn, books):
    review.import_year(conn, books, year=1990)
    ref = EXECUTIVE + "#page=62"
    rows = _bids(conn, ref)
    assert [b["bid_price"] for b in rows] == [
        "$22,588", "29,970.", "15,174.", "19,909.", "16,534.", "15,786.",
    ]
    assert [b["bidder_name_raw"] for b in rows if "$4,500" in b["lot"]] == ["Pan-Abode", "Beaver"]
    assert all(b["hst_basis"] is None for b in rows)
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Triple R Company", "$16,534", "1990-05-11",
    )


def test_1990_telephones_keep_the_alternative_outside_the_original_five_responses(conn, books):
    review.import_year(conn, books, year=1990)
    ref = EXECUTIVE + "#page=113"
    rows = _bids(conn, ref)
    original = [b for b in rows if b["result_stage"] == "Proposal submissions"]
    assert len({b["bidder_name_raw"] for b in original}) == 5
    assert [b["bid_price"] for b in original if b["lot"] == "Call processing"] == [
        "$58,353", "$39,922", "$36,945", "$67,705",
    ]
    software, = [b for b in original if b["bidder_name_raw"] == "MACS of Canada"]
    assert software["lot"] == "Call accounting software" and software["bid_price"] is None
    assert [b["bid_price"] for b in rows if b["lot"] == "SX200 upgrade"] == ["$10,779"]
    assert [b["bid_price"] for b in rows if "without PST" in b["price_header"]] == [
        "$74,984", "$81,742",
    ]
    alternative, = [b for b in rows if b["result_stage"] == "Alternative proposal"]
    assert alternative["bid_price"] == "$35,000"
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == alternative["bidder_name_raw"] == "Northern Telecom"
    assert award["award_amount"] == "$35,000" and award["award_date"] == "1990-07-13"
    assert "$100,000" in award["lot"] and "installation" in award["lot"]


def test_1990_pay_equity_award_keeps_the_proposal_call_without_inventing_bids(conn, books):
    review.import_year(conn, books, year=1990)
    ref = EXECUTIVE + "#page=198"
    assert not _bids(conn, ref)
    award, = _awards(conn, ref)
    assert award["report_url"] == EXECUTIVE and award["award_date"] == "1990-10-05"
    assert award["supplier_name_raw"] == "Robert McDowall Associates"
    assert award["award_amount"] == "$10,000"


def test_1990_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-1990"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 32, "agency_bid": 308, "agency_award": 29}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 308 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 279
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 169
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 6


@pytest.mark.parametrize("doc", ["211932", "211887", "211890", "211893", "211899", "211754"])
def test_1990_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_1990.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=1990)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

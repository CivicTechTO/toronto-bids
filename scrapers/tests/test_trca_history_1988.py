"""The 1988 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

EXECUTIVE = review._url(197851)
OPENING = review._url(197878)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_1988.toml"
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


def test_1988_public_participation_records_all_five_responses(conn, books):
    review.import_year(conn, books, year=1988)
    ref = EXECUTIVE + "#page=19"
    rows = _bids(conn, ref)
    assert len(rows) == 5 and all(b["bid_price"] is None for b in rows)
    assert rows[0]["bidder_name_raw"] == "Hutchinson-Reid Limited"
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "ReThink Inc.", "$35,000.00", "1988-03-11",
    )


def test_1988_gull_opening_preserves_late_offer_and_omits_two_no_bids(conn, books):
    review.import_year(conn, books, year=1988)
    ref = OPENING + "#page=2"
    first, late = _bids(conn, ref)
    assert first["bidder_name_raw"] == "Bird Control International Inc."
    assert late["bidder_name_raw"] == "African Lion Safari" and late["bid_price"] == "$28,300.00"
    assert late["report_url"] == OPENING and "Late" in late["price_header"]
    award, = _awards(conn, ref)
    assert award["report_url"] == EXECUTIVE and award["award_date"] == "1988-03-11"
    assert award["supplier_name_raw"] == "Mr. Ulrich Watermann, Bird Control International Inc."
    assert award["award_amount_numeric"] == 25100


def test_1988_trade_in_options_and_allowances_keep_separate_columns(conn, books):
    review.import_year(conn, books, year=1988)
    for suffix, offers, without, total in (
        (6, 5, 4, "$25,331.18"), (7, 5, 2, "$31,111.32"), (8, 5, 4, "$15,383.39"),
        (9, 6, 5, "$18,597,32"), (10, 7, 5, "$11,630.90"),
    ):
        ref = f"FOD88-{suffix:02}"
        rows = _bids(conn, ref)
        assert Counter(b["price_header"] for b in rows) == {
            "With trade": offers, "Without trade": without, "Trade-in allowance": offers,
        }
        assert all(b["report_url"] == OPENING and b["hst_basis"] is None for b in rows)
        award, = _awards(conn, ref)
        assert award["award_amount"] == total and award["award_date"] == "1988-03-11"
        assert award["report_url"] == EXECUTIVE and "With trade" in award["lot"]
    assert _bids(conn, "FOD88-09")[0]["bid_price_numeric"] == 18597.32
    assert _awards(conn, "FOD88-09")[0]["award_amount_numeric"] is None
    assert [(b["lot"], b["bid_price"]) for b in rows if b["bidder_name_raw"] == "Lawrie Veal Chev. Olds Ltd."] == [
        ("With trade, rear-wheel drive", "11,630.90"),
        ("With trade, front-wheel drive", "13,437.06"),
        ("Trade-in allowance, rear-wheel drive", "$8,020."),
        ("Trade-in allowance, front-wheel drive", "$8,020."),
    ]


def test_1988_bulldozer_rental_has_twelve_hourly_rates_and_totals(conn, books):
    review.import_year(conn, books, year=1988)
    rows = _bids(conn, "ED88-01")
    assert Counter(b["lot"] for b in rows) == {"Hourly rate": 12, "Estimated total": 12}
    assert rows[1]["bid_price"] == "$37.99" and rows[13]["bid_price"] == "$53,186.00"
    assert all(b["report_url"] == OPENING for b in rows)
    award, = _awards(conn, "ED88-01")
    assert award["award_amount_numeric"] == 50400 and award["award_date"] == "1988-04-08"
    assert "$36.00 per hour" in award["lot"]


def test_1988_cold_creek_and_rotary_mowers_omit_no_quotes_and_preserve_the_options(conn, books):
    review.import_year(conn, books, year=1988)
    assert [b["bid_price"] for b in _bids(conn, "FOD88-11")] == ["$27,160.00", "28,845.00"]
    assert _awards(conn, "FOD88-11")[0]["supplier_name_raw"] == "Lawry Shooting Sports Inc."
    rows = _bids(conn, "FOD88-16")
    assert len(rows) == 8 and all(b["report_url"] == OPENING for b in rows)
    assert rows[0]["status"] == "non_compliant" and rows[-1]["status"] == "compliant"
    assert [(b["lot"], b["bid_price"], b["status"]) for b in rows if b["bidder_name_raw"] == "Turf Care Products"] == [
        ("a", "96,915.25", "not_stated"), ("b", "93,919.25", "non_compliant"),
    ]
    award, = _awards(conn, "FOD88-16")
    assert (award["supplier_name_raw"], award["award_amount_numeric"]) == ("Hutchinson Farm Supply Ltd.", 96809.32)


def test_1988_site_specific_rip_rap_rates_share_two_material_approvals(conn, books):
    review.import_year(conn, books, year=1988)
    for suffix, rates in ((2, [16.95, 15.45]), (3, [17.10, 15.60]), (4, [17.10, 15.60])):
        ref = f"ED88-0{suffix}"
        rows = _bids(conn, ref)
        assert len(rows) == (9 if suffix == 2 else 2)
        assert [b["bid_price_numeric"] for b in rows
                if b["bidder_name_raw"] == "United Aggregates" and b["lot"].startswith("Rip rap")] == rates
        if suffix != 2:
            assert "ED88-02" in _call(conn, ref)["title"] and not _awards(conn, ref)
    armor, rip = _awards(conn, "ED88-02")
    for award in (armor, rip):
        assert all(ref in award["lot"] for ref in ("ED88-02", "ED88-03", "ED88-04"))
        assert award["report_url"] == EXECUTIVE and award["award_date"] == "1988-04-29"
    assert (armor["supplier_name_raw"], armor["award_amount_numeric"]) == ("Wiles Transport Company Limited", 89091)
    assert (rip["supplier_name_raw"], rip["award_amount_numeric"]) == ("Nelson Aggregate Company", 31130)


def test_1988_gravel_quotes_identify_the_valid_trailer_rate(conn, books):
    review.import_year(conn, books, year=1988)
    rows = _bids(conn, "ED88-05")
    assert Counter(b["lot"] for b in rows) == {"Tandem": 8, "Trailer": 6}
    assert {b["bid_price"] for b in rows if b["status"] == "non_compliant"} == {"5.75", "5.55"}
    award, = _awards(conn, "ED88-05")
    assert (award["supplier_name_raw"], award["award_amount_numeric"]) == ("Vicdom Sand and Gravel", 56500)


def test_1988_paving_keeps_distinct_july_and_september_decisions(conn, books):
    review.import_year(conn, books, year=1988)
    for ref, count, winner, price, day in (
        ("ED-88-07", 6, "Empire Paving", 70095, "1988-07-15"),
        ("ED-88-09", 8, "D. Crupi & Sons", 89201.25, "1988-07-15"),
        ("ED88-06", 11, "Metro Paving Inc.", 55299, "1988-09-07"),
    ):
        rows = _bids(conn, ref)
        assert len(rows) == count and all(b["report_url"] == OPENING for b in rows)
        award, = _awards(conn, ref)
        assert award["award_date"] == day and award["report_url"] == EXECUTIVE
        assert (award["supplier_name_raw"], award["award_amount_numeric"]) == (winner, price)


def test_1988_three_prior_staff_tractor_orders_and_one_executive_truck_approval(conn, books):
    review.import_year(conn, books, year=1988)
    for suffix, name, amount in (
        (24, "Nobleton Farm Equipment Limited", 24300),
        (25, "Westmetro Ford Equipment", 17827.56),
        (26, "Westmetro Ford", 15473.16),
    ):
        ref = f"FOD88-{suffix}"
        rows = _bids(conn, ref)
        assert len(rows) == 5 and all(b["status"] == "compliant" for b in rows)
        award, = _awards(conn, ref)
        assert award["award_date"] is None
        assert (award["supplier_name_raw"], award["award_amount_numeric"]) == (name, amount)
    truck, = _bids(conn, "FOD88-14")
    assert truck["bidder_name_raw"] == "McLeave International" and truck["status"] == "compliant"
    award, = _awards(conn, "FOD88-14")
    assert (award["supplier_name_raw"], award["award_date"], award["award_amount_numeric"]) == (
        "McCleave Truck Sales Limited", "1988-08-12", 63356.69,
    )


def test_1988_cold_creek_rentals_keep_size_and_float_conditions(conn, books):
    review.import_year(conn, books, year=1988)
    rows = _bids(conn, "PS88-3")
    assert len(rows) == 21 and Counter(b["status"] for b in rows) == {"compliant": 7, "non_compliant": 14}
    assert [b["bid_price"] for b in rows if b["lot"] == "Float moves"] == [
        "300/machine", "Incl.in price", "200/machine",
    ]
    assert all("fuel" in b["price_header"] for b in rows[:6])
    assert [b["bid_price_numeric"] for b in rows if b["lot"].startswith("Dozer")][3:6] == [90, 80, 55]
    award, = _awards(conn, "PS88-3")
    assert award["supplier_name_raw"] == "Davis Construction" and award["award_amount"] is None


def test_1988_bellamy_preserves_the_two_nelson_sources_and_printed_united_total(conn, books):
    review.import_year(conn, books, year=1988)
    rows = _bids(conn, "ED88-10")
    assert len(rows) == 14 and [b["bid_price"] for b in rows[3:6]] == ["22.05", "17.65", "19.80"]
    assert rows[3]["bidder_name_raw"] == "Nelson Aggregates (Orillia)"
    assert rows[4]["bidder_name_raw"] == "Nelson Aggregates (Burlington)"
    assert rows[-2]["bid_price"] == "43,659.00"
    award, = _awards(conn, "ED88-10")
    assert award["award_amount_numeric"] == 34900 and award["award_date"] == "1988-09-07"


def test_1988_guildwood_replaced_the_two_nelson_lots_without_a_new_total(conn, books):
    review.import_year(conn, books, year=1988)
    rows = _bids(conn, "ED88-11")
    assert len(rows) == 10 and all(b["report_url"] == OPENING for b in rows)
    assert [b["bid_price"] for b in rows if b["bidder_name_raw"] == "Wiles Transport"] == ["16.45", "13.80"]
    assert [b["lot"] for b in rows if b["bidder_name_raw"] == "Dufferin Aggregates"] == [
        "Armour stone", "Rip rap, small", "Rip rap, larger",
    ]
    award, = _awards(conn, "ED88-11")
    assert (award["supplier_name_raw"], award["award_date"]) == ("Wiles Transport Co.", "1988-11-18")
    assert award["award_amount"] is None and "replacement" in award["lot"]


def test_1988_report_eight_preserves_conflicting_vehicle_number(conn, books):
    review.import_year(conn, books, year=1988)
    for ref in ("FOD89-03", "FOD89-05"):
        rows = _bids(conn, ref)
        assert len(rows) == 5 and all(b["status"] == "not_stated" for b in rows)
        assert rows[0 if ref == "FOD89-03" else -1]["price_header"] == "Unit Price (without trade)"
        assert not _awards(conn, ref)
    assert rows[1]["bidder_name_raw"] == "General Motors of Canada Ltd.,"
    assert rows[1]["bid_price"] == "24,760.21"
    disputed = EXECUTIVE + "#page=235"
    assert not _bids(conn, disputed)
    award, = _awards(conn, disputed)
    assert award["supplier_name_raw"] == "Lawrie Veal Chev Ltd."
    assert "FOD89-03" in award["lot"] and "FOD89-05" in award["lot"]
    assert award["award_amount_numeric"] == 24760.21
    assert award["award_date"] == "1989-01-06"


def test_1988_report_eight_original_trucks_and_equipment(conn, books):
    review.import_year(conn, books, year=1988)
    for num, count, amount in (
        (1, 4, 14377.42), (4, 5, 12413.12), (6, 6, 49816.08), (7, 8, 44368.56),
        (8, 8, 24709.32), (9, 8, 26566.92), (10, 6, 25594.92),
    ):
        ref = f"FOD89-{num:02}"
        rows = _bids(conn, ref)
        assert len(rows) == count and all(b["report_url"] == OPENING for b in rows)
        assert [b["bid_price_numeric"] for b in rows if b["status"] == "compliant"] == [amount]
        award, = _awards(conn, ref)
        assert award["award_amount_numeric"] == amount and award["award_date"] == "1989-01-06"
        assert award["report_url"] == EXECUTIVE
    assert rows[-1]["lot"] == "Alternate"
    assert [b["lot"] for b in _bids(conn, "FOD89-07")[:2]] == ["Model 360", "Model 253"]
    truck = _bids(conn, "FOD89-02")
    assert len(truck) == 5 and truck[2]["bid_price"] == "15,761,12"
    assert truck[2]["bid_price_numeric"] is None and not _awards(conn, "FOD89-02")


def test_1988_pool_and_maintenance_building_referred_for_retender(conn, books):
    review.import_year(conn, books, year=1988)
    pool, = _bids(conn, "FOD88-36")
    assert pool["bidder_name_raw"] == "Gazzola Paving Limited" and pool["bid_price_numeric"] == 215000
    assert not _awards(conn, "FOD88-36")
    ref = OPENING + "#page=29"
    rows = _bids(conn, ref)
    assert len(rows) == 4 and not _awards(conn, ref)
    assert rows[1]["bid_price"] == "69,210+22,560 (for excavation and gravel)"
    assert rows[1]["bid_price_numeric"] is None and rows[3]["bid_price_numeric"] == 220800


def test_1988_east_point_tracks_original_ceiling_and_unpriced_revision(conn, books):
    review.import_year(conn, books, year=1988)
    ref = EXECUTIVE + "#page=178"
    rows = _bids(conn, ref)
    assert [b["bidder_name_raw"] for b in rows] == [
        "MacLaren Plansearch Inc.", "Hough, Stansbury and Woodland", "Ecoplans Limited",
    ]
    assert all(b["bid_price"] is None and b["report_url"] == EXECUTIVE for b in rows)
    first, next_year = _awards(conn, ref)
    assert first["award_date"] == "1988-10-14" and first["report_url"] == EXECUTIVE
    assert first["award_amount_numeric"] == 40000 and "ceiling" in first["lot"]
    assert next_year["award_date"] == "1989-10-13" and next_year["report_url"] == review._url(198157)
    assert next_year["award_amount"] is None and "$40,000 to $77,000" in next_year["lot"]
    assert next_year["supplier_name_raw"] == first["supplier_name_raw"]


def test_1988_claireville_roof_scope_and_supplier_agree_despite_number(conn, books):
    review.import_year(conn, books, year=1988)
    rows = _bids(conn, "FOD88-38")
    assert [b["bid_price_numeric"] for b in rows] == [52842, 56195, 58176]
    assert all("sales taxes" in b["price_header"] and b["hst_basis"] is None for b in rows)
    award, = _awards(conn, "FOD88-38")
    assert award["supplier_name_raw"] == "Bothwell-Accurate Company Limited"
    assert award["award_amount_numeric"] == 52842 and award["award_date"] == "1988-11-18"
    assert "FOD88-36" in award["lot"] and not _awards(conn, "FOD88-36")


def test_1988_cleaning_and_pickup_keep_the_actual_terms(conn, books):
    review.import_year(conn, books, year=1988)
    cleaning = OPENING + "#page=31"
    assert "FOD89-12" in _call(conn, cleaning)["title"]
    assert _call(conn, "FOD89-12") is None  # Reissued under this number in the 1990 book.
    rows = _bids(conn, cleaning)
    assert len(rows) == 5 and all(b["bid_price_numeric"] is None for b in rows)
    assert rows[2]["bid_price"] == "$2,350/month + $750 one time start up"
    clean, = _awards(conn, cleaning)
    assert clean["award_amount"] == "$1,995/month + $350 one time start up"
    assert clean["award_amount_numeric"] is None and clean["award_date"] == "1989-01-06"
    assert len(_bids(conn, "FOD89-02B")) == 4
    pickup, = _awards(conn, "FOD89-02B")
    assert pickup["supplier_name_raw"] == "Northtown Ford Sales Ltd."
    assert pickup["award_date"] is None and pickup["award_amount_numeric"] == 14256.68


def test_1988_gull_program_keeps_conditional_second_year(conn, books):
    review.import_year(conn, books, year=1988)
    rows = _bids(conn, "RMS89-01")
    assert [(b["lot"], b["bid_price"]) for b in rows] == [
        ("1989", "26,475"), ("1989", "18,700"), ("1990", "27,975"), ("1990", "19,822"),
    ]
    assert all(b["status"] == "not_stated" and b["report_url"] == OPENING for b in rows)
    first, second = _awards(conn, "RMS89-01")
    assert first["award_amount_numeric"] == 26475 and first["award_date"] == "1989-02-10"
    assert first["supplier_name_raw"] == second["supplier_name_raw"] == "Bird Control International"
    assert "1990" in second["lot"] and "budget" in second["lot"]
    assert second["award_amount"] is None and second["report_url"] == EXECUTIVE


def test_1988_equipment_rental_rates_and_one_as_needed_approval(conn, books):
    review.import_year(conn, books, year=1988)
    ref = EXECUTIVE + "#page=18"
    rows = _bids(conn, ref)
    assert Counter(b["bidder_name_raw"] for b in rows) == {
        "AMBLER-COURTNEY LIMITED": 47, "KAY EQUIPMENT": 14,
        "VIC PRIESTLY CONTRACTING LTD.": 12, "DON RISK EQUIPMENT LIMITED": 7,
        "PETREX CONTRACTING INC.": 18, "MARK O'CONNOR DISPOSAL DEMOLITION LTD.": 20,
        "DAGMAR CONSTRUCTION LIMITED": 70, "SARTOR & SUSIN LTD.": 14,
    }
    assert all(b["report_url"] == review._url(197872) and b["lot"] for b in rows)
    assert all(b["result_stage"] == "Quotation submissions" and b["hst_basis"] is None for b in rows)
    assert Counter(b["price_header"] for b in rows) == {
        "Hourly rate": 190, "Attachments, teeth excluded": 9, "Per machine": 1, "Float moves": 2,
    }
    assert [b["bid_price"] for b in rows if b["bid_price_numeric"] is None] == [
        "$1050.00/p.m.", "$1050.00/p.m.", "$1050.00/p.m.", "$3600.00/p.m.", "$1050.00/p.m.",
        "$1575.00/p.m.", "$2100.00/p.m.", "$2625.00/p.m.", "$3675.00/p.m.",
    ]
    assert [b["bid_price_numeric"] for b in rows[-5:]] == [38.5, 42, 78, 160, 120]
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "Sartor & Susin Limited"
    assert award["award_amount"] is None and award["award_date"] == "1988-03-11"
    assert award["report_url"] == EXECUTIVE


def test_1988_don_river_prime_proposals_and_team_award(conn, books):
    review.import_year(conn, books, year=1988)
    ref = EXECUTIVE + "#page=36"
    call = _call(conn, ref)
    assert call["closing_date"] == "1988-03-01" and call["posted_date"] is None
    rows = _bids(conn, ref)
    assert [b["bid_price_numeric"] for b in rows] == [124050, 65500, 64430, 52000, 47179]
    assert rows[3]["bidder_name_raw"] == "Paul Thiel Associates Ltd."
    assert all(b["result_stage"] == "Proposal submissions" for b in rows)
    team, = _awards(conn, ref)
    assert team["award_amount_numeric"] == 52000 and team["award_date"] == "1988-04-08"
    assert team["supplier_name_raw"] == (
        "Paul Thiel Associates Ltd. in conjunction with Beak Consultants Ltd. and Gore and Storrie Ltd."
    )


def test_1988_waterfront_studies_on_same_page_are_independent(conn, books):
    review.import_year(conn, books, year=1988)
    scuba = EXECUTIVE + "#page=103&search=SCUBA"
    analyses = EXECUTIVE + "#page=103&search=Chemical"
    assert [b["bid_price_numeric"] for b in _bids(conn, scuba)] == [9000, 10180, 11205]
    assert [b["bid_price_numeric"] for b in _bids(conn, analyses)] == [39080, 64644, 53272, 39105]
    first, = _awards(conn, scuba)
    second, = _awards(conn, analyses)
    assert first["award_date"] == second["award_date"] == "1988-07-15"
    assert first["award_amount_numeric"] == 11895 and first["supplier_name_raw"] == "Tarandus Associates Ltd."
    assert second["award_amount_numeric"] == 39080 and second["supplier_name_raw"] == "Beak Consultants Ltd."
    assert first["report_url"] == second["report_url"] == EXECUTIVE


def test_1988_engineering_proposals_and_mill_quotations(conn, books):
    review.import_year(conn, books, year=1988)
    for page, prices, amount, day in (
        (79, [11100, 12500], 11100, "1988-06-10"),
        (102, [31000, 30000, 18900], 18900, "1988-07-15"),
        (104, [40260, 44950, 51265, 52830], 44950, "1988-07-15"),
        (142, [16200, 23750, 25000], 16200, "1988-09-07"),
    ):
        ref = EXECUTIVE + f"#page={page}"
        rows = _bids(conn, ref)
        assert [b["bid_price_numeric"] for b in rows] == prices
        assert all(b["result_stage"] == "Proposal submissions" for b in rows)
        award, = _awards(conn, ref)
        assert award["award_amount_numeric"] == amount and award["award_date"] == day
    ref = EXECUTIVE + "#page=128"
    rows = _bids(conn, ref)
    assert [b["bid_price"] for b in rows] == ["$27,475.00", "33,075.00"]
    assert all(b["hst_basis"] is None and b["status"] == "compliant" for b in rows)
    award, = _awards(conn, ref)
    assert award["supplier_name_raw"] == "Milverton Millwrights (1975) Limited"
    assert award["award_amount_numeric"] == 27475 and award["award_date"] == "1988-08-12"


def test_1988_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-1988"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 51, "agency_bid": 542, "agency_award": 47}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 542 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 487
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 237
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 4


@pytest.mark.parametrize("doc", ["197878", "197851", "197872", "198157"])
def test_1988_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_1988.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=1988)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

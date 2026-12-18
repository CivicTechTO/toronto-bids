"""The 2002 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(213034)
EXECUTIVE = review._url(213027)
OPENING = review._url(213040)
NEXT_AUTHORITY = review._url(213175)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_2002.toml"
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


def test_2002_printer_shop_uses_the_resolution_number_and_barn_subtotal(conn, books):
    review.import_year(conn, books, year=2002)
    printer = _bids(conn, "ES02-01")
    assert [b["bid_price"] for b in printer] == ["$73,300", "$89,000", "$102,050", "$106,400", "$147,000"]
    assert all(b["report_url"] == EXECUTIVE for b in printer)
    assert _call(conn, "ES02-02") is None
    award, = _awards(conn, "ES02-01")
    assert (award["supplier_name_raw"], award["award_date"]) == ("J.D. Strachan Construction Ltd.", "2002-02-22")
    barn = _bids(conn, "ES02-03")
    assert [b["bid_price"] for b in barn] == ["76,845.00", "86,300.00", "109,800.00", "114,300.00"]
    assert all(b["report_url"] == AUTHORITY for b in barn)
    assert _awards(conn, "ES02-03")[0]["award_amount"] == "$76,845.00"
    carriage = _bids(conn, "ES02-14")
    assert len(carriage) == 5 and all(b["report_url"] == EXECUTIVE for b in carriage)
    assert all("Rutherford" not in b["bidder_name_raw"] for b in carriage)
    approved, = _awards(conn, "ES02-14")
    assert (approved["report_url"], approved["award_date"], approved["award_amount"]) == (
        AUTHORITY, "2003-01-24", "$122,300",
    )


def test_2002_equipment_and_lab_use_their_distinct_comparisons(conn, books):
    review.import_year(conn, books, year=2002)
    tractor = _bids(conn, "ES02-05")
    assert len(tractor) == 5 and all(b["report_url"] == OPENING for b in tractor)
    assert _awards(conn, "ES02-05")[0]["award_amount"] == "$37,294.20"
    skid = _bids(conn, "ES02-06")
    assert len(skid) == 10 and len({b["bidder_name_raw"] for b in skid}) == 8
    assert [(b["lot"], b["bid_price"]) for b in skid if b["bidder_name_raw"] == "Battlefield Equipment"] == [
        ("Caterpillar 236", "$53,933.17"), ("Caterpillar 246", "$57,887.07"),
    ]
    assert {b["report_url"] for b in skid} == {EXECUTIVE}
    assert _awards(conn, "ES02-06")[0]["award_date"] == "2002-06-07"
    assert [b["bid_price"] for b in _bids(conn, "ES02-04")] == ["$49,825.00", "$51,225.00", "$63,860.00"]
    assert _awards(conn, "ES02-04")[0]["award_amount"] == "$49,825"


def test_2002_head_office_separates_product_options_and_reviewed_costs(conn, books):
    review.import_year(conn, books, year=2002)
    siding = _bids(conn, "F&BD 1/02")
    assert [b["bid_price"] for b in siding] == ["$32,522.00", "$35,192.30", "$29,746.00", "$42,969.06"]
    assert _awards(conn, "F&BD 1/02")[0]["award_date"] == "2002-05-03"
    lighting = _bids(conn, "F&BD 2/02")
    assert [b["bidder_name_raw"] for b in lighting] == ["H.F.M. Electrical Co. Ltd.", "Reilly's Security Services"]
    carpet = f"{EXECUTIVE}#page=495"
    entropy, transformation = _bids(conn, carpet)[:3], _bids(conn, carpet)[3:]
    assert len(entropy) == len(transformation) == 3
    assert (entropy[0]["lot"], entropy[0]["report_url"]) == ("Entropy", OPENING)
    assert (transformation[0]["bid_price"], transformation[0]["report_url"]) == ("$80,830.00", EXECUTIVE)
    award, = _awards(conn, carpet)
    assert (award["lot"], award["award_amount"]) == ("Transformation", "$73,605.30")


def test_2002_truck_review_and_unawarded_mimico_opening(conn, books):
    review.import_year(conn, books, year=2002)
    trucks = _bids(conn, "FM2002-01")
    assert [b["bid_price"] for b in trucks] == ["$83,145.00", "$83,846.50", "$84,492.20"]
    assert _awards(conn, "FM2002-01")[0]["award_date"] == "2003-01-17"
    mimico = _bids(conn, "WM-02-EM-01")
    assert len(mimico) == 6 and all(b["report_url"] == OPENING for b in mimico)
    assert mimico[-1]["bid_price"] == "$24,500 + Add on's" and mimico[-1]["bid_price_numeric"] is None
    assert not _awards(conn, "WM-02-EM-01")


def test_2002_maple_reissue_shares_one_reference_and_only_the_new_approval(conn, books):
    review.import_year(conn, books, year=2002)
    assert [(b["lot"], b["bid_price"], b["report_url"]) for b in _bids(conn, "CA02-001")] == [
        ("Original tender", "$46,582.40", OPENING), ("Original tender", "$45,636.50", OPENING),
        ("Reissued tender", "$46,582.40", EXECUTIVE), ("Reissued tender", "$45,926.50", EXECUTIVE),
    ]
    assert _call(conn, "CA02-001")["closing_date"] is None
    award, = _awards(conn, "CA02-001")
    assert (award["lot"], award["award_amount"], award["award_date"]) == (
        "Reissued tender", "$45,926.50", "2003-01-17",
    )


def test_2002_paper_keeps_the_stock_prices_and_distinguishes_the_fallback(conn, books):
    review.import_year(conn, books, year=2002)
    quotes = _bids(conn, "F&BD 2002-03")
    assert len(quotes) == 42 and len({b["lot"] for b in quotes}) == 16
    assert Counter(b["bidder_name_raw"] for b in quotes) == {"Cascade": 13, "Buntin Reid": 14, "Coast": 15}
    assert [b["bid_price"] for b in quotes[:3]] == ["6.47", "6.74", "7.25"]
    assert "30%" in quotes[1]["price_header"]
    assert [(a["supplier_name_raw"], a["award_amount"]) for a in _awards(conn, "F&BD 2002-03")] == [
        ("Cascades Resources", None), ("Coast Paper", None),
    ]


def test_2002_groundwater_counts_five_lots_and_one_exact_2003_continuation(conn, books):
    review.import_year(conn, books, year=2002)
    ypd = f"{AUTHORITY}#page=22"
    bids = _bids(conn, ypd)
    assert sorted(Counter(b["lot"] for b in bids).values()) == [2, 3, 3, 3, 3]
    assert [b["bid_price"] for b in bids if b["bid_price"]] == [
        "$304,750", "$181,344", "$187,510", "$173,820", "$183,460",
    ]
    assert sum(b["bidder_name_raw"] == "Earthfx/Gartner Lee" for b in bids) == 2
    awards = _awards(conn, ypd)
    assert sum(a["report_url"] == AUTHORITY for a in awards) == 5
    continuation, = [a for a in awards if a["report_url"] == NEXT_AUTHORITY]
    assert (continuation["supplier_name_raw"], continuation["award_date"], continuation["award_amount"]) == (
        "Quantec Logging Services Inc.", "2003-03-28", "$50,000",
    )


def test_2002_emergency_dredging_does_not_create_a_bid(conn, books):
    review.import_year(conn, books, year=2002)
    assert not _bids(conn, "ES02-07")
    award, = _awards(conn, "ES02-07")
    assert (award["supplier_name_raw"], award["award_date"], award["award_amount"]) == (
        "Toronto Port Authority", "2002-04-26", "$258,000",
    )


def test_2002_site_assessments_distinguish_staff_selection_and_optional_scope(conn, books):
    review.import_year(conn, books, year=2002)
    review_ref = f"{EXECUTIVE}#page=222"
    assert [b["bid_price"] for b in _bids(conn, review_ref)] == ["$34,848.00", "$27,072.00", "$41,040.00"]
    assert _awards(conn, review_ref)[0]["award_amount"] == "$34,848.00"
    boyd = f"{EXECUTIVE}#page=225"
    assert [b["bid_price"] for b in _bids(conn, boyd)] == ["$9,400", "$10,610"]
    staff, = _awards(conn, boyd)
    assert (staff["supplier_name_raw"], staff["award_date"]) == ("Trow Consulting Engineers Ltd", None)
    kortright = f"{EXECUTIVE}#page=230"
    assert [b["bid_price"] for b in _bids(conn, kortright)] == [None, None, "$19,950", "$3,000"]
    assert [(a["lot"], a["award_amount"]) for a in _awards(conn, kortright)] == [
        ("Building assessment", "$19,950"), ("Ergonomic and functionality assessment", "$3,000"),
    ]


def test_2002_floodline_awards_and_riparian_zones_only_name_submitting_firms(conn, books):
    review.import_year(conn, books, year=2002)
    humber = f"{AUTHORITY}#page=169"
    bids = _bids(conn, humber)
    assert Counter(b["lot"] for b in bids) == {"City of Toronto": 2, "Peel Region": 3, "East Humber": 3}
    assert all(b["report_url"] == EXECUTIVE and "Giffels" not in b["bidder_name_raw"] for b in bids)
    assert [(a["lot"], a["supplier_name_raw"]) for a in _awards(conn, humber)] == [
        ("City of Toronto", "J.F. Sabourin and Associates Inc."),
        ("East Humber", "Acres and Associated Environmental Ltd."),
        ("Peel Region", "Brian Greck and Associates"),
    ]
    assert all(a["award_date"] == "2002-06-21" and a["award_amount"] is None for a in _awards(conn, humber))
    duffins = f"{EXECUTIVE}#page=571"
    assert [b["bid_price"] for b in _bids(conn, duffins)] == ["$21,200", "$17,960", "$21,213"]
    assigned, = _awards(conn, duffins)
    assert (assigned["award_date"], assigned["award_amount"]) == ("2002-09-06", "$21,213")
    assert [b["bid_price"] for b in _bids(conn, f"{EXECUTIVE}#page=746")] == [
        "$12,840.00", "$17,888.26", "$20,302.18", "$33,592.65",
    ]
    riparian = f"{EXECUTIVE}#page=753"
    assert len(_bids(conn, riparian)) == 3
    assert _awards(conn, riparian)[0]["award_amount"] == "$22,268.25"


def test_2002_claremont_marks_the_incomplete_quote_without_guessing_its_price(conn, books):
    review.import_year(conn, books, year=2002)
    claremont = f"{EXECUTIVE}#page=326"
    bids = _bids(conn, claremont)
    assert len(bids) == 4
    assert (bids[-1]["bidder_name_raw"], bids[-1]["status"]) == ("CANDO Renovations Inc.", "non_compliant")
    assert (bids[-1]["bid_price"], bids[-1]["bid_price_numeric"]) == ("$21,00.00 (error)", None)
    assert _awards(conn, claremont)[0]["award_amount"] == "$32,480.00"


def test_2002_two_parish_contracts_and_waterworks_retain_the_approved_scope(conn, books):
    review.import_year(conn, books, year=2002)
    study = f"{EXECUTIVE}#page=327"
    assert [b["bid_price"] for b in _bids(conn, study)] == ["$28,314", "$26,697", "$27,500"]
    assert _awards(conn, study)[0]["award_amount"] == "$26,297"
    monitoring = f"{EXECUTIVE}#page=329"
    assert len(_bids(conn, monitoring)) == 3
    assert _awards(conn, monitoring)[0]["award_amount"] == "$47,567.00"
    water = f"{EXECUTIVE}#page=331"
    assert [b["bid_price"] for b in _bids(conn, water)] == [
        "$57,544", "$48,126", "$36,869", "$43,550", "$39,930",
    ]
    engineering, = _awards(conn, water)
    assert (engineering["supplier_name_raw"], engineering["award_amount"]) == (
        "Gamsby and Mannerow Limited", "$26,000",
    )


def test_2002_hvac_distinguishes_design_options_from_the_revised_installation_tender(conn, books):
    review.import_year(conn, books, year=2002)
    design = f"{EXECUTIVE}#page=391"
    fees = _bids(conn, design)
    assert len(fees) == 11 and len({b["bidder_name_raw"] for b in fees}) == 5
    assert fees[1]["bidder_name_raw"] == "Keen Engineering Co. Ltd." and fees[1]["bid_price"] is None
    assert [b["bid_price"] for b in fees[-4:]] == [
        "$17,250", "$28,080", "$26,040", "9.5% of cost of work",
    ]
    assert fees[-1]["bid_price_numeric"] is None
    range_award, = _awards(conn, design)
    assert range_award["award_amount"] == "between $17,250 and $28,080"
    assert range_award["award_amount_numeric"] is None
    install = f"{AUTHORITY}#page=240"
    assert _call(conn, install)["closing_date"] == "2002-09-20"
    offers = _bids(conn, install)
    assert Counter(b["lot"] for b in offers) == {"Original tender": 5, "Post-tender addendum": 2}
    assert [b["bid_price"] for b in offers[-3:]] == ["744,000.00", "$650,190.00", "610,200.00"]
    contract, = _awards(conn, install)
    assert (contract["lot"], contract["award_amount"], contract["award_date"]) == (
        "Post-tender addendum", "610,200.00", "2002-10-25",
    )


def test_2002_information_systems_shortlist_has_a_later_unpriced_confirmation(conn, books):
    review.import_year(conn, books, year=2002)
    strategy = f"{EXECUTIVE}#page=630"
    proposals = _bids(conn, strategy)
    assert len(proposals) == 11 and all(b["report_url"] == EXECUTIVE for b in proposals)
    assert {b["bidder_name_raw"] for b in proposals if b["result_stage"] == "Shortlisted proposals"} == {
        "DeVries Technical Services Inc.", "Telus Business Solutions", "Deloitte & Touche",
        "Quality performance Associates",
    }
    assert [b["bid_price"] for b in proposals if b["bid_price_numeric"] is None] == [
        "100,000+/-", "110,000+/-", "73,000 + expenses",
    ]
    confirmation, = _awards(conn, strategy)
    assert confirmation["supplier_name_raw"] == "The Consulting Practice Inc./DeVries Technical Services Inc."
    assert (confirmation["award_date"], confirmation["award_amount"], confirmation["report_url"]) == (
        None, None, review._url(213182),
    )


def test_2002_east_point_and_fish_studies_preserve_the_options_and_non_low_selection(conn, books):
    review.import_year(conn, books, year=2002)
    east_point = f"{EXECUTIVE}#page=20"
    offers = _bids(conn, east_point)
    assert len(offers) == 7 and len({b["bidder_name_raw"] for b in offers}) == 6
    assert [(b["lot"], b["bid_price"]) for b in offers if b["bidder_name_raw"] == "Terraprobe Limited"] == [
        ("Base scope", "$14,719"), ("Additional off-site soil and water sampling", "$3,782"),
    ]
    ceiling, = _awards(conn, east_point)
    assert (ceiling["award_date"], ceiling["award_amount"]) == ("2002-02-22", "$18,501")
    fish = f"{EXECUTIVE}#page=817"
    assert [b["bid_price"] for b in _bids(conn, fish)] == ["$9,975.00", "$8,000.00"]
    award, = _awards(conn, fish)
    assert (award["supplier_name_raw"], award["award_date"], award["award_amount"]) == (
        "Gartner Lee Limited", "2003-01-17", "$9,975.00",
    )


def test_2002_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-2002"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 31, "agency_bid": 193, "agency_award": 39}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 193 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 174
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 138
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 5


@pytest.mark.parametrize("doc", ["213040", "213034", "213027", "213182", "213175"])
def test_2002_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_2002.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=2002)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

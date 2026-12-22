"""The 2003 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(213175)
EXECUTIVE = review._url(213179)
OPENING = review._url(213186)
NEXT_AUTHORITY = review._url(214557)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_2003.toml"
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


def test_2003_van_retender_keeps_one_then_five_quotes(conn, books):
    review.import_year(conn, books, year=2003)
    original, = _bids(conn, "FM2003-02")
    assert (original["bidder_name_raw"], original["bid_price"], original["report_url"]) == (
        "King City Motors", "$29,998.90", OPENING,
    )
    assert not _awards(conn, "FM2003-02")
    repeat = _bids(conn, "FM2003-03")
    assert len(repeat) == 5 and all(b["report_url"] == EXECUTIVE for b in repeat)
    assert repeat[0]["bid_price"] == original["bid_price"]
    award, = _awards(conn, "FM2003-03")
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Humberview GMC Truck Centre", "$29,808", "2003-06-06",
    )


def test_2003_dorm_one_omits_nonresponses_and_uses_approval_name(conn, books):
    review.import_year(conn, books, year=2003)
    dorm = f"{EXECUTIVE}#page=60"
    assert [(b["bidder_name_raw"], b["bid_price"]) for b in _bids(conn, dorm)] == [
        ("Web Construction", "$68,110.00"), ("Strokes General Contracting", "$61,902.00"),
    ]
    award, = _awards(conn, dorm)
    assert (award["supplier_name_raw"], award["award_date"]) == (
        "Strokes General Contracting & C.C.O. Contracting", "2003-03-07",
    )


def test_2003_fleet_uses_reviewed_prices_and_actual_meeting_date(conn, books):
    review.import_year(conn, books, year=2003)
    assert [len(_bids(conn, f"FM2003-0{i}")) for i in (1, 4, 6, 7, 8)] == [6, 7, 4, 5, 5]
    assert _bids(conn, "FM2003-01")[-1]["bid_price"] == "$30,108.56"
    assert _awards(conn, "FM2003-01")[0]["award_date"] == "2003-04-25"
    assert [b["bid_price"] for b in _bids(conn, "FM2003-03")[-2:]] == ["$31,206.90", "$29,883.90"]
    assert all(b["report_url"] == OPENING for b in _bids(conn, "FM2003-04"))
    assert not _awards(conn, "FM2003-04")
    reviewed = _bids(conn, "FM2003-08")
    assert [b["bid_price"] for b in reviewed[-2:]] == ["$55,209.45", "$57,257.35"]
    assert all(b["report_url"] == EXECUTIVE for b in reviewed)
    assert _awards(conn, "FM2003-08")[0]["award_amount"] == "$54,535.30"


def test_2003_roof_bonding_and_delivered_unit_prices(conn, books):
    review.import_year(conn, books, year=2003)
    lowest = _bids(conn, "ES03-03")[-1]
    assert (lowest["bid_price"], lowest["status"]) == ("$57,479.00", "non_compliant")
    assert _awards(conn, "ES03-03")[0]["supplier_name_raw"] == "Avenue Road Roofing"
    assert [len(_bids(conn, f"ES03-0{i}")) for i in range(6, 10)] == [3, 3, 3, 2]
    assert [b["bid_price"] for b in _bids(conn, "ES03-07")] == ["$38.62", "$42.55", "$53.86"]
    stone, = _awards(conn, "ES03-07")
    assert (stone["award_amount"], stone["award_date"], stone["report_url"]) == (
        "$386,200", "2003-07-25", AUTHORITY,
    )
    assert [a["award_amount"] for i in (6, 8, 9) for a in _awards(conn, f"ES03-0{i}")] == [
        "$56,520", "$77,240", "$32,560",
    ]


def test_2003_maple_contracts_keep_their_own_prices_and_names(conn, books):
    review.import_year(conn, books, year=2003)
    assert [len(_bids(conn, f"CA03-00{i}")) for i in range(1, 4)] == [3, 2, 2]
    packaged = _bids(conn, "CA03-001")
    assert packaged[0]["bidder_name_raw"] == "Voison's Maple Products Ltd."
    assert packaged[1]["bid_price"] == "$38,955.00"
    assert _awards(conn, "CA03-001")[0]["supplier_name_raw"] == "Volson's Maple Products Limited"
    assert [a["award_amount"] for i in range(1, 4) for a in _awards(conn, f"CA03-00{i}")] == [
        "$34,570.75", "$7,500.00", "$12,153.35",
    ]


def test_2003_equipment_rates_keep_each_size_and_one_later_extension(conn, books):
    review.import_year(conn, books, year=2003)
    rates = _bids(conn, "ES03-10")
    assert len(rates) == 30
    assert Counter(b["lot"] for b in rates) == {b["lot"]: 2 for b in rates}
    assert {b["report_url"] for b in rates} == {EXECUTIVE}
    assert [b["bid_price"] for b in rates if b["lot"] == "Dump truck – tandem axle"] == [
        "$57.00", "$44.95",
    ]
    assert [(a["award_date"], a["report_url"], a["award_amount"]) for a in _awards(conn, "ES03-10")] == [
        ("2003-07-25", AUTHORITY, None), ("2004-07-23", NEXT_AUTHORITY, None),
    ]


def test_2003_lab_combines_both_items_and_dredging_separates_the_change(conn, books):
    review.import_year(conn, books, year=2003)
    lab = _bids(conn, "ES03-12")
    assert [b["bid_price"] for b in lab] == ["$58,427.35", "$56,100.10", "$43,924.57"]
    assert lab[1]["bidder_name_raw"] == "PSC Analytical Services"
    assert _awards(conn, "ES03-12")[0]["award_amount"] == "$43,924.57"
    assert [b["bid_price"] for b in _bids(conn, "ES03-13")] == ["$96,560.00", "$111,050.00"]
    assert [(a["report_url"], a["award_amount"]) for a in _awards(conn, "ES03-13")] == [
        (EXECUTIVE, "$99,500"), (AUTHORITY, "$55,000"),
    ]
    assert [b["bid_price"] for b in _bids(conn, "ES03-14")] == ["$11,805", "$8,675", "$9,500"]
    assert _awards(conn, "ES03-14")[0]["supplier_name_raw"] == "Trow Consulting Engineers Limited"


def test_2003_green_power_only_uses_compared_first_year_costs(conn, books):
    review.import_year(conn, books, year=2003)
    ref = f"{EXECUTIVE}#page=561"
    assert [b["bid_price"] for b in _bids(conn, ref)] == ["$8,510", "$17,500", "$25,000"]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"]) == ("Ontario Power Generation", "$17,500")


def test_2003_design_records_the_rejected_and_revised_scopes(conn, books):
    review.import_year(conn, books, year=2003)
    erosion = f"{EXECUTIVE}#page=117"
    original, rejected, revised = _bids(conn, erosion)
    assert original["bidder_name_raw"] == revised["bidder_name_raw"] == "Aquafor Beech/Terraprobe"
    assert [original["bid_price"], rejected["bid_price"], revised["bid_price"]] == [
        "$74,030.00", "$24,810.00", "$52,860.00",
    ]
    assert rejected["status"] == "non_compliant"
    assert revised["result_stage"] == "Reduced scope comparison"
    assert _awards(conn, erosion)[0]["award_amount"] == revised["bid_price"]
    duct = _bids(conn, f"{EXECUTIVE}#page=177")
    assert [b["bid_price"] for b in duct] == ["$70,656", "$40,479"]
    assert all(b["status"] == "compliant" for b in duct)


def test_2003_hardware_shortlist_options_keep_printed_prices(conn, books):
    review.import_year(conn, books, year=2003)
    ref = f"{EXECUTIVE}#page=373"
    options = _bids(conn, ref)
    assert Counter(b["bidder_name_raw"] for b in options) == {
        "Metafore": 1, "Ainsworth": 2, "Getronmics": 3, "Hardsoft": 1, "Amsdell": 2,
    }
    assert [(b["lot"], b["bid_price"]) for b in options[-2:]] == [
        ("Option 1", "78,191.00"), ("Option 2", "85,736.00"),
    ]
    award, = _awards(conn, ref)
    assert (award["award_amount"], award["award_date"]) == ("$84,000", "2003-07-04")


def test_2003_mapping_stream_and_dam_proposals(conn, books):
    review.import_year(conn, books, year=2003)
    pages = (273, 275, 282, 460, 647, 649, 759, 784, 833)
    refs = [f"{EXECUTIVE}#page={p}" for p in pages]
    assert [len(_bids(conn, ref)) for ref in refs] == [3, 1, 3, 2, 3, 3, 4, 4, 3]
    assert [b["bid_price"] for b in _bids(conn, refs[2])] == ["$37,340.33", "$23,245.00", "$68,380.25"]
    assert _call(conn, refs[3])["closing_date"] == "2003-07-18"
    assert _bids(conn, refs[6])[0]["bid_price"] == "$29,750"
    assert _awards(conn, refs[6])[0]["award_amount"] == "$30,000"
    dams, = _awards(conn, refs[7])
    assert (dams["award_date"], dams["award_amount"], dams["report_url"]) == (
        "2004-01-09", "$152,840", AUTHORITY,
    )
    assert {b["report_url"] for b in _bids(conn, refs[7])} == {EXECUTIVE}
    assert _bids(conn, refs[8])[1]["bid_price"] == "$32,900.00"


def test_2003_kortright_uses_the_revised_phase_two_components(conn, books):
    review.import_year(conn, books, year=2003)
    ref = f"{AUTHORITY}#page=187"
    fees = _bids(conn, ref)
    assert [b["bid_price"] for b in fees] == ["279,250", "259,800", "259,000 - 334,000", "170,000"]
    assert fees[2]["bid_price_numeric"] is None
    assert [b["status"] for b in fees[-2:]] == ["non_compliant", "non_compliant"]
    assert [(a["lot"], a["award_amount"], a["award_date"], a["report_url"]) for a in _awards(conn, ref)] == [
        ("Phase 1 – pre-design", "$25,000", "2003-07-25", AUTHORITY),
        ("Phase 2 – detailed design", "$146,425", "2004-02-27", NEXT_AUTHORITY),
        ("Phase 2 – tendering and construction administration", "$380,675", "2004-02-27", NEXT_AUTHORITY),
    ]


def test_2003_lower_don_separates_team_interest_from_functional_design_proposals(conn, books):
    review.import_year(conn, books, year=2003)
    interest = f"{AUTHORITY}#page=231"
    assert _call(conn, interest)["posted_date"] == "2003-04-17"
    assert len(_bids(conn, interest)) == 5
    assert all(b["bid_price"] is None for b in _bids(conn, interest))
    assert not _awards(conn, interest)
    proposals = f"{AUTHORITY}#page=230"
    assert [b["bid_price"] for b in _bids(conn, proposals)] == ["598,000.00", "441,436.00", "390,520.00"]
    award, = _awards(conn, proposals)
    assert (award["supplier_name_raw"], award["award_date"], award["award_amount"]) == (
        "Dillon Consulting Limited", "2003-09-26", "$421,520.00",
    )


def test_2003_meter_quotes_distinguish_the_model_from_a_named_payee(conn, books):
    review.import_year(conn, books, year=2003)
    ref = f"{EXECUTIVE}#page=277"
    assert [(b["bidder_name_raw"], b["bid_price"], b["price_header"]) for b in _bids(conn, ref)] == [
        ("OTT", "$12,185.00", "Quote for OTT Nautalis"),
        ("Valeport", "$7,200.00", "Quote for Valeport 201"),
        ("Marsh McBirney", "$8,365.00", "Quote for Marsh McBirney 2000"),
    ]
    assert not _awards(conn, ref)


def test_2003_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-2003"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 37, "agency_bid": 152, "agency_award": 37}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 152 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 146
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 119
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 4


@pytest.mark.parametrize("doc", ["213186", "213175", "213179", "214557"])
def test_2003_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_2003.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=2003)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

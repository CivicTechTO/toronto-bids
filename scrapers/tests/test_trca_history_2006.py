"""The 2006 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(243104)
EXECUTIVE = review._url(243131)
OPENING = review._url(244356)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_2006.toml"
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


def test_2006_centre_separates_shortlist_from_late_and_incomplete_bids(conn, books):
    review.import_year(conn, books, year=2006)
    ref = f"{EXECUTIVE}#page=35"
    assert (_call(conn, ref)["posted_date"], _call(conn, ref)["closing_date"]) == (
        "2005-12-07", "2006-01-19",
    )
    shortlist = _bids(conn, ref)
    assert len(shortlist) == 10
    assert all(b["result_stage"] == "Prequalification passed" for b in shortlist)
    assert not _awards(conn, ref)
    assert _call(conn, "RSD06-01")["closing_date"] == "2006-03-03"
    bids = _bids(conn, "RSD06-01")
    assert len(bids) == 8
    assert {b["bidder_name_raw"]: b["bid_price"] for b in bids if b["status"] == "disqualified"} == {
        "Derbtile Construction Inc.": "$2,750,000.00",
        "Kemp Construction Ltd.": None,
    }
    assert not any("Maple Reinders" in b["bidder_name_raw"] for b in bids)
    award, = _awards(conn, "RSD06-01")
    assert (award["award_date"], award["award_amount"]) == ("2006-03-24", "$2,620,000")


def test_2006_uses_jameson_review_and_highland_creek_approval(conn, books):
    review.import_year(conn, books, year=2006)
    call = _call(conn, "RSD06-02")
    assert (call["posted_date"], call["closing_date"]) == ("2006-02-27", "2006-03-17")
    bids = _bids(conn, "RSD06-02")
    assert len(bids) == 4 and bids[0]["bid_price"] == "$704,570.17"
    assert all(b["report_url"] == AUTHORITY for b in bids)
    bidders = _bids(conn, "RSD06-10")
    assert len(bidders) == 10 and bidders[3]["bid_price"] == "$653,801.39"
    assert all(b["report_url"] == EXECUTIVE and b["hst_basis"] is None for b in bidders)
    award, = _awards(conn, "RSD06-10")
    assert (award["award_date"], award["award_amount"], award["report_url"]) == (
        "2006-04-28", "$619,695.00", AUTHORITY,
    )


def test_2006_trailer_and_triaxle_quotes_are_independent(conn, books):
    review.import_year(conn, books, year=2006)
    for ref, size in [("RSD06-04", 4), ("RSD06-05", 4), ("RSD06-12", 3)]:
        bids = _bids(conn, ref)
        assert Counter(b["lot"] for b in bids) == {"Trailers": size, "Triaxle": size}
        assert all(b["report_url"] == OPENING for b in bids)
        assert not _awards(conn, ref)
    prices = _bids(conn, "RSD06-11")
    assert len(prices) == 6
    assert [(b["lot"], b["bid_price"]) for b in prices[:2]] == [
        ("By Trailer", "$20.63"), ("By Triaxle", "$24.25"),
    ]
    assert all("per tonne" in b["price_header"] and b["report_url"] == EXECUTIVE for b in prices)
    award, = _awards(conn, "RSD06-11")
    assert (award["award_amount"], award["award_date"]) == ("$169,750", "2006-07-07")
    assert _call(conn, "RSD06-07") is None  # Tipping fees payable to TRCA.


def test_2006_paving_rejections_and_flume_contingencies(conn, books):
    review.import_year(conn, books, year=2006)
    bids = _bids(conn, "RSD06-16")
    assert len(bids) == 13
    assert {b["bidder_name_raw"]: b["bid_price"] for b in bids if b["status"] == "disqualified"} == {
        "C. Valley Paving": "$173,880.00",
        "Gazzola Paving": None,
    }
    assert [b["bid_price"] for b in _bids(conn, "RSD06-15")] == ["$188,300", "$171,000"]
    award, = _awards(conn, "RSD06-15")
    assert (award["award_date"], award["award_amount"]) == ("2006-08-11", "$171,000")


def test_2006_retenders_keep_both_rounds_and_skip_no_bid_cells(conn, books):
    review.import_year(conn, books, year=2006)
    fence = _bids(conn, "RSD06-13")
    assert [b["lot"] for b in fence] == ["Meeting 14/06", "Meeting 15/06", "Meeting 15/06"]
    assert [(b["result_stage"], b["bid_price"]) for b in fence] == [
        ("Tender opening", "$203,400"),
        ("Re-tender opening", "$94,600.00"),
        ("Re-tender opening", "$160,200.00"),
    ]
    award, = _awards(conn, "RSD06-13")
    assert fence[1]["bidder_name_raw"] == "Atlas Fence Toronto Ltd."
    assert award["supplier_name_raw"] == "Atlas Fence West Inc."
    assert award["award_date"] is None
    for ref, amount in [("RSD06-29", "$38.08"), ("RSD06-30", "$28.24"), ("RSD06-31", "$21.45")]:
        bid, = _bids(conn, ref)
        assert (bid["report_url"], bid["bid_price"]) == (OPENING, amount)
    assert not _awards(conn, "RSD06-30")
    assert _awards(conn, "RSD06-31")[0]["award_amount"] == "$10,081.50"


def test_2006_dredging_options_and_mimico_stone_comparisons(conn, books):
    review.import_year(conn, books, year=2006)
    options = _bids(conn, "RSD06-25")
    assert Counter(b["lot"] for b in options) == {"Option A": 2, "Option B": 2}
    assert {b["bid_price"] for b in options} == {"$390,663", "$415,149", "$262,811.10", "$300,218.50"}
    award, = _awards(conn, "RSD06-25")
    assert (award["award_amount"], award["award_date"]) == ("$188,275", "2006-10-13")
    armour = _bids(conn, "RSD06-27")
    assert len(armour) == 6
    assert all(b["report_url"] == OPENING and "per tonne" in b["price_header"] for b in armour)
    assert armour[3]["bid_price"] == "$102.92" and armour[3]["status"] == "not_stated"
    riprap = _bids(conn, "RSD06-28")
    assert len(riprap) == 6 and riprap[4]["bid_price"] == "$102,120"
    assert _awards(conn, "RSD06-27")[0]["award_date"] == "2006-09-29"
    assert _awards(conn, "RSD06-28")[0]["award_date"] == "2006-09-08"


def test_2006_materials_follow_project_size_and_supplier(conn, books):
    review.import_year(conn, books, year=2006)
    for ref, tonnes, rate, total in [
        ("RSD06-37", 5000, 15.66, 78300),
        ("RSD06-38", 2000, 14.04, 28080),
        ("RSD06-46", 1100, 32.98, 36278),
    ]:
        award, = _awards(conn, ref)
        assert award["report_url"] == AUTHORITY and award["award_date"] is None
        chosen, = [b for b in _bids(conn, ref) if b["bidder_name_raw"] == award["supplier_name_raw"]]
        assert chosen["bid_price_numeric"] == rate and chosen["report_url"] == OPENING
        assert award["award_amount_numeric"] == total == pytest.approx(rate * tonnes)
    assert [len(_bids(conn, f"RSD06-{i}")) for i in range(39, 43)] == [4, 4, 5, 4]
    assert all(b["status"] == "not_stated" for b in _bids(conn, "RSD06-41"))
    award, = _awards(conn, "RSD06-40")
    assert (award["award_amount"], award["award_date"]) == ("$137,280", "2006-10-13")
    assert _awards(conn, "RSD06-09")[0]["award_amount"] == "$139,500"


def test_2006_east_don_duplicate_register_entry_is_one_award(conn, books):
    review.import_year(conn, books, year=2006)
    assert [b["bid_price"] for b in _bids(conn, "RSD06-48")] == ["$39.45", "$45.24"]
    award, = _awards(conn, "RSD06-48")
    assert (award["supplier_name_raw"], award["award_amount"]) == ("Glenn Windrem Trucking", "$47,340.00")
    earlier, = _awards(conn, "RSD06-32")
    assert (earlier["supplier_name_raw"], earlier["award_amount"]) == (
        "James Dick Construction Ltd.", "$24,000.00",
    )


def test_2006_fleet_keeps_the_printed_references_and_amounts(conn, books):
    review.import_year(conn, books, year=2006)
    for ref, price in [
        ("FM06-05", "$57,638.00"),
        ("FM2006-09", "$30,508.00"),
        ("FM2006-10", "$57,420.00"),
        ("FM06-08", "$67,158.00"),
        ("FM06-11", "$25,033.00"),
        ("FM06-14", "$26,091.00"),
    ]:
        award, = _awards(conn, ref)
        assert (award["report_url"], award["award_date"], award["award_amount"]) == (AUTHORITY, None, price)
    assert _bids(conn, "FM06-11")[4]["bid_price"] == "$25,032"
    assert _bids(conn, "FM06-14")[4]["bid_price"] == "$25,717"
    assert _awards(conn, "FM06-14")[0]["supplier_name_raw"] == "Humberview Motors Inc."
    loader = _bids(conn, "FM2007-02")
    assert len(loader) == 4 and loader[3]["bid_price"] == "$39,735.00"
    assert all(b["report_url"] == OPENING for b in loader)
    award, = _awards(conn, "FM2007-02")
    assert (award["supplier_name_raw"], award["award_amount"], award["report_url"]) == (
        "Tractor Turf and Trail Co. Ltd.", "39,735.00", review._url(276594),
    )
    assert award["award_date"] is None


def test_2006_openings_before_the_annual_meeting_use_reviewed_prices(conn, books):
    review.import_year(conn, books, year=2006)
    power = _bids(conn, f"{EXECUTIVE}#page=99")
    assert [(b["bid_price"], b["status"]) for b in power] == [
        (None, "disqualified"), ("$179,900.00", "compliant"), ("$193,300.00", "not_stated"),
    ]
    assert _call(conn, "CA05-08")["posted_date"] == "2006-01-12"
    assert [b["bid_price"] for b in _bids(conn, "CA05-08")] == ["$124,583.40", "$130,140.00"]
    award, = _awards(conn, "CA05-08")
    assert (award["award_amount"], award["award_date"]) == ("$124,583.40", "2006-03-03")


def test_2006_humber_discards_declines_and_air_monitoring_uses_four_months(conn, books):
    review.import_year(conn, books, year=2006)
    humber = f"{AUTHORITY}#page=117"
    bids = _bids(conn, humber)
    assert [b["bidder_name_raw"] for b in bids] == ["Ipsos Reid Group", "Pollara Strategic Market Research"]
    award, = _awards(conn, humber)
    assert (award["report_url"], award["award_date"]) == (AUTHORITY, "2006-06-23")
    ref = f"{EXECUTIVE}#page=690"
    quotes = _bids(conn, ref)
    assert [b["bid_price"] for b in quotes] == ["$163,100.00", "$461,500.00", "$75,081.60"]
    assert all("four months" in b["price_header"] for b in quotes)
    monitoring, = _awards(conn, ref)
    assert monitoring["award_amount"] == "$100,856.00"


def test_2006_cao_approvals_predate_board_receipt_and_preserve_ambiguity(conn, books):
    review.import_year(conn, books, year=2006)
    for page, date, amount in [(693, "2006-08-25", "$13,500"), (813, "2006-09-27", "$16,500.00")]:
        ref = f"{EXECUTIVE}#page={page}"
        assert len(_bids(conn, ref)) == 3
        award, = _awards(conn, ref)
        assert (award["award_date"], award["award_amount"]) == (date, amount)
    doors = _bids(conn, f"{EXECUTIVE}#page=813")
    assert doors[-1]["bid_price"] == "$14,292,50" and doors[-1]["bid_price_numeric"] is None


def test_2006_furniture_and_archetype_use_approved_base_prices(conn, books):
    review.import_year(conn, books, year=2006)
    furniture = f"{EXECUTIVE}#page=800"
    bids = _bids(conn, furniture)
    assert [b["bid_price"] for b in bids] == ["$119,177.98", "$137,770.20"]
    assert all("PST included" in b["price_header"] and b["hst_basis"] is None for b in bids)
    purchase, = _awards(conn, furniture)
    assert (purchase["supplier_name_raw"], purchase["award_amount"]) == (
        "Teknion/SCI Interiors Limited", "$119,177.98",
    )
    design, = _bids(conn, "RSD06-49")
    assert design["result_stage"] == "Proposal submissions" and design["bid_price"] is None
    architect, = _awards(conn, "RSD06-49")
    assert (architect["award_amount"], architect["award_date"]) == ("$125,000", "2006-11-03")


def test_2006_full_arena_proposals_and_split_2007_contracts(conn, books):
    review.import_year(conn, books, year=2006)
    ref = f"{EXECUTIVE}#page=1038"
    assert _call(conn, ref)["closing_date"] == "2007-01-10"
    bids = _bids(conn, ref)
    assert [b["bid_price"] for b in bids] == ["$100,013", "$155,608", "$218,996", "$272,918"]
    assert all("26 arenas" in b["price_header"] and b["lot"] is None for b in bids)
    contracts = _awards(conn, ref)
    assert [(a["lot"], a["supplier_name_raw"], a["award_amount"]) for a in contracts] == [
        ("11 arenas", "Finn Projects", "$59,500.00"),
        ("15 arenas", "Toronto Hydro Energy Services", "$59,042.00"),
    ]
    assert all(a["award_date"] == "2007-01-19" for a in contracts)


def test_2006_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-2006"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 43, "agency_bid": 182, "agency_award": 39}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 182 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 167
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 165
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 4


@pytest.mark.parametrize("doc", ["244356", "243104", "243131", "276594"])
def test_2006_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_2006.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=2006)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

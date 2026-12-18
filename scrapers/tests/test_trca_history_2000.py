"""The 2000 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(201770)
EXECUTIVE = review._url(201772)
OPENING = review._url(201791)
NEXT_AUTHORITY = review._url(211727)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_2000.toml"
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


def test_2000_stone_rates_and_bridge_components_are_not_repeated_totals(conn, books):
    review.import_year(conn, books, year=2000)
    stone = _bids(conn, "ES00-01")
    assert [b["bid_price"] for b in stone] == ["16.61", "15.46", "14.74", "18.17", "16.85"]
    assert all(b["report_url"] == OPENING for b in stone)
    rock, = _awards(conn, "ES00-01")
    assert (rock["supplier_name_raw"], rock["award_amount"], rock["award_date"], rock["report_url"]) == (
        "J. C. Rock", "$14.74", "2000-02-11", EXECUTIVE,
    )
    bridge = _bids(conn, "ES00-03")
    assert Counter(b["lot"] for b in bridge) == {
        "Lower Terrace": 8, "Governor’s Bridge Terrace": 8, "Weston Sign": 8,
    }
    rejected = [b for b in bridge if b["status"] == "disqualified"]
    assert {b["bidder_name_raw"] for b in rejected} == {"Andrew Paving & Eng."}
    assert [b["bid_price"] for b in rejected] == ["37,541.00", "66,670.00", "2,400.00"]
    combined, = _awards(conn, "ES00-03")
    assert (combined["supplier_name_raw"], combined["award_amount"], combined["award_date"]) == (
        "Mopal Construction Limited", "$107,300", "2000-04-28",
    )
    assert combined["report_url"] == AUTHORITY


def test_2000_laboratory_opening_and_april_truck_decisions_keep_reported_units(conn, books):
    review.import_year(conn, books, year=2000)
    lab = _bids(conn, "ES00-05")
    assert Counter(b["lot"] for b in lab) == {"Item A": 4, "Item B": 4}
    assert [b["bid_price"] for b in lab if b["bidder_name_raw"].startswith("Agra")] == [
        "$27,873.50", "$20,891.75",
    ]
    assert not _awards(conn, "ES00-05")
    for ref, amount, accepted in [("ES00-06", "64389.40", "$64,389.40"), ("ES00-07", "23800.10", "$23,800.10")]:
        offers = _bids(conn, ref)
        assert len(offers) == 7
        assert [b["bid_price"] for b in offers if b["status"] == "compliant"] == [amount]
        approval, = _awards(conn, ref)
        assert (approval["award_amount"], approval["award_date"]) == (accepted, "2000-04-07")


def test_2000_may_authority_approvals_preserve_the_two_pre_tax_comparisons(conn, books):
    review.import_year(conn, books, year=2000)
    dredging = _bids(conn, "ES00-04")
    assert len(dredging) == 6 and dredging[-1]["bid_price"] == "$1,154,077.00"
    restoration = _bids(conn, "ES00-10")
    assert len(restoration) == 5 and restoration[2]["bid_price"] == "$264,269.00"
    assert all(b["report_url"] == EXECUTIVE for b in restoration)
    for ref, price in (("ES00-04", "$459,060"), ("ES00-10", "$236,700")):
        award, = _awards(conn, ref)
        assert (award["report_url"], award["award_date"], award["award_amount"]) == (
            AUTHORITY, "2000-05-26", price,
        )


def test_2000_four_tractor_tenders_only_three_approvals(conn, books):
    review.import_year(conn, books, year=2000)
    for tender in ("ES00-11", "ES00-12", "ES00-13", "ES00-15"):
        assert len(_bids(conn, tender)) == 5
    assert not _awards(conn, "ES00-12")
    for tender, price in [("ES00-11", "$42,965.15"), ("ES00-13", "$43,698.85")]:
        award, = _awards(conn, tender)
        assert (award["award_date"], award["award_amount"]) == ("2000-06-02", price)
    loader = _bids(conn, "ES00-15")
    assert loader[2]["bid_price"] == "$48,826.80"
    assert loader[2]["status"] == "not_stated"
    assert _awards(conn, "ES00-15")[0]["award_amount"] == "$50,084.80"
    assert len(_bids(conn, "ES00-8")) == 3
    assert _awards(conn, "ES00-8")[0]["award_date"] == "2000-10-13"


def test_2000_rental_comparison_and_two_renewals_cite_each_seasons_authority(conn, books):
    review.import_year(conn, books, year=2000)
    rates = _bids(conn, "ES00-14")
    assert Counter(b["bidder_name_raw"] for b in rates) == {"Ambler and Co.": 6, "Sartor and Susin Ltd.": 15}
    assert [b["bid_price"] for b in rates if "Triaxle" in b["lot"]] == ["65.00", "60.00"]
    assert all(b["report_url"] == EXECUTIVE for b in rates)
    approvals = _awards(conn, "ES00-14")
    assert [(a["lot"], a["award_date"], a["report_url"], a["award_amount"]) for a in approvals] == [
        ("2000/2001", "2000-07-28", AUTHORITY, None),
        ("2001/2002", "2001-07-27", NEXT_AUTHORITY, None),
        ("2002/2003", "2002-07-26", review._url(213034), None),
    ]


def test_2000_mcfalls_four_stone_tenders_have_one_estimated_award(conn, books):
    review.import_year(conn, books, year=2000)
    assert [len(_bids(conn, f"ES00-{n}")) for n in range(16, 20)] == [3, 4, 2, 3]
    assert _bids(conn, "ES00-16")[1]["bid_price"] == "$21.60 F.O.B."
    assert [b["bid_price"] for b in _bids(conn, "ES00-18")] == ["$55.00", "$35.00"]
    approval, = _awards(conn, "ES00-18")
    assert (approval["supplier_name_raw"], approval["award_amount"], approval["award_date"]) == (
        "J. C. Rock Ltd.", "$28,000", "2000-09-15",
    )
    for n in (16, 17, 19):
        assert not _awards(conn, f"ES00-{n}")


def test_2000_no_awards_inferred_from_bridge_or_withdrawn_recommendations(conn, books):
    review.import_year(conn, books, year=2000)
    bridge = OPENING + "#page=21"
    assert [b["bidder_name_raw"] for b in _bids(conn, bridge)] == ["Eagle Bridge Inc.", "Algonquin Bridge"]
    assert [b["bid_price"] for b in _bids(conn, "ES00-20")] == ["$138,000", "$127,330"]
    assert [b["bid_price"] for b in _bids(conn, "ES00-21")] == ["503,328.00", "565,201.39"]
    for ref in (bridge, "ES00-20", "ES00-21"):
        assert not _awards(conn, ref)
        assert _call(conn, ref)["closing_date"] is None


def test_2000_weir_deadline_precedes_opening_and_maple_tenders_follow_review(conn, books):
    review.import_year(conn, books, year=2000)
    assert _call(conn, "ES00-23")["closing_date"] == "2000-10-12"
    assert [b["bid_price"] for b in _bids(conn, "ES00-23")] == ["$79,250", "$80,836", "$91,338", "$118,432"]
    assert _awards(conn, "ES00-23")[0]["award_date"] == "2000-11-03"
    for ref, first, second, minimum in [
        ("CA00-001", "$62,299.00", "$73,385.60", "$63,000"),
        ("CA00-002", "$7,200.00", "$8,424.00", "$7,200"),
    ]:
        a, b = _bids(conn, ref)
        assert (a["bidder_name_raw"], a["bid_price"], a["report_url"]) == (
            "ROBINSON'S MAPLE PRODUCTS", first, EXECUTIVE,
        )
        assert (b["bidder_name_raw"], b["bid_price"]) == ("SMOKEY KETTLE MAPLE COMPANY LTD.", second)
        decision, = _awards(conn, ref)
        assert (decision["award_amount"], decision["award_date"]) == (minimum, "2000-10-13")
    assert [b["lot"] for b in _bids(conn, "CA00-003")] == ["All products", "No popcorn, granulated sugar"]
    assert not _awards(conn, "CA00-003")


def test_2000_january_2001_supplies_reviews_resolve_the_shifted_opening_column(conn, books):
    review.import_year(conn, books, year=2000)
    papers = _bids(conn, "F&BD00-01")
    assert {b["bidder_name_raw"]: b["bid_price"] for b in papers} == {
        "Buntin Reid": None, "Coast Papers": None, "Graphic Resources": "$6.10", "Unisource Ltd.": None,
    }
    supplies = _bids(conn, "F&BD00-02")
    assert [b["bid_price"] for b in supplies] == ["27.66", "33.40", "40.98", "38.77"]
    assert all(b["report_url"] == EXECUTIVE for b in papers + supplies)
    for number, name in (("01", "Graphic Resources"), ("02", "Basics Office Products")):
        award, = _awards(conn, f"F&BD00-{number}")
        assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
            name, None, "2001-01-12",
        )


def test_2000_don_interviews_shrink_and_security_goes_to_the_authority(conn, books):
    review.import_year(conn, books, year=2000)
    survey = EXECUTIVE + "#page=170"
    quotes = _bids(conn, survey)
    assert [(b["lot"], b["bid_price"]) for b in quotes] == [
        ("600 interviews", "$30,000"), ("600 interviews", "$24,200"), ("600 interviews", "$26,500"),
        ("500 interviews", "$24,000"),
    ]
    assert _awards(conn, survey)[0]["award_amount"] == "$24,000"
    security = AUTHORITY + "#page=188"
    reviewed = _bids(conn, security)
    assert len(reviewed) == 4 and reviewed[-1]["status"] == "disqualified"
    assert reviewed[2]["bid_price"] == "$100,368.00"
    assert all(b["report_url"] == EXECUTIVE for b in reviewed)
    approved, = _awards(conn, security)
    assert (approved["supplier_name_raw"], approved["award_date"], approved["report_url"]) == (
        "Reilly’s Security Services", "2000-04-28", AUTHORITY,
    )


def test_2000_black_creek_room_rouge_park_and_audiovisual_comparisons(conn, books):
    review.import_year(conn, books, year=2000)
    for page, size, price in [(177, 3, "$6,400.00"), (279, 3, "$28,523"), (675, 5, "$9,962.45")]:
        ref = EXECUTIVE + f"#page={page}"
        assert len(_bids(conn, ref)) == size
        assert _awards(conn, ref)[0]["award_amount"] == price
    assert _bids(conn, EXECUTIVE + "#page=279")[0]["bidder_name_raw"] == "Contructive Advise"
    telav = _bids(conn, EXECUTIVE + "#page=675")[-1]
    assert telav["bid_price"] == "$9,962,45" and telav["bid_price_numeric"] is None


def test_2000_software_review_only_identifies_three_proposals_by_name(conn, books):
    review.import_year(conn, books, year=2000)
    software = EXECUTIVE + "#page=857"
    assert [(b["bidder_name_raw"], b["bid_price"], b["status"]) for b in _bids(conn, software)] == [
        ("Microtec Computer Systems Inc.", None, "disqualified"),
        ("StarGarden Software Inc.", "approximately $73,750", "compliant"),
        ("Best Software", "$62,650", "non_compliant"),
    ]
    selected, = _awards(conn, software)
    assert (selected["award_date"], selected["award_amount"]) == ("2001-01-12", "$73,750")


def test_2000_lambton_replacement_three_phases_and_additional_costs(conn, books):
    review.import_year(conn, books, year=2000)
    ref = EXECUTIVE + "#page=330"
    prices = _bids(conn, ref)
    assert len(prices) == 9
    assert [b["bid_price"] for b in prices if b["bidder_name_raw"] == "Dillon Consulting"] == [
        "$16,610", "$20,485", "$18,590",
    ]
    assert all(b["report_url"] == EXECUTIVE for b in prices)
    resolutions = _awards(conn, ref)
    assert {a["supplier_name_raw"] for a in resolutions} == {"Dillon Consulting Ltd."}
    assert {a["lot"]: (a["award_amount"], a["award_date"], a["report_url"]) for a in resolutions} == {
        "Phase One": ("$16,610", "2000-06-02", EXECUTIVE),
        "Phase Two": ("$20,485", "2001-02-02", EXECUTIVE),
        "Phase Two – additional costs": ("$6,331.32", "2002-07-26", review._url(213027)),
        "Phase Three": ("$18,590", "2002-07-26", review._url(213027)),
    }


def test_2000_floodline_mapping_staff_award_and_survey_equipment(conn, books):
    review.import_year(conn, books, year=2000)
    mapping = EXECUTIVE + "#page=598"
    assert [b["bid_price"] for b in _bids(conn, mapping)] == ["$24,995", "$26,242", "$24,972"]
    assert _awards(conn, mapping)[0]["supplier_name_raw"] == "Clarifica Inc."
    workshop = EXECUTIVE + "#page=599"
    staff, = _awards(conn, workshop)
    assert staff["award_date"] is None and staff["award_amount"] == "$26,620"
    marine = EXECUTIVE + "#page=740"
    assert [b["bid_price"] for b in _bids(conn, marine)] == ["$34,469.25", "$35,089.00"]
    assert _awards(conn, marine)[0]["award_amount"] == "$35,000"


def test_2000_writing_call_has_a_deadline_and_two_actual_letters(conn, books):
    review.import_year(conn, books, year=2000)
    ref = EXECUTIVE + "#page=847"
    call = _call(conn, ref)
    assert (call["posted_date"], call["closing_date"]) == ("2000-11-06", "2000-11-22")
    assert [(b["bidder_name_raw"], b["bid_price"], b["result_stage"]) for b in _bids(conn, ref)] == [
        ("The Coaston Group", "$25,000", "Expressions of interest"),
        ("Nashwaak Consulting", "$35,000", "Expressions of interest"),
    ]
    assert _awards(conn, ref)[0]["award_date"] == "2001-01-12"


def test_2000_final_meeting_keeps_marine_and_creek_assignments_distinct(conn, books):
    review.import_year(conn, books, year=2000)
    archaeology = EXECUTIVE + "#page=890"
    assert not _bids(conn, archaeology)
    assert {(a["award_amount"], a["award_date"], a["report_url"]) for a in _awards(conn, archaeology)} == {
        ("$15,000", "2001-02-02", EXECUTIVE), ("$28,000", "2003-01-17", review._url(213027)),
    }
    coastal = EXECUTIVE + "#page=893"
    assert [b["bid_price"] for b in _bids(conn, coastal)] == ["$66,000", "$70,029"]
    analysis, = _awards(conn, coastal)
    assert analysis["supplier_name_raw"] == "Shoreplan Engineering Limited"
    creek = EXECUTIVE + "#page=894"
    assert [b["bid_price"] for b in _bids(conn, creek)] == ["$22,000", "$23,288", "$22,550"]
    assert _awards(conn, creek)[0]["award_date"] == "2001-02-02"


def test_2000_rouge_model_update_compared_three_offers_including_two_over_limit(conn, books):
    review.import_year(conn, books, year=2000)
    ref = EXECUTIVE + "#page=333"
    assert [b["bid_price"] for b in _bids(conn, ref)] == ["$48,740", "$29,900", "$35,840"]
    selected, = _awards(conn, ref)
    assert (selected["supplier_name_raw"], selected["award_amount"], selected["award_date"]) == (
        "Marshall Macklin Monaghan", "$29,900", "2000-06-02",
    )


def test_2000_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-2000"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 41, "agency_bid": 188, "agency_award": 38}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 188 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 181
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 141
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 6


@pytest.mark.parametrize("doc", ["201791", "201770", "201772", "213034", "213027", "211727"])
def test_2000_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_2000.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=2000)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

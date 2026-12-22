"""The 1994 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(212452)
EXECUTIVE = review._url(212461)
OPENING = review._url(212479)
NEXT_AUTHORITY = review._url(212003)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_1994.toml"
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


def test_1994_tractor_awards_resolve_inconsistent_opening_labels(conn, books):
    review.import_year(conn, books, year=1994)
    mowers = _bids(conn, "FOD94-05")
    loader = _bids(conn, "FOD94-06")
    assert [b["bid_price"] for b in mowers] == [
        "$37,395.70", "$37,260.00", "$46,274.85", "$42,423.50", "$40,250.00",
    ]
    assert [b["bid_price"] for b in loader] == [
        "$27,710.40", "$29,095.00", "$34,397.65", "$33,190.15", "$27,115.85",
    ]
    assert all(b["report_url"] == OPENING and b["result_stage"] == "Tender opening" for b in mowers + loader)
    assert mowers[1]["status"] == loader[0]["status"] == "compliant"
    assert loader[-1]["status"] == "non_compliant"
    for ref, firm, total in (
        ("FOD94-05", "Nobleton Farm Service", "$37,260.00"),
        ("FOD94-06", "Hutchinson Farm Supply", "$27,710.40"),
    ):
        assert _call(conn, ref)["closing_date"] is None
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
            firm, total, "1994-04-22",
        )
        assert award["report_url"] == AUTHORITY


def test_1994_promenade_prices_exclude_bid_security(conn, books):
    review.import_year(conn, books, year=1994)
    ref = "ED94-01"
    rows = _bids(conn, ref)
    assert [b["bid_price"] for b in rows] == [
        "$146,001.50", "137,662.99", "137,317.75", "168,091.00", "136,986.75", "135,683.44",
        "167,396.34", "126,907.35", "139,902.00", "185,435.45", "211,785.95", "102,601.23", "182,442.27",
    ]
    assert rows[11]["bidder_name_raw"] == "Simonis Landscape Inc."
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Simonis Landscaping Inc.", "$102,601.23", "1994-04-22",
    )


def test_1994_equipment_rates_and_opening_only_tenth_firm(conn, books):
    review.import_year(conn, books, year=1994)
    ref = "ED94-02"
    rows = _bids(conn, ref)
    only, = [b for b in rows if b["report_url"] == OPENING]
    assert (only["bidder_name_raw"], only["bid_price"]) == ("Don Cordingly Gradall", None)
    prices = [b for b in rows if b["report_url"] == review._url(212478)]
    assert len(prices) == 67 and len({b["bidder_name_raw"] for b in prices}) == 9
    assert len({b["lot"] for b in prices}) == 12
    assert [b["bid_price"] for b in prices if b["bidder_name_raw"] == "Sartor & Susin"] == [
        "56.00", "63.50", "68.00", "56.00", "62.50", "68.75", "93.50", "61.75",
        "42.50", "69.75", "79.00", "39.50",
    ]
    assert [b["bid_price"] for b in prices if b["bidder_name_raw"] == "Leeder"] == ["59.50", "39.50"]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Sartor and Susin Limited", None, "1994-05-06",
    )


def test_1994_pool_liner_and_drain_keep_the_felt_addition_separate(conn, books):
    review.import_year(conn, books, year=1994)
    liner = _bids(conn, "FOD94-17")
    assert [b["bid_price"] for b in liner] == ["$142,593.55", "$256,192.50", "$467,835.60"]
    original, extra = _awards(conn, "FOD94-17")
    assert (original["supplier_name_raw"], original["award_amount"]) == (
        "Gall Construction Limited", "$142,593.55",
    )
    assert (extra["lot"], extra["award_amount"], extra["award_date"]) == (
        "Felt underliner ceiling", "$46,000", "1994-04-22",
    )
    drains = _bids(conn, "FOD94-18")
    assert [b["bid_price"] for b in drains] == ["$46,979.42", "$41,740.70"]
    assert drains[1]["status"] == "compliant"
    award, = _awards(conn, "FOD94-18")
    assert (award["supplier_name_raw"], award["award_amount"]) == ("Dorline Construction Limited", "$41,740.70")


def test_1994_quarry_prices_keep_the_two_nelson_sizes(conn, books):
    review.import_year(conn, books, year=1994)
    ref = "ED94-05"
    rows = _bids(conn, ref)
    assert len(rows) == 9 and len({b["bidder_name_raw"] for b in rows}) == 6
    assert [(b["lot"], b["bid_price"]) for b in rows if "Nelson" in b["bidder_name_raw"]] == [
        ("Rip rap, 600 mm", "$17.75"), ("Rip rap, 450 mm", "$16.75"),
    ]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "J. C. Wiles & Sons Ltd.", "$143,099", "1994-06-24",
    )


def test_1994_waste_services_keep_five_bids_and_eighteen_unpriced_sites(conn, books):
    review.import_year(conn, books, year=1994)
    ref = "FOD94-08"
    rows = _bids(conn, ref)
    assert len(rows) == 5 and all(b["bid_price"] is None for b in rows)
    assert rows[3]["lot"] == "Regular waste only"
    assert all(b["report_url"] == OPENING for b in rows)
    sites = _awards(conn, ref)
    assert len({a["lot"] for a in sites}) == 18
    assert Counter(a["supplier_name_raw"] for a in sites) == {
        "U-Pak Disposal Ltd.": 10, "Martin Disposal Ltd.": 3,
        "Browning Ferris Industries": 4, "Cardinal Waste Management": 1,
    }
    assert all(a["award_date"] == "1994-03-25" and a["award_amount"] is None for a in sites)
    assert {a["lot"]: a["supplier_name_raw"] for a in sites if "BCPV" in a["lot"]} == {
        "BCPV - Maintenance": "Martin Disposal Ltd.", "BCPV - Food Services": "Browning Ferris Industries",
    }


def test_1994_hardware_lots_use_the_three_identified_bidders_only(conn, books):
    review.import_year(conn, books, year=1994)
    ref = "MIS 01/94"
    rows = _bids(conn, ref)
    assert len(rows) == 3 and all(b["bid_price"] is None and b["status"] == "compliant" for b in rows)
    assert {b["lot"]: b["bidder_name_raw"] for b in rows} == {
        "Computer work stations": "Dynasty Computers and Supplies",
        "Network interface cards, concentrators and Netprint device": "Trump Systems",
        "Hewlett Packard 4si laser printer": "Hewitt Rand",
    }
    awards = _awards(conn, ref)
    assert {(a["lot"], a["supplier_name_raw"]) for a in awards} == {
        (b["lot"], b["bidder_name_raw"]) for b in rows
    }
    assert all(a["award_date"] == "1994-05-27" and a["award_amount"] is None for a in awards)


def test_1994_prior_staff_approval_has_no_date(conn, books):
    review.import_year(conn, books, year=1994)
    ref = "FOD94-15"
    bid, = _bids(conn, ref)
    assert (bid["bidder_name_raw"], bid["bid_price"], bid["status"]) == (
        "Hutchinson Farm Supply", "$23,629.05", "compliant",
    )
    award, = _awards(conn, ref)
    assert (award["award_amount"], award["award_date"], award["report_url"]) == (
        "$23,629.05", None, EXECUTIVE,
    )


def test_1994_channel_ceiling_excludes_deposits_and_somerville_adjustment(conn, books):
    review.import_year(conn, books, year=1994)
    ref = "ED94-04"
    assert [b["bid_price"] for b in _bids(conn, ref)] == ["$124,426.02", "$292,110.00"]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Canadian Dredge and Dock Inc.", "$102,000", "1994-07-22",
    )


def test_1994_laboratory_opening_and_approval(conn, books):
    review.import_year(conn, books, year=1994)
    ref = "RMS94-01"
    rows = _bids(conn, ref)
    assert [b["bid_price"] for b in rows] == [
        "$114,089.29", "86,650.74", "116,150.64", "66,089.62", "120,263.29", "70,154.55",
    ]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Ortech Laboratories", "$66,089.62", "1994-07-08",
    )


def test_1994_seawall_approval_adds_only_the_increment(conn, books):
    review.import_year(conn, books, year=1994)
    ref = "ED94-10"
    assert [b["bid_price"] for b in _bids(conn, ref)] == ["$84,138.38", "$87,879.10", "$143,876.03"]
    awards = _awards(conn, ref)
    assert [(a["award_amount"], a["award_date"]) for a in awards] == [
        ("$84,138.38", "1994-08-12"), ("$56,000", "1994-11-25"),
    ]
    assert all(a["supplier_name_raw"] == "812728 Ontario Inc." for a in awards)


def test_1994_smith_lighting_uses_opening_and_approved_amounts(conn, books):
    review.import_year(conn, books, year=1994)
    ref = "ED94-03"
    rows = _bids(conn, ref)
    assert len(rows) == 9 and all(b["report_url"] == OPENING for b in rows)
    assert (rows[2]["bid_price"], rows[5]["bid_price"]) == ("$161,766.88", "$174,459.00")
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Dilisado Enterprises", "$161,981.52", "1994-09-23",
    )


def test_1994_duplicated_report_eleven_counts_each_ward_and_west_don_offer_once(conn, books):
    review.import_year(conn, books, year=1994)
    assert [b["bid_price"] for b in _bids(conn, "ED94-12")] == [
        "$957,439.21", "$1,801,645.80", "$956,920.00",
    ]
    wall, = _awards(conn, "ED94-12")
    assert (wall["supplier_name_raw"], wall["award_amount"]) == ("S. McNally & Sons Limited", "$787,279")
    trail = _bids(conn, "PD94-01")
    assert [(b["lot"], b["bid_price"]) for b in trail] == [
        ("Bid", "$61,000.00"), ("Bid", "$60,975.00"),
        ("Extras 5a", "$650."), ("Extras 5a", "$1,200."),
        ("Extras 5b", "$550."), ("Extras 5b", "$3,975."),
    ]
    assert all(b["report_url"] == EXECUTIVE for b in trail)
    paving, = _awards(conn, "PD94-01")
    assert (paving["supplier_name_raw"], paving["award_amount"], paving["award_date"]) == (
        "Mancuso Paving Ltd.", "$61,000.00", "1994-09-09",
    )


def test_1994_indian_line_pool_and_rotary_park_paving(conn, books):
    review.import_year(conn, books, year=1994)
    pool = _bids(conn, "FOD94-21")
    assert [b["bid_price"] for b in pool] == ["$39,648.85", "$38,324.19"]
    assert pool[1]["status"] == "compliant"
    assert len(_bids(conn, "ED94-11")) == 9
    for ref, firm, total, date in (
        ("FOD94-21", "Solda Pools Ltd.", "$38,324.19", "1994-09-23"),
        ("ED94-11", "Peltar Paving Co. Ltd.", "$54,356", "1994-10-14"),
    ):
        award, = _awards(conn, ref)
        assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (firm, total, date)


def test_1994_ward_stone_rates_and_withdrawn_remediation_item(conn, books):
    review.import_year(conn, books, year=1994)
    stone = _bids(conn, "ED94-14")
    assert [b["bid_price"] for b in stone] == ["23.93", "15.60"]
    assert {b["bidder_name_raw"] for b in stone} == {"J.C. Silles & Sons Company"}
    award, = _awards(conn, "ED94-14")
    assert (award["supplier_name_raw"], award["award_amount"]) == ("J. C. Wiles & Sons Ltd.", "$63,986.00")
    assert [b["bid_price"] for b in _bids(conn, "ED94-13")] == [
        "$341,610.34", "$478,290.00", "$332,161.17", "$223,041.50",
    ]
    assert not _awards(conn, "ED94-13")


def test_1994_canada_post_demolition_uses_four_price_options_and_replacement_approval(conn, books):
    review.import_year(conn, books, year=1994)
    ref = AUTHORITY + "#page=198"
    rows = _bids(conn, ref)
    assert len(rows) == 16 and len({b["bidder_name_raw"] for b in rows}) == 4
    assert [b["bid_price"] for b in rows if b["lot"] == "Overall price"] == [
        "935,730.00", "750,000.00", "443,622.00", "486,850.00",
    ]
    assert [b["bid_price"] for b in rows if b["bidder_name_raw"] == "Teperman & Sons Ltd."] == [
        "136,211.00", "29,018.40", "356,310.00", "443,622.00",
    ]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Delsan Demolition Limited", "$486,850", "1995-01-13",
    )
    assert award["report_url"] == EXECUTIVE


def test_1994_office_and_paper_use_reviewed_unit_prices(conn, books):
    review.import_year(conn, books, year=1994)
    supplies = _bids(conn, "FA95-01")
    assert [b["bid_price"] for b in supplies] == ["28.97", "34.59", "27.63", "28.42"]
    staff, = _awards(conn, "FA95-01")
    assert staff["supplier_name_raw"] == "Today’s Business Products"
    assert staff["award_amount"] is None and staff["award_date"] is None
    paper = _bids(conn, "FA95-02")
    assert len(paper) == 59 and len({b["lot"] for b in paper}) == 15
    assert all(b["report_url"] == EXECUTIVE for b in paper + supplies)
    assert [b["bid_price"] for b in paper if b["lot"] == "50% recycled white, 8½ × 11"] == [
        "7.50", "7.45", "8.75", "8.08", "7.84",
    ]
    assert [b["bid_price"] for b in paper if b["lot"].endswith("Sandpiper")] == [
        "18.35", "20.49", "16.34", "20.85",
    ]
    award, = _awards(conn, "FA95-02")
    assert (award["supplier_name_raw"], award["award_date"]) == ("Unisource", "1995-02-10")
    assert award["award_amount"] is None


def test_1994_bruces_mill_award_returns_to_the_original_round(conn, books):
    review.import_year(conn, books, year=1994)
    bids = _bids(conn, "FOD95-09")
    assert len(bids) == 7 and all(b["report_url"] == OPENING for b in bids)
    assert [b["bid_price"] for b in bids[4:]] == ["$82,018.71", "$138,300.00", "$94,599.00"]
    assert bids[4]["status"] == "compliant" and bids[-1]["status"] == "not_stated"
    award, = _awards(conn, "FOD95-09")
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Rutherford Construction Limited", "$82,018.71", "1995-04-07",
    )
    assert award["report_url"] == review._url(212000)
    assert _call(conn, "FOD95-09A") is None


def test_1994_fleet_distinguishes_voted_and_prior_staff_decisions(conn, books):
    review.import_year(conn, books, year=1994)
    for num, count, total in (
        (1, 5, "$68,626.20"), (2, 6, "$51,714.80"), (3, 6, "$31,352.90"),
        (4, 7, "$11,132.80"), (5, 6, "$24,639.55"), (6, 7, "$19,402.45"),
        (7, 6, "$59,756.75"), (8, 3, "$32,435.40"), (12, 5, "$29,599.85"), (13, 5, "$58,765.00"),
    ):
        ref = f"FOD95-{num:02d}"
        bids = _bids(conn, ref)
        assert len(bids) == count and all(b["report_url"] == OPENING for b in bids)
        award, = _awards(conn, ref)
        assert award["award_amount"] == total and award["report_url"] == NEXT_AUTHORITY
        assert award["award_date"] == (None if num in {4, 5, 6} else "1995-02-24")
        if num in {2, 7}:
            assert bids[0]["bidder_name_raw"] == "Hawman Brothers Motors"
            assert award["supplier_name_raw"] == "Stoneleigh Pontiac Buick Ltd."
    truck = _bids(conn, "FOD95-08")
    assert [(b["bid_price"], b["status"]) for b in truck] == [
        ("$29,455.75", "not_stated"), ("$29,586.05", "non_compliant"), ("$32,435.40", "compliant"),
    ]


def test_1994_duffins_creek_excludes_bonds_and_mill_roof_was_withdrawn(conn, books):
    review.import_year(conn, books, year=1994)
    ref = OPENING + "#page=41"
    bids = _bids(conn, ref)
    assert len(bids) == 7 and min(b["bid_price_numeric"] for b in bids) == 828999.62
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "King City Group Limited", "$828,999.62", "1995-03-31",
    )
    assert award["report_url"] == NEXT_AUTHORITY
    mill = OPENING + "#page=43"
    assert [b["bid_price"] for b in _bids(conn, mill)] == [
        "$19,260.00", "$11,384.80", "$12,827.86", "$16,050.00", "$12,486.10",
    ]
    assert not _awards(conn, mill)


def test_1994_erosion_proposals_preserve_cost_bases_and_island_extension(conn, books):
    review.import_year(conn, books, year=1994)
    sylvan = EXECUTIVE + "#page=8"
    assert [b["bid_price"] for b in _bids(conn, sylvan)] == [
        "$42,702.36", "$40,125.00", "$37,644.00", "$39,964.50",
    ]
    assert _call(conn, sylvan)["closing_date"] is None
    assert _awards(conn, sylvan)[0]["award_amount"] == "$37,644"
    islands = AUTHORITY + "#page=56"
    assert [b["bid_price"] for b in _bids(conn, islands)] == [
        "$91,900", "98,810", "115,700", "235,400",
    ]
    assert [(a["award_amount"], a["award_date"]) for a in _awards(conn, islands)] == [
        ("$123,799", "1994-04-22"), ("$60,000", "1995-01-27"),
    ]
    rouge = EXECUTIVE + "#page=194"
    assert [b["bid_price"] for b in _bids(conn, rouge)] == ["$26,000.", "$34,000.", "$19,470."]
    assert _awards(conn, rouge)[0]["award_amount"] == "$20,832"


def test_1994_iwa_excludes_decline_and_silence_and_preserves_follow_up(conn, books):
    review.import_year(conn, books, year=1994)
    ref = AUTHORITY + "#page=40"
    assert [(b["bidder_name_raw"], b["bid_price"]) for b in _bids(conn, ref)] == [
        ("Gartner Lee Limited", None), ("Raven Beck Environmental Ltd.", None),
    ]
    assert [(a["supplier_name_raw"], a["award_amount"], a["award_date"]) for a in _awards(conn, ref)] == [
        ("Gartner Lee Limited", "$24,000", "1994-03-25"), ("Gartner Lee Ltd.", None, "1994-08-26"),
    ]


def test_1994_promotion_and_health_record_only_evidenced_proposals(conn, books):
    review.import_year(conn, books, year=1994)
    promo = EXECUTIVE + "#page=63"
    rows = _bids(conn, promo)
    assert [(b["bidder_name_raw"], b["bid_price"]) for b in rows] == [
        ("Gordon Allen", None), ("Hollingworth and Hatcher", "$19,000"),
        ("Sandra Sims Copywriting and Production", "$24,950"), ("The Reflex Marketing Group", "$31,435"),
    ]
    assert rows[1]["status"] == "non_compliant" and rows[2]["status"] == "compliant"
    assert _awards(conn, promo)[0]["award_amount"] == "$24,950"
    health = EXECUTIVE + "#page=64"
    maritime, mutual, sun = _bids(conn, health)
    assert (maritime["bid_price"], maritime["price_header"]) == ("$1.75", "Premium per $100 of coverage")
    assert mutual["bid_price"] is None and sun["bid_price"] is None
    assert sun["report_url"] == review._url(212006)
    award, = _awards(conn, health)
    assert award["supplier_name_raw"] == "Maritime Life Assurance Company"
    assert award["award_amount"] is None


def test_1994_brickworks_audit_heritage_and_chimney_have_distinct_scopes(conn, books):
    review.import_year(conn, books, year=1994)
    audit = EXECUTIVE + "#page=195"
    bids = _bids(conn, audit)
    assert [b["bid_price"] for b in bids] == ["4,709.00", "10,499.25", "12,336.00", "22,100.00"]
    assert bids[0]["status"] == "non_compliant" and bids[3]["status"] == "not_stated"
    assert _awards(conn, audit)[0]["award_amount"] == "$10,499.25"
    heritage = EXECUTIVE + "#page=253"
    assert [b["bid_price"] for b in _bids(conn, heritage)] == ["$24,931.00", "$24,939.50", "$24,912.28"]
    assert _awards(conn, heritage)[0]["award_amount"] == "$24,912.28"
    chimney = EXECUTIVE + "#page=198"
    assert _call(conn, chimney)["closing_date"] == "1994-07-13"
    assert [b["bid_price"] for b in _bids(conn, chimney)] == [
        "14,000", "18,950", "11,930", "34,000", "7,300", "8,800", "24,200", "18,000",
    ]
    design, supervision = _awards(conn, chimney)
    assert (design["award_amount"], design["award_date"], design["report_url"]) == (
        "$21,300", "1994-08-12", EXECUTIVE,
    )
    assert (supervision["award_amount"], supervision["award_date"], supervision["report_url"]) == (
        "$14,700", "1995-07-14", review._url(212000),
    )
    assert "Halsall Associates" in supervision["supplier_name_raw"]


def test_1994_motel_strip_keeps_soils_shoreline_and_groundwater_separate(conn, books):
    review.import_year(conn, books, year=1994)
    soils = EXECUTIVE + "#page=138"
    assert [b["bid_price"] for b in _bids(conn, soils)] == ["$6,313.00", "$15,408.00", "$22,400.45"]
    assert _awards(conn, soils)[0]["award_amount"] == "$9,500"
    shore = EXECUTIVE + "#page=309"
    bids = _bids(conn, shore)
    assert [b["bid_price"] for b in bids] == ["$39,343.90", "$42,124.56", "$42,800.00"]
    assert bids[0]["status"] == "non_compliant"
    assert [(a["award_amount"], a["award_date"]) for a in _awards(conn, shore)] == [
        ("$42,800", "1994-10-14"), ("$10,000", "1995-02-10"),
    ]
    water = EXECUTIVE + "#page=374"
    assert [b["bid_price"] for b in _bids(conn, water)] == ["$23,578.52", "$35,181.60", "$35,657.75"]
    assert _awards(conn, water)[0]["supplier_name_raw"] == "Raven Beck Environmental Ltd."


def test_1994_furnishings_and_mapping_use_revised_scope_and_voted_ceiling(conn, books):
    review.import_year(conn, books, year=1994)
    for page, prices, total in (
        (255, ["$23,690.00", "$31,826.35", "$35,315.35"], "$23,690"),
        (315, ["$23,850.00", "$24,700.00", "$24,362.00"], "$25,520"),
    ):
        ref = EXECUTIVE + f"#page={page}"
        assert [b["bid_price"] for b in _bids(conn, ref)] == prices
        award, = _awards(conn, ref)
        assert award["award_amount"] == total


def test_1994_fishleigh_does_not_treat_invitation_list_as_submissions(conn, books):
    review.import_year(conn, books, year=1994)
    ref = EXECUTIVE + "#page=261"
    bid, = _bids(conn, ref)
    assert bid["bidder_name_raw"] == "W. F. Baird and Associates" and bid["bid_price"] is None
    assert bid["report_url"] == EXECUTIVE
    east, west = _awards(conn, ref)
    assert (east["award_amount"], east["award_date"], east["report_url"]) == (
        "$15,000", "1994-09-09", EXECUTIVE,
    )
    assert (west["award_amount"], west["award_date"], west["report_url"]) == (
        "$16,050", "1995-09-08", review._url(212000),
    )
    assert "westerly extension" in west["lot"]


def test_1994_ajax_trail_preserves_engineering_and_separate_supervision_quotes(conn, books):
    review.import_year(conn, books, year=1994)
    ref = EXECUTIVE + "#page=300"
    bids = _bids(conn, ref)
    assert [b["bid_price"] for b in bids] == ["$50,983", "$58,006", "$74,316", "$15,368", "$12,793"]
    assert [b["bidder_name_raw"] for b in bids[3:]] == [b["bidder_name_raw"] for b in bids[1:3]]
    assert {a["lot"]: a["award_amount"] for a in _awards(conn, ref)} == {
        "Detailed engineering": "$57,902",
        "Set-aside for contract administration, site meetings and inspections": "$15,400",
    }


def test_1994_humber_compares_both_phases_but_authorizes_only_the_first(conn, books):
    review.import_year(conn, books, year=1994)
    ref = EXECUTIVE + "#page=376"
    call = _call(conn, ref)
    assert call["closing_date"] == "1994-11-17" and call["posted_date"] is None
    assert [(b["lot"], b["bid_price"]) for b in _bids(conn, ref)] == [
        ("Phase I", "$15,055.00"), ("Phase I", "$9,636.00"),
        ("Phase II", "$10,140.00"), ("Phase II", "$4,385.00"),
        ("Total project", "$27,494.00"), ("Total project", "$15,001.00"),
    ]
    assert all(b["price_header"] == "Total cost (including GST)" for b in _bids(conn, ref)[-2:])
    first, = _awards(conn, ref)
    assert (first["supplier_name_raw"], first["lot"], first["award_amount"], first["award_date"]) == (
        "Marshall Macklin Monaghan Limited", "Phase I", "$9,636.00", "1994-12-02",
    )


def test_1994_copiers_keep_purchase_prices_apart_from_financing_and_service(conn, books):
    review.import_year(conn, books, year=1994)
    ref = AUTHORITY + "#page=201"
    bids = _bids(conn, ref)
    assert [b["bid_price"] for b in bids] == [
        "70,000", "78,670", "42,892", "42,170", "44,590", None, None, None,
    ]
    assert [b["bidder_name_raw"] for b in bids[-3:]] == ["Exdos", "Canadu (Konica/Ricoh)", "Pitney Bowes"]
    assert all(b["report_url"] == EXECUTIVE for b in bids)
    assert {(a["supplier_name_raw"], a["award_amount"]) for a in _awards(conn, ref)} == {
        ("Xerox Canada Ltd.", "$70,000"), ("Danka Business Systems of Ontario Ltd.", "$42,892"),
    }


def test_1994_brickworks_plan_retains_total_conditional_approval_once(conn, books):
    review.import_year(conn, books, year=1994)
    ref = AUTHORITY + "#page=215"
    assert [b["bid_price"] for b in _bids(conn, ref)] == ["$519,500", "$641,327", "$520,000", "$529,898"]
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Oleson Worland Architects", "$519,500", "1995-01-27",
    )
    assert "subject to completion" in award["lot"]


def test_1994_amenity_study_uses_team_leads_and_later_dated_approvals(conn, books):
    review.import_year(conn, books, year=1994)
    ref = EXECUTIVE + "#page=484"
    bids = _bids(conn, ref)
    assert [b["bidder_name_raw"] for b in bids] == [
        "EDA Collaborative Inc.", "Hough Stansbury Woodland Naylor Dance Ltd.",
        "Roger dutoit Architects", "The Kirkland Partnership",
    ]
    assert all(b["bid_price"] is None for b in bids)
    assert _call(conn, ref)["closing_date"] is None
    awards = _awards(conn, ref)
    assert Counter((a["report_url"], a["award_date"], a["award_amount"]) for a in awards) == Counter([
        (EXECUTIVE, "1995-02-10", "$84,765"),
        (review._url(211822), "1997-01-10", "$25,000"),
        (review._url(211846), "1997-11-14", "$15,000"),
        (review._url(211846), "1997-11-14", "$10,000"),
        (review._url(211846), "1998-01-16", "$60,000"),
        (review._url(211846), "1998-01-16", "$10,000"),
    ])
    assert {a["lot"] for a in awards if a["award_amount"] == "$10,000"} == {
        "Construction advice on request, per diem ceiling", "Lighting design allowance",
    }
    assert all("Hough" in a["supplier_name_raw"] for a in awards)


def test_1994_kortright_records_late_response_and_excludes_five_declines(conn, books):
    review.import_year(conn, books, year=1994)
    ref = EXECUTIVE + "#page=488"
    bids = _bids(conn, ref)
    assert [b["bid_price"] for b in bids] == ["$9,760.00", "$9,152.50", "$9,923.00", None]
    assert (bids[-1]["bidder_name_raw"], bids[-1]["price_header"]) == ("Irvine Consulting", "Late proposal")
    award, = _awards(conn, ref)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "Hardy, Stevenson and Associates", "$9,760", "1995-02-10",
    )


def test_1994_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-1994"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 57, "agency_bid": 396, "agency_award": 88}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 396 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 361
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 252
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 9


@pytest.mark.parametrize("doc", ["212479", "212452", "212461", "212478", "212006", "211822", "211846", "212003", "212000"])
def test_1994_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_1994.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=1994)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

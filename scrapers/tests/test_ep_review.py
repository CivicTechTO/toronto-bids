import hashlib
import json
from pathlib import Path

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.models import AgencySolicitation, PortalListing
from toronto_bids.sources import ep_review as review
from toronto_bids.store import db


def _cache(conn, doc, *contracts, digest=None):
    url, sha = review.REPORTS[doc][:2]
    sha = digest or sha
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?,'agency_board',?)", (url, sha))
    db.mark_extracted(conn, sha, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    return url


def _contract(ref, supplier, amount=None, bids=()):
    return {"reference": ref, "awards": [{"supplier_name": supplier, "amount_raw": amount}],
            "bids": [{"supplier_name": name, "amount_raw": value} for name, value in bids]}


def _rows(conn, sql):
    return list(map(tuple, conn.execute(sql)))


def test_sole_reviewed_revenue_report_removes_only_its_own_entries(conn):
    buyer = seed_buyers(conn)["exhibition-place"]
    url = _cache(conn, 258335, _contract(None, "Billboard licensee", "$100"), _contract("EXISTING AGREEMENT", "Prior"))
    for ref, evidence in ((url + "#1", url), ("EXISTING AGREEMENT", url), ("OTHER", "https://example.com/other.pdf")):
        db.upsert_row(conn, AgencySolicitation(buyer, ref, source="ep_board"), overwrite=False)
        conn.execute("INSERT INTO agency_award(buyer_id,native_ref,supplier_name_raw,source,report_url) "
                     "VALUES (?,?,'Prior observation','ep_board',?)", (buyer, ref, evidence))
    backfill_from_extraction(conn, "ep")
    assert _rows(conn, "SELECT native_ref FROM agency_award") == [("OTHER",)]
    assert _rows(conn, "SELECT native_ref FROM agency_solicitation") == [("OTHER",)]


def test_separate_norr_agreement_and_amendment_from_ellisdon_work(conn):
    buyer = seed_buyers(conn)["exhibition-place"]
    norr = "NORR Architects & Engineers Limited"
    first = _cache(conn, 131392, _contract(None, norr, "$285,450.00"))
    url = _cache(conn, 139154, *_walkway())
    db.upsert_row(conn, AgencySolicitation(buyer, url + "#2", source="ep_board"), overwrite=False)
    db.upsert_row(conn, AgencySolicitation(buyer, "EXP-19-085-98514", posted_date="2019-08-21", source="ep_board"),
                  overwrite=False)
    before = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "ep")
        assert _rows(conn, "SELECT native_ref,award_date,award_amount FROM agency_award ORDER BY id") == [
            (first, "2019-04-10", "$285,450.00"),
            ("EXP-19-085-98514", "2019-10-24", "$4,365,534.00"),
            (first, "2019-10-24", "estimated cost of $161,150.00"),
        ]
        assert _rows(conn, "SELECT award_amount_numeric FROM agency_award WHERE award_amount LIKE 'estimated%'") == [
            (None,)
        ]
        assert _rows(conn, """
            SELECT native_ref,bid_price,hst_basis,price_header,lot,result_stage
            FROM agency_bid ORDER BY lot
        """) == [
            ("EXP-19-085-98514", "$4,365,534", "excluding", "Tender Price Received", None, None),
            ("EXP-19-085-98514", None, None, None, "Prequalification", "Prequalification passed"),
        ]
        assert _rows(conn, "SELECT posted_date FROM agency_solicitation WHERE native_ref='EXP-19-085-98514'") == [
            ("2019-09-16",)
        ]
        assert conn.execute("SELECT count(*) FROM agency_solicitation").fetchone()[0] == 2
        assert _rows(conn, "SELECT * FROM extraction_cache") == before


def test_protect_board_tender_and_actual_proponent_while_removing_synthetic_parties(conn):
    buyer = seed_buyers(conn)["exhibition-place"]
    brook = "Brook Restoration Ltd."
    url = _cache(conn, 172085, _contract("EP102-2021", brook, "$588,840.00",
                                        [(brook, "$588,840.00"), ("United Building Restoration Ltd.", "$1,046,000.00")]),
                 _contract("not stated", "original consultant", "$35,000"))
    licence = _cache(conn, 258335,
                     _contract("New Agreement", "Astral Media Outdoor, L.P.", "approximately $4.35 million"),
                     _contract("Existing Agreement", "Clarity Outdoor Media Inc."))
    ges = "GES Canada Limited"
    db.upsert_row(conn, AgencySolicitation(buyer, "EP102-2021", source="ep_board",
                  title="Executive Officer in approving the award of Contract No. 21-076-17697 (RFT No."),
                  overwrite=False)
    _cache(conn, 248282, _contract("Not stated", ges, bids=[(ges, None), ("Not stated", None), ("Not stated", None)]))
    for ref in (licence + "#1", "EXISTING AGREEMENT", url + "#2"):
        db.upsert_row(conn, AgencySolicitation(buyer, ref, source="ep_board"), overwrite=False)
    backfill_from_extraction(conn, "ep")
    assert _rows(conn, "SELECT supplier_name_raw,award_date FROM agency_award ORDER BY 1") == [
        (brook, "2021-10-29"), (ges, "2024-09-13"),
    ]
    assert _rows(conn, "SELECT bidder_name_raw,hst_basis FROM agency_bid ORDER BY 1") == [
        (brook, "excluding"), (ges, None), ("United Building Restoration Ltd.", "excluding")
    ]
    assert conn.execute("SELECT count(*) FROM agency_solicitation").fetchone()[0] == 2
    assert conn.execute("SELECT title FROM agency_solicitation WHERE native_ref='EP102-2021'").fetchone()[0].startswith(
        "North Corridor"
    )


@pytest.mark.parametrize("override", [None, "Curated garage repairs title"])
def test_north_corridor_description_uses_report_heading_unless_already_curated(conn, override):
    buyer = seed_buyers(conn)["exhibition-place"]
    if override:
        db.upsert_row(conn, AgencySolicitation(buyer, "EP102-2021", title=override, source="ep_board"), overwrite=False)
    brook = "Brook Restoration Ltd."
    tender = _contract("EP102-2021", brook, "$588,840.00", [(brook, "$588,840.00")])
    tender["title"] = ("Structural and electrical repairs/retrofits of the north corridor, east and west garage "
                       "ramps, east loading dock ramps #1 and #20, and east pedestrian ramp at Enercare Centre")
    _cache(conn, 172085, tender)
    backfill_from_extraction(conn, "ep")
    heading = "North Corridor, East and West Garage, and Loading Dock Ramps Retrofit at Enercare Centre"
    assert _rows(conn, "SELECT title FROM agency_solicitation") == [(override or heading,)]


def test_concurrence_keeps_complete_later_bid_table_and_known_delegated_date(conn):
    seed_buyers(conn)
    _cache(conn, 157467, _contract("EP101-2020", "Bird Mechanical Ltd.", "$1,611,868.00", [
        ("Bird Mechanical Ltd.", "$1,611,868.00"), ("Western Mechanical", "$1,678,000.00"),
        ("Kelson Mechanical", "$1,698,000.00"), ("Vanguard Mechanical Inc.", "$1,808,000.00"),
    ]))
    _cache(conn, 167548, _contract("EP101-2021", "United Building Restoration Ltd.", "$763,850.00",
                                   [("United Building Restoration Ltd.", "$767,000.00")]),
           _contract("unknown", "Stephenson Engineering", "$153,300"))
    backfill_from_extraction(conn, "ep")
    assert _rows(conn, "SELECT native_ref, count(*), max(bid_price_numeric) FROM agency_bid GROUP BY 1 ORDER BY 1") == [
        ("EP101-2020", 4, 1808000), ("EP101-2021", 1, 767000),
    ]
    assert _rows(conn, "SELECT award_date,award_amount_numeric FROM agency_award ORDER BY award_amount_numeric") == [
        (None, 153300), ("2021-04-14", 763850), ("2020-10-26", 1611868),
    ]


def test_changed_source_retains_ordinary_observation(conn):
    seed_buyers(conn)
    url = _cache(conn, 258335, _contract("Other", "Actual Award"), digest="replacement")
    backfill_from_extraction(conn, "ep")
    assert _rows(conn, "SELECT supplier_name_raw,report_url FROM agency_award") == [("Actual Award", url)]


def test_housekeeping_supplement_confirms_one_competition_and_three_unpriced_providers(conn):
    seed_buyers(conn)
    providers = ["GDI Services (Canada) LP", "Kleenway Services Inc.", "Impact Cleaning Services Inc."]
    primary, supplement = {}, {}
    for contract, names, awards, amount in (
        (primary, providers[:2], providers[:2], None),
        (supplement, ["GDI", "Kleenway"], providers, "$770,487.00"),
    ):
        contract["bids"] = [
            {"supplier_name": name} for name in ["Eco Living Cleaners", *names, "Impact Cleaning Services"]
        ]
        contract["awards"] = [{"supplier_name": name, "amount_raw": amount} for name in awards]
    first = _cache(conn, 131329, primary)
    backfill_from_extraction(conn, "ep")
    assert _rows(conn, "SELECT status FROM agency_bid WHERE bidder_name_raw='Eco Living Cleaners'") == [(None,)]
    supplement_url = _cache(conn, 131816, supplement)
    before = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "ep")
        assert _rows(conn, "SELECT native_ref FROM agency_solicitation") == [("2019.EP2.15",)]
        assert _rows(conn, "SELECT report_url, count(*) FROM agency_bid GROUP BY 1") == [(first, 4)]
        assert _rows(conn, "SELECT status FROM agency_bid WHERE bidder_name_raw='Eco Living Cleaners'") == [
            ("non_compliant",)
        ]
        assert _rows(conn, "SELECT supplier_name_raw,award_date,award_amount FROM agency_award ORDER BY 1") == [
            (name, "2019-04-10", None) for name in sorted(providers)
        ]
        assert _rows(conn, "SELECT * FROM extraction_cache") == before

    def results():
        return (_rows(conn, "SELECT id,bidder_name_raw,status,report_url FROM agency_bid ORDER BY id"),
                _rows(conn, "SELECT id,supplier_name_raw,award_date,staff_report_url FROM agency_award ORDER BY id"))

    previous = results()
    for doc, url in ((131329, first), (131816, supplement_url)):
        conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (url,))
        backfill_from_extraction(conn, "ep")
        assert results() == previous
        conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (review.REPORTS[doc][1], url))


def test_shared_printed_rfq_number_does_not_merge_locksmith_and_sprinkler_supplies(conn):
    buyer = seed_buyers(conn)["exhibition-place"]
    ref = "EPRFQ 2021-36024"
    db.upsert_row(conn, AgencySolicitation(buyer, ref, source="ep_board"), overwrite=False)
    for doc, name, amount, closed in (
        (165301, "BG Distribution", "$54,832.00", "2021-03-16"),
        (165305, "Troy Life & Fire Safety Ltd.", "$84,260.52", "2021-03-18"),
    ):
        _cache(conn, doc, dict(_contract(ref, name, amount, [(name, amount)]), closed_date=closed))
    backfill_from_extraction(conn, "ep")
    assert _rows(conn, "SELECT native_ref,closing_date FROM agency_solicitation ORDER BY 1") == [
        ("2021.EP17.4", "2021-03-16"), ("2021.EP17.5", "2021-03-18"),
    ]
    assert _rows(conn, "SELECT native_ref,bid_price_numeric,hst_basis FROM agency_bid ORDER BY 1") == [
        ("2021.EP17.4", 54832, "excluding"), ("2021.EP17.5", 84260.52, "excluding"),
    ]


def test_keep_corroborating_report_until_complete_purchase_report_is_present(conn):
    seed_buyers(conn)
    repeat = _cache(conn, 170854, _contract("unknown", "Optimus SBR"))
    backfill_from_extraction(conn, "ep")
    assert _rows(conn, "SELECT report_url FROM agency_award") == [(repeat,)]
    original = _cache(conn, 163454, _contract("RFP", "Optimus SBR", "$73,450.00", [("Optimus SBR", None)]))
    backfill_from_extraction(conn, "ep")
    assert _rows(conn, "SELECT native_ref FROM agency_solicitation") == [(original,)]
    assert _rows(conn, "SELECT report_url,award_date,award_amount_numeric FROM agency_award") == [
        (original, None, 73450)
    ]
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (original,))
    backfill_from_extraction(conn, "ep")
    assert _rows(conn, "SELECT report_url,award_amount_numeric FROM agency_award") == [(original, 73450)]


def test_explicit_non_participants_and_council_decision_with_no_single_day(conn):
    seed_buyers(conn)
    staff = _cache(conn, 147849, _contract("RFP", "Coca-Cola Canada Bottling Ltd.", bids=[
        ("Pepsico Beverages Canada Ltd.", None), ("Coca-Cola Bottling Ltd.", None),
    ]))
    perativ = "Perativ General Partnership, carrying on business as Access Cash General Partnership"
    _cache(conn, 147853, _contract(None, perativ, bids=[("Access Cash", None)]))
    backfill_from_extraction(conn, "ep")
    assert _rows(conn, "SELECT bidder_name_raw,bid_price FROM agency_bid WHERE status='no_bid' ORDER BY 1") == [
        (name, None) for name in ("ATM4Canada", "Cash-Valet", "Cott Beverages", "Frisco ATM's", "JMS Inc.", "Road Map")
    ]
    assert _rows(conn, "SELECT award_date,report_url,staff_report_url FROM agency_award WHERE award_date IS NULL") == [
        (None, "https://secure.toronto.ca/council/agenda-item.do?item=2020.EX15.20", staff)
    ]


def test_submission_is_distinct_from_negotiated_award_and_annual_projection(conn):
    seed_buyers(conn)
    vendor = "Vanguard Mechanical Inc."
    _cache(conn, 238908, _contract("Contract No. 23-076-37639 (RFT No. EP104-2023)", vendor, "$422,000.00",
                                  [(vendor, "$ 422,000.00")]))
    firm = "2122654 Ontario Inc."
    _cache(conn, 165307, _contract("EPRFQ 2021-36023", firm, "$115,000.00", [(firm, "$115,000.00")]))
    backfill_from_extraction(conn, "ep")
    assert _rows(conn, "SELECT bidder_name_raw,bid_price_numeric,hst_basis,price_header FROM agency_bid ORDER BY 1") == [
        (firm, None, None, None), (vendor, 449000, "excluding", "Initial Base Bid Price Received")
    ]
    assert _rows(conn, "SELECT award_amount,award_amount_numeric,award_date FROM agency_award "
                 "ORDER BY supplier_name_raw") == [
        ("projected expenditure of $115,000.00 per year", None, "2021-04-15"),
        ("$422,000.00", 422000, "2023-06-12"),
    ]


def _enercare_roof():
    winner = "Triumph Roofing & Sheet Metal Inc."
    contract = _contract("Contract No. 25-076-57630 (RFT No. EP106-2025)", winner, "$7,957,038.00", [
        (winner, "$7,957,038.00"),
        ("Flynn Canada Ltd.", "$8,408,420.00"),
        ("Atlas-Apex Roofing Inc.", "$8,746,930.60"),
        ("Trio Roofing System Inc.", "$9,354,500.00"),
        ("Bothwell-Accurate Co. Inc", "$10,680,369.00"),
        ("Semple Gooder Roofing Corporation", "$11,427,553.00"),
    ])
    contract["awards"].append({"supplier_name": winner, "amount_raw": "$6,629,123.00"})
    for bid in contract["bids"]:
        bid["status"] = "compliant"
    return contract


def test_roof_phases_keep_six_bidders_and_each_submitted_price_across_rebuilds(conn):
    buyer = seed_buyers(conn)["exhibition-place"]
    contract = _enercare_roof()
    url = _cache(conn, 254716, contract)
    # Older copies had only the first price and no phase on either award.
    conn.execute("INSERT INTO agency_bid(buyer_id,native_ref,bidder_name_raw,bid_price,source,report_url)"
                 " VALUES (?, 'EP106-2025', 'Flynn Canada Ltd.', '$8,408,420.00', 'ep_board', ?)", (buyer, url))
    before = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "ep")
        assert _rows(conn, "SELECT native_ref FROM agency_solicitation") == [("EP106-2025",)]
        assert _rows(conn, "SELECT lot,price_header,hst_basis,status,count(*) FROM agency_bid GROUP BY 1,2,3,4 "
                     "ORDER BY 1") == [
            ("Phase 1", "Bid Price Received", "excluding", "compliant", 6),
            ("Phase 2", "Separate Bid Price Received", "excluding", "compliant", 6),
        ]
        # Table 2 changes the order of Flynn and Trio and shows a later correction for Semple.
        assert _rows(conn, "SELECT bidder_name_raw,bid_price_numeric FROM agency_bid WHERE lot='Phase 2' "
                     "ORDER BY bid_price_numeric") == [
            ("Triumph Roofing & Sheet Metal Inc.", 6629123),
            ("Trio Roofing System Inc.", 6984500),
            ("Atlas-Apex Roofing Inc.", 7050109.80),
            ("Flynn Canada Ltd.", 7548455),
            ("Bothwell-Accurate Co. Inc", 7799259),
            ("Semple Gooder Roofing Corporation", 8612482),
        ]
        assert _rows(conn, "SELECT lot,award_amount,award_date,staff_report_url FROM agency_award ORDER BY 1") == [
            ("Phase 1", "$7,957,038.00", "2025-04-28", url),
            ("Phase 2", "$6,629,123.00", "2025-04-28", url),
        ]
        assert _rows(conn, "SELECT * FROM extraction_cache") == before


@pytest.mark.parametrize("field", ["supplier_name", "amount_raw", "status"])
def test_changed_roof_submission_requires_review_before_restoring_separate_prices(conn, field):
    seed_buyers(conn)
    contract = _enercare_roof()
    contract["bids"][1][field] = "changed"
    _cache(conn, 254716, contract)
    with pytest.raises(RuntimeError, match="2025.EP16.20"):
        backfill_from_extraction(conn, "ep")
    assert not _rows(conn, "SELECT * FROM agency_bid")


def test_optional_lighting_price_belongs_only_to_cms_and_preserves_the_undivided_award(conn):
    seed_buyers(conn)
    cms = "CMS Electrical Group Ltd."
    contract = _contract("Contract No. 23-073-37350 (RFT No. EP106-2023)", cms, "$1,956,139.00", [
        (cms, "$1,095,900.00"),
        ("Energy Network Services Inc.", "$1,223,029.36"),
        ("Kudlak-Baird (1982) Limited", "$2,334,973.00"),
        ("Modern Niagara Toronto Inc.", "$1,496,274.61"),
        ("OZZ Electric Inc.", "$1,328,914.00"),
        ("Stevens & Black Electrical Contractors Ltd.", "$1,576,400.00"),
        ("Plaza Electric Ltd.", None),
        ("Trade Electrical Contractors Inc.", None),
    ])
    for bid in contract["bids"]:
        bid["status"] = "compliant" if bid["amount_raw"] else "non_compliant"
    _cache(conn, 238906, contract)
    backfill_from_extraction(conn, "ep")
    assert _rows(conn, "SELECT lot,status,count(*) FROM agency_bid GROUP BY 1,2 ORDER BY 1") == [
        (None, "non_compliant", 2),
        ("Appendix III Better Living Centre lighting", "compliant", 1),
        ("Base bid", "compliant", 6),
    ]
    assert _rows(conn, "SELECT bidder_name_raw,bid_price,price_header,hst_basis FROM agency_bid "
                 "WHERE result_stage='Additional price'") == [
        (cms, "$860,239.00", "Additional Prices Included", "excluding"),
    ]
    assert _rows(conn, "SELECT lot,award_amount FROM agency_award") == [(None, "$1,956,139.00")]


def test_adjustment_note_applies_only_to_the_two_affected_base_prices(conn):
    seed_buyers(conn)
    contract = _contract("Contract No. 87403-26 (RFT No. EP107-2026)", "Ainsworth Inc.", "$10,084,218.70", [
        ("Ainsworth Inc.", "$10,034,414.94"),
        ("360 Advanced Security Corporation", "$11,651,506.72"),
        ("CMS Electrical Group", "$15,351,369.00"),
    ])
    for bid in contract["bids"]:
        bid["status"] = "compliant"
    _cache(conn, 287887, contract)
    backfill_from_extraction(conn, "ep")
    assert _rows(conn, "SELECT lot,bid_price FROM agency_bid WHERE result_stage='Adjusted base bid' ORDER BY 2") == [
        ("Base bid", "$11,651,506.72"), ("Base bid", "$15,351,369.00"),
    ]
    assert _rows(conn, "SELECT bidder_name_raw,bid_price FROM agency_bid WHERE lot='Item A1' ORDER BY 1") == [
        ("360 Advanced Security Corporation", "$495,000.00"),
        ("Ainsworth Inc.", "$49,803.76"),
        ("CMS Electrical Group", "$5,289.29"),
    ]


def test_non_compliant_rooftop_bid_preserves_its_disclosed_price(conn):
    seed_buyers(conn)
    cimco = "Cimco Refrigeration - A Division of Toromont Industries Limited"
    contract = _contract("Contract No. 21-073-17380 (RFT No. EP107-2021)", "Servocraft Limited", "$514,500.00",
                         [(cimco, None)])
    contract["bids"][0]["status"] = "non_compliant"
    _cache(conn, 172088, contract)
    backfill_from_extraction(conn, "ep")
    assert _rows(conn, "SELECT bidder_name_raw,bid_price_numeric,hst_basis,price_header,status FROM agency_bid") == [
        (cimco, 548768, "excluding", "Base Bid Price Received", "non_compliant"),
    ]
    assert _rows(conn, "SELECT supplier_name_raw FROM agency_award") == [("Servocraft Limited",)]


def test_changed_rooftop_status_cannot_inherit_the_disqualified_bidders_price(conn):
    seed_buyers(conn)
    cimco = "Cimco Refrigeration - A Division of Toromont Industries Limited"
    contract = _contract("Contract No. 21-073-17380 (RFT No. EP107-2021)", "Servocraft Limited", "$514,500.00",
                         [(cimco, None)])
    contract["bids"][0]["status"] = "compliant"
    _cache(conn, 172088, contract)
    with pytest.raises(RuntimeError, match="2021.EP20.5"):
        backfill_from_extraction(conn, "ep")


def test_pending_cable_recommendation_retains_quotes_and_clears_stale_awarded_status(conn):
    buyer = seed_buyers(conn)["exhibition-place"]
    ref = "2027.EP1.3"
    db.upsert_row(conn, AgencySolicitation(buyer, ref, status="awarded", source="ep_board"), overwrite=False)
    _cache(conn, 291415, _contract(None, "Anixter Canada Inc.", "$498,750.00", [
        ("Anixter", "$498,750.00"), ("TOC Logistics Inc.", "$506,450.00"), ("Black & McDonald", "$573,562.50"),
    ]))
    backfill_from_extraction(conn, "ep")
    assert not _rows(conn, "SELECT * FROM agency_award")
    assert _rows(conn, "SELECT native_ref,status FROM agency_solicitation") == [(ref, None)]
    assert _rows(conn, "SELECT native_ref,count(*) FROM agency_bid GROUP BY 1") == [(ref, 3)]


def test_external_transit_awards_and_guarded_retirement_of_legacy_title(conn):
    buyer = seed_buyers(conn)["exhibition-place"]
    _cache(conn, 230443, _contract("South Civil", "Ontario Transit Group", "$6B"),
           _contract("RSSOM", "Connect 6ix", "$9B"))
    _cache(conn, 124443, _contract("RFQ", "Bearcom Canada Corp.", "$15,000.00"))
    db.upsert_row(conn, AgencySolicitation(buyer, "RFQ", source="ep_board", title="Other work", status="awarded"),
                  overwrite=False)
    backfill_from_extraction(conn, "ep")
    assert _rows(conn, "SELECT supplier_name_raw FROM agency_award") == [("Bearcom Canada Corp.",)]
    assert _rows(conn, "SELECT title FROM agency_solicitation WHERE native_ref='RFQ'") == [("Other work",)]
    conn.execute("UPDATE agency_solicitation SET title=? WHERE native_ref='RFQ'",
                 ("Bi-directional communication system maintenance service and equipment rentals",))
    backfill_from_extraction(conn, "ep")
    assert not _rows(conn, "SELECT * FROM agency_solicitation WHERE native_ref='RFQ'")


def test_reject_changed_proposed_price(conn):
    seed_buyers(conn)
    _cache(conn, 244928, _contract(None, "Shoreway Flooring Ltd", "$420,402.00",
                                 [("Shoreway Flooring Ltd", "$400,000.00")]))
    with pytest.raises(RuntimeError, match="submission changed"):
        backfill_from_extraction(conn, "ep")
    assert not _rows(conn, "SELECT * FROM agency_award")


def test_showtech_site_attendees_and_unconfirmed_conservation_fee(conn):
    seed_buyers(conn)
    _cache(conn, 258607, _contract("RFP", "ShowTech", bids=[
        ("ShowTech Power and Lighting", None), ("Ainsworth Inc.", None), ("Trade Electrical Contractors", None),
    ]))
    proposal = _cache(conn, 137219, _contract(None, "Conservation Services Inc.", "$16,500.00"))
    backfill_from_extraction(conn, "ep")
    assert _rows(conn, "SELECT bidder_name_raw FROM agency_bid") == [("ShowTech Power and Lighting",)]
    assert _rows(conn, "SELECT award_amount,award_date,report_url,staff_report_url FROM agency_award "
                 "WHERE supplier_name_raw='Conservation Services Inc.'") == [
        (None, None, proposal.replace("137219", "137218"), proposal)
    ]


def test_portal_match_uses_published_reference_and_dates_after_repairing_clipped_title(conn):
    buyer = seed_buyers(conn)["exhibition-place"]
    ref = "EP101-2023"
    title = "Enercare Centre - Cooling Tower Replacement"
    portal = "https://explace.bonfirehub.ca/opportunities/62685"
    old = "Table 1: Tender Price Submission and the Recommended Contract"
    db.upsert_row(conn, AgencySolicitation(buyer, ref, title=old, source="ep_board"), overwrite=False)
    vendor = "Vanguard Mechanical Inc."
    tender = _contract("Contract No. 23-076-37633 (RFT No. EP101-2023)", vendor, "$1,060,000.00",
                       [(vendor, "$1,060,000.00")])
    _cache(conn, 235063, dict(tender, title=title, closed_date="2023-03-07"))
    db.upsert_row(conn, PortalListing(buyer, portal, ref, title, closing_date="2023-03-08T17:00:00+00:00",
                                      source="bonfire"), overwrite=False)
    backfill_from_extraction(conn, "ep")
    assert _rows(conn, "SELECT title,portal_url FROM agency_solicitation") == [(title, None)]
    conn.execute("UPDATE portal_listing SET closing_date='2023-03-07T17:00:00+00:00'")
    for _ in range(2):
        backfill_from_extraction(conn, "ep")
        assert _rows(conn, "SELECT title,portal_url FROM agency_solicitation") == [(title, portal)]


@pytest.mark.parametrize("change", [None, "report title", "notice title", "deadline", "repost", "digest"])
def test_strategic_plan_notice_keeps_the_unnumbered_board_report_key(conn, change):
    buyer = seed_buyers(conn)["exhibition-place"]
    report = "https://www.toronto.ca/legdocs/mmis/2026/ep/bgrd/backgroundfile-290544.pdf"
    digest = "e2960449cd803f1e48cddbcb47a7705d5063410cfbf8d57d9189cfe927eda107"
    title = "Consultant to facilitate and lead the strategic planning process (2027-2031 Strategic Plan)"
    portal = "https://explace.bonfirehub.ca/opportunities/105236"
    notice_title = "Facilitator Consultant for Strategic Plan Development"
    if change == "digest":
        digest = "replacement"
    contract = _contract(None, "Optimus SBR", bids=[("Optimus SBR", None)])
    contract.update(title="Different subject" if change == "report title" else title,
                    posted_date="2026-04-13", closed_date="2026-04-30")
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?,'agency_board',?)", (report, digest))
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": [contract]}))
    deadline = "2026-04-30T17:00:00+00:00" if change == "deadline" else "2026-04-30T16:00:00+00:00"
    notice = PortalListing(buyer, portal, "EXP2026-02", "Other work" if change == "notice title" else notice_title,
                           closing_date=deadline, source="bonfire")
    db.upsert_row(conn, notice, overwrite=False)
    if change == "repost":
        db.upsert_row(conn, PortalListing(buyer, portal + "-repost", "exp 2026–02", notice_title,
                                          source="bonfire"), overwrite=False)
    backfill_from_extraction(conn, "ep")
    assert _rows(conn, "SELECT native_ref,portal_url FROM agency_solicitation") == [
        (report, None if change else portal),
    ]


def test_asphalt_project_call_and_titles_match_with_only_a_portal_close(conn):
    buyer = seed_buyers(conn)["exhibition-place"]
    ref = "RFQ 2024-08"
    title = "Asphalt and Concrete Repair Services"
    portal = "https://explace.bonfirehub.ca/opportunities/87356"
    tender = _contract(ref, "Tony Battista Paving Inc.", "$250,000", [("TONY BATTISTA PAVING", "$171,115")])
    _cache(conn, 252590, dict(tender, title=title))
    db.upsert_row(conn, PortalListing(buyer, portal, ref, title, closing_date="2025-01-08T17:00:00+00:00",
                                      source="bonfire"), overwrite=False)
    backfill_from_extraction(conn, "ep")
    assert _rows(conn, "SELECT portal_url FROM agency_solicitation") == [(portal,)]
    assert _rows(conn, "SELECT bid_price_numeric FROM agency_bid") == [(171115,)]
    assert _rows(conn, "SELECT award_amount,award_amount_numeric FROM agency_award") == [
        ("estimated annual amount of up to $250,000", None)
    ]


@pytest.fixture
def results_archive(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["exhibition-place"]
    folder = tmp_path / "agencies/ep"
    folder.mkdir(parents=True)
    documents = {}
    for filename in review.RESULT_FILES:
        pdf = b"%PDF-" + filename.encode()
        digest = hashlib.sha256(pdf).hexdigest()
        path = folder / (digest + ".pdf")
        path.write_bytes(pdf)
        documents[filename] = digest
    monkeypatch.setattr(review, "RESULT_FILES", documents)
    return buyer, tmp_path, path


@pytest.mark.parametrize("ref", ["EP102-2020", "RFT No. EP102-2020", "ep102-2020"])
def test_cancelled_tender_rejects_existing_award_even_without_a_solicitation(conn, results_archive, ref):
    buyer, folder, _ = results_archive
    conn.execute(
        "INSERT INTO agency_award(buyer_id, native_ref, supplier_name_raw, source) VALUES (?, ?, 'Other', 'ep_board')",
        (buyer, ref),
    )
    before = conn.total_changes
    with pytest.raises(ValueError, match="Conflicting"):
        review.import_results(conn, folder)
    assert conn.total_changes == before


def test_high_voltage_results_survive_cancellation_without_an_award(conn, results_archive):
    _, tmp_path, path = results_archive
    pdf = path.read_bytes()
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="hash"):
        review.import_results(conn, tmp_path)
    assert not _rows(conn, "SELECT * FROM background_pdf")
    path.write_bytes(pdf)
    assert review.import_results(conn, tmp_path) == {"agency_solicitation": 1, "agency_bid": 3}
    assert review.import_results(conn, tmp_path) == {"agency_solicitation": 0, "agency_bid": 0}
    assert not _rows(conn, "SELECT * FROM agency_award")
    assert _rows(conn, "SELECT native_ref,status,closing_date FROM agency_solicitation") == [
        ("EP102-2020", "cancelled", "2020-04-01")
    ]
    assert _rows(conn, "SELECT bidder_name_raw,bid_price_numeric,hst_basis FROM agency_bid ORDER BY 1") == [
        ("Ainsworth Power Systems", 1726244, None),
        ("KPC Power Electrical Ltd.", 1945874, None),
        ("W.S. Nicholls Construction Inc.", 983350, None),
    ]
    conn.execute("UPDATE agency_solicitation SET status='awarded'")
    with pytest.raises(ValueError, match="Conflicting"):
        review.import_results(conn, tmp_path)


def _walkway():
    source = Path(__file__).parent / "fixtures/agencies/zoo_ep_identity_holds_2026-10-30.json"
    record, = [row for row in json.loads(source.read_text()) if row["url"] == review.REPORTS[139154][0]]
    assert record["sha256"] == review.REPORTS[139154][1]
    return json.loads(record["result_json"])["contracts"]


def test_qualification_survives_replay_and_pending_or_changed_walkway_source(conn):
    seed_buyers(conn)
    contracts = _walkway()
    url = _cache(conn, 139154, *contracts)
    rows = """
        SELECT id,first_seen,bidder_name_raw,lot,result_stage,bid_price,bid_price_numeric,hst_basis,
               price_header,status,report_url FROM agency_bid ORDER BY lot
    """
    backfill_from_extraction(conn, "ep")
    held = _rows(conn, rows)
    assert [r[2:] for r in held] == [
        ("EllisDon Civil Limited", None, None, "$4,365,534", 4365534, "excluding",
         "Tender Price Received", "compliant", url),
        ("EllisDon Civil Limited", "Prequalification", "Prequalification passed", None, None, None,
         None, "not_stated", url),
    ]
    backfill_from_extraction(conn, "ep")
    assert _rows(conn, rows) == held
    conn.execute("UPDATE background_pdf SET sha256='changed' WHERE url=?", (url,))
    backfill_from_extraction(conn, "ep")
    assert _rows(conn, rows) == held
    db.mark_extracted(conn, "changed", EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    with pytest.raises(RuntimeError, match="Reviewed Exhibition Place report changed"):
        backfill_from_extraction(conn, "ep")
    assert _rows(conn, rows) == held
    assert _rows(conn, "SELECT DISTINCT award_date FROM agency_award") == [("2019-10-24",)]


@pytest.mark.parametrize("change", [
    "wrong_call", "extra_call", "no_tender", "extra_bid", "new_name", "price", "award", "invited", "status",
])
def test_changed_walkway_evidence_never_creates_a_qualification_or_sweeps_prior_rows(conn, change):
    seed_buyers(conn)
    contracts = _walkway()
    _cache(conn, 139154, *contracts)
    backfill_from_extraction(conn, "ep")
    held = _rows(conn, "SELECT * FROM agency_bid ORDER BY id")
    tender = contracts[0]
    bid, = tender["bids"]
    if change == "wrong_call":
        tender["reference"] = "EXP-19-085-98515"
    elif change == "extra_call":
        contracts.append(tender)
    elif change == "no_tender":
        contracts.pop(0)
    elif change == "extra_bid":
        tender["bids"].append(bid)
    elif change == "new_name":
        bid["supplier_name"] = "Other"
    elif change == "price":
        bid["amount_raw"] = "$0"
    elif change == "award":
        tender["awards"][0]["supplier_name"] = "Other"
    elif change == "invited":
        tender["invited_to_tender"] = ["Other"]
    else:
        bid["status"] = "non_compliant"
    conn.execute("UPDATE extraction_cache SET result_json=?", (json.dumps({"contracts": contracts}),))
    with pytest.raises(RuntimeError, match="2019.EP7.5"):
        backfill_from_extraction(conn, "ep")
    assert _rows(conn, "SELECT * FROM agency_bid ORDER BY id") == held


@pytest.mark.parametrize(("field", "value"), [
    ("declared_submissions", 1), ("declared_compliant", 2), ("stage", "single_stage"),
    ("closed_date", "2019-08-21"), ("posted_date", "2018-08-21"),
])
def test_rejects_incompatible_tender_counts_or_dates_before_assigning_a_stage(conn, field, value):
    seed_buyers(conn)
    contracts = _walkway()
    contracts[0][field] = value
    _cache(conn, 139154, *contracts)
    with pytest.raises(RuntimeError, match="2019.EP7.5"):
        backfill_from_extraction(conn, "ep")
    assert not _rows(conn, "SELECT * FROM agency_bid")


@pytest.mark.parametrize("damage", [
    lambda c: c.pop(1),
    lambda c: c.append(_contract("OTHER", "Other supplier", "$1")),
    lambda c: c[1].update(reference="EXP-19-085-98515"),
    lambda c: c[1]["awards"][0].update(amount_raw="$0"),
    lambda c: c[1]["awards"][0].update(supplier_name="Other"),
    lambda c: c[1].update(bids=c[0]["bids"]),
    lambda c: c[1]["awards"][0].update(value_confidential=True),
    lambda c: c[1].update(title="Unrelated design contract"),
    lambda c: c[0].pop("stage"),
    lambda c: c[0].pop("invited_to_tender"),
    lambda c: c[0].pop("declared_compliant"),
    lambda c: c[0].pop("declared_submissions"),
    lambda c: c[0].update(prequalified=["Other"]),
    lambda c: c[0]["awards"][0].update(value_confidential=True),
    lambda c: c[0]["bids"][0].pop("status"),
    lambda c: c[0]["bids"][0].update(amount_basis="including_HST"),
])
def test_partial_or_contradictory_walkway_response_protects_both_contracts(conn, damage):
    seed_buyers(conn)
    contracts = _walkway()
    _cache(conn, 139154, *contracts)
    backfill_from_extraction(conn, "ep")

    def facts():
        return [_rows(conn, f"SELECT * FROM {table} ORDER BY id")
                for table in ("agency_bid", "agency_award", "agency_solicitation")]

    prior = facts()
    assert len(prior[1]) == 2
    damage(contracts)
    conn.execute("UPDATE extraction_cache SET result_json=?", (json.dumps({"contracts": contracts}),))
    with pytest.raises(RuntimeError, match="2019.EP7.5"):
        backfill_from_extraction(conn, "ep")
    assert facts() == prior

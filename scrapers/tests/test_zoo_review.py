"""Board decision and bid schedule reconciliation through the ordinary Zoo backfill."""

from importlib import resources
import json
import tomllib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.store import db


_REVIEW = tomllib.loads(
    resources.files("toronto_bids.data").joinpath("zoo_review.toml").read_text(encoding="utf-8")
)
_DECISION = "https://secure.toronto.ca/council/agenda-item.do?item="


def cache(conn, key, *contracts, sha=None):
    year, number = key.split("/")
    url = f"https://www.toronto.ca/legdocs/mmis/{year}/zb/bgrd/backgroundfile-{number}.pdf"
    sha = sha or _REVIEW[key]["sha256"]
    conn.execute("INSERT INTO background_pdf(url, kind, sha256) VALUES (?, 'agency_board', ?)", (url, sha))
    db.mark_extracted(conn, sha, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    conn.commit()
    return url


def award(ref, supplier, amount=None):
    return {"reference": ref, "awards": [{"supplier_name": supplier, "amount_raw": amount}]}


def rows(conn, sql):
    return [tuple(row) for row in conn.execute(sql)]


def test_historical_confirmations_do_not_republish_awards_or_infer_bidders(conn):
    seed_buyers(conn)
    park = award("RFP #21 (2018-04)", "Precise ParkLink", "$307,149")
    park["bids"] = [{"supplier_name": "Royal Parking", "status": "disqualified"}]
    cache(conn, "2018/121842", park)
    cache(conn, "2018/122143", award("RFP 58 (2018-10)", "Zeidler Partnership Architects", "$350,075.00"))
    cache(conn, "2018/121943", award("RFQ #27 (2018-07)", "Tri-Unite Systems", "$410,563.00"))
    design = award(None, "Zeidler Partnership Architects")
    cache(conn, "2019/124291", design, award(None, "Precise ParkLink"),
          award(None, "Tri-Unite Systems Inc."), award(None, "DASD"),
          award(None, "Not stated"), {"bids": [{"supplier_name": "Not stated"}]})
    cache(conn, "2019/126705", dict(design, bids=[{"supplier_name": "Zeidler Partnership Architects"}]), {})
    before = rows(conn, "SELECT * FROM extraction_cache")
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT native_ref, award_amount, award_date FROM agency_award ORDER BY native_ref") == [
        ("RFP #21 (2018-04)", "$307,149", "2018-11-29"),
        ("RFP 58 (2018-10)", "$350,075.00", "2018-11-29"),
        ("RFQ #27 (2018-07)", "$410,563.00", "2018-11-29"),
    ]
    assert rows(conn, "SELECT bidder_name_raw, bid_price, status FROM agency_bid") == [
        ("Royal Parking", "$526,959", "disqualified")
    ]
    assert rows(conn, "SELECT * FROM extraction_cache") == before


def test_compass_contribution_is_not_a_price_and_alias_cleanup_respects_other_sources(conn):
    buyers = seed_buyers(conn)
    zoo = buyers["toronto-zoo"]
    cache(conn, "2019/138924", award("2014.ZB36.3", "Compass Group Canada Ltd.", "$3.0 million"))
    url = cache(conn, "2015/76755", {}, award(None, "Compass Group Canada", "$3.0 million"),
                award(None, "Consultant"), award(None, "Consultant 2"))
    refs = [url + f"#{i}" for i in range(1, 5)]
    conn.executemany(
        "INSERT INTO agency_solicitation(buyer_id, native_ref, source) VALUES (?, ?, ?)",
        [(zoo, ref, "zoo_board") for ref in refs] + [
            (buyers["trca"], refs[1], "zoo_board"), (zoo, "2014.ZB36.3", "other")
        ],
    )
    conn.execute("INSERT INTO agency_bid(buyer_id,native_ref,bidder_name_raw,source) VALUES (?,?, 'A','other')",
                 (zoo, refs[2]))
    conn.execute("INSERT INTO agency_award(buyer_id,native_ref,supplier_name_raw,source) VALUES (?,?, 'B','other')",
                 (zoo, refs[3]))
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT native_ref,award_amount,award_date,report_url FROM agency_award WHERE source='zoo_board'") == [
        ("RFP #40 (2014-10)", None, "2014-11-27", _DECISION + "2014.ZB36.3")
    ]
    assert set(rows(conn, "SELECT buyer_id,native_ref FROM agency_solicitation")) == {
        (buyers["trca"], refs[1]), (zoo, refs[0]), (zoo, refs[2]), (zoo, refs[3]),
        (zoo, "2014.ZB36.3"), (zoo, "RFP #40 (2014-10)"),
    }


def test_decision_carries_approved_ceiling_and_table_carries_all_submitted_prices(conn):
    seed_buyers(conn)
    cache(conn, "2024/247617", award("RFT 56", "KP Construction", "$900,000.00"))
    table = award("RFT 56", "KP Construction", "$487,603.00")
    table["bids"] = [
        {"supplier_name": "KP Construction", "amount_raw": "$487,603.00", "status": "compliant"},
        *[{"supplier_name": f"Other bidder {i}", "amount_raw": "$600,000"} for i in range(10)],
    ]
    url = cache(conn, "2024/247618", table)
    for _ in range(2):
        backfill_from_extraction(conn, "zoo")
        assert rows(conn, "SELECT native_ref,award_amount,award_date,report_url FROM agency_award") == [
            ("RFT 56", "$900,000.00", "2024-07-19", _DECISION + "2024.ZB11.4")
        ]
        assert rows(conn, "SELECT count(*),count(DISTINCT bidder_name_raw) FROM agency_bid") == [(11, 11)]
        assert rows(conn, "SELECT bid_price,hst_basis,price_header,report_url FROM agency_bid WHERE bidder_name_raw='KP Construction'") == [
            ("$487,603.00", "excluding", "TOTAL PRICE (Including Allowances, Excluding HST)", url)
        ]


def test_pending_staff_report_retains_decision_until_its_replacement_is_ready(conn):
    seed_buyers(conn)
    staff = cache(conn, "2024/247617", award("RFT 56", "KP Construction", "$900,000.00"))
    cache(conn, "2018/121943", award("RFQ #27 (2018-07)", "Tri-Unite Systems", "$410,563.00"))
    backfill_from_extraction(conn, "zoo")
    query = "SELECT id, first_seen, award_amount, report_url FROM agency_award WHERE native_ref='RFT 56'"
    before = rows(conn, query)
    assert before[0][2:] == ("$900,000.00", _DECISION + "2024.ZB11.4")

    conn.execute("UPDATE background_pdf SET sha256='replacement' WHERE url=?", (staff,))
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, query) == before
    assert rows(conn, "SELECT staff_report_url FROM agency_award WHERE native_ref='RFT 56'") == [(staff,)]

    db.mark_extracted(conn, "replacement", EXTRACTOR_VERSION, json.dumps({
        "contracts": [award("RFT 56", "KP Construction", "$910,000.00")],
    }))
    backfill_from_extraction(conn, "zoo")
    assert [r[2:] for r in rows(conn, query)] == [("$910,000.00", staff)]
    assert rows(conn, "SELECT staff_report_url FROM agency_award WHERE native_ref='RFT 56'") == [(None,)]


def test_report_and_schedule_reconcile_in_either_order_and_when_only_one_is_available(conn):
    seed_buyers(conn)
    table = award("RFQ-04", "Wesco Distribution Canada", "$531,362.00")
    table["bids"] = [{"supplier_name": str(i), "amount_raw": "$600,000"} for i in range(6)]
    cache(conn, "2026/284556", table)
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT DISTINCT native_ref FROM agency_bid") == [("RFQ-04",)]
    assert rows(conn, "SELECT * FROM agency_award") == []
    cache(conn, "2026/264838", award("RFS-08", "TWD Technologies"),
          award("RFQ 04", "Wesco Distribution Canada LP", "$531,362.00"))
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT native_ref FROM agency_solicitation ORDER BY native_ref") == [("RFQ 04",), ("RFS-08",)]
    assert rows(conn, "SELECT native_ref,count(*) FROM agency_bid GROUP BY native_ref") == [("RFQ 04", 6)]
    assert rows(conn, "SELECT native_ref,award_date FROM agency_award ORDER BY native_ref") == [
        ("RFQ 04", "2026-02-25"), ("RFS-08", "2025-01"),
    ]


def test_missing_schedule_retains_report_bids_and_changed_schedule_fails_before_rebuild(conn):
    seed_buyers(conn)
    report = award("RFT-42", "Imperial Fence, Inc.", "$1,639,615.00")
    report["bids"] = [{"supplier_name": "Imperial Fence, Inc.", "amount_raw": "$1,639,615.00"}]
    cache(conn, "2025/260182", report)
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT bidder_name_raw FROM agency_bid") == [("Imperial Fence, Inc.",)]
    cache(conn, "2025/260183", {"reference": "RFT-42", "bids": []})
    with pytest.raises(RuntimeError, match="bid schedule changed"):
        backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT bidder_name_raw FROM agency_bid") == [("Imperial Fence, Inc.",)]


def test_missing_final_report_keeps_existing_earlier_copy_but_conflicting_award_fails(conn):
    seed_buyers(conn)
    cache(conn, "2018/120507", award("RFQ #27 (2018-07)", "Tri-Unite Systems", "$410,563.00"))
    backfill_from_extraction(conn, "zoo")
    cache(conn, "2018/121943", award("RFQ #27 (2018-07)", "Tri-Unite Systems", "$14.00"))
    with pytest.raises(RuntimeError, match="2018.ZB24.4"):
        backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT award_amount FROM agency_award") == [("$410,563.00",)]


@pytest.mark.parametrize("update, alias, original, ref, supplier, amount", [
    ("2024/246019", "Rouge Valley Erosion Control - Buried Utilities Relocation Project",
     "2023/239180", "RFT-27", "Clearway Utilities Inc.", "$1,046,005.00"),
    ("2025/255700", None, "2024/247615", "RFT 70", "Pine Valley Corporation", "$1,874,416.70"),
])
def test_priced_update_survives_until_its_original_report_arrives(
    conn, update, alias, original, ref, supplier, amount,
):
    seed_buyers(conn)
    url = cache(conn, update, award(alias, supplier, amount))
    # Capital updates cannot establish submissions or turn contributions into prices.
    cache(conn, "2015/76755", {}, award(None, "Compass Group Canada", "$3.0 million"))
    cache(conn, "2019/126705", dict(award(None, "Zeidler Partnership Architects"),
                                  bids=[{"supplier_name": "Zeidler Partnership Architects"}]), {})
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT supplier_name_raw,award_amount,report_url FROM agency_award") == [
        (supplier, amount, url)
    ]
    assert not rows(conn, "SELECT * FROM agency_bid")
    primary = cache(conn, original, award(ref, supplier, amount))
    for _ in range(2):
        backfill_from_extraction(conn, "zoo")
        assert rows(conn, "SELECT native_ref FROM agency_solicitation") == [(ref,)]
        assert rows(conn, "SELECT native_ref,supplier_name_raw,award_amount FROM agency_award") == [
            (ref, supplier, amount)
        ]
    query = "SELECT id,native_ref,supplier_name_raw,award_amount,award_date,report_url,staff_report_url FROM agency_award"
    before = rows(conn, query)
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (primary,))
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, query) == before


def test_pending_schedule_retains_its_rows_without_falling_back_to_the_report_price(conn):
    seed_buyers(conn)
    report = award("RFT 56", "KP Construction", "$900,000.00")
    report["bids"] = [{"supplier_name": "KP Construction", "amount_raw": "$900,000.00"}]
    cache(conn, "2024/247617", report)
    table = {"reference": "RFT 56", "bids": [
        {"supplier_name": "KP Construction", "amount_raw": "$487,603.00"},
        *[{"supplier_name": f"Other bidder {i}", "amount_raw": "$600,000"} for i in range(10)],
    ]}
    schedule = cache(conn, "2024/247618", table)
    backfill_from_extraction(conn, "zoo")
    query = "SELECT id,native_ref,bidder_name_raw,bid_price,report_url FROM agency_bid ORDER BY id"
    before = rows(conn, query)
    assert len(before) == 11
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (schedule,))
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, query) == before


def test_unreviewed_cache_cannot_redirect_awards_or_change_fallback_indexes(conn):
    seed_buyers(conn)
    raw = dict(award(None, "Independent supplier"), award_report_url="https://example.test/not-a-decision")
    url = cache(conn, "2015/83357", award(None, "KPMG"), raw, award(None, "PWC"))
    changed = cache(conn, "2019/124291", raw, raw, sha="replacement-pdf")
    backfill_from_extraction(conn, "zoo")
    assert set(rows(conn, "SELECT native_ref,report_url FROM agency_award")) == {
        (url + "#2", url), (changed + "#1", changed), (changed + "#2", changed),
    }


def test_tiger_boardwalk_revisions_never_attach_to_savanna_walkway(conn):
    seed_buyers(conn)
    tdi = "TDI International Ag. Inc."
    esposito = "Esposito Bros. Construction Ltd"
    cache(conn, "2023/240153", {"reference": "RFT-30"}, award("RFQ-43", tdi, "$2,853,861.36"))
    cache(conn, "2024/244466", award("PO0100379", tdi, "$4,800,000.00"))
    later = cache(conn, "2025/253961", award("RFQ 43", tdi, "$2,853,861.36"))
    other = cache(conn, "2026/287827", dict(award("RFQ 43", esposito, "$327,295.20"), posted_date="2025-11-18"))
    conn.execute("""INSERT INTO agency_solicitation (buyer_id, native_ref, source, title, posted_date, status)
                    SELECT id, 'RFQ 43', 'zoo_board', 'Winter Accessibility - Tiger Boardwalk & Habitat Expansion Project',
                           '2025-11-18', 'awarded' FROM buyer WHERE slug='toronto-zoo'""")
    for _ in range(2):
        backfill_from_extraction(conn, "zoo")
        assert rows(conn, "SELECT native_ref, supplier_name_raw, award_amount, award_date FROM agency_award ORDER BY award_date") == [
            ("RFQ-43", tdi, "$2,853,861.36", "2023-10-23"),
            ("RFQ-43", tdi, "$4,800,000.00", "2024-03-28"),
            ("RFQ-43", tdi, "$5,521,708.18", "2025-04-04"),
            ("RFQ 43", esposito, "$249,774.57", "2025-12-08"),
            ("RFQ 43", esposito, "$327,295.20", "2026-06-22"),
        ]
        assert rows(conn, "SELECT report_url, staff_report_url FROM agency_award WHERE award_date='2025-04-04'") == [
            (_DECISION + "2025.ZB15.3", later),
        ]
        assert rows(conn, "SELECT report_url FROM agency_award WHERE award_date='2025-12-08'") == [(other,)]
        assert "Savanna" in rows(conn, "SELECT title FROM agency_solicitation WHERE native_ref='RFQ 43'")[0][0]
        assert not rows(conn, "SELECT * FROM agency_bid")


def test_zoo_2025_adjustments_distinguish_design_from_construction_budget(conn):
    seed_buyers(conn)
    design = "Coolearth Architecture Inc."
    cache(conn, "2025/257571", dict(award("PO0100644", design, "$311,252.50"), decision_date="2024-02-07"),
          dict(award("RFP38", design, "$585,000"), decision_date="2025-02-28"), {"reference": "unknown"})
    backfill_from_extraction(conn, "zoo")
    assert len(rows(conn, "SELECT * FROM agency_award")) == 2
    cache(conn, "2025/253273", award(None, "PCL Constructors Canada Inc.", "$75.0 million"),
          award(None, "Zeidler Architect", "$3,443,559.80"), award("RFP 68", "Twin Contracting Ltd", "$1,471,000.00"),
          award("RFP38", design, "$585,000.00"))
    for _ in range(2):
        backfill_from_extraction(conn, "zoo")
        assert rows(conn, "SELECT native_ref, award_amount, award_date FROM agency_award ORDER BY native_ref, award_date") == [
            ("RFP#02 (2019-04)", "$3,443,559.80", "2025-02-28"),
            ("RFP-68", "$1,471,000.00", "2025-02-28"),
            ("RFP38", "$311,252.50", "2024-02-07"),
            ("RFP38", "$585,000.00", "2025-02-28"),
        ]
        assert rows(conn, "SELECT DISTINCT report_url FROM agency_award WHERE award_date='2025-02-28'") == [
            (_DECISION + "2025.ZB14.5",),
        ]
        assert not rows(conn, "SELECT * FROM agency_bid")
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url LIKE '%-253273.pdf'")
    conn.execute("DELETE FROM agency_award WHERE award_amount='$585,000.00'")
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT COUNT(*) FROM agency_award") == [(4,)]
    assert rows(conn, "SELECT staff_report_url LIKE '%-257571.pdf' FROM agency_award "
                      "WHERE award_amount='$585,000.00'") == [(1,)]


@pytest.mark.parametrize("changed", [
    award("RFP38", "Coolearth Architecture Inc.", "$586,000"),
    award("RFP38", "A different contractor", "$585,000"),
    dict(award("RFP38", "Coolearth Architecture Inc.", "$585,000"),
         bids=[{"supplier_name": "A bidder"}]),
])
def test_zoo_recap_must_match_before_suppressing_it_with_the_earlier_vote(conn, changed):
    seed_buyers(conn)
    design = "Coolearth Architecture Inc."
    cache(conn, "2025/253273", award(None, "PCL Constructors Canada Inc.", "$75.0 million"),
          award(None, "Zeidler Architect", "$3,443,559.80"), award("RFP 68", "Twin Contracting Ltd", "$1,471,000.00"),
          award("RFP38", design, "$585,000.00"))
    backfill_from_extraction(conn, "zoo")
    before = rows(conn, "SELECT * FROM agency_award ORDER BY id")
    cache(conn, "2025/257571", award("PO0100644", design, "$311,252.50"), changed)
    with pytest.raises(RuntimeError, match="2025.ZB14.5"):
        backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT * FROM agency_award ORDER BY id") == before


def test_staff_date_does_not_establish_the_day_an_agreement_was_reached(conn):
    seed_buyers(conn)
    url = cache(conn, "2017/108053", dict(award(None, "EcoTrek Adventure Group"), decision_date="2017-10-18"))
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT supplier_name_raw,award_date,report_url FROM agency_award") == [
        ("EcoTrek Adventure Group", None, url),
    ]


def test_recommendation_alone_cannot_supply_the_energy_retrofit_decision(conn):
    seed_buyers(conn)
    suggestion = dict(award("RFP 18 (2018-03)", "Ecosystem Energy Services Inc."), decision_date="2019-01-28")
    cache(conn, "2019/124313", suggestion)
    backfill_from_extraction(conn, "zoo")
    assert not rows(conn, "SELECT * FROM agency_award")


def test_yearly_recap_and_project_cost_are_not_awards(conn):
    seed_buyers(conn)
    ref = "RFP 18 (2018-03)"
    firm = "Ecosystem Energy Services Inc."
    alias = "Ecosystems Energy Services Inc."
    url = cache(conn, "2019/126680", award(ref, firm))
    cache(conn, "2019/124313", dict(award(ref, firm), decision_date="2019-01-28"))
    cache(conn, "2021/167646", award(ref, alias, "$5,576,000"))
    cache(conn, "2021/173883", dict(award(ref, alias, "$4.7 million"),
                                     bids=[{"supplier_name": firm, "amount_raw": "$4.7 million"}]))
    cache(conn, "2022/223794", award(ref, alias))
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT supplier_name_raw, award_amount, award_date FROM agency_award") == [(firm, None, "2019-02-15")]
    assert rows(conn, "SELECT report_url,staff_report_url FROM agency_award") == [(_DECISION + "2019.ZB2.6", url)]
    assert rows(conn, "SELECT bidder_name_raw, bid_price FROM agency_bid") == [(firm, None)]


def test_joint_services_share_a_limit_but_not_a_supplier_or_bid(conn):
    seed_buyers(conn)
    ref = "RFP 09.2026.01"
    contract = award(ref, "BlackJet Inc. and TrueMedia", "$650,000.00")
    contract["bids"] = [{"supplier_name": name} for name in
                        ("BlackJet Inc.", "King Ursa", "Mackie Biernacki", "Mission Products and Media Inc.")]
    cache(conn, "2026/286162", contract)
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT supplier_name_raw,award_amount FROM agency_award ORDER BY 1") == [
        ("BlackJet Inc.", None), ("TrueMedia", None),
    ]
    assert rows(conn, "SELECT COUNT(*) FROM agency_bid") == [(4,)]
    assert not rows(conn, "SELECT * FROM agency_bid WHERE bidder_name_raw='TrueMedia'")
    assert "$650,000" in rows(conn, "SELECT title FROM agency_solicitation")[0][0]


def test_prior_holman_commitment_and_orphaned_spelling(conn):
    buyer = seed_buyers(conn)["toronto-zoo"]
    ref = "RFP-28"
    old, title = _REVIEW["2026/286133"]["old_keys"][0]
    conn.execute("INSERT INTO agency_solicitation(buyer_id, source, native_ref, title) VALUES (?, 'zoo_board', ?, ?)",
                 (buyer, old, title))
    staff = cache(conn, "2026/286133", award(ref, "Holman Exhibits Limited", "$570,298.22"))
    for _ in range(2):
        backfill_from_extraction(conn, "zoo")
        assert rows(conn, "SELECT native_ref FROM agency_solicitation") == [(ref,)]
        assert rows(conn, "SELECT award_date,award_amount,report_url FROM agency_award ORDER BY 1") == [
            ("2025-09", "$457,000.00", staff),
            ("2026-04-29", "$570,298.22", _DECISION + "2026.ZB21.4"),
        ]
        assert not rows(conn, "SELECT * FROM agency_bid")


def test_hold_sole_proposal_following_an_unnamed_authorization(conn):
    buyer = seed_buyers(conn)["toronto-zoo"]
    ref = "RFP 13 (2015-03-03)"
    conn.execute("INSERT INTO agency_solicitation(buyer_id, source, native_ref, status) VALUES (?, 'zoo_board', ?, 'awarded')",
                 (buyer, ref))
    entry = award(ref, "INDE AppShaker", "$108,000 plus HST")
    entry["bids"] = entry["awards"].copy()
    staff = cache(conn, "2015/78756", entry)
    conn.execute("INSERT INTO agency_award(buyer_id,native_ref,source,report_url) VALUES (?,?,'zoo_board',?)",
                 (buyer, ref, staff))
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT native_ref, bidder_name_raw, bid_price, hst_basis FROM agency_bid") == [
        ("RFP 13 (2015-03)", "INDE AppShaker", "$108,000 plus HST", "excluding"),
    ]
    assert not rows(conn, "SELECT * FROM agency_award")
    assert rows(conn, "SELECT status FROM agency_solicitation") == [(None,)]


def test_only_exact_unlinked_legacy_titles_can_be_retired(conn):
    buyer = seed_buyers(conn)["toronto-zoo"]
    keys = _REVIEW["2015/83357"]["old_keys"]
    conn.executemany("INSERT INTO agency_solicitation(buyer_id,source,native_ref,title) VALUES (?,'zoo_board',?,?)",
                     [(buyer, ref, title) for ref, title in keys])
    conn.execute("UPDATE agency_solicitation SET title='Other project' WHERE native_ref='RFP'")
    conn.execute("UPDATE agency_solicitation SET posted_date='2014-12-01' WHERE native_ref='unknown'")
    cache(conn, "2015/83357", award("unknown", "KPMG"), {}, award("unknown", "Other"))
    cache(conn, "2019/126680", award("RFP 18 (2018-03)", "Ecosystem Energy Services Inc."))
    backfill_from_extraction(conn, "zoo")
    assert len(rows(conn, "SELECT * FROM agency_solicitation")) == 3
    conn.execute("UPDATE agency_solicitation SET posted_date=NULL WHERE native_ref='unknown'")
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT native_ref FROM agency_solicitation ORDER BY 1") == [("RFP",), ("RFP 18 (2018-03)",)]


def _notice(conn, buyer, key):
    call = _REVIEW[key]["unnamed"]
    conn.execute(
        """INSERT INTO portal_listing(buyer_id,portal_url,native_ref,title,posted_date,closing_date,status,source)
           VALUES (?,?,?,?,?,?,?,'bids_tenders')""",
        (buyer, call["portal_url"], call["ref"], call["portal_title"], call["portal_posted_date"],
         call["portal_closing_date"], call["portal_status"]),
    )
    return call


def test_no_named_supplier_does_not_allow_reusing_a_linked_notice(conn):
    buyer = seed_buyers(conn)["toronto-zoo"]
    tiger = _notice(conn, buyer, "2023/240153")
    conn.execute("INSERT INTO agency_solicitation(buyer_id,native_ref,portal_url,source) "
                 "VALUES (?,'OTHER',?,'manual')", (buyer, tiger["portal_url"]))
    cache(conn, "2023/240153", {"reference": "RFT-30", "declared_submissions": 3},
          award("RFQ-43", "TDI International Ag. Inc.", "$2,853,861.36"))
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT native_ref FROM agency_solicitation WHERE portal_url IS NOT NULL") == [("OTHER",)]
    assert rows(conn, "SELECT portal_url FROM agency_solicitation WHERE native_ref='RFT-30'") == [(None,)]


@pytest.mark.parametrize("existing", [False, True])
def test_unnamed_calls_survive_empty_and_legacy_replays_without_borrowing_suppliers(conn, existing):
    buyer = seed_buyers(conn)["toronto-zoo"]
    tiger = _notice(conn, buyer, "2023/240153")
    light = _notice(conn, buyer, "2026/286247")
    conn.execute("""INSERT INTO portal_listing(buyer_id,portal_url,native_ref,title,status,source)
                    VALUES (?,?,'RFP-12','Red Panda design','Terminated','bids_tenders')""",
                 (buyer, light["other_notice_url"]))
    if existing:
        conn.executemany(
            """INSERT INTO agency_solicitation(buyer_id,source,native_ref,title,status)
               VALUES (?,'zoo_board',?,?,?)""",
            [(buyer, tiger["ref"], tiger["old_title"], None),
             (buyer, light["ref"], light["old_title"], "awarded")],
        )
    cache(conn, "2019/124335", {"reference": "2019 SPECIAL EXHIBIT"})
    cache(conn, "2020/146120", {"reference": "TZC T-57-2019-12", "declared_submissions": 4})
    cache(conn, "2023/240153", {"reference": "RFT-30", "declared_submissions": 3},
          award("RFQ-43", "TDI International Ag. Inc.", "$2,853,861.36"))
    cache(conn, "2025/259132", award("RFP 07.2025.02", "Zigong Lantern Culture Industry Group Co."))
    cache(conn, "2026/286247", {"reference": "RFP-12"}, award("RFP 07.2025.02", "Zigong Lantern Group"))
    raw = rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "zoo")
        assert rows(conn, """
            SELECT native_ref,title,posted_date,closing_date,portal_url,status FROM agency_solicitation
            WHERE native_ref NOT IN ('RFQ-43','RFP 07.2025.02') ORDER BY 1
        """) == [
            ("2019 SPECIAL EXHIBIT", "multi-year special exhibit at the Toronto Zoo", None, None, None, None),
            ("RFP-12", "Electrical Infrastructure Improvements for the Lantern Festival Project",
             None, None, light["portal_url"], "awarded"),
            ("RFT-30", "Tiger Boardwalk and Habitat Expansion Project", "2023-09-12", None,
             tiger["portal_url"], None),
            ("TZC T-57-2019-12", "Orangutan Outdoor Exhibit project", "2019-12-19", "2020-01-24", None, None),
        ]
        assert not rows(conn, "SELECT * FROM agency_bid")
        assert rows(conn, "SELECT native_ref, supplier_name_raw FROM agency_award ORDER BY 1") == [
            ("RFP 07.2025.02", "Zigong Lantern Culture Industry Group Co."),
            ("RFQ-43", "TDI International Ag. Inc."),
        ]
        assert rows(conn, "SELECT * FROM extraction_cache") == raw


def test_standalone_unnamed_call_requires_exact_archived_report(conn):
    seed_buyers(conn)
    cache(conn, "2019/124335", {"reference": "2019 SPECIAL EXHIBIT"}, sha="replacement")
    cache(conn, "2020/146120", {"reference": "TZC T-57-2019-12"})
    failed = cache(conn, "2026/286247", {"reference": "RFP-12"})
    conn.execute("UPDATE background_pdf SET http_status=404 WHERE url=?", (failed,))
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT native_ref FROM agency_solicitation") == [("TZC T-57-2019-12",)]


def test_only_the_reviewed_reference_and_immutable_report_lose_unsupported_supplier_claims(conn):
    seed_buyers(conn)
    light = dict(award("RFP-12", "Zigong Lantern Group"), bids=[{"supplier_name": "Zigong Lantern Group"}])
    cache(conn, "2026/286247", light, award("An unrelated call", "Another firm"))
    cache(conn, "2023/240153", award("RFT-30", "TDI International Ag. Inc."),
          award("RFQ-43", "TDI International Ag. Inc.", "$2,853,861.36"))
    cache(conn, "2019/124335", award("2019 SPECIAL EXHIBIT", "Not stated", "$5,000,000"))
    cache(conn, "2020/146120", award("TZC T-57-2019-12", "Unnamed contractor", "$10,500,000"))
    before = rows(conn, "SELECT * FROM extraction_cache")
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT native_ref, supplier_name_raw FROM agency_award ORDER BY 1") == [
        ("AN UNRELATED CALL", "Another firm"), ("RFQ-43", "TDI International Ag. Inc."),
    ]
    assert not rows(conn, "SELECT * FROM agency_bid")
    assert rows(conn, "SELECT count(*) FROM agency_solicitation") == [(6,)]
    assert rows(conn, "SELECT * FROM extraction_cache") == before

    conn.execute("UPDATE background_pdf SET sha256='revised' WHERE url LIKE '%/backgroundfile-286247.pdf'")
    db.mark_extracted(conn, "revised", EXTRACTOR_VERSION, json.dumps({
        "contracts": [award("RFP-12", "Newly disclosed supplier")],
    }))
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT supplier_name_raw FROM agency_award WHERE native_ref='RFP-12'") == [
        ("Newly disclosed supplier",),
    ]


@pytest.mark.parametrize("change", [
    "title='Red Panda design'", "source='other'", "portal_url='other'", "status='Terminated'",
    "posted_date=NULL", "closing_date=NULL", "buyer_label='other'", "duplicate",
])
def test_electrical_call_keeps_the_board_title_without_an_exact_unique_notice(conn, change):
    buyer = seed_buyers(conn)["toronto-zoo"]
    _notice(conn, buyer, "2026/286247")
    if change == "duplicate":
        conn.execute("INSERT INTO portal_listing(buyer_id,portal_url,native_ref) VALUES (?,'new','RFP-12')",
                     (buyer,))
    else:
        conn.execute(f"UPDATE portal_listing SET {change}")
    cache(conn, "2026/286247", {"reference": "RFP-12"})
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT title,portal_url,status FROM agency_solicitation") == [
        ("Electrical Infrastructure Improvements for the Lantern Festival Project", None, None),
    ]


@pytest.mark.parametrize("change", [
    "title='Another project'", "portal_url='already linked'", "closing_date='2024-01-01'",
    "source='other'", "status='cancelled'", "named",
])
def test_existing_or_later_named_evidence_protects_a_reused_reference(conn, change):
    buyer = seed_buyers(conn)["toronto-zoo"]
    light = _notice(conn, buyer, "2026/286247")
    cache(conn, "2026/286247", {"reference": "RFP-12"})
    cache(conn, "2019/124335", {"reference": "2019 SPECIAL EXHIBIT"})
    conn.execute("""INSERT INTO agency_solicitation(buyer_id,source,native_ref,title)
                    VALUES (?,'zoo_board','RFP-12',?)""", (buyer, light["old_title"]))
    if change == "named":
        cache(conn, "2026/292222", award("RFP-12", "Subsequent public supplier"), sha="new-report")
    else:
        conn.execute(f"UPDATE agency_solicitation SET {change}")
    query = "SELECT title,source,portal_url,closing_date FROM agency_solicitation WHERE native_ref='RFP-12'"
    before = rows(conn, query)
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, query) == before
    if change == "named":
        assert rows(conn, "SELECT supplier_name_raw FROM agency_award") == [("Subsequent public supplier",)]


def test_wayfinding_bulk_and_partial_prices_are_alternatives_under_one_call(conn):
    buyer = seed_buyers(conn)["toronto-zoo"]
    ref = "RFT 47 (2018-10)"
    entry = award(ref, "Atec Signs Inc.", "$491,997.00")
    entry["bids"] = [
        {"supplier_name": "Provincial Sign Systems", "status": "no_bid"},
        {"supplier_name": "WSI Sign", "status": "no_bid"},
        {"supplier_name": "Atec Signs", "amount_raw": "$2,125,611.20", "status": "compliant"},
        {"supplier_name": "Knight Signs", "amount_raw": "$2,517,629.00", "status": "compliant"},
        {"supplier_name": "Zip Signs", "amount_raw": "$2,972,025.00", "status": "compliant"},
        {"supplier_name": "Steel Art Signs", "amount_raw": "$3,488,143.70", "status": "compliant"},
    ]
    earlier = cache(conn, "2019/124312", entry)
    conn.execute("INSERT INTO agency_solicitation (buyer_id, native_ref, title, source) VALUES (?,?,?,'zoo_board')",
                 (buyer, ref, _REVIEW["2019/126679"]["old_title"]))
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT DISTINCT report_url FROM agency_bid") == [(earlier,)]
    assert rows(conn, "SELECT * FROM agency_award") == []

    final = cache(conn, "2019/126679", entry)
    for _ in range(2):
        backfill_from_extraction(conn, "zoo")
        assert rows(conn, "SELECT native_ref,title FROM agency_solicitation") == [
            (ref, "Wayfinding Fabrication & Installation"),
        ]
        assert rows(conn, "SELECT DISTINCT report_url FROM agency_bid") == [(final,)]
        assert rows(conn, "SELECT status,COUNT(*),COUNT(bid_price) FROM agency_bid GROUP BY 1 ORDER BY 1") == [
            ("compliant", 8, 8), ("no_bid", 2, 0),
        ]
        assert rows(conn, """
            SELECT lot,bid_price,hst_basis FROM agency_bid WHERE bidder_name_raw='Atec Signs' ORDER BY lot
        """) == [("Full tender", "$2,125,611.20", None), ("Partial tender", "$491,997.00", None)]
        assert rows(conn, "SELECT award_amount,award_date,report_url FROM agency_award") == [
            ("$491,997.00", "2019-02-15", _DECISION + "2019.ZB2.5"),
        ]
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (final,))
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT report_url,COUNT(*) FROM agency_bid GROUP BY 1") == [(final, 10)]


@pytest.mark.parametrize("key, ref, name, prices, total, count, unpriced", [
    ("2023/239178", "RFT-17", "Provincial", [("Base work", "$771,300"), ("Recommended extras", "$390,150")],
     "$1,161,450", 12, 0),
    ("2023/240009", "RFT-39", "Norfield",
     [("Canadian Domain Zoomobile washroom", "$298,220.05"), ("Simba washroom", "$344,553.00")],
     "$642,773.05", 10, 3),
    ("2024/249991", "RFT-80", "West Metro",
     [("Exhibit Design Shop", "$359,300.00"), ("Paint Shop", "$346,800.00"), ("Welding Shop", "$865,500.00")],
     "$1,571,600.0", 27, 0),
])
def test_component_schedules_replace_bulk_totals_once(conn, key, ref, name, prices, total, count, unpriced):
    buyer = seed_buyers(conn)["toronto-zoo"]
    doc = _REVIEW[key]
    bids = [{"supplier_name": row[0], "amount_raw": row[-1], "status": "compliant"} for row in doc["prices"]]
    bids.extend({"supplier_name": n, "status": "non_compliant"} for n in doc.get("non_compliant", []))
    schedule = {"reference": ref, "bids": bids}
    url = cache(conn, key, schedule)
    conn.execute("""
        INSERT INTO agency_bid (buyer_id,native_ref,bidder_name_raw,bid_price,source,report_url)
        VALUES (?,?,?,?,'zoo_board',?)
    """, (buyer, ref, name, total, url))
    report = _REVIEW[doc["table_for"]]
    staff = award(ref, *report["award"])
    staff["bids"] = [{"supplier_name": name, "amount_raw": total}]
    cache(conn, doc["table_for"], staff)
    for _ in range(2):
        backfill_from_extraction(conn, "zoo")
        assert rows(conn, "SELECT COUNT(*), COUNT(bid_price_numeric), COUNT(DISTINCT bidder_name_raw) FROM agency_bid") == [
            (count + unpriced, count, doc["count"]),
        ]
        assert rows(conn, "SELECT COUNT(*) FROM agency_bid WHERE status='non_compliant' AND lot IS NULL") == [
            (unpriced,),
        ]
        assert rows(conn, "SELECT DISTINCT report_url,hst_basis FROM agency_bid WHERE bid_price IS NOT NULL") == [
            (url, "excluding"),
        ]
        assert rows(conn, "SELECT DISTINCT result_stage FROM agency_bid WHERE bid_price IS NOT NULL") == [
            (doc["price_stage"],),
        ]
        assert [tuple(r) for r in conn.execute("""
            SELECT lot,bid_price FROM agency_bid WHERE bidder_name_raw=? ORDER BY lot
        """, (name,))] == prices
        assert rows(conn, "SELECT native_ref,award_amount FROM agency_award") == [(ref, report["award"][1])]
    before = rows(conn, "SELECT * FROM agency_bid")
    bids[0]["amount_raw"] = "$11"
    db.mark_extracted(conn, doc["sha256"], EXTRACTOR_VERSION, json.dumps({"contracts": [schedule]}))
    with pytest.raises(RuntimeError, match="bid prices changed"):
        backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT * FROM agency_bid") == before


def test_three_confirmed_roof_awards_exclude_subtotals_and_keep_bulk_bids(conn):
    seed_buyers(conn)
    entry = award("TZC T 39-2020-10", "Provincial Roofing", "$313,558.05")
    entry["bids"] = [{"supplier_name": "Triumph", "amount_raw": "$776,030.00"}]
    staff = cache(conn, "2021/165225", entry)
    for _ in range(2):
        backfill_from_extraction(conn, "zoo")
        assert rows(conn, "SELECT lot,bid_price FROM agency_bid") == [(None, "$776,030.00")]
        assert rows(conn, """
            SELECT lot,award_amount,award_date,report_url,staff_report_url FROM agency_award ORDER BY lot
        """) == [
            ("Canopy Classroom roof", "$94,699.65", None, staff, None),
            ("Education roof", "$356,622.35", "2021-03", staff, None),
            ("Giraffe House roof", "$313,558.05", "2021-04-13", _DECISION + "2021.ZB15.4", staff),
        ]
        assert rows(conn, "SELECT ROUND(SUM(award_amount_numeric),2) FROM agency_award") == [(764880.05,)]


def test_consultant_contracts_have_no_inferred_prices_or_submission_rows(conn):
    buyer = seed_buyers(conn)["toronto-zoo"]
    study = cache(conn, "2017/101530", award(None, "Diamond Schmidt Architects Inc."))
    conn.execute("INSERT INTO agency_solicitation (buyer_id,native_ref,source) VALUES (?,?,'zoo_board')",
                 (buyer, study))
    master = cache(conn, "2022/198938")
    for _ in range(2):
        backfill_from_extraction(conn, "zoo")
        assert rows(conn, "SELECT native_ref FROM agency_solicitation ORDER BY 1") == [
            ("RFP 07 (2015-01)",), (master,),
        ]
        assert rows(conn, """
            SELECT native_ref,supplier_name_raw,award_amount,award_date,report_url FROM agency_award ORDER BY 1
        """) == [
            ("RFP 07 (2015-01)", "Diamond Schmidt Architects Inc.", None, None, study),
            (master, "Mandaworks", None, "2020-09", master),
        ]
        assert rows(conn, "SELECT * FROM agency_bid") == []
    db.mark_extracted(conn, _REVIEW["2022/198938"]["sha256"], EXTRACTOR_VERSION,
                      json.dumps({"contracts": [award(None, "Another firm")]}))
    with pytest.raises(RuntimeError, match="master plan"):
        backfill_from_extraction(conn, "zoo")


def _savanna_table():
    return {"reference": "RFP-23", "bids": [
        {"supplier_name": "DSAI", "amount_raw": "$3,604,205.00", "status": "compliant"},
        {"supplier_name": "RDH", "status": "disqualified"},
        {"supplier_name": "Stantec", "amount_raw": "$3,439,913.00", "status": "compliant"},
        {"supplier_name": "Zeidler", "status": "disqualified"},
    ]}


@pytest.mark.parametrize("first", ["staff", "schedule"])
def test_savanna_final_compliance_requires_both_reports_and_keeps_the_priced_bid(conn, first):
    seed_buyers(conn)
    report = award("RFP-23", "Stantec Architecture Ltd.", "$3,439,913")
    report["bids"] = [dict(report["awards"][0], status="compliant")]
    if first == "staff":
        staff = cache(conn, "2024/244292", report)
        backfill_from_extraction(conn, "zoo")
        assert rows(conn, "SELECT bidder_name_raw FROM agency_bid") == [("Stantec Architecture Ltd.",)]
        schedule = cache(conn, "2024/244293", _savanna_table())
    else:
        schedule = cache(conn, "2024/244293", _savanna_table())
        backfill_from_extraction(conn, "zoo")
        assert rows(conn, "SELECT status FROM agency_bid WHERE bidder_name_raw='DSAI'") == [("compliant",)]
        assert not rows(conn, "SELECT * FROM agency_award")
        staff = cache(conn, "2024/244292", report)

    raw = rows(conn, "SELECT * FROM extraction_cache")
    backfill_from_extraction(conn, "zoo")
    query = """SELECT id, first_seen, bidder_name_raw, bid_price, status, hst_basis, report_url
               FROM agency_bid ORDER BY bidder_name_raw"""
    final = rows(conn, query)
    assert [r[2:] for r in final] == [
        ("DSAI", "$3,604,205.00", "non_compliant", None, schedule),
        ("RDH", None, "disqualified", None, schedule),
        ("Stantec", "$3,439,913.00", "compliant", None, schedule),
        ("Zeidler", None, "disqualified", None, schedule),
    ]
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?",
                 (staff if first == "staff" else schedule,))
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, query) == final
    assert rows(conn, "SELECT supplier_name_raw,award_amount,report_url,staff_report_url FROM agency_award") == [
        ("Stantec Architecture Ltd.", "$3,439,913", _DECISION + "2024.ZB9.3", staff),
    ]
    assert rows(conn, "SELECT * FROM extraction_cache") == raw


@pytest.mark.parametrize("change", [
    {"supplier_name": "Another firm"}, {"amount_raw": "$3,600,000"}, {"status": "disqualified"},
])
def test_changed_savanna_finalists_stop_before_replacing_the_staff_bid(conn, change):
    seed_buyers(conn)
    report = award("RFP-23", "Stantec Architecture Ltd.", "$3,439,913")
    report["bids"] = [dict(report["awards"][0], status="compliant")]
    cache(conn, "2024/244292", report)
    backfill_from_extraction(conn, "zoo")
    before = rows(conn, "SELECT * FROM agency_bid")
    schedule = _savanna_table()
    schedule["bids"][2].update(change)
    cache(conn, "2024/244293", schedule)
    with pytest.raises(RuntimeError, match="2024.ZB9.3"):
        backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT * FROM agency_bid") == before


@pytest.mark.parametrize("changed", ["staff", "schedule"])
def test_savanna_rejects_a_replacement_with_matching_extracted_values(conn, changed):
    seed_buyers(conn)
    cache(conn, "2024/244292", award("RFP-23", "Stantec Architecture Ltd.", "$3,439,913"),
          sha="revised" if changed == "staff" else None)
    cache(conn, "2024/244293", _savanna_table(), sha="revised" if changed == "schedule" else None)
    with pytest.raises(RuntimeError, match="Reviewed Zoo source changed"):
        backfill_from_extraction(conn, "zoo")
    assert not rows(conn, "SELECT * FROM agency_bid")


def test_orangutan_report_confirms_zeidler_but_low_scores_do_not_establish_noncompliance(conn):
    seed_buyers(conn)
    winner = "Zeidler Partnership Architects"
    report = award("RFP 58 (2018-10)", winner, "$350,075.00")
    report["bids"] = [
        {"supplier_name": "L.E. Glazer Architect Limited", "amount_raw": "$273,000", "status": "not_stated"},
        {"supplier_name": "WDM Architects P.A.", "amount_raw": "$607,602", "status": "not_stated"},
        {"supplier_name": winner, "amount_raw": "$350,075", "status": "not_stated"},
    ]
    cache(conn, "2018/122143", report)
    backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT bidder_name_raw, bid_price, status FROM agency_bid ORDER BY 1") == [
        ("L.E. Glazer Architect Limited", "$273,000", "not_stated"),
        ("WDM Architects P.A.", "$607,602", "not_stated"),
        (winner, "$350,075", "compliant"),
    ]


def test_zoomobile_original_call_has_no_named_bid_and_only_the_reissue_was_awarded(conn):
    seed_buyers(conn)
    first, second = "RFP 03 (2018-02)", "RFP #03 (2018-10)"
    original = {"reference": first, "declared_submissions": 1,
                "bids": [{"supplier_name": "Not stated", "status": "disqualified"}]}
    reissue = award(second, "TDI Production Services", "$1,993,500")
    reissue["bids"] = [
        {"supplier_name": "TDI Production Services", "amount_raw": "$473,800*", "status": "compliant"},
        {"supplier_name": "Speciality Vehicles", "amount_raw": "$540,970", "status": "non_compliant"},
    ]
    cache(conn, "2019/126678", original, reissue)
    for _ in range(2):
        backfill_from_extraction(conn, "zoo")
        assert rows(conn, """
            SELECT native_ref, title, posted_date, closing_date, status, portal_url
            FROM agency_solicitation ORDER BY native_ref
        """) == [
            (second, None, None, None, "awarded", None),
            (first, "Winterized People Mover (Zoomobile)", "2018-03-23", None, None, None),
        ]
        assert rows(conn, "SELECT native_ref,bidder_name_raw,bid_price FROM agency_bid ORDER BY 2") == [
            (second, "Speciality Vehicles", "$540,970"), (second, "TDI Production Services", "$473,800*"),
        ]
        assert rows(conn, "SELECT native_ref,award_amount,award_date FROM agency_award") == [
            (second, "$1,993,500", "2019-02-15"),
        ]


_FUNDRAISING = "https://www.toronto.ca/legdocs/mmis/2016/zb/bgrd/backgroundfile-93485.pdf"
_LIVECAM = "https://www.toronto.ca/legdocs/mmis/2022/zb/bgrd/backgroundfile-199184.pdf"
_BOYDEN = "200769adcc798fa02ee9820ac9e78b3f07b439c6cb9b673bc8cea63165255ca3"
_BRIZICAM = "defb5df1fb5773dce4e74821e09f5a867ba6a4862655a0648273dee3a823169a"


def test_prior_rfp_selections_survive_board_replay_before_and_after_extraction(conn):
    seed_buyers(conn)
    conn.executemany("INSERT INTO background_pdf(url, kind, sha256) VALUES (?, 'agency_board', ?)",
                     [(_FUNDRAISING, _BOYDEN), (_LIVECAM, _BRIZICAM)])
    stats = backfill_from_extraction(conn, "zoo")
    assert stats["docs_processed"] == stats["awards_written"] == 2
    assert not rows(conn, "SELECT * FROM extraction_cache")
    query = """SELECT id,first_seen,native_ref,supplier_name_raw,award_amount,award_date,report_url,staff_report_url
               FROM agency_award ORDER BY supplier_name_raw"""
    before = rows(conn, query)
    assert [r[2:] for r in before] == [
        (_FUNDRAISING, "Boyden Ltd.", None, None, _FUNDRAISING, None),
        (_LIVECAM, "Brizicam", None, None, _LIVECAM, None),
    ]
    assert rows(conn, """
        SELECT native_ref,posted_date,closing_date,status,portal_url FROM agency_solicitation ORDER BY 1
    """) == [(_FUNDRAISING, None, None, "awarded", None), (_LIVECAM, None, None, "awarded", None)]
    db.mark_extracted(conn, _BOYDEN, EXTRACTOR_VERSION, json.dumps({"contracts": []}))
    db.mark_extracted(conn, _BRIZICAM, EXTRACTOR_VERSION, json.dumps({"contracts": [award(None, "Brizicam")]}))
    raw = rows(conn, "SELECT * FROM extraction_cache")
    stats = backfill_from_extraction(conn, "zoo")
    assert stats["docs_processed"] == stats["awards_written"] == 2
    assert rows(conn, query) == before
    assert not rows(conn, "SELECT * FROM agency_bid")
    assert rows(conn, "SELECT * FROM extraction_cache") == raw


@pytest.mark.parametrize("change", [
    "sha256='changed'", "kind='other'", "http_status=404", "url=replace(url,'93485','93486')",
])
def test_prior_selection_requires_a_successful_exact_board_report(conn, change):
    seed_buyers(conn)
    conn.execute("INSERT INTO background_pdf(url, kind, sha256) VALUES (?, 'agency_board', ?)",
                 (_FUNDRAISING, _BOYDEN))
    conn.execute(f"UPDATE background_pdf SET {change}")
    assert backfill_from_extraction(conn, "zoo")["docs_processed"] == 0
    assert not rows(conn, "SELECT * FROM agency_award")


def test_pending_historical_replacement_keeps_the_selection_until_new_evidence_arrives(conn):
    seed_buyers(conn)
    conn.executemany("INSERT INTO background_pdf(url, kind, sha256) VALUES (?, 'agency_board', ?)",
                     [(_FUNDRAISING, _BOYDEN), (_LIVECAM, _BRIZICAM)])
    backfill_from_extraction(conn, "zoo")
    query = "SELECT id,first_seen,supplier_name_raw,award_amount FROM agency_award ORDER BY supplier_name_raw"
    before = rows(conn, query)
    conn.execute("UPDATE background_pdf SET sha256='revised' WHERE url=?", (_LIVECAM,))
    assert backfill_from_extraction(conn, "zoo")["docs_processed"] == 1
    assert rows(conn, query) == before
    db.mark_extracted(conn, "revised", EXTRACTOR_VERSION, json.dumps({
        "contracts": [award("New reference", "Updated supplier", "$1,500")],
    }))
    backfill_from_extraction(conn, "zoo")
    assert [r[2:] for r in rows(conn, query)] == [("Boyden Ltd.", None), ("Updated supplier", "$1,500")]


@pytest.mark.parametrize("contract", [
    award(None, "Different supplier"), award(None, "Boyden Ltd.", "$100"),
    dict(award(None, "Boyden Ltd."), bids=[{"supplier_name": "Another bidder"}]),
])
def test_conflicting_extraction_cannot_overwrite_a_reviewed_historical_selection(conn, contract):
    seed_buyers(conn)
    conn.execute("INSERT INTO background_pdf(url, kind, sha256) VALUES (?, 'agency_board', ?)",
                 (_FUNDRAISING, _BOYDEN))
    backfill_from_extraction(conn, "zoo")
    before = rows(conn, "SELECT * FROM agency_award")
    db.mark_extracted(conn, _BOYDEN, EXTRACTOR_VERSION, json.dumps({"contracts": [contract]}))
    with pytest.raises(RuntimeError, match="2016/93485"):
        backfill_from_extraction(conn, "zoo")
    assert rows(conn, "SELECT * FROM agency_award") == before


def test_supplemental_selections_cannot_make_an_incomplete_extraction_cache_pass(conn):
    seed_buyers(conn)
    conn.execute("INSERT INTO background_pdf(url, kind, sha256) VALUES (?, 'agency_board', ?)",
                 (_FUNDRAISING, _BOYDEN))
    cache(conn, "2018/121943", award("RFQ #27 (2018-07)", "Tri-Unite Systems", "$410,563.00"))
    for number in ("100", "101"):
        url = f"https://www.toronto.ca/legdocs/mmis/2018/zb/bgrd/backgroundfile-{number}.pdf"
        conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?, 'agency_board', ?)", (url, number))
        db.mark_extracted(conn, number, "obsolete", json.dumps({"contracts": []}))
    with pytest.raises(RuntimeError, match="only 1 of 3"):
        backfill_from_extraction(conn, "zoo")
    assert not rows(conn, "SELECT * FROM agency_award")

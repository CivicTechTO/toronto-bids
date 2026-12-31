import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.linking.agency_portal import apply_reviewed_links, reviewed_links
from toronto_bids.models import AgencyAward, AgencySolicitation, BackgroundPdf, PortalListing
from toronto_bids.sources import tchc_review as review
from toronto_bids.store import db
from tests.helpers_tchc import include_site_selections


def _cache(conn, key, *, sha=None, reference=None, extra=None):
    item = review.REPORTS[key]
    url = review.BASE + item["file"]
    sha = sha or item["sha256"]
    original = {
        "reference": reference or item["reference"],
        "bids": [{"supplier_name": name} for name in item.get("bidders", [])],
        "awards": [{"supplier_name": "Unverified recommendation", "amount_raw": "$100"}],
        "award_report_url": "https://example.test/untrusted",
    }
    if key == "fire_bids":
        original.update(
            decision_date="2021-11-03", solicitation_type="RFP", stage="single_stage", declared_submissions=4,
            bids=[dict(supplier_name=name, status="not_stated") for name in item["bidders"]],
            awards=[dict(supplier_name=item["bidders"][i]) for i in (0, 2, 3)],
        )
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?,'agency_board',?)", (url, sha))
    db.mark_extracted(conn, sha, EXTRACTOR_VERSION, json.dumps({"contracts": [original] + (extra or [])}))
    return url


def _rows(conn, sql, params=()):
    return list(map(tuple, conn.execute(sql, params)))


def test_two_stage_calls_keep_named_submissions_and_only_the_final_award(conn):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    for key in ("fire_bids", "fire_recommendation", "appliance_bids", "appliance_award"):
        url = _cache(conn, key)
        if key != "fire_recommendation":  # VAC 21410/RFP 21125 already normalized to RFP 21125
            conn.execute("INSERT INTO agency_solicitation(buyer_id,native_ref,source) VALUES (?,?,'tchc_board')",
                         (buyer, url))
    conn.execute("INSERT INTO agency_solicitation(buyer_id,native_ref,source,status) "
                 "VALUES (?,'RFP 21125','tchc_board','awarded')", (buyer,))
    before = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT native_ref,status FROM agency_solicitation ORDER BY 1") == [
            ("RFP 21125", None), ("RFP 22278", "awarded"),
        ]
        assert _rows(conn, "SELECT native_ref,count(*),count(bid_price) FROM agency_bid GROUP BY 1 ORDER BY 1") == [
            ("RFP 21125", 20, 20), ("RFP 22278", 2, 0),
        ]
        assert _rows(conn, """
            SELECT lot, count(DISTINCT bidder_name_raw), count(DISTINCT bid_price_numeric) FROM agency_bid
            WHERE native_ref='RFP 21125' AND status='not_stated' AND hst_basis IS NULL
            GROUP BY lot ORDER BY lot
        """) == [
            ("Group 1, OU (G,H,I)", 4, 4), ("Group 2, OU (J,K,L,M)", 4, 4),
            ("Group 3, OU (C,D,E,F)", 4, 4), ("Group 4, Seniors East OU (A,N)", 4, 4),
            ("Group 5, Seniors West OU (B)", 4, 4),
        ]
        assert _rows(conn, """
            SELECT bidder_name_raw, min(bid_price_numeric), max(bid_price_numeric) FROM agency_bid
            WHERE native_ref='RFP 21125' GROUP BY bidder_name_raw ORDER BY bidder_name_raw
        """) == [
            ("Eurotech Safety Inc.", 2952254.27, 11756574.54),
            ("Greater Toronto Fire Protection", 3635623.31, 14884442.07),
            ("Oak Ridge Building Solutions Inc.", 2774615.61, 11704531.12),
            ("T.B.R. Mechanical/Electrical Inc.", 4111001.53, 16145214.11),
        ]
        assert _rows(conn, "SELECT DISTINCT result_stage FROM agency_bid ORDER BY 1") == [
            ("RFQ 21247, five groups",), ("RFQ 23145, compliant submissions",),
        ]
        awards = _rows(conn, "SELECT native_ref,supplier_name_raw,award_amount,value_confidential,"
                             "award_date,report_url FROM agency_award ORDER BY 2")
        assert len(awards) == 2
        assert all(ref == "RFP 22278" and amount is None and private == 1
                   and date == "2023-10-27" and link.endswith("#page=10")
                   for ref, _, amount, private, date, link in awards)
        assert _rows(conn, "SELECT * FROM extraction_cache") == before


@pytest.mark.parametrize("change", ["bids", "declared_submissions", "extra", "reference", "hash"])
def test_fire_matrix_requires_the_same_four_proponents_and_report(conn, change):
    seed_buyers(conn)
    url = _cache(conn, "fire_bids", sha="changed" if change == "hash" else None,
                 extra=[{}] if change == "extra" else None)
    if change not in ("hash", "extra"):
        payload = json.loads(conn.execute("SELECT result_json FROM extraction_cache").fetchone()[0])
        row = payload["contracts"][0]
        if change == "bids":
            row["bids"][1]["supplier_name"] = "Different firm"
        else:
            row[change] = 5 if change == "declared_submissions" else "RFP 21125"
        conn.execute("UPDATE extraction_cache SET result_json=?", (json.dumps(payload),))
    with pytest.raises(RuntimeError, match="TCHC"):
        backfill_from_extraction(conn, "tchc")
    assert not _rows(conn, "SELECT 1 FROM agency_bid WHERE report_url=?", (url,))


def test_temporary_direct_awards_are_separate_from_change_orders_and_shared_cap(conn):
    seed_buyers(conn)
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES "
                 "('https://torontohousing.ca/earlier.pdf','agency_board','original')")
    db.mark_extracted(conn, "original", EXTRACTOR_VERSION, json.dumps({"contracts": [{
        "reference": "RFP 18349", "decision_date": "2018-12-06",
        "awards": [{"supplier_name": "Greater Toronto Fire Protection"}, {"supplier_name": "Eurotech Safety Inc."}],
    }]}))
    for key in ("previous_roster", "eurotech", "greater_toronto", "oak_ridge", "eurotech_extension",
                "oak_extension", "eurotech_increase", "increase_recommendation"):
        _cache(conn, key)
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT native_ref,award_amount FROM agency_award "
                       "WHERE award_date='2022-03-30' ORDER BY 1") == [
        ("VAC 22167", "$323,408.00"), ("VAC 22168", None), ("VAC 22169", "$349,046.00"),
    ]
    assert _rows(conn, "SELECT award_date,count(*),count(award_amount) FROM agency_award "
                       "WHERE award_date<'2022-03-30' GROUP BY 1 ORDER BY 1") == [
        ("2018-12-06", 2, 0), ("2021-12-09", 3, 0),
    ]
    assert _rows(conn, "SELECT DISTINCT native_ref FROM agency_award WHERE award_date='2021-12-09'") == [
        (review.BASE + review.REPORTS["previous_roster"]["file"],)
    ]
    assert _rows(conn, "SELECT native_ref,award_amount,award_date FROM agency_award "
                       "WHERE award_date>'2022-03-30' ORDER BY 1,3") == [
        ("VAC 22167", "$3,239,161.94", "2022-04-25"),
        ("VAC 22167", "$3,950,000.00", "2022-12-08"),
        ("VAC 22167", "$1,200,000.00", "2023-10-27"),
        ("VAC 22168", "$821,141.69", "2022-04-25"),
        ("VAC 22169", "$4,367,287.55", "2022-04-25"),
        ("VAC 22169", "$6,040,000.00", "2022-12-08"),
    ]
    assert not _rows(conn, "SELECT * FROM agency_bid")


def _fire_history(conn, *, changed=False):
    doc = review.REPORTS["fire_history"]
    url = review.BASE + doc["file"]
    contracts = [
        dict(reference=ref, decision_date=date or None, solicitation_type="RFP", stage="single_stage",
             awards=[dict(supplier_name=name) for name in suppliers])
        for ref, date, suppliers in doc["original"]
    ]
    if changed:
        contracts[1]["awards"][0]["supplier_name"] = "Another supplier"
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?,'agency_board',?)", (url, doc["sha256"]))
    db.mark_extracted(conn, doc["sha256"], EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    return url


def test_fire_history_keeps_four_dated_vacs_apart_from_the_original_roster_and_retender(conn):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    url = _fire_history(conn)
    for key in ("fire_history", "eurotech", "greater_toronto"):
        repair = review.REPORTS[key]["title_repair"]
        conn.execute("INSERT INTO agency_solicitation(buyer_id,native_ref,title,source) VALUES (?,?,?,'tchc_board')",
                     (buyer, repair["reference"], repair["previous"][-1]))
        if key != "fire_history":
            _cache(conn, key)
    raw = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT native_ref,award_date,supplier_name_raw,award_amount,report_url "
                           "FROM agency_award WHERE staff_report_url=? AND native_ref LIKE 'VAC %' ORDER BY 1", (url,)) == [
            ("VAC 19193", "2019-06-05", "Tyco", "$563,086.86", url + "#page=4"),
            ("VAC 19547", "2019-10-04", "Eurotech Safety Inc.", "$55,543.80", url + "#page=5"),
            ("VAC 20399", "2020-09-18", "Eurotech Safety Inc.", "$190,950.60", url + "#page=5"),
            ("VAC 20400", "2020-09-18", "Eurotech Safety Inc.", "$42,886.00", url + "#page=5"),
        ]
        assert _rows(conn, "SELECT native_ref,count(*),count(award_amount) FROM agency_award "
                           "WHERE report_url=? GROUP BY 1 ORDER BY 1", (url,)) == [
            ("RFP 18349", 3, 0),
        ]
        assert _rows(conn, """
            SELECT lot,supplier_name_raw,award_amount,award_date,report_url,staff_report_url
            FROM agency_award WHERE native_ref='RFP 19390' ORDER BY 1
        """) == [
            (lot, "T.B.R. Mechanical/Electrical Inc.", amount, None, review.tchc_awards.url("2020") + "#page=3", url)
            for lot, amount in (
                ("Operating Unit F (VAC 19705)", "$1,989,277"),
                ("Operating Unit L (VAC 19706)", "$2,256,937"),
                ("Operating Unit M (VAC 19707)", "$1,851,641"),
            )
        ]
        assert not _rows(conn, "SELECT * FROM agency_bid")
        assert _rows(conn, "SELECT * FROM extraction_cache") == raw
        for key in ("fire_history", "eurotech", "greater_toronto"):
            repair = review.REPORTS[key]["title_repair"]
            assert _rows(conn, "SELECT title FROM agency_solicitation WHERE native_ref=?",
                         (repair["reference"],)) == [(repair["title"],)]
    conn.execute("UPDATE agency_solicitation SET title='Independent title' WHERE native_ref='VAC 22167'")
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT title FROM agency_solicitation WHERE native_ref='VAC 22167'") == [
        ("Independent title",),
    ]


def test_fire_history_with_a_changed_retender_cannot_add_direct_awards(conn):
    seed_buyers(conn)
    _fire_history(conn, changed=True)
    with pytest.raises(RuntimeError, match="Changed TCHC fire service purchase"):
        backfill_from_extraction(conn, "tchc")
    assert not _rows(conn, "SELECT * FROM agency_award")


@pytest.mark.parametrize("changes", [{"sha": "changed"}, {"reference": "RFP 55555"},
                                     {"extra": [{"reference": "RFP 99999"}]}])
def test_different_evidence_and_extra_contracts_keep_ordinary_handling(conn, changes):
    seed_buyers(conn)
    url = _cache(conn, "appliance_award", **changes)
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT supplier_name_raw,report_url FROM agency_award") == [
        ("Unverified recommendation", url)
    ]


def _purchase_cache(conn, key, *, change=None):
    doc = review.REPORTS[key]
    url = review.BASE + doc["file"]
    contracts = []
    for entry in doc.get("entries", [doc]):
        if "selected" in entry and "position" not in entry:
            contracts = [{} for _ in range(entry["count"])]
            continue
        observed = entry.get("observed") or review.REPORTS[entry["repeat"]]["observed"]
        awards = [{"supplier_name": name, "amount_raw": amount} for name, amount in observed]
        contract = dict(reference=entry.get("reference"), awards=awards)
        if "expected_title" in entry:
            contract.update(title=entry["expected_title"], solicitation_type=entry["kind"], stage="single_stage")
        if "reported" in entry:
            contract["decision_date"] = entry["reported"].isoformat()
        if key == "swansea":
            contracts = [{"awards": [a]} for a in awards]
        elif key == "swansea_recap":
            contracts = [dict(contract, decision_date="2022-09-29")]
        elif key in ("care", "care_committee"):
            contracts = [dict(contract, bids=[{"supplier_name": "Canadian Appliance Recycling Enterprise"}])]
        elif "position" in entry:
            contracts = [{} for _ in range(entry["count"])]
            contracts[entry["position"] - 1] = contract
            contracts[-1] = {"awards": [{"supplier_name": "Other purchase"}]}
        else:
            contracts.append(contract)
    for position, _, ref, kind, date, count, amount, names in doc.get("selected", []):
        amounts = amount if isinstance(amount, list) else [amount] * len(names)
        contracts[position - 1] = dict(
            reference=ref, solicitation_type=kind, stage="single_stage", decision_date=date,
            title=doc.get("allocation_titles", {}).get(str(position)),
            declared_submissions=count, bids=[],
            awards=[{"supplier_name": name, "amount_raw": value or None}
                    for name, value in zip(names, amounts, strict=True)],
        )
        if str(position) in doc.get("priced", {}):
            for a in contracts[position - 1]["awards"]:
                a.update(amount_basis="net_of_taxes", value_confidential=False)
        if "cached_bids" in doc:
            contracts[position - 1]["bids"] = [
                dict(a, status=doc["cached_bids"]) for a in contracts[position - 1]["awards"]
            ]
    for entry in doc.get("changes", []):
        ref, day, supplier, amount = entry["reported"]
        contracts[entry["slot"] - 1] = dict(
            reference=ref or None, title=entry["title"], solicitation_type="unknown", stage="single_stage",
            decision_body="Procurement Awards Committee", decision_date=day,
            awards=[dict(supplier_name=supplier, amount_raw=amount)],
        )
    if key == "pac_2021_q1":
        contracts[6] = dict(
            decision_date="2021-02-23", title="Change Order - Architectural Design Work (Tenant Service Hubs)",
            solicitation_type="unknown", stage="single_stage",
            awards=[dict(supplier_name="Architectural Counsel Inc.", amount_raw="$213,022.38")],
        )
        contracts[16] = dict(
            decision_date="2021-03-22", title="Change Order - Permit Liaison Work (Tenant Service Hubs)",
            solicitation_type="unknown", stage="single_stage",
            awards=[dict(supplier_name="Architectural Counsel Inc.", amount_raw="$6,000.00")],
        )
        for row in contracts[15]["awards"]:
            row["amount_raw"] = "Up to $2,250,000.00"
    if key == "pac_2022_q1":
        contracts[13]["decision_date"] = "2022-02-23"
        for slot, ref, supplier, price in [
            (11, "RFP 16297", "Pegasus Electric Company Ltd.", "$100,000.00"),
            (12, "RFP 16016", "Ambient Mechanical Ltd.", "$200,533.00"),
        ]:
            contracts[slot - 1] = dict(
                reference=ref, decision_date="2022-02-23", awards=[dict(supplier_name=supplier, amount_raw=price)],
            )
    if key == "pac_2021_q2":
        contracts[10] = dict(
            reference="Change Order", decision_date="2021-05-13",
            title="Replacement of Packaged Terminal Air Conditioners (PTAC) Units",
            solicitation_type="unknown", stage="single_stage",
            awards=[dict(supplier_name="Gordon R. Williams Corp.", amount_raw="$1,535,278.65")],
        )
    if key == "microsoft_pac":
        include_site_selections(contracts, doc)
        contracts[0] = dict(
            decision_date="2025-07-03", title="Preventive maintenance services and demand repairs for 18 elevators",
            solicitation_type="sole_source", stage="single_stage",
            awards=[dict(supplier_name="Schindler Elevator Canada", amount_raw="$1,073,099.00")],
        )
        calican = dict(supplier_name="Calican Ltd.", amount_raw="$6,629,309.94")
        contracts[18] = dict(reference="RFP 25057", decision_date="2025-08-28", declared_submissions=3,
                             solicitation_type="RFP", stage="single_stage", awards=[calican],
                             title="Construction topworks stage 3-4 for Lawrence Heights",
                             bids=[dict(calican, status="compliant")])
    if key == "pac_2021_q4":
        contracts[15]["decision_date"] = "2021-12-23"
    if change:
        change(contracts)
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?,'agency_board',?)", (url, doc["sha256"]))
    db.mark_extracted(conn, doc["sha256"], EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    return url


def test_pac_selected_vendors_have_prices_only_for_reviewed_individual_selections(conn):
    seed_buyers(conn)
    # Deliberately load Q4 ahead of Q3. Reversing database order cannot move an
    # award between reports or change either of the two shared amounts.
    reports = [_purchase_cache(conn, key) for key, doc in reversed(review.REPORTS.items()) if "selected" in doc]
    assert len(reports) == 14
    raw = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT count(*), count(DISTINCT native_ref), count(bid_price), count(hst_basis), "
                           "count(price_header) FROM agency_bid WHERE status='not_stated' "
                           "AND result_stage='Selected bid (Procurement Awards Committee)'") == [(137, 105, 110, 0, 110)]
        assert _rows(conn, "SELECT native_ref, bidder_name_raw, lot FROM agency_bid "
                           "WHERE native_ref IN ('RFP 23003','RFQ 25027-PP','RFP 25279-PP') ORDER BY 1,2") == [
            ("RFP 23003", "Firenza Plumbing & Heating Ltd.", None),
            ("RFP 25279-PP", "Joe Pace & Sonc Contracting Inc.", None),
            ("RFQ 25027-PP", "Bomben Plumbing and Heating Ltd.", None),
            ("RFQ 25027-PP", "LCD Mechanical Inc.", None),
            ("RFQ 25027-PP", "Vanguard Mechanical Inc.", None),
        ]
        assert _rows(conn, "SELECT native_ref,count(*),count(award_amount) FROM agency_award "
                           "WHERE native_ref IN ('RFP 24158-PP','RFQ 25027-PP','RFP 25093','RFP 25250') "
                           "GROUP BY 1 ORDER BY 1") == [
            ("RFP 24158-PP", 2, 0), ("RFP 25093", 2, 0), ("RFP 25250", 3, 0), ("RFQ 25027-PP", 3, 0),
        ]
        assert _rows(conn, "SELECT native_ref,count(*),count(award_amount) FROM agency_award "
                           "WHERE native_ref IN ('RFP 21291','RFQ 24057-PP','RFP 24007') GROUP BY 1 ORDER BY 1") == [
            ("RFP 21291", 2, 0), ("RFP 24007", 4, 0), ("RFQ 24057-PP", 3, 0),
        ]
        assert _rows(conn, "SELECT native_ref, bidder_name_raw FROM agency_bid WHERE native_ref IN "
                           "('20224-PP','RFQ 25084-PP') ORDER BY 1") == [
            ("20224-PP", "Joe Pace & Sons Contracting Inc."),
            ("RFQ 25084-PP", "Proteck Roofing & Sheet Metal Inc."),
        ]
        assert _rows(conn, "SELECT title FROM agency_solicitation WHERE native_ref='RFP 23262-PP'") == [
            ("Site Service Retrofit - 410 McCowan Road",),
        ]
        assert _rows(conn, "SELECT * FROM extraction_cache") == raw


def test_pac_separate_allocations_keep_each_price_and_leave_conflicting_dates_unscoped(conn):
    seed_buyers(conn)
    url = _purchase_cache(conn, "pac_2022_q2")
    _purchase_cache(conn, "pac_2023_q1")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT bidder_name_raw,bid_price,lot,report_url FROM agency_bid "
                           "WHERE native_ref='RFP 21127' ORDER BY 1,3") == [
            ("CW Manufacturing Ltd dba Custom Power Generation", "$922,501.60", "Group 2", url),
            ("GenWorx Power Systems Inc.", "$585,275.20", "Group 1", url),
            ("GenWorx Power Systems Inc.", "$551,187.00", "Group 3", url),
        ]
        assert _rows(conn, "SELECT supplier_name_raw,award_amount FROM agency_award "
                           "WHERE native_ref='RFP 21127' ORDER BY 1,2") == [
            ("CW Manufacturing Ltd dba Custom Power Generation", "$922,501.60"),
            ("GenWorx Power Systems Inc.", "$551,187.00"),
            ("GenWorx Power Systems Inc.", "$585,275.20"),
        ]
        assert _rows(conn, "SELECT native_ref,count(*) FROM agency_bid "
                           "WHERE native_ref IN ('RFP 21317','RFP 22343','RFQ 22291-PP') GROUP BY 1 ORDER BY 1") == [
            ("RFP 21317", 2), ("RFP 22343", 1), ("RFQ 22291-PP", 2),
        ]


def test_pac_individual_awards_in_one_cached_contract_keep_each_printed_amount(conn):
    seed_buyers(conn)
    _purchase_cache(conn, "pac_2022_q2")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        calls = "WHERE native_ref IN ('RFQ 22020','RFP 22018') ORDER BY 1,2"
        assert _rows(conn, "SELECT native_ref,bidder_name_raw,bid_price,lot FROM agency_bid " + calls + ",3") == [
            ("RFP 22018", "PPL Aquatic Fitness & Spa Group Inc.", "$1,654,315.90", None),
            ("RFP 22018", "Pro Line Pool & Spa Services (2661528 Ontario Inc.)", "$913,375.90", None),
            ("RFQ 22020", "965046 Ontario Inc. o/a Quality Allied Elevator", "$776,622.00", "31 Gilder Drive"),
            ("RFQ 22020", "965046 Ontario Inc. o/a Quality Allied Elevator", "$787,622.00", "10 Gordonridge Place"),
            ("RFQ 22020", "965046 Ontario Inc. o/a Quality Allied Elevator", "$819,172.00", "20 Falstaff Avenue"),
            ("RFQ 22020", "965046 Ontario Inc. o/a Quality Allied Elevator", "$836,522.00", "40 Teesdale Place"),
        ]
        assert _rows(conn, "SELECT native_ref,award_amount FROM agency_award " + calls) == [
            ("RFP 22018", "$1,654,315.90"), ("RFP 22018", "$913,375.90"),
            ("RFQ 22020", "$776,622.00"), ("RFQ 22020", "$787,622.00"),
            ("RFQ 22020", "$819,172.00"), ("RFQ 22020", "$836,522.00"),
        ]


def test_pac_itemized_approval_cannot_use_a_combined_or_missing_allocation(conn):
    seed_buyers(conn)
    _purchase_cache(conn, "pac_2022_q2", change=lambda cs: cs[2]["awards"].pop())
    with pytest.raises(RuntimeError, match="TCHC PAC"):
        backfill_from_extraction(conn, "tchc")
    assert not _rows(conn, "SELECT * FROM agency_bid")


@pytest.mark.parametrize("change", [
    lambda cs: cs[0].update(title="Another site"),
    lambda cs: cs[1].update(declared_submissions=7),
    lambda cs: cs[1].update(reference="RFQ 22292-PP"),
    lambda cs: cs[7].update(reference="RFQ 22291 PP"),
    lambda cs: cs[10].update(bids=[{"supplier_name": "Another firm"}]),
])
def test_changed_location_or_repeated_supplier_cannot_override_pac_evidence(conn, change):
    seed_buyers(conn)
    _purchase_cache(conn, "pac_2023_q1", change=change)
    with pytest.raises(RuntimeError, match="TCHC PAC"):
        backfill_from_extraction(conn, "tchc")
    assert not _rows(conn, "SELECT * FROM agency_bid")


def test_roof_repair_bids_share_one_call_across_different_quarters_and_locations(conn):
    seed_buyers(conn)
    recap = _purchase_cache(conn, "onx_recap")
    backfill_from_extraction(conn, "tchc")
    bids = ("SELECT bidder_name_raw,lot,bid_price,report_url FROM agency_bid "
            "WHERE native_ref='RFP 24017-PP' ORDER BY 1,2")
    october = ("Trinity Roofing Ltd.", "3181 Eglinton Avenue East", "$1,463,926.00", recap)
    assert _rows(conn, bids) == [october]
    summer = _purchase_cache(conn, "onx")
    expected = [
        ("Eileen Roofing Inc.", "120 Townhaven Place", "$704,780.00", summer),
        ("Nortex Roofing Ltd.", "12 Thorncliffe Park Drive", "$782,700.00", summer),
        ("Nortex Roofing Ltd.", "801 Mount Pleasant Road", "$644,798.40", summer),
        ("Trinity Roofing Ltd.", "1315 Neilson Road", "$692,378.00", summer),
        october,
    ]
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, bids) == expected
        assert _rows(conn, "SELECT supplier_name_raw,lot,award_amount,report_url FROM agency_award "
                           "WHERE native_ref='RFP 24017-PP' ORDER BY 1,2") == expected
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (summer,))
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, bids) == expected


@pytest.mark.parametrize("pending", ["onx", "onx_recap"])
def test_roof_repair_fallback_preserves_a_pending_bid_but_is_not_blocked_by_an_award(conn, pending):
    seed_buyers(conn)
    original = _purchase_cache(conn, pending)
    backfill_from_extraction(conn, "tchc")
    if pending == "onx":
        # An upgrade from the prior release can have the award alone.
        conn.execute("DELETE FROM agency_bid WHERE native_ref='RFP 24017-PP'")
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (original,))
    other = _purchase_cache(conn, "onx_recap" if pending == "onx" else "onx")
    expected_sources = [(other,)] if pending == "onx" else [(other,), (original,)]
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT report_url FROM agency_bid WHERE native_ref='RFP 24017-PP' "
                           "AND bidder_name_raw='Trinity Roofing Ltd.' ORDER BY lot") == expected_sources
        assert _rows(conn, "SELECT count(award_amount) FROM agency_award "
                           "WHERE native_ref='RFP 24017-PP'") == [(5,)]


@pytest.mark.parametrize("first,second", [("onx", "onx_recap"), ("onx_recap", "onx")])
def test_september_pac_joint_awards_keep_one_unpriced_result_across_reports(conn, first, second):
    seed_buyers(conn)
    original = _purchase_cache(conn, first)
    backfill_from_extraction(conn, "tchc")
    cols = "WHERE native_ref IN ('RFQ 24069-PP','RFQ 24072-PP') ORDER BY 2,3"

    def claims():
        return _rows(conn, "SELECT id,native_ref,supplier_name_raw,award_amount FROM agency_award " + cols)

    expected = claims()
    assert [row[1:] for row in expected] == [
        ("RFQ 24069-PP", "Capital Fire & Security Inc.", None),
        ("RFQ 24069-PP", "Paladin Technologies Inc.", None),
        ("RFQ 24072-PP", "ABC Security Access Systems", None),
        ("RFQ 24072-PP", "Paladin Technologies Inc.", None),
    ]
    other = _purchase_cache(conn, second)
    recap = other if second == "onx_recap" else original
    for pending in (False, True):
        if pending:
            conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (recap,))
        backfill_from_extraction(conn, "tchc")
        assert claims() == expected
        assert [row[1:] for row in _rows(conn, "SELECT id,native_ref,bidder_name_raw,bid_price FROM agency_bid "
                                        + cols)] == [row[1:] for row in expected]
        for table in ("agency_bid", "agency_award"):
            assert _rows(conn, f"SELECT DISTINCT report_url FROM {table} "
                               "WHERE native_ref IN ('RFQ 24069-PP','RFQ 24072-PP')") == [(recap,)]


@pytest.mark.parametrize("has_old_cache", [True, False])
def test_pending_q3_retires_only_proven_combined_annotations_with_a_current_replacement(conn, has_old_cache):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    original = _purchase_cache(conn, "onx")
    recap = _purchase_cache(conn, "onx_recap")
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (original,))
    if not has_old_cache:
        conn.execute("DELETE FROM extraction_cache WHERE sha256=?", (review.REPORTS["onx"]["sha256"],))
    for name, amount in [("Paladin Technologies Inc.:", "$932,505.85 (combined total for all selected vendors)"),
                         ("Capital Fire & Security Inc.", "$123")]:
        db.upsert_row(conn, AgencyAward(buyer, "RFQ 24069-PP", name, award_amount=amount,
                                      award_date="2024-09-03", source="tchc_board", report_url=original),
                      overwrite=False)
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        retained = _rows(conn, "SELECT award_amount FROM agency_award WHERE report_url=? "
                               "AND native_ref='RFQ 24069-PP' ORDER BY 1", (original,))
        assert retained == ([("$123",)] if has_old_cache else [
            ("$123",), ("$932,505.85 (combined total for all selected vendors)",),
        ])
        assert _rows(conn, "SELECT count(*),count(award_amount) FROM agency_award "
                           "WHERE native_ref='RFQ 24069-PP' AND report_url=?", (recap,)) == [(2, 0)]


@pytest.mark.parametrize("change", [
    lambda cs: cs.pop(),
    lambda cs: cs[0].update(solicitation_type="RFP"),
    lambda cs: cs[0].update(stage="prequalification_then_tender"),
    lambda cs: cs[0].update(declared_submissions=99),
    lambda cs: cs[0].update(reference="RFQ 20224-PP"),
    lambda cs: cs[0].update(decision_date="2020-12-31"),
    lambda cs: cs[0]["awards"][0].update(supplier_name="Different vendor"),
    lambda cs: cs[0]["awards"][0].update(amount_raw="$1"),
    lambda cs: cs[0].update(bids=[{"supplier_name": "New bidder"}]),
    lambda cs: cs[5].update(reference=cs[0]["reference"]),
])
def test_pac_review_does_not_mix_new_and_previously_reviewed_evidence(conn, change):
    seed_buyers(conn)
    _purchase_cache(conn, "pac_2020_q4", change=change)
    with pytest.raises(RuntimeError, match="TCHC PAC"):
        backfill_from_extraction(conn, "tchc")
    assert not _rows(conn, "SELECT * FROM agency_bid")


@pytest.mark.parametrize("key", ["swansea", "onx", "midnorthern_2023"])
def test_pending_report_keeps_its_awards_without_publishing_recap_again(conn, key):
    seed_buyers(conn)
    original = _purchase_cache(conn, key)
    _purchase_cache(conn, "midnorthern_committee_2023" if key == "midnorthern_2023" else key + "_recap")
    backfill_from_extraction(conn, "tchc")
    query = ("SELECT id,native_ref,supplier_name_raw,award_amount,award_date,report_url,staff_report_url "
             "FROM agency_award ORDER BY id")
    before = _rows(conn, query)
    assert before and any(original in row for row in before)
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (original,))
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, query) == before


@pytest.mark.parametrize("committee", [True, False])
def test_swansea_repeated_information_report_counts_only_seven_issued_awards(conn, committee):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    recap = _purchase_cache(conn, "swansea_recap")
    primary = _purchase_cache(conn, "swansea") if committee else recap
    if committee:
        conn.executemany("INSERT INTO agency_solicitation(buyer_id,native_ref,source) VALUES (?,?,'tchc_board')",
                         [(buyer, recap), (buyer, primary + "#8")])
    backfill_from_extraction(conn, "tchc")
    awards = _rows(conn, "SELECT supplier_name_raw,award_amount,award_date,report_url FROM agency_award")
    assert len(awards) == 7
    assert all(date is None and url == primary and "Christoffersen" not in name for name, _, date, url in awards)
    assert ("Safetech Environmental Limited & SDS", "$57,860.62", None, primary) in awards
    assert _rows(conn, "SELECT COUNT(*) FROM agency_solicitation") == [(7 if committee else 1,)]


@pytest.mark.parametrize("key, amount", [("swansea", "$57,860.62"), ("onx", "$85,948.52")])
def test_recap_fills_only_the_missing_award_in_a_pending_multi_contract_report(conn, key, amount):
    seed_buyers(conn)
    primary = _purchase_cache(conn, key)
    recap = _purchase_cache(conn, key + "_recap")
    backfill_from_extraction(conn, "tchc")
    query = "SELECT supplier_name_raw,award_amount FROM agency_award ORDER BY 1,2"
    initial = _rows(conn, query)
    assert conn.execute("DELETE FROM agency_award WHERE award_amount=?", (amount,)).rowcount == 1
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (primary,))
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, query) == initial
        assert conn.execute("SELECT report_url FROM agency_award WHERE award_amount=?", (amount,)).fetchone()[0] == recap


def test_appliance_changes_and_east_competition_have_separate_identities(conn):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    conn.execute("INSERT INTO agency_solicitation(buyer_id,native_ref,source,title) VALUES "
                 "(?,'RFP 20314','tchc_board',?)", (buyer,
                 "Eight-month contract extension (change order) for appliance supply and delivery, units west of "
                 "Yonge Street, with secondary vendor role for units east of Yonge Street"))
    keys = ("care", "care_committee", "appliance_changes", "midnorthern_2021", "midnorthern_committee_2021",
            "midnorthern_2022", "midnorthern_2023", "midnorthern_committee_2023")
    urls = {key: _purchase_cache(conn, key) for key in keys}
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT native_ref,award_amount,award_date FROM agency_award "
                       "WHERE supplier_name_raw LIKE 'The Brick%' ORDER BY 3") == [
        ("VAC 20492B", "$950,000", "2020-11-16"), ("VAC 21130", "$800,000.00", "2021-05-18"),
        ("VAC 21434", "$2,000,000", "2021-12-09"), ("VAC 22633", "$577,000.00", "2022-12-08"),
        ("TCHC:2023-39", "$501,019", "2023-06-27"),
    ]
    assert _rows(conn, "SELECT native_ref,award_amount FROM agency_award WHERE supplier_name_raw LIKE 'Appliance%'") == [
        (urls["appliance_changes"], "$800,000.00"),
    ]
    assert _rows(conn, "SELECT native_ref,bidder_name_raw FROM agency_bid") == [
        ("RFP 20314", "Canadian Appliance Recycling Enterprise"),
    ]
    assert _rows(conn, "SELECT supplier_name_raw,award_date,staff_report_url FROM agency_award "
                       "WHERE native_ref='RFP 20314'") == [
        ("Canadian Appliance Recycling Enterprise", "2021-06-15", urls["care"]),
    ]
    assert "East group" in conn.execute("SELECT title FROM agency_solicitation WHERE native_ref='RFP 20314'").fetchone()[0]


@pytest.mark.parametrize("has_reports", [True, False])
def test_pac_renewals_keep_report_positions_and_separate_joint_vendors(conn, has_reports):
    seed_buyers(conn)
    keys = ["microsoft_2022", "microsoft_pac", "invoice_committee", "invoice_board",
            "onx_recap", "niche", "niche_implementation"]
    if has_reports:
        keys.extend(["microsoft_2025", "onx"])
    urls = {key: _purchase_cache(conn, key) for key in keys}
    before = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        ms = _rows(conn, "SELECT native_ref,award_amount,award_date,staff_report_url FROM agency_award "
                         "WHERE supplier_name_raw='Microsoft Canada Inc.' ORDER BY 3")
        assert ms == ([("VAC 19488", "$1,314,372.24", None, None)] if has_reports else []) + [
            ("VAC 22525", "$4,084, 588.84", "2022-09-29", urls["microsoft_2022"]),
            ("BIFAC:2025-61", "$9,203,852.89", "2025-07-07", urls.get("microsoft_2025", urls["microsoft_pac"])),
        ]
        assert _rows(conn, "SELECT native_ref FROM agency_award WHERE award_amount='$85,948.52'") == [
            (urls["onx"] + "#25" if has_reports else urls["onx_recap"] + "#6",)
        ]
        assert _rows(conn, "SELECT native_ref,award_date,award_amount FROM agency_award "
                           "WHERE native_ref LIKE '%#16'") == [(urls["niche"] + "#16", "2025-11-06", None)] * 2
        assert _rows(conn, "SELECT native_ref,award_date,award_amount FROM agency_award "
                           "WHERE native_ref LIKE 'BIFAC:%' AND native_ref!='BIFAC:2025-61' ORDER BY 2") == [
            ("BIFAC:C2019-05", "2019-02-12", "$1,119,657.40"),
            ("BIFAC:2021-54", "2021-06-23", "$3,801,949.10"),
            ("BIFAC:2025-54", "2025-07-07", "$1,073,099.00"),
        ]
        other = _rows(conn, "SELECT native_ref FROM agency_award WHERE supplier_name_raw='Other purchase'")
        assert (urls["microsoft_pac"] + "#26",) in other
        assert (urls["niche"] + "#34",) in other
        assert _rows(conn, "SELECT award_date,award_amount FROM agency_award WHERE native_ref='RFP 25057'") == [
            ("2025-09-11", "$7,491,120.23"),
        ]
        assert _rows(conn, "SELECT bidder_name_raw,bid_price FROM agency_bid WHERE native_ref='RFP 25057'") == [
            ("Calican Ltd.", None),
        ]
        assert _rows(conn, "SELECT * FROM extraction_cache") == before


@pytest.mark.parametrize("has_reports", [True, False])
def test_rogers_extension_and_two_changes_use_the_recorded_votes(conn, has_reports):
    seed_buyers(conn)
    history = _purchase_cache(conn, "rogers_history")
    airtime = _purchase_cache(conn, "rogers_airtime") if has_reports else history
    devices = _purchase_cache(conn, "rogers_devices") if has_reports else history
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT native_ref,award_amount,award_date,staff_report_url FROM agency_award ORDER BY 3") == [
        ("VAC 19662", "$1,781,300.00", "2019-12-20", history),
        ("VAC 22153", "$1,279,111.50", "2022-04-08", airtime),
        ("VAC 22635", "$340,000.00", "2022-12-08", devices),
        ("BIFAC:2024-08", "$620,000.00", "2024-02-09", history),
    ]


def test_committee_and_board_changes_link_once_to_the_decisions(conn):
    seed_buyers(conn)
    urls = {key: _purchase_cache(conn, key) for key in ("laundry_committee", "laundry", "shuter", "shuter_committee")}
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT native_ref,award_date,staff_report_url FROM agency_award ORDER BY 1,2") == [
        ("TCHC:2020-65", "2020-09-25", urls["laundry"]), ("TCHC:2021-30", "2021-04-24", urls["laundry"]),
        ("TCHC:2021-30", "2021-06-15", urls["laundry"]), ("TCHC:2021-56", "2021-10-07", urls["shuter"]),
    ]


def test_conflicting_reviewed_pac_entry_does_not_suppress_an_observation(conn):
    seed_buyers(conn)
    _purchase_cache(conn, "microsoft_2025")
    _purchase_cache(conn, "microsoft_pac", change=lambda contracts: contracts[6]["awards"][0].update(amount_raw="$10"))
    with pytest.raises(RuntimeError, match="Conflicting TCHC purchase"):
        backfill_from_extraction(conn, "tchc")
    assert not _rows(conn, "SELECT * FROM agency_award")


def test_committee_history_survives_missing_board_report_and_rejects_changed_copy(conn):
    seed_buyers(conn)
    committee = _purchase_cache(conn, "midnorthern_committee_2023")
    backfill_from_extraction(conn, "tchc")
    expected = [("TCHC:2023-39", committee), ("VAC 20492B", committee)]
    sql = "SELECT native_ref,staff_report_url FROM agency_award ORDER BY 1"
    assert _rows(conn, sql) == expected
    _cache(conn, "midnorthern_2023", sha="changed")
    with pytest.raises(RuntimeError, match="Reviewed TCHC report changed"):
        backfill_from_extraction(conn, "tchc")
    assert _rows(conn, sql) == expected


def _notice(conn, buyer, ref):
    link = next(item for item in reviewed_links("tchc_board") if item["native_ref"] == ref)
    db.upsert_row(conn, PortalListing(
        buyer, link["portal_url"], link["portal_ref"], link["portal_title"], source="bonfire",
        buyer_label=link["portal_buyer_label"], closing_date=link["portal_closing_date"],
    ), overwrite=False)
    return link


@pytest.mark.parametrize("ref,expected,date", [
    ("RFP 25256", "TCHC/TSHC", None),
    ("RFP 25267", "TCHC/TSHC", "2026-03-13"),
    ("RFP 22167-PP", "Toronto Community Housing", None),
])
def test_housing_notice_requires_the_published_department_and_unique_listing(conn, ref, expected, date):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    link = _notice(conn, buyer, ref)
    assert link["portal_buyer_label"] == expected
    url = link["report_url"]
    for row in (
        BackgroundPdf(url, kind="agency_board", sha256=link["sha256"]),
        AgencySolicitation(buyer, ref, link["title"], closing_date=date, source="tchc_board"),
        AgencyAward(buyer, ref, "Vendor", source="tchc_board", report_url=url),
    ):
        db.upsert_row(conn, row, overwrite=False)
    for label in (None, "Toronto Seniors Housing", "Toronto Community Housing", "TCHC/TSHC"):
        if label != expected:
            conn.execute("UPDATE portal_listing SET buyer_label=?", (label,))
            assert apply_reviewed_links(conn, buyer, "tchc_board") == 0
    conn.execute("UPDATE portal_listing SET buyer_label=?", (expected,))
    db.upsert_row(conn, PortalListing(buyer, "https://example.org/reissue", link["portal_ref"],
                                     source="bonfire", buyer_label=expected), overwrite=False)
    assert apply_reviewed_links(conn, buyer, "tchc_board") == 0
    conn.execute("DELETE FROM portal_listing WHERE portal_url='https://example.org/reissue'")
    assert apply_reviewed_links(conn, buyer, "tchc_board") == 1
    assert apply_reviewed_links(conn, buyer, "tchc_board") == 0
    assert _rows(conn, "SELECT s.closing_date,p.buyer_label FROM agency_solicitation s "
                       "JOIN portal_listing p USING(buyer_id,portal_url)") == [(date, expected)]


def test_linking_after_the_care_title_repair_does_not_change_the_award(conn):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    link = _notice(conn, buyer, "RFP 20314")
    staff = _purchase_cache(conn, "care")
    db.upsert_row(conn, AgencySolicitation(
        buyer, "RFP 20314", "Eight-month contract extension (change order) for appliance supply and delivery, "
        "units west of Yonge Street, with secondary vendor role for units east of Yonge Street",
        closing_date="2021-03-19", source="tchc_board",
    ), overwrite=False)
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT title,portal_url FROM agency_solicitation") == [(link["title"], link["portal_url"])]
        assert _rows(conn, "SELECT award_date,staff_report_url FROM agency_award") == [("2021-06-15", staff)]
    # A changed local title leaves the existing decision alone and prevents a fresh link.
    conn.execute("UPDATE agency_solicitation SET portal_url=NULL,title='Unrelated scope'")
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT title,portal_url FROM agency_solicitation") == [("Unrelated scope", None)]
    assert _rows(conn, "SELECT award_date,staff_report_url FROM agency_award") == [("2021-06-15", staff)]


def test_housing_holds_exclude_numeric_collisions_duplicate_notices_and_mixed_scopes():
    reviewed = {item["native_ref"] for item in reviewed_links("tchc_board")}
    assert not reviewed.intersection({
        "VAC 22167", "VAC 22153", "VAC 23180", "RFP 19173", "RFP 24137", "RFP 25178", "RFP 25270-PP",
        "RFP 22207", "RFP 23115", "RFP 25250", "RFP 25031-PP", "RFQ 25277",
    })


def test_bell_renewals_and_change_follow_approvals_without_conflating_authorizations(conn):
    seed_buyers(conn)
    sources = {k: _purchase_cache(conn, k) for k in ("bell_2025", "bell_change")}
    board = "https://torontohousing.ca/events/board-directors-meeting-"
    minutes = review.BASE + "2025-09/item_4_-_bifac_public_meeting_minutes_of_july_7_2025.pdf"
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        results = _rows(conn, """
            SELECT native_ref,award_date,award_amount,report_url,staff_report_url FROM agency_award
            ORDER BY award_date
        """)
        assert results == [
            ("BIFAC:2024-75", None, "$1,600,000", sources["bell_2025"] + "#page=3", sources["bell_change"]),
            ("TCHC:C2011-89", "2011-10-21", "$3,104,000.00", board + "september-25-2020", sources["bell_2025"]),
            ("TCHC:C2011-89", "2015-10-29", "$6,500,000.00", board + "october-29-2015", sources["bell_2025"]),
            ("TCHC:2020-70", "2020-09-25", "$6,100,000.00", board + "september-25-2020", sources["bell_2025"]),
            ("BIFAC: 2025-59", "2025-07-07", "$7,364,199.60", minutes + "#page=4", sources["bell_2025"]),
        ]
        assert not list(conn.execute("SELECT * FROM agency_bid"))


@pytest.mark.parametrize("key", ["laundry", "laundry_committee"])
def test_sparkle_earlier_changes_apply_once_from_either_report(conn, key):
    seed_buyers(conn)
    url = _purchase_cache(conn, key)
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, """
        SELECT award_date,award_amount,staff_report_url FROM agency_award ORDER BY award_date
    """) == [
        ("2020-09-25", "$1,098,590.85", url), ("2021-04-24", "$356,196", url), ("2021-06-15", "$1,870,029.00", url),
    ]
    assert _rows(conn, "SELECT report_url FROM agency_award WHERE award_date='2021-04-24'") == [(url + "#page=2",)]
    assert not list(conn.execute("SELECT * FROM agency_bid"))


def test_dayforce_firm_four_year_offer_separate_from_vote_with_options_and_contingency(conn):
    seed_buyers(conn)
    url = _purchase_cache(conn, "dayforce")
    original = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, """
            SELECT native_ref,bidder_name_raw,bid_price,bid_price_numeric,status,result_stage,lot,report_url
            FROM agency_bid
        """) == [(
            url, "Dayforce Canada Limited", "$3,334,616.00", 3334616, "not_stated", "Best and final offer",
            "Initial four-year term (2026–2029)", url,
        )]
        assert _rows(conn, """
            SELECT native_ref,award_date,award_amount,staff_report_url FROM agency_award
            WHERE report_url LIKE '%july_7_2025.pdf#page=9'
        """) == [(url, "2025-07-07", "$9,703,583.30", url)]
        assert _rows(conn, "SELECT * FROM extraction_cache") == original


@pytest.mark.parametrize("key", ["bell_change", "bell_2025", "dayforce"])
@pytest.mark.parametrize("problem", ["changed_hash", "title", "supplier", "offer"])
def test_changed_direct_award_evidence_cannot_publish_derived_rows(conn, key, problem):
    seed_buyers(conn)
    if problem == "changed_hash":
        _purchase_cache(conn, key)
        conn.execute("UPDATE background_pdf SET sha256='different'")
        conn.execute("UPDATE extraction_cache SET sha256='different'")
    else:
        change = {
            "title": lambda items: items[0].update(title="Other assignment"),
            "supplier": lambda items: items[0]["awards"][0].update(supplier_name="Other"),
            "offer": lambda items: items[0].update(bids=[dict(supplier_name="Other")]),
        }[problem]
        _purchase_cache(conn, key, change=change)
    with pytest.raises(RuntimeError, match="TCHC"):
        backfill_from_extraction(conn, "tchc")
    assert not list(conn.execute("SELECT * FROM agency_award"))
    assert not list(conn.execute("SELECT * FROM agency_bid"))


@pytest.mark.parametrize("first, second", [("laundry", "laundry_committee"), ("laundry_committee", "laundry")])
@pytest.mark.parametrize("removed", [None, "$356,196", "$1,870,029.00"])
def test_laundry_changes_during_a_partial_replacement_preserve_each_distinct_approval(conn, first, second, removed):
    seed_buyers(conn)
    pending = _purchase_cache(conn, first)
    backfill_from_extraction(conn, "tchc")
    sql = "SELECT award_date,award_amount,staff_report_url FROM agency_award ORDER BY award_date"
    before = _rows(conn, sql)
    if removed:
        assert conn.execute("DELETE FROM agency_award WHERE award_amount=?", (removed,)).rowcount == 1
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (pending,))
    other = _purchase_cache(conn, second)
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, sql) == [(date, value, other if value == removed else pending) for date, value, _ in before]
    conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (review.REPORTS[first]["sha256"], pending))
    backfill_from_extraction(conn, "tchc")
    primary = pending if first == "laundry" else other
    assert _rows(conn, sql) == [(date, value, primary) for date, value, _ in before]


def test_q4_winning_prices_keep_printed_sites_groups_and_call_types(conn):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    report = _purchase_cache(conn, "pac_2020_q4")
    old = review.REPORTS["pac_2020_q4"]["allocation_titles"]["5"]
    conn.execute("""
        INSERT INTO agency_solicitation (buyer_id,native_ref,title,status,source)
        VALUES (?, '20123-PP', ?, 'awarded', 'tchc_board')
    """, (buyer, old))
    cache = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, """
            SELECT count(*),count(bid_price_numeric),count(DISTINCT native_ref)
            FROM agency_bid WHERE price_header='Total of Winning Bids (excl. taxes)' AND report_url=?
        """, (report,)) == [(18, 18, 11)]
        assert _rows(conn, """
            SELECT native_ref,lot,bid_price FROM agency_bid WHERE native_ref LIKE '%20123-PP'
            ORDER BY native_ref,lot
        """) == [
            ("RFP 20123-PP", "1275 Danforth Avenue", "$587,383.54"),
            ("RFP 20123-PP", "155 Sherbourne Street", "$611,985.00"),
            ("RFP 20123-PP", "20 Vanauley Street", "$573,467.46"),
            ("RFP 20123-PP", "30 Driftwood Court", "$367,381.00"),
            ("RFQ 20123-PP", "200 Wellesley Street", "$537,033.00"),
            ("RFQ 20123-PP", "460 Jarvis Street", "$626,723.00"),
        ]
        assert _rows(conn, """
            SELECT lot,bid_price FROM agency_bid WHERE native_ref='20240' ORDER BY lot
        """) == [
            ("Group 1", "$638,000.00"), ("Group 2", "$664,485.00"), ("Group 3", "$666,252.00"),
            ("Group 4", "$840,673.50"),
        ]
        assert not _rows(conn, "SELECT * FROM agency_solicitation WHERE native_ref='20123-PP'")
        assert _rows(conn, """
            SELECT count(*) FROM agency_award a JOIN agency_bid b
            ON a.native_ref=b.native_ref AND a.supplier_name_raw=b.bidder_name_raw
            AND a.lot IS b.lot AND a.award_amount=b.bid_price
        """) == [(18,)]
        assert _rows(conn, "SELECT * FROM extraction_cache") == cache


@pytest.mark.parametrize("change", [
    lambda cs: cs[14].update(solicitation_type="RFP"),
    lambda cs: cs[10].update(title=cs[11]["title"]),
    lambda cs: cs[18].update(declared_compliant=12),
    lambda cs: cs[8]["awards"][0].update(amount_raw="$996,701.00"),
])
def test_q4_winning_prices_require_exact_group_type_and_amount(conn, change):
    seed_buyers(conn)
    _purchase_cache(conn, "pac_2020_q4", change=change)
    with pytest.raises(RuntimeError, match="TCHC PAC"):
        backfill_from_extraction(conn, "tchc")
    assert not _rows(conn, "SELECT * FROM agency_award")


def _repeat(conn, key, *, change=None):
    if key in ("pac_2021_q1", "microsoft_pac", "pac_2021_q2"):
        return _purchase_cache(conn, key, change=change)
    else:
        item = review.tchc_decisions.EVIDENCE["purchase"][key]
        file, digest, ref, day, kind = item["report"]
        url = review.BASE + file
        (amount, title), = item["observed"]
        contracts = [dict(
            reference=ref or None, decision_date=day or None, title=title, solicitation_type=kind, stage="single_stage",
            awards=[dict(supplier_name=item["supplier"], amount_raw=amount)],
        )]
    if change:
        change(contracts)
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?,'agency_board',?)", (url, digest))
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    return url


_REPEATED = [
    ("pac_2021_q1", "hub_design", 7, "RFP 19439", "$213,022.38", "2021-02-23", 3),
    ("pac_2021_q1", "hub_design", 17, "RFP 19439", "$6,000.00", "2021-03-22", 5),
    ("pac_2021_q2", "ptac_replacement", 11, "RFP 16177", "$1,535,278.65", "2021-05-13", 4),
    ("microsoft_pac", "schindler", 1, "BIFAC:2025-54", "$1,073,099.00", "2025-07-07", 15),
]


@pytest.mark.parametrize("pac,staff,slot,ref,amount,day,page", _REPEATED)
@pytest.mark.parametrize("first", ["pac", "staff"])
def test_pac_repeats_and_later_history_support_one_approval(conn, pac, staff, slot, ref, amount, day, page, first):
    seed_buyers(conn)
    sources = {}
    for key in ([pac, staff] if first == "pac" else [staff, pac]):
        sources[key] = _repeat(conn, key)
        raw = _rows(conn, "SELECT * FROM extraction_cache")
        for _ in range(2):
            backfill_from_extraction(conn, "tchc")
            observed = _rows(conn, f"""
                SELECT native_ref,award_date,report_url,staff_report_url,lot
                FROM agency_award WHERE award_amount='{amount}'
            """)
            assert len(observed) == 1
            native, date, report, original, lot = observed[0]
            assert (native, date) == (ref, day)
            assert original == (sources.get(staff) or sources[pac])
            assert report.endswith(f"#page={page}")
            if staff == "schindler":
                assert report == review.BASE + review._MINUTES[day] + "#page=15"
                assert lot is None
            else:
                assert lot.startswith("Change ")
                if pac in sources:
                    assert report == sources[pac] + f"#page={page}"
            assert not _rows(conn, f"SELECT * FROM agency_bid WHERE native_ref='{ref}'")
            assert _rows(conn, "SELECT * FROM extraction_cache") == raw
    assert not conn.execute("SELECT * FROM agency_solicitation WHERE native_ref=?",
                            (sources[pac] + f"#{slot}",)).fetchone()


@pytest.mark.parametrize("pac,staff,slot,ref,amount,day,page", _REPEATED)
@pytest.mark.parametrize("pending", ["pac", "staff"])
def test_pac_repeats_are_reconciled_only_with_current_authorities(
        conn, monkeypatch, pac, staff, slot, ref, amount, day, page, pending):
    seed_buyers(conn)
    summary = _repeat(conn, pac)
    detail = _repeat(conn, staff)
    with monkeypatch.context() as old:
        old.setattr(review, "review_contracts", lambda row, contracts, available: contracts)
        backfill_from_extraction(conn, "tchc")
    original = _rows(conn, "SELECT * FROM agency_award ORDER BY id")
    alias = summary + f"#{slot}"
    assert conn.execute("SELECT title FROM agency_solicitation WHERE native_ref=?", (alias,)).fetchone()
    url = detail if pending == "staff" else summary
    sha, = conn.execute("SELECT sha256 FROM background_pdf WHERE url=?", (url,)).fetchone()
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (url,))
    # A pending primary with no prior claim on this change does not suppress a valid PAC entry.
    if pending == "staff" and staff != "schindler":
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, f"SELECT native_ref,award_date FROM agency_award WHERE award_amount='{amount}'") == [(ref, day)]
    else:
        with pytest.raises(RuntimeError, match="Pending TCHC purchase"):
            backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT * FROM agency_award ORDER BY id") == original
    conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (sha, url))
    backfill_from_extraction(conn, "tchc")
    assert not conn.execute("SELECT title FROM agency_solicitation WHERE native_ref=?", (alias,)).fetchone()
    assert _rows(conn, f"SELECT native_ref,award_date FROM agency_award WHERE award_amount='{amount}'") == [(ref, day)]


@pytest.mark.parametrize("pac,staff,slot,ref,amount,day,page", _REPEATED)
@pytest.mark.parametrize("field", ["title", "decision_date", "supplier_name", "amount_raw", "repeated"])
def test_changed_pac_repeats_cannot_replace_the_detailed_source(conn, pac, staff, slot, ref, amount, day, page, field):
    seed_buyers(conn)
    _repeat(conn, staff)
    backfill_from_extraction(conn, "tchc")
    before = _rows(conn, "SELECT * FROM agency_award ORDER BY id")

    def mutate(contracts):
        line = contracts[slot - 1]
        if field == "repeated":
            contracts[-1]["awards"] = list(line["awards"])
            return
        target = line["awards"][0] if field in ("supplier_name", "amount_raw") else line
        target[field] = "changed"

    _repeat(conn, pac, change=mutate)
    with pytest.raises(RuntimeError, match="TCHC"):
        backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT * FROM agency_award ORDER BY id") == before


def test_two_pac_changes_on_the_same_purchase_preserve_other_contract_positions(conn):
    seed_buyers(conn)
    pac = _repeat(conn, "pac_2021_q1")
    detailed = pac
    for step in range(3):
        if step == 1:
            detailed = _repeat(conn, "hub_design")
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, """
            SELECT lot, award_amount, award_date, report_url, staff_report_url FROM agency_award
            WHERE award_amount IN ('$213,022.38','$6,000.00') AND native_ref='RFP 19439' ORDER BY lot
        """) == [
            ("Change 3, revised scope at multiple hubs", "$213,022.38", "2021-02-23", pac + "#page=3", detailed),
            ("Change 4, permit liaison allowance", "$6,000.00", "2021-03-22", pac + "#page=5", detailed),
        ]
        assert _rows(conn, "SELECT count(*) FROM agency_award WHERE native_ref='RFP 20170'") == [(3,)]
        assert not _rows(conn, "SELECT * FROM agency_solicitation WHERE native_ref LIKE '%#17'")


@pytest.mark.parametrize("collision", ["purchase", "slot", "change"])
def test_duplicate_reviewed_purchase_or_recap_cannot_replace_a_manifest_record(collision):
    decisions = review.tchc_decisions
    item = decisions.EVIDENCE["purchase"]["hub_design"]
    pac = item["pac"]
    if collision == "purchase":
        records = [item, item]
    elif collision == "slot":
        records = [dict(item, pac=[pac[0], dict(pac[0], previous=4)])]
    else:
        records = [dict(item, pac=[pac[0], dict(pac[1], previous=3)])]
    with pytest.raises(ValueError, match="Duplicate TCHC"):
        decisions._purchase_reports(records)


def test_early_pac_prices_only_for_individual_named_winners(conn):
    seed_buyers(conn)
    for key in ("pac_2021_q1", "pac_2021_q2", "pac_2021_q3", "pac_2021_q4", "pac_2022_q1"):
        _purchase_cache(conn, key)
    raw = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, """
            SELECT count(*),count(bid_price),count(price_header) FROM agency_bid
            WHERE status='not_stated' AND result_stage='Winning bid (Procurement Awards Committee)'
            AND price_header='Total of Winning Bids (excl. taxes)'
        """) == [(87, 87, 87)]
        assert _rows(conn, """
            SELECT native_ref,count(*),count(bid_price) FROM agency_bid
            WHERE native_ref IN ('RFP 20170','RFP 21291','RFPQ 21215') GROUP BY 1 ORDER BY 1
        """) == [("RFP 20170", 3, 0), ("RFP 21291", 2, 0), ("RFPQ 21215", 3, 0)]
        assert not _rows(conn, "SELECT * FROM agency_bid WHERE status='compliant'")
        assert _rows(conn, """
            SELECT native_ref,lot,bid_price FROM agency_bid
            WHERE native_ref IN ('RFQ 21087','RFQ 21105-PP','RFQ 22025-PP') ORDER BY 1,2
        """) == [
            ("RFQ 21087", "29 TCHC buildings", "$1,411,643.00"),
            ("RFQ 21087", "9 TCHC buildings", "$713,483.00"),
            ("RFQ 21105-PP", "47 Lower Jarvis Street", "$591,446.00"),
            ("RFQ 21105-PP", "90 Parma Court", "$606,289.00"),
            ("RFQ 22025-PP", "Symington Place", "$683,805.00"),
            ("RFQ 22025-PP", "Weston Bellevue, 5 Bellevue Crescent", "$562,224.25"),
            ("RFQ 22025-PP", "Yorkwoods Village", "$613,856.00"),
        ]
        assert _rows(conn, "SELECT * FROM extraction_cache") == raw


@pytest.mark.parametrize("key,slot,field", [
    ("pac_2021_q3", 15, "amount_raw"), ("pac_2021_q3", 10, "supplier_name"),
    ("pac_2021_q1", 1, "status"), ("pac_2022_q1", 15, "amount_raw"),
    ("pac_2022_q1", 28, "title"), ("pac_2021_q2", 15, "reference"),
])
def test_changed_pac_prices_and_site_positions_fail_before_rebuild(conn, key, slot, field):
    seed_buyers(conn)

    def mutate(contracts):
        c = contracts[slot - 1]
        target = c if field in ("title", "reference") else c["bids"][0]
        target[field] = "new"

    _purchase_cache(conn, key, change=mutate)
    with pytest.raises(RuntimeError, match="TCHC"):
        backfill_from_extraction(conn, "tchc")
    assert not _rows(conn, "SELECT * FROM agency_award")


def _pac_notice(conn, buyer, ref):
    link = next(row for row in reviewed_links("tchc_board") if row["native_ref"] == ref)
    db.upsert_row(conn, PortalListing(
        buyer, link["portal_url"], link["portal_ref"], link["portal_title"], "Awarded" if ref != "RFPQ 21215" else "Closed",
        closing_date=link["portal_closing_date"], buyer_label=link["portal_buyer_label"], source="bonfire",
    ), overwrite=False)
    return link


def test_annual_sites_share_the_pac_heading_without_inventing_bids_or_dates(conn):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    sprinkler = "21139 PP"
    meter = "20229-PP"
    for key, ref, slot in (("pac_2021_q3", sprinkler, "10"), ("pac_2020_q4", meter, "17")):
        link = _pac_notice(conn, buyer, ref)
        _purchase_cache(conn, key)
        old = review.REPORTS[key]["allocation_titles"][slot]
        db.upsert_row(conn, AgencySolicitation(
            buyer, ref, old, "awarded", portal_url=link["portal_url"], source="tchc_board",
        ), overwrite=False)
    annual = review.tchc_awards.url("2021") + "#page=3"
    raw = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, """
            SELECT native_ref,lot,bid_price FROM agency_bid WHERE native_ref IN ('21139 PP','20229-PP') ORDER BY 1,2
        """) == [
            (meter, "Group 1", "$642,191.80"),
            (sprinkler, "100 High Park Avenue", "$576,260.00"),
            (sprinkler, "30 and 40 Teesdale Place", "$722,925.00"),
        ]
        assert _rows(conn, """
            SELECT lot,supplier_name_raw,award_amount,award_date FROM agency_award WHERE native_ref='21139 PP' ORDER BY 1
        """) == [
            ("100 High Park Avenue", "Greater Toronto Fire Protection Ltd.", "$576,260.00", "2021-08-19"),
            ("15 Tobermory Drive", "The Sprinkler People", "$268,800", None),
            ("20 and 30 Falstaff Avenue", "Greater Toronto Fire Protection", "$446,550", None),
            ("245 Dunn Avenue", "Greater Toronto Fire Protection", "$499,106", None),
            ("2821 Birchmount Road", "Canadian Fire Protection Inc.", "$209,000", None),
            ("30 and 40 Teesdale Place", "Eurotech Safety Inc.", "$722,925.00", "2021-08-19"),
            ("40 Falstaff Avenue", "Oak Ridge Building Solutions Inc.", "$246,050", None),
        ]
        assert _rows(conn, """
            SELECT lot,award_amount,award_date FROM agency_award WHERE native_ref='20229-PP' ORDER BY 1
        """) == [("Group 1", "$642,191.80", "2020-12-10"), ("Group 2", "$349,332", None)]
        for ref, report, count in ((sprinkler, annual, 5), (meter, review.tchc_awards.url("2020") + "#page=4", 1)):
            link = next(row for row in reviewed_links("tchc_board") if row["native_ref"] == ref)
            assert _rows(conn, "SELECT title,portal_url FROM agency_solicitation WHERE native_ref=?", (ref,)) == [
                (link["title"], link["portal_url"]),
            ]
            assert _rows(conn, """
                SELECT count(*) FROM agency_award WHERE native_ref=? AND report_url=? AND staff_report_url=?
            """, (ref, report, link["report_url"])) == [(count,)]
        assert _rows(conn, "SELECT * FROM extraction_cache") == raw


@pytest.mark.parametrize("key,ref", [
    ("fire_history", "RFP 19390"), ("pac_2021_q3", "21139 PP"), ("pac_2020_q4", "20229-PP"),
])
def test_an_existing_result_at_a_notice_prevents_doubling_up_annual_lots(conn, key, ref):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    link = _pac_notice(conn, buyer, ref)
    if key == "fire_history":
        _fire_history(conn)
    else:
        _purchase_cache(conn, key)
    db.upsert_row(conn, AgencyAward(buyer, link["portal_url"], "External", source="merx"), overwrite=False)
    conn.commit()
    with pytest.raises(RuntimeError, match="Conflicting TCHC notice"):
        backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT source,supplier_name_raw FROM agency_award") == [("merx", "External")]


def test_elevator_register_has_twenty_allocations_and_only_three_known_winning_prices(conn):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    ref = "RFQ 21046"
    link = _pac_notice(conn, buyer, ref)
    pac = _purchase_cache(conn, "pac_2021_q2")
    annual = review.tchc_awards.url("2021") + "#page=4"
    expected = {
        "72 Clinton Street": 101161, "3479 St Clair Avenue East": 321713, "750 Wilson Heights Boulevard": 341057,
        "140 The Esplanade, two elevators": 349372, "65 Greenbrae Circuit": 344358, "10 Boultbee Avenue": 345139,
        "910 Queens Plate": 356996, "35 Park Home Avenue": 350666, "33 Coatsworth Crescent": 333183,
        "2067 Islington Avenue": 333850, "2063 Islington Avenue": 333850, "384 Mount Pleasant Road": 347350,
        "225 Morningside Avenue": 349850, "140 The Esplanade, one accessible elevator": 98000,
        "120 Townhaven Place": 338850, "80 Danforth Avenue": 327800, "2 Brahms Avenue": 352850,
        "100 High Park Avenue": 711246, "30 Gordonridge Place": 511159, "12 Thorncliffe Park Drive": 514450,
    }
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT portal_url FROM agency_solicitation WHERE native_ref='RFQ 21046'") == [
            (link["portal_url"],),
        ]
        awards = _rows(conn, """
            SELECT lot,award_amount_numeric,report_url,staff_report_url FROM agency_award WHERE native_ref='RFQ 21046'
        """)
        assert len(awards) == len(expected)
        assert {lot: price for lot, price, _, _ in awards} == expected
        assert all((report, source) == (annual, pac) for _, _, report, source in awards)
        assert _rows(conn, """
            SELECT lot,bidder_name_raw,bid_price,status FROM agency_bid WHERE native_ref='RFQ 21046' ORDER BY 1
        """) == [
            ("100 High Park Avenue", "TK Elevator (Canada) Limited", "$731,246.00", "not_stated"),
            ("12 Thorncliffe Park Drive", "965046 Ontario Inc. o/a Quality Allied Elevator", "$534,450.00", "not_stated"),
            ("30 Gordonridge Place", "TK Elevator (Canada) Limited", "$531,159.00", "not_stated"),
        ]
        assert _rows(conn, """
            SELECT supplier_name_raw,count(*),count(award_date) FROM agency_award
            WHERE native_ref='RFQ 21046' GROUP BY 1 ORDER BY 1
        """) == [("Quality Allied Elevator", 9, 1), ("Thyssen Krupp Elevator", 11, 2)]


@pytest.mark.parametrize("first", ["pac_2021_q3", "pac_2021_q4"])
def test_three_site_retrofit_and_three_signage_firms_use_only_their_own_reviewed_notices(conn, first):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    sites = _pac_notice(conn, buyer, "RFP 21116-PP")
    signs = _pac_notice(conn, buyer, "RFPQ 21215")
    _purchase_cache(conn, "pac_2022_q1")
    for ref, name, pos in [
        ("21116-PP", "pac_2021_q3", "15"), ("RFP 21116-PP", "pac_2021_q4", "7"),
        ("VENDOR AWARD", "pac_2022_q1", "15"),
    ]:
        db.upsert_row(conn, AgencySolicitation(
            buyer, ref, review.REPORTS[name]["allocation_titles"][pos], "awarded", source="tchc_board",
        ), overwrite=False)
    original = _rows(conn, "SELECT * FROM portal_listing")
    for key in (first, "pac_2021_q3" if first.endswith("q4") else "pac_2021_q4"):
        _purchase_cache(conn, key)
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT portal_url FROM agency_solicitation WHERE native_ref='RFP 21116-PP'") == [
            (sites["portal_url"],),
        ]
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert not _rows(conn, "SELECT * FROM agency_solicitation WHERE native_ref IN ('21116-PP','VENDOR AWARD')")
        assert _rows(conn, """
            SELECT b.lot,b.bid_price,a.award_amount FROM agency_bid b
            JOIN agency_award a USING(buyer_id,native_ref,lot) WHERE b.native_ref='RFP 21116-PP' ORDER BY b.lot
        """) == [
            ("200–374 Bay Mills Boulevard", "$525,482.50", "$525,482.50"),
            ("607–617 and 635 The East Mall", "$1,693,157.21", "$1,693,157.21"),
            ("Edgeley Village Driftwood", "$1,850,377.00", "$1,850,377.00"),
        ]
        assert _rows(conn, "SELECT portal_url FROM agency_solicitation WHERE native_ref='RFPQ 21215'") == [
            (signs["portal_url"],),
        ]
        assert _rows(conn, """
            SELECT count(*),count(award_amount) FROM agency_award WHERE native_ref='RFPQ 21215'
        """) == [(3, 0)]
        assert _rows(conn, "SELECT * FROM portal_listing") == original


@pytest.mark.parametrize("conflict", ["annual", "existing_link", "other_heading", "other_award", "merx"])
def test_elevator_expansion_refuses_competing_ownership_or_a_changed_register(conn, conflict):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    link = _pac_notice(conn, buyer, "RFQ 21046")
    _purchase_cache(conn, "pac_2021_q2")
    if conflict == "annual":
        db.upsert_row(conn, BackgroundPdf(
            review.tchc_awards.url("2021"), kind="tchc_awards", sha256="changed",
        ), overwrite=False)
    elif conflict == "other_award":
        db.upsert_row(conn, AgencyAward(
            buyer, link["portal_url"], "Other contractor", source="other_source",
        ), overwrite=False)
    elif conflict == "merx":
        conn.execute("UPDATE portal_listing SET source='merx'")
    else:
        ref, url = ("RFQ 21046", "https://example.com/unrelated") if conflict == "existing_link" else (
            "Other reference", link["portal_url"],
        )
        db.upsert_row(conn, AgencySolicitation(
            buyer, ref, link["title"], "awarded", portal_url=url, source="tchc_board",
        ), overwrite=False)
    conn.commit()
    original = _rows(conn, "SELECT * FROM agency_solicitation ORDER BY id")
    with pytest.raises(RuntimeError, match="TCHC"):
        backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT * FROM agency_solicitation ORDER BY id") == original
    assert not _rows(conn, "SELECT * FROM agency_award WHERE source='tchc_board'")


@pytest.mark.parametrize("existing", ["jane", "augusta", "reviewed", "linked"])
def test_retrofit_title_identifies_both_sites_only_with_the_two_site_report(conn, existing):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    old = {
        "jane": review.REPORTS["pac_2021_q4"]["allocation_titles"]["16"],
        "augusta": review.REPORTS["pac_2022_q1"]["allocation_titles"]["7"],
        "reviewed": "Separate manually reviewed title",
        "linked": review.REPORTS["pac_2022_q1"]["allocation_titles"]["14"],
    }[existing]
    link = "https://example.org/notice" if existing == "linked" else None
    db.upsert_row(conn, AgencySolicitation(buyer, "RFQ 21250", old, portal_url=link, source="tchc_board"),
                  overwrite=False)
    _purchase_cache(conn, "pac_2021_q4")
    backfill_from_extraction(conn, "tchc")
    select = "SELECT id,title,portal_url FROM agency_solicitation WHERE native_ref='RFQ 21250'"
    row, = _rows(conn, select)
    assert row[1:] == (old, link)
    _purchase_cache(conn, "pac_2022_q1")
    title = ("Comprehensive retrofit design services at 91 Augusta Avenue and 2999 Jane Street"
             if existing in ("jane", "augusta") else old)
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, select) == [(row[0], title, link)]


@pytest.mark.parametrize("first", ["pac_2021_q4", "pac_2022_q1"])
def test_enform_has_one_undated_award_and_one_site_price_across_the_two_returns(conn, first):
    seed_buyers(conn)
    early = _purchase_cache(conn, first)
    for step in range(3):
        if step == 1:
            _purchase_cache(conn, "pac_2021_q4" if first == "pac_2022_q1" else "pac_2022_q1")
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, """
            SELECT bidder_name_raw,lot,bid_price FROM agency_bid
            WHERE native_ref='RFQ 21250' ORDER BY bidder_name_raw
        """) == ([] if first == "pac_2021_q4" and step == 0 else [
            ("Baird Sampson Neuert Architects Inc.", "91 Augusta Avenue", "$589,000.00"),
        ]) + [("Enform Architects Inc.", "2999 Jane Street", "$769,500.00")]
        assert _rows(conn, """
            SELECT lot,award_amount,award_date FROM agency_award
            WHERE native_ref='RFQ 21250' AND supplier_name_raw='Enform Architects Inc.'
        """) == [("2999 Jane Street", "$769,500.00", None)]
        if step or first == "pac_2022_q1":
            assert _rows(conn, "SELECT title FROM agency_solicitation WHERE native_ref='RFQ 21250'") == [
                ("Comprehensive retrofit design services at 91 Augusta Avenue and 2999 Jane Street",)
            ]
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (early,))
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT count(*) FROM agency_award WHERE native_ref='RFQ 21250'") == [(2,)]
    assert _rows(conn, "SELECT count(*) FROM agency_bid WHERE native_ref='RFQ 21250'") == [(2,)]


@pytest.mark.parametrize("field", ["portal_ref", "portal_title", "portal_buyer_label", "portal_closing_date"])
def test_existing_elevator_link_with_changed_notice_is_protected(conn, field):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    _pac_notice(conn, buyer, "RFQ 21046")
    _purchase_cache(conn, "pac_2021_q2")
    backfill_from_extraction(conn, "tchc")
    old = _rows(conn, "SELECT * FROM agency_award ORDER BY id")
    column = {"portal_title": "title", "portal_ref": "native_ref", "portal_buyer_label": "buyer_label",
              "portal_closing_date": "closing_date"}[field]
    conn.execute(f"UPDATE portal_listing SET {column}='changed'")
    conn.commit()
    with pytest.raises(RuntimeError, match="TCHC"):
        backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT * FROM agency_award ORDER BY id") == old


def test_seven_committee_changes_keep_exact_values_and_days_on_independent_vacs(conn):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    expected = [
        ("VAC 20470", "Summit Building Solutions Inc.", "$156,230.00", "2020-10-28", "2021", 1, "pac_2020_q4"),
        ("VAC 20529", "The Atmospheric Fund", "$18,210.00", "2020-12-10", "2020", 2, "pac_2020_q4"),
        ("VAC 21054", "Paul Johnston Architect", "$145,532.50", "2021-04-09", "2021", 1, "pac_2021_q2"),
        ("VAC 21064", "KPMG LLP", "$196,130.00", "2021-03-22", "2021", 1, "pac_2021_q1"),
        ("VAC 21182", "CS&P Architects Inc.", "$991,409.70", "2021-06-10", "2021", 1, "pac_2021_q2"),
        ("VAC 21462", "Oshawa PUC Energy Services Inc.", "$1,069,998.00", "2021-11-12", "2022", 3, "pac_2021_q4"),
        ("VAC 21493", "Yardi Canada Ltd.", "$676,895.97", "2021-11-29", "2022", 3, "pac_2021_q4"),
    ]
    urls = {}
    for key in ("pac_2020_q4", "pac_2021_q1", "pac_2021_q2", "pac_2021_q4"):
        urls[key] = _purchase_cache(conn, key)
        for entry in review.REPORTS[key]["changes"]:
            db.upsert_row(conn, AgencySolicitation(
                buyer, urls[key] + f"#{entry['slot']}", entry["title"], "awarded", source="tchc_board",
            ), overwrite=False)
    # The same digits also appear on the unrelated door hardware competition.
    db.upsert_row(conn, AgencySolicitation(
        buyer, "RFQ 21064", "Hardware", "awarded", portal_url="https://example.com/doors", source="other_source",
    ), overwrite=False)
    original = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, """
            SELECT native_ref,supplier_name_raw,award_amount,award_date,report_url,staff_report_url
            FROM agency_award WHERE native_ref LIKE 'VAC %' ORDER BY 1
        """) == [
            (ref, name, amount, day, review.tchc_awards.url(year) + f"#page={page}", urls[key])
            for ref, name, amount, day, year, page, key in expected
        ]
        assert _rows(conn, """
            SELECT native_ref,portal_url FROM agency_solicitation WHERE native_ref LIKE '%21064' ORDER BY 1
        """) == [("RFQ 21064", "https://example.com/doors"), ("VAC 21064", None)]
        assert not _rows(conn, "SELECT * FROM agency_bid WHERE native_ref LIKE 'VAC %'")
        assert not _rows(conn, "SELECT * FROM agency_solicitation WHERE native_ref LIKE 'https://%#%'")
        assert _rows(conn, "SELECT * FROM extraction_cache") == original


@pytest.mark.parametrize("field", [
    "title", "decision_date", "decision_body", "amount_raw", "supplier_name", "bids", "reference", "repeat",
])
def test_changed_or_repeated_pac_claim_does_not_move_the_order(conn, field):
    seed_buyers(conn)

    def change(contracts):
        c = contracts[9]
        if field == "repeat":
            contracts[0] = c.copy()
        elif field == "bids":
            c["bids"] = [dict(supplier_name="Other")]
        else:
            target = c["awards"][0] if field in ("amount_raw", "supplier_name") else c
            target[field] = "Changed"

    _purchase_cache(conn, "pac_2021_q4", change=change)
    with pytest.raises(RuntimeError, match="TCHC"):
        backfill_from_extraction(conn, "tchc")
    assert not _rows(conn, "SELECT * FROM agency_solicitation")


@pytest.mark.parametrize("case", ["sha256", "kind", "http_status", "missing", "linked", "occupied"])
def test_partial_annual_receipts_and_conflicts_leave_the_whole_replay_intact(conn, case):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    url = _purchase_cache(conn, "pac_2021_q4")
    annual = review.tchc_awards.url("2022")
    digest = review.tchc_awards.LEGACY_REPORTS["2022"]["sha256"]
    db.upsert_row(conn, BackgroundPdf(annual, kind="tchc_awards", sha256=digest), overwrite=False)
    db.upsert_row(conn, AgencyAward(
        buyer, "Other", "Other", source="tchc_awards", report_url=annual + "#page=1",
    ), overwrite=False)
    if case in ("linked", "occupied"):
        old = review.REPORTS["pac_2021_q4"]["changes"][1]
        ref = url + "#10" if case == "linked" else "VAC 21493"
        db.upsert_row(conn, AgencySolicitation(
            buyer, ref, old["title"], "awarded", portal_url="https://example.com/external",
            source="tchc_board" if case == "linked" else "other_source",
        ), overwrite=False)
    else:
        backfill_from_extraction(conn, "tchc")
        # A later report supplies unrelated rows that should roll back together.
        _purchase_cache(conn, "pac_2021_q3")
        if case == "missing":
            conn.execute("DELETE FROM background_pdf WHERE url=?", (annual,))
        else:
            conn.execute(f"UPDATE background_pdf SET {case}=? WHERE url=?", (404 if case == "http_status" else "x", annual))
    conn.commit()
    tables = ("agency_solicitation", "agency_award", "agency_bid")
    before = [_rows(conn, f"SELECT * FROM {table} ORDER BY id") for table in tables]
    with pytest.raises(RuntimeError, match="TCHC"):
        backfill_from_extraction(conn, "tchc")
    assert [_rows(conn, f"SELECT * FROM {table} ORDER BY id") for table in tables] == before


def test_unfinished_pac_replacement_protects_both_vacs_and_resumes_on_same_source(conn):
    seed_buyers(conn)
    url = _purchase_cache(conn, "pac_2021_q4")
    _purchase_cache(conn, "pac_2021_q3")
    backfill_from_extraction(conn, "tchc")
    sql = "SELECT id,native_ref,award_date,award_amount FROM agency_award WHERE staff_report_url=? ORDER BY 1"
    old = _rows(conn, sql, (url,))
    assert {r[1] for r in old} == {"VAC 21462", "VAC 21493"}
    for digest in ("pending", review.REPORTS["pac_2021_q4"]["sha256"]):
        conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (digest, url))
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, sql, (url,)) == old


def test_pac_change_positions_do_not_overlap_approved_purchases_or_winning_bids():
    orders = set()
    for doc in review.REPORTS.values():
        report = review.BASE + doc["file"], doc["sha256"]
        slots = set(review.tchc_decisions._PAC_RECAPS.get(report, ()))
        slots.update(row[0] for row in doc.get("selected", []))
        for change in doc.get("changes", []):
            order, _, _ = review._order_identity(change)
            assert 1 <= change["slot"] <= doc["count"]
            assert change["slot"] not in slots
            assert order not in orders
            slots.add(change["slot"])
            orders.add(order)
    assert len(orders) == 7


def test_disagreeing_annual_amount_cannot_relabel_committee_approval(conn, monkeypatch):
    seed_buyers(conn)
    _purchase_cache(conn, "pac_2021_q2")
    item = review.REPORTS["pac_2021_q2"]["changes"][0]
    monkeypatch.setitem(item, "register", [*item["register"][:3], "$145,532"])
    with pytest.raises(RuntimeError, match="Changed TCHC register entry"):
        backfill_from_extraction(conn, "tchc")
    assert not _rows(conn, "SELECT * FROM agency_award")


@pytest.mark.parametrize("first", ["original", "change", "upgrade", "linked"])
def test_dufferin_changes_keep_one_original_approval_and_one_named_bid(conn, first, monkeypatch):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    notice = _notice(conn, buyer, "RFP 20279")
    decision = review.tchc_decisions
    path, digest = decision.EVIDENCE["minutes"]["2026-09-09"]
    assert digest == "ceea27f1a195e62a9673e3c0c925f4d07feac70bf0a2bb94ac00f101675d2b8b"
    if first == "original":
        pac = _purchase_cache(conn, "pac_2021_q2", change=lambda rows: rows[25].update(title=notice["title"]))
        backfill_from_extraction(conn, "tchc")
    staff = _repeat(conn, "dufferin_design")
    if first in ("upgrade", "linked"):
        with monkeypatch.context() as old:
            old.setattr(decision, "_PURCHASES", {})
            backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT native_ref,award_date FROM agency_award") == [(staff, None)]
        if first == "linked":
            conn.execute("UPDATE agency_solicitation SET portal_url='other' WHERE native_ref=?", (staff,))
    elif first == "change":
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT native_ref,title,portal_url FROM agency_solicitation") == [
            ("RFP 20279", notice["title"], None),
        ]
        assert not _rows(conn, "SELECT id FROM agency_bid")
    if first != "original":
        pac = _purchase_cache(conn, "pac_2021_q2", change=lambda rows: rows[25].update(title=notice["title"]))
    raw = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT title,portal_url FROM agency_solicitation WHERE native_ref='RFP 20279'") == [
            ("Façade & Site Redesign", notice["portal_url"]),
        ]
        assert _rows(conn, "SELECT portal_url FROM agency_solicitation WHERE native_ref=?", (staff,)) == (
            [("other",)] if first == "linked" else []
        )
        assert _rows(conn, """
            SELECT native_ref,bid_price,report_url FROM agency_bid WHERE bidder_name_raw='LGA Architectural Partners'
        """) == [("RFP 20279", "$792,500.00", pac)]
        assert _rows(conn, """
            SELECT native_ref,award_amount,award_date,report_url,staff_report_url FROM agency_award
            WHERE supplier_name_raw='LGA Architectural Partners' ORDER BY award_amount_numeric
        """) == [
            ("RFP 20279", "$7,650.00", None, staff + "#page=2", staff),
            ("RFP 20279", "$792,500.00", "2021-06-24", pac, None),
            ("RFP 20279", "$1,218,533.00", "2026-09-09", review.BASE + path + "#page=8", staff),
        ]
        assert _rows(conn, "SELECT * FROM extraction_cache") == raw


@pytest.mark.parametrize("summer,winter", [(True, True), (False, True), (True, False)])
def test_individual_pac_selection_prices_follow_the_printed_scope_once(conn, summer, winter):
    seed_buyers(conn)
    sources = {k: _purchase_cache(conn, k) for k, load in [
        ("onx", summer), ("onx_recap", winter), ("pac_2025_q2", True),
    ] if load}
    expected = [
        ("RFP 23262-PP", "Firenza Plumbing and Heating Ltd.", "$2,952,575.00", sources["onx_recap" if winter else "onx"]),
        ("RFP 24122", "PPL Aquatic, Fitness and Spa for Group Inc.", "$3,109,764.00", sources["pac_2025_q2"]),
    ]
    if summer:
        expected.append(("RFP 24201-PP", "Bevcon Construction & Paving Ltd.", "$2,586,217.00", sources["onx"]))
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, """
            SELECT native_ref, bidder_name_raw, bid_price, report_url FROM agency_bid
            WHERE native_ref IN ('RFP 23262-PP', 'RFP 24122', 'RFP 24201-PP')
              AND price_header='Total Value of Selected Bids (excl. taxes)'
              AND status='not_stated' AND hst_basis IS NULL AND lot IS NULL ORDER BY 1
        """) == expected
        assert _rows(conn, """
            SELECT native_ref, supplier_name_raw, award_amount, report_url FROM agency_award
            WHERE native_ref IN ('RFP 23262-PP', 'RFP 24122', 'RFP 24201-PP') ORDER BY 1
        """) == expected


@pytest.mark.parametrize("key,slot", [("onx", 15), ("onx", 26), ("onx_recap", 7), ("pac_2025_q2", 13)])
@pytest.mark.parametrize("damage", [
    lambda c: c["awards"][0].update(value_confidential=True),
    lambda c: c["awards"][0].update(amount_basis="including_HST"),
    lambda c: c.update(declared_compliant=45),
    lambda c: c.update(title="Different division"),
])
def test_price_review_cannot_override_a_changed_selection_or_its_reprint(conn, key, slot, damage):
    seed_buyers(conn)
    if key.startswith("onx"):
        _purchase_cache(conn, "onx_recap" if key == "onx" else "onx")
    _purchase_cache(conn, key, change=lambda contracts: damage(contracts[slot - 1]))
    before = _rows(conn, "SELECT * FROM extraction_cache")
    with pytest.raises(RuntimeError, match="TCHC PAC"):
        backfill_from_extraction(conn, "tchc")
    assert not _rows(conn, "SELECT * FROM agency_bid")
    assert not _rows(conn, "SELECT * FROM agency_award")
    assert _rows(conn, "SELECT * FROM extraction_cache") == before


@pytest.mark.parametrize("old", ["onx", "onx_recap"])
def test_a_prior_single_trinity_observation_keeps_its_source_even_while_pending(conn, old):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    sources = {k: _purchase_cache(conn, k) for k in ("onx", "onx_recap")}
    old_url = sources[old]
    conn.execute("""
        INSERT INTO agency_bid(id,buyer_id,native_ref,bidder_name_raw,source,report_url,status,result_stage)
        VALUES (83,?,'RFP 24017-PP','Trinity Roofing Ltd.','tchc_board',?,'not_stated',
                'Selected bid (Procurement Awards Committee)')
    """, (buyer, old_url))
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (old_url,))
    prior = "SELECT report_url,lot,bid_price FROM agency_bid WHERE id=83"
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, prior) == [(old_url, None, None)]
    conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (review.REPORTS[old]["sha256"], old_url))
    expected = ("1315 Neilson Road", "$692,378.00") if old == "onx" else ("3181 Eglinton Avenue East", "$1,463,926.00")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, prior) == [(old_url, *expected)]
        assert _rows(conn, "SELECT count(*),count(DISTINCT lot),count(bid_price) FROM agency_bid "
                           "WHERE native_ref='RFP 24017-PP'") == [(5, 5, 5)]


def test_a_reprinted_september_selection_has_one_price_and_a_shared_total_has_none(conn):
    seed_buyers(conn)
    summer = _purchase_cache(conn, "onx")
    query = "SELECT count(*),count(bid_price),min(report_url) FROM agency_bid WHERE bid_price='$1,344,527.39'"
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, query) == [(1, 1, summer)]
    recap = _purchase_cache(conn, "onx_recap")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, query) == [(1, 1, recap)]
        assert _rows(conn, "SELECT count(*),count(bid_price) FROM agency_bid "
                           "WHERE native_ref IN ('RFQ 24069-PP','RFQ 24072-PP')") == [(4, 0)]

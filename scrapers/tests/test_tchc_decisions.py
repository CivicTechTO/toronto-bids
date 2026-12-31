"""The same Housing purchase can appear at PAC, committee and Board."""

import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation
from toronto_bids.sources import tchc_awards, tchc_decisions, tchc_review
from toronto_bids.sources.tchc_decisions import BASE, EVIDENCE
from toronto_bids.store import db
from tests.helpers_tchc import include_site_selections


def _rows(conn, sql):
    return list(map(tuple, conn.execute(sql)))


def _load(conn, report, awards, *, bids=(), count=None, sha=None, **fields):
    path, digest, position, ref, date, *_ = report
    digest = sha or digest
    conn.execute("INSERT INTO background_pdf (url,sha256,kind) VALUES (?,?,'agency_board')", (BASE + path, digest))
    contracts = [{} for _ in range(position - 1)]
    contracts.append(dict(
        reference=ref or None, decision_date=date or None, declared_submissions=count,
        awards=[dict(supplier_name=name, amount_raw=value or None) for name, value in awards],
        bids=[dict(supplier_name=name, amount_raw=value or None, status=status) for name, value, status in bids],
        **fields,
    ))
    sites = tchc_review.REPORTS["sites_2024_54"]
    if digest == sites["sha256"]:
        include_site_selections(contracts, sites)
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    return BASE + path


def _case(ref):
    return next(c for c in EVIDENCE["decision"] if c["ref"] == ref)


def test_housing_votes_have_a_report_and_documented_approval_or_an_explicit_hold():
    decisions = EVIDENCE["decision"]
    assert len(decisions) == 68
    assert {c["ref"] for c in decisions if "hold" in c} == {"RFP 24029", "RFQ 21250", "RFP 25267", "BIFAC:2025-60"}
    assert sum(len(c["awards"]) for c in decisions if "hold" not in c) == 163
    for c in decisions:
        assert len(c["awards"]) == len({name for name, _ in c["awards"]})
        if "shared" in c:
            assert all(not amount for _, amount in c["awards"])
        if "hold" not in c:
            assert c["page"] > 0
            day = c["date"].isoformat()
            if "confirmation" in c:
                for file, digest, *_ in (c["confirmation"], c["forwarded"]):
                    assert file.endswith(".pdf") and len(bytes.fromhex(digest)) == 32
            else:
                file, digest = EVIDENCE["minutes"][day]
                assert file.endswith(".pdf") and len(bytes.fromhex(digest)) == 32


def test_2021_roster_uses_the_adopted_names_once_without_dividing_the_ceiling(conn):
    seed_buyers(conn)
    case = _case("RFP 21008")
    board, committee = case["reports"]
    agenda = [(name.split(" (")[0], value) for name, value in case["awards"]]
    _load(conn, committee, agenda, count=30)
    url = _load(conn, board, case["awards"], count=30)
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT count(*),count(bid_price) FROM agency_bid") == [(13, 0)]
        assert _rows(conn, "SELECT count(*),count(award_amount),award_date,staff_report_url FROM agency_award "
                           "GROUP BY award_date,staff_report_url") == [(13, 0, "2021-07-22", url)]
        assert _rows(conn, "SELECT supplier_name_raw FROM agency_award WHERE supplier_name_raw LIKE 'SNL%'") == [
            ("SNL Techlink (2450419 Ontario Inc.)",),
        ]


def test_deferred_plumbing_change_preserves_one_approval_for_four_firms(conn):
    seed_buyers(conn)
    case = _case("RFP 19267")
    for source in case["reports"][:2]:
        _load(conn, source, [(name, "$23,555,426.55") for name, _ in case["awards"]])
    _load(conn, case["reports"][2], case["awards"])
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT native_ref,award_date,count(*),count(award_amount) FROM agency_award "
                       "GROUP BY 1,2") == [("RFP 19267", "2022-04-25", 4, 0)]
    assert not _rows(conn, "SELECT * FROM agency_bid")


def test_received_pest_report_supports_only_the_six_named_main_roster_submissions(conn):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    case = _case("RFP 24029")
    for source in case["reports"]:
        _load(conn, source, case["awards"], count=11)
    conn.execute("INSERT INTO agency_solicitation(buyer_id,native_ref,source,status) "
                 "VALUES (?,'RFP 24029','tchc_board','awarded')", (buyer,))
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT count(*),count(bid_price) FROM agency_bid WHERE result_stage='Evaluated main roster'") == [(6, 0)]
    assert not _rows(conn, "SELECT * FROM agency_award")
    assert _rows(conn, "SELECT status FROM agency_solicitation") == [(None,)]


def test_rated_thresholds_and_demand_allowance_are_separate_from_maintenance_prices(conn):
    seed_buyers(conn)
    award = _case("RFP 21096")["awards"]
    table = next(d for d in EVIDENCE["table"] if d["ref"] == "RFP 21096")
    other, = table["other"]
    _load(conn, other, award, bids=[other[5:]], count=4)
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT bid_price FROM agency_bid") == [(None,)]
    _load(conn, table["report"], award, bids=table["bids"], count=4)
    raw = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT bid_price,price_header FROM agency_bid WHERE status='compliant' ORDER BY 1") == [
            ("$6,659,440.00", "PM Service only"), ("$9,291,008.43", "PM Service only"),
        ]
        assert _rows(conn, "SELECT count(*),count(bid_price) FROM agency_bid WHERE status='non_compliant'") == [(2, 0)]
        assert _rows(conn, "SELECT award_amount,award_date FROM agency_award") == [("$6,909,440.00", "2021-12-09")]
        assert _rows(conn, "SELECT * FROM extraction_cache") == raw


def test_fire_group_award_is_not_a_bid_price_and_the_earlier_firm_withdrew(conn):
    seed_buyers(conn)
    table = next(d for d in EVIDENCE["table"] if d["ref"] == "RFP 23059")
    for other in table["other"]:
        _load(conn, other, [other[5:7]], bids=[other[5:]], count=3)
    _load(conn, table["report"], [("Oak Ridge Building Solutions Inc.", "$7,355,383.30")],
          bids=table["bids"], count=3)
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT status,bid_price FROM agency_bid WHERE native_ref='RFP 23059' ORDER BY 1") == [
        ("compliant", None), ("not_stated", None), ("withdrawn", None),
    ]
    assert _rows(conn, "SELECT count(*) FROM agency_award WHERE native_ref='RFP 23059'") == [(3,)]


@pytest.mark.parametrize("sha", [None, "unknown"])
def test_inconsistent_evidence_cannot_inherit_the_reviewed_roster(conn, sha):
    seed_buyers(conn)
    case = _case("RFP 23013")
    _load(conn, case["reports"][0], [("Other firm", "")], count=31, sha=sha)
    if sha:
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT supplier_name_raw,staff_report_url FROM agency_award") == [("Other firm", None)]
    else:
        with pytest.raises(RuntimeError, match="Changed TCHC award"):
            backfill_from_extraction(conn, "tchc")
    assert not _rows(conn, "SELECT * FROM agency_bid")


def test_narratives_add_only_named_submissions_and_preserve_the_withdrawal(conn):
    seed_buyers(conn)
    reports = EVIDENCE["submission"]
    assert len(reports) == 30
    assert sum(report.get("submissions", 0) for report in reports) == 190
    assert [e["report"][3] for e in reports if "submissions" not in e] == ["RFP 25267"]
    for entry in reports:
        assert min(entry["pages"]) > 0
        assert len(bytes.fromhex(entry["report"][1])) == 32
        cached = entry.get("cached_names", {})
        names = entry["bidders"]
        amounts = entry.get("cached_amounts", [entry.get("cached_amount")] * len(names))
        awards = [(cached.get(name, name), value) for name, value in zip(names, amounts, strict=True)]
        _load(conn, entry["report"], awards, bids=entry.get("existing", []), count=entry.get("submissions"),
              solicitation_type=entry["kind"], stage="single_stage", declared_compliant=entry.get("passed"))

    raw = _rows(conn, "SELECT * FROM extraction_cache")
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT count(*),count(DISTINCT native_ref),count(bid_price),count(lot) FROM agency_bid "
                       "WHERE result_stage='Named submission' AND status='not_stated'") == [(58, 28, 0, 0)]
    assert _rows(conn, "SELECT bidder_name_raw,bid_price,price_header FROM agency_bid "
                       "WHERE native_ref='REQUEST FOR PROPOSAL 24026'") == [
        ("Restorex Contracting Ltd.", None, None),
    ]
    assert _rows(conn, "SELECT native_ref,bidder_name_raw,result_stage,bid_price FROM agency_bid "
                       "WHERE native_ref IN ('RFP 22114-PP','25153-PP') ORDER BY 1") == [
        ("25153-PP", "Alpeza General Contracting Inc.", "Best and final offer", None),
        ("RFP 22114-PP", "Trinity Services Ltd.", "Qualified submission at 2195 Jane Street", None),
    ]
    assert not _rows(conn, "SELECT * FROM agency_award WHERE native_ref='RFP 25267'")
    assert _rows(conn, "SELECT bidder_name_raw,status FROM agency_bid WHERE native_ref='RFP 22034' ORDER BY 1") == [
        ("Ambient Mechanical Ltd.", "not_stated"),
        ("Firenza Plumbing & Heating Ltd.", "not_stated"),
        ("Richmond Mechanical Ltd.", "not_stated"),
        ("SNL Techlink", "withdrawn"),
        ("Sam’s Heating and Cooling Solution Ltd", "not_stated"),
        ("Smith and Long Limited", "not_stated"),
    ]
    assert _rows(conn, "SELECT count(*) FROM agency_bid") == [(61,)]
    before = _rows(conn, "SELECT id,native_ref,bidder_name_raw,report_url,first_seen FROM agency_bid ORDER BY id")
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT id,native_ref,bidder_name_raw,report_url,first_seen FROM agency_bid ORDER BY id") == before
    assert _rows(conn, "SELECT * FROM extraction_cache") == raw


@pytest.mark.parametrize(("ref", "received", "published"), [
    ("RFP 24116", 11, [
        ("Federated Building Maintenance Company Inc.", "$10,250,898.75"),
        ("Humberview Maintenance Group Ltd.", "$7,698,092.63"),
        ("Forest Ridge Landscaping Inc. o/a Urban Life Solutions", "$14,920,212.24"),
        ("Zegas Group Limited", "$8,726,794.81"),
        ("2218029 Ontario Ltd o/a Pro-Tech Property Maintenance & Construction", "$9,065,132.49"),
        ("Lomco Limited", "$14,159,070.00"),
        ("Executive Landscaping Ltd.", "$7,889,219.67"),
    ]),
    ("RFP 24146", 28, [
        ("Federated Building Maintenance Company Inc.", "$3,129,937.62"),
        ("Universal Cleaning and Painting Ltd.", "$4,012,198.16"),
        ("Lomco Limited", "$412,200.00"),
    ]),
    ("RFP 24073", 3, [
        ("Genworx Power System Inc.", "$2,168,701.00"),
        ("Megawatt Power Solutions Inc.", "$2,797,633.99"),
        ("Simson Maxwell Ltd.", "$1,146,700.00"),
    ]),
])
@pytest.mark.parametrize("swap_amounts", [False, True])
def test_group_totals_are_checked_but_never_used_as_bid_prices(conn, ref, received, published, swap_amounts):
    seed_buyers(conn)
    reports = [s["report"] for s in EVIDENCE["submission"] if s["report"][3] == ref]
    assert len(reports) == 1
    awards = published.copy()
    if swap_amounts:
        awards[0], awards[1] = (awards[0][0], awards[1][1]), (awards[1][0], awards[0][1])
    url = _load(conn, reports[0], awards, count=received, solicitation_type="RFP", stage="single_stage")
    if swap_amounts:
        with pytest.raises(RuntimeError, match="Changed TCHC submission evidence"):
            backfill_from_extraction(conn, "tchc")
        assert not _rows(conn, "SELECT * FROM agency_bid")
        return
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT supplier_name_raw,award_amount FROM agency_award ORDER BY 1") == sorted(awards)
    assert _rows(conn, "SELECT bidder_name_raw,bid_price,lot,report_url FROM agency_bid "
                       "WHERE status='not_stated' AND result_stage='Named submission' ORDER BY 1") == [
        (name, None, None, url) for name, _ in sorted(awards)
    ]


def test_submission_and_approval_keep_distinct_sources_when_board_report_arrives(conn):
    seed_buyers(conn)
    decision = _case("RFQ 21154-PP")
    board, committee = decision["reports"]
    report = _load(conn, committee, decision["awards"], count=5, solicitation_type="RFQ", stage="single_stage")
    backfill_from_extraction(conn, "tchc")
    bid = _rows(conn, "SELECT id,first_seen FROM agency_bid")
    _load(conn, board, decision["awards"], count=5)
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT id,first_seen FROM agency_bid") == bid
    assert _rows(conn, "SELECT bidder_name_raw,bid_price,report_url FROM agency_bid") == [
        ("Trinity Services Ltd.", None, report),
    ]
    assert _rows(conn, "SELECT award_amount,award_date,report_url FROM agency_award") == [
        ("$12,104,223.00", "2021-10-07", BASE + EVIDENCE["minutes"]["2021-10-07"][0] + "#page=10"),
    ]


@pytest.mark.parametrize("change", [
    {"count": 3},
    {"awards": [("Another firm", "$5,136,962.75")]},
    {"awards": [("Martinway Contracting Ltd.", "$1,100.00")]},
    {"bids": [("Martinway Contracting Ltd.", "$1,050,000", "compliant")]},
    {"stage": "prequalification"},
    {"solicitation_type": "RFQ"},
    {"invited_to_tender": ["Martinway Contracting Ltd."]},
    {"prequalified": ["Martinway Contracting Ltd."]},
])
def test_changed_submission_evidence_stops_the_rebuild(conn, change):
    seed_buyers(conn)
    report = next(s["report"] for s in EVIDENCE["submission"] if s["report"][3] == "RFP 25306")
    args = dict(awards=[("Martinway Contracting Ltd.", "$5,136,962.75")], count=4, solicitation_type="RFP",
                stage="single_stage")
    _load(conn, report, **(args | change))
    with pytest.raises(RuntimeError, match="Changed TCHC submission evidence"):
        backfill_from_extraction(conn, "tchc")
    assert not _rows(conn, "SELECT * FROM agency_bid")
    assert not _rows(conn, "SELECT * FROM agency_award")


def test_unreviewed_revision_does_not_gain_a_bid_from_its_award(conn):
    seed_buyers(conn)
    report = next(s["report"] for s in EVIDENCE["submission"] if s["report"][3] == "RFP 25306")
    _load(conn, report, [("Martinway Contracting Ltd.", "$5,136,962.75")], count=4, solicitation_type="RFP",
          stage="single_stage", sha="revised")
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT supplier_name_raw FROM agency_award") == [("Martinway Contracting Ltd.",)]
    assert not _rows(conn, "SELECT * FROM agency_bid")


def _water(conn, index, **changes):
    case = _case("RFP 23154")
    amount = "$40,000,000.00" if index == 0 else ""
    args = dict(awards=[(name, amount) for name, _ in case["awards"]],
                count=8, stage="single_stage", solicitation_type="RFP")
    return _load(conn, case["reports"][index], **(args | changes))


@pytest.mark.parametrize("pending", [0, 1])
def test_water_program_upgrades_eight_old_claims_only_when_both_sources_are_ready(conn, monkeypatch, pending):
    seed_buyers(conn)
    committee = _water(conn, 1)
    board = _water(conn, 0)
    with monkeypatch.context() as before:
        before.setattr(tchc_decisions, "review_contracts", lambda row, contracts, available: contracts)
        backfill_from_extraction(conn, "tchc")
    old = _rows(conn, "SELECT * FROM agency_award ORDER BY id")
    assert len(old) == 8
    stable = _rows(conn, "SELECT id,first_seen FROM agency_award WHERE award_amount IS NULL ORDER BY id")
    url = (board, committee)[pending]
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (url,))
    with pytest.raises(RuntimeError, match="Pending TCHC purchase"):
        backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT * FROM agency_award ORDER BY id") == old
    assert not _rows(conn, "SELECT * FROM agency_bid")
    digest = _case("RFP 23154")["reports"][pending][1]
    conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (digest, url))
    raw = _rows(conn, "SELECT * FROM extraction_cache")
    vote = BASE + EVIDENCE["minutes"]["2024-04-22"][0] + "#page=8"
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT id,first_seen FROM agency_award ORDER BY id") == stable
        assert _rows(conn, "SELECT award_date,report_url,staff_report_url,count(*),count(award_amount),"
                           "count(award_amount_numeric) FROM agency_award GROUP BY 1,2,3") == [
            ("2024-04-22", vote, board, 4, 0, 0),
        ]
        assert _rows(conn, "SELECT report_url,result_stage,count(*),count(bid_price) "
                           "FROM agency_bid GROUP BY 1,2") == [(board, "Evaluated main roster", 4, 0)]
        assert _rows(conn, "SELECT * FROM extraction_cache") == raw


@pytest.mark.parametrize("changes", [
    {"sha": "revised"},
    {"count": 9},
    {"stage": "prequalification"},
    {"prequalified": ["Another firm"]},
    {"awards": [("Another firm", "$40,000,000.00")]},
    {"awards": [(name, "$10,000,000.00") for name, _ in _case("RFP 23154")["awards"]]},
    {"bids": [("Summit Building Solutions", "$3,500", "compliant")]},
])
def test_changed_water_report_cannot_supersede_an_existing_roster(conn, changes):
    seed_buyers(conn)
    _water(conn, 1)
    backfill_from_extraction(conn, "tchc")
    old = _rows(conn, "SELECT * FROM agency_award")
    assert len(old) == 4
    _water(conn, 0, **changes)
    with pytest.raises(RuntimeError, match="TCHC"):
        backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT * FROM agency_award") == old


def test_vendor_qualification_approves_roster_only_and_never_creates_bids(conn):
    seed_buyers(conn)
    case = _case("RFVQ 25190")
    board, committee = case["reports"]
    _load(conn, board, case["awards"], count=20, stage="single_stage", solicitation_type="RFSQ")
    _load(conn, committee, [(name, "up to $52,500,000") for name, _ in case["awards"]],
          count=20, stage="single_stage", solicitation_type="RFSQ")
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT award_date,count(*),count(award_amount) FROM agency_award GROUP BY 1") == [
        ("2025-12-11", 4, 0),
    ]
    assert not _rows(conn, "SELECT * FROM agency_bid")


@pytest.mark.parametrize("original", [False, True])
def test_approved_plumbing_change_keeps_the_original_award_separate(conn, original):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    case = _case("RFP 22037")
    board, committee = case["reports"]
    title = board[5]["title"]
    if original:
        _load(conn, ["original.pdf", "original", 1, "VAC 22459/RFP 22037", "2022-12-08"],
              [("Capital PH Ltd.", "")], title="Demand Maintenance Services – Plumbing")
    else:
        conn.execute("INSERT INTO agency_solicitation(buyer_id,native_ref,title,source) "
                     "VALUES (?,'RFP 22037',?,'tchc_board')", (buyer, title))
    for report in (committee, board):
        _load(conn, report, [(name, report[5]["amount"]) for name, _ in case["awards"]],
              stage="single_stage", solicitation_type="RFP", title=title)
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT native_ref,award_date,count(*),count(award_amount),count(lot) "
                           "FROM agency_award GROUP BY 1,2 ORDER BY 1") == (
            [("RFP 22037", "2022-12-08", 1, 0, 0)] if original else []
        ) + [("TCHC:2026-15", "2026-04-28", 5, 0, 0)]
        assert _rows(conn, "SELECT count(*) FROM agency_solicitation") == [(2 if original else 1,)]
        assert "RFP 22037" in conn.execute(
            "SELECT title FROM agency_solicitation WHERE native_ref='TCHC:2026-15'"
        ).fetchone()[0]
        assert not _rows(conn, "SELECT * FROM agency_bid")


def _elevators(conn, *, change=None):
    detail, pac = _case("RFP 24016")["reports"]
    staff = _load(conn, detail, _case("RFP 24016")["awards"], count=5, stage="single_stage",
                  solicitation_type="RFP", title="Elevator Modernization and Maintenance of 31 Elevators "
                                                 "in 15 TCHC Buildings")
    contracts = [{} for _ in range(17)]
    for slot, ref, kind, day, count, pairs in (
        (5, "RFVQ 24008", "unknown", "2024-04-23", 21, [
            ("2794958 Ontario Ltd. o/a Baritewazw", "$3,187,500.00"), ("Pandora General Contracting Inc.", None),
            ("Takeoff Moving Company Inc.", None), ("Top Toronto Movers", None),
        ]),
        (11, "RFP 24016", "RFP", "2024-05-15", 5, [
            ("965046 Ontario Inc. o/s Quality Allied Elevator", "$8,081,381.85"),
            ("Trident Elevator Company Ltd.", None),
        ]),
    ):
        awards = [dict(supplier_name=name, amount_raw=price) for name, price in pairs]
        contracts[slot - 1] = dict(reference=ref, decision_date=day, declared_submissions=count,
                                   stage="single_stage", solicitation_type=kind, awards=awards,
                                   bids=[dict(a, status="not_stated") for a in awards])
    contracts[10]["title"] = "Elevator modernization and maintenance of 31 elevators (15 TCHC buildings)"
    contracts[5] = dict(reference="RFP 23171-PP", decision_date="2024-05-10",
                        awards=[dict(supplier_name="Trinity Services Ltd.", amount_raw="$6,776,915.00")])
    contracts[16] = dict(awards=[dict(supplier_name="Other purchase", amount_raw="$150")])
    if change:
        change(contracts)
    url = BASE + pac[0]
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?,'agency_board',?)", (url, pac[1]))
    db.mark_extracted(conn, pac[1], EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    return staff, url


def test_pac_total_never_becomes_a_supplier_price_or_a_second_award(conn):
    seed_buyers(conn)
    staff, pac = _elevators(conn)
    before = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT count(*),count(bid_price),count(bid_price_numeric),report_url "
                           "FROM agency_bid GROUP BY 4") == [(6, 0, 0, pac)]
        assert _rows(conn, "SELECT award_date,award_amount,staff_report_url FROM agency_award "
                           "WHERE native_ref='RFP 24016' ORDER BY 2") == [
            ("2024-05-28", "$3,185,550.09", staff), ("2024-05-28", "$4,895,831.76", staff),
        ]
        assert _rows(conn, "SELECT count(*),count(award_amount) FROM agency_award "
                           "WHERE native_ref='RFVQ 24008'") == [(4, 0)]
        assert _rows(conn, "SELECT native_ref,award_amount FROM agency_award "
                           "WHERE supplier_name_raw='Other purchase'") == [(pac + "#17", "$150")]
        assert _rows(conn, "SELECT * FROM extraction_cache") == before


@pytest.mark.parametrize("change", [
    lambda cs: cs[4]["awards"][0].update(amount_raw="$54.00"),
    lambda cs: cs[10]["bids"][1].update(amount_raw="$54.00"),
    lambda cs: cs[10].update(title="A different site"),
    lambda cs: cs[15].update(reference="RFP-24016"),
    lambda cs: cs.pop(),
])
def test_unexpected_pac_amounts_or_repeated_references_abort_the_review(conn, change):
    seed_buyers(conn)
    _elevators(conn, change=change)
    with pytest.raises(RuntimeError, match="Changed TCHC purchase"):
        backfill_from_extraction(conn, "tchc")
    assert not _rows(conn, "SELECT * FROM agency_award")
    assert not _rows(conn, "SELECT * FROM agency_bid")


def _leslie(conn, slot, **changes):
    case = _case("TCHC:2021-03")
    report = case["reports"][slot]
    args = dict(title=report[5]["title"], solicitation_type="sole_source", stage="single_stage")
    return _load(conn, report, case["awards"], **(args | changes))


@pytest.mark.parametrize("slots", [(0,), (1,), (0, 1), (1, 0)])
def test_leslie_finch_confirmation_distinguishes_one_approval_from_the_committee_proposal(conn, slots):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    sources = {index: _leslie(conn, index) for index in slots}
    case = _case("TCHC:2021-03")
    committee = case["reports"][1]
    if 1 in slots:
        # The earlier extraction used the committee URL and its incorrect 2020 date.
        db.upsert_row(conn, AgencySolicitation(
            buyer, sources[1], committee[5]["title"], "awarded", source="tchc_board",
        ), overwrite=False)
        db.upsert_row(conn, AgencyAward(
            buyer, sources[1], "The Atmospheric Fund", "$7,821,068.00", award_date="2020-01-21",
            source="tchc_board", report_url=sources[1],
        ), overwrite=False)
    cache = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT native_ref FROM agency_solicitation") == [("TCHC:2021-03",)]
        assert _rows(conn, """
            SELECT native_ref,supplier_name_raw,award_amount,award_date,report_url,staff_report_url FROM agency_award
        """) == [(
            "TCHC:2021-03", "The Atmospheric Fund", "$7,821,068.00", "2021-02-26",
            BASE + case["confirmation"][0] + "#page=5", sources[min(slots)],
        )]
        assert not list(conn.execute("SELECT * FROM agency_bid"))
        assert _rows(conn, "SELECT * FROM extraction_cache") == cache


@pytest.mark.parametrize("problem", ["pending", "digest", "title", "bid"])
def test_incomplete_or_changed_leslie_report_protects_previously_approved_evidence(conn, problem):
    seed_buyers(conn)
    board = _leslie(conn, 0)
    backfill_from_extraction(conn, "tchc")
    before = _rows(conn, "SELECT * FROM agency_award")
    if problem == "pending":
        conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (board,))
        _leslie(conn, 1)
    else:
        _leslie(conn, 1, **{
            "digest": {"sha": "different"},
            "title": {"title": "Other work"},
            "bid": {"bids": [("Other", "", "not_stated")]},
        }[problem])
    with pytest.raises(RuntimeError, match="TCHC"):
        backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT * FROM agency_award") == before


@pytest.mark.parametrize("prior", [False, True])
def test_nova_phase_two_is_a_recommendation_without_evidence_of_board_approval(conn, prior):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    case = _case("BIFAC:2025-60")
    report, = case["reports"]
    name, amount = case["awards"][0]
    assert (name, amount) == ("KPMG LLP", "$2,272,802.00")
    title = report[5]["title"]
    url = _load(conn, report, case["awards"], title=title, stage="single_stage", solicitation_type="sole_source")
    # A separate approved purchase should survive reconciliation.
    _leslie(conn, 0)
    if prior:
        db.upsert_row(conn, AgencySolicitation(
            buyer, case["ref"], title, "awarded", source="tchc_board",
        ), overwrite=False)
        db.upsert_row(conn, AgencyAward(
            buyer, case["ref"], name, amount, award_date="2025-07-07", source="tchc_board", report_url=url,
        ), overwrite=False)
    before = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT native_ref FROM agency_solicitation") == [("TCHC:2021-03",)]
        assert _rows(conn, "SELECT native_ref FROM agency_award") == [("TCHC:2021-03",)]
        assert _rows(conn, "SELECT * FROM extraction_cache") == before


def test_moss_park_electrical_change_does_not_claim_the_termite_tender(conn):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    case = next(c for c in EVIDENCE["decision"] if c.get("change") == "TCHC:2022-76")
    report, = case["reports"]
    old_ref, title = report[3], report[5]["title"]
    assert old_ref == "RFP 19173"
    url = _load(conn, report, case["awards"], title=title, stage="single_stage", solicitation_type="RFP")
    db.upsert_row(conn, AgencySolicitation(
        buyer, old_ref, title, "awarded", source="tchc_board",
    ), overwrite=False)
    db.upsert_row(conn, AgencyAward(
        buyer, old_ref, "Martinway Contracting Ltd.", "$34,867.86", award_date="2022-12-08", source="tchc_board",
        report_url=url,
    ), overwrite=False)
    before = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT native_ref,title,portal_url FROM agency_solicitation") == [
            ("TCHC:2022-76", title, None),
        ]
        assert _rows(conn, """
            SELECT native_ref,supplier_name_raw,award_amount,award_date,staff_report_url FROM agency_award
            WHERE report_url LIKE '%december_8_2022_final_1_1_a.pdf#page=10'
        """) == [("TCHC:2022-76", "Martinway Contracting Ltd.", "$34,867.86", "2022-12-08", url)]
        assert _rows(conn, "SELECT * FROM extraction_cache") == before


def _ipm_report(conn, report, awards, **changes):
    fields = {"title": report[5]["title"], "solicitation_type": "RFP", "stage": "single_stage"}
    fields.update(changes)
    return _load(conn, report, awards, **fields)


@pytest.mark.parametrize("current", ["vote", "history", None])
@pytest.mark.parametrize("existing", ["vote", "history", "reviewed", "linked"])
def test_pest_roster_heading_upgrades_only_the_two_original_titles(conn, current, existing):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    vote = _case("RFP 18037")
    records = {"vote": (vote["reports"][0], vote["awards"]), "history": (EVIDENCE["pest"]["report"], [])}
    old = records.get(existing, records["vote"])[0][5]["title"]
    if existing == "reviewed":
        old = "Separately reviewed pest control contract"
    link = "https://example.org/notice" if existing == "linked" else None
    db.upsert_row(conn, AgencySolicitation(buyer, "RFP 18037", old, portal_url=link, source="tchc_board"),
                  overwrite=False)
    if current:
        _ipm_report(conn, *records[current])
    else:
        # A report awaiting extraction must not trigger the title repair.
        path, sha, *_ = records["vote"][0]
        conn.execute("INSERT INTO background_pdf (url,sha256,kind) VALUES (?,?,'agency_board')", (BASE + path, sha))
        _load(conn, ["unrelated.pdf", "unrelated", 1, "RFP 12345", ""], [["A", "$1"]])
    expected = vote["title"] if current and existing in records else old
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, """
            SELECT title,portal_url FROM agency_solicitation WHERE native_ref='RFP 18037'
        """) == [(expected, link)]


@pytest.mark.parametrize("earlier", ["vote", "history"])
def test_pest_rosters_and_extension_remain_separate_when_either_report_arrives_first(conn, earlier):
    seed_buyers(conn)
    vote = _case("RFP 18037")
    records = {
        "history": (EVIDENCE["pest"]["report"], []),
        "vote": (vote["reports"][0], vote["awards"]),
    }
    first = _ipm_report(conn, *records[earlier])
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT count(*) FROM agency_award") == [(5,)]
    other = "history" if earlier == "vote" else "vote"
    later = _ipm_report(conn, *records[other])
    source = {earlier: first, other: later}
    cache = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, """
            SELECT native_ref,award_date,report_url,staff_report_url,count(*),count(award_amount)
            FROM agency_award GROUP BY 1,2,3,4 ORDER BY 2
        """) == [
            ("RFP 18037", "2018-07-31", tchc_awards.url("2018") + "#page=2", source["history"], 2, 0),
            ("RFP 18442", "2019-05-28", tchc_awards.url("2019") + "#page=2", source["history"], 3, 0),
            ("RFP 18037", "2023-07-17", BASE + EVIDENCE["minutes"]["2023-07-17"][0] + "#page=13",
             source["vote"], 5, 0),
        ]
        assert _rows(conn, """
            SELECT supplier_name_raw FROM agency_award WHERE award_date<'2020' ORDER BY 1
        """) == [
            ("Advantage Pest Control Inc.",), ("Metro King Pest Control",), ("Pest Control Plus",),
            ("Safe Guard 24/7 Inc.",), ("Terminix Canada",),
        ]
        assert _rows(conn, """
            SELECT native_ref,title FROM agency_solicitation ORDER BY 1
        """) == [
            ("RFP 18037", "Integrated pest management services and extensions"),
            ("RFP 18442", "Additional contractors for integrated pest management services"),
        ]
        assert not _rows(conn, "SELECT * FROM agency_bid")
        assert _rows(conn, "SELECT * FROM extraction_cache") == cache


@pytest.mark.parametrize("problem", ["hash", "title", "award", "bid", "vendor", "repeat"])
def test_changed_pest_contract_or_roster_keeps_the_already_recorded_extension(conn, monkeypatch, problem):
    seed_buyers(conn)
    vote = _case("RFP 18037")
    _ipm_report(conn, vote["reports"][0], vote["awards"])
    backfill_from_extraction(conn, "tchc")
    prior = _rows(conn, "SELECT * FROM agency_award")
    rows = EVIDENCE["pest"]["rosters"]
    report = EVIDENCE["pest"]["report"]
    fields = {
        "hash": {"sha": "updated"}, "title": {"title": "other work"},
        "bid": {"bids": [("Other", "$1", "not_stated")]},
    }.get(problem, {})
    _ipm_report(conn, report, [("Other", "$1")] if problem == "award" else [], **fields)
    if problem == "vendor":
        monkeypatch.setitem(rows[0], "suppliers", ["Pest Control Plus", "pest control plus"])
    if problem == "repeat":
        monkeypatch.setitem(EVIDENCE["pest"], "rosters", [*rows, rows[0]])
    with pytest.raises(RuntimeError, match="TCHC"):
        backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT * FROM agency_award") == prior


@pytest.mark.parametrize("pending", ["history", "vote"])
def test_pending_replacement_preserves_both_older_program_rosters_and_the_extension(conn, pending):
    seed_buyers(conn)
    vote = _case("RFP 18037")
    urls = {
        "history": _ipm_report(conn, EVIDENCE["pest"]["report"], []),
        "vote": _ipm_report(conn, vote["reports"][0], vote["awards"]),
    }
    backfill_from_extraction(conn, "tchc")
    snapshot = "SELECT id,native_ref,award_date,report_url,staff_report_url FROM agency_award ORDER BY id"
    prior = _rows(conn, snapshot)
    assert len(prior) == 10
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (urls[pending],))
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, snapshot) == prior


_SEPTEMBER = {
    "RFP 21102-PP": (7, "Martinway Contracting Ltd.", "$3,977,414,21", None, 12),
    "RFP 21084-PP": (10, "Budget Environmental Disposal Inc.", "$4,959,650.00", 4959650, 13),
    "RFPQ 21166-PP": (7, "Adco Building Restoration Ltd.", "$3,653,235.00", 3653235, 15),
}


def _september(conn, ref, **changes):
    case = _case(ref)
    report, = case["reports"]
    check = report[5]
    fields = dict(title=check["title"], count=_SEPTEMBER[ref][0], solicitation_type="RFP", stage="single_stage")
    fields.update(changes)
    return _load(conn, report, fields.pop("awards", case["awards"]), **fields)


def test_september_2021_committee_vote_and_explicit_lowest_submissions(conn):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    day = "2021-09-02"
    minutes, digest = EVIDENCE["minutes"][day]
    assert digest == "45b026fd22917ec2414ceb99165b93ea729cdc125d8536cfd15ce5714a789b29"
    sources = {ref: _september(conn, ref) for ref in _SEPTEMBER}
    # The previous import used the August 5 recommendation as the award day.
    name, price = _SEPTEMBER["RFP 21084-PP"][1:3]
    db.upsert_row(conn, AgencyBid(
        buyer, "RFP 21084-PP", name, source="tchc_board", status="not_stated",
        result_stage="Named submission", report_url=sources["RFP 21084-PP"],
    ), overwrite=False)
    db.upsert_row(conn, AgencyAward(
        buyer, "RFP 21084-PP", name, price, source="tchc_board", award_date="2021-08-05",
        report_url=sources["RFP 21084-PP"],
    ), overwrite=False)
    original = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, """
            SELECT native_ref,bidder_name_raw,status,result_stage,bid_price,report_url FROM agency_bid ORDER BY 1
        """) == [
            (ref, _SEPTEMBER[ref][1], "compliant", "Lowest-priced submission", None, sources[ref])
            for ref in sorted(_SEPTEMBER)
        ]
        assert _rows(conn, """
            SELECT native_ref,supplier_name_raw,award_amount,award_amount_numeric,award_date,report_url,
                   staff_report_url FROM agency_award ORDER BY 1
        """) == [
            (ref, name, raw, num, day, BASE + minutes + f"#page={page}", sources[ref])
            for ref, (_, name, raw, num, page) in sorted(_SEPTEMBER.items())
        ]
        assert not _rows(conn, "SELECT * FROM agency_solicitation WHERE native_ref LIKE '%21002%' OR portal_url IS NOT NULL")
        assert _rows(conn, "SELECT * FROM extraction_cache") == original


@pytest.mark.parametrize("ref", list(_SEPTEMBER))
@pytest.mark.parametrize("changes", [
    {"sha": "changed"}, {"count": 8}, {"title": "Other work"}, {"declared_compliant": 1},
    {"awards": [("Another supplier", "$3,977,414.21")]}, {"bids": [("Another supplier", "$5.00", "compliant")]},
])
def test_september_2021_committee_requires_the_reviewed_submission_and_vote(conn, ref, changes):
    seed_buyers(conn)
    _september(conn, ref, **changes)
    with pytest.raises(RuntimeError, match="TCHC"):
        backfill_from_extraction(conn, "tchc")
    assert not _rows(conn, "SELECT id FROM agency_bid")
    assert not _rows(conn, "SELECT id FROM agency_award")


def _current_contract(conn, ref, **changes):
    case = _case(ref)
    report, = case["reports"]
    check = report[5]
    args = dict(
        awards=case["awards"], count=check.get("received"), title=check["title"],
        solicitation_type=check["kind"], stage="single_stage",
    )
    if ref == "RFP 21325":
        args["bids"] = [("a.p.i. Alarm Inc.", "$5,758,661.18", "compliant")]
    args.update(changes)
    return _load(conn, report, **args)


def test_uniform_ceiling_and_priced_fire_proposal_have_distinct_authorities(conn):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    uniform = _current_contract(conn, "RFP 20118")
    alarm = _current_contract(conn, "RFP 21325")
    db.upsert_row(conn, AgencyBid(
        buyer, "RFP 20118", "More Uniforms Inc.", source="tchc_board", report_url=uniform,
        status="not_stated", result_stage="Named submission",
    ), overwrite=False)
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, """
            SELECT native_ref,bidder_name_raw,status,result_stage,bid_price,report_url FROM agency_bid ORDER BY 1
        """) == [
            ("RFP 20118", "More Uniforms Inc.", "compliant", "Lowest-priced submission", None, uniform),
            ("RFP 21325", "a.p.i. Alarm Inc.", "compliant", None, "$5,758,661.18", alarm),
        ]
        assert _rows(conn, """
            SELECT native_ref,supplier_name_raw,award_amount,award_date,report_url,staff_report_url
            FROM agency_award ORDER BY 1
        """) == [
            ("RFP 111/14", "a.p.i. Alarm Inc.", "$3,524,823.00", None, alarm + "#page=2", alarm),
            ("RFP 20118", "More Uniforms Inc.", "$1,100,000.00", "2021-03-26",
             BASE + EVIDENCE["minutes"]["2021-03-26"][0] + "#page=6", uniform),
            ("RFP 21325", "a.p.i. Alarm Inc.", "$5,758,661.18", "2022-06-28",
             BASE + EVIDENCE["minutes"]["2022-06-28"][0] + "#page=8", alarm),
        ]


@pytest.mark.parametrize("change", [
    {"sha": "replaced"}, {"count": 2}, {"title": "Different project"}, {"bids": []},
    {"bids": [("API Alarm Inc.", "$5,758,661.18", "compliant")]},
    {"bids": [("a.p.i. Alarm Inc.", "$3,524,823.00", "compliant")]},
    {"awards": [("a.p.i. Alarm Inc.", "$5,758,661")]},
])
def test_alarm_history_requires_an_exact_renewal_report(conn, change):
    seed_buyers(conn)
    _current_contract(conn, "RFP 21325", **change)
    with pytest.raises(RuntimeError, match="TCHC"):
        backfill_from_extraction(conn, "tchc")
    assert not _rows(conn, "SELECT id FROM agency_award")


def test_minutes_confirm_two_november_fire_group_votes_and_an_independent_electrical_direct_award(conn):
    seed_buyers(conn)
    source = _current_contract(conn, "BIFAC:2023-131")
    day = "2023-11-02"
    minutes, digest = EVIDENCE["minutes"][day]
    assert digest == "c094988ee0dac595f59c7e8b777a9029ebce9fef33c574f8895a7a2b9d1e6182"
    for decision in EVIDENCE["decision"]:
        if decision["ref"] == "RFP 23059" and str(decision.get("date")) == day:
            for report in decision["reports"]:
                _load(conn, report, decision["awards"])
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, """
            SELECT supplier_name_raw,award_amount,award_date,report_url FROM agency_award ORDER BY report_url
        """) == [
            ("Greater Toronto Fire Protection", "$4,759,767.85", day, BASE + minutes + "#page=17"),
            ("Oak Ridge Building Solutions Inc.", "$4,800,000.00", day, BASE + minutes + "#page=18"),
            ("Electrical Safety Authority", "$4,160,487.00", day, BASE + minutes + "#page=19"),
        ]
        assert _rows(conn, "SELECT staff_report_url FROM agency_award WHERE native_ref='BIFAC:2023-131'") == [(source,)]
        assert not _rows(conn, "SELECT id FROM agency_bid")

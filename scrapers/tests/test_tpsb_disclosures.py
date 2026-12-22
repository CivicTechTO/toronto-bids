"""Review printed references, annual roll-ups and contract extensions together."""

import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.models import AgencyAward, AgencySolicitation, BackgroundPdf
from toronto_bids.sources import tpsb_disclosures
from toronto_bids.store import db


_UPLOADS = "https://tpsb.ca/wp-content/uploads/"
_ARCHIVE = _UPLOADS + "download-manager-files/"
_MOBILE = _UPLOADS + "2026/10/Public-Minutes-July-23-2026_.pdf#page=321"
_PURCHASES = _UPLOADS + "2026/10/Public-Minutes-July-23-2026_.pdf#page=326"
_SOFTCHOICE = _ARCHIVE + "23public_minutes_may2.pdf#page=293"
_SOFTCHOICE_TITLE = "Microsoft Licenses (co-operative procurement, lead agency O.E.C.M.)"
_FOOTWEAR = _UPLOADS + "2026/04/PUBLIC_MINUTES_MAY18-1.pdf#page=208"
_EMERGENCY = _ARCHIVE + "fbminutes_apr20_public.pdf#page=69"
_LIGHTS = _UPLOADS + "2026/04/PUBLIC_MINUTES_MARCH-02.pdf#page=111"
_WAN = _ARCHIVE + "5cpublic_minutes_oct22.pdf#page=98"
_BELL_REF = "RFP #2104-09-3006"


@pytest.fixture
def staged(conn):
    buyer = seed_buyers(conn)["toronto-police-service"]
    reports = {}
    for path, digest in tpsb_disclosures.manifest()["annual_packages"].items():
        db.upsert_row(conn, BackgroundPdf(
            _UPLOADS + path, kind="agency_board", sha256=digest,
        ), overwrite=False)
    for group in tpsb_disclosures.reviews():
        for entry in group["reports"]:
            if "minutes" in entry:
                path, digest = entry["minutes"]
                db.upsert_row(conn, BackgroundPdf(
                    _UPLOADS + path.split("#")[0], kind="agency_board", sha256=digest,
                ), overwrite=False)
            url = _UPLOADS + entry["path"]
            key = (url, entry["sha256"])
            claims = reports.setdefault(key, [{} for _ in range(entry.get("count", 1))])
            claims[entry.get("position", 1) - 1] = {
                "title": entry["title"], "reference": entry.get("reference"),
                "decision_date": entry.get("date"),
                "awards": [{"supplier_name": entry["supplier"], "amount_raw": entry["amount"]}],
            }
    for (url, digest), claims in reports.items():
        # Give adjacent, unreviewed items their own award and fallback positions.
        for position, claim in enumerate(claims, 1):
            if not claim:
                claim.update(awards=[dict(supplier_name=f"Neighbour {position}", amount_raw="$5")])
        db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
        db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": claims}))
    return buyer


def _amounts(conn, reference):
    return list(map(tuple, conn.execute("""
        SELECT award_date, award_amount_numeric FROM agency_award
        WHERE native_ref=? ORDER BY award_date
    """, (reference,))))


def test_annual_total_is_replaced_by_two_distinct_decisions(conn, staged):
    db.upsert_row(conn, AgencySolicitation(
        staged, _SOFTCHOICE + "#1", title=_SOFTCHOICE_TITLE, source="tpsb_board",
    ), overwrite=False)
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        assert _amounts(conn, "P190/20") == [("2020-11-24", 13000000), ("2021-06-24", 8760000)]
        assert not conn.execute("SELECT 1 FROM agency_award WHERE award_amount_numeric=21760000").fetchone()
        assert not conn.execute(
            "SELECT 1 FROM agency_solicitation WHERE native_ref=?", (_SOFTCHOICE + "#1",)
        ).fetchone()
        assert _amounts(conn, _SOFTCHOICE + "#2") == [(None, 5)]


def test_mobile_suppliers_share_a_decision_and_keep_the_disclosure(conn, staged):
    backfill_from_extraction(conn, "tpsb")
    rows = conn.execute("""
        SELECT supplier_name_raw, award_amount_numeric, award_date, report_url, staff_report_url
        FROM agency_award WHERE native_ref='P2025-0304-10.0' ORDER BY supplier_name_raw
    """)
    decision = _ARCHIVE + "b5public_minutes_march_4_2025.pdf#page=10"
    assert list(map(tuple, rows)) == [
        ("Bell Mobility Inc.", 2700000, "2025-03-04", decision, _MOBILE),
        ("Rogers Communications Canada Inc.", 5500000, "2025-03-04", decision, _MOBILE),
    ]
    assert _amounts(conn, _MOBILE + "#11") == [(None, 5)]


def test_footwear_uses_both_initial_estimates_instead_of_the_extended_total(conn, staged):
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        rows = conn.execute("""
            SELECT supplier_name_raw, award_amount_numeric, award_date, lot, report_url, staff_report_url
            FROM agency_award WHERE native_ref='P122/17' ORDER BY supplier_name_raw
        """)
        decision = _ARCHIVE + "a3minutes_may23_public.pdf#page=11"
        assert list(map(tuple, rows)) == [
            ("The Shoe Network Inc.", 1000000, "2017-05-23", "Items 4 and 7", decision, _FOOTWEAR),
            ("Universal Safety Inc.", 140000, "2017-05-23", "Item 5", decision, _FOOTWEAR),
        ]
        assert not _amounts(conn, _FOOTWEAR + "#3")
        assert _amounts(conn, _FOOTWEAR + "#2") == [(None, 5)]
        assert not conn.execute("SELECT 1 FROM agency_bid WHERE native_ref='P122/17'").fetchone()


def test_mounting_hardware_purchase_and_extension_are_separate_unpriced_votes(conn, staged):
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        rows = conn.execute("""
            SELECT native_ref, award_date, award_amount, report_url, staff_report_url
            FROM agency_award WHERE supplier_name_raw='D&R Electronics' ORDER BY award_date
        """)
        assert list(map(tuple, rows)) == [
            ("P53/16", "2016-03-17", None, _ARCHIVE + "19minutes_mar17_public.pdf#page=66", _EMERGENCY),
            ("P168/18", "2018-08-23", None, _ARCHIVE + "78minutes_public_august23.pdf#page=9", _LIGHTS),
            (_LIGHTS, "2023-03-02", "$2.0M", _LIGHTS.split("#")[0] + "#page=10", _LIGHTS),
        ]
        assert not _amounts(conn, _EMERGENCY + "#12")
        assert _amounts(conn, _EMERGENCY + "#13") == [(None, 5)]
        assert not _amounts(conn, _LIGHTS + "#1")
        assert not _amounts(conn, _PURCHASES + "#16")


def test_network_disclosure_does_not_duplicate_the_city_contract(conn, staged):
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        rows = conn.execute("""
            SELECT native_ref, award_amount, award_date, report_url, staff_report_url
            FROM agency_award WHERE supplier_name_raw='Bell Canada'
        """)
        assert list(map(tuple, rows)) == [
            (_BELL_REF, "approximately $1.3 Million annually", "2020-10-22",
             _ARCHIVE + "5cpublic_minutes_oct22.pdf#page=8", _WAN),
        ]
        assert not _amounts(conn, _MOBILE + "#8")
        assert _amounts(conn, _MOBILE + "#7") == [(None, 5)]
        assert len(_amounts(conn, "P2025-0304-10.0")) == 2


@pytest.mark.parametrize("source, reference, fallback, amount", [
    ("a3minutes_may23_public.pdf", "P122/17", _FOOTWEAR + "#3", "$3.015M"),
    ("19minutes_mar17_public.pdf", "P53/16", _EMERGENCY + "#12", "$634,746"),
    ("78minutes_public_august23.pdf", "P168/18", _LIGHTS, "$2.0M"),
    ("5cpublic_minutes_oct22.pdf", _BELL_REF, _MOBILE + "#8", "$1,512,931*"),
])
def test_missing_decision_keeps_annual_facts_until_source_returns(conn, staged, source, reference, fallback, amount):
    url = _ARCHIVE + source
    conn.execute("UPDATE background_pdf SET http_status=404 WHERE url=?", (url,))
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        assert conn.execute(
            "SELECT award_amount FROM agency_award WHERE native_ref=?", (fallback,)
        ).fetchone()[0] == amount
        if reference == _BELL_REF:
            assert conn.execute(
                "SELECT report_url FROM agency_award WHERE native_ref=?", (reference,)
            ).fetchone()[0] == _WAN
        else:
            assert not _amounts(conn, reference)
    conn.execute("UPDATE background_pdf SET http_status=NULL WHERE url=?", (url,))
    backfill_from_extraction(conn, "tpsb")
    assert _amounts(conn, reference)
    if fallback == _LIGHTS:
        assert _amounts(conn, fallback) == [("2023-03-02", None)]
    else:
        assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref=?", (fallback,)).fetchone()


@pytest.mark.parametrize("supplier, amount, date, reference", [
    ("Universal Safety Inc.", "$140,000", "2017-05-23", "Other"),
    ("The Shoe Network Inc.", "$1,000,000", "2017-05-23", "Other"),
    ("D&R Electronics", None, "2018-08-23", "P168/18"),
])
def test_conflicting_decision_rejected_before_replacing_a_purchase(conn, staged, supplier, amount, date, reference):
    db.upsert_row(conn, AgencyAward(
        staged, reference, supplier, amount, award_date=date, source="merx",
    ), overwrite=False)
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="Duplicate Toronto Police decision"):
        backfill_from_extraction(conn, "tpsb")
    assert conn.total_changes == before


def test_changed_footwear_package_cannot_replace_existing_lots_on_replay(conn, staged):
    backfill_from_extraction(conn, "tpsb")
    before = _snapshot(conn)
    conn.execute("UPDATE background_pdf SET sha256='changed' WHERE url=?", (_FOOTWEAR.split("#")[0],))
    with pytest.raises(RuntimeError, match="Toronto Police disclosure"):
        backfill_from_extraction(conn, "tpsb")
    assert _snapshot(conn) == before


def test_changed_annual_claim_with_closing_date_is_not_a_pure_purchase(conn, staged):
    digest = conn.execute("SELECT sha256 FROM background_pdf WHERE url=?", (_EMERGENCY,)).fetchone()[0]
    record = json.loads(conn.execute(
        "SELECT result_json FROM extraction_cache WHERE sha256=?", (digest,)
    ).fetchone()[0])
    record["contracts"][11]["closed_date"] = "2016-03-01"
    conn.execute("UPDATE extraction_cache SET result_json=? WHERE sha256=?", (json.dumps(record), digest))
    backfill_from_extraction(conn, "tpsb")
    assert not _amounts(conn, "P53/16")
    assert _amounts(conn, _EMERGENCY + "#12") == [(None, 634746)]
    assert _amounts(conn, "P168/18") == [("2018-08-23", None)]


def test_correct_initial_amounts_and_preserve_disclosed_option_purchase(conn, staged):
    before = conn.execute("SELECT result_json FROM extraction_cache ORDER BY sha256").fetchall()
    backfill_from_extraction(conn, "tpsb")
    assert _amounts(conn, "1109645-09") == [("2021-11-23", 32900), ("2024-11-12", 38850)]
    assert _amounts(conn, "9144-01-7589") == [("2021-09-27", 1096500), ("2024-11-12", 1265200)]
    assert _amounts(conn, "1161250-15B") == [("2019-05-30", 160000)]
    assert _amounts(conn, "11266853-12") == [(None, 802569), ("2018-10-25", None), ("2023-10-19", 1451058)]
    option = conn.execute("""
        SELECT supplier_name_raw, report_url FROM agency_award
        WHERE native_ref='11266853-12' AND award_amount_numeric=802569
    """).fetchone()
    assert tuple(option) == ("Versaterm Public Safety Inc.", _PURCHASES)
    for position in (16, 29, 35, 50, 66, 67):
        assert not _amounts(conn, f"{_PURCHASES}#{position}")
    assert _amounts(conn, _PURCHASES + "#68") == [(None, 5)]
    assert conn.execute("SELECT result_json FROM extraction_cache ORDER BY sha256").fetchall() == before


@pytest.mark.parametrize("change", [
    "UPDATE background_pdf SET sha256='other' WHERE url LIKE '%23public_minutes_may2.pdf'",
    "UPDATE background_pdf SET http_status=404 WHERE url LIKE '%b6public_minutes_june24.pdf'",
    "UPDATE background_pdf SET sha256='new' WHERE url LIKE '%bfpublic_minutes_nov24.pdf#page=517'",
    "UPDATE extraction_cache SET result_json=replace(result_json, '$8.76 Million', '$8.70 Million')",
    "UPDATE extraction_cache SET result_json=replace(result_json, 'Softchoice Canada Incorporated', 'Other') "
    "WHERE result_json LIKE '%$13 Million (M)%'",
])
def test_partial_or_changed_history_leaves_annual_row_intact(conn, staged, change):
    conn.execute(change)
    backfill_from_extraction(conn, "tpsb")
    backfill_from_extraction(conn, "tpsb")
    assert _amounts(conn, _SOFTCHOICE + "#1") == [(None, 21760000)]
    assert not _amounts(conn, "P190/20")


@pytest.mark.parametrize("package", ["b5public_minutes_march_4_2025.pdf", "Public-Minutes-July-23-2026_.pdf"])
def test_unverified_mobile_package_does_not_reassign_either_supplier(conn, staged, package):
    conn.execute("UPDATE background_pdf SET sha256='other' WHERE url LIKE ?", ("%" + package,))
    backfill_from_extraction(conn, "tpsb")
    backfill_from_extraction(conn, "tpsb")
    assert not _amounts(conn, "P2025-0304-10.0")
    for position in (9, 10):
        assert _amounts(conn, f"{_MOBILE}#{position}") == [(None, None)]


def test_competing_mobile_decision_prevents_duplicate_before_rebuild(conn, staged):
    db.upsert_row(conn, AgencyAward(
        staged, "Other", "Rogers Communications Canada Inc.", "$5,500,000",
        award_date="2025-03-04", source="merx",
    ), overwrite=False)
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="Duplicate Toronto Police decision"):
        backfill_from_extraction(conn, "tpsb")
    assert conn.total_changes == before


def _snapshot(conn):
    tables = {}
    for table in ("agency_solicitation", "agency_bid", "agency_award"):
        columns = ", ".join(r[1] for r in conn.execute(f"PRAGMA table_info({table})") if r[1] != "last_seen")
        tables[table] = list(map(tuple, conn.execute(f"SELECT {columns} FROM {table} ORDER BY id")))
    return tables


@pytest.mark.parametrize("path", sorted({
    entry["path"] for group in tpsb_disclosures.reviews() for entry in group["reports"]
}))
def test_pending_slice_keeps_reviewed_groups_while_other_reports_refresh(conn, staged, path):
    backfill_from_extraction(conn, "tpsb")
    baseline = _snapshot(conn)
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (_UPLOADS + path,))
    backfill_from_extraction(conn, "tpsb")
    assert _snapshot(conn) == baseline


@pytest.mark.parametrize("change", [
    "UPDATE background_pdf SET sha256='changed' WHERE url LIKE '%b5public_minutes_march_4_2025.pdf'",
    "UPDATE extraction_cache SET result_json=replace(result_json, '$8.76 Million', '$8.70 Million')",
])
def test_conflict_after_review_preserves_existing_claims(conn, staged, change):
    backfill_from_extraction(conn, "tpsb")
    baseline = _snapshot(conn)
    conn.execute(change)
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="Toronto Police disclosure"):
        backfill_from_extraction(conn, "tpsb")
    assert conn.total_changes == before
    assert _snapshot(conn) == baseline


def test_pending_slice_with_conflicting_retained_claim_fails_before_rebuild(conn, staged):
    backfill_from_extraction(conn, "tpsb")
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url LIKE '%bfpublic_minutes_nov24.pdf#page=517'")
    conn.execute("UPDATE agency_award SET award_amount='$1' WHERE native_ref='P190/20' AND award_date='2020-11-24'")
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="Toronto Police disclosure"):
        backfill_from_extraction(conn, "tpsb")
    assert conn.total_changes == before


def test_extracted_replacement_cannot_use_the_previous_cached_version(conn, staged):
    backfill_from_extraction(conn, "tpsb")
    conn.execute("UPDATE background_pdf SET sha256='new' WHERE url=?", (_MOBILE,))
    db.mark_extracted(conn, "new", EXTRACTOR_VERSION, '{"contracts": []}')
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="Toronto Police disclosure"):
        backfill_from_extraction(conn, "tpsb")
    assert conn.total_changes == before


def test_repeated_backfill_without_annual_reports_still_uses_independent_decisions(conn, staged):
    conn.execute("DELETE FROM background_pdf WHERE url IN (?, ?)", (_PURCHASES, _MOBILE))
    backfill_from_extraction(conn, "tpsb")
    baseline = _snapshot(conn)
    backfill_from_extraction(conn, "tpsb")
    assert _snapshot(conn) == baseline
    assert _amounts(conn, "9144-01-7589") == [("2021-09-27", 1096500), ("2024-11-12", 1265200)]


@pytest.mark.parametrize("fields", [
    {"title": "Different procurement"},
    {"portal_url": "https://example.org/original"},
    {"posted_date": "2021-04-02"},
    {"closing_date": "2021-04-15"},
])
def test_cleanup_preserves_linked_or_changed_old_heading(conn, staged, fields):
    ref = _SOFTCHOICE + "#1"
    db.upsert_row(conn, AgencySolicitation(
        staged, ref, **{"title": _SOFTCHOICE_TITLE, **fields}, source="tpsb_board",
    ), overwrite=False)
    backfill_from_extraction(conn, "tpsb")
    assert conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref=?", (ref,)).fetchone()


def test_annual_gis_purchase_resolves_to_two_agreements_and_lease_to_its_full_term(conn, staged):
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        assert list(map(tuple, conn.execute("""
            SELECT supplier_name_raw,award_date,lot,award_amount,award_amount_numeric FROM agency_award
            WHERE native_ref='P2023-0302-9.0' AND report_url LIKE '%MARCH-02.pdf#page=8'
            ORDER BY lot
        """))) == [
            ("Esri Canada Ltd.", "2023-03-02", "Enterprise License Agreement, 2023–26",
             "$1.081 million (M)", 1081000),
            ("Esri Canada Ltd.", "2023-03-02", "Master Services Agreement, 2023–26",
             "$200,000 per year", None),
        ]
        assert _amounts(conn, "P2023-0622-7.0") == [("2023-06-22", 2608800)]
        assert _amounts(conn, _PURCHASES + "#18") == []
        assert _amounts(conn, _PURCHASES + "#78") == []
        assert _amounts(conn, _PURCHASES + "#79") == [(None, 5)]


def test_dispatch_trade_name_and_extension_preserve_original_vote_and_increment(conn, staged):
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        assert _amounts(conn, "P275/16") == [("2016-12-19", 3700000)]
        assert _amounts(conn, "P2021-0729-8.0") == [("2021-07-29", 2586900), ("2023-12-19", 7000000)]
        assert _amounts(conn, _PURCHASES + "#31") == []
        assert _amounts(conn, _PURCHASES + "#32") == [(None, 5)]
        assert list(map(tuple, conn.execute("""
            SELECT supplier_name_raw FROM agency_award WHERE native_ref IN ('P275/16','P2021-0729-8.0')
            ORDER BY award_date
        """))) == [
            ("Intergraph Canada Ltd.",), ("Hexagon Safety and Infrastructure (Hexagon)",),
            ("Hexagon Safety and Infrastructure",),
        ]


@pytest.mark.parametrize("package,position,amount", [
    ("3aminutes_dec19_public.pdf", 31, 1347597),
    ("ccpublic_minutes_july29.pdf", 31, 1347597),
    ("PUBLIC_MINUTES_DECEMBER19.pdf", 31, 1347597),
    ("PUBLIC_MINUTES_MARCH-02.pdf", 18, 345650),
    ("PUBLIC_MINUTES_JUNE22.pdf", 78, 521760),
])
def test_later_disclosures_need_the_cited_authorities_and_identity(conn, staged, package, position, amount):
    removed = conn.execute("DELETE FROM background_pdf WHERE url LIKE ?", ("%" + package,))
    assert removed.rowcount == 1
    backfill_from_extraction(conn, "tpsb")
    assert _amounts(conn, f"{_PURCHASES}#{position}") == [(None, amount)]


def test_resource_transfers_do_not_merge_two_distinct_gis_contracts(conn, staged):
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        assert _amounts(conn, "P2025-0514-6.0") == [("2025-05-14", 125000), ("2026-05-14", 250000)]
        assert not _amounts(conn, "1339353-19")
        assert list(map(tuple, conn.execute("""
            SELECT supplier_name_raw,lot FROM agency_award
            WHERE native_ref='P2025-0514-6.0' ORDER BY award_date
        """))) == [
            ("G2S Pickin’ Patch Inc.", "Increase, July 2025 to June 2026"),
            ("G2S Pickin’ Patch Inc.", "Increase, July 2026 to June 2028"),
        ]


def test_analytics_votes_exclude_unexercised_options_and_unrelated_software(conn, staged):
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        assert _amounts(conn, "P2022-1114-3.0") == [("2022-11-14", 499460), ("2023-09-14", 590500)]
        assert list(map(tuple, conn.execute("""
            SELECT award_date,award_amount FROM agency_award WHERE native_ref='P2023-0914-5.0'
        """))) == [("2023-09-14", "up to $700K")]
        assert _amounts(conn, _PURCHASES + "#11") == [(None, 5)]


@pytest.mark.parametrize("original,amendment,amount", [
    (_ARCHIVE + "25public_minutes_nov14.pdf#page=18", "P2022-1114-3.0", 662556),
    (_ARCHIVE + "c2public_minutes_may_14_2025.pdf#page=110", "P2025-0514-6.0", 250000),
])
def test_one_extension_report_cannot_claim_a_missing_predecessor(conn, staged, original, amendment, amount):
    assert conn.execute("DELETE FROM background_pdf WHERE url=?", (original,)).rowcount == 1
    backfill_from_extraction(conn, "tpsb")
    assert not _amounts(conn, amendment)
    assert conn.execute("""
        SELECT count(*) FROM agency_award WHERE native_ref LIKE 'https:%' AND award_amount_numeric=?
    """, (amount,)).fetchone()[0] == 1


def test_knightsbridge_contract_has_no_inferred_initial_day_or_cumulative_amount(conn, staged):
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        assert _amounts(conn, "P2026-0514-14.0") == [(None, 470180), ("2026-05-14", 300000)]
        assert list(map(tuple, conn.execute("""
            SELECT substr(report_url,instr(report_url,'#')),substr(staff_report_url,instr(staff_report_url,'#'))
            FROM agency_award WHERE native_ref='P2026-0514-14.0' ORDER BY award_date
        """))) == [("#page=504", "#page=503"), ("#page=19", "#page=503")]
        assert not conn.execute("""
            SELECT 1 FROM agency_award WHERE award_amount_numeric IN (450010,770180)
        """).fetchone()


_BROADBAND = _ARCHIVE + "a0minutes_public_mar26.pdf#page=180"
_BROADBAND_NEXT = _ARCHIVE + "aapublic_minutes_june19.pdf#page=189"
_SCHEDULE = _ARCHIVE + "a3public_minutes_may21.pdf"
_CURRICULUM = _ARCHIVE + "23public_minutes_may2.pdf#page=308"
_ALTERYX = _ARCHIVE + "f4public_minutes_may31.pdf#page=189"
_ANALYTICS = _ARCHIVE + "8fminutes_public_february22.pdf"


def test_broadband_spending_in_two_years_belongs_to_one_order(conn, staged):
    for url, pos in ((_BROADBAND, 52), (_BROADBAND_NEXT, 38)):
        db.upsert_row(conn, AgencySolicitation(
            staged, f"{url}#{pos}", title="Specialized Services", source="tpsb_board",
        ), overwrite=False)
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        rows = conn.execute("""
            SELECT native_ref, supplier_name_raw, award_date, award_amount, report_url, staff_report_url
            FROM agency_award WHERE supplier_name_raw='400525 Ontario Limited'
        """)
        assert list(map(tuple, rows)) == [
            ("PO 6046593", "400525 Ontario Limited", None, None, _SCHEDULE + "#page=184", _BROADBAND),
        ]
        for url, pos in ((_BROADBAND, 52), (_BROADBAND_NEXT, 38)):
            assert not conn.execute(
                "SELECT 1 FROM agency_solicitation WHERE native_ref=?", (f"{url}#{pos}",)
            ).fetchone()
            assert _amounts(conn, f"{url}#{pos+1}") == [(None, 5)]


def test_consulting_orders_have_no_bid_approval_day_or_contract_price(conn, staged):
    backfill_from_extraction(conn, "tpsb")
    assert list(map(tuple, conn.execute("""
        SELECT native_ref, supplier_name_raw, award_date, award_amount_numeric
        FROM agency_award WHERE native_ref LIKE 'PO %' ORDER BY native_ref
    """))) == [
        ("PO 47023436 / 9369875", "FRF Analytics", None, None),
        ("PO 6043387", "Environics Analytics Group Ltd.", None, None),
        ("PO 6043920", "Edelman P.R. Worldwide Canada Inc.", None, None),
        ("PO 6046593", "400525 Ontario Limited", None, None),
        ("PO 6048023", "Edelman P.R. Worldwide Canada Incorporated", None, None),
        ("PO 6052433", "HelpSeeker", None, None),
    ]
    assert not conn.execute("SELECT 1 FROM agency_bid WHERE native_ref LIKE 'PO %'").fetchone()
    assert _amounts(conn, _CURRICULUM + "#52") == [(None, 5)]


def test_original_analytics_approval_and_later_licenses_are_counted_once(conn, staged):
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        assert _amounts(conn, "P30/2018") == [("2018-02-22", 560000)]
        assert _amounts(conn, "P2022-1114-3.0") == [("2022-11-14", 499460), ("2023-09-14", 590500)]
        assert _amounts(conn, "PO 6043387") == [(None, None)]
        assert not _amounts(conn, _ALTERYX + "#15")
        assert _amounts(conn, _ALTERYX + "#16") == [(None, 5)]
        assert not conn.execute("""
            SELECT 1 FROM agency_award WHERE award_amount_numeric IN (794770,112000,38975,185131,116925)
        """).fetchone()


def test_disclosures_without_independent_proof_keep_annual_rows_and_known_approvals(conn, staged):
    conn.execute("DELETE FROM background_pdf WHERE url IN (?, ?)", (_SCHEDULE, _ANALYTICS))
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        assert _amounts(conn, _BROADBAND + "#52") == [(None, 106192)]
        assert _amounts(conn, _BROADBAND_NEXT + "#38") == [(None, 91080)]
        assert not _amounts(conn, "PO 6046593")
        assert not _amounts(conn, "P30/2018")
        assert _amounts(conn, "P2022-1114-3.0") == [("2022-11-14", 499460), ("2023-09-14", 590500)]


@pytest.mark.parametrize("url", [_BROADBAND, _BROADBAND_NEXT])
def test_pending_order_slice_preserves_both_years_without_reintroducing_spend(conn, staged, url):
    backfill_from_extraction(conn, "tpsb")
    baseline = _snapshot(conn)
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (url,))
    backfill_from_extraction(conn, "tpsb")
    assert _snapshot(conn) == baseline
    db.mark_extracted(conn, "pending", EXTRACTOR_VERSION, '{"contracts": []}')
    with pytest.raises(RuntimeError, match="Toronto Police disclosure"):
        backfill_from_extraction(conn, "tpsb")
    assert _snapshot(conn) == baseline


@pytest.mark.parametrize("url", [_SCHEDULE, _ANALYTICS])
def test_changed_source_cannot_remove_existing_police_orders_or_votes(conn, staged, url):
    backfill_from_extraction(conn, "tpsb")
    baseline = _snapshot(conn)
    conn.execute("UPDATE background_pdf SET sha256='changed' WHERE url=?", (url,))
    with pytest.raises(RuntimeError, match="Toronto Police disclosure"):
        backfill_from_extraction(conn, "tpsb")
    assert _snapshot(conn) == baseline


@pytest.mark.parametrize("alias", ["PO 6046593", "P.O. No. 006046593", "9369875", "Contract #47023436"])
def test_conflicting_order_or_component_blocks_rebuild_before_writes(conn, staged, alias):
    db.upsert_row(conn, AgencySolicitation(
        staged, alias, title="Another scope", source="tpsb_history",
    ), overwrite=False)
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="Toronto Police order"):
        backfill_from_extraction(conn, "tpsb")
    assert conn.total_changes == before


@pytest.mark.parametrize("ref", ["9144-01-7589", "1109645-09"])
def test_shared_extension_preserves_the_title_of_the_numbered_claim(conn, staged, ref):
    [group] = [g for g in tpsb_disclosures.reviews() if any(c.get("ref") == ref for c in g["reports"])]
    [original] = [c for c in group["reports"] if c.get("reference") == ref]
    [extension] = [c for c in group["reports"] if c.get("ref") == ref]

    def title():
        return conn.execute("SELECT title FROM agency_solicitation WHERE native_ref=?", (ref,)).fetchone()[0]

    backfill_from_extraction(conn, "tpsb")
    assert title() == original["title"]
    conn.execute("UPDATE agency_solicitation SET title=? WHERE native_ref=?", (extension["title"], ref))
    backfill_from_extraction(conn, "tpsb")
    assert title() == original["title"]
    conn.execute("UPDATE agency_solicitation SET title='Reviewed separately' WHERE native_ref=?", (ref,))
    backfill_from_extraction(conn, "tpsb")
    assert title() == "Reviewed separately"


def test_alteryx_disclosure_requires_both_analytics_authorities(conn, staged):
    conn.execute("DELETE FROM background_pdf WHERE url=?", (_ARCHIVE + "25public_minutes_nov14.pdf#page=18",))
    backfill_from_extraction(conn, "tpsb")
    assert _amounts(conn, _ALTERYX + "#15") == [(None, 38975)]
    assert not _amounts(conn, "P30/2018")
    assert not _amounts(conn, "P2022-1114-3.0")


def test_analytics_approvals_do_not_depend_on_the_annual_spend_report(conn, staged):
    conn.execute("DELETE FROM background_pdf WHERE url=?", (_ALTERYX,))
    for _ in range(2):
        backfill_from_extraction(conn, "tpsb")
        assert _amounts(conn, "P30/2018") == [("2018-02-22", 560000)]
        assert _amounts(conn, "P2022-1114-3.0") == [("2022-11-14", 499460), ("2023-09-14", 590500)]


def test_original_analytics_vote_cannot_duplicate_the_later_report_spelling(conn, staged):
    db.upsert_row(conn, AgencyAward(
        staged, "P30/18", "Environics Analytics Group Ltd.", award_amount="$560,000",
        award_date="2018-02-22", report_url=_ANALYTICS + "#page=12", source="tpsb_history",
    ), overwrite=False)
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="Duplicate Toronto Police decision"):
        backfill_from_extraction(conn, "tpsb")
    assert conn.total_changes == before


def test_order_conflict_cannot_silently_replace_a_price(conn, staged):
    backfill_from_extraction(conn, "tpsb")
    conn.execute("UPDATE agency_award SET award_amount='$2' WHERE native_ref='PO 6046593'")
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="Toronto Police order"):
        backfill_from_extraction(conn, "tpsb")
    assert conn.total_changes == before

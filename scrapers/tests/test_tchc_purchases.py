"""Purchases and earlier changes in TCHC committee reports."""

import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.linking.agency_portal import reviewed_links
from toronto_bids.models import AgencyAward, AgencySolicitation, BackgroundPdf, PortalListing
from toronto_bids.sources import tchc_awards, tchc_decisions as review
from toronto_bids.store import db


def _rows(conn, sql):
    return list(map(tuple, conn.execute(sql)))


def _report(conn, name, *, edit=None, sha=None):
    item = review.EVIDENCE["purchase"][name]
    path, digest, ref, date, kind = item["report"]
    sha = sha or digest
    url = review.BASE + path
    contracts = [
        dict(reference=ref or None, decision_date=date or None, title=title, solicitation_type=kind,
             stage="single_stage", bids=[], awards=[dict(supplier_name=item["supplier"], amount_raw=value)])
        for value, title in item["observed"]
    ]
    if edit:
        edit(contracts)
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?,'agency_board',?)", (url, sha))
    db.mark_extracted(conn, sha, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    return url


def _minutes(day, page):
    file, digest = review.EVIDENCE["minutes"][day]
    assert len(bytes.fromhex(digest)) == 32
    return review.BASE + file + f"#page={page}"


def test_historical_awards_and_increases_remain_distinct_without_implying_a_submission(conn):
    seed_buyers(conn)
    for name in review.EVIDENCE["purchase"]:
        _report(conn, name)
    original = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT count(*), count(award_amount_numeric) FROM agency_award") == [(157, 156)]
        assert not _rows(conn, "SELECT * FROM agency_bid")
        assert _rows(conn, "SELECT * FROM extraction_cache") == original
        assert _rows(conn, """
            SELECT native_ref, count(*), count(award_date) FROM agency_award
            WHERE native_ref IN ('RFP 18042','RFP:17290','RFP 12/12','RFP 18364','RFP 16174','RFP 16175')
            GROUP BY native_ref ORDER BY native_ref
        """) == [
            ("RFP 12/12", 9, 9), ("RFP 16174", 5, 1), ("RFP 16175", 6, 1),
            ("RFP 18042", 4, 4), ("RFP 18364", 6, 5), ("RFP:17290", 7, 7),
        ]
        assert _rows(conn, """
            SELECT award_amount, award_date FROM agency_award WHERE native_ref='RFP 18042' ORDER BY award_date
        """) == [
            ("$546,720", "2018-11-05"), ("$507,140", "2019-11-20"),
            ("$90,000", "2021-11-03"), ("$48,000", "2022-03-08"),
        ]
        assert not _rows(conn, """
            SELECT * FROM agency_award WHERE award_amount_numeric IN
            (196130, 676895.97, 478607.79, 556500, 846500, 893217, 893218, 300000, 13500000)
        """)
        assert _rows(conn, """
            SELECT native_ref,supplier_name_raw FROM agency_award WHERE award_amount_numeric=200000
        """) == [("VAC 21062B", "More Uniforms Inc.")]
        assert _rows(conn, """
            SELECT count(*), sum(award_amount_numeric) FROM agency_award
            WHERE native_ref='RFQ 19207' AND lot LIKE 'Original maintenance%'
        """) == [(2, 1464610)]


@pytest.mark.parametrize("upgrade", [False, True])
def test_minutes_link_three_hubs_while_prices_and_approval_days_stay_separate(conn, upgrade):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    if upgrade:
        db.upsert_row(conn, AgencySolicitation(
            buyer, "RFP 20123-PP", source="tchc_board",
            title="Construction Services for Interior Improvements including a New Tenant Service Hub - 4400 Jane Street",
        ), overwrite=False)
    url = _report(conn, "hub_construction")
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT title FROM agency_solicitation") == [
        ("Tenant Service Hub construction and changes under RFP 20123-PP",),
    ]
    rows = _rows(conn, """
        SELECT native_ref, award_amount, award_date, report_url, staff_report_url FROM agency_award
        ORDER BY award_amount_numeric
    """)
    assert all(ref == "RFP 20123-PP" and staff == url for ref, *_, staff in rows)
    assert [r[1:4] for r in rows] == [
        ("$51,570.00", "2021-07-20", _minutes("2021-07-20", 5)),
        ("$277,098.20", "2021-07-20", _minutes("2021-07-20", 5)),
        ("$400,169.05", "2021-07-20", _minutes("2021-07-20", 5)),
        ("$425,295.88", None, url + "#page=3"), ("$431,323.94", None, url + "#page=3"),
        ("$576,449.57", None, url + "#page=2"),
    ]


def test_torbolton_direct_award_does_not_include_the_unassigned_regulatory_allowance(conn):
    seed_buyers(conn)
    url = _report(conn, "torbolton")
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, """
        SELECT native_ref, count(*), count(award_date), sum(award_amount_numeric) FROM agency_award
        GROUP BY native_ref
    """) == [("VAC 19599", 6, 5, 532760.17)]
    assert _rows(conn, """
        SELECT award_amount, report_url, staff_report_url FROM agency_award WHERE award_date='2025-01-20'
    """) == [("$100,796", _minutes("2025-01-20", 3), url)]


def test_november_deferrals_keep_prior_approvals_and_independently_reported_expense(conn, monkeypatch):
    seed_buyers(conn)
    for name in ("wildcat_board", "wildcat_committee", "birchmount", "mornelle", "church"):
        _report(conn, name)
    with monkeypatch.context() as old:
        old.setattr(review, "_PURCHASES", {})
        backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT count(*) FROM agency_award") == [(5,)]
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert not _rows(conn, """
            SELECT * FROM agency_award WHERE award_amount_numeric IN
            (487345.18, 487346.18, 547245.04, 180013.47, 2026.38) OR award_date='2021-11-03'
        """)
        assert not _rows(conn, "SELECT * FROM agency_solicitation WHERE native_ref LIKE 'https://%'")
        assert _rows(conn, """
            SELECT native_ref, title FROM agency_solicitation WHERE native_ref IN ('RFQ 18273','RFP 19303')
            ORDER BY native_ref
        """) == [("RFP 19303", "Re-cladding at 110 Mornelle Court"), ("RFQ 18273", "Re-cladding at 1021 Birchmount Road")]
        assert _rows(conn, """
            SELECT native_ref, award_date, award_amount FROM agency_award
            WHERE supplier_name_raw LIKE '%Joe Pace%' ORDER BY native_ref
        """) == [("TCHC 2020:54", None, "$2,128,500"), ("VAC 21066", "2021-03-24", "$297,790.44")]
        assert _rows(conn, """
            SELECT native_ref, award_date, award_amount, report_url FROM agency_award WHERE lot LIKE 'CO-VAC-21214%'
        """) == [("VAC 18716", None, "$2,026", tchc_awards.url("2021") + "#page=1")]


def test_withdrawn_wildcat_request_cannot_remove_a_pending_report_or_reuse_its_work(conn, monkeypatch):
    seed_buyers(conn)
    url = _report(conn, "wildcat_board")
    _report(conn, "wildcat_committee")
    with monkeypatch.context() as old:
        old.setattr(review, "_PURCHASES", {})
        backfill_from_extraction(conn, "tchc")
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (url,))
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT native_ref, award_amount FROM agency_award") == [(url, "$487,346.18")]
    assert _rows(conn, "SELECT native_ref FROM agency_solicitation") == [(url,)]
    digest = review.EVIDENCE["purchase"]["wildcat_board"]["report"][1]
    conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (digest, url))
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT native_ref FROM agency_solicitation ORDER BY native_ref") == [
        ("TCHC 2020:54",), ("VAC 21066",),
    ]


@pytest.mark.parametrize("edit", [
    lambda rows: rows.pop(),
    lambda rows: rows.reverse(),
    lambda rows: rows[0].update(bids=[dict(supplier_name="Already named")]),
    lambda rows: rows[0].update(declared_submissions=1),
    lambda rows: rows[1].update(reference="RFP 20123"),
    lambda rows: rows[1].update(decision_date="2021-07-21"),
    lambda rows: rows[1].update(title="Different site"),
    lambda rows: rows[2]["awards"][0].update(supplier_name="Other supplier"),
    lambda rows: rows[2]["awards"][0].update(amount_raw="$1"),
    None,
])
def test_revised_evidence_cannot_inherit_a_purchase_table(conn, edit):
    seed_buyers(conn)
    _report(conn, "hub_construction", edit=edit, sha=None if edit else "new")
    with pytest.raises(RuntimeError, match="TCHC"):
        backfill_from_extraction(conn, "tchc")
    assert not _rows(conn, "SELECT * FROM agency_award")


@pytest.mark.parametrize("upgrade", [True, False])
def test_mornelle_prior_award_keeps_the_exact_notice_on_clean_and_upgraded_data(conn, upgrade):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    link = next(row for row in reviewed_links("tchc_board") if row["native_ref"] == "RFP 19303")
    db.upsert_row(conn, PortalListing(
        buyer, link["portal_url"], link["portal_ref"], title=link["portal_title"], source="bonfire",
        closing_date=link["portal_closing_date"], buyer_label=link["portal_buyer_label"],
    ), overwrite=False)
    if upgrade:
        old = review.EVIDENCE["purchase"]["mornelle"]["observed"][0][1]
        db.upsert_row(conn, AgencySolicitation(
            buyer, "RFP 19303", title=old, portal_url=link["portal_url"], source="tchc_board",
        ), overwrite=False)
    _report(conn, "mornelle")
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT title, portal_url FROM agency_solicitation") == [
        ("Re-cladding at 110 Mornelle Court", "https://torontohousing.bonfirehub.ca/opportunities/25474"),
    ]
    assert _rows(conn, "SELECT award_amount FROM agency_award") == [("$2,440,960.00",)]


def test_replacement_programs_use_approved_base_and_changes_once(conn):
    seed_buyers(conn)
    richmond = _report(conn, "heater_replacement")
    grw = _report(conn, "ptac_replacement")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, """
            SELECT native_ref, award_amount, award_date, report_url, staff_report_url
            FROM agency_award ORDER BY native_ref, award_amount_numeric
        """) == [
            ("RFP 16176", "$355,357.00", None, richmond + "#page=3", richmond),
            ("RFP 16176", "$438,700.00", None, richmond + "#page=3", richmond),
            ("RFP 16176", "$1,350,000.00", "2021-11-03", _minutes("2021-11-03", 15), richmond),
            ("RFP 16176", "$2,050,600.00", "2017-01-01", richmond + "#page=2", richmond),
            ("RFP 16177", "$240,000.00", "2021-11-03", _minutes("2021-11-03", 17), grw),
            ("RFP 16177", "$913,250.00", None, grw + "#page=2", grw),
            ("RFP 16177", "$1,535,278.65", "2021-05-13",
             review.BASE + review.EVIDENCE["purchase"]["ptac_replacement"]["pac"][0]["report"][0] + "#page=4", grw),
        ]
        assert not _rows(conn, "SELECT * FROM agency_bid")
        assert _rows(conn, "SELECT count(*) FROM agency_solicitation") == [(2,)]
        assert _rows(conn, """
            SELECT substr(lot, instr(lot, 'VAC ')) FROM agency_award
            WHERE lot IS NOT NULL ORDER BY 1
        """) == [("VAC 16252",), ("VAC 16254",), ("VAC 20032",), ("VAC 20458",), ("VAC 21118",)]


def test_electrical_maintenance_history_excludes_the_separate_pac_change_and_cumulative_totals(conn):
    seed_buyers(conn)
    url = _report(conn, "electrical_maintenance")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, """
            SELECT native_ref,award_amount,award_date,report_url,staff_report_url FROM agency_award
            ORDER BY award_amount_numeric
        """) == [
            ("RFP 16297", "$100,000.00", "2022-04-08", _minutes("2022-04-08", 14), url),
            ("RFP 16297", "$279,540.00", None, url + "#page=3", url),
            ("RFP 16297", "$1,448,840.00", None, url + "#page=2", url),
        ]
        assert not _rows(conn, "SELECT * FROM agency_bid")


def test_quality_assurance_amendment_uses_the_vote_over_the_retrospective_date(conn):
    seed_buyers(conn)
    url = _report(conn, "quality_assurance")
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, """
        SELECT award_date,report_url,staff_report_url FROM agency_award WHERE award_amount='$507,140'
    """) == [("2019-11-20", "https://torontohousing.ca/events/"
               "building-investment-finance-and-audit-committee-bifac-meeting-november-20-2019", url)]
    assert not _rows(conn, "SELECT * FROM agency_award WHERE award_date='2019-11-12'")


def _lobby_notice(conn, upgrade=False):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    link = next(row for row in reviewed_links("tchc_board") if row["native_ref"] == "RFP 20023")
    db.upsert_row(conn, PortalListing(
        buyer, link["portal_url"], link["portal_ref"], title=link["portal_title"], source="bonfire",
        closing_date=link["portal_closing_date"], buyer_label=link["portal_buyer_label"],
    ), overwrite=False)
    if upgrade:
        db.upsert_row(conn, AgencySolicitation(
            buyer, "RFP 20023", title=link["title"], portal_url=link["portal_url"], source="tchc_board",
        ), overwrite=False)
        for name in ("lobby_revisions", "lobby_fees"):
            item = review.EVIDENCE["purchase"][name]
            db.upsert_row(conn, AgencyAward(
                buyer, "RFP 20023", item["supplier"], item["observed"][0][0], source="tchc_board",
                report_url=review.BASE + item["report"][0], award_date=item["report"][3],
            ), overwrite=False)
    return link


@pytest.mark.parametrize("upgrade", [True, False])
@pytest.mark.parametrize("first", ["lobby_revisions", "lobby_fees"])
def test_lobby_contracts_and_approved_changes_reconcile_at_each_site(conn, upgrade, first):
    link = _lobby_notice(conn, upgrade)
    second = "lobby_revisions" if first == "lobby_fees" else "lobby_fees"
    sources = {name: _report(conn, name) for name in (first, second)}
    previous, latest = sources["lobby_revisions"], sources["lobby_fees"]
    original = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT native_ref,title,portal_url FROM agency_solicitation") == [
            ("RFP 20023", link["alternate_title"], link["portal_url"]),
        ]
        assert not _rows(conn, "SELECT * FROM agency_bid")
        assert _rows(conn, "SELECT * FROM extraction_cache") == original
        assert _rows(conn, """
            SELECT lot,supplier_name_raw,award_amount,report_url,staff_report_url
            FROM agency_award WHERE award_date IS NULL ORDER BY 1
        """) == [
            ("Original design, Group " + number, supplier, amount, tchc_awards.url("2020") + "#page=3", previous)
            for number, supplier, amount in [
                ("1", "Architecture Counsel Inc.", "$137,751"),
                ("2", "Enform Architects Inc.", "$207,500"),
                ("3", "Enform Architects Inc.", "$235,800"),
            ]
        ]
        assert _rows(conn, """
            SELECT count(*),count(DISTINCT lot),round(sum(award_amount_numeric),2) FROM agency_award
            WHERE native_ref='RFP 20023' AND supplier_name_raw='Architecture Counsel Inc.'
        """) == [(16, 16, 965915.29)]
        assert _rows(conn, """
            SELECT award_date, count(*),round(sum(award_amount_numeric),2),report_url,staff_report_url
            FROM agency_award WHERE award_date>='2022-01-01' GROUP BY 1,4,5 ORDER BY 1
        """) == [
            ("2022-03-08", 2, 42835, _minutes("2022-03-08", 10), previous),
            ("2023-09-08", 4, 537625.55, _minutes("2023-09-08", 11), latest),
        ]
        assert _rows(conn, """
            SELECT count(*),round(sum(award_amount_numeric),2) FROM agency_award WHERE award_date<'2022-01-01'
        """) == [(9, 247703.74)]
        assert _rows(conn, """
            SELECT award_date,report_url FROM agency_award WHERE award_amount_numeric=19272.5 ORDER BY 1
        """) == [("2021-03-22", latest + "#page=5"), ("2021-03-24", latest + "#page=6")]
        assert _rows(conn, """
            SELECT award_amount_numeric FROM agency_award WHERE lot LIKE '%2180 Ellesmere%' ORDER BY 1
        """) == [(19272.50,), (22950,), (23100,), (46669.53,), (127787.76,)]
        assert not _rows(conn, """
            SELECT * FROM agency_award WHERE award_amount_numeric IN
            (42835,537625.55,56659.84,58659.84,247703.74,290538.74,828164.29,965915.29)
        """)


@pytest.mark.parametrize("first,quantity", [("lobby_revisions", 5), ("lobby_fees", 13)])
def test_lobby_replay_survives_either_minutes_report_waiting_for_replacement(conn, first, quantity):
    link = _lobby_notice(conn)
    url = _report(conn, first)
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT count(*) FROM agency_award") == [(quantity,)]
    assert _rows(conn, "SELECT portal_url FROM agency_solicitation") == [(link["portal_url"],)]
    _report(conn, "lobby_fees" if first == "lobby_revisions" else "lobby_revisions")
    backfill_from_extraction(conn, "tchc")
    # Only the pending report's rows should keep their old observation time.
    conn.execute("UPDATE agency_award SET first_seen='2024-01-01 00:00:00', last_seen='2024-01-02 00:00:00'")
    sql = "SELECT * FROM agency_award ORDER BY id"
    before = list(conn.execute(sql))
    assert len(before) == 18
    assert sum(row["staff_report_url"] == url for row in before) == quantity
    for digest in ("pending", review.EVIDENCE["purchase"][first]["report"][1]):
        conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (digest, url))
        backfill_from_extraction(conn, "tchc")
        for prior, row in zip(before, conn.execute(sql), strict=True):
            expected = dict(prior)
            if digest != "pending" or prior["staff_report_url"] != url:
                assert row["last_seen"] > prior["last_seen"]
                expected["last_seen"] = row["last_seen"]
            assert dict(row) == expected


@pytest.mark.parametrize("field", ["lot", "amount", "minutes", "register", "notice", "aggregate"])
def test_changed_authority_or_sites_cannot_replace_the_existing_lobby_awards(conn, monkeypatch, field):
    link = _lobby_notice(conn, upgrade=True)
    item = review.EVIDENCE["purchase"]["lobby_revisions"]
    for name in ("lobby_revisions", "lobby_fees"):
        edit = (lambda cs: cs[0]["awards"][0].update(amount_raw="$42,000")) if field == "aggregate" else None
        _report(conn, name, edit=edit)
    if field in ("lot", "amount"):
        a, b = item["approved_sites"]
        monkeypatch.setitem(item, "approved_sites", [a, [b[0], a[1] if field == "lot" else b[1],
                                                            "$20,000" if field == "amount" else b[2]]])
    if field == "minutes":
        db.upsert_row(conn, BackgroundPdf(
            _minutes("2022-03-08", 10).split("#")[0], kind="tchc_votes", sha256="other",
        ), overwrite=False)
    if field == "register":
        db.upsert_row(conn, BackgroundPdf(
            tchc_awards.url("2020"), kind="tchc_awards", sha256="other",
        ), overwrite=False)
    if field == "notice":
        conn.execute("UPDATE portal_listing SET source='merx' WHERE portal_url=?", (link["portal_url"],))
    conn.commit()
    before = _rows(conn, "SELECT * FROM agency_award ORDER BY id")
    with pytest.raises(RuntimeError, match="TCHC"):
        backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT * FROM agency_award ORDER BY id") == before


def test_birchmount_four_approved_changes_reconcile_to_the_purchase_summary(conn):
    seed_buyers(conn)
    report = _report(conn, "birchmount")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, """
            SELECT award_amount, award_date, supplier_name_raw, report_url, lot FROM agency_award
            WHERE native_ref='RFQ 18273' AND lot LIKE '%20115%'
        """) == [("$546,500.00", None, "Tritan Inc.", report + "#page=4",
                   "Change 4, exterior insulation and finish system construction cost, VAC 20115")]
        assert _rows(conn, """
            SELECT count(*), round(sum(award_amount_numeric),2) FROM agency_award
            WHERE native_ref='RFQ 18273' AND lot LIKE 'Change %'
        """) == [(4, 2446299.74)]
        assert not _rows(conn, """
            SELECT * FROM agency_award WHERE award_amount_numeric IN (846500,556500,547245.04)
        """)


def test_regent_park_two_original_scopes_share_one_agreement_and_thirteen_increases(conn):
    seed_buyers(conn)
    url = _report(conn, "regent_park_phase_2")
    _report(conn, "regent_park")
    ref = "RFP 07/08 AND RFP 08/08"
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT native_ref,count(*) FROM agency_award GROUP BY 1 ORDER BY 1") == [
            (ref, 16), ("RFP 12/12", 9),
        ]
        assert _rows(conn, """
            SELECT award_amount,lot,report_url FROM agency_award
            WHERE native_ref='RFP 07/08 AND RFP 08/08' AND award_date IS NULL ORDER BY lot
        """) == [
            ("$256,500", "RFP 07/08, Phase 2 servicing engineering", url + "#page=2"),
            ("$19,500", "RFP 08/08, Phase 2 traffic engineering", url + "#page=2"),
        ]
        assert _rows(conn, """
            SELECT count(*), count(award_amount_numeric), sum(award_amount_numeric), count(DISTINCT lot),
                   min(award_date), max(award_date) FROM agency_award
            WHERE native_ref='RFP 07/08 AND RFP 08/08' AND lot LIKE 'Change %'
        """) == [(13, 12, 968107, 13, "2009-04-09", "2018-04-12")]
        assert _rows(conn, """
            SELECT award_date,award_amount,award_amount_numeric,report_url FROM agency_award
            WHERE native_ref='RFP 07/08 AND RFP 08/08' AND (lot LIKE 'Change 12,%' OR lot IS NULL)
            ORDER BY 1
        """) == [
            ("2017-01-16", "$16,00", None, url + "#page=5"),
            ("2021-09-02", "$124,276.68", 124276.68, _minutes("2021-09-02", 8)),
        ]
        assert not _rows(conn, """
            SELECT * FROM agency_award WHERE award_amount_numeric IN
            (16000,16004,50000,124277,276000,984111,1108388,1158388,1384388,1434388)
        """)
        assert not _rows(conn, "SELECT * FROM agency_bid")


@pytest.mark.parametrize("edit", [
    lambda rows: rows[0].update(reference="RFP 12/12"),
    lambda rows: rows[0]["awards"][0].update(amount_raw="$124,277"),
    lambda rows: rows[0].update(title="Phase 3 site servicing"),
    lambda rows: rows[0]["awards"][0].update(supplier_name="Another consultant"),
])
def test_regent_park_phase_2_does_not_transfer_changes_to_another_contract(conn, edit):
    seed_buyers(conn)
    _report(conn, "regent_park_phase_2", edit=edit)
    with pytest.raises(RuntimeError, match="Changed TCHC purchase evidence"):
        backfill_from_extraction(conn, "tchc")
    assert not _rows(conn, "SELECT id FROM agency_award")


def test_two_unrelated_design_jobs_share_a_printed_vac_number_without_sharing_amounts(conn):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    enform = _report(conn, "kingston_design")
    smyth = _report(conn, "dundas_design")
    assert review.EVIDENCE["minutes"]["2023-06-23"][1] == (
        "df8fc117b486e09a05dfa6f2f2557da972aa3abeb3edbc997fb6dfd0b6c24f2b"
    )
    # The PAC report used Mornelle as the title for a call that also covers Kingston.
    db.upsert_row(conn, AgencySolicitation(
        buyer, "RFQ 20284", title="Retrofit Design Services - 90 Mornelle Court", source="tchc_board",
    ), overwrite=False)
    table = review.tchc_awards.url("2019") + "#page=5"
    db.upsert_row(conn, AgencyAward(
        buyer, "https://torontohousing.bonfirehub.ca/opportunities/24641", "Taylor Smyth Architects",
        "$394,819", report_url=table, source="tchc_awards",
    ), overwrite=False)
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, """
            SELECT native_ref,supplier_name_raw,count(*),round(sum(award_amount_numeric),2),staff_report_url
            FROM agency_award WHERE report_url LIKE '%#page=3' GROUP BY 1,2,5 ORDER BY 1
        """) == [
            ("RFQ 20284", "Enform Architects Inc.", 7, 220735.58, enform),
            ("VAC 20573B", "Taylor Smyth Architects", 6, 247339.79, smyth),
        ]
        assert _rows(conn, """
            SELECT native_ref,award_date,award_amount,report_url,staff_report_url FROM agency_award
            WHERE award_date IN ('2023-06-23','2023-11-02') ORDER BY 1
        """) == [
            ("RFQ 20284", "2023-06-23", "$58,818.52", _minutes("2023-06-23", 11), enform),
            ("VAC 20573B", "2023-11-02", "$364,046.00", _minutes("2023-11-02", 19), smyth),
        ]
        assert _rows(conn, """
            SELECT count(*),count(DISTINCT lot),sum(award_amount_numeric) FROM agency_award
            WHERE native_ref='RFQ 20284' AND award_date='2022-02-03'
        """) == [(2, 2, 13000)]
        assert _rows(conn, "SELECT lot FROM agency_award WHERE award_amount_numeric=58818.52") == [
            ("828 Kingston Road, Phase 5 fee adjustment",),
        ]
        assert _rows(conn, "SELECT title,portal_url FROM agency_solicitation WHERE native_ref='RFQ 20284'") == [
            ("Retrofit design services under RFQ 20284", None),
        ]
        assert _rows(conn, "SELECT report_url FROM agency_award WHERE award_amount_numeric=394819") == [(table,)]
        assert not _rows(conn, """
            SELECT id FROM agency_award WHERE award_amount_numeric IN
              (0,33602.79,646250,925804.10,1006204.79,220735.58,247339.79,279554.10,611385.79)
        """)
        assert not _rows(conn, "SELECT id FROM agency_bid")


def test_uniform_and_monitoring_increases_omit_totals_and_disputed_dates(conn):
    seed_buyers(conn)
    alarm = _report(conn, "alarm_changes")
    uniform = _report(conn, "uniform_changes")
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, """
            SELECT native_ref,supplier_name_raw,award_amount,award_date,report_url FROM agency_award
            ORDER BY native_ref,award_amount_numeric
        """) == [
            ("RFP 111/14", "API Alarm Inc.", "$28,465", None, alarm + "#page=5"),
            ("RFP 111/14", "API Alarm Inc.", "$29,206", None, alarm + "#page=5"),
            ("RFP 111/14", "API Alarm Inc.", "$81,399", None, alarm + "#page=5"),
            ("RFP 111/14", "API Alarm Inc.", "$149,997", None, alarm + "#page=5"),
            ("RFP 111/14", "API Alarm Inc.", "$743,948.00", "2022-01-27", _minutes("2022-01-27", 5)),
            ("VAC 21062B", "More Uniforms Inc.", "$123,566.00", "2022-12-08", _minutes("2022-12-08", 21)),
            ("VAC 21062B", "More Uniforms Inc.", "$200,000.00", None, uniform + "#page=3"),
        ]
        assert _rows(conn, "SELECT native_ref FROM agency_award WHERE lot LIKE '%VAC 22142%'") == [("VAC 21062B",)]
        assert _rows(conn, """
            SELECT sum(award_amount_numeric) FROM agency_award WHERE native_ref='RFP 111/14'
        """) == [(1033015,)]
        assert not _rows(conn, "SELECT id FROM agency_bid")


@pytest.mark.parametrize("name", [
    "kingston_design", "dundas_design", "uniform_changes", "alarm_changes", "dufferin_design",
])
def test_unverified_revision_preserves_historical_changes_until_extracted(conn, name):
    seed_buyers(conn)
    url = _report(conn, name)
    _report(conn, "regent_park")
    backfill_from_extraction(conn, "tchc")
    snapshot = "SELECT id,native_ref,lot,award_date,award_amount,report_url FROM agency_award ORDER BY id"
    before = _rows(conn, snapshot)
    conn.execute("UPDATE background_pdf SET sha256='replacement' WHERE url=?", (url,))
    backfill_from_extraction(conn, "tchc")
    assert _rows(conn, snapshot) == before
    db.mark_extracted(conn, "replacement", EXTRACTOR_VERSION, json.dumps({"contracts": []}))
    with pytest.raises(RuntimeError, match="Reviewed TCHC report changed"):
        backfill_from_extraction(conn, "tchc")
    assert _rows(conn, snapshot) == before

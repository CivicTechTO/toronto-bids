"""Earlier TTC stages must not absorb prices or suppliers from later competitions."""

import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.export.document import build_export_document
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf, PortalListing
from toronto_bids.sources import ttc_confirmations, ttc_stages as stages
from toronto_bids.store import db

MERX = "https://www.merx.com/public/supplier/interception/view-notice/"


def _proposal_lines(item, role):
    if "concepts" not in item:
        return []
    parts = []
    for i, (station, page, art, name, amount) in enumerate(item["concepts"]):
        access = "Easier Access and Second Exit" if station == "Woodbine" else "Easier Access"
        motion = f"{station} Station {access}: “{art}” by {name}"
        if role == "ttc_archive_minutes":
            parts.append((6 if i < 4 else 7, motion))
        elif role == "ttc_archive_decision":
            parts.append((1, motion))
        else:
            parts.extend([(page - 1, station + " Station"), (page, station + " Station"),
                          (page, ": " + ("FLORAE" if station == "Chester" else art)),
                          (1 if i < 5 else 2, motion),
                          (2, amount + " for " + station.replace("Sherbourne", "Sherboune"))])
    return parts


@pytest.fixture
def archive(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["toronto-transit-commission"]
    folder = tmp_path / "agencies/ttc_history/documents"
    folder.mkdir(parents=True)
    reports = stages.reports()
    for item in reports:
        assert ttc_confirmations.fingerprint(item, []) == item["review"]
        if "notice" in item:
            number, title, close = item["notice"]
            public = number.startswith("https://")
            db.upsert_row(conn, PortalListing(buyer, number if public else MERX + number,
                                             native_ref=item["reference"] if public else None, title=title, status="Closed",
                                             posted_date=item["posted"], closing_date=close, source="merx"),
                          overwrite=False)
        for doc, evidence in zip([item["staff"], *item.get("related", [])], item["evidence"], strict=True):
            url, _, kind = doc
            body = ("%PDF-1.5 " + url).encode()
            digest = hashlib.sha256(body).hexdigest()
            (folder / (digest + ".pdf")).write_bytes(body)
            evidence = [*evidence, *_proposal_lines(item, kind)]
            pages = [""] * max(page for page, _ in evidence)
            for page, excerpt in evidence:
                pages[page - 1] += " " + excerpt
            db.upsert_row(conn, BackgroundPdf(url, kind=kind, sha256=digest, text="\f".join(pages)), overwrite=False)
            doc[1] = digest
        item["review"] = ttc_confirmations.fingerprint(item, [])
    monkeypatch.setattr(stages, "reports", lambda: reports)
    return buyer, {item["reference"]: item for item in reports}


def test_website_contract_has_no_amount_or_inferred_dates(conn, tmp_path, archive):
    buyer, records = archive
    before = list(conn.execute("SELECT * FROM portal_listing"))
    stages.import_history(conn, tmp_path)
    ref = "P25PA17749"
    heading, = conn.execute("SELECT * FROM agency_solicitation WHERE buyer_id=? AND native_ref=?", (buyer, ref))
    assert heading["portal_url"] == MERX + "879704676" and heading["status"] == "awarded"
    assert heading["posted_date"] == "2017-04-03" and heading["closing_date"] is None
    award, = conn.execute("SELECT * FROM agency_award WHERE buyer_id=? AND native_ref=?", (buyer, ref))
    assert award["supplier_name_raw"] == "FCV Interactive"
    assert award["report_url"] == records[ref]["staff"][0]
    assert award["award_date"] is award["award_amount"] is award["award_amount_numeric"] is None
    assert not conn.execute("SELECT * FROM agency_bid WHERE native_ref=?", (ref,)).fetchall()
    assert list(conn.execute("SELECT * FROM portal_listing")) == before


def test_drivercheck_itemizes_the_original_limit_and_only_the_two_funded_changes(conn, archive, tmp_path):
    buyer, records = archive
    ref = "P03PL14789"
    report = records[ref]["staff"][0]
    # The same paper covers a later competition and its 2018 supplier limit.
    later = AgencyAward(buyer, report, "DriverCheck Inc.", "$7,260,000.00", award_date="2018-01-18",
                        staff_report_url=report, source="ttc_board")
    db.upsert_row(conn, later, overwrite=False)
    prior = conn.execute("SELECT * FROM agency_award").fetchone()
    stages.import_history(conn, tmp_path)
    assert conn.execute("SELECT * FROM agency_award WHERE native_ref=?", (report,)).fetchone() == prior
    rows = list(conn.execute("SELECT * FROM agency_award WHERE native_ref=? ORDER BY award_date", (ref,)))
    assert [(r["award_date"], r["award_amount"], r["lot"]) for r in rows] == [
        ("2014-09-15", "$1,154,000", "Original contract"),
        ("2017-02-03", "$557,874.00", "Amendment 1"),
        ("2017-12-01", "$350,000.00", "Amendment 4"),
    ]
    assert all(r["supplier_name_raw"] == "DriverCheck Inc." and r["report_url"] == report for r in rows)
    assert sum(r["award_amount_numeric"] for r in rows) == 2061874
    assert not conn.execute("SELECT * FROM agency_bid WHERE native_ref=?", (ref,)).fetchall()


def test_sap_cancellation_and_unpriced_information_requests_do_not_grow_supplier_rows(conn, archive, tmp_path):
    stages.import_history(conn, tmp_path)
    for ref, number, status in [("P25PB16834", "879551814", "cancelled"), ("R25PW15721", "879551903", None),
                                ("R11PL16767", "879704200", None)]:
        row, = conn.execute("SELECT * FROM agency_solicitation WHERE native_ref=?", (ref,))
        assert row["status"] == status and row["portal_url"] == MERX + number
        assert row["closing_date"] is None
        for table in ("agency_bid", "agency_award"):
            assert not conn.execute(f"SELECT 1 FROM {table} WHERE native_ref=?", (ref,)).fetchall()
    assert not conn.execute("SELECT 1 FROM portal_listing WHERE status <> 'Closed'").fetchall()


def test_green_bus_information_responses_are_not_the_negotiated_bus_orders(conn, archive, tmp_path):
    buyer, _ = archive
    stages.import_history(conn, tmp_path)
    ref = "R32PH17912"
    call, = conn.execute("SELECT * FROM agency_solicitation WHERE buyer_id=? AND native_ref=?", (buyer, ref))
    assert call["portal_url"] == "https://www.merx.com/ttc/torontotransitcommission/solicitations/R32PH17912-Green-Bus-Technology/0000065665"
    assert (call["posted_date"], call["closing_date"], call["status"]) == ("2017-09-08", "2017-09-27", None)
    responses = list(conn.execute("SELECT * FROM agency_bid WHERE buyer_id=? AND native_ref=?", (buyer, ref)))
    assert {r["bidder_name_raw"]: r["result_stage"] for r in responses} == {
        "BYD": "Request for information – candidate for further evaluation",
        "New Flyer": "Request for information – candidate for further evaluation",
        "Nova Bus": "Request for information",
        "Proterra": "Request for information – candidate for further evaluation",
    }
    assert all(r["bid_price"] is None and r["status"] == "not_stated" for r in responses)
    assert not conn.execute("SELECT 1 FROM agency_award WHERE native_ref=?", (ref,)).fetchone()


def test_five_preliminary_rounds_preserve_their_named_participants_without_prices(conn, archive, tmp_path):
    stages.import_history(conn, tmp_path)
    build_supplier_dimension(conn)
    snapshot = build_export_document(conn, generated_at="held")
    ttc = next(b for b in snapshot["buyers"] if b["slug"] == "toronto-transit-commission")
    bids = ttc["bids"]
    assert len(bids) == 24
    assert all(row["bid_price"] is None and row["supplier_id"] and row["hst_basis"] is None for row in bids)
    sets = {ref: {row["bidder_name_raw"]: (row["status"], row["result_stage"]) for row in bids
                  if row["native_ref"] == ref} for ref in ("R25PX15740", "R11PM15715", "R11PN16771", "R32PL16911")}
    assert all(len(group) == 5 for group in sets.values())
    assert set(sets["R25PX15740"]) == {"Accenture", "Deloitte Inc.", "Ernst & Young LLP (EY)", "GroupeX Solutions", "IBM"}
    assert set(sets["R25PX15740"].values()) == {("not_stated", "Prequalification shortlist")}
    assert sets["R11PM15715"]["Buttcon Eastern Joint Venture (BEJV)"] == ("not_stated", "Prequalification passed")
    assert sets["R11PM15715"]["Graham Construction and Engineering LP (Graham)"] == (
        "not_stated", "Prequalification – ineligible at invitation",
    )
    assert set(sets["R11PN16771"]) == {"Buttcon Limited", "Black & McDonald Limited", "GEO. A. Kelson Company Limited",
                                      "Servocraft Limited", "The State Group Inc."}
    buses = sets["R32PL16911"]
    assert all(stage == "Request for information" for _, stage in buses.values())
    assert {name for name, (status, _) in buses.items() if status == "compliant"} == {
        "New Flyer Industries Canada ULC", "Nova Bus, a Division of Volvo Group Canada Inc.",
    }
    assert sum(status == "non_compliant" for status, _ in buses.values()) == 3
    assert not any(row["native_ref"] in sets for row in ttc["awards"])
    assert dict(conn.execute("""SELECT native_ref,closing_date FROM agency_solicitation
                                WHERE portal_url IS NOT NULL AND closing_date IS NOT NULL""")) == {
        "R32PL16911": "2016-10-28", "R11PN16771": "2016-04-29", "R32PH17912": "2017-09-27",
    }
    assert all(v == 0 for v in stages.import_history(conn, tmp_path).values())
    assert build_export_document(conn, generated_at="held") == snapshot


@pytest.mark.parametrize("column, replacement", [
    ("native_ref", "P25PA17749"), ("title", "Other website"), ("status", "Cancelled"),
    ("posted_date", "2017-04-04"), ("closing_date", "2017-05-20"),
    ("source", "other"), ("buyer_label", "Other buyer"), ("portal_url", MERX + "0"),
])
def test_changed_listing_stops_without_partial_additions(conn, archive, tmp_path, column, replacement):
    conn.execute(f"UPDATE portal_listing SET {column}=? WHERE portal_url=?", (replacement, MERX + "879704676"))
    with pytest.raises(ValueError, match="notice"):
        stages.import_history(conn, tmp_path)
    assert conn.execute("SELECT count(*) FROM agency_solicitation").fetchone()[0] == 0


@pytest.mark.parametrize("ref, title", [
    ("P25–PA–17749", "Other"), (None, "P25PA17749_REPOST"), (None, "R11‑PN‑16771"),
    ("R25PX15740", "Other"), (None, "request for pre-qualification -- SAP System integrator services Wave 1"),
    (None, "P25PA17750 - WEBSITE DESIGN & HOSTING"),
    (None, "P25-PA-17750 - WEBSITE DESIGN & HOSTING"),
    (None, "REQUEST FOR PREQUALIFICATION -- SAP SYSTEM INTEGRATOR SERVICES WAVE 1"),
])
def test_unresolved_competition_prevents_the_whole_import(conn, archive, tmp_path, ref, title):
    buyer, _ = archive
    db.upsert_row(conn, PortalListing(buyer, MERX + "0", ref, title, "Closed", posted_date="2017-04-03",
                                     closing_date="2017-05-23", source="merx"), overwrite=False)
    with pytest.raises(ValueError, match="ompeting"):
        stages.import_history(conn, tmp_path)
    assert not conn.execute("SELECT * FROM agency_solicitation").fetchall()


@pytest.mark.parametrize("problem", ["solicitation", "url", "bid", "award", "paper", "same_approval"])
def test_reject_earlier_facts_under_aliases(conn, tmp_path, archive, problem):
    buyer, records = archive
    report = records["P03PL14789"]["staff"][0]
    row = {
        "solicitation": AgencySolicitation(buyer, "P03 PL 14789", "Prior", source="ttc_board"),
        "url": AgencySolicitation(buyer, "prior", portal_url=MERX + "879705061", source="ttc_board"),
        "bid": AgencyBid(buyer, "Other", "Different", report_url=records["R32PL16911"]["staff"][0], source="other"),
        "award": AgencyAward(buyer, "other", "DriverCheck", report_url=report, source="ttc_board"),
        "paper": AgencyAward(buyer, "prior", "Other", report_url=MERX + "879705061?tab=1", source="merx"),
        "same_approval": AgencyAward(buyer, "rekeyed", "DriverCheck Inc.", "$1,154,000", award_date="2014-09-15",
                                     source="ttc_board"),
    }[problem]
    db.upsert_row(conn, row, overwrite=False)
    with pytest.raises(ValueError, match="onflict|uplicate"):
        stages.import_history(conn, tmp_path)
    assert not conn.execute("SELECT * FROM agency_solicitation WHERE native_ref='P03PL14789'").fetchall()


def test_later_competition_can_share_dates_or_staff_report(conn, archive, tmp_path):
    buyer, records = archive
    db.upsert_row(conn, PortalListing(buyer, MERX + "879555844", title="Triennial technical support",
                                     posted_date="2015-04-23", closing_date="2015-06-11", source="merx"),
                  overwrite=False)
    doc = records["R25PX15740"]["staff"][0]
    db.upsert_row(conn, AgencyBid(buyer, "P25PX15779", "IBM", "$90", report_url=doc, source="ttc_board"),
                  overwrite=False)
    stages.import_history(conn, tmp_path)
    assert dict(conn.execute("SELECT native_ref,bid_price FROM agency_bid WHERE bidder_name_raw='IBM'")) == {
        "R25PX15740": None, "P25PX15779": "$90",
    }


@pytest.mark.parametrize("prior, subsequent", [
    ("R11PM15715", "MN1-1"), ("R25PX15740", "P25PX15779"), ("R11PN16771", "M1-115"),
])
def test_shared_reports_keep_earlier_bids_through_both_imports(conn, archive, tmp_path, monkeypatch, prior, subsequent):
    from toronto_bids.sources import ttc_submissions

    buyer, records = archive
    paper = records[prior]["staff"]
    later, = [entry for entry in ttc_submissions.reports()
              if any(call.get("reference") == subsequent for call in entry["calls"])]
    assert later["staff"][0] == paper[0]
    later["staff"] = paper
    url, _, kind = later["decision"]
    body = url.encode()
    later["decision"][1] = digest = hashlib.sha256(body).hexdigest()
    (tmp_path / f"agencies/ttc_history/documents/{digest}.pdf").write_bytes(body)
    db.upsert_row(conn, BackgroundPdf(url, kind=kind, sha256=digest), overwrite=False)
    monkeypatch.setattr(ttc_submissions, "reports", lambda: [later])

    stages.import_history(conn, tmp_path)
    assert ttc_submissions.import_history(conn, tmp_path)["agency_bid"] == len(later["calls"][0]["bids"])
    assert not any(stages.import_history(conn, tmp_path).values())
    assert not any(ttc_submissions.import_history(conn, tmp_path).values())
    assert conn.execute("SELECT count(*) FROM agency_bid WHERE native_ref=?", (prior,)).fetchone()[0] == 5
    conn.execute("UPDATE agency_bid SET bid_price='$4' WHERE native_ref=?", (prior,))
    with pytest.raises(ValueError, match="Conflicting"):
        ttc_submissions.import_history(conn, tmp_path)


@pytest.mark.parametrize("problem", [
    "missing", "hash", "role", "page", "changed", "repriced", "no_motion", "wrong_status",
    "wrong_stage", "extra_vote", "ineligible", "wrong_supplier", "close", "same_total", "posted",
])
def test_reject_changed_evidence_or_misreported_allocations(conn, archive, tmp_path, problem):
    _, records = archive
    ref = {"repriced": "P25PA17749", "no_motion": "P25PB16834", "wrong_status": "R32PL16911",
           "wrong_stage": "R25PX15740", "ineligible": "R11PM15715", "close": "R11PN16771",
           "extra_vote": "R11PL16767", "posted": "R25PX15740"}.get(problem, "P03PL14789")
    item = records[ref]
    url, digest, _ = item["staff"]
    path = tmp_path / f"agencies/ttc_history/documents/{digest}.pdf"
    if problem == "missing":
        path.unlink()
    elif problem == "hash":
        path.write_bytes(b"different PDF")
    elif problem == "role":
        conn.execute("UPDATE background_pdf SET kind='unrelated' WHERE url=?", (url,))
    elif problem == "page":
        conn.execute("UPDATE background_pdf SET text=char(12)||text WHERE url=?", (url,))
    elif problem == "changed":
        item["title"] = "Different"
    elif problem == "repriced":
        item["awards"][0][1] = "$3,000,000"
    elif problem == "no_motion":
        item["evidence"][0].pop(0)
    elif problem == "wrong_status":
        item["bids"][0][1] = "compliant"
    elif problem == "wrong_stage":
        item["bids"][0][2] = "Proposal"
    elif problem == "ineligible":
        item["bids"][2], item["bids"][3] = item["bids"][3], item["bids"][2]
    elif problem == "wrong_supplier":
        item["awards"][0][0] = "Another supplier"
    elif problem == "extra_vote":
        item["awards"] = [["Unknown", "$1,155,990", "2017-07-12", "All stations"]]
    elif problem == "close":
        del item["close"]
    elif problem == "same_total":
        item["awards"][1][1] = "$557,875.00"
        item["awards"][2][1] = "$349,999.00"
    else:
        item["posted"] = "2015-03-27"
    if problem != "changed":
        item["review"] = ttc_confirmations.fingerprint(item, [])
    with pytest.raises((ValueError, OSError)):
        stages.import_history(conn, tmp_path)
    assert not conn.execute("SELECT * FROM agency_solicitation").fetchall()


def test_command_replays_the_named_early_stages_without_other_collections(conn, tmp_path, archive, monkeypatch, capsys):
    import json
    from toronto_bids import cli, config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "bids.sqlite")
    conn.commit()
    with db.connect(config.DB_PATH) as dst:
        conn.backup(dst)
    cmd = ["import-reviewed", "ttc-stages"]
    assert cli.main(cmd) == 0
    counts = json.loads(capsys.readouterr().out)
    assert counts == {"agency_solicitation": 20, "agency_bid": 24, "agency_award": 19}
    assert cli.main(cmd) == 0
    assert not any(json.loads(capsys.readouterr().out).values())


def test_art_contracts_belong_to_the_station_proposals_only(conn, tmp_path, archive):
    buyer, records = archive
    parent = records["R11PL16767"]
    report = parent["staff"][0]
    stages.import_history(conn, tmp_path)
    art = list(conn.execute("""
        SELECT s.native_ref, s.portal_url, s.posted_date, s.closing_date, s.status,
               a.award_date, a.supplier_name_raw, a.award_amount_numeric, a.report_url, a.staff_report_url, a.lot
        FROM agency_solicitation s JOIN agency_award a USING(buyer_id,native_ref)
        WHERE s.buyer_id=? AND a.staff_report_url=? ORDER BY s.native_ref
    """, (buyer, report)))
    assert len(art) == 7
    assert [row["native_ref"] for row in art] == [report + "#page=" + str(i) for i in range(13, 44, 5)]
    assert all(tuple(row[1:6]) == (None, "2016-10-27", "2017-02-09", "awarded", "2017-07-12") for row in art)
    assert all(row["report_url"] == parent["related"][0][0] for row in art)
    assert [row["award_amount_numeric"] for row in art] == [211310, 152550, 119780, 142380, 115260, 138990, 275720]
    assert sum(row["award_amount_numeric"] for row in art) == 1155990
    assert art[0]["supplier_name_raw"] == "Katherine Harvey" and art[0]["lot"] == "Approved concept – Florae"
    assert art[-1]["supplier_name_raw"] == "Implosion Media Ltd., Jennifer Marmin and Daniel Borins"
    assert not conn.execute("SELECT 1 FROM agency_award WHERE native_ref='R11PL16767'").fetchall()
    assert not conn.execute("SELECT 1 FROM agency_bid WHERE native_ref LIKE ?", (report + "%",)).fetchall()
    assert not any(stages.import_history(conn, tmp_path).values())


@pytest.mark.parametrize("problem", ["motion", "minutes", "offset", "period", "vote", "names", "removed"])
def test_station_selections_require_both_approvals_and_each_assigned_limit(conn, tmp_path, archive, problem):
    _, records = archive
    item = records["R11PL16767"]
    if problem in {"motion", "minutes"}:
        target = item["related"][int(problem == "minutes")][0]
        conn.execute("UPDATE background_pdf SET text=replace(text,'Florae','Different') WHERE url=?", (target,))
    elif problem == "offset":
        item["concepts"][0][-1], item["concepts"][1][-1] = "$211,311", "$152,549"
    elif problem == "period":
        item["proposal_close"] = "2016-05-31"
    elif problem == "vote":
        item["approved"] = "2017-07-13"
    elif problem == "names":
        item["concepts"][0][3] = "Katharine Harvey"
    else:
        item["concepts"].pop()
    item["review"] = ttc_confirmations.fingerprint(item, [])
    with pytest.raises(ValueError):
        stages.import_history(conn, tmp_path)
    assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == 0


def test_driver_check_extension_excludes_the_delegated_option_and_the_possible_notice(conn, tmp_path, archive):
    buyer, _ = archive
    db.upsert_row(conn, PortalListing(buyer, MERX + "0000210823", native_ref="P53BB21609",
                                     title="Lab services", source="merx"), overwrite=False)
    stages.import_history(conn, tmp_path)
    earlier = conn.execute("SELECT native_ref FROM agency_solicitation WHERE native_ref='P03PL14789'").fetchone()
    assert earlier
    rows = list(conn.execute("""
        SELECT * FROM agency_award WHERE supplier_name_raw='Driver Check Inc.' ORDER BY id
    """))
    assert len(rows) == 4
    assert [(r["award_amount"], r["award_date"]) for r in rows] == [
        ("$3.71 million", None), ("$2.5 million", None),
        ("$1,699,000", "2024-06-20"), ("$3,150,300", "2024-06-20"),
    ]
    assert sum(r["award_amount_numeric"] for r in rows) == 11059300
    staff = rows[0]["report_url"]
    assert {r["native_ref"] for r in rows} == {staff}
    assert all(r["staff_report_url"] == staff and r["report_url"] != staff for r in rows[2:])
    heading, = conn.execute("SELECT * FROM agency_solicitation WHERE native_ref=?", (staff,))
    assert heading["posted_date"] is heading["closing_date"] is heading["portal_url"] is None
    assert not conn.execute("SELECT * FROM agency_bid WHERE native_ref=?", (staff,)).fetchall()


@pytest.mark.parametrize("problem", ["round", "option", "date", "earlier_name", "wrong_document", "competing_amount"])
def test_delegation_and_pricing_changes_are_not_confirmation(conn, tmp_path, archive, problem):
    buyer, records = archive
    item, = [item for item in records.values() if "funded" in item]
    if problem == "round":
        item["funded"][3] = "$3.150 million"
    elif problem == "option":
        item["funded"][3] = "$3,467,000"
    elif problem == "date":
        item["approved"] = "2025-03-18"
    elif problem == "earlier_name":
        item["supplier"] = "DriverCheck Inc."
    elif problem == "wrong_document":
        item["related"] = [item["staff"]]
        item["evidence"][1] = item["evidence"][0]
    else:
        db.upsert_row(conn, AgencyAward(buyer, "P53BB21609", "Driver Check Inc.", "$3.71 million",
                                       source="merx"), overwrite=False)
    item["review"] = ttc_confirmations.fingerprint(item, [])
    with pytest.raises(ValueError):
        stages.import_history(conn, tmp_path)
    assert not conn.execute("SELECT 1 FROM agency_solicitation").fetchall()


@pytest.mark.parametrize("problem", ["aggregate", "undated", "fragment", "spelling", "voted", "shifted", "two_changes"])
def test_reject_a_moved_approval_or_repeated_limit(conn, archive, tmp_path, problem):
    buyer, records = archive
    art = records["R11PL16767"]
    motion = art["related"][0][0]
    if problem == "shifted":
        art["concepts"][0][1] = 12
        art["review"] = ttc_confirmations.fingerprint(art, [])
    elif problem == "two_changes":
        item = records["P03PL14789"]
        item["awards"][1][1] = "$350,000.00"
        item["review"] = ttc_confirmations.fingerprint(item, [])
    else:
        website = records["P25PA17749"]["staff"][0] + "#page=2"
        possible = next(item["possible_notice"][1] for item in records.values() if "possible_notice" in item)
        row = {
            "aggregate": AgencyAward(buyer, motion, "Artist team", "$1,155,990", report_url=motion, source="other"),
            "undated": AgencyAward(buyer, "Chester", "Katherine Harvey", "$211,310", report_url=motion, source="other"),
            "fragment": AgencyAward(buyer, website, "FCV Interactive", report_url=website, source="other"),
            "spelling": AgencyAward(buyer, possible, "DriverCheck Inc.", "$3,710,000", source="merx"),
            "voted": AgencyAward(buyer, "other", "DriverCheck Inc.", "$1,699,000",
                                 award_date="2024-06-20", source="ttc_board"),
        }[problem]
        db.upsert_row(conn, row, overwrite=False)
    with pytest.raises(ValueError):
        stages.import_history(conn, tmp_path)
    assert not conn.execute("SELECT * FROM agency_solicitation").fetchall()


@pytest.mark.parametrize("change", [
    "name", "order", "qualification", "earlier", "missing_ref", "missing_date", "other_notice", "wrong_role",
])
def test_green_bus_stage_rejects_conflicting_or_incomplete_evidence(conn, archive, tmp_path, change):
    buyer, records = archive
    ref = "R32PH17912"
    item = records[ref]
    if change == "name":
        item["bids"][2][0] = "Nova"
    elif change == "order":
        item["bids"].reverse()
    elif change == "qualification":
        item["bids"][2][2] = item["bids"][0][2]
    elif change == "earlier":
        item["evidence"][0].pop()
    elif change == "missing_ref":
        conn.execute("UPDATE portal_listing SET native_ref=NULL WHERE native_ref=?", (ref,))
    elif change == "missing_date":
        del item["close"]
    elif change == "other_notice":
        db.upsert_row(conn, PortalListing(buyer, MERX + "1", title="Green bus", native_ref=ref, source="merx"),
                      overwrite=False)
    else:
        db.upsert_row(conn, AgencyAward(buyer, ref, "Nova Bus", "$178 million", source="ttc_board"), overwrite=False)
    item["review"] = ttc_confirmations.fingerprint(item, [])
    with pytest.raises(ValueError):
        stages.import_history(conn, tmp_path)
    assert not conn.execute("SELECT 1 FROM agency_solicitation").fetchone()


def test_green_bus_purchases_keep_the_200_hybrids_apart_from_three_battery_orders(conn, archive, tmp_path):
    stages.import_history(conn, tmp_path)
    rows = list(conn.execute("""
        SELECT s.native_ref,s.portal_url,s.status,a.* FROM agency_solicitation s JOIN agency_award a
          USING (buyer_id,native_ref) WHERE s.title LIKE '%electric bus%' ORDER BY a.supplier_name_raw
    """))
    assert [r["supplier_name_raw"] for r in rows] == ["BYD Canada", "New Flyer Industries", "Nova Bus", "Proterra Inc."]
    byd, flyer, nova, proterra = rows
    assert all(r["status"] == "awarded" and r["portal_url"] is None for r in rows)
    assert nova["native_ref"].endswith("#page=12") and nova["native_ref"] == nova["report_url"]
    assert nova["award_amount_numeric"] == 178_000_000 and nova["award_date"] == "2018-05-19"
    assert nova["lot"] == "200 hybrids"
    assert byd["native_ref"] == flyer["native_ref"] == proterra["native_ref"]
    assert byd["native_ref"].endswith("#page=15")
    for row in (byd, flyer, proterra):
        assert row["report_url"].endswith("#page=32")
        assert row["award_amount"] is row["award_amount_numeric"] is row["award_date"] is None
    for ref in (nova["native_ref"], proterra["native_ref"]):
        assert not conn.execute("SELECT 1 FROM agency_bid WHERE native_ref=?", (ref,)).fetchone()


@pytest.mark.parametrize("change", [
    "ceiling", "late_supplier", "pending_only", "alias", "aggregate", "separate_work", "order_url",
])
def test_green_bus_orders_require_issued_quantities_and_separate_contracts(conn, archive, tmp_path, change):
    buyer, records = archive
    item = records["R32PH17912"]
    _, update, accounts = item["related"]
    if change == "ceiling":
        item["hybrid"][2] = "$230 million"
    elif change == "late_supplier":
        item["battery"].reverse()
    elif change == "pending_only":
        item["evidence"][3].pop(1)
    elif change == "alias":
        db.upsert_row(conn, AgencyAward(buyer, "another", "Nova Bus", "$178 million",
                                        report_url=update[0], source="other"), overwrite=False)
    elif change == "order_url":
        db.upsert_row(conn, AgencySolicitation(buyer, update[0], "Battery buses", source="other"), overwrite=False)
    else:
        name = "Other supplier" if change == "separate_work" else "Proterra Inc."
        db.upsert_row(conn, AgencyAward(buyer, "other", name, "$88.2 million",
                                        report_url=accounts[0] + "#page=32", source="other"), overwrite=False)
    item["review"] = ttc_confirmations.fingerprint(item, [])
    if change == "separate_work":
        assert stages.import_history(conn, tmp_path)["agency_bid"] == 24
    else:
        with pytest.raises(ValueError):
            stages.import_history(conn, tmp_path)
        assert not conn.execute("SELECT 1 FROM agency_bid").fetchone()


@pytest.mark.parametrize("name", [
    "New Flyer", "New Flyer Industries Canada ULC", "BYD", "BYD Canada Company Limited", "Proterra",
    "Nova", "Nova Bus Inc.", "Nova Bus, a Division of Volvo Group Canada Inc.",
])
def test_green_bus_duplicate_check_recognizes_other_printed_names(conn, archive, tmp_path, name):
    buyer, records = archive
    _, _, accounts = records["R32PH17912"]["related"]
    if name.startswith("Nova"):
        prior = AgencyAward(buyer, "other", name, "$178,000,000", award_date="2018-05-19", source="other")
    else:
        prior = AgencyAward(buyer, "other", name, "$88.2 million", report_url=accounts[0] + "#page=32", source="other")
    db.upsert_row(conn, prior, overwrite=False)
    with pytest.raises(ValueError, match="duplicate"):
        stages.import_history(conn, tmp_path)
    assert not conn.execute("SELECT 1 FROM agency_solicitation").fetchone()


@pytest.mark.parametrize("misplaced", ["hybrid", "battery", "bid"])
def test_green_bus_update_cannot_move_other_purchases_to_the_existing_diesel_order(
    conn, archive, tmp_path, misplaced,
):
    buyer, records = archive
    update = records["R32PH17912"]["related"][1][0]
    ref = "P32PL17757"
    if misplaced == "bid":
        row = AgencyBid(buyer, ref, "BYD", report_url=update + "#page=15", source="other")
    elif misplaced == "battery":
        row = AgencyAward(buyer, ref, "Proterra Inc.", report_url=update + "#page=15", source="other")
    else:
        row = AgencyAward(buyer, ref, "Nova Bus", "$178 million", report_url=update + "#page=12", source="other")
    db.upsert_row(conn, row, overwrite=False)
    with pytest.raises(ValueError):
        stages.import_history(conn, tmp_path)
    assert not conn.execute("SELECT 1 FROM agency_solicitation").fetchone()


@pytest.mark.parametrize("wrong_report", [False, True])
def test_only_the_reviewed_diesel_conversion_can_reuse_the_bus_update(conn, archive, tmp_path, wrong_report):
    buyer, records = archive
    update = records["R32PH17912"]["related"][1][0]
    staff = records["R32PL16911"]["staff"][0]
    conversion = AgencyAward(
        buyer, "P32PL17757", "Nova Bus, a Division of Volvo Group Canada Inc.", "$15.9 million",
        lot="January 2018 change – 54 of 325 diesel buses to hybrids", report_url=update + "#page=12",
        staff_report_url=update if wrong_report else staff, source="ttc_board",
    )
    db.upsert_row(conn, conversion, overwrite=False)
    if wrong_report:
        with pytest.raises(ValueError):
            stages.import_history(conn, tmp_path)
    else:
        assert stages.import_history(conn, tmp_path)["agency_award"] == 19

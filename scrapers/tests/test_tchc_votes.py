"""Original Housing approvals, later changes and the pre-solicitation for Moss Park."""

import hashlib
import json
import sqlite3

import pytest

from toronto_bids import cli, config, extraction
from toronto_bids.buyers import seed_buyers
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf, PortalListing
from toronto_bids.sources import tchc_votes as review
from toronto_bids.store import db


def _rows(conn, sql):
    return list(map(tuple, conn.execute(sql)))


@pytest.fixture
def staged(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    for key, (url, _) in {**review.MINUTES, **review.BACKGROUNDERS}.items():
        suffix = ".pdf" if url.endswith(".pdf") else ".html"
        content = (b"%PDF-" if suffix == ".pdf" else b"<html>") + url.encode()
        digest = hashlib.sha256(content).hexdigest()
        group = review.MINUTES if key in review.MINUTES else review.BACKGROUNDERS
        monkeypatch.setitem(group, key, (url, digest))
        folder = tmp_path / "agencies/tchc_votes"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / (digest + suffix)).write_bytes(content)
    for year, report in review.ANNUAL.items():
        content = b"%PDF-" + year.encode()
        digest = hashlib.sha256(content).hexdigest()
        monkeypatch.setitem(report, "sha256", digest)
        folder = tmp_path / "agencies/tchc_awards"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / (digest + ".pdf")).write_bytes(content)
    for url, digest, _ in review.REPORTS.values():
        db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
    for notices, status, result in ((review.NOTICES, "Awarded", "public_award"),
                                    (review.PRE_NOTICE, "Closed", "no_public_award")):
        for url, ref, title, close in notices.values():
            db.upsert_row(conn, PortalListing(
                buyer, url, ref, title + " ", status, closing_date=close, source="bonfire",
                buyer_label="Toronto Community Housing", result_notice=result,
            ), overwrite=False)
    return buyer


def test_named_recipients_distinct_changes_and_confirmed_moss_park_award(conn, tmp_path, staged):
    portal = _rows(conn, "SELECT * FROM portal_listing")
    assert review.import_votes(conn, tmp_path) == {"agency_solicitation": 24, "agency_bid": 7, "agency_award": 57}
    assert _rows(conn, "SELECT count(*),count(award_amount),count(award_date) FROM agency_award") == [(57, 22, 56)]
    assert not _rows(conn, "SELECT * FROM agency_bid WHERE native_ref NOT IN ('RFVQ 18262','RFP 19159','RFQ 23075')")
    assert _rows(conn, """
        SELECT native_ref,count(*) FROM agency_award WHERE award_amount_numeric IS NULL GROUP BY native_ref ORDER BY 1
    """) == [
        ("RFP 19159", 1), ("TCHC:2019-46", 4), ("TCHC:2020-15", 4), ("TCHC:2020-60", 9), ("TCHC:2020-61", 6),
        ("TCHC:2020-62", 4), ("TCHC:2020-96", 3), ("TCHC:C2018-11", 4),
    ]
    assert _rows(conn, """
        SELECT native_ref,portal_url FROM agency_solicitation WHERE portal_url IS NOT NULL ORDER BY 1
    """) == [
        ("RFP 20045", review.NOTICES["20045"][0]), ("TCHC:2020-40", review.NOTICES["19173"][0]),
        ("TCHC:2020-62", review.NOTICES["20098"][0]),
    ]
    assert _rows(conn, """
        SELECT supplier_name_raw,award_date,award_amount FROM agency_award
        WHERE native_ref IN ('RFP 20045','TCHC:2020-40') ORDER BY native_ref
    """) == [
        ("Martinway Contracting Ltd.", None, "$4,024,935.00"),
        ("Safe Guard Inc. 24/7 O/A Termi Guard 24/7", "2020-06-24", "$6,000,000.00"),
    ]
    assert _rows(conn, """
        SELECT award_date,award_amount FROM agency_award WHERE supplier_name_raw LIKE 'United Building%'
        ORDER BY award_date
    """) == [("2020-04-27", "$328,791.45"), ("2020-09-25", "$750,300.00")]
    assert _rows(conn, """
        SELECT native_ref,award_amount FROM agency_award WHERE supplier_name_raw LIKE 'Canadian Turner%'
        OR supplier_name_raw LIKE 'Dixon Hall%' OR supplier_name_raw LIKE '2218029%' ORDER BY supplier_name_raw
    """) == [
        ("TCHC:2020-55", "$1,672,000.00"), ("TCHC:2020-35", "$2,140,580.00"), ("TCHC:2020-35", "$947,460.00"),
    ]
    assert dict(conn.execute("SELECT kind,count(*) FROM background_pdf GROUP BY kind")) == {
        "agency_board": 2, "tchc_awards": 3, "tchc_votes": 20,
    }
    assert not _rows(conn, """
        SELECT 1 FROM agency_award a LEFT JOIN background_pdf b
        ON b.url = CASE WHEN instr(a.report_url,'#') THEN substr(a.report_url,1,instr(a.report_url,'#')-1)
                        ELSE a.report_url END
        WHERE b.sha256 IS NULL OR (a.staff_report_url IS NOT NULL
             AND NOT EXISTS (SELECT 1 FROM background_pdf b WHERE b.url=a.staff_report_url AND b.sha256 IS NOT NULL))
    """)
    before = conn.total_changes
    assert review.import_votes(conn, tmp_path) == {"agency_solicitation": 0, "agency_bid": 0, "agency_award": 0}
    assert before == conn.total_changes
    assert _rows(conn, "SELECT * FROM portal_listing") == portal


@pytest.mark.parametrize("column", [
    "title='Different project'", "native_ref='RFP 22000'", "closing_date=NULL", "buyer_label='Toronto Seniors Housing'",
    "source='merx'", "status='Closed'", "result_notice='no_public_award'",
])
def test_changed_termite_notice_never_gains_a_link(conn, tmp_path, staged, column):
    conn.execute(f"UPDATE portal_listing SET {column} WHERE portal_url=?", (review.NOTICES["19173"][0],))
    with pytest.raises(ValueError, match="notice"):
        review.import_votes(conn, tmp_path)
    assert not _rows(conn, "SELECT * FROM agency_award")


@pytest.mark.parametrize("case", ["removed", "changed", "unexpected"])
def test_moss_park_selects_only_the_procurement_not_a_similar_advance_notice(conn, tmp_path, staged, case):
    if case == "removed":
        conn.execute("DELETE FROM portal_listing WHERE portal_url=?", (review.NOTICES["20045"][0],))
    elif case == "changed":
        conn.execute("UPDATE portal_listing SET status='Awarded' WHERE portal_url=?", (review.PRE_NOTICE["20045"][0],))
    else:
        db.upsert_row(conn, PortalListing(
            staged, "https://example.com/other", "RFP #20045", "Another notice", "Closed", source="bonfire",
        ), overwrite=False)
    with pytest.raises(ValueError, match="notice"):
        review.import_votes(conn, tmp_path)
    assert not _rows(conn, "SELECT * FROM agency_solicitation")


@pytest.mark.parametrize("ref", ["RFP-20045", "RFP 19173", "RFP 19267", "RFVQ-17065", "RFP 20098-PP",
                                  "VAC 19638", "RFP 19344", "BIFAC 2019:98", "BIFAC:2020-20",
                                  "VAC 20314", "TCHC 2020:62", "VAC 20127", "https://torontohousing.bonfirehub.ca/opportunities/31520"])
def test_other_sources_cannot_supply_a_duplicate_approval_or_competition(conn, tmp_path, staged, ref):
    db.upsert_row(conn, AgencyAward(staged, ref, "Other", source="tchc_awards"), overwrite=False)
    with pytest.raises(ValueError, match="Conflicting|overlap"):
        review.import_votes(conn, tmp_path)
    assert not _rows(conn, "SELECT * FROM background_pdf WHERE kind='tchc_votes'")
    assert not _rows(conn, "SELECT * FROM agency_award WHERE source='tchc_votes'")


@pytest.mark.parametrize("case", ["bid", "amount", "notice", "label", "unexpected"])
def test_replay_verifies_prior_results_and_preserves_every_record_on_conflict(conn, tmp_path, staged, case):
    review.import_votes(conn, tmp_path)
    if case == "bid":
        db.upsert_row(conn, AgencyBid(staged, "TCHC:2020-62", "Other", source="tchc_votes"), overwrite=False)
    elif case == "notice":
        conn.execute("UPDATE agency_solicitation SET portal_url=NULL WHERE native_ref='RFP 20045'")
    elif case == "amount":
        conn.execute("UPDATE agency_award SET award_amount='$20,000,000' WHERE native_ref='TCHC:2020-62'")
    elif case == "label":
        conn.execute("UPDATE agency_solicitation SET title='Other work' WHERE native_ref='TCHC:2020-62'")
    else:
        db.upsert_row(conn, AgencySolicitation(staged, "Other", "Other", source="tchc_votes"), overwrite=False)
    changes = conn.total_changes
    with pytest.raises(ValueError, match="Conflicting"):
        review.import_votes(conn, tmp_path)
    assert changes == conn.total_changes


@pytest.mark.parametrize("problem", ["missing", "html", "pdf", "register", "staff", "kind", "pending"])
def test_replay_checks_originals_and_prior_receipts(conn, tmp_path, staged, problem):
    review.import_votes(conn, tmp_path)
    files = list(review.documents(tmp_path))
    url, sheet, _ = next((u, p, d) for u, p, d in files if p.suffix == ".html")
    if problem == "missing":
        sheet.unlink()
    elif problem == "html":
        sheet.write_text("<html>Changed</html>")
    elif problem == "pdf":
        next(p for _, p, _ in files if p.suffix == ".pdf").write_bytes(b"%PDF-changed")
    elif problem == "register":
        next((tmp_path / "agencies/tchc_awards").glob("*.pdf")).write_bytes(b"%PDF-changed")
    elif problem == "staff":
        conn.execute("DELETE FROM background_pdf WHERE kind='agency_board'")
    elif problem == "kind":
        conn.execute("UPDATE background_pdf SET kind='agency_board' WHERE url=?", (url,))
    else:
        conn.execute("UPDATE background_pdf SET http_status=503 WHERE url=?", (url,))
    before = conn.total_changes
    with pytest.raises((FileNotFoundError, ValueError), match="TCHC|PDF"):
        review.import_votes(conn, tmp_path)
    assert conn.total_changes == before


def test_error_after_receipts_and_among_awards_rolls_back_only_this_import(conn, tmp_path, staged):
    before = _rows(conn, "SELECT * FROM background_pdf")
    conn.execute("""
        CREATE TRIGGER blocked_before_vote BEFORE INSERT ON agency_award WHEN NEW.native_ref='TCHC:2020-61'
        BEGIN SELECT RAISE(ABORT,'blocked'); END
    """)
    with pytest.raises(sqlite3.IntegrityError, match="blocked"):
        review.import_votes(conn, tmp_path)
    assert _rows(conn, "SELECT * FROM background_pdf") == before
    assert not _rows(conn, "SELECT * FROM agency_solicitation")
    assert not _rows(conn, "SELECT * FROM agency_award")
    assert _rows(conn, "SELECT count(*) FROM portal_listing") == [(4,)]


@pytest.mark.parametrize("changed", [False, True])
def test_moss_park_legacy_alias_is_limited_to_the_known_unlinked_change(conn, tmp_path, staged, changed):
    decision = next(c for c in review.tchc_decisions.EVIDENCE["decision"] if c.get("change") == "TCHC:2022-76")
    report, = decision["reports"]
    old = report[3]
    db.upsert_row(conn, AgencySolicitation(
        staged, old, report[5]["title"], "awarded", source="tchc_board",
    ), overwrite=False)
    db.upsert_row(conn, AgencyAward(
        staged, old, "Other" if changed else "Martinway Contracting Ltd.", "$34,867.86", award_date="2022-12-08",
        source="tchc_board", report_url=review.tchc_decisions.BASE + report[0],
    ), overwrite=False)
    if changed:
        with pytest.raises(ValueError, match="overlap"):
            review.import_votes(conn, tmp_path)
        return
    original = _rows(conn, "SELECT * FROM agency_award")
    review.import_votes(conn, tmp_path)
    assert _rows(conn, "SELECT * FROM agency_award WHERE source='tchc_board'") == original
    assert _rows(conn, "SELECT portal_url FROM agency_solicitation WHERE native_ref='RFP 19173'") == [(None,)]


def test_rounded_annual_order_on_another_key_cannot_duplicate_an_approval(conn, tmp_path, staged):
    db.upsert_row(conn, AgencyAward(
        staged, "Other report", "Firenza Plumbing and Heating Ltd", "$893,218", source="tchc_history",
    ), overwrite=False)
    with pytest.raises(ValueError, match="repeated"):
        review.import_votes(conn, tmp_path)
    assert not _rows(conn, "SELECT * FROM agency_award WHERE source='tchc_votes'")


def test_shared_amount_requires_several_distinct_suppliers(conn, tmp_path, staged, monkeypatch):
    shared = next(c for c in review.DECISIONS if c["ref"] == "TCHC:2020-62")
    monkeypatch.setitem(shared, "suppliers", ["Joe Pace", "JOE PACE "])
    with pytest.raises(ValueError, match="shared"):
        review.import_votes(conn, tmp_path)
    assert not _rows(conn, "SELECT * FROM background_pdf WHERE kind='tchc_votes'")


def test_minutes_cli_verifies_receipts_and_uses_only_held_paths(conn, staged, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "bids.sqlite")
    first, path, digest = next(review.documents(tmp_path))
    db.upsert_row(conn, BackgroundPdf(first, kind="tchc_votes", sha256=digest, local_path="/untrusted"), overwrite=False)
    conn.commit()
    with db.connect(config.DB_PATH) as archive:
        conn.backup(archive)
    command = ["import-reviewed", "tchc-votes"]
    assert cli.main(command) == 0
    assert json.loads(capsys.readouterr().out) == {"agency_solicitation": 24, "agency_bid": 7, "agency_award": 57}
    with db.connect(config.DB_PATH) as archive:
        assert _rows(archive, "SELECT count(*),count(supplier_id) FROM agency_award") == [(57, 57)]
        assert _rows(archive, "SELECT count(*),count(supplier_id) FROM agency_bid") == [(7, 7)]
        assert _rows(archive, "SELECT local_path FROM background_pdf WHERE local_path='/untrusted'") == [("/untrusted",)]
        for clause in extraction.CORPORA.values():
            assert not _rows(archive, f"SELECT 1 FROM background_pdf bp WHERE bp.kind='tchc_votes' AND ({clause})")
    assert cli.main(command) == 0
    assert not any(json.loads(capsys.readouterr().out).values())
    path.write_bytes(b"<html>changed</html>")
    assert cli.main(command) == 1
    assert "hash mismatch" in capsys.readouterr().err


def test_committee_approvals_keep_each_amount_and_the_reported_scope(conn, tmp_path, staged):
    review.import_votes(conn, tmp_path)
    assert _rows(conn, """
        SELECT native_ref,award_date,supplier_name_raw,award_amount
        FROM agency_award WHERE native_ref LIKE 'BIFAC:%' ORDER BY award_date, lot
    """) == [
        ("BIFAC:2019-78", "2019-10-08", "Tyco Integrated Fire & Security Canada", "$600,600.00"),
        ("BIFAC:2019-98", "2019-11-20", "Superior Boiler Works and Welding Ltd.", "$3,494,946.00"),
        ("BIFAC:2019-107", "2019-12-20", "Eurotech Safety Inc.", "$780,000.00"),
        ("BIFAC:2020-17", "2020-05-20", "PwC", "$236,360.00"),
        ("BIFAC:2020-17", "2020-05-20", "PwC", "$122,776.00"),
        ("BIFAC:2020-20", "2020-06-17", "Schindler Elevator Canada", "$892,500.00"),
        ("BIFAC:2020-55", "2020-09-14", "Zegas Group Ltd.", "$1,221,420.00"),
    ]
    assert _rows(conn, "SELECT substr(lot,1,8) FROM agency_award WHERE supplier_name_raw='PwC' ORDER BY lot") == [
        ("Change 3",), ("Change 4",),
    ]
    assert _rows(conn, "SELECT report_url FROM agency_award WHERE native_ref='BIFAC:2020-55'") == [
        (review.MINUTES["bifac_2020_09_14"][0] + "#page=16",),
    ]
    assert _rows(conn, """
        SELECT a.staff_report_url,s.portal_url FROM agency_award a JOIN agency_solicitation s USING(buyer_id,native_ref)
        WHERE a.native_ref='BIFAC:2019-98'
    """) == [(review.tchc_awards.url("2019"), None)]
    assert not _rows(conn, "SELECT * FROM agency_bid WHERE native_ref NOT IN ('RFVQ 18262','RFP 19159','RFQ 23075')")


def test_earlier_vote_import_survives_missing_committee_records_and_upgrade(conn, tmp_path, staged, monkeypatch):
    with monkeypatch.context() as earlier:
        earlier.setattr(review, "DECISIONS", [
            c for c in review.DECISIONS if not c["ref"].startswith("BIFAC:") and "evaluation" not in c and "offer" not in c
        ])
        earlier.setattr(review, "BACKGROUNDERS", {})
        for key in tuple(review.MINUTES):
            if key.startswith("bifac_") and key != "bifac_2020_09_14":
                earlier.delitem(review.MINUTES, key)
        earlier.delitem(review.ANNUAL, "2019")
        assert review.import_votes(conn, tmp_path) == {"agency_solicitation": 15, "agency_award": 48}
    before = _rows(conn, "SELECT * FROM agency_award ORDER BY id")
    _, path, _ = next(review.documents(tmp_path, keys=["bifac_2019_11_20"]))
    content = path.read_bytes()
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="hash mismatch"):
        review.import_votes(conn, tmp_path)
    assert _rows(conn, "SELECT * FROM agency_award ORDER BY id") == before
    path.write_bytes(content)
    assert review.import_votes(conn, tmp_path) == {"agency_solicitation": 9, "agency_bid": 7, "agency_award": 9}
    assert _rows(conn, "SELECT * FROM agency_award WHERE native_ref NOT LIKE 'BIFAC:%' AND native_ref NOT IN ('RFP 19159','RFQ 23075') ORDER BY id") == before


def test_lobby_approval_minutes_have_same_pinned_urls_as_the_archived_receipts():
    for day in ("2022-03-08", "2023-06-23", "2023-09-08"):
        path, digest = review.tchc_decisions.EVIDENCE["minutes"][day]
        assert review.MINUTES["bifac_" + day.replace("-", "_")] == [review.tchc_decisions.BASE + path, digest]


@pytest.mark.parametrize("failure", ["absent", "changed", "interrupt"])
def test_lobby_receipts_upgrade_without_removing_any_earlier_votes(conn, tmp_path, staged, monkeypatch, failure):
    additions = ["bifac_2022_03_08", "bifac_2023_09_08"]
    with monkeypatch.context() as earlier:
        for key in additions:
            earlier.delitem(review.MINUTES, key)
        assert review.import_votes(conn, tmp_path) == {"agency_solicitation": 24, "agency_bid": 7, "agency_award": 57}
    original = _rows(conn, "SELECT * FROM agency_award ORDER BY id")
    old = _rows(conn, "SELECT * FROM background_pdf ORDER BY id")
    url, path, _ = next(review.documents(tmp_path, keys=additions[1:]))
    content = path.read_bytes()
    if failure == "absent":
        path.unlink()
        with pytest.raises(FileNotFoundError, match="Missing TCHC minutes"):
            review.import_votes(conn, tmp_path)
    elif failure == "changed":
        path.write_bytes(b"changed")
        with pytest.raises(ValueError, match="hash mismatch"):
            review.import_votes(conn, tmp_path)
    else:
        conn.execute(f"""
            CREATE TEMP TRIGGER stop_lobby BEFORE INSERT ON background_pdf WHEN new.url='{url}'
            BEGIN SELECT RAISE(ABORT, 'interrupted'); END
        """)
        with pytest.raises(sqlite3.IntegrityError, match="interrupted"):
            review.import_votes(conn, tmp_path)
        conn.execute("DROP TRIGGER stop_lobby")
    assert _rows(conn, "SELECT * FROM background_pdf ORDER BY id") == old
    path.write_bytes(content)
    assert review.import_votes(conn, tmp_path) == {"agency_solicitation": 0, "agency_bid": 0, "agency_award": 0}
    assert _rows(conn, "SELECT count(*) FROM background_pdf WHERE kind='tchc_votes'") == [(20,)]
    assert _rows(conn, "SELECT * FROM agency_award ORDER BY id") == original


def test_regent_park_three_developers_qualified_and_all_three_presented(conn, staged, tmp_path):
    for _ in range(2):
        review.import_votes(conn, tmp_path)
        assert _rows(conn, """
            SELECT native_ref, status, portal_url, posted_date, closing_date FROM agency_solicitation
            WHERE native_ref IN ('RFP 19159','RFVQ 18262') ORDER BY 1
        """) == [("RFP 19159", "awarded", None, None, None), ("RFVQ 18262", None, None, None, None)]
        assert _rows(conn, """
            SELECT native_ref,bidder_name_raw,status,bid_price,result_stage,report_url FROM agency_bid
            WHERE native_ref IN ('RFP 19159','RFVQ 18262') ORDER BY 1,2
        """) == [
            (ref, name, "not_stated", None, stage, review.BACKGROUNDERS[key][0])
            for ref, stage, key in [
                ("RFP 19159", "Rated proposal advanced to best and final offer", "regent_selection"),
                ("RFVQ 18262", "Passed the qualification threshold", "regent_background"),
            ]
            for name in ("Capital Developments", "The Daniels Corporation", "Tridel Builders Inc.")
        ]
        assert _rows(conn, """
            SELECT native_ref,supplier_name_raw,award_amount,award_date,report_url,staff_report_url FROM agency_award
            WHERE native_ref IN ('RFP 19159','RFVQ 18262') OR supplier_name_raw LIKE '%Deltera%'
        """) == [("RFP 19159", "Tridel Builders Inc.", None, "2020-12-15",
                   review.MINUTES["board_2020_12_15"][0], None)]
        assert _rows(conn, """
            SELECT count(*),count(DISTINCT a.report_url) FROM agency_bid a JOIN background_pdf b ON b.url=a.report_url
            WHERE b.kind='tchc_votes' AND b.sha256 IS NOT NULL AND b.http_status IS NULL
        """) == [(6, 2)]


@pytest.mark.parametrize("issue", ["receipt", "missing", "changed", "roster", "amount", "winner", "other",
                                   "heading", "portal", "alias", "interrupted"])
def test_regent_records_and_evaluated_proponents_are_required_on_upgrade(conn, staged, tmp_path, monkeypatch, issue):
    selection = next(item for item in review.DECISIONS if item["ref"] == "RFP 19159")
    with monkeypatch.context() as earlier:
        earlier.setattr(review, "DECISIONS", [item for item in review.DECISIONS if item is not selection])
        for key in ("regent_background", "regent_selection"):
            earlier.delitem(review.BACKGROUNDERS, key)
        assert review.import_votes(conn, tmp_path) == {"agency_solicitation": 22, "agency_bid": 1, "agency_award": 56}
    old = _rows(conn, "SELECT * FROM agency_award ORDER BY id")
    url, path, _ = next(review.documents(tmp_path, keys=["regent_selection"]))
    if issue == "missing":
        path.unlink()
    elif issue == "changed":
        path.write_bytes(b"<html>different")
    elif issue == "receipt":
        db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256="other"), overwrite=False)
    elif issue == "roster":
        names = selection["evaluation"]["proponents"]
        monkeypatch.setitem(selection["evaluation"], "proponents", [names[0], names[0].upper(), names[-1]])
    elif issue in ("amount", "winner"):
        monkeypatch.setitem(selection, "awards", [["Tridel Builders Inc.", "$1,000,000"]] if issue == "amount"
                            else [["Deltera Inc.", ""]])
    elif issue == "portal":
        db.upsert_row(conn, PortalListing(staged, "Other", title="RFP 19159"), overwrite=False)
    elif issue == "other":
        db.upsert_row(conn, AgencyBid(staged, "RFVQ 18262", "Other", source="other"), overwrite=False)
    elif issue == "heading":
        db.upsert_row(conn, AgencySolicitation(staged, "Other", "RFVQ 18262", source="other"), overwrite=False)
    elif issue == "alias":
        db.upsert_row(conn, AgencyAward(staged, "TCHC:2020-89", "Other", source="other"), overwrite=False)
    else:
        conn.execute("""
            CREATE TEMP TRIGGER fail_regent BEFORE INSERT ON agency_bid WHEN NEW.native_ref='RFP 19159'
            BEGIN SELECT RAISE(ABORT,'interrupted'); END
        """)
    tables = ("background_pdf", "agency_solicitation", "agency_bid", "agency_award")
    before = [_rows(conn, f"SELECT * FROM {table} ORDER BY id") for table in tables]
    error = {"missing": FileNotFoundError, "interrupted": sqlite3.IntegrityError}.get(issue, ValueError)
    with pytest.raises(error):
        review.import_votes(conn, tmp_path)
    assert [_rows(conn, f"SELECT * FROM {table} ORDER BY id") for table in tables] == before
    if issue == "interrupted":
        conn.execute("DROP TRIGGER fail_regent")
        assert review.import_votes(conn, tmp_path) == {"agency_solicitation": 2, "agency_bid": 6, "agency_award": 1}
        assert _rows(conn, "SELECT * FROM agency_award ORDER BY id")[:-1] == old


_VISTA = "RFQ 23075"
_VISTA_NOTICE = "https://torontohousing.bonfirehub.ca/opportunities/64244"


def _previous_votes(conn, tmp_path, monkeypatch):
    with monkeypatch.context() as previous:
        previous.delitem(review.MINUTES, "bifac_2023_06_23")
        previous.delitem(review.BACKGROUNDERS, "vista")
        previous.setattr(review, "DECISIONS", [item for item in review.DECISIONS if item["ref"] != _VISTA])
        assert review.import_votes(conn, tmp_path) == {"agency_solicitation": 23, "agency_bid": 6, "agency_award": 56}


def test_hardware_committee_receipts_and_conflicting_notice_preserve_one_named_bid(conn, tmp_path, staged, monkeypatch):
    _previous_votes(conn, tmp_path, monkeypatch)
    previous = _rows(conn, "SELECT * FROM agency_award ORDER BY id")
    db.upsert_row(conn, PortalListing(
        staged, _VISTA_NOTICE, _VISTA, "Supply of Security Hardware 2023 Capital Project", "Awarded",
        closing_date="2023-04-14T18:00:00+00:00", source="bonfire", buyer_label="Toronto Community Housing",
        result_notice="public_award",
    ), overwrite=False)
    listings = _rows(conn, "SELECT * FROM portal_listing ORDER BY id")
    case = next(c for c in review.DECISIONS if c["ref"] == _VISTA)
    assert (case["offer"]["received"], case["offer"]["qualified"]) == (11, 8)
    staff = review.BACKGROUNDERS["vista"][0]
    vote = review.MINUTES["bifac_2023_06_23"][0]
    for added in (1, 0):
        assert review.import_votes(conn, tmp_path) == {
            "agency_solicitation": added, "agency_bid": added, "agency_award": added,
        }
        assert _rows(conn, """
            SELECT posted_date,closing_date,status,portal_url FROM agency_solicitation WHERE native_ref='RFQ 23075'
        """) == [("2023-03-17", "2023-04-03", "awarded", None)]
        assert _rows(conn, """
            SELECT bidder_name_raw,bid_price,status,result_stage,report_url FROM agency_bid WHERE native_ref='RFQ 23075'
        """) == [("V.S.I Inc. o/a Vista Security", "$2,557,459.22", "compliant",
                   "Lowest-priced qualified submission", staff + "#page=2")]
        assert _rows(conn, """
            SELECT supplier_name_raw,award_amount,award_date,report_url,staff_report_url FROM agency_award
            WHERE native_ref='RFQ 23075'
        """) == [("V.S.I. Inc. o/a Vista Security", "$2,557,459.22", "2023-06-23", vote + "#page=10", staff)]
        assert _rows(conn, "SELECT * FROM portal_listing ORDER BY id") == listings
        assert _rows(conn, "SELECT * FROM agency_award WHERE native_ref!='RFQ 23075' ORDER BY id") == previous
        assert _rows(conn, "SELECT COUNT(*) FROM background_pdf WHERE kind='tchc_votes'") == [(20,)]


@pytest.mark.parametrize("issue", [
    "staff", "vote", "changed", "kind", "pending", "price", "name", "count", "close", "linked",
    "alias", "other_award", "other_bid", "notice_award", "notice_link", "interrupted",
])
def test_hardware_offer_and_vote_must_agree_before_any_import(conn, tmp_path, staged, monkeypatch, issue):
    _previous_votes(conn, tmp_path, monkeypatch)
    case = next(c for c in review.DECISIONS if c["ref"] == _VISTA)
    offer = case["offer"]
    key = "bifac_2023_06_23" if issue == "vote" else "vista"
    url, path, digest = next(review.documents(tmp_path, keys=[key]))
    if issue in ("staff", "vote"):
        path.unlink()
    elif issue == "changed":
        path.write_bytes(b"%PDF-other")
    elif issue in ("kind", "pending"):
        db.upsert_row(conn, BackgroundPdf(
            url, kind="agency_board" if issue == "kind" else "tchc_votes", sha256=digest,
        ), overwrite=False)
        if issue == "pending":
            conn.execute("UPDATE background_pdf SET http_status=503 WHERE url=?", (url,))
    elif issue in ("price", "name", "count"):
        if issue == "price":
            monkeypatch.setitem(offer, "price", "$2,557,459")
        elif issue == "name":
            monkeypatch.setitem(offer, "bidder", "Another supplier")
        else:
            monkeypatch.setitem(offer, "qualified", 12)
    elif issue == "close":
        monkeypatch.setitem(case, "closed", case["date"])
    elif issue == "linked":
        monkeypatch.setitem(case, "notice", "20045")
    elif issue == "alias":
        db.upsert_row(conn, AgencySolicitation(staged, "RFQ-23075 PP", source="tchc_board"), overwrite=False)
    elif issue == "other_award":
        db.upsert_row(conn, AgencyAward(staged, "BIFAC:2023-54", "Other", source="tchc_board"), overwrite=False)
    elif issue == "other_bid":
        db.upsert_row(conn, AgencyBid(
            staged, "RFQ 23074", "V.S.I. Inc. o/a Vista Security", "$2,557,459", source="tchc_board",
        ), overwrite=False)
    elif issue == "notice_award":
        db.upsert_row(conn, AgencyAward(staged, _VISTA_NOTICE, "Other", source="tchc_awards"), overwrite=False)
    elif issue == "notice_link":
        db.upsert_row(conn, AgencySolicitation(
            staged, "Different", portal_url=_VISTA_NOTICE, source="tchc_board",
        ), overwrite=False)
    else:
        conn.execute("""
            CREATE TEMP TRIGGER stop_vista BEFORE INSERT ON agency_award WHEN new.native_ref='RFQ 23075'
            BEGIN SELECT RAISE(ABORT,'interrupted'); END
        """)
    tables = ("background_pdf", "agency_solicitation", "agency_award", "agency_bid")
    before = [_rows(conn, f"SELECT * FROM {table} ORDER BY id") for table in tables]
    with pytest.raises((FileNotFoundError, ValueError, sqlite3.IntegrityError)):
        review.import_votes(conn, tmp_path)
    assert [_rows(conn, f"SELECT * FROM {table} ORDER BY id") for table in tables] == before

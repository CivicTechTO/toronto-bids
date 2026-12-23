"""Replay reviewed issuer files independently of the signed-in portal capture."""

import hashlib
import json
from pathlib import Path
import shutil

import pytest

from toronto_bids import cli, config
from toronto_bids.buyers import seed_buyers
from toronto_bids.export.document import build_export_document
from toronto_bids.models import PortalListing
from toronto_bids.store import db

requires_pdfinfo = pytest.mark.skipif(shutil.which("pdfinfo") is None, reason="Poppler pdfinfo is required")


@pytest.fixture
def archive(tmp_path, monkeypatch):
    from toronto_bids.sources import bonfire_publishers

    database = tmp_path / "bids.sqlite"
    monkeypatch.setattr(config, "DB_PATH", database)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    tiny = (Path(__file__).parent / "fixtures/tiny.pdf").read_bytes()
    paths = []
    with db.connect(database) as conn:
        db.init_db(conn)
        buyers = seed_buyers(conn)
        for index, entry in enumerate(bonfire_publishers.FILES):
            db.upsert_row(conn, PortalListing(buyers[entry["buyer"]], entry["opportunity"],
                                             native_ref=entry["reference"], source="bonfire",
                                             title=entry.get("title"), closing_date=entry.get("closing_date"),
                                             buyer_label=entry.get("buyer_label")), overwrite=False)
            content = tiny + b"\n" * index
            digest = hashlib.sha256(content).hexdigest()
            monkeypatch.setitem(entry, "sha256", digest)
            file = tmp_path / "agencies/bonfire/publisher" / digest / entry["source_url"].rsplit("/", 1)[1]
            file.parent.mkdir(parents=True)
            file.write_bytes(content)
            paths.append(file)
    return paths


def _profiles():
    with db.connect(config.DB_PATH) as conn:
        return {b["slug"]: b for b in build_export_document(conn)["buyers"] if b["bonfire_documents"]}


@requires_pdfinfo
def test_replay_retains_both_government_relations_versions_without_inventing_awards(archive, capsys):
    args = ["import-reviewed", "bonfire-files"]
    assert cli.main(args) == 0
    from toronto_bids.sources.bonfire_publishers import FILES

    assert json.loads(capsys.readouterr().out) == {"bonfire_document": len(FILES)}
    profiles = _profiles()
    # Verify each attachment under its own buyer and opportunity. A total
    # alone can hide a missing file paired with a misassigned one.
    assert sorted(
        (buyer, doc["portal_url"], doc["source_url"], doc["kind"], doc["sha256"])
        for buyer, profile in profiles.items() for doc in profile["bonfire_documents"]
    ) == sorted(
        (entry["buyer"], entry["opportunity"], entry["source_url"], entry["kind"], entry["sha256"])
        for entry in FILES
    )
    quay, = profiles["waterfront-toronto"]["bonfire_documents"]
    assert quay["kind"] == "solicitation" and quay["portal_url"].endswith("/39388")
    assert "%2B%20Addenda%201-8" in quay["filename"]
    items = profiles["the-atmospheric-fund"]["bonfire_documents"]
    versions = [d for d in items if d["portal_url"] == "https://taf.bonfirehub.ca/opportunities/94259"]
    assert len(versions) == 2 and len({d["sha256"] for d in versions}) == 2
    assert len({d["portal_url"] for d in items}) == 13
    assert sum(d["kind"] == "addendum" for d in items) == 5
    assert all(not b["awards"] and not b["bids"] for b in profiles.values())
    assert not list(config.DATA_DIR.glob("agencies/bonfire/*/details/*.json"))
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out) == {"bonfire_document": 0}
    assert _profiles() == profiles


@requires_pdfinfo
def test_a_damaged_registration_cannot_pass_replay_and_an_earlier_insert_rolls_back(archive, capsys):
    args = ["import-reviewed", "bonfire-files"]
    assert cli.main(args) == 0
    with db.connect(config.DB_PATH) as conn:
        conn.execute("DELETE FROM bonfire_document WHERE id=1")
        conn.execute("UPDATE bonfire_document SET archive_path='other.bin' WHERE id=23")
    before = _profiles()
    capsys.readouterr()
    assert cli.main(args) == 1
    assert "Conflicting" in capsys.readouterr().err
    assert _profiles() == before


@pytest.fixture
def board_archive(tmp_path, monkeypatch):
    from toronto_bids.linking.agency_portal import reviewed_links
    from toronto_bids.sources import tchc_awards
    from toronto_bids.sources.bonfire_publishers import SUPPORTING

    database = tmp_path / "bids.sqlite"
    monkeypatch.setattr(config, "DB_PATH", database)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    tiny = (Path(__file__).parent / "fixtures/tiny.pdf").read_bytes()
    files = {}

    def hold(folder, report):
        code = report["sha256"]
        if code not in files:
            content = tiny + b"\n" + code.encode() + b"\n"
            digest = hashlib.sha256(content).hexdigest()
            path = tmp_path / "agencies" / folder / (digest + ".pdf")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            files[code] = (digest, path)
        monkeypatch.setitem(report, "sha256", files[code][0])

    with db.connect(database) as conn:
        db.init_db(conn)
        buyers = seed_buyers(conn)
        for folder, slug in (("ep", "exhibition-place"), ("tpl", "toronto-public-library"),
                             ("tchc", "toronto-community-housing")):
            for link in reviewed_links(folder + "_board"):
                db.upsert_row(conn, PortalListing(
                    buyers[slug], link["portal_url"], link["portal_ref"], link["portal_title"],
                    closing_date=link["portal_closing_date"], buyer_label=link["portal_buyer_label"], source="bonfire",
                ), overwrite=False)
                hold(folder, link)
                if "original_report" in link:
                    hold(folder, link["original_report"])
        for report in tchc_awards.REPORTS.values():
            hold("tchc_awards", report)
        for item in tchc_awards.AWARDS:
            db.upsert_row(conn, PortalListing(
                buyers["toronto-community-housing"], "https://torontohousing.bonfirehub.ca/opportunities/" + item["notice"],
                item["portal_ref"], item["portal_title"], closing_date=item["closing_date"],
                buyer_label="Toronto Community Housing", source="bonfire", status="Closed",
            ), overwrite=False)
        staged = set()
        for item in SUPPORTING["notices"]:
            folder = item["folder"]
            slug = {"tpl": "toronto-public-library", "tchc": "toronto-community-housing"}[folder]
            db.upsert_row(conn, PortalListing(
                buyers[slug], item["opportunity"], item["reference"], item["title"],
                closing_date=item["closing_date"], buyer_label=item.get("buyer_label"), source="bonfire",
            ), overwrite=False)
            for key in item.get("reports", ()):
                if key not in staged:
                    hold(folder, SUPPORTING["reports"][key])
                    staged.add(key)
    return [path for _, path in files.values()]


@requires_pdfinfo
def test_board_reports_are_publisher_files_and_one_schedule_can_support_many_notices(board_archive, capsys):
    args = ["import-reviewed", "bonfire-reports"]
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out) == {"bonfire_document": 499}
    profiles = _profiles()
    files = [f for buyer in profiles.values() for f in buyer["bonfire_documents"]]
    assert len({f["portal_url"] for f in files}) == 490
    assert len({f["sha256"] for f in files}) == len(board_archive)
    for f in files:
        assert f["filename"] == f["source_url"].rsplit("/", 1)[1]
        assert f["kind"] == "supporting"
    annual = [f for f in files if f["filename"] == "pdf_-_2019_public_rfxs_report_final.pdf"]
    assert len(annual) > 1
    assert len({f["archive_path"] for f in annual}) == 1
    assert {f["portal_url"].rsplit("/", 1)[1] for f in annual} >= {"23187", "27017"}
    by_notice = {}
    for file in files:
        number = file["portal_url"].rsplit("/", 1)[1]
        by_notice.setdefault(number, set()).add(file["sha256"])
    # The three later histories explicitly mention both cancelled calls.
    assert len(by_notice["43028"]) == 5
    assert len(by_notice["53695"]) == 3
    assert by_notice["53695"] < by_notice["43028"]
    # Both reports describe separate prequalification and tender rounds.
    assert by_notice["65196"] == by_notice["74614"]
    assert by_notice["67798"] == by_notice["86797"]
    assert len(by_notice["38652"]) == len(by_notice["36466"]) == 1
    assert all(not b["awards"] and not b["bids"] for b in profiles.values())
    assert not list(config.DATA_DIR.glob("agencies/bonfire/*/details/*.json"))
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out) == {"bonfire_document": 0}
    assert _profiles() == profiles


def test_board_report_replacement_invalidates_review_before_registering_any_files(board_archive, capsys):
    from toronto_bids.models import BackgroundPdf
    from toronto_bids.sources import tchc_awards

    with db.connect(config.DB_PATH) as conn:
        db.upsert_row(conn, BackgroundPdf(
            tchc_awards.url("2022"), kind="tchc_awards", sha256="f" * 64,
        ), overwrite=False)
    assert cli.main(["import-reviewed", "bonfire-reports"]) == 1
    assert "Conflicting" in capsys.readouterr().err
    assert _profiles() == {}
    assert not list(config.DATA_DIR.glob("agencies/bonfire/documents/*"))


@pytest.mark.parametrize("column", ["buyer_label", "native_ref", "closing_date", "title"])
def test_board_report_needs_the_reviewed_listing_including_its_department(board_archive, capsys, column):
    with db.connect(config.DB_PATH) as conn:
        conn.execute(f"UPDATE portal_listing SET {column}='changed' WHERE portal_url LIKE '%/23187'")
    assert cli.main(["import-reviewed", "bonfire-reports"]) == 1
    assert "conflicting Bonfire listing" in capsys.readouterr().err
    assert _profiles() == {}
    assert not list(config.DATA_DIR.glob("agencies/bonfire/documents/*"))


def test_joint_housing_report_cannot_migrate_to_a_different_department(archive, capsys):
    with db.connect(config.DB_PATH) as conn:
        conn.execute("UPDATE portal_listing SET buyer_label='Toronto Community Housing' WHERE portal_url LIKE '%/66307'")
    assert cli.main(["import-reviewed", "bonfire-files"]) == 1
    assert "conflicting Bonfire listing" in capsys.readouterr().err
    assert _profiles() == {}


def test_publisher_report_needs_the_same_digest_as_the_archived_board_copy(archive, capsys):
    from toronto_bids.models import BackgroundPdf

    url = "https://www.toronto.ca/legdocs/mmis/2023/ep/bgrd/backgroundfile-235063.pdf"
    with db.connect(config.DB_PATH) as conn:
        db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256="d" * 64), overwrite=False)
    assert cli.main(["import-reviewed", "bonfire-files"]) == 1
    assert "Conflicting" in capsys.readouterr().err
    assert _profiles() == {}


@pytest.mark.parametrize("change", ["report_alias", "competing_title", "two_sources", "wrong_department", "foreign_file"])
def test_conflicting_bonfire_support_prevents_new_archive_rows(board_archive, capsys, monkeypatch, change):
    from toronto_bids.sources.bonfire_publishers import SUPPORTING

    if change in ("report_alias", "competing_title"):
        number = "31709" if change == "report_alias" else "28523"
        ref = "TPL RFP 005-2020" if change == "report_alias" else "Another number"
        with db.connect(config.DB_PATH) as conn:
            conn.execute("""INSERT INTO portal_listing(buyer_id, portal_url, native_ref, title, closing_date, source)
                            SELECT buyer_id, portal_url || '-copy', ?, title, closing_date, source
                            FROM portal_listing WHERE portal_url LIKE ?""", (ref, "%/" + number))
    else:
        entry, = (e for e in SUPPORTING["notices"] if e["opportunity"].endswith("/65196"))
        if change == "foreign_file":
            monkeypatch.setitem(entry, "reports", ["tchc_2022_87"])
        else:
            monkeypatch.setitem(entry, "year", "2020")
            if change == "wrong_department":
                monkeypatch.delitem(entry, "reports")
    assert cli.main(["import-reviewed", "bonfire-reports"]) == 1
    assert "Bonfire" in capsys.readouterr().err
    assert _profiles() == {}
    assert not list(config.DATA_DIR.glob("agencies/bonfire/documents/*"))


@pytest.fixture
def decisions(board_archive, monkeypatch):
    from toronto_bids.linking.agency_portal import reviewed_links
    from toronto_bids.sources import bonfire_publishers

    votes = []
    for link in reviewed_links("tpl_board"):
        if link["portal_url"].endswith(("/108778", "/108925")):
            votes.append({"opportunity": link["portal_url"], "report_sha256": link["sha256"]})
    assert len(votes) == 2
    data = (Path(__file__).parent / "fixtures/tiny.pdf").read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    target = config.DATA_DIR / "agencies/tpl" / (digest + ".pdf")
    target.write_bytes(data)
    record = {"collection": "tpl_minutes", "sha256": digest, "notices": votes,
              "url": "https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2026/11/04-november-02-minutes.pdf"}
    monkeypatch.setattr(bonfire_publishers, "DECISIONS", [record])
    return record


@requires_pdfinfo
def test_decision_pdf_can_support_two_notices_without_issuing_any_portal_award(decisions, capsys):
    args = ["import-reviewed", "bonfire-decisions"]
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out) == {"bonfire_document": 2}
    files = _profiles()["toronto-public-library"]["bonfire_documents"]
    assert {f["portal_url"].rsplit("/", 1)[-1] for f in files} == {"108778", "108925"}
    assert {f["source_url"] for f in files} == {decisions["url"]}
    assert {f["kind"] for f in files} == {"supporting"}
    assert len({f["archive_path"] for f in files}) == 1
    with db.connect(config.DB_PATH) as conn:
        assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM portal_listing WHERE result_notice IS NOT NULL").fetchone()[0] == 0
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out) == {"bonfire_document": 0}


@pytest.mark.parametrize("conflict", [
    "repost", "different_title", "wrong_report", "damaged_report", "damaged_minutes",
    "wrong_buyer", "publisher", "duplicate", "own_report", "stored_replacement",
])
@requires_pdfinfo
def test_decision_conflict_leaves_no_earlier_files_or_new_awards(decisions, monkeypatch, capsys, conflict):
    from toronto_bids.models import BackgroundPdf
    from toronto_bids.sources import bonfire_publishers

    vote = decisions["notices"][-1]
    with db.connect(config.DB_PATH) as conn:
        if conflict == "repost":
            conn.execute("""INSERT INTO portal_listing(buyer_id, portal_url, native_ref, title, closing_date, source)
                            SELECT buyer_id, portal_url || '-copy', native_ref, title, closing_date, source
                            FROM portal_listing WHERE portal_url=?""", (vote["opportunity"],))
        if conflict == "different_title":
            conn.execute("UPDATE portal_listing SET title='different' WHERE portal_url=?", (vote["opportunity"],))
        if conflict == "stored_replacement":
            db.upsert_row(conn, BackgroundPdf(decisions["url"], kind="tpl_minutes", sha256="d" * 64), overwrite=False)
    if conflict in ("damaged_report", "damaged_minutes"):
        digest = vote["report_sha256"] if conflict == "damaged_report" else decisions["sha256"]
        (config.DATA_DIR / "agencies/tpl" / (digest + ".pdf")).write_bytes(b"bad")
    if conflict == "wrong_report":
        vote["report_sha256"] = decisions["notices"][0]["report_sha256"]
    if conflict == "wrong_buyer":
        decisions["collection"] = "ep"
    if conflict == "publisher":
        decisions["url"] = "https://example.com/other.pdf"
    if conflict == "duplicate":
        monkeypatch.setattr(bonfire_publishers, "DECISIONS", [decisions, decisions])
    if conflict == "own_report":
        decisions["sha256"] = vote["report_sha256"]
    assert cli.main(["import-reviewed", "bonfire-decisions"]) == 1
    assert capsys.readouterr().err
    assert _profiles() == {}
    assert not list(config.DATA_DIR.glob("agencies/bonfire/documents/*"))


def test_decision_register_preserves_reviewed_report_and_motion_pairs():
    from collections import Counter, defaultdict

    from toronto_bids.linking.agency_portal import reviewed_links
    from toronto_bids.sources import bonfire_publishers, tchc_decisions, tpl_review

    staff = set()
    for board in ("tpl_board", "ep_board", "tchc_board"):
        for link in reviewed_links(board):
            staff.add((link["portal_url"], link["sha256"]))
            if "original_report" in link:
                staff.add((link["portal_url"], link["original_report"]["sha256"]))

    # Check the actual pairing wherever the earlier decision reviews cover it.
    minutes = defaultdict(set)
    for report in tpl_review._REPORTS.values():
        for claim in report.get("claims", []):
            if "minutes" in claim:
                minutes[report["sha256"]].add(tpl_review._CDN + claim["minutes"])
    housing = tchc_decisions.EVIDENCE
    for decision in housing["decision"]:
        date = str(decision.get("date"))
        if date in housing["minutes"]:
            for _, digest, *_ in decision["reports"]:
                minutes[digest].add(tchc_decisions.BASE + housing["minutes"][date][0])

    reports = defaultdict(set)
    for doc in bonfire_publishers.DECISIONS:
        for notice in doc["notices"]:
            portal = notice["opportunity"]
            assert (portal, notice["report_sha256"]) in staff
            assert notice["citation"].strip()
            reports[portal].add(notice["report_sha256"])
            if doc["collection"] in ("tchc", "tpl"):
                reports[portal].add(doc["sha256"])

    covered = Counter()
    pleasant_view = {}
    for doc in bonfire_publishers.DECISIONS:
        if doc["collection"] not in ("tpl_minutes", "tchc_votes"):
            continue
        for notice in doc["notices"]:
            portal = notice["opportunity"]
            matches = {url for digest in reports[portal] for url in minutes[digest]}
            if matches:
                assert doc["url"] in matches
                covered[doc["collection"]] += 1
            if portal.endswith(("/92209", "/96820")):
                pleasant_view[portal.rsplit("/", 1)[1]] = notice["citation"]
    assert covered == {"tpl_minutes": 53, "tchc_votes": 26}
    assert "Deferral only" in pleasant_view["92209"]
    assert "25-216" in pleasant_view["96820"] and "Award" in pleasant_view["96820"]


def test_decision_register_matches_the_original_library_sources():
    from toronto_bids.sources import bonfire_publishers, tpl_archives, tpl_history

    minutes = {url: sha for documents in (tpl_archives.documents, tpl_history.documents,
                                           tpl_archives.tender_documents)
               for url, sha, kind in documents() if kind == "tpl_minutes"}
    pairs = set()
    for doc in bonfire_publishers.DECISIONS:
        if doc["collection"] not in ("tpl_minutes", "tpl"):
            continue
        if doc["collection"] == "tpl_minutes":
            assert minutes[doc["url"]] == doc["sha256"]
        for notice in doc["notices"]:
            pair = notice["opportunity"], doc["url"]
            assert pair not in pairs
            pairs.add(pair)
    assert len(pairs) == 69
    assert len({url for _, url in pairs}) == 50
    assert len({portal for portal, _ in pairs}) == 46


def test_decision_register_separates_exhibition_place_letters_from_their_appendices():
    from toronto_bids.sources.bonfire_publishers import DECISIONS

    pairs = [(n["opportunity"].rsplit("/", 1)[1], doc["url"].rsplit("-", 1)[1])
             for doc in DECISIONS if doc["collection"] == "ep" for n in doc["notices"]]
    assert len(pairs) == 9
    assert {filename for code, filename in pairs if code == "96015"} == {"258727.pdf", "258321.pdf"}
    assert {filename for code, filename in pairs if code == "96351"} == {"258731.pdf", "258324.pdf"}


def test_decision_register_pairs_housing_minutes_with_the_correct_report_and_notice():
    from toronto_bids.sources.bonfire_publishers import DECISIONS

    votes, reports = set(), set()
    for doc in DECISIONS:
        if doc["collection"] not in ("tchc_votes", "tchc"):
            continue
        group = votes if doc["collection"] == "tchc_votes" else reports
        for n in doc["notices"]:
            group.add((n["opportunity"].rsplit("/", 1)[1], doc["sha256"]))
    assert len(votes) == 47 and len({digest for _, digest in votes}) == 27
    assert len(reports) == len({digest for _, digest in reports}) == 23
    assert len({portal for portal, _ in votes}) == 46
    assert {portal for portal, _ in reports} <= {portal for portal, _ in votes}
    assert len([digest for portal, digest in votes if portal == "29588"]) == 2
    assert all(portal != "24995" for portal, _ in votes | reports)


@requires_pdfinfo
def test_decision_housing_keeps_a_second_staff_report_and_the_minutes(board_archive, monkeypatch, capsys):
    from toronto_bids.linking.agency_portal import reviewed_links
    from toronto_bids.sources import bonfire_publishers

    link, = (r for r in reviewed_links("tchc_board") if r["portal_url"].endswith("/38833"))
    entries = []
    for folder in ("tchc_votes", "tchc"):
        data = (Path(__file__).parent / "fixtures/tiny.pdf").read_bytes() + b"\n" + folder.encode()
        digest = hashlib.sha256(data).hexdigest()
        target = config.DATA_DIR / "agencies" / folder / (digest + ".pdf")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        entries.append(dict(collection=folder, url=f"https://torontohousing.ca/{folder}.pdf", sha256=digest,
                            notices=[dict(opportunity=link["portal_url"], report_sha256=link["sha256"])]))
    monkeypatch.setattr(bonfire_publishers, "DECISIONS", entries)
    assert cli.main(["import-reviewed", "bonfire-decisions"]) == 0
    assert json.loads(capsys.readouterr().out) == {"bonfire_document": 2}
    files = _profiles()["toronto-community-housing"]["bonfire_documents"]
    assert {f["source_url"] for f in files} == {e["url"] for e in entries}
    assert all(f["kind"] == "supporting" and f["portal_url"] == link["portal_url"] for f in files)


@pytest.mark.parametrize("role, status, accepted", [
    ("agency_board", None, True), ("tpl_minutes", None, True),
    ("agency_board", 404, False), ("tchc_votes", None, False),
])
@requires_pdfinfo
def test_library_decision_respects_the_original_archive_role(decisions, capsys, role, status, accepted):
    from toronto_bids.models import BackgroundPdf

    with db.connect(config.DB_PATH) as conn:
        db.upsert_row(conn, BackgroundPdf(decisions["url"], kind=role, sha256=decisions["sha256"]),
                      overwrite=False)
        conn.execute("UPDATE background_pdf SET http_status=? WHERE url=?", (status, decisions["url"]))
    assert cli.main(["import-reviewed", "bonfire-decisions"]) == (0 if accepted else 1)
    if accepted:
        assert json.loads(capsys.readouterr().out) == {"bonfire_document": 2}
    else:
        assert "Conflicting publisher report" in capsys.readouterr().err
        assert _profiles() == {}
    with db.connect(config.DB_PATH) as conn:
        receipt = conn.execute("SELECT kind, sha256, http_status FROM background_pdf WHERE url=?",
                               (decisions["url"],)).fetchone()
        assert tuple(receipt) == (role, decisions["sha256"], status)


@requires_pdfinfo
def test_library_calls_bind_to_the_application_link_and_preserve_both_deadlines(archive):
    assert cli.main(["import-reviewed", "bonfire-files"]) == 0
    library = _profiles()["toronto-public-library"]
    documents = library["bonfire_documents"]
    assert len(documents) == 8
    calls = [r for r in documents if r["kind"] == "solicitation"]
    assert len(calls) == len({r["sha256"] for r in calls}) == 6
    assert all(r["source_url"].startswith("https://cdn-web-main.bibliocms.com/") for r in calls)
    assert {(r["portal_url"].rsplit("/", 1)[1], r["filename"]) for r in calls} == {
        ("104243", "ArtIR-2026-Expression-of-Interest.pdf"),
        ("105435", "Innovator-in-Residence-Applied-AI-Development-Expression-of-Interest.pdf"),
        ("105438", "Innovator-in-Residence-AI-Literacy-and-Public-Life-Expression-of-Interest.pdf"),
        ("106169", "Innovator-in-Residence-Civic-Innovation-Expression-of-Interest.pdf"),
        ("106169", "Innovator-in-Residence-Civic-Innovation-Expression-of-Interest-Extended.pdf"),
        ("113137", "TPL-2027-Spring-NYCL-WIR-Short-Stories-Expression-of-Interest.pdf"),
    }
    posting, = [r for r in documents if r["portal_url"].endswith("/7153")]
    assert posting["kind"] == "supporting" and posting["source_url"].startswith("https://www.dri.ca/docs/")
    with db.connect(config.DB_PATH) as conn:
        assert conn.execute(
            "SELECT closing_date FROM portal_listing WHERE portal_url LIKE '%/106169'"
        ).fetchone()[0] == "2026-06-08T04:00:00+00:00"
    assert not library["bids"] and not library["awards"]


def test_civic_innovation_register_preserves_two_distinct_source_files():
    from toronto_bids.sources.bonfire_publishers import FILES

    versions = [record for record in FILES if record["opportunity"].endswith("/106169")]
    assert len(versions) == 2
    assert {record["closing_date"] for record in versions} == {"2026-06-08T04:00:00+00:00"}
    assert len({record["sha256"] for record in versions}) == 2
    assert {record["reference"] for record in versions} == {"IIR-ACD-2026"}

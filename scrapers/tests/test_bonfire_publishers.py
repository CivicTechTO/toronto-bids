"""Replay reviewed issuer files independently of the signed-in portal capture."""

import hashlib
import json
from pathlib import Path
import re
import shutil

import pytest

from toronto_bids import cli, config
from toronto_bids.buyers import seed_buyers
from toronto_bids.export.document import build_export_document
from toronto_bids.models import PortalListing
from toronto_bids.store import db

requires_pdfinfo = pytest.mark.skipif(shutil.which("pdfinfo") is None, reason="Poppler pdfinfo is required")


@pytest.fixture
def archive(tmp_path, monkeypatch, request):
    from toronto_bids.sources import bonfire_publishers

    if getattr(request, "param", None) == "original_waterfront_package":
        # Exercise the original solicitation alongside the government relations versions.
        monkeypatch.setattr(bonfire_publishers, "FILES", [
            entry for entry in bonfire_publishers.FILES
            if (entry["buyer"], entry["kind"]) != ("waterfront-toronto", "supporting")
        ])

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


@requires_pdfinfo
def test_waterfront_supporting_pdfs_follow_their_reviewed_notices(archive, capsys):
    args = ["import-reviewed", "bonfire-files"]
    assert cli.main(args) == 0
    capsys.readouterr()
    profile = _profiles()["waterfront-toronto"]
    documents = profile["bonfire_documents"]
    quay, = [doc for doc in documents if doc["kind"] == "solicitation"]
    assert quay["portal_url"].endswith("/39388") and "%2B%20Addenda%201-8" in quay["filename"]
    supporting = [doc for doc in documents if doc["kind"] == "supporting"]
    assert sorted(doc["portal_url"].rsplit("/", 1)[1] for doc in supporting) == [
        "32855", "39388", "40806", "45272", "51298", "51298", "64609", "64978", "66605",
    ]
    assert len({doc["sha256"] for doc in supporting}) == 9
    assert all(doc["source_url"].startswith("https://www.waterfrontoronto.ca/sites/default/files/")
               and doc["source_url"].endswith("/" + doc["filename"]) for doc in supporting)
    assert not profile["bids"] and not profile["awards"]
    assert not list(config.DATA_DIR.glob("agencies/bonfire/*/details/*.json"))
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out) == {"bonfire_document": 0}
    assert _profiles()["waterfront-toronto"] == profile


def _profiles():
    with db.connect(config.DB_PATH) as conn:
        return {b["slug"]: b for b in build_export_document(conn)["buyers"] if b["bonfire_documents"]}


@requires_pdfinfo
@pytest.mark.parametrize("archive", ["original_waterfront_package"], indirect=True)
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
    housing = profiles["toronto-community-housing"]["bonfire_documents"]
    assert len(housing) == 27
    strategy = [d for d in housing if d["portal_url"].endswith("/99740")]
    assert len(strategy) == len({d["sha256"] for d in strategy}) == 5
    assert all(d["kind"] == "supporting" and "torontoseniorshousing.ca/" in d["source_url"] for d in strategy)
    assert {d["portal_url"].rsplit("/", 1)[-1] for d in housing
            if d["source_url"].endswith("TSHC-Board-Public-Material-Package-July-8-2026.pdf")} == {
        "66307", "69181", "99740",
    }
    assert all(not b["awards"] and not b["bids"] for b in profiles.values())
    assert not list(config.DATA_DIR.glob("agencies/bonfire/*/details/*.json"))
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out) == {"bonfire_document": 0}
    assert _profiles() == profiles


@requires_pdfinfo
def test_social_contracting_files_document_the_work_without_marking_a_portal_visit(archive, capsys):
    args = ["import-reviewed", "bonfire-files"]
    assert cli.main(args) == 0
    capsys.readouterr()
    profile = _profiles()["the-atmospheric-fund"]
    url = "https://taf.bonfirehub.ca/opportunities/97473"
    items = [d for d in profile["bonfire_documents"] if d["portal_url"] == url]
    assert len(items) == 6
    request, = [d for d in items if d["kind"] == "solicitation"]
    assert request["filename"] == "RFP-Social-Contracting-Guide-for-Construction-and-Retrofits.pdf"
    assert {d["filename"] for d in items if d["kind"] == "supporting"} == {
        "SocialContractingGuide_ConstructionRetrofits-WorkBook-Final.pdf",
        "SocialContractingGuide-Phase1-Survey.pdf",
        "SocialContractingGuide-Phase1-Directory.pdf",
        "SocialContractingGuide-Phase2-Checklist.pdf",
        "SocialContractingGuide-Phase3-Survey.pdf",
    }
    assert all(d["source_url"].startswith("https://taf.ca/custom/uploads/") for d in items)
    assert not profile["awards"] and not profile["bids"]
    assert not list(config.DATA_DIR.glob("agencies/bonfire/*/details/*.json"))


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
    assert json.loads(capsys.readouterr().out) == {"bonfire_document": 589}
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
    # These notices have a Board report plus one or three annual schedules.
    assert len(by_notice["23725"]) == 2
    assert len(by_notice["27841"]) == 4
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


def test_annual_references_reuse_the_exact_housing_listing_and_keep_repeated_years():
    from collections import Counter, defaultdict
    from toronto_bids.linking.agency_portal import reviewed_links
    from toronto_bids.sources.bonfire_publishers import SUPPORTING

    links = {n["portal_url"]: n for n in reviewed_links("tchc_board")}
    schedules = [n for n in SUPPORTING["notices"] if "year" in n and n["opportunity"] in links]
    assert Counter(n["year"] for n in schedules) == {"2019": 2, "2020": 13, "2021": 40, "2022": 35}
    pages = defaultdict(dict)
    for entry in schedules:
        link = links[entry["opportunity"]]
        assert entry["reference"] == link["portal_ref"]
        assert entry["title"] == link["portal_title"]
        assert entry["buyer_label"] == link["portal_buyer_label"] == "Toronto Community Housing"
        assert entry["closing_date"] == link["portal_closing_date"]
        number = entry["opportunity"].rsplit("/", 1)[1]
        assert entry["page"] > 0 and entry["year"] not in pages[number]
        pages[number][entry["year"]] = entry["page"]
    assert len(pages) == 85
    # Page 4 has a different procurement under VAC 19207. The elevator RFQ is on page 7.
    assert pages["23725"] == {"2019": 7}
    # Page 1 uses 20142 for a renovation. The training RFP is on page 4.
    assert pages["32795"] == {"2020": 4}
    # 2022 covers OUW. The Bonfire solicitation covers OUX and OUY.
    assert pages["46521"] == {"2021": 3}
    excluded = {
        ("37654", "2020"), ("46229", "2021"), ("46229", "2022"),
        ("47760", "2022"), ("51034", "2022"), ("46521", "2022"),
    }
    assert all(year not in pages.get(number, {}) for number, year in excluded)
    assert pages["27841"] == {"2020": 3, "2021": 1, "2022": 3}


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


def _housing_minutes(known):
    # The publisher links some minutes from the next meeting's agenda.
    other = {
        "2021-05-18": (
            "2023-11/item_2c_-_public_bifac_minutes_-_may_18_2021_final_a.pdf",
            "5af4c82faa23f6a9bddbf520f41935d9344a30dd732fe5489e0549b715f51da8",
        ),
        "2021-06-15": (
            "2023-11/item_2c_-_public_boad_of_directors_minutes_june_15_2021_final_a.pdf",
            "df737f36744591a1cefc5a076702f8506e97467f9bedc4ce6498eddba0d42c7b",
        ),
        "2021-06-23": (
            "2023-11/item_2c_-_public_bifac_minutes_-_june_23_2021_final_a.pdf",
            "1a7619d48a0ca54dd3dc3c4f6d7395f3b0cee09bc4627d74ebae58ca0c832b7a",
        ),
        "2022-07-27": (
            "2023-11/item_4_-_public_bifac_minutes_-_july_27_2022_final_a.pdf",
            "68d0530fd31c5d58e8092c71226e25916434b4dc57b4d0f5d074449d7fb24acc",
        ),
        "2023-01-27": (
            "2023-10/item_4_-_public_bifac_minutes_-_january_27_2023_final_a.pdf",
            "bd795f4dbe6b1df9221279680a2bf65c5eb718d86a6d35aada0f66e187d62592",
        ),
        "2024-02-09": (
            "2024-03/item_4_-_public_bifac_minutes_-_february_9_2024_2.pdf",
            "8da0b1d8ce7d0b914168f1e899795acbe6dc7485adc049a158ef750f8e1ea830",
        ),
        "2024-07-17": (
            "2024-09/item_4_-_public_bifac_minutes_-_july_17_2024_2024-07-17.pdf",
            "2c24ce0404f66a9c4e5da0a77c4a96f3d636e065cd0269c3eb210c13fd9a12bc",
        ),
        "2024-07-30": (
            "2024-10/item_4_-_public_board_of_directors_meeting_minutes_of_july_30_2024_r.pdf",
            "9d2d08d565057de5c5ce842b12bf72f49c671c7af9c94ca3b7e3e6d0074c600b",
        ),
        "2025-02-13": (
            "2025-04/item_4_-_public_board_minutes_-_february_13_2025_v2.pdf",
            "c7abc731cf63a5aaa2f43bd2f12da75f5359179f8e7608907a00e720399ae025",
        ),
        "2025-03-17": (
            "2025-05/item_4_-_bifac_public_meeting_minutes_of_march_17_2025.pdf",
            "434ecc589b6dc0244fd228306812a8bbb1472c5dc9d7e275a3496e3492752182",
        ),
        "2025-11-20": (
            "2026-01/item_4_-_public_bifac_meeting_minutes_-_november_20_2025.pdf",
            "187fd8857be0bcb41025735cf6e1e23904acba1352652d0cf9ef8e3061879178",
        ),
    }
    return {**other, **known}


def _separate_meetings(housing_minutes, documents):
    # Each entry names a different proceeding from the ones already attached to
    # that notice's staff reports. Keep deferrals and committee votes distinct.
    actions = {
        ("2021-03-26", "36632"): {"BIFAC:2021-27", "TCHC:2021-15"},
        ("2021-05-18", "37654"): {"BIFAC:2021-49"},
        ("2021-06-15", "37654"): {"TCHC:2021-31"},
        ("2021-06-23", "38404"): {"BIFAC:2021-57"},
        ("2021-06-23", "38776"): {"BIFAC:2021-59"},
        ("2021-06-23", "38832"): {"BIFAC:2021-60"},
        ("2021-06-23", "38833"): {"BIFAC:2021-61"},
        ("2021-11-03", "41636"): {"BIFAC:2021-112", "TCHC:2021-70"},
        ("2021-11-03", "41637"): {"BIFAC:2021-109", "BIFAC:2021-110", "TCHC:2021-67", "TCHC:2021-68"},
        ("2022-01-27", "43109"): {"BIFAC:2022-19", "TCHC:2022-04"},
        ("2022-01-27", "45856"): {"BIFAC:2022-18", "TCHC:2022-03"},
        ("2022-03-08", "23725"): {"BIFAC:2022-36", "BIFAC:2022-37"},
        ("2022-03-08", "24910"): {"BIFAC:2022-35", "TCHC:2022-25"},
        ("2022-04-08", "24910"): {"BIFAC:2022-35", "TCHC:2022-25"},
        ("2022-06-17", "48209"): {"BIFAC:2022-74", "TCHC:2022-33"},
        ("2022-06-17", "48544"): {"BIFAC:2022-70", "TCHC:2022-32"},
        ("2022-07-27", "27841"): {"BIFAC:2022-113"},
        ("2022-07-27", "49878"): {"BIFAC:2022-99"},
        ("2022-07-27", "51091"): {"BIFAC:2022-101"},
        ("2022-09-29", "50626"): {"TCHC:2022-57"},
        ("2022-12-08", "49870"): {"TCHC:2022-71R"},
        ("2022-12-08", "52333"): {"TCHC:2022-73"},
        ("2023-01-27", "52333"): {"BIFAC:2023-16"},
        ("2023-06-23", "62474"): {"BIFAC:2023-51", "TCHC:2023-31"},
        ("2023-07-17", "62480"): {"BIFAC:2023-77", "TCHC:2023-47"},
        ("2023-07-17", "62875"): {"BIFAC:2023-76", "TCHC:2023-46"},
        ("2023-09-08", "65534"): {"BIFAC:2023-91R", "TCHC:2023-55"},
        ("2024-02-09", "71693"): {"BIFAC:2024-13", "TCHC:2024-10"},
        ("2024-07-17", "76955"): {"BIFAC:2024-62"},
        ("2024-07-30", "76955"): {"TCHC:2024-49"},
        ("2025-02-13", "83974"): {"TCHC:2025-11"},
        ("2025-03-17", "86122"): {"BIFAC:2025-16"},
        ("2025-11-20", "81055"): {"BIFAC:2025-95"},
        ("2025-11-20", "95505"): {"BIFAC:2025-94"},
        ("2026-03-24", "49870"): {"BIFAC:2026-26", "TCHC:2026-15"},
        ("2026-07-10", "104188"): {"BIFAC:2026-68", "TCHC:2026-38"},
        ("2026-07-10", "41636"): {"BIFAC:2026-66"},
        ("2026-07-10", "65534"): {"BIFAC:2026-67", "TCHC:2026-37"},
        ("2026-07-27", "65534"): {"TCHC:2026-37"},
        ("2026-09-09", "104870"): {"BIFAC:2026-84", "TCHC:2026-50"},
        ("2026-09-09", "104890"): {"BIFAC:2026-85", "TCHC:2026-51"},
    }
    meetings = {(housing_minutes[date][1], number): refs for (date, number), refs in actions.items()}
    for doc in documents:
        if doc["url"].endswith("/2025-09-29-04-june-23-minutes.pdf"):
            meetings[doc["sha256"], "92209"] = {"25-163"}
            meetings[doc["sha256"], "45981"] = {"25-164"}
        if doc["url"].endswith("/05-may-25-minutes.pdf"):
            meetings[doc["sha256"], "103174"] = {"26-108"}
    assert len(meetings) == 44
    return meetings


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
    without_pair = Counter()
    housing_minutes = _housing_minutes(housing["minutes"])
    separate = _separate_meetings(housing_minutes, bonfire_publishers.DECISIONS)
    housing_urls = {digest: tchc_decisions.BASE + path for path, digest in housing_minutes.values()}
    pleasant_view = {}
    for doc in bonfire_publishers.DECISIONS:
        if doc["collection"] not in ("tpl_minutes", "tchc_votes"):
            continue
        for notice in doc["notices"]:
            portal = notice["opportunity"]
            matches = {url for digest in reports[portal] for url in minutes[digest]}
            if doc["sha256"] in housing_urls:
                assert doc["url"] == housing_urls[doc["sha256"]]
            other_actions = separate.pop((doc["sha256"], portal.rsplit("/", 1)[1]), None)
            if other_actions:
                pattern = r"\b(?:BIFAC|TCHC):20\d\d-\d+[A-Z]*\b" if doc["collection"] == "tchc_votes" else r"\b\d\d-\d+\b"
                assert set(re.findall(pattern, notice["citation"])) == other_actions
                assert doc["url"] not in matches
            elif matches:
                assert doc["url"] in matches
                covered[doc["collection"]] += 1
            else:
                without_pair[doc["collection"]] += 1
            if portal.endswith("/76955") and "TCHC:2024-49" in notice["citation"]:
                assert "received the pest management report for information" in notice["citation"]
            if portal.endswith(("/92209", "/96820")):
                pleasant_view[portal.rsplit("/", 1)[1]] = notice["citation"]
    assert not separate
    assert without_pair == {"tpl_minutes": 3, "tchc_votes": 18}
    assert covered == {"tpl_minutes": 53, "tchc_votes": 31}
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
    assert len(pairs) == 76
    assert len({url for _, url in pairs}) == 55
    assert len({portal for portal, _ in pairs}) == 47


def _supporting_report_pairs(collection):
    from toronto_bids.linking.agency_portal import reviewed_links
    from toronto_bids.sources import bonfire_publishers

    links = reviewed_links(f"{collection}_board")
    staff = {link["portal_url"].rsplit("/", 1)[1]: link for link in links}
    pairs = {
        (notice["opportunity"], doc["url"], doc["sha256"], notice["report_sha256"])
        for doc in bonfire_publishers.DECISIONS if doc["collection"] == collection
        for notice in doc["notices"]
    }
    return staff, pairs


def test_housing_reports_and_attachments_belong_to_their_own_notice():
    from toronto_bids.sources import tchc_decisions

    staff, pairs = _supporting_report_pairs("tchc")
    # Three adjacent July 2022 items describe different calls. Each PDF
    # must stay attached to its own notice and original staff report.
    papers = {
        "37654": (
            "2023-11/item_2f_-_attachment_1_-_appliance_program_primary_and_backup_"
            "vendors_by_regions_final_05_17_21_a.pdf",
            "7e75026a29b08fcfc87cfa36d11d2888e9413d0d82e690a1be4a8ce9ddc2c2a2",
        ),
        "48209": (
            "2023-11/item_8d_-attachment_2_-_ca_kitchen_sanitary_drain_treatment_and_"
            "cleaning_program_briefing_note_re_cost_estimates_a.pdf",
            "cc77a50c78f23cc9e9a4e76b87bfd6da1c0486570611b3d30b98347d5df3af1c",
        ),
        "49878": (
            "2023-11/item_7a_-_va_multiple_vendors_demand_electrical_maintenance_services_a.pdf",
            "160d27b543c83d0392e066ed1e65b5a1a54de4245bb991ddb6e6644898c77698",
        ),
        "51091": (
            "2023-11/item_7b_-_ca_midsteel_mechanical_ptac_and_fan_coils_a.pdf",
            "fd3ad88d5649bca4b03526b9d4c2ab580a0b07703d2adf4b3e4b41556d4a7021",
        ),
        "27841": (
            "2023-11/item_7i_-_co_for_additional_consultant_fees_for_tenant_service_hubs_a.pdf",
            "e028dcea5e24067fcc9449a8e48db97cb15983e3587ef887368b7e4555f85cfd",
        ),
        "76955": (
            "2024-07/item_10b-_2024-49-rfp_integrated_pest_management_services_r.pdf",
            "776edb2c0c8e3a45b3d349ca9779ee1834faaaa79839550df90f4c87de600e72",
        ),
        "83974": (
            "2025-02/item_15b_-_2025-11_-_vendor_award_-_grounds_maintenance_and_snow_"
            "clearing_services_program.pdf",
            "67a3e392d94b3a4b66b2d66a4b9b7acffb158b1b70fff8bc89285d21e85d101e",
        ),
    }
    for number, (path, digest) in papers.items():
        link = staff[number]
        assert (link["portal_url"], tchc_decisions.BASE + path, digest, link["sha256"]) in pairs


def test_library_links_keep_both_grounds_reports_and_the_earlier_calls():
    from toronto_bids.sources import tpl_review

    staff, pairs = _supporting_report_pairs("tpl")

    def check(number, url, digest):
        link = staff[number]
        assert (link["portal_url"], url, digest, link["sha256"]) in pairs

    grounds = tpl_review._CDN + "2026/05/16-grounds-construction-award-of-contract"
    assert staff["103174"]["report_url"] == grounds + "-1.pdf"
    assert staff["103174"]["sha256"] == "e7383cb88b26c41986063fad1954eed007e655c8099195855108159b2ebe28fd"
    check("103174", grounds + ".pdf", "a5c5b42afb66f6e98d57df8a3d5e8a05f25730fccbfcec1539f0b5aa68a6094f")
    check("45981", tpl_review._CDN + "2026/04/19-pleasant-view-branch-expansion-and-renovation-project-"
          "increase-to-architect-contract.pdf", "bcb9192079fee3e502ffd50ccc9d1992569677e0fd0893d96aad55c07f166287")
    for earlier, later in [("103174", "106139"), ("92209", "96820"), ("19450", "42236")]:
        check(earlier, staff[later]["report_url"], staff[later]["sha256"])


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
    assert len(votes) == 90 and len({digest for _, digest in votes}) == 47
    assert len(reports) == 82 and len({digest for _, digest in reports}) == 77
    assert len({portal for portal, _ in votes}) == 52
    # The quarterly tables and retrospective staff reports can supply a
    # reference without an independently matched minute for that notice.
    histories = {"26718", "46521"}
    quarterly = {"73246", "75435", "76744", "77167", "79189", "81409"}
    assert {portal for portal, _ in reports} - {portal for portal, _ in votes} == histories | quarterly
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

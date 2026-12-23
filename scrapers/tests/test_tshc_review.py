"""Named TSHC procurement decisions embedded in public Board packages (#377)."""

import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.models import AgencyAward, PortalListing
from toronto_bids.sources import tshc_review as review
from toronto_bids.store import db


@pytest.fixture
def staged(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    folder = tmp_path / "agencies/tshc"
    folder.mkdir(parents=True)
    documents = {}
    for key, (url, _) in review.PACKAGES.items():
        data = b"%PDF-" + key.encode()
        digest = hashlib.sha256(data).hexdigest()
        documents[key] = (url, digest)
        (folder / (digest + ".pdf")).write_bytes(data)
    monkeypatch.setattr(review, "PACKAGES", documents)
    return buyer


def test_separate_approved_changes_from_commitments(conn, tmp_path, staged):
    assert review.import_history(conn, tmp_path) == {"agency_solicitation": 2, "agency_award": 4}
    assert review.import_history(conn, tmp_path) == {"agency_solicitation": 0, "agency_award": 0}
    assert not conn.execute("SELECT 1 FROM agency_bid").fetchone()
    assert not conn.execute("SELECT 1 FROM portal_listing").fetchone()
    assert conn.execute("SELECT count(*) FROM background_pdf WHERE kind='tshc_board'").fetchone()[0] == 6
    facts = conn.execute("""
        SELECT a.native_ref, a.supplier_name_raw, a.source, a.award_amount_numeric, a.award_date,
               s.portal_url, a.report_url
        FROM agency_award a JOIN agency_solicitation s USING(buyer_id, native_ref)
        WHERE s.buyer_id=? ORDER BY 1,3
    """, (staged,)).fetchall()
    assert [tuple(row[:5]) for row in facts] == [
        ("RFP 23063", "Medavie Blue Cross", "tshc_board", None, None),
        ("RFP 23063", "Medavie Blue Cross", "tshc_board_change_order", 1580000, "2026-07-08"),
        ("RFP 25-008", "Hearty Catering Inc.", "tshc_board", 90000, "2025-10-31"),
        ("RFP 25-008", "Hearty Catering Inc.", "tshc_board_change_order", 39591.64, "2026-02-23"),
    ]
    assert facts[0]["portal_url"].endswith("/66307")
    assert facts[2]["portal_url"].endswith("/98427")
    assert [row["report_url"].split("#")[-1] for row in facts] == ["page=22", "page=7", "page=8", "page=16"]


@pytest.mark.parametrize("conflict", ["corrupt", "existing", "wrong_buyer", "wrong_reference", "archive"])
def test_refuse_unverified_or_conflicting_evidence(conn, staged, tmp_path, conflict):
    url, digest = list(review.PACKAGES.values())[-1]
    if conflict == "corrupt":
        (tmp_path / "agencies/tshc" / (digest + ".pdf")).write_bytes(b"changed")
    elif conflict == "existing":
        db.upsert_row(conn, AgencyAward(staged, "RFP 25-008", "Other", source="other"), overwrite=False)
    elif conflict == "archive":
        conn.execute("INSERT INTO background_pdf (kind,url,sha256) VALUES ('tshc_board',?,'other')", (url,))
    else:
        db.upsert_row(conn, PortalListing(
            staged, "https://torontohousing.bonfirehub.ca/opportunities/98427",
            "Other" if conflict == "wrong_reference" else "RFP 25-008", source="bonfire",
            buyer_label="Toronto Community Housing" if conflict == "wrong_buyer" else "Toronto Seniors Housing",
        ), overwrite=False)
    with pytest.raises(ValueError):
        review.import_history(conn, tmp_path)
    assert not conn.execute("SELECT 1 FROM agency_solicitation").fetchone()
    assert not conn.execute("SELECT 1 FROM agency_award WHERE source LIKE 'tshc%'").fetchone()
    assert not conn.execute("SELECT 1 FROM background_pdf WHERE sha256!='other'").fetchone()


@pytest.fixture
def projects(conn, staged, tmp_path, monkeypatch):
    for key, (url, _) in review.PROJECT_PACKAGES.items():
        data = b"%PDF-" + key.encode()
        digest = hashlib.sha256(data).hexdigest()
        monkeypatch.setitem(review.PROJECT_PACKAGES, key, (url, digest))
        (tmp_path / "agencies/tshc" / (digest + ".pdf")).write_bytes(data)
    for ref, (url, title, close, *_) in review.PROJECTS.items():
        db.upsert_row(conn, PortalListing(
            staged, url, ref, title, "Awarded", closing_date=close, source="bonfire",
            buyer_label="Toronto Seniors Housing", result_notice="public_award",
        ), overwrite=False)
    return staged


def test_reports_and_exact_seniors_notices_identify_two_different_2023_projects(conn, tmp_path, projects):
    assert review.import_history(conn, tmp_path) == {"agency_solicitation": 5, "agency_award": 7}
    assert conn.execute("SELECT count(*) FROM background_pdf WHERE kind='tshc_board'").fetchone()[0] == 10
    facts = list(conn.execute("""
        SELECT a.native_ref, a.supplier_name_raw, a.award_amount, a.award_date, s.portal_url, a.report_url,
               a.staff_report_url
        FROM agency_award a JOIN agency_solicitation s USING(buyer_id, native_ref, source)
        WHERE a.native_ref LIKE 'RFP 23-%' ORDER BY 1
    """))
    assert [tuple(r[:4]) for r in facts] == [
        ("RFP 23-001", "Barnes Management Group", None, None),
        ("RFP 23-005", "Forum Research Inc.", None, None),
    ]
    assert facts[0][4].endswith("/61573") and facts[0][5].endswith("#page=20") and facts[0][6] is None
    assert facts[1][4].endswith("/69181") and facts[1][5].endswith("#page=29")
    assert facts[1][6] == review.PROJECT_PACKAGES["survey_request"][0]
    assert not list(conn.execute("SELECT * FROM agency_bid"))
    before = conn.total_changes
    assert review.import_history(conn, tmp_path) == {"agency_solicitation": 0, "agency_award": 0}
    assert conn.total_changes == before


@pytest.mark.parametrize("missing", ["notice", "document", "department"])
def test_partial_initial_archive_defers_only_the_missing_project(conn, tmp_path, projects, missing):
    if missing == "notice":
        conn.execute("DELETE FROM portal_listing WHERE native_ref='RFP 23-005'")
    elif missing == "department":
        conn.execute("UPDATE portal_listing SET buyer_label=NULL WHERE native_ref='RFP 23-005'")
    else:
        digest = review.PROJECT_PACKAGES["survey_request"][1]
        (tmp_path / "agencies/tshc" / (digest + ".pdf")).unlink()
    assert review.import_history(conn, tmp_path) == {"agency_solicitation": 4, "agency_award": 6}
    assert [r[0] for r in conn.execute("SELECT native_ref FROM agency_award WHERE native_ref LIKE 'RFP 23-%'")] == [
        "RFP 23-001"
    ]


@pytest.mark.parametrize("problem", ["label", "title", "repost", "document", "missing", "listing_removed", "alias"])
def test_no_reuse_of_project_without_all_sources(conn, tmp_path, projects, problem):
    if problem in ("missing", "listing_removed"):
        review.import_history(conn, tmp_path)
    if problem == "label":
        conn.execute("UPDATE portal_listing SET buyer_label='TCHC/TSHC' WHERE native_ref='RFP 23-005'")
    elif problem == "title":
        conn.execute("UPDATE portal_listing SET title='2025 survey' WHERE native_ref='RFP 23-005'")
    elif problem == "repost":
        db.upsert_row(conn, PortalListing(projects, "other", "RFP #23-005", source="bonfire"), overwrite=False)
    elif problem == "listing_removed":
        conn.execute("DELETE FROM portal_listing WHERE native_ref='RFP 23-005'")
    elif problem == "alias":
        db.upsert_row(conn, AgencyAward(projects, "RFP #23-001", "Other", source="other"), overwrite=False)
    else:
        digest = review.PROJECT_PACKAGES["survey_request"][1]
        p = tmp_path / "agencies/tshc" / (digest + ".pdf")
        if problem == "missing":
            p.unlink()
        else:
            p.write_bytes(b"changed")
    before = conn.total_changes
    with pytest.raises((ValueError, FileNotFoundError)):
        review.import_history(conn, tmp_path)
    assert conn.total_changes == before


@pytest.mark.parametrize("portal_first", [False, True])
def test_project_replay_preserves_an_independent_bonfire_award_in_either_order(conn, tmp_path, projects, portal_first):
    if not portal_first:
        review.import_history(conn, tmp_path)
    for ref, (url, _, _, supplier, *_) in review.PROJECTS.items():
        db.upsert_row(conn, AgencyAward(projects, url, supplier, report_url=url, source="bonfire"), overwrite=False)
    portal = _portal_rows(conn)
    for _ in range(2):
        review.import_history(conn, tmp_path)
        assert _portal_rows(conn) == portal
        for ref, (url, _, _, supplier, *_) in review.PROJECTS.items():
            results = conn.execute("""
                SELECT a.source, a.supplier_name_raw, a.award_amount, a.award_date FROM agency_award a
                WHERE a.buyer_id=? AND a.native_ref IN (?,?) ORDER BY a.source
            """, (projects, ref, url))
            assert list(map(tuple, results)) == [
                ("bonfire", supplier, None, None), ("tshc_board", supplier, None, None),
            ]
    conn.execute("UPDATE portal_listing SET buyer_label=NULL WHERE native_ref='RFP 23-001'")
    with pytest.raises(ValueError, match="missing evidence"):
        review.import_history(conn, tmp_path)
    assert _portal_rows(conn) == portal


def _portal_rows(conn):
    return list(map(tuple, conn.execute("SELECT * FROM agency_award WHERE source='bonfire' ORDER BY id")))


@pytest.mark.parametrize("source,report", [
    ("bonfire", None), ("bonfire", "https://example.com/other"), ("other", "same"), ("tshc_board", "same"),
])
def test_only_the_original_portal_identity_can_share_a_project(conn, tmp_path, projects, source, report):
    url = review.PROJECTS["RFP 23-005"][0]
    db.upsert_row(conn, AgencyAward(projects, url, "Forum Research Inc.", source=source,
                                    report_url=url if report == "same" else report), overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError, match="TSHC project RFP 23-005"):
        review.import_history(conn, tmp_path)
    assert conn.total_changes == before


def test_beam_consultant_is_distinct_from_the_community_housing_25009_competition(conn, tmp_path, projects):
    db.upsert_row(conn, PortalListing(
        projects, "https://torontohousing.bonfirehub.ca/opportunities/89334", "PP RFP 25009",
        "Foundation Wall Repairs at 2-50 Cataraqui Crescent", "Awarded", source="bonfire",
        buyer_label="Toronto Community Housing",
    ), overwrite=False)
    review.import_history(conn, tmp_path)
    row, = conn.execute("""
        SELECT a.native_ref,a.award_amount,a.award_date,a.report_url,a.staff_report_url,s.portal_url
        FROM agency_award a JOIN agency_solicitation s USING(buyer_id,native_ref,source)
        WHERE a.supplier_name_raw='Beam Group'
    """)
    assert tuple(row) == (
        "RFP 25-009", None, None, review.PACKAGES["meals_minutes"][0] + "#page=116",
        review.PROJECT_PACKAGES["strategy_request"][0], "https://torontohousing.bonfirehub.ca/opportunities/99740",
    )
    assert not _portal_rows(conn)
    assert not conn.execute("SELECT 1 FROM agency_bid").fetchone()
    assert conn.execute("SELECT count(*) FROM background_pdf WHERE kind='tshc_board'").fetchone()[0] == 10
    before = conn.total_changes
    assert review.import_history(conn, tmp_path) == {"agency_solicitation": 0, "agency_award": 0}
    assert before == conn.total_changes


def test_strategy_package_is_required_before_admitting_the_fifth_project(conn, tmp_path, projects):
    path = tmp_path / "agencies/tshc" / (review.PROJECT_PACKAGES["strategy_request"][1] + ".pdf")
    data = path.read_bytes()
    path.unlink()
    assert review.import_history(conn, tmp_path) == {"agency_solicitation": 4, "agency_award": 6}
    assert not _rows_for_strategy(conn)
    path.write_bytes(data)
    assert review.import_history(conn, tmp_path) == {"agency_solicitation": 1, "agency_award": 1}
    before = _rows_for_strategy(conn)
    path.write_bytes(b"changed")
    with pytest.raises(ValueError):
        review.import_history(conn, tmp_path)
    assert _rows_for_strategy(conn) == before


def _rows_for_strategy(conn):
    return list(map(tuple, conn.execute("SELECT * FROM agency_award WHERE native_ref='RFP 25-009'")))


@pytest.mark.parametrize("column,value", [
    ("staff_report_url", "https://www.torontoseniorshousing.ca/evidence.pdf"),
    ("value_confidential", 1), ("publication_date", "2026-04-28"), ("lot", "Board"),
    ("award_amount_numeric", 100.0),
])
def test_do_not_exempt_a_url_key_with_conflicting_provenance(conn, tmp_path, projects, column, value):
    url = review.PROJECTS["RFP 25-009"][0]
    db.upsert_row(conn, AgencyAward(projects, url, "Beam Group", report_url=url, source="bonfire"), overwrite=False)
    conn.execute(f"UPDATE agency_award SET {column}=? WHERE native_ref=?", (value, url))
    before = conn.total_changes
    with pytest.raises(ValueError, match="TSHC project RFP 25-009"):
        review.import_history(conn, tmp_path)
    assert conn.total_changes == before


@pytest.mark.parametrize("damage", ["reassigned", "second_notice", "staff_only"])
def test_a_reassigned_strategy_award_or_an_equivalent_title_prevents_reuse(conn, tmp_path, projects, damage):
    review.import_history(conn, tmp_path)
    if damage == "second_notice":
        db.upsert_row(conn, PortalListing(projects, "https://torontohousing.bonfirehub.ca/opportunities/99998",
                      "RFP 25-011", "STRATEGIC  Planning Consultant ", "Closed", source="bonfire"),
                      overwrite=False)
    else:
        conn.execute("""
            UPDATE agency_award SET native_ref='RFP 25-011', report_url=?
            WHERE native_ref='RFP 25-009'
        """, (review.PACKAGES["meals_minutes"][0] if damage == "reassigned" else None,))
    before = conn.total_changes
    with pytest.raises(ValueError, match="TSHC project"):
        review.import_history(conn, tmp_path)
    assert conn.total_changes == before

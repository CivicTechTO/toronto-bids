"""Exhibition Place orders from the City's consulting expenditure workbooks."""

import hashlib

import pytest

from toronto_bids import extraction
from toronto_bids.buyers import seed_buyers
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf
from toronto_bids.sources import ep_consulting as review
from toronto_bids.store import db


@pytest.fixture
def staged(conn, tmp_path, monkeypatch):
    folder = tmp_path / "agencies/consulting"
    folder.mkdir(parents=True)
    for key, (url, _) in review.WORKBOOKS.items():
        content = b"PK-test " + url.encode()
        digest = hashlib.sha256(content).hexdigest()
        monkeypatch.setitem(review.WORKBOOKS, key, (url, digest))
        (folder / (digest + ".xlsx")).write_bytes(content)
    return seed_buyers(conn)["exhibition-place"]


def test_orders_keep_printed_groups_with_dates_and_expenditure_out_of_awards(conn, tmp_path, staged):
    assert review.import_orders(conn, tmp_path) == {"agency_solicitation": 74, "agency_award": 74}
    build_supplier_dimension(conn)
    original = list(conn.execute("""
        SELECT s.native_ref,s.buyer_id,s.title,s.portal_url,s.posted_date,s.closing_date,s.status,
               a.id,a.first_seen,a.supplier_name_raw,a.supplier_id,a.award_date,a.award_amount,
               a.award_amount_numeric,a.report_url,a.staff_report_url
        FROM agency_solicitation s JOIN agency_award a USING(buyer_id,native_ref,source)
        WHERE s.source='ep_consulting' ORDER BY s.native_ref
    """))
    facts = {r["native_ref"]: r for r in original}
    assert len(facts) == len(original) == 74
    for row in original:
        assert row["buyer_id"] == staged and row["status"] == "awarded"
        assert row["supplier_id"] is not None
        assert row["portal_url"] is row["posted_date"] is row["closing_date"] is None
        assert row["award_date"] is row["award_amount"] is row["award_amount_numeric"] is None
        assert row["staff_report_url"] is None and row["report_url"].endswith(".xlsx")
    assert not list(conn.execute("SELECT * FROM agency_bid"))
    assert facts["PO 13960 SC-1"]["supplier_name_raw"] == "James Bailey Architect"
    assert facts["PO 14069R"]["report_url"] == review.WORKBOOKS["2012-2016"][0]
    assert facts["15832, 15881"]["supplier_name_raw"] == "Dude Solutions"
    assert facts["16709, 16710, 16719"]["supplier_name_raw"] == facts["16877"]["supplier_name_raw"]
    assert facts["20091875, 17608"]["supplier_name_raw"] == "OnX Enterprise Solutions"
    assert facts["20091875, 17608"]["report_url"] == review.WORKBOOKS["2017-2021"][0]
    assert "Beanfield" in facts["17394"]["title"] and "Enercare" in facts["17394"]["title"]
    assert facts["18490"]["supplier_name_raw"] == "WSP Canada Inc."
    assert "logistics" in facts["18490"]["title"].lower()
    assert facts["20531"]["supplier_name_raw"] == "KJA Consultants Inc."
    assert facts["PO-FIN0001"]["supplier_name_raw"] == "Studio TLA"
    assert facts["PO021792"]["report_url"] == review.WORKBOOKS["2025"][0]
    assert not {"4001994", "17837", "20621", "PO 20621", "PO 13960 + SC", "As billed", "BOG agreement",
                "17367", "RPGS #20091875, PO #17608"} & facts.keys()
    assert dict(conn.execute("SELECT kind,COUNT(*) FROM background_pdf GROUP BY kind")) == {"city_consulting": 5}
    for clause in extraction.CORPORA.values():
        assert not list(conn.execute(f"SELECT url FROM background_pdf WHERE {clause}"))
    changes = conn.total_changes
    assert review.import_orders(conn, tmp_path) == {"agency_solicitation": 0, "agency_award": 0}
    assert conn.total_changes == changes


def test_shared_city_and_legacy_receipts_and_distinct_board_engagements(conn, staged, tmp_path):
    for i, (url, path, digest) in enumerate(review.documents(tmp_path)):
        kind = "city_consulting" if i % 2 else "zoo_consulting"
        db.upsert_row(conn, BackgroundPdf(url, kind=kind, sha256=digest, local_path="/old"), overwrite=False)
        if i == 0:
            legacy = tmp_path / "agencies/zoo" / path.name
            legacy.parent.mkdir()
            path.rename(legacy)
    held = list(conn.execute("SELECT * FROM background_pdf ORDER BY url"))
    for ref, title, name in (
        ("2016-storm", "Storm water management feasibility study", "Aquafor Beech Ltd."),
        ("EP3.18", "2015 parking study", "WSP Canada Inc."),
        ("EP18.5", "TFC match traffic management", "WSP"),
        ("EP11.11", "2023 economic impact report", "HLT Advisory Inc"),
        ("EP16.1", "2022 to 2026 strategic plan", "Optimus SBR"),
        ("EP99.2", "Stage assessment", "Studio TLA"),
    ):
        db.upsert_row(conn, AgencySolicitation(staged, ref, title, source="ep_board"), overwrite=False)
        db.upsert_row(conn, AgencyAward(staged, ref, name, source="ep_board"), overwrite=False)
    before = list(conn.execute("SELECT * FROM agency_award ORDER BY id"))
    assert review.import_orders(conn, tmp_path)["agency_award"] == 74
    assert list(conn.execute("SELECT * FROM agency_award WHERE source='ep_board' ORDER BY id")) == before
    assert list(conn.execute("SELECT * FROM background_pdf ORDER BY url")) == held


@pytest.mark.parametrize("ref", [
    "PO 13388", "13388", "P.O. #013388", "PO 13960 + SC", "14069", "RPGS #20091875, PO #17608",
    "PO #17608", "16710", "P.O. No. 15881", "PO-021792", "PO 17524", "1108-1", "PO FIN0001",
])
def test_reject_conflicting_order_or_single_member_of_group(conn, tmp_path, staged, ref):
    db.upsert_row(conn, AgencyBid(staged, ref, "Unverified", source="ep_board"), overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError, match="Conflicting"):
        review.import_orders(conn, tmp_path)
    assert conn.total_changes == before


@pytest.mark.parametrize("sql", [
    "UPDATE agency_award SET award_amount='$25' WHERE native_ref='18490'",
    "UPDATE agency_award SET award_date='2024-05-01' WHERE native_ref='18490'",
    "UPDATE agency_solicitation SET portal_url='other' WHERE native_ref='18490'",
    "UPDATE agency_solicitation SET native_ref='other',source='ep_history' WHERE native_ref='18490'",
    "UPDATE background_pdf SET http_status=404",
    "UPDATE background_pdf SET kind='agency_board'",
    "UPDATE background_pdf SET sha256='other'",
])
def test_no_partial_writes_for_changed_records(conn, tmp_path, staged, sql):
    review.import_orders(conn, tmp_path)
    conn.execute("DELETE FROM agency_award WHERE native_ref='PO 13388'")
    conn.execute(sql)
    changed = conn.total_changes
    with pytest.raises(ValueError):
        review.import_orders(conn, tmp_path)
    assert changed == conn.total_changes


@pytest.mark.parametrize("absent", [True, False])
def test_all_five_original_workbooks_required(conn, staged, tmp_path, absent):
    _, path, _ = list(review.documents(tmp_path))[-1]
    if absent:
        path.unlink()
    else:
        path.write_bytes(b"PK-different")
    with pytest.raises(FileNotFoundError if absent else ValueError):
        review.import_orders(conn, tmp_path)
    assert not list(conn.execute("SELECT * FROM background_pdf"))
    assert not list(conn.execute("SELECT * FROM agency_award"))


def test_no_new_order_for_same_board_project_under_another_key(conn, staged, tmp_path):
    db.upsert_row(conn, AgencySolicitation(staged, "EP99.1", " LEED consulting ", source="ep_board"),
                  overwrite=False)
    db.upsert_row(conn, AgencyAward(staged, "EP99.1", "Rowan Williams Davies and Irwin Inc", source="ep_board"),
                  overwrite=False)
    with pytest.raises(ValueError, match="project"):
        review.import_orders(conn, tmp_path)
    assert not list(conn.execute("SELECT * FROM background_pdf"))


def test_missing_buyer_and_another_buyers_matching_reference(conn, staged, tmp_path):
    conn.execute("DELETE FROM buyer WHERE id=?", (staged,))
    with pytest.raises(ValueError, match="buyer"):
        review.import_orders(conn, tmp_path)
    other = seed_buyers(conn)["toronto-zoo"]
    db.upsert_row(conn, AgencyAward(other, "PO 13388", "Other consultant", source="zoo_board"), overwrite=False)
    assert review.import_orders(conn, tmp_path)["agency_award"] == 74
    assert conn.execute("SELECT COUNT(*) FROM agency_award WHERE buyer_id=?", (other,)).fetchone()[0] == 1


def test_existing_same_order_from_other_archive_is_held(conn, tmp_path, staged):
    db.upsert_row(conn, AgencyAward(staged, "PO 13388", "Archaeological Services Inc.", source="ep_board"),
                  overwrite=False)
    with pytest.raises(ValueError, match="Conflicting"):
        review.import_orders(conn, tmp_path)
    assert not list(conn.execute("SELECT * FROM background_pdf"))

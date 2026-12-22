"""Preserve published Vendor of Record appointments at the matching Waterfront notices."""

from pathlib import Path

import pytest

from toronto_bids.export.document import build_export_document
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, PortalListing
from toronto_bids.sources import waterfront_review as review
from toronto_bids.store import db

PORTAL = "https://waterfrontoronto.bonfirehub.ca/opportunities/"
ISSUER = "https://www.waterfrontoronto.ca/node/6573"


@pytest.fixture
def archive(conn, tmp_path, monkeypatch):
    from toronto_bids.buyers import seed_buyers

    seed_buyers(conn)
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='waterfront-toronto'").fetchone()[0]
    for ref, (number, close, title) in review._ROSTERS.items():
        db.upsert_row(conn, PortalListing(buyer, PORTAL + number, ref, title, "Closed", closing_date=close,
                                         source="bonfire", result_notice="no_public_award"), overwrite=False)
    db.upsert_row(conn, PortalListing(buyer, PORTAL + "63305", "RFP #2023-06-NDA", "Risk Assessment", "Closed",
                                     source="bonfire"), overwrite=False)
    db.upsert_row(conn, AgencyAward(buyer, "2024-08#1", "Cision Canada Inc.", "$12,340", source="waterfront"),
                  overwrite=False)
    # Reduced headings, same references, service groups and listed firms.
    path = tmp_path / "waterfront/vendors-of-record.html"
    path.parent.mkdir()
    path.write_bytes((Path(__file__).parent / "fixtures/waterfront" / path.name).read_bytes())
    monkeypatch.setattr(review, "_ROSTER_ARTICLE", "3aa68a40ecc59df148ea46af911b31e6d4fcc6acfe80aaf24998cec3a13f21e4")
    return buyer, path


def test_roster_appointments_keep_services_without_adding_bids_or_order_values(conn, tmp_path, archive):
    listings = list(conn.execute("SELECT * FROM portal_listing"))
    assert review.import_rosters(conn, tmp_path) == {"agency_award": 47}
    build_supplier_dimension(conn)
    snapshot = build_export_document(conn, generated_at="fixed")
    buyer = next(b for b in snapshot["buyers"] if b["slug"] == "waterfront-toronto")
    assert not buyer["bids"] and not buyer["solicitations"]
    rows = [row for row in buyer["awards"] if row["source"] == "waterfront_roster"]
    assert len(rows) == 47 and len({row["supplier_name_raw"] for row in rows}) == 43
    assert {row["native_ref"] for row in rows} == {
        PORTAL + n for n in ("102151", "85020", "81755", "71207", "67169", "61493", "58470", "54242", "53883", "45460")
    }
    for row in rows:
        assert row["report_url"] == ISSUER and row["supplier_id"] and row["lot"].startswith("Vendor of Record")
        assert all(row[key] is None for key in ("award_date", "publication_date", "award_amount", "award_amount_numeric"))
        assert not row["value_confidential"]
    assert {row["lot"] for row in rows if row["supplier_name_raw"] == "Rutherford Contracting Ltd."} == {
        "Vendor of Record – Part A - Road Maintenance",
        "Vendor of Record – Part B - Landscaping Maintenance and Construction Services",
        "Vendor of Record – Part C - Arboricultural Services",
    }
    assert {row["lot"] for row in rows if row["supplier_name_raw"] == "Puncture Design Inc."} == {
        "Vendor of Record – Graphic Design and Creative Services", "Vendor of Record – Photography",
    }
    assert any(row["supplier_name_raw"] == "Pallett Valo LLP" and
               row["lot"] == "Vendor of Record – Commercial Real Estate Law" for row in rows)
    assert any(row["supplier_name_raw"] == "Cision Canada Inc." and row["native_ref"] == PORTAL + "54242"
               for row in rows)
    assert [row["award_amount"] for row in buyer["awards"] if row["source"] == "waterfront"] == ["$12,340"]
    assert list(conn.execute("SELECT * FROM portal_listing")) == listings
    assert review.import_rosters(conn, tmp_path) == {"agency_award": 0}
    assert build_export_document(conn, generated_at="fixed") == snapshot


@pytest.mark.parametrize("column, value", [
    ("native_ref", "RFP #2022-30-NDA"),
    ("title", "RFP #2022-30: Other work"),
    ("portal_url", PORTAL + "99999"),
    ("source", "merx"),
    ("status", "Cancelled"),
    ("closing_date", "2023-01-31T18:00:00+00:00"),
    ("buyer_label", "Other agency"),
])
def test_require_the_original_notice(conn, archive, tmp_path, column, value):
    conn.execute(f"UPDATE portal_listing SET {column}=? WHERE portal_url=?", (value, PORTAL + "61493"))
    with pytest.raises(ValueError, match="listing"):
        review.import_rosters(conn, tmp_path)
    assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == 1


@pytest.mark.parametrize("ref, title", [
    ("RFP# 2022-30", "Other work"),
    ("rfp 2022–30", "Other work"),
    ("RFP No. 2022-30", "Another"),
    ("RFP #2022-30_REISSUE", "Another"),
    ("2022-30", "Other service"),
    ("Other reference", "Repost of RFP #2022-30"),
    (None, "RFP #2022-30 Re-issued"),
])
def test_competing_listing_blocks_both_links(conn, archive, tmp_path, ref, title):
    buyer, _ = archive
    db.upsert_row(conn, PortalListing(buyer, PORTAL + "99999", ref, title, source="bonfire"), overwrite=False)
    with pytest.raises(ValueError, match="listing"):
        review.import_rosters(conn, tmp_path)
    assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == 1


@pytest.mark.parametrize("before, after", [
    (ISSUER, "https://example.com/copied"),
    ("Rutherford Contracting Ltd.", "Changed supplier"),
    ("Graphic Design and Creative Services", "Changed category"),
    ("<li>Stantec Geomatics Limited</li><li>J.D. Barnes Limited</li>",
     "<li>Stantec Geomatics</li><li> LimitedJ.D. Barnes Limited</li>"),
    ("<ul><li>BTY Consultancy Group Inc.</li></ul>", "<p>BTY Consultancy Group Inc.</p>"),
])
def test_changed_article_or_item_boundary_blocks_every_placement(conn, archive, tmp_path, before, after):
    _, path = archive
    body = path.read_text()
    assert before in body
    path.write_text(body.replace(before, after))
    with pytest.raises(ValueError, match="roster"):
        review.import_rosters(conn, tmp_path)
    assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == 1


def test_missing_issuer_copy_keeps_existing_data(conn, archive, tmp_path):
    _, path = archive
    review.import_rosters(conn, tmp_path)
    previous = list(conn.execute("SELECT * FROM agency_award ORDER BY id"))
    path.unlink()
    with pytest.raises(ValueError, match="roster"):
        review.import_rosters(conn, tmp_path)
    assert list(conn.execute("SELECT * FROM agency_award ORDER BY id")) == previous


def test_changed_notice_register_cannot_reassign_a_roster(conn, archive, tmp_path, monkeypatch):
    buyer, _ = archive
    key = "RFP #2022-30"
    _, close, title = review._ROSTERS[key]
    monkeypatch.setitem(review._ROSTERS, key, ("8888", close, title))
    conn.execute("UPDATE portal_listing SET portal_url=? WHERE buyer_id=? AND native_ref=?",
                 (PORTAL + "8888", buyer, key))
    with pytest.raises(ValueError, match="roster"):
        review.import_rosters(conn, tmp_path)
    assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == 1


@pytest.mark.parametrize("ref, report, source", [
    (PORTAL + "61493", PORTAL + "61493", "bonfire"),
    (PORTAL + "123", ISSUER, "other"),
    ("RFP# 2022-30", None, "other"),
    ("2022-30", None, "other"),
    ("RFP No. 2022-30", None, "other"),
    (PORTAL + "61493/", PORTAL + "61493/", "bonfire"),
    (PORTAL + "61493?tab=awards", PORTAL + "61493?tab=awards", "bonfire"),
    ("unknown", ISSUER + "#roster", "other"),
    ("archived", PORTAL + "61493", "other"),
    ("elsewhere", None, "waterfront_roster"),
])
def test_prior_awards_at_other_keys_require_review(conn, archive, tmp_path, ref, report, source):
    buyer, _ = archive
    db.upsert_row(conn, AgencyAward(buyer, ref, "Other", source=source, report_url=report), overwrite=False)
    previous = list(conn.execute("SELECT * FROM agency_award ORDER BY id"))
    with pytest.raises(ValueError, match="Conflicting"):
        review.import_rosters(conn, tmp_path)
    assert list(conn.execute("SELECT * FROM agency_award ORDER BY id")) == previous


def test_partial_replay_preserves_row_ids_and_detects_edited_amounts(conn, archive, tmp_path):
    review.import_rosters(conn, tmp_path)
    conn.execute("DELETE FROM agency_award WHERE native_ref=?", (PORTAL + "61493",))
    retained = list(conn.execute("SELECT * FROM agency_award ORDER BY id"))
    assert review.import_rosters(conn, tmp_path) == {"agency_award": 8}
    assert list(conn.execute("SELECT * FROM agency_award ORDER BY id"))[:len(retained)] == retained
    conn.execute("UPDATE agency_award SET award_amount='$11' WHERE native_ref=?", (PORTAL + "54242",))
    with pytest.raises(ValueError, match="Conflicting"):
        review.import_rosters(conn, tmp_path)


def test_offline_cli_import_and_failed_replay(conn, archive, tmp_path, monkeypatch, capsys):
    from toronto_bids import cli, config

    _, path = archive
    target = tmp_path / "bids.sqlite"
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", target)
    conn.commit()
    stored = db.connect(target)
    try:
        conn.backup(stored)
    finally:
        stored.close()
    command = ["import-reviewed", "waterfront-rosters"]
    assert cli.main(command) == 0
    assert '"agency_award": 47' in capsys.readouterr().out
    assert cli.main(command) == 0
    assert '"agency_award": 0' in capsys.readouterr().out
    path.unlink()
    assert cli.main(command) == 1
    assert "roster" in capsys.readouterr().err
    with db.connect(target) as stored:
        assert stored.execute("SELECT count(supplier_id) FROM agency_award").fetchone()[0] == 48


@pytest.mark.parametrize("problem", ["link", "bid", "url"])
def test_reject_conflicting_award_provenance_on_related_rows(conn, tmp_path, archive, problem):
    buyer, _ = archive
    ref = PORTAL + "54242"
    if problem == "link":
        row = AgencySolicitation(buyer, ref, source="other", portal_url=PORTAL + "123")
    elif problem == "bid":
        row = AgencyBid(buyer, ref, "Cision", report_url=ISSUER + "#companies", source="waterfront_design")
    else:
        row = PortalListing(buyer, ref + "/?tab=details", "Other", "Other", source="bonfire")
    db.upsert_row(conn, row, overwrite=False)
    with pytest.raises(ValueError, match="[Cc]onflicting"):
        review.import_rosters(conn, tmp_path)
    assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == 1


def test_keep_unrelated_monthly_keys_and_independent_bid_evidence(conn, tmp_path, archive):
    buyer, _ = archive
    db.upsert_row(conn, AgencyAward(buyer, "2022-11#1", "BTY", source="waterfront"), overwrite=False)
    db.upsert_row(conn, AgencyBid(buyer, PORTAL + "54242", "Supplier", source="other",
                                 report_url="https://example.org/bid"), overwrite=False)
    assert review.import_rosters(conn, tmp_path) == {"agency_award": 47}
    assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 1

"""The independently approved TTC items remain tied to both sources."""

import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.linking.agency_portal import apply_reviewed_links, reviewed_links
from toronto_bids.models import AgencyBid, AgencySolicitation, BackgroundPdf, PortalListing
from toronto_bids.sources import ttc_review
from toronto_bids.store import db


@pytest.fixture
def staged(conn, tmp_path, monkeypatch):
    seed_buyers(conn)
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-transit-commission'").fetchone()[0]
    directory = tmp_path / "agencies/ttc_history/documents"
    directory.mkdir(parents=True)
    meetings = ttc_review.meetings()
    assert len(meetings) == 25
    assert len(set(ttc_review.documents(meetings))) == 80
    # Replay the actual review list with a unique small stand-in file per URL.
    for meeting in meetings.values():
        for record in [meeting, *meeting["items"]]:
            key = "minutes" if record is meeting else "report"
            document = ttc_review.BOARD + record[key]
            data = b"%PDF-test " + document.encode()
            record["sha256"] = hashlib.sha256(data).hexdigest()
            (directory / (record["sha256"] + ".pdf")).write_bytes(data)
            if key == "report":
                ref = record.get("reference", document)
                db.upsert_row(conn, AgencySolicitation(buyer, ref, source="ttc_board"), overwrite=False)
                db.upsert_row(conn, AgencyBid(
                    buyer, ref, "Held bidder", report_url=document, source="ttc_board",
                ), overwrite=False)
    for url, digest, kind in ttc_review.documents(meetings):
        db.upsert_row(conn, BackgroundPdf(url, sha256=digest, kind=kind), overwrite=False)
    conn.commit()
    monkeypatch.setattr(ttc_review, "meetings", lambda: meetings)
    return tmp_path


def test_link_existing_ttc_call_without_changing_the_number_of_approvals(conn, staged):
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-transit-commission'").fetchone()[0]
    d = next(x for x in reviewed_links("ttc_board") if x["native_ref"] == "P31PE18942")
    for row in (
        AgencySolicitation(buyer, "P31PE18942", d["title"], posted_date="2018-12-11",
                           closing_date="2019-01-10", source="ttc_board"),
        AgencyBid(buyer, "P31PE18942", "Held bidder", report_url=d["report_url"], source="ttc_board"),
        BackgroundPdf(d["report_url"], kind="ttc_board", sha256=d["sha256"]),
        PortalListing(buyer, d["portal_url"], "P31PE18942", d["portal_title"], posted_date="2018-12-11",
                      closing_date="2019-01-10", source="merx"),
    ):
        db.upsert_row(conn, row, overwrite=False)
    assert ttc_review.import_history(conn, staged) == {"agency_award": 83, "portal_links": 1}
    assert ttc_review.import_history(conn, staged) == {"agency_award": 0}
    assert conn.execute(
        "SELECT portal_url FROM agency_solicitation WHERE native_ref='P31PE18942'"
    ).fetchone()[0].endswith("/0000138986")


@pytest.mark.parametrize("code, posted, closed", [
    ("P25PA16783", "2016-04-29", "2016-06-14"),
    ("T11PF18870", "2018-08-13", "2018-09-14"),
    ("P32PL17757", "2017-04-03", "2017-06-22"),
])
def test_title_only_merx_numbers_need_matching_dates_and_a_unique_notice(conn, staged, code, posted, closed):
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-transit-commission'").fetchone()[0]
    d = next(x for x in reviewed_links("ttc_board") if x.get("title_ref") == code)
    ref = d["native_ref"]
    for row in (
        AgencySolicitation(buyer, ref, d["title"], posted_date=posted, closing_date=closed, source="ttc_board"),
        AgencyBid(buyer, ref, "Held bidder", report_url=d["report_url"], source="ttc_board"),
        BackgroundPdf(d["report_url"], kind="ttc_board", sha256=d["sha256"]),
        PortalListing(buyer, d["portal_url"], None, d["portal_title"], posted_date=posted,
                      closing_date="2020-01-01", source="merx"),
    ):
        db.upsert_row(conn, row, overwrite=False)
    assert ttc_review.import_history(conn, staged) == {"agency_award": 83}
    conn.execute("UPDATE portal_listing SET closing_date=?", (closed,))
    db.upsert_row(conn, PortalListing(buyer, "repost", title=code + " reissue", source="merx"), overwrite=False)
    assert ttc_review.import_history(conn, staged) == {"agency_award": 0}
    conn.execute("DELETE FROM portal_listing WHERE portal_url='repost'")
    assert ttc_review.import_history(conn, staged) == {"agency_award": 0, "portal_links": 1}
    assert ttc_review.import_history(conn, staged) == {"agency_award": 0}
    assert not conn.execute("SELECT 1 FROM agency_award WHERE native_ref=?", (ref,)).fetchone()
    assert not conn.execute("SELECT 1 FROM portal_listing WHERE native_ref IS NOT NULL").fetchone()


def test_archived_merx_links_require_the_reviewed_dates_and_documents(conn):
    seed_buyers(conn)
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='toronto-transit-commission'").fetchone()[0]
    # The SAP advisor has no Board dates and requires two award reports.
    # test_exact_sap_proposal_number exercises that separate case.
    # Four exact purchase numbers with notice dates only have their own
    # source and conflict checks in test_ttc_printed_references.
    # Payment card processing spans two different bidding windows, tested in test_agency_portal.
    review = [r for r in reviewed_links("ttc_board")
              if not r["confirmation_url"] and not r["notice_dates_only"] and "first_closing_date" not in r]
    assert len(review) == 76
    assert all(link["posted_date"] == link["portal_posted_date"][:10] for link in review)
    assert not {"S45-8", "A11-5", "A13-11", "P34PE19792"} & {link["native_ref"] for link in review}
    for link in review:
        ref, report = link["native_ref"], link["report_url"]
        for row in (
            AgencySolicitation(buyer, ref, link["title"], posted_date=link["posted_date"],
                               closing_date=link["board_date"], source="ttc_board"),
            AgencyBid(buyer, ref, "Held bidder", report_url=report, source="ttc_board"),
            BackgroundPdf(report, kind=link.get("kind", "ttc_board"), sha256=link["sha256"]),
            PortalListing(buyer, link["portal_url"], link["portal_ref"], link["portal_title"],
                          posted_date=link["portal_posted_date"], closing_date=link["portal_closing_date"],
                          source="merx"),
        ):
            db.upsert_row(conn, row, overwrite=False)
    # Rosedale and Summerhill share a staff report but have different procurement days.
    assert conn.execute("SELECT count(*) FROM background_pdf").fetchone()[0] == 75
    for change in (
        "UPDATE agency_solicitation SET posted_date=NULL",
        "UPDATE agency_solicitation SET closing_date='2025-01-01'",
        "UPDATE portal_listing SET posted_date='2025-01-01'",
        "UPDATE portal_listing SET closing_date='2025-01-01'",
        "UPDATE background_pdf SET sha256='changed'",
        "UPDATE agency_bid SET report_url='unrelated'",
    ):
        conn.execute("SAVEPOINT change")
        conn.execute(change)
        assert apply_reviewed_links(conn, buyer, "ttc_board") == 0
        conn.execute("ROLLBACK TO change")
        conn.execute("RELEASE change")
    db.upsert_row(conn, PortalListing(
        buyer, "repost", title="T11-SA-21079 revised Rosedale Station notice", source="merx",
    ), overwrite=False)
    assert apply_reviewed_links(conn, buyer, "ttc_board") == 75
    assert [row[0] for row in conn.execute(
        "SELECT native_ref FROM agency_solicitation WHERE portal_url IS NULL"
    )] == ["S45-12"]
    conn.execute("DELETE FROM portal_listing WHERE portal_url='repost'")
    assert apply_reviewed_links(conn, buyer, "ttc_board") == 1
    assert apply_reviewed_links(conn, buyer, "ttc_board") == 0
    assert dict(conn.execute("SELECT native_ref, portal_url FROM agency_solicitation")) == {
        link["native_ref"]: link["portal_url"] for link in review
    }
    assert not conn.execute("SELECT 1 FROM agency_award").fetchone()


def test_approved_items_keep_decision_source_and_existing_bid_identity(conn, staged):
    assert ttc_review.import_history(conn, staged) == {"agency_award": 83}
    build_supplier_dimension(conn)
    before = conn.total_changes
    assert ttc_review.import_history(conn, staged) == {"agency_award": 0}
    assert conn.total_changes == before
    assert conn.execute("SELECT count(*) FROM agency_solicitation WHERE status='awarded'").fetchone()[0] == 55
    assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 55
    assert conn.execute("SELECT count(supplier_id) FROM agency_award").fetchone()[0] == 83
    assert conn.execute("""
        SELECT count(*) FROM agency_award a JOIN agency_bid b USING (buyer_id, native_ref)
        WHERE a.staff_report_url=b.report_url AND a.report_url<>a.staff_report_url
    """).fetchone()[0] == 83
    assert conn.execute("SELECT count(*) FROM agency_award WHERE native_ref LIKE 'https://%'").fetchone()[0]
    rows = conn.execute(
        "SELECT award_amount_numeric, award_date, report_url FROM agency_award WHERE native_ref='U45-3'"
    ).fetchall()
    assert len(rows) == 1  # The second elevator was conditional.
    assert tuple(rows[0]) == (
        3290700, "2010-02-17",
        ttc_review.BOARD + "2010/March-24/Minutes/1917M_Feb_17_2010.pdf?rev=935b8f318a274638bcf625c118bae03d",
    )
    limits = conn.execute(
        "SELECT count(*), sum(award_amount_numeric) FROM agency_award WHERE native_ref='TC85-3'"
    ).fetchone()
    assert tuple(limits) == (3, 375000000)
    garages = conn.execute(
        "SELECT supplier_name_raw, award_amount_numeric FROM agency_award "
        "WHERE native_ref='P32PZ11836' ORDER BY supplier_name_raw"
    )
    assert list(map(tuple, garages)) == [
        ("Hallcon Corporation", 4000000), ("Topnotch Building Maintenance Ltd.", 3250000),
    ]
    hoist, = conn.execute(
        "SELECT supplier_name_raw, award_amount_numeric, award_date, report_url "
        "FROM agency_award WHERE native_ref='M60-88'"
    )
    assert tuple(hoist[:3]) == ("Maystar General Contractors Inc.", 19221300, "2021-09-15")
    assert "Minutes_TTC_Board_2057_September_15_2021.pdf" in hoist[3]


def test_legacy_awards_gain_only_the_missing_staff_link_after_a_complete_check(conn, staged):
    ttc_review.import_history(conn, staged)
    build_supplier_dimension(conn)
    keep = "id, native_ref, supplier_name_raw, supplier_id, award_amount, award_date, report_url, first_seen, last_seen"
    before = conn.execute(f"SELECT {keep} FROM agency_award ORDER BY id").fetchall()
    conn.execute("UPDATE agency_award SET staff_report_url=NULL WHERE native_ref='TC85-3'")
    conn.execute("UPDATE agency_award SET staff_report_url='unrelated' WHERE native_ref='M60-88'")
    changes = conn.total_changes
    with pytest.raises(ValueError, match="Conflicting"):
        ttc_review.import_history(conn, staged)
    assert conn.total_changes == changes
    conn.execute("UPDATE agency_award SET staff_report_url=NULL WHERE native_ref='M60-88'")
    changes = conn.total_changes
    assert ttc_review.import_history(conn, staged) == {"agency_award": 0}
    assert conn.total_changes == changes + 4
    assert conn.execute(f"SELECT {keep} FROM agency_award ORDER BY id").fetchall() == before
    assert conn.execute("SELECT count(staff_report_url) FROM agency_award").fetchone()[0] == 83
    assert ttc_review.import_history(conn, staged) == {"agency_award": 0}
    assert conn.total_changes == changes + 4


@pytest.mark.parametrize("change", [
    "UPDATE background_pdf SET http_status=410 WHERE kind='ttc_archive_minutes'",
    "UPDATE background_pdf SET sha256='changed' WHERE kind='ttc_board'",
    "UPDATE agency_bid SET report_url='unrelated' WHERE native_ref='P25BF13119'",
    "UPDATE agency_solicitation SET status='cancelled' WHERE native_ref='P25BF13119'",
    "INSERT INTO agency_award (buyer_id, native_ref, source, supplier_name_raw) "
    "SELECT buyer_id, native_ref, source, 'Other' FROM agency_solicitation WHERE native_ref='P25BF13119'",
])
def test_conflicting_history_blocks_all_awards_and_status_changes(conn, staged, change):
    conn.execute(change)
    before = conn.total_changes
    with pytest.raises(ValueError):
        ttc_review.import_history(conn, staged)
    assert conn.total_changes == before


def test_ttc_checks_minutes_bytes_before_writing(conn, staged):
    digest = ttc_review.meetings()["2013-12-19"]["sha256"]
    (staged / "agencies/ttc_history/documents" / (digest + ".pdf")).write_bytes(b"%PDF-updated")
    before = conn.total_changes
    with pytest.raises(ValueError, match="hash"):
        ttc_review.import_history(conn, staged)
    assert conn.total_changes == before

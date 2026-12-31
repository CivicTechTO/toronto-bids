"""Reviewed Commission votes, including a conditional recommendation and two earlier contracts."""

import hashlib
from html import escape

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.models import AgencyAward, AgencyBid, BackgroundPdf
from toronto_bids.sources import ttc_commission as review, ttc_confirmations
from toronto_bids.store import db


def _signed(record):
    record["review"] = ttc_confirmations.fingerprint(record, [])


def _minutes(root, record, *, changed="", orphan=False):
    call = record["calls"][0]
    if call.get("conditional"):
        day = "May 11, 2011"
        lines = [
            "Vice-Chair Milczyn moved that the Commission not adopt the recommendation",
            "The motion by Vice-Chair Milczyn lost on a vote of 3 to 4.",
            "Chair Stintz moved adoption of the recommendation contained in the staff report.",
            "The motion by Chair Stintz carried on a vote of 6 to 1.",
        ]
    else:
        day = "September 30, 2010"
        lines = [
            "The Commission authorize the award of contract to Booz Allen Hamilton Inc. (BAH) "
            "in the upset limit amount of $1,300,000.00 for the Legacy Low Floor Light Rail Vehicle project",
            "Approved",
        ]
    link = "other" if orphan else record["staff"][0]
    page = f'<html><head><title>Meeting {day}</title></head><body><a href="{escape(link)}">Report</a>'
    page += "".join("<p>" + escape(s) + "</p>" for s in [record["heading"], *lines])
    page += "<p>17. Another item</p><p>Approved</p></body></html>"
    if changed:
        before, after = changed
        assert before in page
        page = page.replace(before, after, 1)
    record["decision"][1] = hashlib.sha256(page.encode()).hexdigest()
    (root / "pages" / (record["decision"][1] + ".html")).write_text(page)
    _signed(record)


@pytest.fixture
def staged(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["toronto-transit-commission"]
    root = tmp_path / "agencies/ttc_history"
    (root / "documents").mkdir(parents=True)
    (root / "pages").mkdir()
    records = review.reports()
    assert len(records) == 4 and len(list(review.documents(records))) == 7
    for report in records:
        assert report["review"] == ttc_confirmations.fingerprint(report, [])
        for doc in [report["staff"], *([report["decision"]] if "decision" in report else [])]:
            url, _, kind = doc
            if kind == "inline":
                _minutes(root, report)
                continue
            content = b"%PDF-fixture " + url.encode()
            text = None
            if "Consultant_Engineeri" in url:
                text = ("Booz Allen Hamilton Inc. (BAH) in the upset limit amount of $1,300,000.00"
                        "\fAn RFP was issued to BAH on August 26, 2010 and their proposal was submitted on "
                        "September 7, 2010.\fWe reviewed the confidential pricing information.")
            if "Armoured_Car" in url:
                preamble = "At its meeting on June 24, 2014 the TTC Board adopted the following:" if (
                    kind == "ttc_archive_decision"
                ) else "June 24, 2014"
                text = (preamble + " The Board authorize the award of a contract to INKAS Security Services Limited "
                        "for Armoured Car Services for Collector Booth Banking in the upset limit amount of $2,000,000 "
                        "with a term of 5 years from Notification of Award on the basis of lowest priced qualified bidder. "
                        "2. The Board authorize a contract amendment to G4S for $65,000.")
            doc[1] = hashlib.sha256(content).hexdigest()
            (root / "documents" / (doc[1] + ".pdf")).write_bytes(content)
            db.upsert_row(conn, BackgroundPdf(url, kind=kind, sha256=doc[1], text=text), overwrite=False)
        _signed(report)
    monkeypatch.setattr(review, "reports", lambda: records)
    return buyer, root, records


def test_voted_limits_do_not_supply_bid_prices_or_move_between_engagements(conn, tmp_path, staged):
    buyer, _, records = staged
    assert review.import_history(conn, tmp_path) == {
        "agency_solicitation": 5, "agency_bid": 3, "agency_award": 5,
    }
    assert not any(review.import_history(conn, tmp_path).values())
    assert list(map(tuple, conn.execute("""
        SELECT supplier_name_raw,award_date,award_amount_numeric FROM agency_award
        WHERE buyer_id=? ORDER BY award_date
    """, (buyer,)))) == [
        ("IBI Group", None, None),
        ("Planmac Inc.", "2008-10-03", 2900000),
        ("Booz Allen Hamilton Inc.", "2010-09-30", 1300000),
        ("B.F. Bahm & Associates Inc.", "2011-05-11", 1500000),
        ("INKAS Security Services Limited", "2014-06-24", 2000000),
    ]
    assert list(map(tuple, conn.execute("""
        SELECT bidder_name_raw,bid_price,status FROM agency_bid ORDER BY bidder_name_raw
    """))) == [
        ("Booz Allen Hamilton Inc.", None, "not_stated"),
        ("INKAS Security Services Limited", None, "compliant"),
        ("Planmac Inc.", None, "compliant"),
    ]
    assert not conn.execute("""
        SELECT * FROM agency_solicitation WHERE posted_date IS NOT NULL OR closing_date IS NOT NULL
        OR portal_url IS NOT NULL
    """).fetchall()
    _, engineering, _, ibi = records
    prior, later = list(conn.execute("""
        SELECT a.*,s.status FROM agency_award a JOIN agency_solicitation s USING(buyer_id,native_ref)
        WHERE a.native_ref IN ('A85-71','A85-104') ORDER BY award_date
    """))
    assert prior["report_url"] == engineering["staff"][0] + "#page=2" and prior["status"] == "awarded"
    assert later["report_url"] == engineering["decision"][0] and later["status"] is None
    assert later["staff_report_url"] == engineering["staff"][0] and "Conditional" in later["lot"]
    assert conn.execute("SELECT native_ref FROM agency_award WHERE supplier_name_raw='IBI Group'").fetchone()[0] == (
        ibi["staff"][0] + "#page=5"
    )


@pytest.mark.parametrize("location", ["reference", "staff", "bid", "A85 71", "A85–104"])
def test_rejects_an_existing_copy_under_another_reference(conn, tmp_path, staged, location):
    buyer, _, records = staged
    original = records[-1]["staff"][0]
    if location == "bid":
        row = AgencyBid(buyer, "elsewhere", "Another bidder", report_url=original + "#page=5", source="ttc_board")
    else:
        ref = original if location == "reference" else location
        row = AgencyAward(buyer, ref, "Another supplier", source="ttc_board",
                          staff_report_url=original if location == "staff" else None)
    db.upsert_row(conn, row, overwrite=False)
    with pytest.raises(ValueError, match="Conflicting"):
        review.import_history(conn, tmp_path)
    assert conn.execute("SELECT count(*) FROM agency_solicitation").fetchone()[0] == 0


@pytest.mark.parametrize(("index", "before", "after"), [
    (0, "Approved", "Deferred"),
    (0, "Meeting September 30", "Meeting September 29"),
    (0, "$1,300,000.00", "$1,500,000.00"),
    (0, "Approved", "Approved subject to Council approval"),
    (1, "lost on a vote of 3 to 4", "carried on a vote of 4 to 3"),
    (1, "carried on a vote of 6 to 1", "lost on a vote of 1 to 6"),
    (1, "Chair Stintz moved adoption", "12. Next question</p><p>Chair Stintz moved adoption"),
    (1, "Chair Stintz moved adoption", "The motion was amended.</p><p>Chair Stintz moved adoption"),
    (1, "Chair Stintz moved adoption", "Chair Stintz moved rejection"),
])
def test_decision_must_approve_the_same_item(conn, tmp_path, staged, index, before, after):
    _, root, records = staged
    _minutes(root, records[index], changed=(before, after))
    with pytest.raises(ValueError):
        review.import_history(conn, tmp_path)
    assert not conn.execute("SELECT 1 FROM agency_award").fetchone()


@pytest.mark.parametrize("index", [0, 1])
def test_inline_votes_must_link_the_original_staff_report(conn, tmp_path, staged, index):
    _, root, records = staged
    _minutes(root, records[index], orphan=True)
    with pytest.raises(ValueError, match="agenda"):
        review.import_history(conn, tmp_path)


@pytest.mark.parametrize("change", ["review", "pdf", "minutes", "kind", "proposal", "banking", "vote"])
def test_any_changed_source_blocks_the_whole_import(conn, tmp_path, staged, change):
    _, root, records = staged
    if change == "review":
        records[3]["calls"][0]["amount"] = "$1,000,000"
    elif change == "pdf":
        (root / "documents" / (records[3]["staff"][1] + ".pdf")).write_bytes(b"changed")
    elif change == "minutes":
        (root / "pages" / (records[1]["decision"][1] + ".html")).write_text("changed")
    elif change == "kind":
        conn.execute("UPDATE background_pdf SET kind='other' WHERE url=?", (records[1]["staff"][0],))
    else:
        url, phrase = {
            "proposal": (records[0]["staff"][0], "September 7"),
            "banking": (records[2]["staff"][0], "qualified bidder"),
            "vote": (records[2]["decision"][0], "adopted"),
        }[change]
        conn.execute("UPDATE background_pdf SET text=replace(text, ?, 'changed') WHERE url=?", (phrase, url))
    with pytest.raises(ValueError):
        review.import_history(conn, tmp_path)
    for table in ("agency_solicitation", "agency_award", "agency_bid"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()


def test_unrelated_legacy_record_without_source_and_submission_stages(conn, tmp_path, staged):
    buyer, _, _ = staged
    conn.execute("INSERT INTO agency_solicitation(buyer_id,native_ref,source) VALUES(?, 'other', NULL)", (buyer,))
    assert review.import_history(conn, tmp_path)["agency_solicitation"] == 5
    assert conn.execute("SELECT source FROM agency_solicitation WHERE native_ref='other'").fetchone()[0] is None
    assert list(map(tuple, conn.execute("SELECT lot,result_stage FROM agency_bid ORDER BY bidder_name_raw"))) == [
        (None, "Sole-source proposal"),
        (None, "Lowest priced qualified bidder"),
        (None, "Earlier public competition, highest-rated qualified proponent"),
    ]

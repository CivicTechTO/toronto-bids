"""Only named outcomes from TPL's early Board highlights belong in this collection."""

from datetime import date
from hashlib import sha256
from html import escape
import json

import pytest

from toronto_bids import config
from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import main
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import tpl_highlights as highlights
from toronto_bids.store import db

COUNTS = {"agency_solicitation": 7, "agency_bid": 2, "agency_award": 6}


def stage(directory, meeting, *, alter=None, review=True):
    day = date.fromisoformat(meeting["date"])
    heading = f"Toronto Public Library Board - {day:%B} {day.day}, {day.year} Meeting Highlights"
    body = f'<link rel="canonical" href="{meeting["url"]}"><main><h2>{heading}</h2>'
    passages = []
    position = 0
    for call in meeting["calls"]:
        body += "<p>Other matter</p>" * (call["paragraph"] - position - 1)
        position = call["paragraph"]
        clause = {
            "award": "The Board awarded",
            "lowest": "Approval was given to award lowest bidder,",
            "engagement": "The firm will be engaged at a cost not to exceed",
            "negotiation": "Following an evaluation of comprehensive bids, authority to negotiate with",
        }[call["kind"]]
        text = " ".join(filter(None, [call["title"], clause, call["supplier"], call.get("amount"), call.get("terms")]))
        passages.append(text)
        body += f"<p>{escape(text)}</p>"
    body += "</main>"
    if alter:
        body = alter(body)
    meeting["sha256"] = sha256(body.encode()).hexdigest()
    if review:
        meeting["review"] = highlights.fingerprint(meeting, passages)
    path = directory / "agencies/tpl/pages" / (meeting["sha256"] + ".html")
    path.write_text(body)
    return path


@pytest.fixture
def archive(tmp_path, monkeypatch):
    (tmp_path / "agencies/tpl/pages").mkdir(parents=True)
    meetings = highlights.meetings()
    documents = list(highlights.documents())
    assert len(documents) == len({url for url, _, _ in documents}) == 4
    assert all(role == "inline" and len(digest) == 64 for _, digest, role in documents)
    for meeting in meetings:
        stage(tmp_path, meeting)
    monkeypatch.setattr(highlights, "meetings", lambda: meetings)
    return tmp_path


def test_separate_meeting_results_bid_roles_and_gst(conn, archive):
    seed_buyers(conn)
    assert highlights.import_history(conn, archive) == COUNTS
    assert list(map(tuple, conn.execute("""
        SELECT supplier_name_raw, award_amount_numeric, lot, award_date
        FROM agency_award ORDER BY native_ref
    """))) == [
        ("Struct Con Construction", 384000, "Excluding GST", "1998-11-23"),
        ("Alpeza General Contracting Inc.", 594750.89, "Including GST", "1998-11-23"),
        ("National Cleaning Contractors Ltd.", None, None, "1999-12-06"),
        ("Stephen Teeple Architect Inc.", None, None, "1999-03-22"),
        ("Derbtile Construction Inc.", 419520, "Including GST", "1999-03-22"),
        ("Norr Limited Architects & Engineers", 200000, "Engagement ceiling", "1999-05-03"),
    ]
    assert list(map(tuple, conn.execute("""
        SELECT bidder_name_raw, bid_price, b.status, result_stage, s.status
        FROM agency_bid b JOIN agency_solicitation s USING (buyer_id, native_ref)
        ORDER BY bidder_name_raw
    """))) == [
        ("Derbtile Construction Inc.", None, "not_stated", "Lowest bidder", "awarded"),
        ("Xerox Canada Limited", None, "not_stated", "Bid evaluation, authority to negotiate", None),
    ]
    assert not conn.execute("""
        SELECT 1 FROM agency_award WHERE staff_report_url IS NOT NULL OR source <> 'tpl_highlights'
           OR report_url <> substr(native_ref,1,instr(native_ref,'#')-1)
    """).fetchone()
    assert not conn.execute("SELECT 1 FROM background_pdf").fetchone()
    assert not conn.execute("SELECT 1 FROM extraction_cache").fetchone()
    build_supplier_dimension(conn)
    backfill_from_extraction(conn, "tpl")
    before = conn.total_changes
    assert not any(highlights.import_history(conn, archive).values())
    assert conn.total_changes == before
    conn.execute("DELETE FROM agency_bid WHERE bidder_name_raw='Xerox Canada Limited'")
    assert highlights.import_history(conn, archive) == dict.fromkeys(COUNTS, 0) | {"agency_bid": 1}


@pytest.mark.parametrize("issue", [
    "missing", "truncated", "canonical", "heading", "changed wording", "date", "terms",
    "bid only", "supplier", "duplicate", "overlap", "existing result", "unexpected call",
])
def test_reject_changes_before_any_writes(conn, archive, issue):
    seed_buyers(conn)
    meeting = highlights.meetings()[-1]
    if issue in ("overlap", "existing result", "unexpected call"):
        highlights.import_history(conn, archive)
        conn.execute("DELETE FROM agency_bid WHERE bidder_name_raw='Xerox Canada Limited'")
        if issue == "overlap":
            conn.execute("UPDATE agency_award SET source='tpl_board' WHERE lot='Excluding GST'")
        elif issue == "existing result":
            conn.execute("UPDATE agency_award SET award_date=NULL WHERE lot='Excluding GST'")
        else:
            conn.execute("UPDATE agency_solicitation SET native_ref='other' WHERE status IS NULL")
    elif issue == "missing":
        stage(archive, meeting).unlink()
    elif issue == "truncated":
        stage(archive, meeting).write_bytes(b"<main>")
    elif issue == "canonical":
        stage(archive, meeting, alter=lambda doc: doc.replace("tpl.ca", "example.org"))
    elif issue == "heading":
        stage(archive, meeting, alter=lambda doc: doc.replace("December 6", "December 7"))
    elif issue == "changed wording":
        stage(archive, meeting, alter=lambda doc: doc.replace("awarded", "deferred"), review=False)
    elif issue == "date":
        meeting["date"] = "1999-12-07"
    elif issue == "terms":
        highlights.meetings()[0]["calls"][0]["terms"] = "Including GST"
    elif issue == "bid only":
        meeting["calls"][0]["kind"] = "award"
    elif issue == "supplier":
        meeting["calls"][1]["supplier"] = "Other"
    else:
        meeting["calls"].append(meeting["calls"][0])
    before = conn.total_changes
    with pytest.raises((ValueError, FileNotFoundError)):
        highlights.import_history(conn, archive)
    assert conn.total_changes == before


def test_highlights_cli_rolls_back_missing_evidence_and_links_suppliers(archive, monkeypatch, capsys):
    monkeypatch.setattr(config, "DATA_DIR", archive / "missing")
    monkeypatch.setattr(config, "DB_PATH", archive / "test.sqlite")
    args = ["import-reviewed", "tpl-highlights"]
    assert main(args) == 1
    assert "Reviewed import (tpl-highlights)" in capsys.readouterr().err
    with db.connect(config.DB_PATH) as conn:
        assert not conn.execute("SELECT 1 FROM buyer").fetchone()
    monkeypatch.setattr(config, "DATA_DIR", archive)
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out) == COUNTS
    with db.connect(config.DB_PATH) as conn:
        assert conn.execute("SELECT count(*) FROM supplier").fetchone()[0] == 7
        assert conn.execute("SELECT count(supplier_id) FROM agency_award").fetchone()[0] == 6
        assert conn.execute("SELECT count(supplier_id) FROM agency_bid").fetchone()[0] == 2

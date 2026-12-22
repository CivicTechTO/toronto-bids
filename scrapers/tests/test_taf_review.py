"""The Fund's selected providers and contract limits come from the finance schedules."""

import hashlib
import json

import pytest

from toronto_bids import cli, config
from toronto_bids.buyers import seed_buyers
from toronto_bids.export.document import build_export_document
from toronto_bids.models import PortalListing
from toronto_bids.store import db

BUYER = "the-atmospheric-fund"
URL = "https://taf.bonfirehub.ca/opportunities/97473"


@pytest.fixture
def archive(tmp_path, monkeypatch):
    from toronto_bids.sources import taf_review

    database = tmp_path / "bids.sqlite"
    monkeypatch.setattr(config, "DB_PATH", database)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    with db.connect(database) as conn:
        db.init_db(conn)
        buyer = seed_buyers(conn)[BUYER]
        db.upsert_row(conn, PortalListing(buyer, URL, native_ref="25Pr02", status="Awarded",
                                         result_notice="public_award", source="bonfire"), overwrite=False)
    folder = tmp_path / "agencies/taf"
    folder.mkdir(parents=True)
    for url in taf_review.REPORTS:
        content = ("%PDF-1.7\n" + url).encode()
        digest = hashlib.sha256(content).hexdigest()
        (folder / (digest + ".pdf")).write_bytes(content)
        monkeypatch.setitem(taf_review.REPORTS, url, digest)
    return folder


def _profile():
    with db.connect(config.DB_PATH) as conn:
        return next(b for b in build_export_document(conn)["buyers"] if b["slug"] == BUYER)


def test_limits_are_board_evidence_and_leave_the_opportunity_and_award_date_alone(archive, capsys):
    before = _profile()
    assert cli.main(["import-reviewed", "taf"]) == 0
    assert json.loads(capsys.readouterr().out) == {"agency_solicitation": 22, "agency_award": 23, "agency_bid": 0}
    profile = _profile()
    assert profile["portal_listings"] == before["portal_listings"]
    assert not profile["bids"] and not profile["bonfire_documents"]
    assert all(not call["portal_url"] for call in profile["solicitations"])
    awards = profile["awards"]
    assert len(awards) == 23
    assert all(a["source"] == "taf_review" and a["award_date"] is a["publication_date"] is None for a in awards)
    assert all(a["award_amount"].startswith("Up to ") and a["award_amount_numeric"] is None for a in awards)
    guide, = [a for a in awards if a["supplier_name_raw"] == "Buy Social Canada CCC Ltd."]
    assert guide["report_url"] == "https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-284265.pdf#page=2"
    assert guide["native_ref"] == guide["report_url"] + "&row=2"
    assert guide["award_amount"] == "Up to $63,025"
    assert guide["supplier_id"] is not None
    assert "excl. applicable taxes" in guide["lot"]
    plan = [a for a in awards if a["supplier_name_raw"].startswith("6893449 Canada")]
    assert {a["award_amount"] for a in plan} == {"Up to 132,604", "Up to $52,408.50"}
    assert len({a["native_ref"] for a in plan}) == 1
    assert len({a["report_url"] for a in plan}) == 2
    assert {a["award_amount"] for a in awards if a["supplier_name_raw"] == "Dunsky Energy + Climate Advisors"} == {
        "Up to $20,000 plus applicable taxes", "Up to $109,450 plus applicable taxes"
    }
    assert cli.main(["import-reviewed", "taf"]) == 0
    assert not any(json.loads(capsys.readouterr().out).values())
    assert _profile() == profile


def test_an_earlier_record_under_a_different_key_cannot_double_count_the_guide(archive, capsys):
    with db.connect(config.DB_PATH) as conn:
        buyer = conn.execute("SELECT id FROM buyer WHERE slug=?", (BUYER,)).fetchone()[0]
        conn.execute("""INSERT INTO agency_award (buyer_id,native_ref,supplier_name_raw,source,report_url)
                        VALUES (?,'25Pr02','Buy Social Canada','taf_review',?)""",
                     (buyer, "https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-284265.pdf#page=2"))
    before = _profile()
    assert cli.main(["import-reviewed", "taf"]) == 1
    assert "Conflicting" in capsys.readouterr().err
    assert _profile() == before


def test_prequalifications_count_products_once_and_remain_distinct_from_contracts(archive, capsys, monkeypatch):
    from toronto_bids.sources import taf_review

    for url in taf_review.ROSTERS:
        body = ("%PDF-1.7\n" + url).encode()
        digest = hashlib.sha256(body).hexdigest()
        (archive / (digest + ".pdf")).write_bytes(body)
        monkeypatch.setitem(taf_review.ROSTERS, url, digest)
    assert cli.main(["import-reviewed", "taf"]) == 0
    original = _profile()
    capsys.readouterr()
    args = ["import-reviewed", "taf-rosters"]
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out) == {"agency_solicitation": 3, "agency_bid": 16, "agency_award": 0}
    profile = _profile()
    assert profile["awards"] == original["awards"]
    assert profile["portal_listings"] == original["portal_listings"]
    calls = [c for c in profile["solicitations"] if c["source"] == "taf_rosters"]
    assert len(calls) == 3
    assert all(c["status"] is c["portal_url"] is None for c in calls)
    bids = profile["bids"]
    assert len(bids) == 16
    assert all(b["result_stage"] == "Prequalification passed" and b["bid_price"] is b["bid_price_numeric"] is None
               for b in bids)
    erfs = [b for b in bids if b["report_url"].endswith("/ERFS-Roster-1.pdf#page=1")]
    assert len(erfs) == 9
    assert "Synergy Engineers" in {b["bidder_name_raw"] for b in erfs}
    prior = [b for b in bids if b["report_url"].endswith("#page=15")]
    assert len(prior) == 3
    assert {b["lot"] for b in prior if b["bidder_name_raw"] == "Quantum Passivhaus"} == {
        "Non-Combustible Panel", "Wood-Framed Panel",
    }
    added = [b for b in bids if b["report_url"].endswith("backgroundfile-284307.pdf#page=4")]
    assert {(b["bidder_name_raw"], b["lot"]) for b in added} == {
        ("Primeline Windows and Doors", "Primewall"), ("Toketree Passive Homes", "SEED Panels"),
        ("Ennova Facades", "ENNVELOP"), ("UnitiWall", "UnitiWall High Performance Wall System"),
    }
    for collection in ("taf", "taf-rosters"):
        assert cli.main(["import-reviewed", collection]) == 0
        assert not any(json.loads(capsys.readouterr().out).values())
    assert _profile() == profile

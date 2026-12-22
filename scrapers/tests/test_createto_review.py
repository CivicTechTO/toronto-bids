"""Separate qualification teams, submitted designs, actual contracts and their buyers."""

from dataclasses import replace
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import AgencyBid, BackgroundPdf
from toronto_bids.sources import createto_review as review, trca_black_creek
from toronto_bids.store import db


@pytest.fixture
def ledger(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["createto"]
    for name, (url, _) in review.REPORTS.items():
        body = f"%PDF-1.7\n{url}".encode()
        path = tmp_path / "agencies/createto" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        monkeypatch.setitem(review.REPORTS, name, (url, hashlib.sha256(body).hexdigest()))
    for url in trca_black_creek.DOCUMENTS:
        body = f"%PDF-1.5\n{url}".encode()
        digest = hashlib.sha256(body).hexdigest()
        path = tmp_path / "agencies/trca" / (digest + ".pdf")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        monkeypatch.setitem(trca_black_creek.DOCUMENTS, url, digest)
        db.upsert_row(conn, BackgroundPdf(url, sha256=digest, kind="agency_board"), overwrite=False)
    for notice in review.notices(buyer):
        db.upsert_row(conn, replace(notice, result_notice=None, buyer_label=None), overwrite=False)
    for award in review.portal_awards(buyer):
        db.upsert_row(conn, award, overwrite=False)
    return tmp_path


def _proposals(conn, ref):
    return {name: stage for name, stage in conn.execute(
        "SELECT bidder_name_raw,result_stage FROM agency_bid WHERE native_ref=?", (ref,))}


def test_stage_and_design_team_boundaries_survive_replay(conn, ledger):
    assert _reviewed_collections()["createto"] == ("createto", review.import_history)
    expected = dict(agency_solicitation=3, agency_bid=26, agency_award=1)
    assert review.import_history(conn, ledger) == expected
    build_supplier_dimension(conn)
    ids = list(conn.execute("SELECT id,supplier_id FROM agency_bid ORDER BY id"))
    assert review.import_history(conn, ledger) == dict.fromkeys(expected, 0)
    assert list(conn.execute("SELECT id,supplier_id FROM agency_bid ORDER BY id")) == ids
    assert not conn.execute("SELECT 1 FROM agency_bid WHERE bid_price IS NOT NULL OR bid_price_numeric IS NOT NULL"
                            " OR status<>'not_stated' OR supplier_id IS NULL").fetchone()
    assert conn.execute("SELECT count(*) FROM portal_listing WHERE buyer_label IS NOT NULL").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM agency_award WHERE source='merx'").fetchone()[0] == 6
    submitted = {title: _proposals(conn, ref) for title, ref in conn.execute(
        "SELECT title,native_ref FROM agency_solicitation WHERE source='createto_review'")}
    ecc = next(names for title, names in submitted.items() if "Etobicoke" in title)
    qualified = _proposals(conn, review.ECC)
    assert len(qualified) == 5 and len(ecc) == 4
    assert qualified.keys() - ecc.keys() == {"Montgomery Sisam Architects | Adjaye Associates | OLIN"}
    assert all("qualification" in v for v in qualified.values())
    assert len([name for name, stage in ecc.items() if "selected design" in stage]) == 1
    stlc = next(names for title, names in submitted.items() if "Lawrence" in title)
    earlier = _proposals(conn, review.STLC)
    assert len(earlier) == len(stlc) == 5
    assert not any("LMN" in n for n in earlier)
    assert [n for n, stage in stlc.items() if "selected design" in stage] == [
        "Hariri Pontarini Architects | LMN Architects | Tawaw Architecture Collective | Smoke Architecture | SLA"]
    assert _proposals(conn, review.BLACK_CREEK) == {"Hariri Pontarini Architects": "Evaluated proposal"}
    assert conn.execute("SELECT report_url FROM agency_bid WHERE native_ref=?",
                        (review.BLACK_CREEK,)).fetchone()[0] == trca_black_creek.REPORT


def test_fort_york_winner_belongs_only_to_the_later_build_toronto_contract(conn, ledger):
    review.import_history(conn, ledger)
    winner, = conn.execute("SELECT * FROM agency_award WHERE source='createto_review'")
    assert winner["native_ref"] != review.FORT_YORK
    assert winner["report_url"].endswith("backgroundfile-99337.pdf")
    assert winner["supplier_name_raw"] == "Dufferin Construction"
    assert winner["award_amount"] is winner["award_date"] is None
    assert set(_proposals(conn, review.FORT_YORK)) == {"Dufferin Construction Co.", "EllisDon",
                                                      "Landmark Bridge Builders"}
    assert len(_proposals(conn, winner["native_ref"])) == 3
    assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE portal_url IS NOT NULL").fetchone()


@pytest.mark.parametrize("change", [
    "owner", "date", "reference", "result", "missing", "winner", "award", "pdf", "trca", "digest", "bid",
])
def test_conflicts_abort_before_any_write(conn, ledger, change):
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='createto'").fetchone()[0]
    if change == "owner":
        conn.execute("UPDATE portal_listing SET buyer_label='TPLC' WHERE portal_url=?", (review.BLACK_CREEK,))
    elif change == "date":
        conn.execute("UPDATE portal_listing SET closing_date='2014-11-18' WHERE portal_url=?", (review.FORT_YORK,))
    elif change == "reference":
        conn.execute("UPDATE portal_listing SET native_ref='Another RFSQ' WHERE portal_url=?", (review.ECC,))
    elif change == "result":
        conn.execute("UPDATE portal_listing SET result_notice='no_award' WHERE portal_url=?", (review.STLC,))
    elif change == "missing":
        conn.execute("DELETE FROM portal_listing WHERE portal_url=?", (review.ECC,))
    elif change == "winner":
        conn.execute("DELETE FROM agency_award WHERE native_ref=?", (review.BLACK_CREEK,))
    elif change == "award":
        conn.execute("UPDATE agency_award SET award_amount='$1' WHERE native_ref=?", (review.STLC,))
    elif change == "pdf":
        (ledger / "agencies/createto/stlc-final.pdf").write_bytes(b"changed")
    elif change == "trca":
        conn.execute("UPDATE background_pdf SET sha256='other' WHERE url=?", (trca_black_creek.REPORT,))
    elif change == "digest":
        digest = trca_black_creek.DOCUMENTS[trca_black_creek.REPORT]
        (ledger / "agencies/trca" / (digest + ".pdf")).write_bytes(b"changed")
    elif change == "bid":
        db.upsert_row(conn, AgencyBid(buyer, review.ECC, "New entrant", source="merx"), overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError):
        review.import_history(conn, ledger)
    assert conn.total_changes == before

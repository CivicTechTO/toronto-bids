"""Offline replay of the 2019 pooled City and TTC fuel procurement (#164, #382)."""

import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.export.document import build_export_document
from toronto_bids.models import Award, Solicitation
from toronto_bids.sources import joint_fuel as fuel
from toronto_bids.store import db


@pytest.fixture
def staged(conn, tmp_path, monkeypatch):
    seed_buyers(conn)
    db.upsert_row(conn, Solicitation(
        document_number="6907190145", odata_id="315265ee-34e3-4fff-97de-cc4d1e41331d",
        source="odata", division="Fleet Services", issue_date="2019-05-15",
        submission_deadline="2019-06-21", rfx_type="RFQ",
    ), overwrite=True)
    for amount in ("79200834.70", "219955.93", "16811.67", "28019.00",
                   "1467774.00", "452742.62", "131427.33"):
        db.upsert_row(conn, Award(
            document_number="6907190145", supplier_name_raw="Canada Clean Fuels Inc.",
            award_amount=amount, award_date="2020-01-01", source="odata",
        ), overwrite=True)
    conn.commit()
    # Substitute three short files for the exact reviewed PDFs in offline tests.
    for url, (kind, _) in fuel.REPORTS.items():
        body = b"%PDF-" + kind.encode()
        sha = hashlib.sha256(body).hexdigest()
        monkeypatch.setitem(fuel.REPORTS, url, (kind, sha))
        folder = "documents/city_bulk" if kind == "city_bulk" else "agencies/ttc_history/documents"
        path = tmp_path / folder / (sha + ".pdf")
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(body)
    monkeypatch.setattr(fuel, "_pdftotext", lambda path: "source text")
    return tmp_path


def test_joint_fuel_replay_keeps_buyers_and_values_separate(conn, staged):
    inserted = fuel.import_joint_fuel(conn, staged)
    assert inserted == {"bid": 4, "agency_solicitation": 1, "agency_bid": 4, "agency_award": 1}
    before = conn.total_changes
    assert fuel.import_joint_fuel(conn, staged) == dict.fromkeys(inserted, 0)
    assert conn.total_changes == before
    doc = build_export_document(conn)
    city, = doc["solicitations"]
    assert city["rfx_type"] == "RFQ" and len(city["awards"]) == 7
    assert [d["url"] for d in city["documents"]] == [fuel.CITY_REPORT]
    ttc = next(b for b in doc["buyers"] if b["slug"] == "toronto-transit-commission")
    assert len(ttc["solicitations"]) == 1
    for scope in (city, ttc):
        assert {b["bidder_name_raw"] for b in scope["bids"]} == {
            "Canada Clean Fuels Inc.", "Mansfield of Canada, ULC",
            "Suncor Energy Products Partnership", "4Refuel Canada LP",
        }
        assert all(b["bid_price"] is None for b in scope["bids"])
    assert all(b["report_url"] == fuel.TTC_REPORT for b in ttc["bids"])
    award, = ttc["awards"]
    assert (award["native_ref"], award["supplier_name_raw"], award["award_amount_numeric"],
            award["award_date"], award["report_url"]) == (
        "6907-19-0145", "Canada Clean Fuels Inc.", 632000000, "2019-11-12", fuel.TTC_DECISION,
    )
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("change", [
    "UPDATE solicitation SET odata_id='unrelated'",
    "UPDATE solicitation SET submission_deadline='2019-07-01'",
    "UPDATE award SET award_amount_numeric=0 WHERE id=1",
    "DELETE FROM award WHERE id=2",
    "INSERT INTO bid (document_number, bidder_name_raw, source) VALUES ('6907190145', 'Other', 'other')",
    "INSERT INTO agency_award (buyer_id, native_ref, supplier_name_raw, source) "
    "SELECT id, '6907-19-0145', 'Other', 'ttc_board' FROM buyer WHERE slug='toronto-transit-commission'",
])
def test_joint_fuel_refuses_changed_identity_or_conflicting_rows(conn, staged, change):
    conn.execute(change)
    before = conn.total_changes
    with pytest.raises(ValueError):
        fuel.import_joint_fuel(conn, staged)
    assert conn.total_changes == before


def test_changed_decision_cannot_create_partial_results(conn, staged):
    digest = fuel.REPORTS[fuel.TTC_DECISION][1]
    (staged / "agencies/ttc_history/documents" / (digest + ".pdf")).write_bytes(b"%PDF-other")
    before = conn.total_changes
    with pytest.raises(ValueError, match="hash"):
        fuel.import_joint_fuel(conn, staged)
    assert conn.total_changes == before


def test_conflicting_archive_reference_cannot_be_reassigned(conn, staged):
    kind, digest = fuel.REPORTS[fuel.CITY_REPORT]
    conn.execute(
        "INSERT INTO background_pdf (url, kind, sha256, document_number, reference) "
        "VALUES (?, ?, ?, '6907190145', '2019.GL9.99')",
        (fuel.CITY_REPORT, kind, digest),
    )
    before = conn.total_changes
    with pytest.raises(ValueError, match="Conflicting fuel report"):
        fuel.import_joint_fuel(conn, staged)
    assert conn.total_changes == before

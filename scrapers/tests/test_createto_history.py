"""CreateTO issued the competition. Only the project with an agency contract adds an award."""

import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import (
    AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf, NonCompetitive, PortalListing,
)
from toronto_bids.sources import createto_history as review
from toronto_bids.store import db

_PREFAB = ("https://www.merx.com/buildtorontotplc/solicitations/"
           "Prefabricated-Modular-Housing-Manufacturer-Services/0000181561")
_DOCK = ("https://www.merx.com/buildtorontotplc/solicitations/"
         "12-Leslie-Slip-Lookout-Park-Tender-P1-Dock-wall-Enviro-Remediation-and-Demo/0000197931")
_LES = ("https://www.waterfrontoronto.ca/sites/default/files/documents/"
        "jan-27-2021-wdrp-1-leslie-street-lookout---issues-identification.pdf#page=2")
_RFP = "RFP #2020-053"


@pytest.fixture
def ledger(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["createto"]
    folder = tmp_path / "agencies/createto"
    folder.mkdir(parents=True)
    for name, (url, _) in review.REPORTS.items():
        body = url.encode()
        (folder / name).write_bytes(body)
        monkeypatch.setitem(review.REPORTS, name, (url, hashlib.sha256(body).hexdigest()))
    for item in [
        PortalListing(buyer, _PREFAB, "RFSQ#2020-025", "Prefabricated Modular Housing Manufacturer Services",
                      "Closed", "2020-08-14", "2020-09-25", "merx", result_notice="no_result_tabs"),
        PortalListing(buyer, _DOCK, "RFP#2021-023", "12 Leslie Slip Lookout Park Tender P1", source="merx"),
        AgencyAward(buyer, _DOCK, "The Cannington Group Inc.", "Undisclosed",
                    award_date="2021-08-03", source="merx"),
        NonCompetitive("2020-053", "NRB INC", "Emergency", "16984772.25", "2021-08-16", source="odata"),
    ]:
        db.upsert_row(conn, item, overwrite=False)
    return tmp_path


def test_two_competitions_preserve_proposal_and_payment_boundaries(conn, ledger):
    build_supplier_dimension(conn)
    keep = ("SELECT * FROM portal_listing", "SELECT * FROM agency_award WHERE source='merx'",
            "SELECT * FROM noncompetitive")
    before = [list(conn.execute(query)) for query in keep]
    expected = dict(agency_solicitation=2, agency_bid=2, agency_award=1)
    assert review.import_history(conn, ledger) == expected
    build_supplier_dimension(conn)
    calls = {r["native_ref"]: r for r in conn.execute("SELECT * FROM agency_solicitation")}
    assert set(calls) == {_LES, _RFP}
    assert all(r["portal_url"] is None and r["source"] == "createto_history" for r in calls.values())
    assert calls[_LES]["posted_date"] is calls[_LES]["closing_date"] is None
    assert calls[_RFP]["posted_date"] == "2020-11-10" and calls[_RFP]["closing_date"] == "2020-12-04"
    assert "CreateTO for the City of Toronto" in calls[_RFP]["title"]
    bids = {r["native_ref"]: r for r in conn.execute("SELECT * FROM agency_bid")}
    assert set(bids) == {_LES, _RFP}
    assert bids[_RFP]["bidder_name_raw"] == "NRB Modular Solutions"
    assert bids[_RFP]["report_url"].endswith("modular-housing-initiative/#accordion-background-resources")
    assert bids[_LES]["bidder_name_raw"] == "Claude Cormier + Associés | gh3 | ARUP"
    assert bids[_LES]["report_url"] == _LES
    assert all(r["bid_price"] is r["bid_price_numeric"] is None for r in bids.values())
    assert all(r["supplier_id"] is not None and r["status"] == "not_stated" for r in bids.values())
    award, = conn.execute("SELECT * FROM agency_award WHERE source='createto_history'")
    assert (award["native_ref"], award["supplier_name_raw"]) == (_LES, "Claude Cormier + Associés")
    assert award["report_url"].endswith("leslie-lookout-park-indigenous-design-brief.pdf#page=5")
    assert award["award_date"] is award["award_amount"] is award["award_amount_numeric"] is None
    assert [list(conn.execute(query)) for query in keep] == before
    changes = conn.total_changes
    assert review.import_history(conn, ledger) == dict.fromkeys(expected, 0)
    assert conn.total_changes == changes


@pytest.mark.parametrize("change", [
    "pdf", "html", "receipt", "city_award", "number_alias", "portal", "rekeyed", "different_team", "different_call",
])
def test_conflicts_are_rejected_before_any_additions(conn, ledger, change):
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='createto'").fetchone()[0]
    if change in {"pdf", "html"}:
        name = "modular-audit.pdf" if change == "pdf" else "modular-housing.html"
        (ledger / "agencies/createto" / name).write_bytes(b"changed")
    else:
        if change == "receipt":
            record = BackgroundPdf(review.REPORTS["leslie-award.pdf"][0], kind="bgrd", sha256="other")
        elif change == "city_award":
            record = AgencyAward(buyer, _RFP, "NRB Inc.", "$14,610,560", source="other")
        elif change == "number_alias":
            record = AgencySolicitation(buyer, "RFP#2020-053", source="other")
        elif change == "portal":
            record = PortalListing(buyer, "https://example.org/competing", "2020-053", source="merx")
        elif change == "rekeyed":
            record = AgencyBid(buyer, _PREFAB, "NRB Modular Solutions", source="createto_history")
        elif change == "different_team":
            record = AgencyBid(buyer, _LES, "gh3", source="other")
        else:
            record = AgencyAward(buyer, _DOCK, "Claude Cormier + Associés", report_url=_LES, source="other")
        db.upsert_row(conn, record, overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError):
        review.import_history(conn, ledger)
    assert conn.total_changes == before


@pytest.mark.parametrize(("number", "title"), [
    ("RFP#2020-053.", "Modular housing"),
    (None, "RFP#2020-053 – Modular Housing Initiative"),
    (None, "12 Leslie Street – Leslie Slip Lookout Park Design Competition"),
])
def test_portal_with_incomplete_reference_requires_review(conn, ledger, number, title):
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='createto'").fetchone()[0]
    notice = PortalListing(buyer, "https://example.org/new", number, title, source="merx")
    db.upsert_row(conn, notice, overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError, match="portal_listing"):
        review.import_history(conn, ledger)
    assert conn.total_changes == before

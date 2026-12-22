"""The TPLC fee schedules identify competitive purchases, with expenses grouped by vendor."""

import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import AgencyAward, AgencyBid, BackgroundPdf, PortalListing
from toronto_bids.sources import tplc_history
from toronto_bids.store import db

_REPORT = "https://www.toronto.ca/legdocs/mmis/2013/cc/bgrd/backgroundfile-59488.pdf"
_LEGACY = "https://www.merx.com/public/supplier/interception/view-notice/879609928"


@pytest.fixture
def archive(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["createto"]
    file = tmp_path / "agencies/createto/tplc-2011.pdf"
    file.parent.mkdir(parents=True)
    file.write_bytes(b"Reviewed Appendix B")
    monkeypatch.setattr(tplc_history, "SHA256", hashlib.sha256(file.read_bytes()).hexdigest())
    notice = PortalListing(buyer, _LEGACY, "RFSQ 2015-005", "Professional Environmental Services",
                           "Closed", "2015-09-09", "2015-09-30", "merx", result_notice="legacy_gated")
    db.upsert_row(conn, notice, overwrite=False)
    return tmp_path


def test_ten_invoices_identify_five_competitive_purchases(conn, archive):
    original = list(conn.execute("SELECT * FROM portal_listing"))
    counts = {"agency_solicitation": 5, "agency_bid": 0, "agency_award": 5}
    assert tplc_history.import_history(conn, archive) == counts
    build_supplier_dimension(conn)
    rows = list(conn.execute("""
        SELECT a.*, s.title, s.posted_date, s.closing_date, s.portal_url FROM agency_award a
        JOIN agency_solicitation s USING (buyer_id, native_ref) JOIN buyer b ON a.buyer_id=b.id
        WHERE b.slug='createto' AND s.source='tplc_history' AND a.source=s.source
        ORDER BY a.native_ref
    """))
    assert [r["supplier_name_raw"] for r in rows] == [
        "Vertex Environmental Inc.", "Golder Associates", "AMEC Earth & Environmental",
        "Conestoga-Rovers Associates", "Furcon Environmental",
    ]
    assert [r["report_url"] for r in rows] == [_REPORT + "#page=7"] * 3 + [_REPORT + "#page=8"] * 2
    assert [r["native_ref"] for r in rows] == [
        _REPORT + "#page=7&row=1", _REPORT + "#page=7&row=7", _REPORT + "#page=7&row=9",
        _REPORT + "#page=8&row=2", _REPORT + "#page=8&row=4",
    ]
    assert all(r["title"].startswith("Toronto Port Lands Company") for r in rows)
    assert "51 Commissioners" in rows[0]["title"] and "275 Unwin" in rows[3]["title"]
    assert "survey" in rows[2]["title"] and "abatement" in rows[4]["title"]
    assert "800 Commissioners" not in rows[4]["title"]
    for row in rows:
        assert row["supplier_id"] and not row["value_confidential"]
        assert row["award_amount"] is row["award_amount_numeric"] is row["award_date"] is None
        assert row["posted_date"] is row["closing_date"] is row["portal_url"] is None
    assert not list(conn.execute("SELECT * FROM agency_bid"))
    assert list(conn.execute("SELECT * FROM portal_listing")) == original
    before = conn.total_changes
    assert tplc_history.import_history(conn, archive) == dict.fromkeys(counts, 0)
    assert conn.total_changes == before


@pytest.mark.parametrize("change", ["file", "receipt", "invoice", "bid", "different_key", "reused_source", "portal"])
def test_changed_or_duplicate_evidence_cannot_add_any_rows(conn, archive, change):
    buyer = conn.execute("SELECT id FROM buyer WHERE slug='createto'").fetchone()[0]
    ref = _REPORT + "#page=8&row=4"
    if change == "file":
        (archive / "agencies/createto/tplc-2011.pdf").write_bytes(b"Revised report")
    else:
        if change == "receipt":
            record = BackgroundPdf(_REPORT, kind="bgrd", sha256="different")
        elif change == "invoice":
            record = AgencyAward(buyer, ref, "Furcon Environmental", "$3,850", source="tplc_history")
        elif change == "bid":
            record = AgencyBid(buyer, ref, "Furcon Environmental", source="other")
        elif change == "different_key":
            record = AgencyAward(buyer, _LEGACY, "Golder Associates", staff_report_url=_REPORT + "#page=7",
                                 source="other")
        elif change == "reused_source":
            record = AgencyAward(buyer, _LEGACY, "Golder Associates", source="tplc_history")
        else:
            record = PortalListing(buyer, "https://example.org/competing", ref, source="merx")
        db.upsert_row(conn, record, overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError):
        tplc_history.import_history(conn, archive)
    assert conn.total_changes == before

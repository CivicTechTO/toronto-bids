"""Separate TPASC Board evidence from the outcomes of MERX notices."""

import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf, PortalListing
from toronto_bids.sources import tpasc_review as review
from toronto_bids.store import db

_CITY = "https://www.toronto.ca/legdocs/mmis/"
_FIRST = _CITY + "2015/ex/bgrd/backgroundfile-81552.pdf#page=4"
_OPTION = _CITY + "2019/ex/bgrd/backgroundfile-134809.pdf#page=4"
_LATER = _CITY + "2025/ex/bgrd/backgroundfile-257050.pdf#page=2"
_PARKING = _CITY + "2026/ex/bgrd/backgroundfile-289439.pdf#page=6"


@pytest.fixture
def ledger(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["toronto-pan-am-sports-centre"]
    folder = tmp_path / "agencies/tpasc"
    folder.mkdir(parents=True)
    for url in review.REPORTS:
        body = ("%PDF-1.7\n" + url).encode()
        digest = hashlib.sha256(body).hexdigest()
        (folder / (digest + ".pdf")).write_bytes(body)
        monkeypatch.setitem(review.REPORTS, url, digest)
    notice = PortalListing(
        buyer, "https://www.merx.com/public/supplier/interception/view-notice/879547621",
        "060714", "Cleaning Services and Supplies Request for Proposal", "Closed",
        "2014-06-06", "2014-06-20", "merx", result_notice="legacy_gated",
    )
    db.upsert_row(conn, notice, overwrite=False)
    return tmp_path


def test_board_awards_keep_their_terms_and_leave_merx_alone(conn, ledger):
    original = list(conn.execute("SELECT * FROM portal_listing"))
    expected = dict(agency_solicitation=3, agency_bid=0, agency_award=4)
    assert review.import_history(conn, ledger) == expected
    calls = list(conn.execute("SELECT * FROM agency_solicitation ORDER BY native_ref"))
    assert [r["native_ref"] for r in calls] == [_FIRST, _LATER, _PARKING]
    assert all(r["status"] == "awarded" and r["source"] == "tpasc_review" for r in calls)
    assert all(r["posted_date"] is r["closing_date"] is r["portal_url"] is None for r in calls)
    build_supplier_dimension(conn)
    awards = list(conn.execute("SELECT * FROM agency_award ORDER BY report_url"))
    assert [(r["native_ref"], r["report_url"], r["award_date"], r["lot"]) for r in awards] == [
        (_FIRST, _FIRST, "2014-11-10", "Initial term, fiscal years 2014–2018"),
        (_FIRST, _OPTION, "2019-03-14", "Option exercised, fiscal years 2019–2023"),
        (_LATER, _LATER, None, "Extension after 2024 RFQ, fiscal years 2024–2028"),
        (_PARKING, _PARKING, None, "Original term, November 1, 2023 to October 31, 2028"),
    ]
    assert [r["supplier_name_raw"] for r in awards] == ["Welch LLP"] * 3 + ["LocoMobi World"]
    assert len({r["supplier_id"] for r in awards}) == 2
    assert all(r["supplier_id"] is not None and r["source"] == "tpasc_review" for r in awards)
    assert all(r["award_amount"] is r["award_amount_numeric"] is r["publication_date"] is None for r in awards)
    assert not conn.execute("SELECT 1 FROM agency_bid").fetchone()
    assert conn.execute("SELECT count(*) FROM background_pdf WHERE kind='tpasc_review'").fetchone()[0] == 5
    before = conn.total_changes
    assert review.import_history(conn, ledger) == dict.fromkeys(expected, 0)
    assert conn.total_changes == before
    assert list(conn.execute("SELECT * FROM portal_listing")) == original


def test_parking_award_does_not_resolve_either_merx_notice(conn, ledger):
    buyer = conn.execute("SELECT buyer_id FROM portal_listing").fetchone()[0]
    for ref, number in (("02/09/2022", "0000217577"), ("TPASCRFP01-parking system", "0000318504")):
        db.upsert_row(conn, PortalListing(
            buyer, "https://www.merx.com/" + number, ref, "Parking Management System", "Closed",
            source="merx", result_notice="no_result_tabs",
        ), overwrite=False)
    before = list(conn.execute("SELECT * FROM portal_listing ORDER BY id"))
    review.import_history(conn, ledger)
    assert list(conn.execute("SELECT * FROM portal_listing ORDER BY id")) == before
    assert not conn.execute("SELECT 1 FROM agency_award WHERE award_amount IS NOT NULL").fetchone()
    assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE portal_url IS NOT NULL").fetchone()
    assert not conn.execute("SELECT 1 FROM agency_award WHERE source = 'merx'").fetchone()


@pytest.mark.parametrize("variant", [
    "title", "new_bid", "award", "option_as_call", "repeated_overview", "moved_award", "rekeyed_review",
    "parking_penalty", "parking_reissue",
])
def test_preflight_rejects_conflicting_or_duplicated_board_facts(conn, ledger, variant):
    buyer = conn.execute("SELECT buyer_id FROM portal_listing").fetchone()[0]
    if variant == "parking_penalty":
        conflict = AgencyAward(buyer, _PARKING, "LocoMobi World", "$38,750", source="tpasc_review")
    elif variant == "parking_reissue":
        conflict = AgencyAward(buyer, "0000318504", "LocoMobi World", report_url=_PARKING, source="merx")
    elif variant == "title":
        conflict = AgencySolicitation(buyer, _FIRST, "Different call", source="other")
    elif variant == "new_bid":
        conflict = AgencyBid(buyer, _LATER, "Welch LLP", source="other")
    elif variant == "award":
        conflict = AgencyAward(buyer, _FIRST, "Welch LLP", "$1", source="other")
    elif variant == "option_as_call":
        conflict = AgencySolicitation(buyer, _OPTION, "Audit RFQ, 2019", source="other")
    elif variant == "repeated_overview":
        repeated = _CITY + "2026/ex/bgrd/backgroundfile-289440.pdf#page=2"
        conflict = AgencyAward(buyer, repeated, "Welch LLP", source="other")
    elif variant == "moved_award":
        conflict = AgencyAward(buyer, "other-key", "Welch LLP", report_url=_LATER, source="other")
    else:
        conflict = AgencySolicitation(buyer, "other-key", "Audit RFQ, 2014", source="tpasc_review")
    db.upsert_row(conn, conflict, overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError, match="Conflicting"):
        review.import_history(conn, ledger)
    assert conn.total_changes == before


@pytest.mark.parametrize("change", ["bytes", "missing", "hash", "kind", "error", "document_number"])
@pytest.mark.parametrize("url", [_PARKING.split("#")[0], _CITY + "2026/ex/bgrd/backgroundfile-289440.pdf"])
def test_every_source_and_receipt_is_checked_before_writing(conn, ledger, change, url):
    digest = review.REPORTS[url]
    path = ledger / "agencies/tpasc" / (digest + ".pdf")
    if change == "missing":
        path.unlink()
    elif change == "bytes":
        path.write_bytes(b"%PDF-1.7 altered")
    else:
        receipt = BackgroundPdf(
            url, kind="another_source" if change == "kind" else "tpasc_review",
            sha256="other" if change == "hash" else digest,
            document_number="another-call" if change == "document_number" else None,
        )
        db.upsert_row(conn, receipt, overwrite=False)
        if change == "error":
            conn.execute("UPDATE background_pdf SET http_status=404 WHERE url=?", (url,))
    before = conn.total_changes
    with pytest.raises(FileNotFoundError if change == "missing" else ValueError):
        review.import_history(conn, ledger)
    assert conn.total_changes == before


_FOOD = "https://tpasc.ca/sites/default/files/resources/tpasc_f14_annual_report_final.pdf"


def stage_annual_report(ledger, monkeypatch):
    body = b"%PDF-1.7\nTPASC annual report"
    digest = hashlib.sha256(body).hexdigest()
    path = ledger / "agencies/tpasc" / (digest + ".pdf")
    path.write_bytes(body)
    assert review.ANNUAL_REPORT == {_FOOD: "9a98e85e2c11bdd51e8e64402e1491ac7b531c38a7de79ea81a8d110669f8322"}
    monkeypatch.setitem(review.ANNUAL_REPORT, _FOOD, digest)
    return path


@pytest.mark.parametrize("upgrade", [True, False])
def test_aramark_agreement_is_independent_of_merx_calls_and_retail_tenancy(conn, ledger, monkeypatch, upgrade):
    before = list(conn.execute("SELECT * FROM portal_listing"))
    if upgrade:
        review.import_history(conn, ledger)
        build_supplier_dimension(conn)
    old = list(conn.execute("SELECT * FROM agency_award ORDER BY id"))
    path = stage_annual_report(ledger, monkeypatch)
    assert review.import_history(conn, ledger) == {
        "agency_solicitation": 1 if upgrade else 4, "agency_bid": 0, "agency_award": 1 if upgrade else 5,
    }
    build_supplier_dimension(conn)
    call, = conn.execute("SELECT * FROM agency_solicitation WHERE native_ref=?", (_FOOD + "#page=17",))
    assert call["title"] == "Food and beverage agency of record"
    assert call["status"] == "awarded" and call["source"] == "tpasc_review"
    assert call["posted_date"] is call["closing_date"] is call["portal_url"] is None
    award, = conn.execute("SELECT * FROM agency_award WHERE native_ref=?", (call["native_ref"],))
    assert award["supplier_name_raw"] == "Aramark" and award["supplier_id"]
    assert award["report_url"] == call["native_ref"] and award["source"] == "tpasc_review"
    assert award["award_amount"] is award["award_amount_numeric"] is award["award_date"] is None
    assert award["publication_date"] is None and not award["lot"]
    assert not conn.execute("SELECT 1 FROM agency_bid").fetchone()
    assert not conn.execute("SELECT 1 FROM agency_award WHERE supplier_name_raw LIKE '%Team Aquatics%'").fetchone()
    assert before == list(conn.execute("SELECT * FROM portal_listing"))
    assert old == list(conn.execute("SELECT * FROM agency_award ORDER BY id LIMIT ?", (len(old),)))
    changes = conn.total_changes
    assert not any(review.import_history(conn, ledger).values())
    path.rename(ledger / "unavailable.pdf")
    with pytest.raises(FileNotFoundError):
        review.import_history(conn, ledger)
    assert conn.total_changes == changes


@pytest.mark.parametrize("mistake", ["different_bytes", "licence_date", "merx_link", "retail", "bid", "report_kind"])
def test_annual_report_does_not_support_conflicting_or_inferred_facts(conn, ledger, monkeypatch, mistake):
    path = stage_annual_report(ledger, monkeypatch)
    buyer = conn.execute("SELECT buyer_id FROM portal_listing").fetchone()[0]
    ref = _FOOD + "#page=17"
    if mistake == "different_bytes":
        path.write_bytes(b"%PDF-1.7\nOther year")
    else:
        conflict = {
            "licence_date": AgencyAward(buyer, ref, "Aramark", report_url=ref, award_date="2014-10-29", source="tpasc_review"),
            "merx_link": AgencyAward(buyer, "060714", "Aramark", report_url=ref, source="merx"),
            "retail": AgencyAward(buyer, ref, "Team Aquatics", report_url=ref, source="tpasc_review"),
            "bid": AgencyBid(buyer, ref, "Aramark", source="merx"),
            "report_kind": BackgroundPdf(_FOOD, kind="other", sha256=path.stem),
        }[mistake]
        db.upsert_row(conn, conflict, overwrite=False)
    changes = conn.total_changes
    with pytest.raises(ValueError):
        review.import_history(conn, ledger)
    assert conn.total_changes == changes

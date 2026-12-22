"""Paired staff reports, signed approvals and annual schedule recaps."""

import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation, BackgroundPdf
from toronto_bids.sources import trca_office, trca_tenders as review
from toronto_bids.store import db

_URL = review._URLS
_DON = "10040463"
_LOTS = ("10037330", "10037422", "10037331", "10037333")
_METRIC = "Metric Contracting Services Corporation"
_KAPP = "KAPP Infrastructure Inc."
_RUTHERFORD = "Rutherford Contracting Ltd."


def _claim(ref, board=False):
    name, price = review._AWARDS[ref]
    day = "2024-04-05" if ref == _DON else "2022-05-06"
    return {"reference": ref, "title": "Access Upgrades - Lower Don Trail Phase 4" if ref == _DON else "Revetment",
            "decision_date": review._date(ref) if board else day,
            "awards": [{"supplier_name": name, "amount_raw": price}]}


def _input(doc):
    if doc in (16296, 16359):
        report = dict(
            _claim(_DON), reference="RFP No. 10040463", posted_date="2023-12-11", closed_date="2024-01-22",
            prequalified=[_KAPP, _METRIC, _RUTHERFORD], declared_submissions=1,
            bids=[{"supplier_name": "Metric", "status": "compliant", "amount_raw": "$996,393"},
                  {"supplier_name": "KAPP", "status": "no_bid"}],
        )
        return [report] if doc == 16296 else [_claim(_DON), {}, report, {"bids": [{"supplier_name": "Other"}]}]
    if doc == 16358:
        return [_claim(_DON)]
    if doc == 16443:
        return [{}, _claim(_DON, board=True)]
    if doc in (10689, 10725):
        reports = []
        for ref in _LOTS:
            bids = [{"supplier_name": name, "amount_raw": price, "status": "compliant"}
                    for name, price in review._FEES[ref]]
            if doc == 10689:
                bids.append({"supplier_name": "CDR Young's Aggregates Inc.", "status": "disqualified"})
            reports.append(dict(_claim(ref), bids=bids, posted_date="2022-02-23", closed_date="2022-03-30"))
        committee = [dict(_claim(ref), reference="RFT No. " + ref) for ref in _LOTS]
        return reports if doc == 10689 else committee + [{}, {}, {}] + reports
    if doc == 10947:
        return [{}] + [_claim(ref, board=True) for ref in _LOTS]
    if doc in review._REPEATS:
        slot, title, costs = review._REPEATS[doc]
        claims = [{"supplier_name": review._AWARDS[ref][0], "amount_raw": price} for ref, price in costs.items()]
        contracts = [{} for _ in range(slot)]
        contracts[-1] = {"title": title, "awards": claims}
        if doc == 14383:
            contracts[-1]["reference"] = review._MIXED
            claims.extend([{"supplier_name": "Hobden Construction Company Ltd.", "amount_raw": "$2,073,169.27"},
                           {"supplier_name": "DILISADO ENTERPRISES", "amount_raw": "$465,000.00"}])
        if doc == 14223:
            for index, _, name, _, price in trca_office._claims(doc):
                contracts[index - 1] = {"awards": [{"supplier_name": name, "amount_raw": price}]}
        return contracts
    return []


def _stage(conn, *docs):
    for doc in docs:
        digest = review._DIGESTS[doc]
        kind = "trca_minutes" if doc == 10958 else "agency_board"
        db.upsert_row(conn, BackgroundPdf(_URL[doc], kind=kind, sha256=digest), overwrite=False)
        if contracts := _input(doc):
            db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))


def _rows(conn, query):
    return list(map(tuple, conn.execute(query)))


def _pending(conn, *docs):
    for doc in docs:
        conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (_URL[doc],))


def test_don_rfsq_applicants_and_explicit_no_bids_are_separate_from_the_one_proposal(conn):
    seed_buyers(conn)
    _stage(conn, 16296, 16358, 16359, 16443)
    before = _rows(conn, "SELECT * FROM extraction_cache")
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert _rows(conn, "SELECT native_ref,posted_date,closing_date FROM agency_solicitation "
                           "WHERE closing_date IS NOT NULL ORDER BY posted_date") == [
            (_URL[16296], "2023-10-20", "2023-11-07"), (_DON, "2023-12-11", "2024-01-22")]
        assert set(_rows(conn, "SELECT native_ref,bidder_name_raw,status,result_stage,bid_price FROM agency_bid")) == {
            *[(_URL[16296], name, None, "prequalification", None) for name in (_METRIC, _KAPP, _RUTHERFORD)],
            (_DON, _METRIC, "compliant", "RFP", None), (_DON, _KAPP, "no_bid", "RFP", None),
            (_DON, _RUTHERFORD, "no_bid", "RFP", None), (_URL[16359] + "#4", "Other", None, None, None),
        }
        assert _rows(conn, "SELECT supplier_name_raw,award_amount,award_date,report_url,staff_report_url "
                           "FROM agency_award") == [(_METRIC, "$996,393", "2024-04-19", _URL[16443], _URL[16296])]
        assert before == _rows(conn, "SELECT * FROM extraction_cache")
    _pending(conn, 16443)
    backfill_from_extraction(conn, "trca")
    assert not _rows(conn, "SELECT * FROM agency_award")
    assert not _rows(conn, "SELECT * FROM agency_solicitation WHERE status='awarded'")
    assert len(_rows(conn, "SELECT * FROM agency_bid")) == 7


def test_lot_counts_voted_amounts_and_only_the_reviewed_schedule_repeats(conn):
    buyer = seed_buyers(conn)["trca"]
    _stage(conn, 10689, 10725, 10947, 10958, 14222, 14223, 14383, 16646, 16697)
    for doc in (14223, 16646, 16697):
        slot, title, _ = review._REPEATS[doc]
        db.upsert_row(conn, AgencySolicitation(buyer, f"{_URL[doc]}#{slot}", title, source="trca_board"),
                      overwrite=False)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert dict(_rows(conn, "SELECT native_ref,COUNT(*) FROM agency_bid GROUP BY native_ref")) == {
            "10037330": 4, "10037422": 2, "10037331": 2, "10037333": 5,
        }
        assert _rows(conn, "SELECT bidder_name_raw,bid_price FROM agency_bid WHERE status='disqualified'") == [
            ("CDR Young's Aggregates Inc.", None)] * 4
        assert dict(_rows(conn, "SELECT native_ref,award_amount FROM agency_award WHERE award_date='2022-05-20'")) == {
            "10037330": "$548,415", "10037422": "$426,190", "10037331": "$233,708", "10037333": "$199,327",
        }
        assert _rows(conn, "SELECT report_url,staff_report_url FROM agency_award WHERE award_date IS NOT NULL") == [
            (_URL[10947], _URL[10689])] * 4
        assert set(_rows(conn, "SELECT supplier_name_raw FROM agency_award WHERE award_date IS NULL")) == {
            ("Hobden Construction Company Ltd.",), ("DILISADO ENTERPRISES",)}
        assert len(_rows(conn, "SELECT * FROM agency_solicitation")) == 5
    _pending(conn, 10947)
    backfill_from_extraction(conn, "trca")
    assert _rows(conn, "SELECT report_url FROM agency_award WHERE award_date IS NOT NULL") == [(_URL[10958],)] * 4
    _pending(conn, 10958)
    backfill_from_extraction(conn, "trca")
    assert not _rows(conn, "SELECT * FROM agency_award WHERE award_date IS NOT NULL")
    assert _rows(conn, "SELECT native_ref FROM agency_solicitation WHERE status='awarded'") == [(review._MIXED.upper(),)]
    assert len(_rows(conn, "SELECT * FROM agency_bid")) == 13
    assert len(_rows(conn, "SELECT * FROM agency_award")) == 4  # Independent annual summary remains.


@pytest.mark.parametrize("pending", [10689, 10725, 14223, 14383, 16296, 16358, 16359, 16646, 16697])
def test_pending_reports_never_duplicate_fallback_claims(conn, pending):
    seed_buyers(conn)
    _stage(conn, *review._DIGESTS)

    def replay():
        backfill_from_extraction(conn, "trca")
        return (
            set(_rows(conn, "SELECT native_ref,bidder_name_raw,bid_price,status,result_stage,report_url FROM agency_bid")),
            set(_rows(conn, "SELECT native_ref,supplier_name_raw,award_amount,award_date,report_url,staff_report_url "
                            "FROM agency_award")),
        )

    before = replay()
    _pending(conn, pending)
    assert before == replay() == replay()


@pytest.mark.parametrize("signed", [True, False])
def test_first_upgrade_pending_staff_and_recaps_require_exact_old_and_replacement_claims(conn, signed):
    buyer = seed_buyers(conn)["trca"]
    _stage(conn, *review._DIGESTS)
    _pending(conn, 10689, 16296, 14223, 16646, 16697)
    if signed:
        _pending(conn, 14383)
    else:
        _pending(conn, 10947, 10958)

    def prior(item):
        db.upsert_row(conn, item, overwrite=False)

    source = "trca_board"
    prior(AgencyBid(buyer, _DON, "Metric", "$996,393", _URL[16296], source, status="compliant"))
    prior(AgencyBid(buyer, _DON, "KAPP", None, _URL[16296], source, status="no_bid"))
    prior(AgencyAward(buyer, "10037330", "Glenn Windrem Trucking", "$548,415", award_date="2022-05-06",
                      report_url=_URL[10689], source=source))
    for doc, (slot, title, costs) in review._REPEATS.items():
        ref = review._MIXED.upper() if doc == 14383 else f"{_URL[doc]}#{slot}"
        prior(AgencySolicitation(buyer, ref, title, source=source))
        for lot, price in costs.items():
            prior(AgencyAward(buyer, ref, review._AWARDS[lot][0], price, report_url=_URL[doc], source=source))
    # A different observation from the same pending source must survive.
    if signed:
        prior(AgencyAward(buyer, review._MIXED.upper(), "Glenn Windrem Trucking", "$548,416.00",
                          report_url=_URL[14383], source=source))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert set(_rows(conn, "SELECT bidder_name_raw,report_url FROM agency_bid WHERE native_ref='10040463'")) == {
            (_METRIC, _URL[16359]), (_RUTHERFORD, _URL[16359]), (_KAPP, _URL[16359]),
        }
        assert _rows(conn, "SELECT award_date,report_url,staff_report_url FROM agency_award "
                           "WHERE native_ref='10037330'") == (
            [("2022-05-20", _URL[10947], _URL[10725])] if signed else [])
        if signed:
            assert _rows(conn, "SELECT award_amount FROM agency_award WHERE award_date IS NULL") == [("$548,416.00",)]
        else:
            assert _rows(conn, "SELECT report_url FROM agency_award WHERE award_date IS NULL") == [(_URL[14383],)] * 4
        assert not _rows(conn, "SELECT * FROM agency_solicitation WHERE native_ref LIKE '%#85' "
                               "OR native_ref LIKE '%#98'")


def test_pending_original_without_verified_staff_replacement_does_not_erase_earlier_evidence(conn):
    buyer = seed_buyers(conn)["trca"]
    _stage(conn, 16296, 16443)
    _pending(conn, 16296)
    prior = AgencyBid(buyer, _DON, "KAPP", None, _URL[16296], "trca_board", status="no_bid")
    db.upsert_row(conn, prior, overwrite=False)
    backfill_from_extraction(conn, "trca")
    assert _rows(conn, "SELECT bidder_name_raw,status FROM agency_bid") == [("KAPP", "no_bid")]


def test_protected_staff_claims_follow_the_last_available_signed_copy(conn):
    seed_buyers(conn)
    _stage(conn, *review._DIGESTS)
    backfill_from_extraction(conn, "trca")
    bids = _rows(conn, "SELECT * FROM agency_bid ORDER BY native_ref,bidder_name_raw")
    _pending(conn, 10689, 10725, 10947, 16296, 16359, 16443)
    backfill_from_extraction(conn, "trca")
    assert _rows(conn, "SELECT report_url FROM agency_award WHERE award_date IS NOT NULL") == [(_URL[10958],)] * 4
    _pending(conn, 10958)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert _rows(conn, "SELECT report_url,award_date FROM agency_award") == [(_URL[14383], None)] * 4
        assert _rows(conn, "SELECT * FROM agency_bid ORDER BY native_ref,bidder_name_raw") == bids
        assert _rows(conn, "SELECT native_ref FROM agency_solicitation WHERE status='awarded'") == [
            (review._MIXED.upper(),)]

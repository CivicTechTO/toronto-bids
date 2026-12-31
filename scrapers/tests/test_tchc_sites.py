"""Selected Housing prices can share a call and a vendor across sites."""

import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.store import db


REPORT = ("https://torontohousing.ca/sites/default/files/2023-10/"
          "item_6_-_q4_2022_procurement_award_committee_awards_and_revenue_contracts_w_attachment_a.pdf")
SHA = "ccef127b7157e257afb2720abce44f728f29e9b26cd0e6185caeb0a24a6cfd10"
REF = "RFQ 22292-PP"
VENDOR = "Moose Power Inc."
PRICES = ["$1,040,820.00", "$1,148,320.00"]
LOTS = ["75 Tandridge Crescent", "90 Parma Court"]


def _carports(conn, *, change=None, digest=SHA):
    buyer = seed_buyers(conn)["toronto-community-housing"]
    selected = [dict(supplier_name=VENDOR, amount_raw=price, amount_basis="net_of_taxes") for price in PRICES]
    contracts = [{} for _ in range(21)] + [dict(
        reference=REF, stage="single_stage", solicitation_type="RFQ", declared_submissions=4,
        title="Engineering, Procurement and Construction of Solar Photovoltaic Carport System",
        decision_date="2022-12-22", awards=[dict(b, value_confidential=False) for b in selected],
        bids=[dict(b, status="not_stated") for b in selected],
    )]
    if change:
        change(contracts)
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?,'agency_board',?)", (REPORT, digest))
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    return buyer


def _rows(conn, sql):
    return list(map(tuple, conn.execute(sql)))


@pytest.mark.parametrize("upgrade", [False, True])
def test_carport_prices_stay_with_each_site_on_first_import_upgrade_and_replay(conn, upgrade):
    buyer = _carports(conn)
    if upgrade:
        conn.execute(
            "INSERT INTO agency_bid(id,buyer_id,native_ref,bidder_name_raw,source,report_url,bid_price,first_seen) "
            "VALUES(17,?,?,?,'tchc_board',?,?,'2023-03-07')", (buyer, REF, VENDOR, REPORT, PRICES[1]),
        )
        conn.executemany(
            "INSERT INTO agency_award(id,buyer_id,native_ref,supplier_name_raw,source,report_url,award_amount,award_date) "
            "VALUES(?,?,?,?,'tchc_board',?,?,'2022-12-22')",
            [(i, buyer, REF, VENDOR, REPORT, amount) for i, amount in enumerate(PRICES, 3)],
        )
    before = _rows(conn, "SELECT * FROM extraction_cache")
    for i in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, "SELECT native_ref FROM agency_solicitation") == [(REF,)]
        assert _rows(conn, """
            SELECT bidder_name_raw, bid_price, lot, report_url, status, hst_basis, price_header, result_stage
            FROM agency_bid ORDER BY bid_price_numeric
        """) == [
            (VENDOR, amount, lot, REPORT, "not_stated", None, "Total Value of Selected Bids (excl. taxes)",
             "Selected bid (Procurement Awards Committee)") for amount, lot in zip(PRICES, LOTS, strict=True)
        ]
        assert _rows(conn, """
            SELECT supplier_name_raw, award_amount, lot, award_date, report_url
            FROM agency_award ORDER BY award_amount_numeric
        """) == [(VENDOR, amount, lot, "2022-12-22", REPORT) for amount, lot in zip(PRICES, LOTS, strict=True)]
        assert _rows(conn, "SELECT * FROM extraction_cache") == before
        if upgrade:
            assert _rows(conn, "SELECT bid_price,first_seen FROM agency_bid WHERE id=17") == [(PRICES[1], "2023-03-07")]
            assert _rows(conn, "SELECT id,lot FROM agency_award ORDER BY id") == [(3, LOTS[0]), (4, LOTS[1])]
        keys = [_rows(conn, f"SELECT id, first_seen, lot FROM {table} ORDER BY id")
                for table in ("agency_bid", "agency_award")]
        if i:
            assert keys == original
        original = keys


@pytest.mark.parametrize("change", [
    lambda cs: cs[-1]["bids"].reverse(),
    lambda cs: cs[-1]["awards"].pop(),
    lambda cs: cs[-1].update(stage="prequalification"),
    lambda cs: cs[-1].update(declared_compliant=4),
    lambda cs: cs[-1].update(title="Different scope"),
    lambda cs: cs[-1].update(decision_date="2023-03-06"),
    lambda cs: cs[-1]["bids"][0].update(status="compliant"),
    lambda cs: cs[-1]["bids"][0].update(amount_basis="including_HST"),
    lambda cs: cs[-1]["awards"][0].update(value_confidential=True),
    lambda cs: cs[3].update(reference="RFQ 22292 - PP"),
    lambda cs: cs[3].update(reference="RFQ #22292-PP"),
    lambda cs: cs[3].update(reference="RFQ No. 22292 PP"),
    lambda cs: cs.pop(0),
])
def test_changed_scope_stops_before_rekeying_any_existing_result(conn, change):
    buyer = _carports(conn, change=change)
    conn.execute(
        "INSERT INTO agency_bid(buyer_id,native_ref,bidder_name_raw,source,report_url,bid_price) "
        "VALUES(?,?,?,'tchc_board',?,?)", (buyer, REF, VENDOR, REPORT, PRICES[1]),
    )
    previous = _rows(conn, "SELECT * FROM agency_bid")
    with pytest.raises(RuntimeError, match="TCHC PAC"):
        backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT * FROM agency_bid") == previous
    assert not _rows(conn, "SELECT * FROM agency_award")


def test_a_new_pdf_at_the_same_url_needs_its_own_site_review(conn):
    _carports(conn, digest="0" * 64)
    with pytest.raises(RuntimeError, match="Reviewed TCHC report changed"):
        backfill_from_extraction(conn, "tchc")
    assert not _rows(conn, "SELECT * FROM agency_bid")


@pytest.mark.parametrize("pending", [False, True])
def test_stored_reference_aliases_cannot_merge_prices_before_site_review(conn, pending):
    buyer = _carports(conn)
    earliest = "2022-12-27"
    latest = "2023-03-07"
    alias = "RFQ 22292 PP"
    conn.executemany("""
        INSERT INTO agency_bid(id,buyer_id,native_ref,bidder_name_raw,source,report_url,bid_price,first_seen)
        VALUES(?,?,?,?,'tchc_board',?,?,?)
    """, [(17, buyer, REF, VENDOR, REPORT, PRICES[1], latest),
          (18, buyer, alias, VENDOR, REPORT, PRICES[0], earliest)])
    read = "SELECT id,native_ref,bid_price,lot,first_seen FROM agency_bid ORDER BY id"
    if pending:
        conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (REPORT,))
        before = _rows(conn, read)
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, read) == before
        conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (SHA, REPORT))
    for _ in range(2):
        backfill_from_extraction(conn, "tchc")
        assert _rows(conn, read) == [
            (17, REF, PRICES[1], LOTS[1], latest), (18, REF, PRICES[0], LOTS[0], earliest),
        ]


def test_pending_staff_authority_is_not_a_direct_pac_award(conn):
    buyer = _carports(conn)
    conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES ('https://torontohousing.ca/sites/default/"
                 "files/2023-10/other.pdf','agency_board','pending')")
    conn.execute("""
        INSERT INTO agency_award(buyer_id,native_ref,supplier_name_raw,source,report_url,
                                 award_amount,award_date,staff_report_url)
        VALUES(?,?,?,'tchc_board',?,?,'2022-12-22','https://torontohousing.ca/sites/default/files/2023-10/other.pdf')
    """, (buyer, REF, VENDOR, REPORT, PRICES[1]))
    before = _rows(conn, "SELECT * FROM agency_award")
    with pytest.raises(RuntimeError, match="TCHC PAC"):
        backfill_from_extraction(conn, "tchc")
    assert _rows(conn, "SELECT * FROM agency_award") == before
    assert not _rows(conn, "SELECT * FROM agency_bid")

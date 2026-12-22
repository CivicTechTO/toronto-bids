import pytest

from toronto_bids.amount import parse_amount, parse_bid_price
from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation
from toronto_bids.sources.reviewed import import_agency_rows, missing_rows
from toronto_bids.store import db


@pytest.mark.parametrize("raw,expected", [
    ("$18.50 million", 18_500_000),
    ("$1.044 million", 1_044_000),
    ("$0.531 million", 531_000),
    ("$32 Million", 32_000_000),
    ("$4.866 million CAD", 4_866_000),
    ("$1.23456789 million CDN", 1_234_567.89),
    ("$ 2.8 Million (M)", 2_800_000),
    ("$3.2 million(M)", 3_200_000),
    ("$1.95 million dollars", 1_950_000),
    ("$7,515,911.17 CDN", 7_515_911.17),
    (" $50,014,260 cdn ", 50_014_260),
    ("$50,757,369.60 (CAD)", 50_757_369.60),
    ("$108,000 plus HST", 108000),
    ("$48,567.89 + HST", 48567.89),
    ("$460,262.05, excluding HST", 460262.05),
    ("$450,000 including HST", 450000),
    ("$680 excluding HST", 680),
])
def test_agency_dollar_amounts_preserve_source_text_and_city_rules(raw, expected):
    award = AgencyAward(1, "A", "Firm", raw)
    bid = AgencyBid(1, "A", "Firm", raw)
    assert award.award_amount == bid.bid_price == raw
    assert award.award_amount_numeric == bid.bid_price_numeric == expected
    assert parse_amount(raw) is parse_bid_price(raw) is None


@pytest.mark.parametrize("raw", [
    "$1 million USD", "US$1 million", "$1,000 USD", "$301,500 USD (equivalent to $401,567.85 CDN)",
    "approximately $4.35 million", "$0.700 million increase for a revised cost of $3.512 million",
    "$2 million (combined)", "$1 million per year", "$1 CDN/MT", "$7 million (M) excluding taxes",
    "$2,85 million", "$1,23 CDN", "$1,234.55.67 CDN", "$1.234 CDN", "$1.000000001 million",
    "$1,23 plus HST", "$250 USD + HST", "$250 plus HST per hour", "$250 HST",
    "$250 + HST plus $23", "$250 + PST", "$250 plus HST (estimate)", "$1.25 millionCDN",
    "$. million", "$1M", "2 million", "No bid", None, "$" + "9" * 310 + " million",
])
def test_agency_amounts_reject_non_cad_ambiguous_or_qualified_values(raw):
    assert AgencyAward(1, "A", "Firm", raw).award_amount_numeric is None
    assert AgencyBid(1, "A", "Firm", raw).bid_price_numeric is None


def test_agency_bids_keep_existing_price_footnotes():
    assert AgencyBid(1, "A", "Firm", "$12,000.25*").bid_price_numeric == 12_000.25
    assert AgencyAward(1, "A", "Firm", "$12,000.25*").award_amount_numeric is None


def test_upgrade_fills_only_missing_agency_numbers_and_allows_reviewed_replay(conn):
    groups = {
        "agency_solicitation": [AgencySolicitation(7, "A", source="ttc_board")],
        "agency_award": [AgencyAward(7, "A", "Firm", "$18.50 million", award_date="2020-06-12",
                                    source="ttc_board", report_url="vote", staff_report_url="staff")],
        "agency_bid": [AgencyBid(7, "A", "Firm", "$7,515,911.17 CDN", source="ttc_board",
                                report_url="staff", lot="B")],
    }
    import_agency_rows(conn, 7, [], groups, str)
    for table, raw in (("agency_award", "award_amount"), ("agency_bid", "bid_price")):
        conn.execute(f"UPDATE {table} SET {raw}_numeric=NULL, supplier_id=33, "
                     "first_seen='2019-01-01', last_seen='2020-06-12'")
    db.upsert_row(conn, AgencyAward(8, "A", "Firm", "$1 million"), overwrite=True)
    conn.execute("UPDATE agency_award SET award_amount_numeric=42 WHERE buyer_id=8")
    db.upsert_row(conn, AgencyBid(8, "A", "Firm", "$1 million USD"), overwrite=True)
    db.upsert_row(conn, AgencyBid(8, "B", "Firm", "$1,000 CDN"), overwrite=True)
    conn.execute("UPDATE agency_bid SET bid_price_numeric=43 WHERE native_ref='B'")
    conn.execute("INSERT INTO award(document_number, supplier_name_raw, award_amount, source) "
                 "VALUES ('A', 'Firm', '$1 million', 'odata')")
    conn.commit()
    expected = {}
    for table, column, value in [("agency_award", "award_amount_numeric", 18_500_000),
                                 ("agency_bid", "bid_price_numeric", 7_515_911.17)]:
        expected[table] = [dict(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY id")]
        expected[table][0][column] = value

    for expected_changes in (2, 0):
        before = conn.total_changes
        db.init_db(conn)
        assert import_agency_rows(conn, 7, [], groups, str) == dict.fromkeys(groups, 0)
        assert conn.total_changes - before == expected_changes
        for table, rows in expected.items():
            assert [dict(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY id")] == rows
            assert missing_rows(conn, table, groups[table], "buyer_id=?", (7,)) == []
        assert conn.execute("SELECT award_amount_numeric FROM award").fetchone()[0] is None

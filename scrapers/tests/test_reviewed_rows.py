"""A reviewed table must be lossless under the store's existing unique indexes."""

from dataclasses import replace

import pytest

from toronto_bids.models import AgencyAward, AgencyBid, AgencySolicitation
from toronto_bids.sources.reviewed import import_agency_rows, missing_rows


CALL = AgencySolicitation(1, "A", title="Equipment")
BID = AgencyBid(1, "A", "Contractor", "$20")
AWARD = AgencyAward(1, "A", "Contractor", "$25")


@pytest.mark.parametrize("table,rows", [
    ("agency_solicitation", [CALL, replace(CALL, title="Different purpose")]),
    ("agency_bid", [BID, BID]),
    ("agency_bid", [BID, replace(BID, bid_price="$18")]),
    ("agency_bid", [BID, replace(BID, lot="")]),
    ("agency_award", [AWARD, replace(AWARD, award_date="1985-01-09")]),
    ("agency_award", [AWARD, replace(AWARD, lot="")]),
])
def test_duplicate_keys_are_rejected_before_any_write(conn, table, rows):
    before = conn.total_changes
    groups = {"agency_solicitation": [CALL], "agency_bid": [BID], table: rows}
    with pytest.raises(ValueError, match=table):
        import_agency_rows(conn, 1, [], groups, str)
    assert conn.total_changes == before
    with pytest.raises(ValueError, match=table):
        missing_rows(conn, table, rows, "buyer_id=?", (1,))


def test_same_supplier_can_submit_distinct_lots_and_receive_separate_amounts(conn):
    groups = {
        "agency_solicitation": [CALL],
        "agency_bid": [BID, replace(BID, lot="Backup"), replace(BID, lot="Alternative", bid_price="$18")],
        "agency_award": [AWARD, replace(AWARD, lot="Backup"), replace(AWARD, award_amount="$15")],
    }
    assert import_agency_rows(conn, 1, [], groups, str) == {t: len(rows) for t, rows in groups.items()}
    assert import_agency_rows(conn, 1, [], groups, str) == dict.fromkeys(groups, 0)
    for table, rows in groups.items():
        assert missing_rows(conn, table, rows, "buyer_id=?", (1,)) == []
        assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == len(rows)

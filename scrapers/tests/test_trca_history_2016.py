"""Physical minute books, separate bids and awards, and the 2016–17 handoff."""

from functools import partial
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    root = tmp_path / "agencies" / "trca_history"
    root.mkdir(parents=True)
    files = {}
    for year in (2016, 2017):
        filename = f"trca_history_{year}.toml"
        files[filename] = data = review._minute_books(filename)
        for doc, entry in data["documents"].items():
            body = f"%PDF-1.5\n{doc}".encode()
            entry["sha256"] = hashlib.sha256(body).hexdigest()
            (root / (entry["sha256"] + ".pdf")).write_bytes(body)
    monkeypatch.setattr(review, "_minute_books", files.__getitem__)
    return tmp_path


def bids(conn, ref):
    return list(conn.execute("SELECT * FROM agency_bid WHERE native_ref=? ORDER BY id", (ref,)))


def awards(conn, ref):
    return list(conn.execute("SELECT * FROM agency_award WHERE native_ref=? ORDER BY lot", (ref,)))


def test_2016_books_load_independently_with_the_reviewed_command(conn, books):
    slug, load = _reviewed_collections()["trca-2016"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 51, "agency_bid": 210, "agency_award": 42}
    build_supplier_dimension(conn)
    before = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(before) == 210 and all(r["supplier_id"] for r in before)
    assert sum(r["bid_price"] is not None for r in before) == 117
    assert sum(r["bid_price_numeric"] is not None for r in before) == 116
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == before
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 4
    assert not awards(conn, "10003342")  # B133/16 only recommends approval.
    assert awards(conn, "10003285")[0]["award_date"] == "2017-01-06"
    assert awards(conn, "10003285")[0]["report_url"] == review._url(1336473)
    assert bids(conn, "10003285")[0]["report_url"] == review._url(1336422)
    assert awards(conn, "10002835")[0]["award_date"] == "2017-01-27"
    assert awards(conn, "10001723")[0]["award_date"] == "2016-05-13"
    assert awards(conn, "10002273")[0]["award_date"] == "2017-01-06"
    assert [b["bidder_name_raw"] for b in bids(conn, "10002273")] == ["Kanter Marine"]


def test_2016_audit_competition_links_the_advisory_report_to_the_annual_appointment(conn, books):
    review.import_year(conn, books, year=2016)
    call = conn.execute("SELECT * FROM agency_solicitation WHERE native_ref='10002580'").fetchone()
    assert call["closing_date"] == "2016-09-16" and call["posted_date"] is None
    rows = bids(conn, "10002580")
    assert [r["bidder_name_raw"] for r in rows] == [
        "Grant Thornton LLP", "MNP LLP", "KPMG LLP", "Collins Barrow LLP", "BDO Canada LLP",
    ]
    assert all(r["bid_price"] is None and r["report_url"] == review._url(1327699) for r in rows)
    award, = awards(conn, "10002580")
    assert award["award_date"] == "2016-10-28" and award["report_url"] == review._url(1336473)
    assert award["supplier_name_raw"] == "KPMG LLP" and award["award_amount"] == "$46,000"


def test_2016_legal_applications_and_scored_quotations_are_distinct(conn, books):
    review.import_year(conn, books, year=2016)
    source = review._url(1336473)
    key = source + "#page=610"
    query = "SELECT * FROM agency_solicitation WHERE native_ref=?"
    qualification, = conn.execute(query, (key,))
    assert qualification["posted_date"] == "2016-04-04" and qualification["closing_date"] is None
    assert qualification["status"] is None and not awards(conn, key)
    applications = bids(conn, key)
    assert [r["bidder_name_raw"] for r in applications] == [
        "Fasken Martineau DuMoulin LLP", "Gardiner Roberts LLP", "Gowling WLG (Canada) LLP"]
    assert all(r["result_stage"] == "Prequalification passed" and r["status"] == "not_stated"
               and r["bid_price"] is None and r["report_url"] == source for r in applications)
    call, = conn.execute(query, ("10001854",))
    assert call["posted_date"] is None and call["closing_date"] is None
    quotes = bids(conn, "10001854")
    assert [r["bidder_name_raw"] for r in quotes] == [
        "Gardiner Roberts LLP", "Fasken Martineau DuMoulin LLP", "Gowling WLG"]
    assert all(r["result_stage"] == "Quotation submissions" for r in quotes)


def test_2016_uses_submissions_and_distinct_lots_only(conn, books):
    review.import_year(conn, books, year=2016)
    for ref in ("10001837", "10002159", "10002207", "10002738"):
        assert awards(conn, ref) and not bids(conn, ref)
    for ref, n in zip(range(10002057, 10002065), (8, 9, 8, 8, 10, 9, 4, 4)):
        rows = bids(conn, str(ref))
        assert len(rows) == n and all(r["bid_price"] is None for r in rows)
        assert not awards(conn, str(ref))
    assert [r["lot"] for r in bids(conn, "10001104")] == ["Electrical"] * 3 + ["Mechanical"] * 3
    assert len(bids(conn, "10001854")) == 3
    assert not awards(conn, "10001854") and not awards(conn, "10001104")
    assert len(bids(conn, "10002636")) == 7
    assert len(bids(conn, "10002411")) == 4
    assert all(r["hst_basis"] is None for r in bids(conn, "10002411"))
    rows = bids(conn, "10001643")
    assert len(rows) == 14 and len({r["bidder_name_raw"] for r in rows}) == 11
    assert [r["lot"] for r in rows if r["lot"]] == [
        f"Skidsteer bid table, row {n}" for n in (2, 3, 6, 13, 14, 15)]
    assert rows[10]["bid_price"] == "$110.450.00" and rows[10]["bid_price_numeric"] is None
    assert rows[9]["bidder_name_raw"] == "Chas. Richards & Sons Ltd."
    assert awards(conn, "10001643")[0]["supplier_name_raw"] == "Chas Richards & Sons Ltd. Limited"


def test_2016_prices_retain_the_quoted_basis_and_exclusions(conn, books):
    review.import_year(conn, books, year=2016)
    assert bids(conn, "10001800")[2]["status"] == "disqualified"
    assert bids(conn, "10001800")[2]["bid_price_numeric"] == 1215755
    assert bids(conn, "10003157")[3]["status"] == "disqualified"
    assert bids(conn, "10001861")[0]["status"] == "disqualified"
    assert bids(conn, "10001861")[1]["bid_price_numeric"] == 177480
    assert bids(conn, "10001539")[0]["status"] == "non_compliant"
    assert bids(conn, "10001574")[0]["status"] == "non_compliant"
    assert not bids(conn, "10001549")
    assert len(bids(conn, "10002619")) == 6
    assert bids(conn, "10002619")[0]["status"] == "not_stated"
    assert bids(conn, "10002209")[0]["bid_price_numeric"] == 159940
    assert bids(conn, "10002375")[0]["bid_price_numeric"] == 192390
    assert bids(conn, "10002375")[0]["hst_basis"] == "excluding"
    for ref, amount in (("10001405", 46283.47), ("10001790", 3972.94),
                        ("10001789", 13891.40), ("10001630", 47850)):
        assert awards(conn, ref)[0]["award_amount_numeric"] == amount
    assert bids(conn, "10001302")[0]["bid_price_numeric"] == 55427
    assert awards(conn, "10001302")[0]["award_amount_numeric"] == 110854
    assert [r["bid_price"] for r in bids(conn, "10002892")] == ["$89,080.00"] + [None] * 4
    assert awards(conn, "10002892")[0]["award_amount_numeric"] == 111610
    assert [r["bid_price"] for r in bids(conn, "10002336")] == ["$146,435"] + [None] * 5


def test_2016_extensions_preserve_original_cost_and_separate_increment(conn, books):
    review.import_year(conn, books, year=2016)
    for ref, price, date, change, changed in (
        ("10001224", 66510, "2015-12-17", 89250, "2016-05-13"),
        ("10002155", 36894, "2016-05-19", 68640, "2016-08-05"),
        ("10000745", 85440, None, 21400, "2016-09-09"),
    ):
        original, extension = awards(conn, ref)
        assert original["lot"] is None and extension["lot"]
        assert (original["award_amount_numeric"], original["award_date"]) == (price, date)
        assert (extension["award_amount_numeric"], extension["award_date"]) == (change, changed)
        assert extension["report_url"] == review._url(1336422)
        bidder, = bids(conn, ref)
        assert bidder["bid_price"] is None
    assert awards(conn, "10000745")[0]["report_url"] == review._url(1452958)
    assert bids(conn, "10000745")[0]["report_url"] == review._url(1336422)


@pytest.mark.parametrize("first", [2016, 2017])
def test_2016_and_2017_locust_hill_converge_in_either_order(conn, books, first):
    load = {2016: partial(review.import_year, year=2016), 2017: partial(review.import_year, year=2017)}
    other = 2017 if first == 2016 else 2016
    load[first](conn, books)
    query = "SELECT * FROM agency_solicitation WHERE native_ref='10003342'"
    prior = conn.execute(query).fetchone()
    assert prior["posted_date"] == ("2016-12-02" if first == 2016 else None)
    assert prior["status"] == (None if first == 2016 else "awarded")
    build_supplier_dimension(conn)
    assert load[other](conn, books) == (
        {"agency_solicitation": 50, "agency_bid": 210, "agency_award": 42} if other == 2016 else
        {"agency_solicitation": 74, "agency_bid": 392, "agency_award": 55})
    assert not any(load[first](conn, books).values())
    assert not any(load[other](conn, books).values())
    call, = conn.execute(query)
    assert call["id"] == prior["id"]
    assert call["title"] == "Locust Hill School House stabilization and remedial repairs"
    assert call["posted_date"] == "2016-12-02" and call["closing_date"] is None
    assert call["status"] == "awarded"
    rows = bids(conn, "10003342")
    assert len(rows) == 6 and rows[0]["bidder_name_raw"] == "BRC Construction Inc."
    assert rows[0]["report_url"] == review._url(1336422)
    award, = awards(conn, "10003342")
    assert award["supplier_name_raw"] == "BRC Restoration Inc."
    assert award["report_url"] == review._url(1452956)
    assert award["award_date"] == "2017-02-24"
    assert award["award_amount"] == rows[0]["bid_price"] == "$296,000.00"


@pytest.mark.parametrize("drift", [
    "UPDATE agency_solicitation SET title='Different title' WHERE native_ref='10003342'",
    "UPDATE agency_solicitation SET posted_date='2016-12-01' WHERE native_ref='10003342'",
    "UPDATE agency_solicitation SET closing_date='2016-12-23' WHERE native_ref='10003342'",
    "UPDATE agency_bid SET bid_price='$1' WHERE native_ref='10003342'",
    "DELETE FROM agency_bid WHERE native_ref='10003342' AND bidder_name_raw='Berkim Construction'",
    "UPDATE background_pdf SET sha256='changed' WHERE url LIKE '%docid=1336422&%'",
])
def test_2016_unverified_or_partial_tender_cannot_merge(conn, books, drift):
    review.import_year(conn, books, year=2016)
    conn.execute(drift)
    conn.commit()
    with pytest.raises(ValueError, match="Conflicting reviewed"):
        review.import_year(conn, books, year=2017)
    assert not awards(conn, "10003342")
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 4


def test_2016_failed_book_verification_rolls_back_the_upgrade(conn, books):
    review.import_year(conn, books, year=2017)
    conn.commit()
    digest = review._minute_books("trca_history_2016.toml")["documents"]["1336473"]["sha256"]
    (books / "agencies" / "trca_history" / (digest + ".pdf")).write_bytes(b"changed")
    with pytest.raises(ValueError, match="hash mismatch"):
        review.import_year(conn, books, year=2016)
    row = conn.execute("SELECT * FROM agency_solicitation WHERE native_ref='10003342'").fetchone()
    assert row["posted_date"] is None and row["status"] == "awarded"
    assert not bids(conn, "10003342")
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 2


def test_2016_opening_table_cannot_override_a_changed_award(conn, books):
    review.import_year(conn, books, year=2017)
    conn.execute("UPDATE agency_award SET supplier_name_raw='BRC Construction Inc.' WHERE native_ref='10003342'")
    with pytest.raises(ValueError, match="Conflicting reviewed"):
        review.import_year(conn, books, year=2016)
    assert not bids(conn, "10003342")
    assert awards(conn, "10003342")[0]["supplier_name_raw"] == "BRC Construction Inc."


def test_locust_hill_replay_rejects_partial_loss_of_combined_metadata(conn, books):
    review.import_year(conn, books, year=2016)
    review.import_year(conn, books, year=2017)
    conn.execute("UPDATE agency_solicitation SET posted_date=NULL WHERE native_ref='10003342'")
    for load in (partial(review.import_year, year=2016), partial(review.import_year, year=2017)):
        with pytest.raises(ValueError, match="10003342"):
            load(conn, books)

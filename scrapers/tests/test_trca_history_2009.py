"""The 2009 TRCA tender openings, reviewed comparisons and approvals."""

from collections import Counter
import hashlib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.cli import _reviewed_collections
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources import trca_review as review

AUTHORITY = review._url(400092)
EXECUTIVE = review._url(399922)
OPENING = review._url(399915)
PROJECT_GREEN = review._url(399917)
NEXT_AUTHORITY = review._url(326032)


@pytest.fixture
def books(conn, monkeypatch, tmp_path):
    seed_buyers(conn)
    filename = "trca_history_2009.toml"
    data = review._minute_books(filename)
    root = tmp_path / "agencies" / "trca_history"
    root.mkdir(parents=True)
    for doc, entry in data["documents"].items():
        body = f"%PDF-1.5\n{doc}".encode()
        entry["sha256"] = hashlib.sha256(body).hexdigest()
        (root / (entry["sha256"] + ".pdf")).write_bytes(body)
    monkeypatch.setattr(review, "_minute_books", {filename: data}.__getitem__)
    return tmp_path


def _call(conn, ref):
    return conn.execute("SELECT * FROM agency_solicitation WHERE native_ref=?", (ref,)).fetchone()


def _bids(conn, ref):
    return list(conn.execute("SELECT * FROM agency_bid WHERE native_ref=? ORDER BY id", (ref,)))


def _awards(conn, ref):
    return list(conn.execute("SELECT * FROM agency_award WHERE native_ref=? ORDER BY lot", (ref,)))


def test_2009_equipment_rates_use_review_and_one_opening_cell(conn, books):
    review.import_year(conn, books, year=2009)
    ref = "RSD09-18"
    assert not _call(conn, ref)["closing_date"]
    bids = _bids(conn, ref)
    assert len(bids) == 134 and len({b["lot"] for b in bids}) == 15
    assert all(b["bid_price_numeric"] > 0 and b["hst_basis"] is None for b in bids)
    assert Counter(b["report_url"] for b in bids) == {EXECUTIVE: 133, OPENING: 1}
    rock, = [b for b in bids if b["report_url"] == OPENING]
    assert (rock["bidder_name_raw"], rock["lot"], rock["bid_price"], rock["result_stage"]) == (
        "Blue Star Construction Corp.", "Rock trucks, 14,000 KG", "$95.00", "Tender opening",
    )
    costa = [b for b in bids if b["bidder_name_raw"] == "Costa Earthmoving"]
    assert len(costa) == 6 and costa[0]["bid_price"] == "$114.98"
    assert [b["bid_price"] for b in bids if b["bidder_name_raw"] == "Tri-Nacc Contracting Ltd."] == [
        "$62.50", "$74.50",
    ]


def test_2009_equipment_approvals_do_not_turn_estimates_into_awards(conn, books):
    review.import_year(conn, books, year=2009)
    original, extra = _awards(conn, "RSD09-18")
    assert (original["supplier_name_raw"], original["award_date"], original["report_url"]) == (
        "Sartor and Susin Limited", "2009-07-24", AUTHORITY,
    )
    assert (extra["supplier_name_raw"], extra["award_date"], extra["report_url"]) == (
        "Sartor & Susin Ltd.", "2010-07-23", NEXT_AUTHORITY,
    )
    assert original["lot"] is None and "July 31, 2011" in extra["lot"]
    assert original["award_amount"] is None and extra["award_amount"] is None


def test_2009_port_union_compares_all_five_calls_separately(conn, books):
    review.import_year(conn, books, year=2009)
    for suffix, count, ad, decision, source, price in (
        (10, 3, "2009-05-05", "2009-06-26", EXECUTIVE, "$209,880.00"),
        (11, 4, "2009-05-05", "2009-06-12", EXECUTIVE, "$99,680.00"),
        (19, 4, None, None, OPENING, "57,294.00"),
        (36, 3, "2009-09-30", "2009-11-06", EXECUTIVE, "$153,692.00"),
        (37, 5, None, None, OPENING, "55,200.00"),
    ):
        ref = f"RSD09-{suffix}"
        assert _call(conn, ref)["posted_date"] == ad and _call(conn, ref)["closing_date"] is None
        bids = _bids(conn, ref)
        assert len(bids) == count and all(b["lot"] is None and b["report_url"] == source for b in bids)
        award, = _awards(conn, ref)
        assert (award["award_date"], award["award_amount"]) == (decision, price)
    assert _bids(conn, "RSD09-10")[-1]["bidder_name_raw"] == "Franceschini Brothers Aggregates"
    assert [b["bid_price"] for b in _bids(conn, "RSD09-36")] == [
        "$139,720.00", "$193,360.00", "$273,560.00",
    ]
    assert _bids(conn, "RSD09-37")[-1]["bid_price"] == "$67,758.00"


def test_2009_pool_concept_approvals_and_construction(conn, books):
    review.import_year(conn, books, year=2009)
    heart = f"{AUTHORITY}#page=600"
    creek = f"{OPENING}#page=5"
    assert [b["bid_price"] for b in _bids(conn, heart)] == ["$82,480", "$80,690", "$111,300"]
    assert [b["bid_price"] for b in _bids(conn, creek)] == ["$160,000", "$117,600", "$157,000", "$305,000"]
    assert not _awards(conn, creek) and _call(conn, creek)["status"] is None
    design, = _awards(conn, heart)
    assert (design["award_date"], design["award_amount"]) == (None, "80,690.00")
    pool = f"{AUTHORITY}#page=389"
    assert _call(conn, pool)["closing_date"] == "2009-10-16"
    bids = _bids(conn, pool)
    assert len(bids) == 4 and bids[0]["bid_price"] == "$1,850,000"
    award, = _awards(conn, pool)
    assert award["supplier_name_raw"] == bids[0]["bidder_name_raw"]
    assert award["award_amount"] == "$1,600,000" and award["award_date"] == "2009-10-23"


def test_2009_reviewed_paving_and_channel_prices(conn, books):
    review.import_year(conn, books, year=2009)
    pave = "RSD09-29"
    bids = _bids(conn, pave)
    assert _call(conn, pave)["posted_date"] == "2009-09-01"
    assert [b["bid_price"] for b in bids] == ["$190,311.20", "$212,857.15", "$234,120.00"]
    assert bids[1]["status"] == "disqualified" and _awards(conn, pave)[0]["award_amount"] == "$190,311.20"
    channel = _bids(conn, "RSD09-34")
    assert len(channel) == 4 and channel[2]["bid_price"] == "$864,885.00"
    assert all(b["report_url"] == AUTHORITY and b["price_header"] == "Total (plus GST)" for b in channel)


def test_2009_bridge_subcontractor_and_coastal_optional_costs(conn, books):
    review.import_year(conn, books, year=2009)
    bridge = "RSD09-24"
    bids = _bids(conn, bridge)
    assert [b["bid_price"] for b in bids] == ["$302,170.00", "$207,509.94", "$262,054.54"]
    assert all(b["report_url"] == EXECUTIVE and "Eagle" not in b["bidder_name_raw"] for b in bids)
    award, = _awards(conn, bridge)
    assert award["report_url"] == AUTHORITY and award["award_date"] == "2009-09-25"
    for key, prices, cost in (
        (f"{AUTHORITY}#page=223", ["$125,000.00", "$124,951.00"], "$125,000.00"),
        ("RSD09-38", ["$340,000.00", "$338,205.00"], "$338,205.00"),
    ):
        assert [b["bid_price"] for b in _bids(conn, key)] == prices
        assert _awards(conn, key)[0]["award_amount"] == cost
        assert _call(conn, key)["closing_date"] is None


def test_2009_consulting_proposals_exclude_invitations_only(conn, books):
    review.import_year(conn, books, year=2009)
    outfall = f"{EXECUTIVE}#page=251"
    bid, = _bids(conn, outfall)
    assert (bid["bidder_name_raw"], bid["bid_price"]) == ("AECOM", None)
    assert _awards(conn, outfall)[0]["award_amount"] == "$90,000"
    building = f"{EXECUTIVE}#page=522"
    assert [b["bid_price"] for b in _bids(conn, building)] == ["$180,300.00", "$216,650.00"]
    assert _awards(conn, building)[0]["award_date"] == "2009-07-10"


def test_2009_lab_supplier_numbers_and_copier_lease_terms(conn, books):
    review.import_year(conn, books, year=2009)
    assert _call(conn, "Q10-34") is None
    lab = f"{EXECUTIVE}#page=1290"
    assert [b["bid_price"] for b in _bids(conn, lab)] == ["$60,714.00", "$62,048.00", "$53,416.00"]
    award, = _awards(conn, lab)
    assert (award["award_amount"], award["award_date"]) == ("$62,048.00", "2010-01-15")
    copier = f"{EXECUTIVE}#page=1294"
    bids = _bids(conn, copier)
    assert [b["bid_price"] for b in bids] == ["$1,975.55", "$1,771.25", "$1,700.56", "$1,817.80"]
    assert len({b["bidder_name_raw"] for b in bids}) == 3 and len({b["lot"] for b in bids}) == 4
    assert bids[2]["bidder_name_raw"] == "Ikon" and bids[2]["lot"] == "Ricoh MP C6000"
    award, = _awards(conn, copier)
    assert (award["award_amount"], award["award_date"]) == ("$21,813.60", "2009-12-17")
    assert "annual" in award["lot"]


def test_2009_valefield_approval_and_additional_scope(conn, books):
    review.import_year(conn, books, year=2009)
    ref = f"{EXECUTIVE}#page=1057"
    assert not _bids(conn, ref)
    original, extra = _awards(conn, ref)
    assert (original["award_amount"], original["award_date"]) == ("$94,990.00", None)
    assert (extra["award_amount"], extra["award_date"]) == ("$23,659.23", "2009-11-06")
    assert original["lot"] is None and extra["lot"]


def test_2009_kitchen_tenders_separate_divisions_and_motion_amount(conn, books):
    review.import_year(conn, books, year=2009)
    for page, issued, bidder, price, approval in (
        (25, "2009-01-27", "Bruno Plumbing and Contracting", "$176,200.00", "$178,200.00"),
        (26, "2009-01-20", "European Hotel and Restaurants Limited", "$106,175.12", "$106,175.12"),
    ):
        ref = f"{EXECUTIVE}#page={page}"
        call = _call(conn, ref)
        assert (call["posted_date"], call["closing_date"]) == (issued, "2009-02-09")
        bids = _bids(conn, ref)
        assert len(bids) == 3 and (bids[0]["bidder_name_raw"], bids[0]["bid_price"]) == (bidder, price)
        assert bids[0]["status"] == "compliant"
        award, = _awards(conn, ref)
        assert (award["award_date"], award["award_amount"]) == ("2009-03-06", approval)


def test_2009_snap_interest_and_proposals_keep_the_published_teams(conn, books):
    review.import_year(conn, books, year=2009)
    eoi, rfp = f"{EXECUTIVE}#page=905", f"{EXECUTIVE}#page=903"
    assert _call(conn, eoi)["posted_date"] == "2009-07-24"
    assert _call(conn, rfp)["posted_date"] is None
    assert not _awards(conn, eoi)
    assert _call(conn, eoi)["closing_date"] is None and _call(conn, rfp)["closing_date"] is None
    interest = _bids(conn, eoi)
    assert Counter(b["result_stage"] for b in interest) == {
        "Expression of interest": 15, "Expression of interest – approved": 4,
    }
    proposals = _bids(conn, rfp)
    assert len(proposals) == 4 and all(b["result_stage"] == "Proposal submissions" for b in proposals)
    assert all(b["bid_price"] is None and b["status"] == "not_stated" for b in interest + proposals)
    assert "Enermodal" in interest[13]["bidder_name_raw"] and "Enermodal" not in proposals[3]["bidder_name_raw"]
    assert interest[18]["bidder_name_raw"].startswith("Sweeny,")
    award, = _awards(conn, rfp)
    assert (award["supplier_name_raw"], award["award_amount"], award["award_date"]) == (
        "LURA and Planning Alliance", "$133,280", "2009-10-09",
    )


def test_2009_rouge_review_and_ambassador_consultant(conn, books):
    review.import_year(conn, books, year=2009)
    review_key = f"{EXECUTIVE}#page=526"
    assert _call(conn, review_key)["closing_date"] == "2009-06-19"
    firms = _bids(conn, review_key)
    assert len(firms) == 3 and firms[1]["bidder_name_raw"] == "StrategyCorp Inc./Hemson Consulting Ltd."
    assert all(b["status"] == "compliant" and b["bid_price"] is None for b in firms)
    assert _awards(conn, review_key)[0]["award_amount"] == "$120,000"
    program = f"{PROJECT_GREEN}#page=16"
    assert _call(conn, program)["closing_date"] == "2009-04-03"
    respondent, = _bids(conn, program)
    assert (respondent["bidder_name_raw"], respondent["bid_price"], respondent["report_url"]) == (
        "Innovolve Group", None, PROJECT_GREEN,
    )
    award, = _awards(conn, program)
    assert (award["award_amount"], award["award_date"], award["report_url"]) == ("72,000.00", None, AUTHORITY)


def test_2009_books_load_independently_and_repeat(conn, books):
    slug, load = _reviewed_collections()["trca-2009"]
    assert slug == "trca"
    assert load(conn, books) == {"agency_solicitation": 25, "agency_bid": 221, "agency_award": 25}
    build_supplier_dimension(conn)
    bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    assert len(bids) == 221 and all(b["supplier_id"] for b in bids)
    assert all(b["hst_basis"] is None for b in bids)
    assert sum(b["bid_price_numeric"] is not None for b in bids) == 193
    assert len({(b["native_ref"], b["bidder_name_raw"]) for b in bids}) == 101
    assert not any(load(conn, books).values())
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == bids
    assert conn.execute("SELECT COUNT(*) FROM background_pdf").fetchone()[0] == 5


@pytest.mark.parametrize("doc", ["400092", "399922", "399915", "399917", "326032"])
def test_2009_missing_book_prevents_partial_import(conn, books, doc):
    entry = review._minute_books("trca_history_2009.toml")["documents"][doc]
    entry["sha256"] = hashlib.sha256(b"unavailable").hexdigest()
    with pytest.raises(FileNotFoundError):
        review.import_year(conn, books, year=2009)
    for table in ("background_pdf", "agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()

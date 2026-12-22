"""Check PA report pairs and decisions on the ordinary offline cache replay path."""

import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.linking.agency_portal import reviewed_links
from toronto_bids.sources import tpa_review as review
from toronto_bids.models import AgencyAward, BackgroundPdf, PortalListing
from toronto_bids.store import db


def _key(doc):
    keys = review._decisions().keys() | review._delegations().keys()
    keys.update(d["confirmation"] for pairs in review._decisions().values()
                for d, _ in pairs if "confirmation" in d)
    keys.update(d["appendix"]["key"] for pairs in review._decisions().values()
                for d, _ in pairs if "appendix" in d)
    return next(key for key in keys if key[0].endswith(f"-{doc}.pdf"))


def _cache(conn, doc, contracts):
    url, digest = _key(doc)
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))


def _claim(awards, ref=None, bidders=()):
    return {
        "reference": ref,
        "awards": [{"supplier_name": name, "amount_raw": price} for name, price in awards],
        "bids": [{"supplier_name": name} for name in bidders],
    }


def _reported(doc, index=1):
    claim = next(c for _, c in review._decisions()[_key(doc)] if c.get("index", 1) == index)
    data = _claim([(name, price or None) for name, price in claim["awards"]], claim.get("reference"))
    if "date" in claim:
        data["decision_date"] = claim["date"]
    if "scope" in claim:
        data["title"] = claim["scope"]
    if "contingency" in claim:
        data["awards"][0]["contingency_raw"] = claim["contingency"]
    for field in ("posted_date", "closed_date", "declared_submissions"):
        if field in claim:
            data[field] = claim[field]
    data["bids"] = [
        {"supplier_name": name, "amount_raw": amount or None, "status": status}
        for name, amount, status in claim.get("offers", [])
    ]
    return data


def test_referred_car_park_tender_keeps_the_priced_bids_and_no_bid_once(conn):
    seed_buyers(conn)
    for doc in (133894, 133895, 135259, 135260, 135882, 135883):
        _cache(conn, doc, [dict(_reported(doc), closed_date="2019-05-22")])
    backfill_from_extraction(conn, "tpa")
    conn.execute("UPDATE agency_solicitation SET closing_date='2019-05-24', status='awarded'")
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        rows = conn.execute("SELECT native_ref, status, closing_date FROM agency_solicitation")
        assert [tuple(r) for r in rows] == [("5673-10", None, None)]
        assert not conn.execute("SELECT * FROM agency_award").fetchall()
        bids = list(conn.execute("SELECT bidder_name_raw, status, bid_price FROM agency_bid"))
        assert len(bids) == 8 and sum(b[2] is not None for b in bids) == 7
        assert [tuple(b) for b in bids if b[2] is None] == [("Alto Restoration Ltd.", "no_bid", None)]


def test_withdrawn_recommendation_alone_cannot_award_the_contract(conn):
    seed_buyers(conn)
    _cache(conn, 150454, [dict(_reported(150454), closed_date="2020-05-08")])
    backfill_from_extraction(conn, "tpa")
    conn.execute("UPDATE agency_solicitation SET status='awarded'")
    backfill_from_extraction(conn, "tpa")
    assert not conn.execute("SELECT * FROM agency_award").fetchall()
    assert tuple(conn.execute("SELECT status, closing_date FROM agency_solicitation").fetchone()) == (
        None, "2020-05-08",
    )
    assert dict(conn.execute("SELECT bidder_name_raw, status FROM agency_bid"))[
        "Platinum Construction Corporation"
    ] == "withdrawn"


def test_consultant_bids_require_exact_supplementary_prices_and_statuses(conn):
    seed_buyers(conn)
    _cache(conn, 150494, [_reported(150494)])
    for field, value in (("amount_raw", "$1"), ("status", "compliant")):
        first = _reported(152754)
        first["bids"][0][field] = value
        _cache(conn, 152754, [first])
        backfill_from_extraction(conn, "tpa")
        assert len(conn.execute("SELECT * FROM agency_bid WHERE native_ref='TPA5000-245'").fetchall()) == 6


def test_withdrawal_revised_prices_and_later_amendments_keep_their_sources(conn):
    seed_buyers(conn)
    for doc in (150454, 150494, 152754, 166301, 166886):
        _cache(conn, doc, [_reported(doc)])
    for doc in (165059, 172419):
        _cache(conn, doc, [_reported(doc), _reported(doc, 2)])
    cache = list(conn.execute("SELECT * FROM extraction_cache"))
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert list(conn.execute("SELECT * FROM extraction_cache")) == cache
        assert {r[0] for r in conn.execute("SELECT native_ref FROM agency_solicitation")} == {"5000-245", "38191"}
        bids = list(conn.execute("SELECT native_ref, bidder_name_raw, status, bid_price FROM agency_bid"))
        assert len(bids) == 6 and {r[0] for r in bids} == {"5000-245"}
        offers = {r[1]: (r[2], r[3]) for r in bids}
        assert offers["Platinum Construction Corporation"] == ("withdrawn", "$989,000")
        assert offers["Canada Construction"] == ("compliant", "$1,169,110")
        assert offers["HN Construction"] == ("disqualified", None)
        assert offers["SST Group"] == ("no_bid", None)
        awards = conn.execute(
            "SELECT native_ref, award_amount, award_date, report_url, staff_report_url FROM agency_award"
        )
        assert {(r[0], r[1], r[2], r[3].split('=')[-1], r[4]) for r in awards} == {
            ("5000-245", "$1,169,110", "2020-08-25", "2020.PA16.7", _key(152754)[0]),
            ("5000-245", "$290,000", "2021-05-14", "2021.PA24.2", _key(166886)[0]),
            ("5000-245", "$103,349", "2021-11-08", "2021.PA27.8", _key(172419)[0]),
            ("38191", "$22,838", "2021-04-06", "2021.PA22.8", _key(165059)[0]),
            ("38191", "$41,875", "2021-11-08", "2021.PA27.8", _key(172419)[0]),
        }


def test_switchboard_funding_preserves_separate_consultant_and_two_original_bids(conn):
    seed_buyers(conn)
    for doc in (133898, 133899, 135253, 135254, 170924):
        _cache(conn, doc, [_reported(doc)])
    _cache(conn, 172399, [_reported(172399), _reported(172399, 2)])
    backfill_from_extraction(conn, "tpa")
    assert [tuple(r) for r in conn.execute("SELECT native_ref, count(*) FROM agency_bid GROUP BY 1")] == [
        ("5000-240", 2)
    ]
    assert [tuple(r) for r in conn.execute(
        "SELECT native_ref, award_amount, award_date FROM agency_award ORDER BY award_date"
    )] == [
        ("5000-240", "$363,500", "2019-07-02"),
        ("5000-240", "$184,500.00", "2021-09-29"),
        ("PO 37520", "$133,000", "2021-11-08"),
    ]


def test_planning_roster_requires_complete_matching_memo_and_preserves_neighbors(conn):
    seed_buyers(conn)
    summaries = [{} for _ in range(7)]
    summaries[0] = _claim([("Sense Engineering", "$450,000.00")])
    summaries[4] = _claim([("Multiple vendors", "$475,000.00")])
    summaries[5] = _claim([("Another supplier", "$99")])
    _cache(conn, 260699, summaries)
    backfill_from_extraction(conn, "tpa")
    assert {r[0] for r in conn.execute("SELECT supplier_name_raw FROM agency_award")} == {
        "Sense Engineering", "Another supplier",
    }
    names = [
        "WSP Canada Inc.", "181 Group Inc. (now Arcadis)", "CIMA Canada Inc.",
        "Alta Planning + Design Canada Inc.", "Mott MacDonald Canada Inc.",
        "CPCS Transcom . Ltd.", "Access Planning Ltd.",
    ]
    memos = [{} for _ in range(7)]
    memos[0] = _claim([("Sense Engineering", "$450,000.00")], "2025-CS-VAR-2030.2")
    memos[4] = _claim([(name, None) for name in names])
    url, digest = _key(260699)
    _cache(conn, 260688, memos[:5])
    row = {"url": url, "sha256": digest}
    assert review.review_contracts(row, summaries, conn)[0]["awards"]
    _cache(conn, 260688, memos)
    assert review.review_contracts({**row, "sha256": "a" * 64}, summaries, conn)[0]["awards"]
    cache = list(conn.execute("SELECT * FROM extraction_cache"))
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert list(conn.execute("SELECT * FROM extraction_cache")) == cache
        assert {r[0] for r in conn.execute("SELECT native_ref FROM agency_solicitation")} == {
            "2025-CS-VAR-2030.2", f"{url}#6", f"{_key(260688)[0]}#5",
        }
        awards = dict(conn.execute("SELECT supplier_name_raw,award_amount FROM agency_award"))
        assert len(awards) == 9
        assert "Multiple vendors" not in awards
        assert {"IBI Group Inc. (now Arcadis)", "CPCS Transcom. Ltd."} <= awards.keys()
        assert awards.pop("Another supplier") == "$99"
        assert awards.pop("Sense Engineering") == "$450,000.00"
        assert not any(awards.values())
        assert not conn.execute("SELECT * FROM agency_bid").fetchall()


def test_standalone_planning_memo_preserves_the_seven_published_names(conn):
    seed_buyers(conn)
    roster = review._delegations()[_key(260688)]["items"][4]["memo_roster"]
    memos = [{} for _ in range(7)]
    memos[4] = _claim([(name, None) for name, _ in roster])
    _cache(conn, 260688, memos)
    backfill_from_extraction(conn, "tpa")
    rows = dict(conn.execute("SELECT supplier_name_raw,award_amount FROM agency_award"))
    assert len(rows) == 7 and not any(rows.values())
    assert {"IBI Group Inc. (now Arcadis)", "CPCS Transcom. Ltd."} <= rows.keys()


def test_amendments_keep_new_authority_separate_from_original_awards(conn):
    seed_buyers(conn)
    summaries = [{} for _ in range(8)] + [
        _claim([("Kudlak Baird Ltd", "$ 751,160.00")]),
        _claim([("Energy Network Services", "$ 1,049,921.79")]),
        _claim([("Kleenway Building Maintenance Inc.", "$230,000.00")]),
    ]
    summaries[8]["award_date"] = "2022-07-26"
    summaries[9]["decision_date"] = "2022-05-10"
    memos = [{} for _ in range(8)] + [
        _claim([], "4500003710"),
        _claim([("ENS Energy Network Services", "$1,049,921.79")], "4500003357"),
        _claim([("Kleenway Building Maintenance Services Inc.", "$230,000")], "BD-20221109"),
    ]
    _cache(conn, 235749, summaries)
    _cache(conn, 235750, memos)
    original = _reported(228697)
    _cache(conn, 228697, [original, {}])
    _cache(conn, 229502, [_claim([("Kudlak-Baird Limited", None)], "2022-CON-VAR-D50.2"), {}])
    backfill_from_extraction(conn, "tpa")
    assert {tuple(r) for r in conn.execute("SELECT native_ref,award_amount,award_date FROM agency_award")} == {
        ("2022-CON-VAR-D50.2", "$751,160", "2022-07-26"),
        ("2022-CON-VAR-D50.2", "$208,608.05", None),
        ("2022-CON-VAR-D50.1", "$402,409.88", None),
        ("BD-20221109", "$230,000", "2022-05-26"),
        ("BD-20221109", "$260,000.00", "2023-03-13"),
    }
    assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 3
    _check_pending_pairs(conn, [235749, 235750, 228697, 229502])


def _check_pending_pairs(conn, documents, *, independent=()):
    def snapshot():
        return [list(conn.execute(sql)) for sql in (
            "SELECT id,native_ref,award_amount,award_date,report_url,staff_report_url "
            "FROM agency_award WHERE native_ref!='UNRELATED' ORDER BY id",
            "SELECT id,native_ref,bidder_name_raw,bid_price,result_stage,status,report_url FROM agency_bid ORDER BY id",
        )]

    baseline = snapshot()
    for number in documents:
        url, digest = _key(number)
        conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (url,))
        # Unrelated reports can change while a linked pair awaits extraction.
        other = "https://www.toronto.ca/legdocs/mmis/2023/pa/bgrd/other.pdf"
        db.upsert_row(conn, BackgroundPdf(other, kind="agency_board", sha256="other"), overwrite=False)
        claim = _claim([("Other", f"${number}")], "UNRELATED")
        db.mark_extracted(conn, "other", EXTRACTOR_VERSION, json.dumps({"contracts": [claim]}))
        log = []
        for _ in range(2):
            backfill_from_extraction(conn, "tpa", log=log.append)
            assert snapshot() == baseline, number
            amount, = conn.execute("SELECT award_amount FROM agency_award WHERE native_ref='UNRELATED'").fetchone()
            assert amount == f"${number}"
        assert any("pending" in entry for entry in log) == (number not in independent)
        conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (digest, url))
        backfill_from_extraction(conn, "tpa")
        assert snapshot() == baseline


def test_only_verified_original_can_replace_repeat_and_unallocated_limit(conn):
    seed_buyers(conn)
    suppliers = [("ChargePoint Inc.", "$10,618,000"), ("Services FLO Inc.", "$10,618,000")]
    _cache(conn, 253338, [_claim(suppliers, "RFSO 20-57")])
    backfill_from_extraction(conn, "tpa")
    assert dict(conn.execute("SELECT supplier_name_raw,award_amount FROM agency_award")) == {
        "ChargePoint Inc.": None, "Services FLO Inc.": None,
    }
    _cache(conn, 255127, [_claim(suppliers, "RFSO 20-57")])
    _cache(conn, 255144, [_claim([("Services FLO Inc.", "$10.6 million")])])
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT count(award_amount) FROM agency_award").fetchone()[0] == 0
    _cache(conn, 230238, [_claim([suppliers[0]])])
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT count(*) FROM agency_award WHERE native_ref='RFSO 20-57'").fetchone()[0] == 2
    _cache(conn, 230238, [_claim(suppliers)])
    backfill_from_extraction(conn, "tpa")
    assert {tuple(r) for r in conn.execute(
        "SELECT native_ref,supplier_name_raw,award_amount,award_date FROM agency_award"
    )} == {("2023.PA1.8", supplier, None, "2022-12-12") for supplier, _ in suppliers}


def test_delegated_awards_distinguish_offers_contingencies_and_projected_spend(conn):
    seed_buyers(conn)
    _cache(conn, 245732, [_claim([("Maxim Group", "$307,050")]), {}, {}])
    _cache(conn, 245733, [_claim([("Maxim Group", "$247,050.00")], "2023-CS-CP26-B10.1"), {}, {}])
    sensors = _claim([("Eleven-x", "$454,795.85")], "RFP-PD-202408-01", ["Eleven-X Inc."])
    sensors["bids"][0]["amount_raw"] = "$454,795.85"
    summaries = [{} for _ in range(9)]
    memos = [{} for _ in range(9)]
    summaries[0], memos[0] = _claim([("Eleven X", "$385,490.68")]), sensors
    summaries[6] = _claim([("Michael Woodward", "$160,000")])
    memos[6] = _claim([("Michael Woodward", "$141,000")])
    _cache(conn, 255157, summaries)
    _cache(conn, 255158, memos)
    summaries, memos = [{} for _ in range(10)], [{} for _ in range(10)]
    summaries[2] = _claim([("Smith & Long", "$314,805.97")])
    memos[2] = _claim([("Smith & Long", "$160,340.44")], "FM2023-05")
    _cache(conn, 287044, summaries)
    _cache(conn, 287045, memos)
    backfill_from_extraction(conn, "tpa")
    assert [tuple(r) for r in conn.execute("SELECT bid_price,report_url FROM agency_bid")] == [
        ("$454,795.85", _key(255158)[0]),
    ]
    assert {tuple(r) for r in conn.execute(
        "SELECT native_ref,award_amount,award_date,report_url FROM agency_award"
    )} == {
        ("2023-CS-CP26-B10.1", "$247,050.00", "2023-09-25", _key(245733)[0]),
        ("RFP-PD-202408-01", "$385,490.68", "2024-11-14", _key(255157)[0]),
        (f"{_key(255158)[0]}#7", "$141,000", "2024-11-04", _key(255158)[0]),
        ("FM2023-05", "$160,340.44", None, _key(287045)[0]),
    }


def test_tpa_award_keeps_existing_joint_bids_at_citywide_scope(conn):
    seed_buyers(conn)
    names = ["EUROTECH SAFETY INC.**", "VIKING FIRE PROTECTION INC.*"] + [f"Bidder {i}" for i in range(10)]
    call = _claim([("Eurotech Safety Inc.", "$266,245.52")], "DOC2991939737", names)
    call["bids"][1]["status"] = "non_compliant"
    _cache(conn, 172444, [call])
    backfill_from_extraction(conn, "tpa")
    rows = list(conn.execute("SELECT bidder_name_raw,status,result_stage FROM agency_bid"))
    assert len(rows) == 12
    assert {r["result_stage"] for r in rows} == {"Citywide RFP submissions across all portfolios"}
    assert ("VIKING FIRE PROTECTION INC.", "non_compliant") in {(r[0], r[1]) for r in rows}
    assert [tuple(r) for r in conn.execute("SELECT supplier_name_raw,award_amount,award_date FROM agency_award")] == [
        ("Eurotech Safety Inc.", "$266,245.52", "2021-11-08")
    ]


def test_bid_evaluation_repeats_require_the_exact_tenders(conn):
    seed_buyers(conn)
    board, letter = review._decisions()[_key(250781)][0]
    table = board["report"]
    primary = _claim(table["awards"], table["reference"], table["names"])
    duplicate = _claim(letter["awards"], letter["reference"], letter["names"])
    _cache(conn, 250773, [{}, primary, {}])
    _cache(conn, 250781, [duplicate])
    backfill_from_extraction(conn, "tpa")
    bids = dict(conn.execute("SELECT bidder_name_raw,status FROM agency_bid"))
    assert len(bids) == 6
    assert bids["Energy Network Services Inc"] == "disqualified"
    assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == 1
    duplicate["bids"][0]["supplier_name"] = "Different bidder"
    url, digest = _key(250781)
    row = {"url": url, "sha256": digest}
    assert len(review.review_contracts(row, [duplicate], conn)[0]["bids"]) == 6


def _notice(conn, buyer, ref):
    link = next(r for r in reviewed_links("tpa_board") if r["native_ref"] == ref)
    listing = PortalListing(buyer, link["portal_url"], ref, link["portal_title"],
                            closing_date=link["closing_date"], source="merx")
    db.upsert_row(conn, listing, overwrite=False)
    return link


def test_ev_optional_site_and_superseded_recommendation_in_partial_and_full_archives(conn):
    buyer = seed_buyers(conn)["toronto-parking-authority"]
    link = _notice(conn, buyer, "2024-CS-VAR-D50.1")
    title = "Electric Vehicle (EV) Charger Installation at CP107, CP217, CP404, CP506, and CP508 (Optional)"
    _cache(conn, 250780, [dict(_reported(250780), title=title, closed_date="2024-01-31")])
    backfill_from_extraction(conn, "tpa")
    assert [tuple(r) for r in conn.execute("SELECT bid_price,result_stage FROM agency_bid")] == [
        ("$1,254,524.28", "Including optional car park 508")
    ]
    _cache(conn, 250779, [_reported(250779)])
    conn.execute("UPDATE agency_solicitation SET status='awarded'")
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 6
    assert not conn.execute("SELECT * FROM agency_award").fetchall()
    assert tuple(conn.execute("SELECT status,portal_url FROM agency_solicitation").fetchone()) == (None, None)
    base = dict(_reported(250773), title=link["title"], closed_date="2024-01-31")
    _cache(conn, 250773, [base, {}, {}, _reported(250773, 4)])
    before = list(conn.execute("SELECT * FROM extraction_cache"))
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert before == list(conn.execute("SELECT * FROM extraction_cache"))
        rows = list(conn.execute("SELECT bidder_name_raw,bid_price_numeric,status,result_stage FROM agency_bid"))
        assert len(rows) == 6
        assert {r[3] for r in rows} == {"Base bid excluding optional car park 508"}
        assert {r[0] for r in rows if r[2] == "non_compliant"} == {
            "Canada Construction Ltd.", "Bevcon Construction and Paving Ltd.",
        }
        assert dict((r[0], r[1]) for r in rows)["Energy Network Services Inc."] == 975284.60
        assert {tuple(r) for r in conn.execute(
            "SELECT supplier_name_raw,award_amount,award_date,staff_report_url FROM agency_award"
        )} == {
            ("Energy Network Services Inc.", "$975,284.60", "2024-11-29", _key(250773)[0]),
            ("Toronto Hydro Electrical Systems Limited", "$2,200,000.00", "2024-11-29", _key(250773)[0]),
        }
        assert conn.execute("SELECT portal_url FROM agency_solicitation WHERE native_ref=?",
                            (link["native_ref"],)).fetchone()[0] == link["portal_url"]
    _check_pending_pairs(conn, [250773, 250779, 250780])


def test_ev_missing_primary_price_does_not_suppress_consultant_submissions(conn):
    seed_buyers(conn)
    primary = _reported(250773)
    primary["bids"][0]["amount_raw"] = None
    _cache(conn, 250773, [primary])
    url, digest = _key(250779)
    data = review.review_contracts({"url": url, "sha256": digest}, [_reported(250779)], conn)[0]
    assert len(data["bids"]) == 6
    assert not data["awards"]


@pytest.mark.parametrize("index,initial,revised", [
    (2, "2024-01-31", "2024-10-04"),
    (3, "2024-02-02", "2024-10-22"),
])
def test_ev_post_tender_addendum_preserves_both_closing_dates(conn, index, initial, revised):
    buyer = seed_buyers(conn)["toronto-parking-authority"]
    link = _notice(conn, buyer, f"2024-CS-VAR-D50.{index}")
    assert link["closing_date"] == initial
    table = next(claim for _, claim in review._decisions()[_key(250773)] if claim["index"] == index)
    data = _claim(table["awards"], table["reference"], table["names"])
    _cache(conn, 250773, [{} for _ in range(index - 1)] + [dict(data, title=link["title"], closed_date=revised)])
    backfill_from_extraction(conn, "tpa")
    assert tuple(conn.execute(
        "SELECT s.closing_date,p.closing_date FROM agency_solicitation s JOIN portal_listing p USING(portal_url)"
    ).fetchone()) == (revised, initial)
    assert {r[0] for r in conn.execute("SELECT result_stage FROM agency_bid")} == {
        "Revised bid after post-tender addendum"
    }
    assert conn.execute("SELECT report_url FROM agency_award").fetchone()[0].endswith("=2024.PA12.10")


@pytest.mark.parametrize("title", [
    "Consultant Services to Support Phase 2 of TPA's EV Charging Infrastructure Program",
    "Consultant Services to Support Phase Two of Toronto Parking Authority's Electric Vehicle Charging Infrastructure Program",
])
def test_design_consulting_notice_agrees_with_either_reviewed_title(conn, title):
    buyer = seed_buyers(conn)["toronto-parking-authority"]
    link = _notice(conn, buyer, "2022-CS-VAR-1040.32.3")
    tender = _reported(225904)
    _cache(conn, 225904, [dict(tender, title=title)])
    backfill_from_extraction(conn, "tpa")
    assert tuple(conn.execute("SELECT native_ref,closing_date,portal_url FROM agency_solicitation").fetchone()) == (
        "2022-CS-VAR-1040.32.3", None, link["portal_url"]
    )


def test_advertising_licence_notice_excludes_later_noncompetitive_installation_work(conn):
    buyer = seed_buyers(conn)["toronto-parking-authority"]
    ref = "BD20231103"
    portal = ("https://www.merx.com/torontoparkingauthority/solicitations/"
              "Out-of-Home-Advertising-Toronto-Parking-Authority-GreenP-Parking-Garages/0000260747")
    title = "Out of Home Advertising Toronto Parking Authority (GreenP) Parking Garages"
    db.upsert_row(conn, PortalListing(buyer, portal, ref, title, closing_date="2024-01-22", source="merx"),
                  overwrite=False)
    url = "https://www.toronto.ca/legdocs/mmis/2026/pa/bgrd/backgroundfile-290561.pdf"
    sha = "44602d1a7b94ac08e3ddb8343f4dc4ceaf30702f0d2779883746d83a1f79330a"
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=sha), overwrite=False)
    work = _claim([("STATEMENTS MEDIA INC.", "$25,000")], ref)
    work["title"] = "Statements Media Digital Advertising Display (ESA connection / permitting / inspection)"
    db.mark_extracted(conn, sha, EXTRACTOR_VERSION, json.dumps({"contracts": [{}, {}, work]}))
    backfill_from_extraction(conn, "tpa")
    assert tuple(conn.execute("SELECT native_ref,portal_url FROM agency_solicitation").fetchone()) == (ref, None)
    assert all(link["native_ref"] != ref for link in reviewed_links("tpa_board"))


def test_scanned_price_tables_belong_to_the_original_approvals(conn):
    seed_buyers(conn)
    report = "https://www.toronto.ca/legdocs/mmis/2022/pa/bgrd/backgroundfile-226078.pdf"
    digest = "dc2c26ff5e0cc086227ae2794c985f692cc22502356694f6722b3d979d54e63f"
    db.upsert_row(conn, BackgroundPdf(report, kind="agency_board", sha256=digest), overwrite=False)
    contracts = [
        dict(_claim([("IBI Group", "$473,826.86")]), decision_date="2021-12-10",
             title="Electric Vehicle (EV) Charging Program Deployment Plan - consultant services to support development "
                   "of a deployment plan for Phase 1 (parking garages) and Phase 2 (surface parking facilities) EV "
                   "Charging Program, a pricing strategy and a long-term financial plan"),
        {},
        dict(_claim([("WSP Canada Inc.", "$350,000")]), decision_date="2022-03-17",
             title="Condition Assessment at 110 Queen Street West (Car Park 36)"),
        {},
        dict(_claim([("Melrose Paving Co. LTD.", "$290,000")]), decision_date="2022-03-10",
             title="Landscaping Enhancements at 242 Danforth Avenue (Car Park 277)"),
    ]
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    before = list(conn.execute("SELECT * FROM extraction_cache"))
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert list(conn.execute("SELECT * FROM extraction_cache")) == before
        assert {tuple(r) for r in conn.execute(
            "SELECT native_ref,award_amount,award_date,report_url FROM agency_award"
        )} == {
            ("5000-255", "$473,826.86", "2021-12-10", report),
            ("2021-CS-CP36-1040.32.1", "$350,000", "2022-03-17", report),
            ("5277-10", "$290,000", "2022-03-10", report),
        }
        offers = {r[0]: tuple(r)[1:] for r in conn.execute(
            "SELECT bidder_name_raw,bid_price_numeric,hst_basis,price_header,status FROM agency_bid"
        )}
        assert len(offers) == 12
        assert offers["Hatch Ltd."] == (None, None, None, "compliant")
        assert offers["AES Engineering Ltd."] == (227323, "excluding", "Total Fees", "non_compliant")
        assert offers["Sense Engineering (GTA) Ltd"] == (None, None, None, "withdrawn")
        assert offers["Melrose Paving Co. LTD."] == (238757.10, "excluding", "Total Fees", "compliant")


def test_scanned_sensor_and_closure_proposals_require_the_exact_companion_pdf(conn):
    seed_buyers(conn)
    base = "https://www.toronto.ca/legdocs/mmis/2024/pa/bgrd/backgroundfile-"
    summary, scan = base + "250808.pdf", base + "250809.pdf"
    digest = "0" * 64  # A different digest cannot establish the link.
    sha = "08fd9bd7163b4f9993f72d12cf48420917342bb5a5716649a54092c14f1d2994"
    db.upsert_row(conn, BackgroundPdf(scan, kind="agency_board", sha256=digest), overwrite=False)
    contracts = [
        dict(_claim([("Eleven X", "$483,626 excluding HST")]), decision_date="2024-08-30",
             title="Phase 2 Occupancy Project for In-Ground Sensors: Installation and operation of 450 in-ground "
                   "occupancy sensors within on-street paid parking spaces"),
        dict(_claim([("Sensen Networks Canada Limited", "$383,000 excluding HST")]), decision_date="2024-09-16",
             title="Real Time On-Street Parking Closure Monitoring: In field monitoring and mapping services to "
                   "identify, document, and consolidate closures of on-street paid parking stalls"),
        dict(_claim([], "ANOTHER", ["Other submission"]), bid_report_url=scan),
    ]
    _cache(conn, 250808, contracts)
    backfill_from_extraction(conn, "tpa")
    assert [tuple(r) for r in conn.execute("SELECT native_ref,report_url FROM agency_bid")] == [("ANOTHER", summary)]
    assert dict(conn.execute("SELECT native_ref,award_date FROM agency_award")) == {
        summary + "#1": "2024-08-30", summary + "#2": "2024-09-16",
    }
    conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (sha, scan))
    before = list(conn.execute("SELECT * FROM extraction_cache"))
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert list(conn.execute("SELECT * FROM extraction_cache")) == before
        assert {tuple(r) for r in conn.execute(
            "SELECT native_ref,bidder_name_raw,bid_price,report_url FROM agency_bid"
        )} == {
            ("RFP-PD-202405-01", "eleven-X", None, scan),
            ("RFP-PD-202405-01", "Electromega Ltd.", None, scan),
            ("RFP-PD-202405-02", "Sensen Networks Canada Limited", None, scan),
            ("RFP-PD-202405-02", "Super GeoAI Technology Inc", None, scan),
            ("ANOTHER", "Other submission", None, summary),
        }
        assert {tuple(r) for r in conn.execute(
            "SELECT native_ref,award_date,report_url FROM agency_award"
        )} == {
            ("RFP-PD-202405-01", "2024-08-30", summary), ("RFP-PD-202405-02", "2024-09-16", summary),
        }
        assert conn.execute("SELECT count(*) FROM agency_solicitation").fetchone()[0] == 3
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (scan,))
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 5
    conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (sha, scan))
    # A fresh current extraction of the summary already contains its own submissions.
    contracts[0]["bids"] = [{"supplier_name": "Fresh bidder"}]
    _cache(conn, 250808, contracts)
    backfill_from_extraction(conn, "tpa")
    assert {tuple(r) for r in conn.execute("SELECT bidder_name_raw,report_url FROM agency_bid")} == {
        ("Fresh bidder", summary), ("Other submission", summary),
        ("Sensen Networks Canada Limited", scan), ("Super GeoAI Technology Inc", scan),
    }


def test_demolition_repriced_before_execution_preserves_the_original_four_tenders_once(conn):
    seed_buyers(conn)
    previous = [{} for _ in range(5)]
    previous[3] = dict(_claim([("Schouten Excavating Inc.", "$400,000")]), decision_date="2022-03-08")
    _cache(conn, 226078, previous)
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT award_amount FROM agency_award").fetchone()[0] == "$400,000"
    new = [{} for _ in range(11)]
    new[2] = dict(_claim([("Schouten Excavating Inc", "$480,750")], "5673-11"), decision_date="2022-11-14")
    new[2]["bids"] = [
        dict(supplier_name=name, amount_raw=price, status="compliant")
        for name, price in [
            ("Schouten Excavating Inc", "$321,515"), ("Tri-Phase Group Inc", "$324,208"),
            ("Priestly Demolition Inc", "$329,000"), ("Delsan-Aim Environmental Services Inc", "$475,000"),
        ]
    ]
    _cache(conn, 235750, new)
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert [tuple(r) for r in conn.execute("SELECT native_ref,award_amount,award_date FROM agency_award")] == [
            ("5673-11", "$480,750", "2022-11-14"),
        ]
        assert [tuple(r) for r in conn.execute("SELECT native_ref FROM agency_solicitation")] == [("5673-11",)]
        assert sorted(r[0] for r in conn.execute("SELECT bid_price_numeric FROM agency_bid")) == [
            321515, 324208, 329000, 475000,
        ]
    _check_pending_pairs(conn, [226078, 235750])
    new[2]["bids"][0]["amount_raw"] = "$400,625"
    _cache(conn, 235750, new)
    backfill_from_extraction(conn, "tpa")
    assert {r[0] for r in conn.execute("SELECT award_amount FROM agency_award WHERE native_ref!='UNRELATED'")} == {"$400,000", "$480,750"}


def test_garage_contract_changes_use_increments_and_leave_original_consulting_bids_intact(conn):
    seed_buyers(conn)
    amendments = [
        _claim([("Heritage Restoration Inc.", "$12,005,943.42")], "2025-CON-CP150-B10"),
        dict(_claim([("Sense Engineering (GTA) Ltd.", "$1,052,260")], "2023-CS-CP150-B10"),
             title="Garage Restoration at 40 Larch Street (Car Park 150) - consulting contract amendment "
                   "(additional structural design, construction review and contract administration)"),
    ]
    _cache(conn, 287048, amendments)
    backfill_from_extraction(conn, "tpa")
    assert {tuple(r) for r in conn.execute(
        "SELECT native_ref,award_amount,award_date FROM agency_award"
    )} == {
        ("2025-CON-CP150-B10", "$6,760,000", "2026-05-29"),
        ("2023-CS-CP150-B10", "$500,000", "2026-05-29"),
    }
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()
    assert {r[0] for r in conn.execute("SELECT report_url FROM agency_award")} == {
        "https://secure.toronto.ca/council/agenda-item.do?item=2026.PA19.12",
    }
    title = ("Car Park 150 Garage Restoration: 40 Larch Street - Consultant services for Garage Restoration "
             "(design, tendering, and construction review/contract administration)")
    summary = [{} for _ in range(6)]
    summary[1] = dict(_claim([("Sense Engineering", "$471,850 excluding HST")]), decision_date="2024-06-26", title=title)
    _cache(conn, 249335, summary)
    backfill_from_extraction(conn, "tpa")
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()
    other = _claim([("Dunsky Energy + Climate Advisors", "$69,582.00")])
    other["bids"] = [dict(supplier_name="Dunsky Energy + Climate Advisors", amount_raw="$69,582.00", status="not_stated")]
    _cache(conn, 249334, [other])
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert {tuple(r) for r in conn.execute(
            "SELECT native_ref,bidder_name_raw,bid_price_numeric,report_url FROM agency_bid"
        )} == {("2023-CS-CP150-B10", name, price, _key(249334)[0]) for name, price in [
            ("Sense Engineering Ltd.", 391850), ("WSP Canada Inc.", 444405), ("Morrison Hershfield Ltd.", 475343),
            ("RJC Engineers", 482495), ("Engineering Link Incorporated", 497085),
        ]} | {(_key(249334)[0], "Dunsky Energy + Climate Advisors", 69582, _key(249334)[0])}
        assert {tuple(r) for r in conn.execute(
            "SELECT award_amount,award_date FROM agency_award WHERE native_ref='2023-CS-CP150-B10'"
        )} == {("$471,850 excluding HST", "2024-06-26"), ("$500,000", "2026-05-29")}
        assert tuple(conn.execute(
            "SELECT title,posted_date,closing_date FROM agency_solicitation WHERE native_ref='2023-CS-CP150-B10'"
        ).fetchone()) == (title, "2023-11-17", "2023-12-08")
    _check_pending_pairs(conn, [249334, 249335])


def test_pending_image_only_appendix_keeps_legacy_keys_and_empty_current_summary_retires_bids(conn):
    seed_buyers(conn)
    summary, _ = _key(250808)
    scan = "https://www.toronto.ca/legdocs/mmis/2024/pa/bgrd/backgroundfile-250809.pdf"
    sha = "08fd9bd7163b4f9993f72d12cf48420917342bb5a5716649a54092c14f1d2994"
    contracts = [
        dict(_claim([("Eleven X", "$483,626 excluding HST")]), decision_date="2024-08-30",
             title="Phase 2 Occupancy Project for In-Ground Sensors: Installation and operation of 450 in-ground "
                   "occupancy sensors within on-street paid parking spaces"),
        dict(_claim([("Sensen Networks Canada Limited", "$383,000 excluding HST")]), decision_date="2024-09-16",
             title="Real Time On-Street Parking Closure Monitoring: In field monitoring and mapping services to "
                   "identify, document, and consolidate closures of on-street paid parking stalls"),
        {},
    ]
    _cache(conn, 250808, contracts)
    backfill_from_extraction(conn, "tpa")
    old = list(conn.execute("SELECT id,native_ref FROM agency_award ORDER BY id"))
    assert {r[1] for r in old} == {summary + "#1", summary + "#2"}
    db.upsert_row(conn, BackgroundPdf(scan, kind="agency_board", sha256="pending"), overwrite=False)
    _cache(conn, 287048, [_claim([("Unrelated", "$25")], "OTHER")])
    backfill_from_extraction(conn, "tpa")
    assert list(conn.execute("SELECT id,native_ref FROM agency_award WHERE report_url=? ORDER BY id", (summary,))) == old
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()
    conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (sha, scan))
    backfill_from_extraction(conn, "tpa")
    bids = list(conn.execute("SELECT id,native_ref FROM agency_bid ORDER BY id"))
    assert len(bids) == 4
    # An unrelated current report must not unlock an in-flight replacement.
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (scan,))
    _cache(conn, 250808, [])
    backfill_from_extraction(conn, "tpa")
    assert list(conn.execute("SELECT id,native_ref FROM agency_bid ORDER BY id")) == bids
    # The empty response is current. No other bidders can trigger a general sweep.
    conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (sha, scan))
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert not conn.execute("SELECT * FROM agency_bid").fetchall()
        assert [tuple(r) for r in conn.execute("SELECT native_ref FROM agency_award")] == [("OTHER",)]
        assert [tuple(r) for r in conn.execute("SELECT native_ref FROM agency_solicitation")] == [("OTHER",)]


def test_reviewed_notice_requires_the_printed_reference_and_same_posting_date(conn):
    buyer = seed_buyers(conn)["toronto-parking-authority"]
    ref = "2021-CS-VAR-1040.32.1"
    title = ("EV Charging Site Readiness Assessments - consultant services to assess hydro infrastructure and "
             "capacity across 25 TPA facilities")
    original = dict(_claim([("WSP Canada Inc.", "$355,925")]), title=title, decision_date="2021-11-22")
    _cache(conn, 226078, [{}, original, {}, {}, {}])
    portal = ("https://www.merx.com/torontoparkingauthority/solicitations/"
              "Electric-Vehicle-EV-Site-Readiness-Assessments/0000209492")
    db.upsert_row(conn, PortalListing(
        buyer, portal, ref, "Electric Vehicle (EV) Site Readiness Assessments", posted_date="2021-10-02",
        closing_date="2021-10-29", source="merx",
    ), overwrite=False)
    backfill_from_extraction(conn, "tpa")
    assert tuple(conn.execute("SELECT native_ref,posted_date,closing_date,portal_url FROM agency_solicitation")
                 .fetchone()) == (ref, "2021-10-01", None, None)
    conn.execute("UPDATE portal_listing SET posted_date='2021-10-01'")
    backfill_from_extraction(conn, "tpa")
    assert tuple(conn.execute("SELECT native_ref,posted_date,closing_date,portal_url FROM agency_solicitation")
                 .fetchone()) == (ref, "2021-10-01", None, portal)
    assert {tuple(r) for r in conn.execute(
        "SELECT bidder_name_raw,status,bid_price FROM agency_bid"
    )} == {
        ("AECOM Canada Ltd.", "non_compliant", "$179,699.00"),
        ("WSP Canada Inc.", "compliant", "$355,925.00"),
        ("CIMA Canada Inc.", "compliant", "$455,289.25"),
    }


def test_inherited_city_and_police_contracts_leave_only_parking_purchases(conn):
    seed_buyers(conn)
    _cache(conn, 168959, [_reported(168959)])
    _cache(conn, 289563, [_reported(289563)])
    _cache(conn, 260688, [{}, _claim([("Steer Davies Gleave North America Inc.", "$250,725.00")])])
    purchase = _reported(119785, 2)
    changed = _reported(119785)
    changed["bids"][0]["amount_raw"] = "$1"
    _cache(conn, 119785, [changed, purchase])
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT COUNT(*) FROM agency_bid WHERE native_ref='1185778-16'").fetchone()[0] == 3

    _cache(conn, 119785, [_reported(119785), purchase])
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert not conn.execute("SELECT * FROM agency_bid").fetchall()
        assert {tuple(r) for r in conn.execute(
            "SELECT native_ref, award_amount, award_date FROM agency_award"
        )} == {
            (_key(260688)[0] + "#2", "$250,725.00", None),
            (_key(119785)[0] + "#2", "$438,435.90", "2018-08-24"),
            (_key(119785)[0] + "#2", "$94,228.52", "2018-08-24"),
        }
        assert conn.execute("SELECT COUNT(*) FROM agency_solicitation").fetchone()[0] == 2


def test_parking_group_is_separate_from_eight_citywide_proposals_and_two_city_awards(conn):
    seed_buyers(conn)
    _cache(conn, 289567, [_reported(289567)])
    backfill_from_extraction(conn, "tpa")
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()
    assert not conn.execute("SELECT * FROM agency_award").fetchall()
    _cache(conn, 289566, [_reported(289566)])
    backfill_from_extraction(conn, "tpa")
    assert {tuple(r) for r in conn.execute(
        "SELECT native_ref,bidder_name_raw,bid_price,lot,report_url FROM agency_bid"
    )} == {("DOC5179720264", name, None, "Property Group 3", _key(289567)[0])
           for name in ["Ainsworth Inc.", "Standard Mechanical Systems Ltd"]}
    assert [tuple(r) for r in conn.execute(
        "SELECT award_date,award_amount,report_url,staff_report_url FROM agency_award"
    )] == [("2026-07-24", "$800,227", "https://secure.toronto.ca/council/agenda-item.do?item=2026.PA20.9",
            _key(289566)[0])]
    _check_pending_pairs(conn, [289566, 289567])


def test_facility_evaluations_are_three_offers_per_car_park_and_two_contracts(conn):
    buyer = seed_buyers(conn)["toronto-parking-authority"]
    link = next(x for x in reviewed_links("tpa_board") if x["native_ref"] == "RFT-OPS2026-01")
    listing = PortalListing(
        buyer, link["portal_url"], "OPS2026-01-Wayfinding", "Wayfinding Signage Upgrades: Construction and Installation",
        posted_date="2026-03-30", closing_date="2026-05-22", source="merx",
    )
    db.upsert_row(conn, listing, overwrite=False)
    contract = dict(_reported(289558), title=link["title"], posted_date="2026-03-30", closed_date="2026-05-22")
    changed = dict(contract, bids=[dict(b) for b in contract["bids"]])
    changed["bids"][1]["amount_raw"] = "CP 26 $369,604.06"
    _cache(conn, 289558, [changed])
    backfill_from_extraction(conn, "tpa")
    assert [r[0] for r in conn.execute("SELECT lot FROM agency_bid")] == [None] * 3

    _cache(conn, 289558, [contract])
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert {tuple(r) for r in conn.execute(
            "SELECT lot,COUNT(DISTINCT bidder_name_raw),COUNT(bid_price_numeric) FROM agency_bid GROUP BY lot"
        )} == {(f"CP {n}", 3, 3) for n in [261, 26, 34, 42, 286]}
        assert {tuple(r) for r in conn.execute(
            "SELECT bidder_name_raw,bid_price FROM agency_bid WHERE lot='CP 286'"
        )} == {("Philcan Group", "$145,011.31"), ("Sign Network", "$261,087.93"), ("Almon Equipment", "$294,400.00")}
        assert {tuple(r) for r in conn.execute("SELECT award_date,award_amount FROM agency_award")} == {
            ("2026-07-24", "$650,405.79"), ("2026-07-24", "$603,542.98"),
        }
        assert conn.execute("SELECT portal_url FROM agency_solicitation").fetchone()[0] == link["portal_url"]


def test_scanned_base_fees_and_superseded_emergency_work_are_separate(conn):
    seed_buyers(conn)
    _cache(conn, 257137, [_reported(257137), _reported(257137, 2)])
    backfill_from_extraction(conn, "tpa")
    assert {r[0] for r in conn.execute("SELECT award_amount FROM agency_award")} == {"$382,700", "$188,817.35"}
    _cache(conn, 259262, [{}] * 7 + [_reported(259262, 8)])
    backfill_from_extraction(conn, "tpa")
    assert {tuple(r) for r in conn.execute(
        "SELECT bidder_name_raw,bid_price,hst_basis FROM agency_bid WHERE native_ref='2025-CON-CP286-B10'"
    )} == {(name, price, "excluding") for name, price in [
        ("Maxim Group General Contracting Ltd.", "$382,700.00"), ("The Restorers Group Inc.", "$427,580.00"),
        ("Macdero Construction (Ontario) Ltd.", "$428,700.00"), ("Heritage Restoration Inc.", "$445,807.00"),
        ("Complete Concrete Restoration Ltd.", "$475,900.00"),
    ]}
    assert {tuple(r) for r in conn.execute("SELECT native_ref,award_amount,award_date FROM agency_award")} == {
        ("2025-CON-CP286-B10", "$382,700", "2025-05-12"), (_key(259262)[0] + "#8", "$228,620.34", "2025-07-29"),
    }
    _check_pending_pairs(conn, [257137, 259262])


def test_decision_date_and_increase_do_not_replace_the_original_offer(conn):
    seed_buyers(conn)
    _cache(conn, 249353, [_reported(249353)])
    _cache(conn, 250769, [_reported(250769)])
    _cache(conn, 287034, [_reported(287034), _reported(287034, 2)])
    _cache(conn, 291208, [_reported(291208)])
    backfill_from_extraction(conn, "tpa")
    assert {tuple(r) for r in conn.execute("SELECT native_ref,award_date,award_amount FROM agency_award")} == {
        ("2024-CS-CP404-C10", "2024-10-18", "$522,500"), ("2024-CS-CP404-C10", "2026-05-29", "$150,000"),
        ("2026-CON-CP404-C10", "2026-05-29", "$4,454,982.72"), ("2023-CS-CP43-B10", "2024-11-29", "$318,039"),
        ("2026-CON-VAR-D5010", "2026-12-08", "$799,900"),
    }
    assert [tuple(r) for r in conn.execute(
        "SELECT bidder_name_raw,bid_price,status FROM agency_bid WHERE native_ref='2026-CON-VAR-D5010'"
    )] == [("Complete Concrete Restoration Ltd.", None, "compliant")]
    assert [r[0] for r in conn.execute(
        "SELECT bid_price FROM agency_bid WHERE bidder_name_raw='Barry Bryan Associates'"
    )] == ["$ 524,500.00"]


def test_bike_share_fee_columns_and_warranty_options_retain_one_evaluation_per_term(conn):
    seed_buyers(conn)
    _cache(conn, 145360, [_reported(145360)])
    backfill_from_extraction(conn, "tpa")
    assert not conn.execute("SELECT * FROM agency_award").fetchall()
    assert {r[0] for r in conn.execute("SELECT bidder_name_raw FROM agency_bid")} == {
        "8D Technologies", "Bewegen", "PBSC Urban Solutions Inc.",
    }
    _cache(conn, 145361, [_reported(145361)])
    _cache(conn, 145369, [_reported(145369), _reported(145369, 2)])
    _cache(conn, 141506, [_reported(141506)])
    _cache(conn, 229483, [_reported(229483)])
    _cache(conn, 229602, [_reported(229602)])
    backfill_from_extraction(conn, "tpa")
    assert {tuple(r) for r in conn.execute("SELECT lot,COUNT(*) FROM agency_bid GROUP BY lot")} == {
        ("5 Year Warranty", 3), ("10 Year Warranty", 3), ("Monthly Fees", 4), ("Incremental Fees", 4), (None, 1),
    }
    assert {tuple(r) for r in conn.execute(
        "SELECT bidder_name_raw,lot,bid_price_numeric,report_url FROM agency_bid "
        "WHERE bidder_name_raw IN ('8D Technologies','Shift Transit Inc.','Alta Planning + Design')"
    )} == {
        ("8D Technologies", "5 Year Warranty", 6590390, _key(145361)[0]),
        ("8D Technologies", "10 Year Warranty", 7799563, _key(145361)[0]),
        ("Shift Transit Inc.", "Monthly Fees", 461700, _key(141506)[0]),
        ("Shift Transit Inc.", "Incremental Fees", 1496, _key(141506)[0]),
        ("Alta Planning + Design", None, None, _key(229602)[0]),
    }
    assert {tuple(r) for r in conn.execute("SELECT award_date,award_amount FROM agency_award")} == {
        ("2016-02-25", None), ("2020-02-03", "$11,250,000"), ("2020-01-14", "$42,244,200"), (None, None),
    }
    _check_pending_pairs(conn, [145360, 145361, 145369, 229483, 229602])


def test_mobile_payment_shortlist_amount_belongs_to_original_competition(conn):
    seed_buyers(conn)
    _cache(conn, 135880, [_reported(135880)])
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert {tuple(r) for r in conn.execute(
            "SELECT bidder_name_raw,bid_price,hst_basis FROM agency_bid"
        )} == {("PassportParking LLC", "$2,237,500", None), ("Mobile!Now", None, None),
               ("Gtechna/Parkmobile", None, None)}
        assert {tuple(r) for r in conn.execute(
            "SELECT native_ref,supplier_name_raw,award_amount,award_date FROM agency_award"
        )} == {
            (_key(135880)[0], "Passport Parking Inc.", "approximately $6,000,000", "2019-07-23"),
            ("14-012", "Borden Ladner Gervais", "$60,000", "2014-02-27"),
        }
        legal = conn.execute("SELECT title FROM agency_solicitation WHERE native_ref='14-012'").fetchone()[0]
        assert "Legal services" in legal and "ceiling" in legal


def test_gated_mobile_notice_links_only_the_unique_original_competition(conn):
    buyer = seed_buyers(conn)["toronto-parking-authority"]
    notice = "https://www.merx.com/public/supplier/interception/view-notice/879565045"
    dates = dict(posted_date="2013-08-30", closing_date="2013-10-30")
    db.upsert_row(conn, PortalListing(buyer, notice, "RFP-2013-Mobile-001", "RFP - Mobile Parking Payments",
                                     **dates, source="merx", result_notice="legacy_gated"), overwrite=False)
    for number in (135880, 249350):
        _cache(conn, number, [_reported(number)])
    db.upsert_row(conn, PortalListing(buyer, "https://example.org/other", "OTHER", **dates,
                                     source="merx"), overwrite=False)
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT COUNT(portal_url) FROM agency_solicitation").fetchone()[0] == 0
    conn.execute("DELETE FROM portal_listing WHERE native_ref='OTHER'")
    conn.execute("""INSERT INTO agency_solicitation(buyer_id,native_ref,posted_date,closing_date,source)
                    VALUES (?,'SECOND','2013-08-30','2013-10-30','tpa_board')""", (buyer,))
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT COUNT(portal_url) FROM agency_solicitation").fetchone()[0] == 0
    conn.execute("DELETE FROM agency_solicitation WHERE native_ref='SECOND'")
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert [tuple(r) for r in conn.execute(
            "SELECT native_ref,portal_url FROM agency_solicitation WHERE portal_url IS NOT NULL"
        )] == [(_key(135880)[0], notice)]
        assert tuple(conn.execute("SELECT native_ref,result_notice FROM portal_listing").fetchone()) == (
            "RFP-2013-Mobile-001", "legacy_gated")
        assert [tuple(r) for r in conn.execute(
            "SELECT supplier_name_raw,award_amount,lot,report_url FROM agency_award WHERE award_date='2014-06-23'"
        )] == [("Passport Parking Inc.", None, "Original mobile payments agreement", _key(249350)[0])]
    _check_pending_pairs(conn, [135880, 249350])


@pytest.mark.parametrize("missing", [135880, 249350])
def test_empty_mobile_report_withdraws_its_own_approvals(conn, missing):
    seed_buyers(conn)
    for number in (135880, 249350):
        _cache(conn, number, [_reported(number)])
    backfill_from_extraction(conn, "tpa")
    _cache(conn, missing, [])
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        dates = sorted(r[0] for r in conn.execute("SELECT award_date FROM agency_award"))
        assert dates == (["2024-10-18"] if missing == 135880 else ["2014-02-27", "2019-07-23"])
        assert conn.execute("SELECT COUNT(*) FROM agency_bid").fetchone()[0] == (0 if missing == 135880 else 3)
    _cache(conn, missing, [_reported(missing)])
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT COUNT(*) FROM agency_award").fetchone()[0] == 4
    assert conn.execute("SELECT COUNT(*) FROM agency_solicitation").fetchone()[0] == 2


@pytest.mark.parametrize("number", [135880, 291208])
def test_empty_current_report_withdraws_reviewed_firms_even_without_other_bids(conn, number):
    seed_buyers(conn)
    _cache(conn, number, [_reported(number)])
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT COUNT(*) FROM agency_bid").fetchone()[0] == (3 if number == 135880 else 1)
    _cache(conn, number, [])
    backfill_from_extraction(conn, "tpa")
    for table in ("agency_bid", "agency_award", "agency_solicitation"):
        assert not conn.execute(f"SELECT * FROM {table}").fetchall()


@pytest.mark.parametrize("pair", [(135880, 249350), (159083, 244119), (249350,), (244119,)])
def test_empty_mobile_or_card_renewal_retires_matched_and_standalone_approvals(conn, pair):
    seed_buyers(conn)
    for number in pair:
        _cache(conn, number, [_reported(number)])
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT COUNT(*) FROM agency_award").fetchone()[0] >= len(pair)
    for number in pair:
        _cache(conn, number, [])
    backfill_from_extraction(conn, "tpa")
    for table in ("agency_bid", "agency_award", "agency_solicitation"):
        assert not conn.execute(f"SELECT * FROM {table}").fetchall()


def test_licence_notice_only_matches_original_competition(conn):
    buyer = seed_buyers(conn)["toronto-parking-authority"]
    portal = ("https://www.merx.com/torontoparkingauthority/solicitations/"
              "Out-of-Home-Advertising-Toronto-Parking-Authority-GreenP-Parking-Garages/0000260747")
    listing = PortalListing(
        buyer, portal, "BD20231103", "Out of Home Advertising Toronto Parking Authority (GreenP) Parking Garages",
        posted_date="2023-12-04", closing_date="2024-01-22", source="merx",
    )
    db.upsert_row(conn, listing, overwrite=False)
    title = "Out-of-Home Advertising Services and Sales Within Toronto Parking Authority Indoor Parking Garages"
    contract = dict(_reported(244120), title=title, posted_date="2023-12-04", closed_date="2024-01-22")
    _cache(conn, 244120, [contract])
    backfill_from_extraction(conn, "tpa")
    assert [tuple(r) for r in conn.execute(
        "SELECT native_ref,portal_url FROM agency_solicitation"
    )] == [(_key(244120)[0], portal)]


def test_submission_compliance_and_technical_results_are_distinct(conn):
    seed_buyers(conn)
    for doc in (199517, 249353):
        _cache(conn, doc, [_reported(doc)])
    _cache(conn, 244080, [_reported(244080), _reported(244080, 2)])
    backfill_from_extraction(conn, "tpa")
    assert {tuple(r) for r in conn.execute(
        "SELECT bidder_name_raw, result_stage FROM agency_bid WHERE status='non_compliant'"
    )} == {(name, "Passed Phase 1, failed Phase 2 technical evaluation")
           for name in ["Paul Didur Architect Inc.", "Ziyutec", "Dillon Consulting"]}
    assert tuple(conn.execute(
        "SELECT bid_price,status FROM agency_bid WHERE bidder_name_raw='Precise ParkLink Inc.'"
    ).fetchone()) == ("$977,100.82", "compliant")
    assert conn.execute(
        "SELECT award_amount FROM agency_award WHERE native_ref='2024-CON-VAR-D50.4'"
    ).fetchone()[0] == "$977,100.83"


def test_2017_elevator_tender_has_one_award_and_non_additive_site_prices(conn):
    seed_buyers(conn)
    _cache(conn, 105900, [_reported(105900)])
    _cache(conn, 105901, [_reported(105901)])
    backfill_from_extraction(conn, "tpa")
    award, = conn.execute("SELECT * FROM agency_award")
    assert award["award_amount"] == "$792,000.00"
    assert award["award_date"] == "2017-08-17"
    assert award["report_url"].endswith("=2017.PA2.2")
    _cache(conn, 287031, [_reported(287031)])
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        earlier, = conn.execute("SELECT * FROM agency_award WHERE native_ref != 'RFPEM20250901'")
        assert earlier["award_date"] == "2017-08-17"
        assert earlier["staff_report_url"] == _key(105900)[0]
        assert earlier["report_url"].endswith("item=2017.PA2.2")
        assert conn.execute("SELECT count(*) FROM agency_solicitation").fetchone()[0] == 2
        bids = list(conn.execute("SELECT * FROM agency_bid WHERE native_ref=?", (earlier["native_ref"],)))
        assert len(bids) == 52
        assert len({r["bidder_name_raw"] for r in bids}) == 4
        assert {r["report_url"] for r in bids} == {_key(105900)[0]}
        assert sum(r["status"] == "disqualified" for r in bids) == 1
        missing, = [r for r in bids if r["status"] == "no_bid"]
        assert (missing["bidder_name_raw"], missing["lot"], missing["bid_price"]) == (
            "Vertical Motion Inc.", "Car park 1", None,
        )
        assert all(r["hst_basis"] == "excluding" for r in bids if r["bid_price"])
        direct = {r["lot"]: r for r in bids if r["bidder_name_raw"] == "Direct Elevator Service Ltd."}
        assert direct["Car park 34"]["bid_price"] == "$4,770"
        assert "warranty" in direct["Car park 261"]["result_stage"]
        assert direct["Monthly total"]["bid_price"] == "$23,835.00"
        assert direct[None]["bid_price"] == "$1,430,100.00"
        assert sum(r["bid_price_numeric"] for r in direct.values()
                   if r["result_stage"] == "Monthly site price (active)") == 19860


def test_elevator_consultant_alone_does_not_turn_a_monthly_quote_into_an_award(conn):
    seed_buyers(conn)
    _cache(conn, 105901, [_reported(105901)])
    backfill_from_extraction(conn, "tpa")
    assert not conn.execute("SELECT * FROM agency_award").fetchall()
    assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 4
    assert conn.execute("SELECT bid_price FROM agency_bid WHERE bidder_name_raw='Quality Allied'").fetchone()[0] == (
        "$13,200"
    )
    changed = _reported(105900)
    changed["bids"][0]["amount_raw"] = "$1"
    _cache(conn, 105900, [changed])
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 8
    _cache(conn, 105900, [_reported(105900)])
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 52
    assert conn.execute("SELECT count(*) FROM agency_solicitation").fetchone()[0] == 1


def test_cp279_uses_attachment_number_only_after_matching_both_tender_tables(conn):
    seed_buyers(conn)
    _cache(conn, 113801, [_reported(113801)])
    backfill_from_extraction(conn, "tpa")
    assert tuple(conn.execute(
        "SELECT native_ref,award_date,report_url,staff_report_url FROM agency_award"
    ).fetchone()) == (_key(113801)[0], "2018-04-16",
                      "https://secure.toronto.ca/council/agenda-item.do?item=2018.PA10.5", _key(113801)[0])
    altered = _reported(113802)
    altered["bids"][1]["status"] = "disqualified"
    _cache(conn, 113802, [altered])
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 12
    _cache(conn, 113802, [_reported(113802)])
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        award, = conn.execute(
            "SELECT native_ref, award_date, award_amount, report_url, staff_report_url FROM agency_award"
        )
        assert tuple(award) == ("5279-10", "2018-04-16", "$423,718.50",
                                "https://secure.toronto.ca/council/agenda-item.do?item=2018.PA10.5", _key(113801)[0])
        assert conn.execute("SELECT count(*) FROM agency_solicitation").fetchone()[0] == 1
        bids = list(conn.execute("SELECT * FROM agency_bid"))
        assert len(bids) == 6 and sum(r["status"] == "no_bid" for r in bids) == 5
        melrose, = [r for r in bids if r["bid_price"]]
        assert melrose["hst_basis"] == "excluding" and melrose["status"] == "compliant"
        assert melrose["bid_price"] == "$423,718.50"
    before = list(conn.execute("SELECT * FROM agency_bid ORDER BY id"))
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (_key(113802)[0],))
    backfill_from_extraction(conn, "tpa")
    assert list(conn.execute("SELECT * FROM agency_bid ORDER BY id")) == before


def test_evaluated_terms_and_optional_years_preserve_their_own_totals_and_tax_evidence(conn):
    seed_buyers(conn)
    for doc in (238129, 287031):
        _cache(conn, doc, [_reported(doc)])
    backfill_from_extraction(conn, "tpa")
    elevators = list(conn.execute("SELECT * FROM agency_bid WHERE native_ref='RFPEM20250901'"))
    assert len(elevators) == 4 and all(b["hst_basis"] == "excluding" for b in elevators)
    assert {b["bid_price"] for b in elevators if b["lot"] == "Monthly total"} == {"$33,251.00", "$37,075.00"}
    assert {b["bid_price"] for b in elevators if not b["lot"]} == {"$1,927,280.01", "$2,362,034.52"}
    winter = list(conn.execute("SELECT * FROM agency_bid WHERE native_ref='FM 2023-04'"))
    assert len(winter) == 8 and all(not b["hst_basis"] for b in winter)
    assert {b["lot"]: b["bid_price"] for b in winter if b["bidder_name_raw"].startswith("Across")} == {
        None: "$2,423,776.05", "2023–2024": "$1,197,000.00", "2024–2025": "$1,226,776.05",
        "2025–2026 (option)": "$1,256,656.90",
    }
    assert sum(b["bid_price"] == "$5,294,532.60" for b in winter) == 3
    assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == 2


def test_repeated_consulting_selections_preserve_unrelated_sap_and_bike_equipment(conn):
    seed_buyers(conn)
    bikes = _claim([("PBSC Urban Solutions Inc.", "$3,038,726")])
    sap = _claim([("SAP Canada", None)])
    _cache(conn, 199513, [bikes, _reported(199513, 2)])
    _cache(conn, 239199, [_reported(239199, 1), sap])
    for doc in (239201, 245730):
        _cache(conn, doc, [_reported(doc)])
    backfill_from_extraction(conn, "tpa")
    for doc in (229602, 229483, 199512, 239192, 240650):
        _cache(conn, doc, [_reported(doc)])
    _cache(conn, 239193, [{}, {}, {}, _reported(239193, 4)])
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        rows = list(conn.execute("SELECT * FROM agency_award"))
        assert len(rows) == 5
        assert {r["supplier_name_raw"] for r in rows} == {
            "PBSC Urban Solutions Inc.", "Alta Planning + Design", "SAP Canada", "Deloitte LLP", "KPMG LLP",
        }
        assert {r["award_amount"] for r in rows} == {None, "$3,038,726"}
        assert not any(r["award_date"] for r in rows)
        bids = list(conn.execute("SELECT * FROM agency_bid ORDER BY bidder_name_raw"))
        assert [(b["bidder_name_raw"], b["report_url"]) for b in bids] == [
            ("Alta Planning + Design", _key(229602)[0]),
            ("Deloitte LLP", _key(239193)[0]),
            ("KPMG LLP", _key(240650)[0]),
        ]
        assert not any(b["bid_price"] for b in bids)
        assert conn.execute("SELECT count(*) FROM agency_solicitation").fetchone()[0] == 5
    _check_pending_pairs(conn, [199513, 239193, 240650])


def test_risk_consultant_update_cannot_hide_a_different_engagement(conn):
    seed_buyers(conn)
    _cache(conn, 240650, [_reported(240650)])
    _cache(conn, 239201, [dict(_reported(239201), title="Separate loyalty work")])
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == 2


def test_marketing_passes_are_per_category_and_dig_did_not_make_the_roster(conn):
    seed_buyers(conn)
    _cache(conn, 199529, [_reported(199529)])
    backfill_from_extraction(conn, "tpa")
    results = list(conn.execute(
        "SELECT bidder_name_raw,lot,status,result_stage,bid_price,report_url FROM agency_bid"
    ))
    assert len(results) == 28
    assert sum(r["status"] == "compliant" for r in results) == 13
    assert sum(r["status"] == "non_compliant" for r in results) == 15
    assert {(r["bid_price"], r["report_url"]) for r in results} == {(None, _key(199529)[0])}
    assert {(r["lot"], r["result_stage"]) for r in results if r["bidder_name_raw"] == "DIG Insights Inc."} == {
        ("Category 3 - Market Research Partner", "Passed category evaluation, eliminated on hourly fees"),
    }
    assert {r["bidder_name_raw"] for r in results if r["bidder_name_raw"].startswith("Sid Lee")} == {
        "Sid Lee", "Sid Lee PR",
    }
    awards = list(conn.execute("SELECT supplier_name_raw,lot,award_amount,award_date FROM agency_award"))
    assert len(awards) == 12 and len({r[0] for r in awards}) == 10
    assert all(not r[2] and r[3] == "2022-02-18" and r[0] != "DIG Insights Inc." for r in awards)
    assert conn.execute("SELECT DISTINCT report_url FROM agency_award").fetchone()[0].endswith("=2022.PA28.9")
    for name, categories in (("Cundari Group Ltd.", {1}), ("Kraftwrk Inc.", {5}), ("16x9 Inc.", {1, 5})):
        assert {int(r[1].split()[1]) for r in awards if r[0] == name} == categories
        assert {int(r[1].split()[1]) for r in results if r[0] == name and r[2] == "compliant"} == categories


def test_marketing_recaps_have_one_roster_and_one_confirmed_lang_amendment(conn):
    seed_buyers(conn)
    for n in (228833, 229463):
        _cache(conn, n, [_reported(n), _reported(n, 2)])
    for n in (229507, 249354):
        _cache(conn, n, [_reported(n)])
    backfill_from_extraction(conn, "tpa")
    # All four recaps print the old category roster. A request following a
    # deferral does not establish approval of the separate sponsorship change.
    assert tuple(conn.execute(
        "SELECT count(*),count(lot),count(award_amount),min(award_date),max(award_date) FROM agency_award"
    ).fetchone()) == (12, 12, 0, "2022-02-18", "2022-02-18")
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()
    _cache(conn, 199529, [_reported(199529)])
    _cache(conn, 230203, [])
    _cache(conn, 260730, [_reported(260730)])
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert {r[0] for r in conn.execute("SELECT native_ref FROM agency_solicitation")} == {
            "BD-20211008", _key(229463)[0] + "#2", _key(260730)[0],
        }
        assert {tuple(r) for r in conn.execute(
            "SELECT award_date,substr(report_url,-11),staff_report_url,count(*),count(lot),count(award_amount) "
            "FROM agency_award GROUP BY 1,2,3"
        )} == {
            ("2022-02-18", "2022.PA28.9", _key(199529)[0], 12, 12, 0),
            ("2022-09-29", "2022.PA32.6", _key(229463)[0], 1, 0, 0),
            ("2025-12-12", "2025.PA17.6", _key(260730)[0], 14, 14, 0),
        }
        assert [tuple(r) for r in conn.execute(
            "SELECT supplier_name_raw FROM agency_award WHERE award_date='2022-09-29'"
        )] == [("Lang Partnerships Network",)]
        assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 42
    # Direct PA28.9 approval makes the subsequent 2025 roster independent.
    _check_pending_pairs(conn, [199529, 228833, 229463, 229507, 230203, 249354, 260730], independent=(260730,))


def test_new_marketing_roster_preserves_named_proposals_and_confirms_old_selection(conn):
    seed_buyers(conn)
    for n in (260730, 199529):
        _cache(conn, n, [_reported(n)])
    backfill_from_extraction(conn, "tpa")
    assert tuple(conn.execute(
        "SELECT count(*),min(award_date),max(award_date) FROM agency_award WHERE native_ref='BD-20211008'"
    ).fetchone()) == (12, "2022-02-18", "2022-02-18")
    new = _key(260730)[0]
    rows = list(conn.execute(
        "SELECT bidder_name_raw,lot,status,bid_price,result_stage FROM agency_bid WHERE native_ref=?", (new,)
    ))
    assert len(rows) == 14 and len({r[0] for r in rows}) == 12
    assert {(r[2], r[3], r[4]) for r in rows} == {("not_stated", None, "Selected RFP proposal")}
    assert {tuple(r[:2]) for r in rows} == {tuple(r) for r in conn.execute(
        "SELECT supplier_name_raw,lot FROM agency_award WHERE native_ref=?", (new,)
    )}
    assert {r[1].split()[1] for r in rows if r[0] == "Publicis Canada Inc"} == {"1", "5"}
    assert {r[1].split()[1] for r in rows if r[0] == "Earnscliffe Strategy Group"} == {"4", "5"}


def test_changed_marketing_evaluation_or_recipients_do_not_replace_a_matching_recap(conn):
    seed_buyers(conn)
    source = _reported(199529)
    source["bids"][0]["status"] = "not_stated"
    roster = _reported(260730)
    roster["awards"][2]["amount_raw"] = "$1"
    _cache(conn, 199529, [source])
    _cache(conn, 260730, [roster])
    _cache(conn, 229507, [_reported(229507)])
    backfill_from_extraction(conn, "tpa")
    assert tuple(conn.execute("SELECT count(*),count(lot) FROM agency_bid").fetchone()) == (19, 0)
    assert {tuple(r) for r in conn.execute(
        "SELECT native_ref,count(*),count(lot),count(award_amount) FROM agency_award GROUP BY 1"
    )} == {
        ("BD-20211008", 10, 0, 0), (_key(260730)[0], 12, 0, 1), (_key(229507)[0], 12, 12, 0),
    }


def test_planning_extension_requires_contract_summary_for_date_and_pricing_omission(conn):
    seed_buyers(conn)
    names = review._delegations()[_key(260688)]["items"][4]["memo_roster"]
    memo = [{} for _ in range(7)]
    memo[4] = dict(_claim([(name, None) for name, _ in names]), decision_date="2025-09-19",
                   title="Planning Services Vendor of Record Agreement – one-year extension to September 30, 2026")
    _cache(conn, 260688, memo)
    summary = [{} for _ in range(7)]
    summary[4] = dict(_claim([("Multiple vendors", "$475,000.00")]), decision_date="2025-09-18",
                      title="Planning Services Contract 1-Year Extension "
                            "(Planning Services Vendor of Record Agreement, awarded in 2022)")
    for state in ("memo", "mismatch", "approved"):
        if state == "approved":
            summary[4]["decision_date"] = "2025-09-19"
        if state != "memo":
            _cache(conn, 260699, summary)
        backfill_from_extraction(conn, "tpa")
        assert not conn.execute("SELECT * FROM agency_bid").fetchall()
        rows = list(conn.execute(
            "SELECT supplier_name_raw,lot,award_date,award_amount,value_confidential FROM agency_award"
        ))
        assert len(rows) == 11 and len({r[0] for r in rows}) == 7
        assert {r[1].split()[1] for r in rows if r[0] == "IBI Group Inc. (now Arcadis)"} == {"1", "2", "3"}
        assert {r[1].split()[1] for r in rows if r[0] == "Mott MacDonald Canada Inc."} == {"2", "4"}
        approval = ("2025-09-19", None, 1) if state == "approved" else (None, None, 0)
        assert {tuple(r[2:]) for r in rows} == {approval}
    assert {tuple(r) for r in conn.execute("SELECT report_url,staff_report_url FROM agency_award")} == {
        (_key(260699)[0], _key(260688)[0]),
    }
    _check_pending_pairs(conn, [260688, 260699])


def test_restricted_parcs_rfp_requires_all_four_invitees_and_timely_proponents(conn):
    seed_buyers(conn)
    names = ["Flash", "HUB Parking Technology", "Precise ParkLink Inc.", "Scheidt & Bachmann Canada Inc."]
    ref = "RFP-PARCS-202407"
    issued = "2024-08-07"
    roster = dict(_claim([], ref), posted_date=issued, invited_to_tender=names,
                  title="Supply and implementation of a modern, integrated Parking Access and Revenue "
                        "Control System (PARCS), including hardware, software and permit management solution")
    counts = dict(_claim([], ref), posted_date=issued, closed_date="2024-10-07", declared_submissions=4,
                  title="Parking Access Revenue Control Systems (PARCS) and parking permit solution")
    _cache(conn, 257161, [roster])
    backfill_from_extraction(conn, "tpa")
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()
    for changed_roster, changed_counts in (
        (dict(roster, invited_to_tender=names[:3] + ["Another firm"]), counts),
        (roster, dict(counts, declared_submissions=3)),
        (roster, dict(counts, closed_date="2024-10-14")),
        (dict(roster, posted_date="2024-08-09"), counts),
    ):
        _cache(conn, 257161, [changed_roster])
        _cache(conn, 257162, [changed_counts])
        backfill_from_extraction(conn, "tpa")
        assert not conn.execute("SELECT * FROM agency_solicitation").fetchall()
    _cache(conn, 257161, [roster])
    _cache(conn, 257162, [counts])
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert tuple(conn.execute(
            "SELECT native_ref,posted_date,closing_date,status FROM agency_solicitation"
        ).fetchone()) == (ref, issued, "2024-10-07", None)
        assert not conn.execute("SELECT * FROM agency_award").fetchall()
        assert {tuple(r) for r in conn.execute(
            "SELECT bidder_name_raw,status,result_stage,bid_price,report_url FROM agency_bid"
        )} == {(name, "not_stated", "Initial RFP proposals from all four invited proponents", None,
                _key(257161)[0]) for name in names}
    _check_pending_pairs(conn, [257161, 257162])
    _cache(conn, 257161, [dict(roster, invited_to_tender=names[:3])])
    backfill_from_extraction(conn, "tpa")
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()
    assert not conn.execute("SELECT * FROM agency_solicitation WHERE native_ref=?", (ref,)).fetchall()
    _cache(conn, 257161, [roster])
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 4
    _cache(conn, 257162, [])
    backfill_from_extraction(conn, "tpa")
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()


def _parcs_roster():
    return [dict(_reported(238119, i), posted_date="2023-05-24", declared_submissions=count)
            for i, count in enumerate((6, 7, 4, 7), 1)]


def test_parcs_qualification_is_one_roster_with_four_independent_evaluations(conn):
    buyer = seed_buyers(conn)["toronto-parking-authority"]
    link = next(x for x in reviewed_links("tpa_board") if x["native_ref"] == "PS2023-03")
    db.upsert_row(conn, PortalListing(
        buyer, link["portal_url"], "PS2023-03", link["portal_title"],
        posted_date="2023-05-24", closing_date="2023-06-14", source="merx",
    ), overwrite=False)
    _cache(conn, 238119, _parcs_roster())
    backfill_from_extraction(conn, "tpa")
    assert tuple(conn.execute(
        "SELECT count(*),count(DISTINCT supplier_name_raw),count(award_date),count(award_amount) FROM agency_award"
    ).fetchone()) == (14, 6, 14, 0)
    assert conn.execute("SELECT closing_date FROM agency_solicitation").fetchone()[0] is None
    _cache(conn, 238121, [])
    # Simulate a database where the first category previously supplied the title.
    conn.execute("UPDATE agency_solicitation SET title=?, portal_url=NULL", (link["title"],))
    _cache(conn, 247544, [_reported(247544)])
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert tuple(conn.execute(
            "SELECT title,portal_url,closing_date FROM agency_solicitation WHERE native_ref='PS2023-03'"
        ).fetchone()) == ("Parking Access Revenue Control Systems - Vendor of Record", link["portal_url"], "2023-06-14")
        results = list(conn.execute(
            "SELECT bidder_name_raw,lot,status,bid_price,result_stage FROM agency_bid WHERE native_ref='PS2023-03'"
        ))
        assert len(results) == 24 and all(r[3] is None for r in results)
        passed = {(r[0], r[1]) for r in results if r[2] == "compliant"}
        failed = {(r[0], r[1]) for r in results if r[2] == "non_compliant"}
        assert len(passed) == 14 and len(failed) == 10
        assert {lot.split()[1] for name, lot in passed if name == "Hub Parking Technology"} == {"1", "2"}
        assert {lot.split()[1] for name, lot in failed if name == "Hub Parking Technology"} == {"4"}
        assert {r[4] for r in results} == {"Passed RFPQ category evaluation", "Failed RFPQ category evaluation"}
        awards = list(conn.execute(
            "SELECT supplier_name_raw,lot,award_amount,award_date,report_url,staff_report_url "
            "FROM agency_award WHERE native_ref='PS2023-03'"
        ))
        assert {(r[0], r[1]) for r in awards} == passed
        assert {tuple(r[2:]) for r in awards} == {
            (None, "2023-07-18", "https://secure.toronto.ca/council/agenda-item.do?item=2023.PA5.7",
             _key(238119)[0]),
        }
    # The April purchase summary sometimes preceded even the first category.
    conn.execute("UPDATE agency_solicitation SET title=? WHERE native_ref='PS2023-03'", (_reported(247544)["title"],))
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT title FROM agency_solicitation WHERE native_ref='PS2023-03'").fetchone()[0] == (
        "Parking Access Revenue Control Systems - Vendor of Record"
    )
    _check_pending_pairs(conn, [238119, 238121, 247544])
    conn.execute("UPDATE agency_solicitation SET closing_date='2023-06-15' WHERE native_ref='PS2023-03'")
    backfill_from_extraction(conn, "tpa")
    assert conn.execute(
        "SELECT closing_date FROM agency_solicitation WHERE native_ref='PS2023-03'"
    ).fetchone()[0] == "2023-06-15"


def test_parcs_lots_require_the_complete_matching_category_table(conn):
    seed_buyers(conn)
    contracts = _parcs_roster()
    contracts[3]["bids"][4]["status"] = "compliant"
    _cache(conn, 238119, contracts)
    backfill_from_extraction(conn, "tpa")
    assert tuple(conn.execute("SELECT count(*),count(lot) FROM agency_bid").fetchone()) == (9, 0)
    assert tuple(conn.execute("SELECT count(*),count(lot) FROM agency_award").fetchone()) == (6, 0)
    assert conn.execute("SELECT title FROM agency_solicitation").fetchone()[0] == contracts[0]["title"]


def test_cp221_preserves_original_and_revised_quote_separate_from_the_qualification(conn):
    seed_buyers(conn)
    _cache(conn, 247543, [_reported(247543)])
    backfill_from_extraction(conn, "tpa")
    memo, summary = _key(247543)[0], _key(247544)[0]
    assert [tuple(r) for r in conn.execute(
        "SELECT native_ref,award_amount,award_date,report_url FROM agency_award"
    )] == [(memo, "$401,355.15", "2023-12-22", memo)]
    _cache(conn, 247544, [_reported(247544)])
    _cache(conn, 238119, _parcs_roster())
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert {tuple(r) for r in conn.execute(
            "SELECT bid_price,bid_price_numeric,hst_basis,price_header,lot,status,report_url "
            "FROM agency_bid WHERE native_ref=? AND bidder_name_raw='Scheidt and Bachmann'", (memo,)
        )} == {
            ("$364,868.32", 364868.32, None, "BASE BID TOTAL", "Original base bid", "not_stated", memo),
            ("$454,906.88", 454906.88, "excluding", "BaseBid SubTotal", "Revised base bid", "not_stated", memo),
        }
        assert {tuple(r) for r in conn.execute(
            "SELECT native_ref,award_amount,award_date,report_url,staff_report_url "
            "FROM agency_award WHERE award_amount IS NOT NULL"
        )} == {
            (memo, "$401,355.15", "2023-12-22", memo, None),
            (memo, "$58,906.90", "2024-04-19", summary, memo),
        }
        assert {r[0] for r in conn.execute("SELECT native_ref FROM agency_solicitation")} == {memo, "PS2023-03"}
    _check_pending_pairs(conn, [247543, 247544, 238119])


def test_cp221_summary_only_keeps_the_confirmed_total_without_quotes_or_a_roster(conn):
    seed_buyers(conn)
    _cache(conn, 247544, [_reported(247544)])
    backfill_from_extraction(conn, "tpa")
    summary = _key(247544)[0]
    assert [tuple(r) for r in conn.execute(
        "SELECT native_ref,award_amount,award_date FROM agency_award"
    )] == [(summary, "$460,262.05, excluding HST", "2024-04-19")]
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()
    _cache(conn, 247543, [_reported(247543)])
    backfill_from_extraction(conn, "tpa")
    assert [r[0] for r in conn.execute("SELECT native_ref FROM agency_solicitation")] == [_key(247543)[0]]
    assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 2
    _cache(conn, 247543, [])
    backfill_from_extraction(conn, "tpa")
    assert [r[0] for r in conn.execute("SELECT native_ref FROM agency_solicitation")] == [summary]
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()


def test_cp221_empty_memo_withdraws_only_those_exact_supplemental_records(conn):
    seed_buyers(conn)
    _cache(conn, 247543, [_reported(247543)])
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == 1
    _cache(conn, 247543, [])
    backfill_from_extraction(conn, "tpa")
    for table in ("agency_bid", "agency_award", "agency_solicitation"):
        assert not conn.execute(f"SELECT * FROM {table}").fetchall()


def test_parcs_closing_date_uses_only_attested_attachment_and_preserves_another_day(conn):
    seed_buyers(conn)
    _cache(conn, 238119, _parcs_roster())
    _cache(conn, 238121, [])
    url, digest = _key(238121)
    conn.execute("UPDATE background_pdf SET sha256='unreviewed' WHERE url=?", (url,))
    db.mark_extracted(conn, "unreviewed", EXTRACTOR_VERSION, json.dumps({"contracts": []}))
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT closing_date FROM agency_solicitation").fetchone()[0] is None
    conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (digest, url))
    categories = _parcs_roster()
    categories[2]["closed_date"] = "2023-06-20"
    _cache(conn, 238119, categories)
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT closing_date FROM agency_solicitation").fetchone()[0] == "2023-06-20"


def _delegated_charge(name, amount, title, day, contingency=None, ref=None, offers=()):
    record = dict(_claim([(name, amount)], ref), title=title, decision_date=day)
    record["awards"][0]["contingency_raw"] = contingency
    record["bids"] = [dict(supplier_name=supplier, amount_raw=price, status=status)
                      for supplier, price, status in offers]
    return record


def test_kpmg_loyalty_base_fee_is_one_procurement_with_separate_merx_evidence(conn):
    buyer = seed_buyers(conn)["toronto-parking-authority"]
    ref = "RFP-TPALP-202607-01"
    link = next(x for x in reviewed_links("tpa_board") if x["native_ref"] == ref)
    db.upsert_row(conn, PortalListing(
        buyer, link["portal_url"], ref, link["portal_title"], posted_date="2026-07-02",
        closing_date="2026-07-23", source="merx",
    ), overwrite=False)
    public = AgencyAward(buyer, link["portal_url"], "KPMG", "$248,165.00", award_date="2026-09-21",
                         report_url="https://www.merx.com/public/solicitations/4015932111/abstract/award", source="merx")
    db.upsert_row(conn, public, overwrite=False)
    summary = _delegated_charge("KPMG LLP", "$285,390", link["title"], "2026-09-21")
    memo = _delegated_charge("KPMG LLP", "$285,390", link["title"], "2026-09-21", "Contingency (15%) $37,225",
                             ref, [("KPMG LLP", None, "compliant")])
    memo.update(posted_date="2026-07-02", closed_date="2026-07-23")
    _cache(conn, 291204, [memo] + [{}] * 4)
    for paired in (False, True):
        if paired:
            _cache(conn, 291203, [summary] + [{}] * 4)
        backfill_from_extraction(conn, "tpa")
        assert [tuple(r) for r in conn.execute(
            "SELECT native_ref,portal_url FROM agency_solicitation"
        )] == [(ref, link["portal_url"])]
        assert {tuple(r) for r in conn.execute(
            "SELECT source,award_amount,award_date,report_url FROM agency_award"
        )} == {
            ("merx", "$248,165.00", "2026-09-21", public.report_url),
            ("tpa_board", "$248,165", "2026-09-21", _key(291204)[0]),
        }
        assert [tuple(r) for r in conn.execute(
            "SELECT native_ref,bidder_name_raw,bid_price FROM agency_bid"
        )] == [(ref, "KPMG LLP", None)]
    _check_pending_pairs(conn, [291203, 291204])


def test_delegated_amendment_and_two_compensation_reviews_keep_distinct_contracts(conn):
    seed_buyers(conn)
    name = "Gallagher Benefit Services"
    summary = [{} for _ in range(6)]
    memo = [{} for _ in range(6)]
    summary[0] = _delegated_charge("Michael Woodward", "$230,000.00",
                                   "GreenP Website Related Services (amendment to continue engagement through December 2026)",
                                   "2026-06-22")
    memo[0] = _delegated_charge("Michael Woodward", "$230,000", "GreenP Website Related Services (contract amendment)",
                                "2026-06-22", "$6,000")
    summary[4] = _delegated_charge(name, "$37,000.00", "Compensation Market Review for Executives and Directors",
                                   "2026-08-21")
    memo[4] = _delegated_charge(name, "$37,000", "Executive Compensation Market Review", "2026-08-21", "$5,650")
    _cache(conn, 290560, summary)
    _cache(conn, 291203, [{}] * 4 + [_delegated_charge(
        name, "$37,800", "Non-Union Compensation Review", "2026-09-29",
    )])
    backfill_from_extraction(conn, "tpa")
    # Two updates report only the date of an absent memo. The third gives an award day.
    assert {tuple(r) for r in conn.execute("SELECT award_amount,award_date FROM agency_award")} == {
        ("$70,000.00", None), ("$37,000.00", None), ("$37,800", "2026-09-29"),
    }
    _cache(conn, 290561, memo)
    _cache(conn, 291204, [{}] * 4 + [_delegated_charge(
        name, "$37,800", "Non-Union Compensation Market Review", "2026-09-29", "$7,000",
    )])
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert {tuple(r) for r in conn.execute(
            "SELECT supplier_name_raw,award_amount,award_date,report_url FROM agency_award"
        )} == {
            ("Michael Woodward", "$70,000", "2026-06-22", _key(290561)[0]),
            (name, "$31,350", "2026-08-21", _key(290561)[0]),
            (name, "$30,800", "2026-09-29", _key(291204)[0]),
        }
        assert not conn.execute("SELECT * FROM agency_bid").fetchall()
    _check_pending_pairs(conn, [290560, 290561, 291203, 291204])


def test_cp58_reconfiguration_award_uses_the_named_base_with_a_checked_contingency(conn):
    seed_buyers(conn)
    name = "Bevcon Construction & Paving Ltd."
    title = "CP58 Surface Lot Reconfiguration"
    day = "2026-05-21"
    ref = "2026-CON-CP58-F3030"
    offers = [(name, "$144,000.00", "compliant"), ("Ritestart Limited", "$291,100.00", "not_stated"),
              ("Macdero Construction", "$313,164.00", "not_stated"),
              ("Complete Concrete Restoration Ltd.", "$372,745.00", "not_stated"),
              ("Heritage Restoration Inc.", "$394,146.00", "not_stated")]
    summary = _delegated_charge(name, "$240,000.00 excluding HST", title, day)
    memo = _delegated_charge(name, "$240,000.00", title, day, "$96,000.00", ref, offers)
    _cache(conn, 289572, [{}] * 6 + [summary, {}, {}])
    _cache(conn, 289573, [{}] * 6 + [memo, {}, {}])
    backfill_from_extraction(conn, "tpa")
    assert [tuple(r) for r in conn.execute(
        "SELECT native_ref,award_amount,award_date FROM agency_award"
    )] == [(ref, "$144,000.00", day)]
    assert {tuple(r) for r in conn.execute(
        "SELECT bidder_name_raw,bid_price,status,price_header,hst_basis FROM agency_bid"
    )} == {(*row, "Base Bid (Excluding HST)", "excluding") for row in offers}
    memo["awards"][0]["contingency_raw"] = "$96,001.00"
    _cache(conn, 289573, [{}] * 6 + [memo, {}, {}])
    backfill_from_extraction(conn, "tpa")
    assert {tuple(r) for r in conn.execute("SELECT award_amount,award_date FROM agency_award")} == {
        ("$240,000.00", day), ("$240,000.00 excluding HST", None),
    }


def test_signed_memoranda_identify_direct_proposals_without_a_disclosed_bid_price(conn):
    seed_buyers(conn)
    it = [{} for _ in range(6)]
    audit = [{} for _ in range(5)]
    it[1] = dict(_delegated_charge("CyberTwice", "$179,056.00 CAD",
                                  "CyberGate licenses (300) for Intercom integration with Microsoft Teams",
                                  "2026-05-08"), posted_date="2026-06-16", closed_date="2026-06-30")
    it[3] = dict(_delegated_charge("Hub Parking Technology Canada Ltd.", "$199,956.92",
                                  "40 Verifone UX301 Moneris pinpads for Hub gated parking equipment",
                                  "2026-08-14"), posted_date="2025-12-16", closed_date="2026-01-31")
    audit[2] = _delegated_charge(
        "Intertek Canada", "$86,523.56", "Safety Management System - ISO 45001 audit services "
        "(Safety Management System Consulting Services)", "2026-09-09", "$14,420.60",
    )
    audit[3] = _delegated_charge("Research Strategy Group Inc", "$111,900", "Bike Share Toronto CSAT Wave 4",
                                 "2026-09-15")
    _cache(conn, 290561, it)
    _cache(conn, 291204, audit)
    for state in ("memos", "paired"):
        if state == "paired":
            it_summary = [{} for _ in it]
            it_summary[1] = _reported(290560, 2)
            it_summary[3] = _reported(290560, 4)
            _cache(conn, 290560, it_summary)
            summary = [{} for _ in audit]
            summary[2] = _claim([("Intertek Canada", "$86,523.56")])
            summary[3] = _claim([("Research Strategy Group Inc.", "$111,900.00")])
            _cache(conn, 291203, summary)
        backfill_from_extraction(conn, "tpa")
        assert {tuple(r) for r in conn.execute(
            "SELECT bidder_name_raw,result_stage,bid_price,status,report_url FROM agency_bid"
        )} == {
            ("CyberTwice", "Direct RFQ by email", None, "not_stated", _key(290561)[0]),
            ("Hub Parking Technology Canada Ltd.", "Direct RFQ by email", None, "not_stated", _key(290561)[0]),
            ("Intertek Canada", "Direct ISO audit proposal 20260716-RM", None, "not_stated", _key(291204)[0]),
            ("Research Strategy Group Inc", "Direct proposal for CSAT Wave 4", None, "not_stated", _key(291204)[0]),
        }
        assert {tuple(r) for r in conn.execute(
            "SELECT award_amount,award_date FROM agency_award"
        )} == {
            ("$179,056.00 CAD", "2026-08-05"), ("$199,956.92", "2026-08-14"),
            ("$72,102.96", "2026-09-09"), ("$111,900", "2026-09-15"),
        }
        assert {tuple(r) for r in conn.execute(
            "SELECT native_ref,posted_date,closing_date FROM agency_solicitation"
        )} == {
            (_key(290561)[0] + "#2", "2026-06-16", "2026-06-30"),
            (_key(290561)[0] + "#4", "2025-12-16", "2026-01-31"),
            (_key(291204)[0] + "#3", None, None), (_key(291204)[0] + "#4", None, None),
        }
    _check_pending_pairs(conn, [290560, 290561, 291203, 291204])
    _cache(conn, 290561, [])
    _cache(conn, 291204, [])
    backfill_from_extraction(conn, "tpa")
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()
    assert not conn.execute(
        "SELECT * FROM agency_award WHERE report_url=? AND award_date IS NOT NULL", (_key(290560)[0],)
    ).fetchall()


def test_direct_proposals_do_not_replace_changed_scope_or_a_reported_price(conn):
    seed_buyers(conn)
    items = [{} for _ in range(5)]
    items[2] = _delegated_charge("Intertek Canada", "$86,523.56", "A different audit", "2026-09-09", "$14,420.60")
    items[3] = _delegated_charge("Research Strategy Group Inc", "$111,900", "Bike Share Toronto CSAT Wave 4",
                                 "2026-09-15", offers=[("Research Strategy Group Inc", "$1", "not_stated")])
    _cache(conn, 291204, items)
    backfill_from_extraction(conn, "tpa")
    assert [tuple(r) for r in conn.execute(
        "SELECT bidder_name_raw,bid_price FROM agency_bid"
    )] == [("Research Strategy Group Inc", "$1")]
    assert {r[0] for r in conn.execute("SELECT award_amount FROM agency_award")} == {"$86,523.56", "$111,900"}


def _safety_report(doc):
    count, index = (8, 4) if doc in (259261, 259262) else (9, 5)
    contracts = [{} for _ in range(count)]
    contracts[index - 1] = _reported(doc, index)
    return contracts


def test_safety_rfp_is_distinct_from_two_later_wsp_proposals(conn):
    buyer = seed_buyers(conn)["toronto-parking-authority"]
    ref = "RFP SAFETY 2024-01-SMS"
    link = next(x for x in reviewed_links("tpa_board") if x["native_ref"] == ref)
    db.upsert_row(conn, PortalListing(
        buyer, link["portal_url"], link["portal_ref"], link["portal_title"],
        posted_date="2024-05-06", closing_date="2024-05-31", source="merx",
    ), overwrite=False)
    for doc in (259261, 259262):
        _cache(conn, doc, _safety_report(doc))
    backfill_from_extraction(conn, "tpa")
    memo = _key(259262)[0]
    development = memo + "#4"
    assert {tuple(r) for r in conn.execute(
        "SELECT native_ref,award_amount,award_date FROM agency_award"
    )} == {(ref, None, None), (development, "$133,965.00", "2025-06-11")}
    # Older imports attached the original RFP's six prices to the extension.
    conn.execute("UPDATE agency_solicitation SET title=?,portal_url=NULL WHERE native_ref=?", (link["title"], ref))
    for doc in (289572, 289573):
        _cache(conn, doc, _safety_report(doc))
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        later = _key(289573)[0]
        assert {tuple(r) for r in conn.execute(
            "SELECT native_ref,posted_date,closing_date,portal_url FROM agency_solicitation"
        )} == {
            (ref, "2024-05-06", "2024-05-31", link["portal_url"]),
            (development, None, None, None), ("2026CA569576", None, None, None),
        }
        assert conn.execute(
            "SELECT title FROM agency_solicitation WHERE native_ref=?", (ref,)
        ).fetchone()[0] == "Safety Management System Consulting Services"
        assert {tuple(r) for r in conn.execute(
            "SELECT native_ref,award_amount,award_date,report_url,staff_report_url FROM agency_award"
        )} == {
            (ref, "$84,348.00", None, later, memo),
            (development, "$133,965.00", "2025-06-11", memo, None),
            ("2026CA569576", "$110,888.00", "2026-05-13", later, None),
        }
        assert [r[0] for r in conn.execute(
            "SELECT bid_price_numeric FROM agency_bid WHERE native_ref=? ORDER BY bid_price_numeric", (ref,)
        )] == [27475, 31912, 76680, 82000, 99360, 103800]
        assert {tuple(r) for r in conn.execute(
            "SELECT native_ref,bid_price,status,result_stage FROM agency_bid WHERE bidder_name_raw='WSP Canada Inc.'"
        )} == {
            (ref, "76,680.00", "not_stated", "Phase 1 and 2 competitive proposals"),
            (development, "$133,965.00", "compliant", "Phase 3 development proposal"),
            ("2026CA569576", None, "not_stated", "Phase 3 implementation proposal"),
        }
    _check_pending_pairs(conn, [259261, 259262, 289572, 289573])


def test_safety_later_memo_can_precede_the_earlier_competition_and_proposal(conn):
    seed_buyers(conn)
    _cache(conn, 289572, _safety_report(289572))
    backfill_from_extraction(conn, "tpa")
    assert [tuple(r) for r in conn.execute(
        "SELECT award_amount,award_date FROM agency_award"
    )] == [("$ 110,888.00", None)]
    _cache(conn, 289573, _safety_report(289573))
    backfill_from_extraction(conn, "tpa")
    assert {tuple(r) for r in conn.execute(
        "SELECT award_amount,award_date FROM agency_award"
    )} == {("$84,348.00", None), ("$154,060.00", "2025-06-11"), ("$110,888.00", "2026-05-13")}
    assert [r[0] for r in conn.execute("SELECT native_ref FROM agency_bid")] == ["2026CA569576"]
    _cache(conn, 259261, _safety_report(259261))
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT count(*) FROM agency_solicitation").fetchone()[0] == 3
    _cache(conn, 259262, _safety_report(259262))
    backfill_from_extraction(conn, "tpa")
    assert {r[0] for r in conn.execute("SELECT native_ref FROM agency_solicitation")} == {
        "RFP SAFETY 2024-01-SMS", _key(259262)[0] + "#4", "2026CA569576",
    }
    assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 8
    assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == 3


def test_changed_safety_proposal_does_not_assign_a_price_to_the_original_selection(conn):
    seed_buyers(conn)
    _cache(conn, 259262, _safety_report(259262))
    later = _safety_report(289573)
    later[4]["awards"][0]["amount_raw"] = "$244,900.00"
    _cache(conn, 289573, later)
    backfill_from_extraction(conn, "tpa")
    assert [tuple(r) for r in conn.execute(
        "SELECT award_amount,award_date FROM agency_award WHERE native_ref='RFP SAFETY 2024-01-SMS'"
    )] == [(None, None)]
    assert not conn.execute("SELECT * FROM agency_bid WHERE native_ref='2026CA569576'").fetchall()


def test_emergency_shoring_quotes_do_not_turn_into_four_orders_or_the_later_cp52_summary(conn):
    seed_buyers(conn)
    memo = _reported(259262, 1)
    unrelated = _claim([("Structural Contracting Ltd.", "$266,728.00")])
    unrelated.update(title="CP52 Vent Shaft Repair – TTC Vent Shaft: Waterproofing repairs at "
                           "51 Dockside Drive - Carpark 286", decision_date="2025-06-03")
    _cache(conn, 259261, [unrelated] + [{}] * 7)
    _cache(conn, 259262, [memo] + [{}] * 7)
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        ref = _key(259262)[0] + "#1"
        assert {tuple(r) for r in conn.execute(
            "SELECT bidder_name_raw,lot,bid_price,status FROM agency_bid WHERE native_ref=?", (ref,)
        )} == {
            ("LFLongo Engineering Incorporated", "Shoring design", None, "not_stated"),
            ("Engineering Link Incorporated", "Structural engineering support", None, "not_stated"),
            ("Structural Contracting Ltd.", "Steel shoring", None, "not_stated"),
            ("Structural Contracting Ltd.", "Scaffolding and fencing", None, "not_stated"),
        }
        assert {tuple(r) for r in conn.execute(
            "SELECT native_ref,lot,award_amount,award_date FROM agency_award"
        )} == {
            (ref, "Shoring design", "$10,800", "2023-12-19"),
            (ref, "Structural engineering support", "$4,700", "2023-12-19"),
            (ref, "Shoring, scaffolding and fencing", "$203,460", "2023-12-19"),
            (_key(259261)[0] + "#1", None, "$266,728.00", "2025-06-03"),
        }
    _check_pending_pairs(conn, [259261, 259262])
    _cache(conn, 259262, [])
    backfill_from_extraction(conn, "tpa")
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()
    assert not conn.execute("SELECT * FROM agency_award WHERE native_ref=?", (ref,)).fetchall()


def test_permanent_cp52_repair_options_and_sense_design_engagement_are_distinct(conn):
    seed_buyers(conn)
    selection = _reported(258970)
    ref = "2025-CON-CP52-D3060"
    _cache(conn, 258970, [selection])
    for legacy in (False, True):
        if legacy:
            conn.execute("UPDATE agency_solicitation SET posted_date='2025-08-15' WHERE native_ref=?", (ref,))
        backfill_from_extraction(conn, "tpa")
        assert tuple(conn.execute(
            "SELECT posted_date,closing_date FROM agency_solicitation WHERE native_ref=?", (ref,)
        ).fetchone()) == ("2025-08-18", "2025-09-11")
        assert {tuple(r) for r in conn.execute(
            "SELECT lot,price_header,count(*),count(bid_price_numeric) FROM agency_bid "
            "WHERE native_ref=? AND status='compliant' GROUP BY 1,2", (ref,)
        )} == {
            ("Base bid", "Base Bid (A)", 5, 5), ("Optional items", "Total Optional Items (B)", 5, 5),
            (None, "Total Price (A+B)", 5, 5),
        }
        assert {tuple(r) for r in conn.execute(
            "SELECT bidder_name_raw,sum(CASE WHEN lot IS NULL THEN -bid_price_numeric ELSE bid_price_numeric END) "
            "FROM agency_bid GROUP BY 1"
        )} == {(row["supplier_name"], 0) for row in selection["bids"]}
        assert {tuple(r) for r in conn.execute(
            "SELECT native_ref,supplier_name_raw,award_amount,award_date FROM agency_award"
        )} == {
            (ref, "Structural Contracting Ltd.", "$1,607,205.00", "2025-10-16"),
            (_key(258970)[0], "Sense Engineering (GTA) Ltd.", None, "2023-12-22"),
        }
        assert tuple(conn.execute(
            "SELECT report_url,staff_report_url FROM agency_award WHERE native_ref=?", (ref,)
        ).fetchone()) == ("https://secure.toronto.ca/council/agenda-item.do?item=2025.PA16.9", _key(258970)[0])
    conn.execute("UPDATE agency_solicitation SET posted_date='2025-08-19' WHERE native_ref=?", (ref,))
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT posted_date FROM agency_solicitation WHERE native_ref=?", (ref,)).fetchone()[0] == (
        "2025-08-19"
    )


def test_first_board_decisions_preserve_tpa_dollar_scope_and_publish_both_sources(conn):
    seed_buyers(conn)
    # The Board approves different amounts from option ceilings, contingencies and quoted prices.
    approvals = {
        105902: ("2017.PA2.1", "2017-08-17", "$521,040.75"),
        116762: ("2018.PA12.2", "2018-06-25", "$599,000.00"),
        116786: ("2018.PA12.4", "2018-06-25", None),
        116773: ("2018.PA12.5", "2018-06-25", "$238,416"),
        116775: ("2018.PA12.6", "2018-06-25", "$200,275"),
        120824: ("2018.PA15.4", "2018-10-24", "$307,160.00"),
        129419: ("2019.PA3.2", "2019-02-28", "$7,500,000"),
        132458: ("2019.PA5.4", "2019-05-10", "$338,253.50"),
        135347: ("2019.PA7.6", "2019-06-26", "$4,645,223"),
        137277: ("2019.PA9.1", "2019-09-20", None),
        140748: ("2019.PA11.7", "2019-12-12", "$305,217.90"),
        157734: ("2020.PA18.8", "2020-11-03", "$2,521,378"),
        157740: ("2020.PA18.9", "2020-11-03", "$250,000"),
        159083: ("2020.PA20.8", "2020-12-14", "$7.7 million"),
    }
    for doc in approvals:
        _cache(conn, doc, [_reported(doc)])
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert {tuple(r) for r in conn.execute(
            "SELECT report_url,staff_report_url,award_date,award_amount FROM agency_award"
        )} == {
            (f"https://secure.toronto.ca/council/agenda-item.do?item={item}", _key(doc)[0], day, amount)
            for doc, (item, day, amount) in approvals.items()
        } | {(_key(157734)[0], None, "2015-09-17", "$4,748,375")}
        # No extra submissions from Moneris, Grainger or the earlier Across Canada contract.
        assert conn.execute("SELECT count(*) FROM agency_bid WHERE native_ref IN "
                            "('3401-16-3008','6302-19-0229') OR native_ref LIKE '%157734.pdf%'").fetchone()[0] == 0


def test_first_board_evaluations_retain_specific_years_and_winner_only_price_schedules(conn):
    seed_buyers(conn)
    for doc in (105902, 120824, 132458, 140748, 157734):
        _cache(conn, doc, [_reported(doc)])
    backfill_from_extraction(conn, "tpa")
    prices = {tuple(r) for r in conn.execute(
        "SELECT bidder_name_raw,lot,bid_price,price_header FROM agency_bid WHERE lot IS NOT NULL"
    )}
    assert len(prices) == 15 + 10 + 12 + 25 + 2
    assert ("Outdoor Outfits Ltd.", "TOQUE", "$15.65", "UNIT PRICE (2020)") in prices
    assert ("Melrose Paving Co Ltd.", "Car park 602", "$23,771.25", "Tendered Amount") in prices
    assert ("Gazzola Paving", "Option year", "$4,985,711", "Extended 1 Year Price (2022-2023)") in prices
    assert ("Arjay Engineering Ltd.", "Year 5", "$61,432.00", "Year 5 Price (2022)") in prices
    assert ("Heritage Restoration Inc.", "Year 2", "$242,166.40", "Year 2 Price Schedule 2 (2020)") in prices
    assert tuple(conn.execute("SELECT count(*),sum(bid_price_numeric) FROM agency_bid "
                              "WHERE lot LIKE 'Car park %'").fetchone()) == (15, 521040.75)
    assert conn.execute(
        "SELECT count(*) FROM agency_bid WHERE bidder_name_raw='Martin & Levesque Inc.'"
    ).fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM agency_bid WHERE status='non_compliant'").fetchone()[0] == 2


def test_cost_schedule_cannot_move_to_a_changed_bidder_or_changed_tender(conn):
    seed_buyers(conn)
    for doc in (105902, 120824, 132458, 140748, 157734):
        raw = _reported(doc)
        raw["bids"].reverse()
        _cache(conn, doc, [raw])
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT count(lot) FROM agency_bid").fetchone()[0] == 0
    assert tuple(conn.execute("SELECT count(*),count(staff_report_url) FROM agency_award").fetchone()) == (5, 0)


def test_agreements_to_provide_parking_to_landowners_are_not_supplier_awards(conn):
    seed_buyers(conn)
    for doc in (107690, 109988, 159075):
        _cache(conn, doc, [_reported(doc)])
    backfill_from_extraction(conn, "tpa")
    for table in ("agency_solicitation", "agency_award", "agency_bid"):
        assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
    _cache(conn, 109988, [dict(_reported(109988), title="Facilities management services for TPA")])
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT supplier_name_raw FROM agency_award").fetchone()[0] == "CBRE Limited"


def test_board_amendments_keep_2021_and_2022_authorizations_with_each_report(conn):
    seed_buyers(conn)
    approvals = {
        160434: ("2021.PA21.4", "2021-02-08", ["$365,774", "$141,135"]),
        160449: ("2021.PA21.5", "2021-02-08", ["$667,446.00"]),
        165048: ("2021.PA22.4", "2021-04-06", ["$1,100,000"]),
        166810: ("2021.PA23.6", "2021-05-12", ["$608,400"]),
        168988: ("2021.PA25.4", "2021-07-19", ["$4,269,717"]),
        169140: ("2021.PA25.5", "2021-07-19", ["$323,350"]),
        170948: ("2021.PA26.7", "2021-09-29", ["$225,660", "$232,480"]),
        199513: ("2022.PA28.7", "2022-02-18", ["$3,038,726"]),
        225889: ("2022.PA30.7", "2022-05-27", ["$1,049,921.79"]),
        225904: ("2022.PA30.8", "2022-05-27", ["$1,500,000", "$1,500,000"]),
        228697: ("2022.PA31.7", "2022-07-26", ["$751,160", "$175,000"]),
        228678: ("2022.PA31.8", "2022-07-26", ["$460,150"]),
        228813: ("2022.PA31.9", "2022-07-26", ["$4,330,389"]),
        229492: ("2022.PA32.4", "2022-09-29", ["$11,028,019"]),
    }
    for doc in approvals:
        count = 2 if doc in (160434, 170948, 228697) else 1
        contracts = [_reported(doc, i + 1) for i in range(count)]
        if doc == 199513:
            contracts.append({})
        _cache(conn, doc, contracts)
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert sorted(tuple(r) for r in conn.execute(
            "SELECT report_url,staff_report_url,award_date,award_amount FROM agency_award"
        )) == sorted(
            (f"https://secure.toronto.ca/council/agenda-item.do?item={item}", _key(doc)[0], day, amount)
            for doc, (item, day, amounts) in approvals.items() for amount in amounts
        )
        assert conn.execute("SELECT result_stage FROM agency_bid WHERE native_ref='3202-17-5080'").fetchone()[0] == (
            "Citywide RFQ for electrical and security installations"
        )
        assert {r[0] for r in conn.execute(
            "SELECT bidder_name_raw FROM agency_bid WHERE native_ref='2022-CS-VAR-1040.32.3' "
            "AND status='non_compliant'"
        )} == {"Wood Environment & Infrastructure Solutions", "AECOM Canada Ltd."}


def test_2021_evaluation_tables_distinguish_annual_fees_options_and_non_submissions(conn):
    seed_buyers(conn)
    for doc in (160449, 166810, 169140):
        _cache(conn, doc, [_reported(doc)])
    _cache(conn, 170948, [_reported(170948, 1), _reported(170948, 2)])
    backfill_from_extraction(conn, "tpa")
    rows = list(conn.execute("SELECT * FROM agency_bid"))
    assert len(rows) == 6 + 10 + 13 + 8
    assert {(b["lot"], b["bid_price"]) for b in rows if b["bidder_name_raw"] == "Illumiti"} == {
        (None, "$777,413.00"), ("Year 1", "$396,725.00"), ("Year 2", "$380,688.00"),
    }
    assert {(b["lot"], b["bid_price"]) for b in rows if b["bidder_name_raw"] == "Sense Engineering (GTA) Ltd."
            and b["report_url"] == _key(169140)[0]} == {
        (None, "$324,050"), ("Base fee", "$316,350"), ("Optional fee", "$7,700"),
    }
    assert [(b["bidder_name_raw"], b["bid_price"]) for b in rows if b["status"] == "no_bid"] == [
        ("Morrison Hershfield", None),
    ]
    assert len([b for b in rows if b["price_header"] == "Eighteen Month Bid Price"]) == 5
    assert all(b["bid_price"] for b in rows if b["native_ref"] in ("5000-253", "5000-254"))


@pytest.mark.parametrize("first", [165047, 172976])
def test_pilot_terms_replace_initial_authority_without_doubling_the_32_chargers(conn, first):
    seed_buyers(conn)
    _cache(conn, first, [_reported(first)])
    backfill_from_extraction(conn, "tpa")
    day = "2021-04-06" if first == 165047 else "2021-11-08"
    assert {a[0] for a in conn.execute("SELECT award_date FROM agency_award")} == {day}
    second = 172976 if first == 165047 else 165047
    _cache(conn, second, [_reported(second)])
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert conn.execute("SELECT count(*) FROM agency_solicitation").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 0
        assert {tuple(a) for a in conn.execute(
            "SELECT lot,award_amount,award_date,report_url,staff_report_url FROM agency_award"
        )} == {
            (lot, None, "2021-11-08", "https://secure.toronto.ca/council/agenda-item.do?item=2021.PA27.10",
             _key(172976)[0]) for lot in ("9 replacement chargers", "23 additional chargers")
        }
    _check_pending_pairs(conn, [165047, 172976])


def test_garda_amendment_links_only_to_matching_existing_security_tender(conn):
    seed_buyers(conn)
    _cache(conn, 165048, [_reported(165048)])
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT native_ref FROM agency_award").fetchone()[0] == _key(165048)[0]
    _cache(conn, 140747, [_reported(140747)])
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert [a[0] for a in conn.execute("SELECT native_ref FROM agency_solicitation")] == [
            "REQUEST FOR PROPOSAL NUMBER 9101 17 7040",
        ]
        assert {tuple(r) for r in conn.execute(
            "SELECT award_date,award_amount,staff_report_url FROM agency_award"
        )} == {("2019-12-12", "$3,790,008.98", _key(140747)[0]), ("2021-04-06", "$1,100,000", _key(165048)[0])}
        assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 7
    _check_pending_pairs(conn, [140747, 165048])
    changed = _reported(140747)
    changed["awards"][0]["amount_raw"] = "$3,790,010"
    _cache(conn, 140747, [changed])
    backfill_from_extraction(conn, "tpa")
    assert conn.execute(
        "SELECT native_ref FROM agency_award WHERE award_amount='$1,100,000'"
    ).fetchone()[0] == _key(165048)[0]


def test_board_renewals_stay_on_original_procurements_with_their_own_dates_and_amounts(conn):
    seed_buyers(conn)
    for renewal in (244119, 249350):
        _cache(conn, renewal, [_reported(renewal)])
    backfill_from_extraction(conn, "tpa")
    assert tuple(conn.execute("SELECT count(*),count(award_amount) FROM agency_award").fetchone()) == (2, 1)
    for first in (135880, 159083):
        _cache(conn, first, [_reported(first)])
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert conn.execute("SELECT count(*) FROM agency_solicitation").fetchone()[0] == 3
        assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 3
        assert {tuple(r) for r in conn.execute(
            "SELECT native_ref,award_date,award_amount,staff_report_url FROM agency_award"
        )} == {
            ("14-012", "2014-02-27", "$60,000", None),
            (_key(135880)[0], "2014-06-23", None, None),
            (_key(135880)[0], "2019-07-23", "approximately $6,000,000", _key(135880)[0]),
            (_key(135880)[0], "2024-10-18", "approximately $6.3 million", _key(249350)[0]),
            ("3401-16-3008", "2020-12-14", "$7.7 million", _key(159083)[0]),
            ("3401-16-3008", "2024-03-26", None, _key(244119)[0]),
        }
    _check_pending_pairs(conn, [135880, 159083, 244119, 249350])


def test_board_2023_to_2025_applies_approved_amounts_without_repeating_roster_limits_or_deposits(conn):
    seed_buyers(conn)
    approvals = {
        230238: ("2023.PA1.8", "2022-12-12", [None, None]),
        230237: ("2023.PA1.9", "2022-12-12", [None, None, None]),
        234561: ("2023.PA2.3", "2023-03-03", ["$1,683,749", "$641,000", "$1,899,000", "$1,279,900", "$1,000,000"]),
        235654: ("2023.PA3.8", "2023-04-21", ["$2,056,961.25"]),
        235656: ("2023.PA3.9", "2023-04-21", ["$809,337"]),
        236450: ("2023.PA4.7", "2023-05-25", ["$349,326", "$278,860", "$500,000"]),
        238151: ("2023.PA5.9", "2023-07-18", ["$1,000,000"]),
        239490: ("2023.PA6.8", "2023-10-06", ["$835,786", "$85.00 per pole per year"]),
        240758: ("2023.PA7.8", "2023-11-23", ["$4,287,604.37"]),
        247643: ("2024.PA10.10", "2024-07-19", ["$1,226,003"]),
        247642: ("2024.PA10.9", "2024-07-19", ["$3,112,698"]),
        250753: ("2024.PA12.8", "2024-11-29", ["$9,074,261.95"]),
        245877: ("2024.PA9.16", "2024-05-28", ["$2,778,800.00"]),
        253323: ("2025.PA13.4", "2025-03-04", ["$15.6 million"]),
        257138: ("2025.PA15.8", "2025-07-17", [None, None]),
        257108: ("2025.PA15.9", "2025-07-17", ["$5,681,700"]),
        258971: ("2025.PA16.10", "2025-10-16", ["$3,667,893.83"]),
        258972: ("2025.PA16.11", "2025-10-16", ["$1,012,372.00"]),
        260777: ("2025.PA17.5", "2025-12-12", ["$8,462,716"]),
    }
    for doc in approvals:
        count = {234561: 5, 236450: 3, 239490: 2}.get(doc, 1)
        _cache(conn, doc, [_reported(doc, i + 1) for i in range(count)])
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert sorted(tuple(r) for r in conn.execute(
            "SELECT report_url,staff_report_url,award_date,award_amount FROM agency_award"
        )) == sorted(
            (f"https://secure.toronto.ca/council/agenda-item.do?item={item}", _key(doc)[0], day, amount)
            for doc, (item, day, amounts) in approvals.items() for amount in amounts
        )
        assert conn.execute(
            "SELECT supplier_name_raw FROM agency_award WHERE native_ref='TENDER NUMBER 18677'"
        ).fetchone()[0] == "Rogers Communications Canada"
        assert tuple(conn.execute(
            "SELECT status, result_stage FROM agency_bid WHERE bidder_name_raw='Martinway Contracting Ltd.'"
        ).fetchone()) == ("compliant", "Base price, CP26 cost clarification unanswered")


def test_2023_charger_quotes_and_2025_cp43_include_optional_columns_and_preserve_incomplete_bids(conn):
    seed_buyers(conn)
    _cache(conn, 234561, [_reported(234561, i) for i in range(1, 6)])
    _cache(conn, 257108, [_reported(257108)])
    backfill_from_extraction(conn, "tpa")
    rows = list(conn.execute("SELECT * FROM agency_bid"))
    assert len(rows) == 22 + 22 + 7 + 10
    assert all(b["hst_basis"] == "excluding" for b in rows)
    assert {(b["lot"], b["bid_price"]) for b in rows if b["native_ref"] == "2023-CS-VAR-D50.3"
            and b["bidder_name_raw"].startswith("Ferguson")} == {
        ("Base bid", "$1,141,793.00"), ("Optional items", "$757,200"), ("Total", "$1,899,000"),
    }
    assert {(b["lot"], b["bid_price"]) for b in rows if b["native_ref"] == "2023-CS-VAR-D50.4"
            and b["bidder_name_raw"].startswith("Precise")} == {
        ("Base bid", "$851,990.00"), ("Optional items", "$567,255"), ("Total", "$1,394,000"),
    }
    assert {(b["lot"], b["bid_price"]) for b in rows if b["bidder_name_raw"].startswith("The Restorers")} == {
        ("Base bid", "$6,141,360"), ("Optional items", "$981,599.97"), ("Total", "$7,122,960"),
    }
    assert {(b["bid_price"], b["status"], b["lot"]) for b in rows
            if b["bidder_name_raw"].startswith(("Roma", "Structural"))} == {
        ("$3,802,500", "compliant", "Base bid"), ("$4,109,400", "compliant", "Base bid"),
    }
    assert all("incomplete" in b["result_stage"] for b in rows if b["bidder_name_raw"].startswith(("Roma", "Structural")))
    assert conn.execute("SELECT count(*) FROM agency_award WHERE lot='Base scope and optional items'").fetchone()[0] == 3


def test_a_changed_bidder_blocks_the_corresponding_optional_price_schedule(conn):
    seed_buyers(conn)
    package = [_reported(234561, i) for i in range(1, 6)]
    package[2]["bids"][0]["supplier_name"] = "Revised bidder"
    _cache(conn, 234561, package)
    backfill_from_extraction(conn, "tpa")
    assert {tuple(r) for r in conn.execute(
        "SELECT native_ref,count(*),count(lot) FROM agency_bid GROUP BY native_ref"
    )} == {
        ("2023-CS-VAR-D50.1", 5, 0), ("2023-CS-VAR-D50.2", 6, 0),
        ("2023-CS-VAR-D50.3", 5, 0), ("2023-CS-VAR-D50.4", 18, 18),
    }


def test_2011_coin_processing_quotes_exclude_in_house_and_incumbent_baselines(conn):
    seed_buyers(conn)
    _cache(conn, 152257, [_reported(152257, 1), _reported(152257, 2)])
    backfill_from_extraction(conn, "tpa")
    rows = list(conn.execute("SELECT * FROM agency_bid WHERE native_ref='3300-80'"))
    assert len(rows) == 13
    assert {r["bidder_name_raw"] for r in rows} == {"Brinks", "Gemsys", "Inkas"}
    assert all(r["hst_basis"] is None and r["report_url"] == _key(152257)[0] for r in rows)
    assert {(r["bidder_name_raw"], r["bid_price_numeric"]) for r in rows if r["lot"] == "Per roll"} == {
        ("Brinks", 0.0535), ("Gemsys", 0.077), ("Inkas", 0.088),
    }
    assert [(r["bidder_name_raw"], r["bid_price"]) for r in rows if r["lot"] == "Per pickup"] == [
        ("Brinks", "$129.07"),
    ]
    assert {r["bid_price"] for r in rows if r["lot"] == "2,000,000 rolls"} == {
        "$139,267", "$153,333", "$176,000",
    }
    assert tuple(conn.execute("SELECT award_date,award_amount,lot FROM agency_award "
                              "WHERE native_ref='3300-80'").fetchone()) == (
        "2011-03-23", "$144,000", "Estimated annual cost, three-year agreement",
    )
    assert tuple(conn.execute("SELECT bidder_name_raw,bid_price FROM agency_bid "
                              "WHERE native_ref!='3300-80'").fetchone()) == ("Coinage Distribution Inc.", "$3,000")


def test_coin_processing_ratification_renewal_and_additional_year_keep_separate_authorizations(conn):
    seed_buyers(conn)
    for n in (150394, 152256):
        _cache(conn, n, [_reported(n)])
    backfill_from_extraction(conn, "tpa")
    assert not conn.execute("SELECT 1 FROM agency_award").fetchall()
    assert not conn.execute("SELECT 1 FROM agency_bid").fetchall()
    for n in (152254, 152257):
        _cache(conn, n, [_reported(n, 1), _reported(n, 2)])
    _cache(conn, 152314, [_reported(152314)])
    backfill_from_extraction(conn, "tpa")
    _cache(conn, 152258, [_reported(152258)])
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert {r[0] for r in conn.execute("SELECT native_ref FROM agency_solicitation")} == {
            "3300-80", _key(152257)[0] + "#2", _key(152254)[0] + "#2",
        }
        assert {tuple(r) for r in conn.execute(
            "SELECT award_date,lot FROM agency_award WHERE native_ref='3300-80'"
        )} == {
            ("2011-03-23", "Estimated annual cost, three-year agreement"),
            ("2014-04-30", "Four-year renewal, annual estimates"),
            ("2016-12-16", "Pay-on-foot notes and coins"),
            ("2020-07-24", "May 2018 to April 2020 extension"),
        }
        assert {tuple(r) for r in conn.execute(
            "SELECT award_amount,staff_report_url FROM agency_award WHERE report_url LIKE '%=2020.PA16.6'"
        )} == {("$228,321", _key(152254)[0]), ("$100,000", _key(152254)[0])}
        assert [tuple(r) for r in conn.execute(
            "SELECT native_ref,bid_price,status FROM agency_bid WHERE report_url=?", (_key(152256)[0],)
        )] == [(_key(152254)[0] + "#2", None, "not_stated")]
    _check_pending_pairs(conn, [152254, 152258, 152314, 152256])
    annual = _reported(152254, 2)
    annual["awards"][0]["amount_raw"] = "$100,001"
    _cache(conn, 152254, [_reported(152254, 1), annual])
    backfill_from_extraction(conn, "tpa")
    assert not conn.execute("SELECT 1 FROM agency_bid WHERE report_url=?", (_key(152256)[0],)).fetchall()


def test_later_cash_processing_report_names_two_earlier_approvals_without_a_matching_portal_reference(conn):
    seed_buyers(conn)
    _cache(conn, 289573, [{}, {}, _reported(289573, 3), {}, {}, {}, {}, {}, {}])
    backfill_from_extraction(conn, "tpa")
    assert {tuple(r) for r in conn.execute(
        "SELECT native_ref,award_date,award_amount FROM agency_award"
    )} == {
        ("CA17824", "2021-04-15", None),
        ("RFP PS2031- 01", "2023-09-01", None),
        (_key(289573)[0] + "#3", "2026-04-04", "$222,729.22"),
    }
    assert not conn.execute("SELECT 1 FROM agency_bid").fetchall()
    assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE portal_url IS NOT NULL").fetchall()


def test_one_year_agreement_authority_survives_a_changed_draft_and_retracts_its_only_quote(conn):
    seed_buyers(conn)
    _cache(conn, 152254, [_reported(152254, 1), _reported(152254, 2)])
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT count(*) FROM agency_award WHERE award_date='2020-07-24'").fetchone()[0] == 2
    _cache(conn, 152256, [_reported(152256)])
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 1
    _cache(conn, 152256, [])
    backfill_from_extraction(conn, "tpa")
    assert not conn.execute("SELECT 1 FROM agency_bid").fetchall()
    assert conn.execute("SELECT count(*) FROM agency_award WHERE award_date='2020-07-24'").fetchone()[0] == 2


def test_explicit_empty_coin_quotation_table_retires_supplemental_prices(conn):
    seed_buyers(conn)
    _cache(conn, 152257, [_reported(152257, 1), _reported(152257, 2)])
    backfill_from_extraction(conn, "tpa")
    _cache(conn, 152257, [])
    backfill_from_extraction(conn, "tpa")
    for table in ("agency_bid", "agency_award", "agency_solicitation"):
        assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


@pytest.mark.parametrize("history_first", [True, False])
def test_cp1_consulting_approvals_and_construction_share_the_project_without_duplicate_recaps(conn, history_first):
    seed_buyers(conn)
    if history_first:
        _cache(conn, 139873, [_reported(139873, 1), _reported(139873, 2)])
        backfill_from_extraction(conn, "tpa")
        assert {r[0] for r in conn.execute("SELECT award_amount FROM agency_award")} == {"$630,000", "$12,300,000"}
    for n in (139877, 139876, 139875, 139874):
        _cache(conn, n, [_reported(n)])
    if not history_first:
        backfill_from_extraction(conn, "tpa")
        _cache(conn, 139873, [_reported(139873, 1), _reported(139873, 2)])
        conn.execute("UPDATE agency_solicitation SET title=? WHERE native_ref='5001-43'", (_reported(139874)["title"],))
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        assert {tuple(r) for r in conn.execute(
            "SELECT lot,award_amount,award_date,report_url FROM agency_award WHERE native_ref='5001-43'"
        )} == {
            ("Consulting ceiling", "$630,000", "2009-03-25", _key(139874)[0]),
            ("Consulting ceiling increase", "$130,000", "2013-11-20", _key(139875)[0]),
            ("Consulting ceiling increase", "$148,000", "2014-04-30", _key(139876)[0]),
            ("Construction base price", "$11,722,000", "2015-12-16", _key(139877)[0]),
        }
        assert tuple(conn.execute(
            "SELECT award_date,award_amount FROM agency_award WHERE native_ref!='5001-43'"
        ).fetchone()) == ("1993-03-24", None)
        assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == 5
        assert conn.execute("SELECT count(*) FROM agency_solicitation").fetchone()[0] == 2
        assert tuple(conn.execute(
            "SELECT title,posted_date,closing_date FROM agency_solicitation WHERE native_ref='5001-43'"
        ).fetchone()) == ("Car Park 1 at 20 Charles Street East - consulting and construction for two additional levels",
                         "2015-09-30", "2015-10-28")
    _check_pending_pairs(conn, [139873, 139874, 139877])


def test_cp1_published_fee_schedules_preserve_credits_and_conflicting_construction_form_amounts(conn):
    seed_buyers(conn)
    for n in (139874, 139875, 139876, 139877):
        _cache(conn, n, [_reported(n)])
    backfill_from_extraction(conn, "tpa")
    assert not conn.execute("SELECT 1 FROM agency_bid WHERE native_ref!='5001-43'").fetchall()
    assert {tuple(r) for r in conn.execute(
        "SELECT report_url,count(*),count(bid_price) FROM agency_bid GROUP BY report_url"
    )} == {(_key(n)[0], count, count) for n, count in [(139874, 10), (139875, 11), (139876, 7), (139877, 49)]}
    assert {tuple(r) for r in conn.execute(
        "SELECT report_url,bid_price FROM agency_bid WHERE price_header IN ('Total Upset Fee','Total additional fee')"
    )} == {(_key(139874)[0], "$545,000"), (_key(139875)[0], "$644,000"), (_key(139876)[0], "$140,150")}
    assert tuple(conn.execute(
        "SELECT bid_price,bid_price_numeric FROM agency_bid WHERE lot LIKE '%Boiler replacement%'"
    ).fetchone()) == ("($6,750)", None)
    assert {tuple(r) for r in conn.execute(
        "SELECT bidder_name_raw,sum(bid_price_numeric) FROM agency_bid "
        "WHERE price_header='Tender A Unoccupied' GROUP BY bidder_name_raw"
    )} == {("Harbridge & Cross Limited", 11722000), ("Kenaidan Contracting Ltd.", 12897000)}
    assert {r[0] for r in conn.execute(
        "SELECT bid_price FROM agency_bid WHERE bidder_name_raw='Harbridge & Cross Limited' "
        "AND result_stage IN ('Construction tender comparison','Discrepant amount recorded by consultant')"
    )} == {"$11,722,000", "$11,822,000", "$11,722,600", "$11,820,000"}
    assert {tuple(r) for r in conn.execute(
        "SELECT bid_price,status FROM agency_bid WHERE bidder_name_raw='Eastern Construction Company Ltd'"
    )} == {("$14,500,000", "non_compliant"), ("$15,500,000", "non_compliant")}


def test_changed_cp1_tender_keeps_the_independent_history_and_unrelated_metadata(conn):
    seed_buyers(conn)
    _cache(conn, 139873, [_reported(139873, 1), _reported(139873, 2)])
    _cache(conn, 139874, [_reported(139874)])
    changed = _reported(139877)
    changed["bids"][0]["amount_raw"] = "$11,722,600"
    _cache(conn, 139877, [changed])
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT count(*) FROM agency_award WHERE report_url=?", (_key(139873)[0],)).fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM agency_bid WHERE report_url=?", (_key(139877)[0],)).fetchone()[0] == 3
    conn.execute("UPDATE agency_solicitation SET title='Unrelated title' WHERE native_ref='5001-43'")
    _cache(conn, 139877, [_reported(139877)])
    backfill_from_extraction(conn, "tpa")
    assert conn.execute(
        "SELECT title FROM agency_solicitation WHERE native_ref='5001-43'"
    ).fetchone()[0] == "Unrelated title"


@pytest.mark.parametrize("document", [139874, 289573, 157734])
def test_newly_empty_history_retires_its_exact_supplemental_approvals(conn, document):
    seed_buyers(conn)
    contracts = [_reported(document)] if document != 289573 else [{}, {}, _reported(289573, 3)] + [{}] * 6
    _cache(conn, document, contracts)
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] >= 2
    _cache(conn, document, [])
    backfill_from_extraction(conn, "tpa")
    for table in ("agency_solicitation", "agency_award"):
        assert not conn.execute(
            f"SELECT 1 FROM {table} WHERE native_ref IN (?,?,?)",
            (_key(document)[0] + "#2", "CA17824", "RFP PS2031- 01"),
        ).fetchall()



@pytest.mark.parametrize("doc,index,count,received,prices", [
    (260688, 6, 7, "September 16, 2025", {
        "EV Charging (FLO Integration)": "$37,395.00", "Business / Fleet Accounts": "$177,660.00",
        "Total": "$215,055.00",
    }),
    (287045, 9, 10, "March 16, 2026", {
        "Display Permit Info in Green P App / Integration with S&B": "$63,512.40",
        "Business Account Enhancements": "$185,244.50", "Total": "$248,756.90",
    }),
])
def test_passport_quotes_distinguish_cost_components_from_total(conn, doc, index, count, received, prices):
    seed_buyers(conn)
    entries = [{}] * count
    entries[index - 1] = _reported(doc, index)
    _cache(conn, doc, entries)
    if doc == 260688:
        # Only pp. 1–2 of the proposal memo are attached. The summary confirms approval.
        backfill_from_extraction(conn, "tpa")
        assert conn.execute("SELECT COUNT(*) FROM agency_bid").fetchone()[0] == 3
        assert not conn.execute("SELECT * FROM agency_award").fetchall()
        summary = dict(_claim([("Passport Parking Inc.", "$215,055.00")]), decision_date="2025-09-18",
                       title="Award to Purchase Accelerated Custom Development from Passport Parking Inc.")
        _cache(conn, 260699, [{}] * 5 + [summary, {}])
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        url = _key(doc)[0]
        ref = f"{url}#{index}"
        bids = list(conn.execute(
            "SELECT lot, bid_price, native_ref, bidder_name_raw, status, price_header, result_stage, report_url "
            "FROM agency_bid"
        ))
        assert len(bids) == 3
        assert {b[0]: b[1] for b in bids} == prices
        assert {tuple(b[2:]) for b in bids} == {(
            ref, "Passport Parking Inc.", "not_stated", "Amount (Excl. HST)", f"Quotation received {received}", url,
        )}
        assert [tuple(r) for r in conn.execute("SELECT native_ref, award_amount FROM agency_award")] == [
            (ref, prices["Total"]),
        ]
    if doc == 260688:
        receipt = conn.execute("SELECT report_url, staff_report_url FROM agency_award").fetchone()
        assert tuple(receipt) == (_key(260699)[0], _key(260688)[0])
        _cache(conn, 260699, [])
        backfill_from_extraction(conn, "tpa")
        assert not conn.execute("SELECT * FROM agency_award").fetchall()
        assert conn.execute("SELECT status FROM agency_solicitation").fetchone()[0] is None
        assert conn.execute("SELECT COUNT(*) FROM agency_bid").fetchone()[0] == 3
    _cache(conn, doc, [])
    backfill_from_extraction(conn, "tpa")
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()
    assert not conn.execute("SELECT * FROM agency_award").fetchall()


@pytest.mark.parametrize("doc,index,count,supplier,stage", [
    (284796, 3, 4, "ChargePoint Canada Inc.", "Quotation for integration work"),
    (259262, 6, 8, "AECOM Canada ULC", "Proposal received June 10, 2025"),
    (255158, 9, 9, "AECOM Canada Ltd.", "Proposal received February 5, 2025"),
])
def test_delegated_proposals_keep_the_quoted_price_unknown(conn, doc, index, count, supplier, stage):
    seed_buyers(conn)
    memo = _reported(doc, index)
    entries = [{}] * count
    entries[index - 1] = memo
    _cache(conn, doc, entries)
    if doc == 255158:
        backfill_from_extraction(conn, "tpa")
        assert conn.execute("SELECT award_date FROM agency_award").fetchone()[0] is None
        summary = dict(_claim([("AECOM", "$55,370")]), title="CP11 Emergency Drainage Repairs in TTC Tunnel",
                       decision_date="2025-03-06")
        _cache(conn, 255157, [{}] * 8 + [summary])
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        rows = conn.execute("SELECT bidder_name_raw, status, bid_price, result_stage, report_url FROM agency_bid")
        assert [tuple(r) for r in rows] == [(supplier, "not_stated", None, stage, _key(doc)[0])]
        awards = conn.execute("SELECT supplier_name_raw, award_amount, award_date FROM agency_award")
        assert [tuple(r) for r in awards] == [
            (supplier, memo["awards"][0]["amount_raw"], "2025-03-06" if doc == 255158 else memo["decision_date"]),
        ]
    memo["title"] += " (changed)"
    _cache(conn, doc, entries)
    backfill_from_extraction(conn, "tpa")
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()


def test_cp11_requires_exact_summary_for_award_day(conn):
    seed_buyers(conn)
    memo = _reported(255158, 9)
    summary = dict(_claim([("AECOM", "$55,370")]), title="CP11 Emergency Drainage Repairs in TTC Tunnel",
                   decision_date="2025-03-06")
    _cache(conn, 255157, [{}] * 8 + [summary])
    _cache(conn, 255158, [{}] * 8 + [memo])
    backfill_from_extraction(conn, "tpa")
    query = "SELECT award_date, report_url, staff_report_url FROM agency_award ORDER BY report_url"
    assert [tuple(r) for r in conn.execute(query)] == [("2025-03-06", _key(255157)[0], _key(255158)[0])]
    summary["decision_date"] = "2025-03-07"
    _cache(conn, 255157, [{}] * 8 + [summary])
    backfill_from_extraction(conn, "tpa")
    assert [tuple(r) for r in conn.execute(query)] == [
        ("2025-03-07", _key(255157)[0], None), (None, _key(255158)[0], None),
    ]


def test_cp11_keeps_summary_and_proposal_when_one_is_pending(conn):
    seed_buyers(conn)
    for doc in (255157, 255158):
        _cache(conn, doc, [{}] * 8 + [_reported(doc, 9)])
    backfill_from_extraction(conn, "tpa")
    _check_pending_pairs(conn, [255157, 255158])


@pytest.mark.parametrize("memo,summary,index,count,title,awards", [
    (260688, 260699, 7, 7, "Succession planning consulting services", {
        ("Korn Ferry", "Seven director and associate director roles", "2025-06-30", "$96,900"),
        ("Korn Ferry", "Change order for four vice president positions", "2025-10-17", "$11,400"),
    }),
    (259262, 259261, 3, 8, "Procurement consulting services for the PARCS selection", {
        ("The Procurement Office", "Original consulting services", "2024-05-23", None),
        ("The Procurement Office", "Extended consulting services", None, "$107,532"),
    }),
])
@pytest.mark.parametrize("first_summary", [True, False])
def test_delegated_extension_is_part_of_the_original_contract(
    conn, memo, summary, index, count, title, awards, first_summary,
):
    seed_buyers(conn)
    first, second = (summary, memo) if first_summary else (memo, summary)
    for doc in (first, second):
        entries = [{}] * count
        entries[index - 1] = _reported(doc, index)
        _cache(conn, doc, entries)
        backfill_from_extraction(conn, "tpa")
        if doc == summary and first_summary:
            assert conn.execute("SELECT COUNT(*) FROM agency_award").fetchone()[0] == 1
            assert not conn.execute("SELECT * FROM agency_bid").fetchall()
            if summary == 259261:
                assert conn.execute("SELECT award_date FROM agency_award").fetchone()[0] is None
            continue
        ref = f"{_key(memo)[0]}#{index}"
        calls = conn.execute("SELECT native_ref, title FROM agency_solicitation")
        assert [tuple(r) for r in calls] == [(ref, title)]
        rows = conn.execute("SELECT supplier_name_raw, lot, award_date, award_amount, native_ref FROM agency_award")
        assert {tuple(r) for r in rows} == {(*award, ref) for award in awards}
        bids = list(conn.execute("SELECT bidder_name_raw, bid_price, status, result_stage, native_ref FROM agency_bid"))
        if memo == 259262:
            assert {tuple(r) for r in bids} == {
                (name, None, "not_stated", "May 2024 consulting quotations", ref)
                for name in ("BLG", "Osler", "The Procurement Office")
            }
        else:
            assert not bids
    if first_summary:
        _check_pending_pairs(conn, [memo, summary])
    _cache(conn, memo, [])
    _cache(conn, summary, [])
    backfill_from_extraction(conn, "tpa")
    for table in ("agency_solicitation", "agency_bid", "agency_award"):
        assert not conn.execute(f"SELECT * FROM {table} WHERE native_ref != 'UNRELATED'").fetchall()


@pytest.mark.parametrize("earlier", [257136, 257137])
def test_july_cp36_memo_revises_the_original_quote_and_adds_a_new_scope(conn, earlier):
    seed_buyers(conn)
    _cache(conn, earlier, [{}, _reported(earlier, 2)])
    backfill_from_extraction(conn, "tpa")
    quotes = "SELECT bidder_name_raw, bid_price, report_url FROM agency_bid"
    assert [tuple(r) for r in conn.execute(quotes)] == (
        [("Eurotech Safety Inc.", None, _key(257137)[0])] if earlier == 257137 else []
    )
    for doc in (259262, 259261):
        _cache(conn, doc, [{}] * 7 + [_reported(doc, 8)])
        backfill_from_extraction(conn, "tpa")
        url = _key(259262)[0]
        assert [tuple(r) for r in conn.execute(
            "SELECT award_date, award_amount, native_ref FROM agency_award"
        )] == [("2025-07-29", "$228,620.34", f"{url}#8")]
        assert [r[0] for r in conn.execute("SELECT native_ref FROM agency_solicitation")] == [f"{url}#8"]
        bids = list(conn.execute(
            "SELECT lot, bid_price, bidder_name_raw, status, hst_basis, report_url FROM agency_bid"
        ))
        assert len(bids) == 3
        assert {r[0]: r[1] for r in bids} == {
            "Original quote": "$188,817.35", "Revised Original Quote": "$187,149.85",
            "Additional Scope (New Quote)": "$41,470.49",
        }
        assert {tuple(r[2:]) for r in bids} == {("Eurotech Safety Inc.", "not_stated", "excluding", url)}
    _cache(conn, 259262, [])
    _cache(conn, 259261, [])
    backfill_from_extraction(conn, "tpa")
    assert [tuple(r) for r in conn.execute(quotes)] == (
        [("Eurotech Safety Inc.", None, _key(257137)[0])] if earlier == 257137 else []
    )
    assert [r[0] for r in conn.execute("SELECT award_amount FROM agency_award")] == ["$188,817.35"]


def test_changed_cp36_revision_cannot_displace_the_earlier_evidence(conn):
    seed_buyers(conn)
    _cache(conn, 257137, [{}, _reported(257137, 2)])
    revised = _reported(259262, 8)
    revised["awards"][0]["contingency_raw"] = "$12,000"
    _cache(conn, 259262, [{}] * 7 + [revised])
    backfill_from_extraction(conn, "tpa")
    assert {r[0] for r in conn.execute("SELECT award_amount FROM agency_award")} == {"$188,817.35", "$228,620.34"}
    assert [tuple(r) for r in conn.execute("SELECT bid_price, report_url FROM agency_bid")] == [
        (None, _key(257137)[0]),
    ]
    _cache(conn, 257137, [])
    backfill_from_extraction(conn, "tpa")
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()


@pytest.mark.parametrize("memo,summary,index,count,fee,day", [
    (260688, 260699, 2, 7, "$250,725.00", "2025-09-03"),
    (284796, 284795, 1, 4, "$109,220.00", "2025-10-24"),
    (287045, 287044, 7, 10, "$60,000.00", "2026-02-27"),
    (290561, 290560, 6, 6, "$155,250", None),
])
def test_signed_contract_fees_and_retrospective_report_dates(conn, memo, summary, index, count, fee, day):
    seed_buyers(conn)
    summary_row = _reported(summary, index)
    entries = [{}] * count
    entries[index - 1] = summary_row
    _cache(conn, summary, entries)
    backfill_from_extraction(conn, "tpa")
    if memo == 290561:
        assert conn.execute("SELECT award_date FROM agency_award").fetchone()[0] is None
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()

    entries[index - 1] = detail = _reported(memo, index)
    _cache(conn, memo, entries)
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        ref = f"{_key(memo)[0]}#{index}"
        assert [r[0] for r in conn.execute("SELECT native_ref FROM agency_solicitation")] == [ref]
        awards = conn.execute("SELECT native_ref, award_amount, award_date, report_url FROM agency_award")
        assert [tuple(r) for r in awards] == [(ref, fee, day, _key(memo)[0])]
        bids = conn.execute("SELECT native_ref, bidder_name_raw, bid_price, status, result_stage FROM agency_bid")
        assert [tuple(r) for r in bids] == ([
            (ref, "Steer Davies Gleave North America Inc.", None, "not_stated", "Design services quotation")
        ] if memo == 260688 else [])
    _check_pending_pairs(conn, [memo, summary])
    detail["title"] += " (changed)"
    _cache(conn, memo, entries)
    backfill_from_extraction(conn, "tpa")
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()
    assert {r[0] for r in conn.execute("SELECT award_amount FROM agency_award WHERE native_ref != 'UNRELATED'")} == {
        summary_row["awards"][0]["amount_raw"], detail["awards"][0]["amount_raw"],
    }


def test_acceo_support_annual_rate_is_a_separate_board_approval(conn):
    seed_buyers(conn)
    platform = _reported(119785, 2)
    _cache(conn, 119785, [_reported(119785), platform])
    query = "SELECT lot, award_amount, award_date, report_url, staff_report_url FROM agency_award"
    for _ in range(2):
        backfill_from_extraction(conn, "tpa")
        awards = list(conn.execute(query))
        assert len(awards) == 2
        assert {r[0]: r[1] for r in awards} == {
            "Enforcement platform, equipment and implementation": "$438,435.90",
            "Support after warranty, annual cost for four years": "$94,228.52",
        }
        assert {tuple(r[2:]) for r in awards} == {(
            "2018-08-24", "https://secure.toronto.ca/council/agenda-item.do?item=2018.PA13.1", _key(119785)[0],
        )}
    _cache(conn, 119785, [])
    backfill_from_extraction(conn, "tpa")
    assert not conn.execute("SELECT * FROM agency_award").fetchall()
    assert not conn.execute("SELECT * FROM agency_solicitation").fetchall()


def test_acceo_extension_distinguishes_approved_first_year_from_option_ceiling(conn):
    seed_buyers(conn)
    _cache(conn, 289572, [{}] * 5 + [_reported(289572, 6)] + [{}] * 3)
    backfill_from_extraction(conn, "tpa")
    assert [tuple(r) for r in conn.execute("SELECT award_amount, award_date FROM agency_award")] == [
        ("$196,582.96", None),
    ]
    _cache(conn, 289573, [{}] * 5 + [_reported(289573, 6)] + [{}] * 3)
    backfill_from_extraction(conn, "tpa")
    assert [tuple(r) for r in conn.execute("SELECT lot, award_amount, award_date FROM agency_award")] == [
        ("Support extension, 2026 to 2027", "$91,016.08", "2026-05-15"),
    ]
    assert not conn.execute("SELECT * FROM agency_bid").fetchall()
    _check_pending_pairs(conn, [289572, 289573])


@pytest.mark.parametrize("memo,index,count", [(284796, 1, 4), (287045, 7, 10), (289573, 6, 9), (290561, 6, 6)])
def test_completed_empty_memo_retires_reviewed_fee_without_other_awards(conn, memo, index, count):
    seed_buyers(conn)
    entries = [{}] * count
    entries[index - 1] = _reported(memo, index)
    _cache(conn, memo, entries)
    backfill_from_extraction(conn, "tpa")
    assert conn.execute("SELECT COUNT(*) FROM agency_award").fetchone()[0] == 1
    _cache(conn, memo, [])
    backfill_from_extraction(conn, "tpa")
    assert not conn.execute("SELECT * FROM agency_award").fetchall()
    assert not conn.execute("SELECT * FROM agency_solicitation").fetchall()

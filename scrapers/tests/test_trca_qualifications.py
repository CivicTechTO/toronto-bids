"""Separate submitted TRCA applications, tender responses and invitations."""

from collections import Counter
from importlib import resources
import json
import tomllib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.linking.agency_portal import reviewed_links
from toronto_bids.models import AgencySolicitation, BackgroundPdf, PortalListing
from toronto_bids.sources.trca_decisions import _evidence
from toronto_bids.store import db


DATA = resources.files("toronto_bids.data").joinpath("trca_qualifications.toml")
CASES = {r["ref"]: r for r in tomllib.loads(DATA.read_text(encoding="utf-8"))["competition"]}


def _stage(conn, ref, number=0, *, mutate=None):
    item = CASES[ref]
    url, digest, position, raw, posted, closing = item["reports"][number]
    passed = [name for name, tag in item["applicants"] if tag == "passed"]
    others = [name for name, tag in item["applicants"] if tag != "passed"]
    if ref == "10042488":
        others[others.index("Buildscapes Construction Ltd.")] = "560789 Ontario Limited o/a R&M Construction"
    record = dict(reference=raw, title=item["title"], stage="prequalification_then_tender",
                  posted_date=posted, closed_date=closing, prequalified=others, invited_to_tender=passed,
                  declared_submissions=len(passed + others), bids=[], awards=[])
    if ref != "10035673":
        record["bids"] = [dict(supplier_name=passed[0], amount_raw="$1,200.00", status="not_stated")]
        record["bids"].extend(dict(supplier_name=name, status="disqualified") for name in item.get("barred", []))
    if "tender_submissions" in item:
        total = item["tender_submissions"]
        record.update(declared_submissions=total,
                      bids=[dict(supplier_name=name, status="not_stated") for name in passed[:total]])
        if ref == "10040440":
            record["prequalified"] = passed
    doc = int(url.split("=")[-1])
    for decision in _evidence()["decision"]:
        for src, pos, _, date, *override in decision["reports"]:
            if (src, pos) == (doc, position):
                pairs = override[0] if override else decision["awards"]
                if isinstance(pairs, str):
                    pairs = [[name, pairs] for name, _ in decision["awards"]]
                record.update(decision_date=date, awards=[
                    dict(supplier_name=name, amount_raw=amount) for name, amount in pairs])
    for table in _evidence()["prices"]:
        for src, pos, _, _, _, rows in table["reports"]:
            if (src, pos) == (doc, position):
                record["bids"] = [dict(supplier_name=name, amount_raw=price or None, status=status)
                                  for name, price, status in rows]
    if ref == "10040951":
        record["bids"] = [
            dict(supplier_name="Dynex Construction Inc.", amount_raw="$2,947,485.00", status="compliant"),
            dict(supplier_name="560789 Ontario Limited o/a R&M Construction", amount_raw="$3,611,536.80",
                 status="not_stated"),
            dict(supplier_name="2220742 Ontario Limited o/a Bronte Construction", amount_raw="$4,417,565.60",
                 status="not_stated"),
        ]
    if mutate:
        mutate(record)
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION,
                      json.dumps({"contracts": [{}] * (position - 1) + [record]}))
    return url


def _bids(conn, ref):
    return [tuple(r) for r in conn.execute("""SELECT bidder_name_raw, status, result_stage, bid_price,
        report_url FROM agency_bid WHERE native_ref=? ORDER BY bidder_name_raw""", (ref,))]


def test_named_qualification_applications_and_distinct_later_stages():
    counts = Counter()
    urls = set()
    assert len(CASES) == 22
    for ref, case in CASES.items():
        url = case["reports"][0][0]
        assert url not in urls and case["pages"] and case["kind"] in ("RFPQ", "RFSQ")
        urls.add(url)
        assert len(dict(case["applicants"])) == len(case["applicants"])
        counts.update(stage for _, stage in case["applicants"])
        assert all(dict(case["applicants"])[name] == "passed" for name in case.get("barred", []))
    assert counts == {"passed": 125, "not_stated": 57, "disqualified": 18, "non_compliant": 8}
    links = [r for r in reviewed_links("trca_board") if r["native_ref"] in urls]
    assert len(links) == 5
    for item in links:
        tender, = (r for r in reviewed_links("trca_board") if r["native_ref"] == item["portal_ref"])
        assert tender["other_notice_url"] == item["portal_url"]
        assert item["other_notice_url"] == tender["portal_url"]
        assert item["closing_date"] < tender["closing_date"]


def test_qualified_subset_does_not_imply_all_eighteen_names_were_published(conn):
    buyer = seed_buyers(conn)["trca"]
    ref = "10021391"
    item = CASES[ref]
    assert item["application_count"] == 18
    db.upsert_row(conn, AgencySolicitation(buyer, ref, item["previous_title"], posted_date="2019-06-07",
                  closing_date="2019-10-03", source="trca_board"), overwrite=False)
    url = _stage(conn, ref)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert len(_bids(conn, url)) == len(_bids(conn, ref)) == 5
        assert all(stage == "Prequalification passed" and amount is None
                   for _, _, stage, amount, _ in _bids(conn, url))
        assert set(map(tuple, conn.execute("SELECT native_ref,posted_date,closing_date FROM agency_solicitation"))) == {
            (url, "2019-06-07", "2019-06-21"), (ref, "2019-09-12", "2019-10-03"),
        }


def test_master_qualification_has_its_own_identifier_and_leaves_the_tender_dates_intact(conn):
    buyer = seed_buyers(conn)["trca"]
    ref = "10043326"
    url = _stage(conn, ref)
    link, = (r for r in reviewed_links("trca_board") if r["native_ref"] == ref)
    db.upsert_row(conn, PortalListing(buyer, link["portal_url"], ref, link["portal_title"],
                  posted_date="2025-06-11T19:45:00+00:00", closing_date=link["portal_closing_date"],
                  source="bids_tenders"), overwrite=False)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert len(_bids(conn, ref)) == 13 and len(_bids(conn, "10044924")) == 6
        assert not _bids(conn, url)
        assert all(stage == "Prequalification passed for Category A1" and amount is None and source == url
                   for _, _, stage, amount, source in _bids(conn, ref))
        assert set(map(tuple, conn.execute("""
            SELECT native_ref,posted_date,closing_date,portal_url FROM agency_solicitation
        """))) == {(ref, None, None, link["portal_url"]), ("10044924", "2026-09-22", "2026-10-23", None)}


def test_highland_qualification_preserves_unsuccessful_rankings_without_disqualifying(conn):
    seed_buyers(conn)
    ref = "10045110"
    url = _stage(conn, ref)
    backfill_from_extraction(conn, "trca")
    assert len(_bids(conn, ref)) == 3
    assert Counter((status, stage, value) for _, status, stage, value, _ in _bids(conn, url)) == {
        ("not_stated", "Prequalification passed", None): 5,
        ("not_stated", "Prequalification outside the five highest ranked", None): 13,
    }


def test_meadoway_table_supplies_five_applications_missing_from_cached_lists(conn):
    seed_buyers(conn)
    ref = "10040440"
    url = _stage(conn, ref)
    backfill_from_extraction(conn, "trca")
    rows = _bids(conn, url)
    assert len(rows) == 11 and len(_bids(conn, ref)) == 4
    assert [name for name, status, *_ in rows if status == "disqualified"] == ["CSL Group"]
    assert sum(stage == "Prequalification passed" for _, _, stage, *_ in rows) == 6


def test_home_smith_park_cost_ceiling_requires_the_vote_and_has_no_submitted_price(conn):
    seed_buyers(conn)
    ref = "10022883"

    def ceiling(c):
        c.update(decision_date="2020-10-23",
                 bids=[dict(supplier_name="Dynex Construction Inc.", status="compliant", amount_raw="$522,095")],
                 awards=[dict(supplier_name="Dynex Construction Inc.", amount_raw="$522,095")])

    staff = _stage(conn, ref, mutate=ceiling)
    backfill_from_extraction(conn, "trca")
    assert len(_bids(conn, staff)) == 3 and len(_bids(conn, ref)) == 1
    assert _bids(conn, ref)[0][3] is None
    assert not conn.execute("SELECT 1 FROM agency_award").fetchone()
    minutes = _stage(conn, ref, 1, mutate=ceiling)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert len(_bids(conn, ref)) == 1 and _bids(conn, ref)[0][3] is None
        assert list(map(tuple, conn.execute("""
            SELECT native_ref,award_amount,award_date,report_url,staff_report_url FROM agency_award
        """))) == [(ref, "$522,095", "2020-10-23", minutes, staff)]


@pytest.mark.parametrize("change", [
    lambda c: c.update(declared_submissions=18), lambda c: c["bids"].pop(),
    lambda c: c["invited_to_tender"].pop(), lambda c: c["prequalified"].pop(),
    lambda c: c.update(stage="single_stage", prequalified=[], invited_to_tender=[]),
])
def test_inconsistent_highland_table_cannot_replace_prior_evidence(conn, change):
    seed_buyers(conn)
    url = _stage(conn, "10045110")
    backfill_from_extraction(conn, "trca")
    before = _bids(conn, url)
    _stage(conn, "10045110", mutate=change)
    with pytest.raises(RuntimeError, match="qualification"):
        backfill_from_extraction(conn, "trca")
    assert len(before) == 18 and before == _bids(conn, url)


def test_mandatory_site_meeting_exclusion_is_not_a_submitted_tender(conn):
    buyer = seed_buyers(conn)["trca"]
    ref = "10035559"
    item = CASES[ref]
    db.upsert_row(conn, AgencySolicitation(buyer, ref, item["previous_title"], posted_date="2021-02-11",
                  closing_date="2021-04-21", source="trca_board"), overwrite=False)
    _stage(conn, ref, 1)
    url = _stage(conn, ref)
    cached = list(conn.execute("SELECT * FROM extraction_cache"))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        apps, bids = _bids(conn, url), _bids(conn, ref)
        assert len(apps) == 10 and len(bids) == 1
        assert all(not price and report == url for _, _, _, price, report in apps)
        assert sum(status == "disqualified" for _, status, *_ in apps) == 3
        assert {name for name, _, step, *_ in apps if "mandatory" in step} == set(item["barred"])
        assert bids[0][3] == "$1,200.00"
        assert dict(conn.execute("SELECT native_ref,posted_date FROM agency_solicitation")) == {
            url: "2021-02-11", ref: "2021-03-25",
        }
        assert list(map(tuple, conn.execute("SELECT native_ref,award_date FROM agency_award"))) == [
            (ref, "2021-04-30")]
        assert list(conn.execute("SELECT * FROM extraction_cache")) == cached
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (url,))
    backfill_from_extraction(conn, "trca")
    assert _bids(conn, url) == apps and len(_bids(conn, ref)) == 1


def test_qualification_alone_proves_no_tender_and_no_award(conn):
    seed_buyers(conn)
    url = _stage(conn, "10035673")
    backfill_from_extraction(conn, "trca")
    assert not _bids(conn, "10035673")
    assert len(_bids(conn, url)) == 7
    assert {name for name, status, *_ in _bids(conn, url) if status == "disqualified"} == {
        "Orin Contractors Corp.", "Pacific Paving Ltd.",
    }
    assert not conn.execute("SELECT * FROM agency_award").fetchone()


def test_bad_tender_issue_year_is_left_empty(conn):
    seed_buyers(conn)
    url = _stage(conn, "10021850")
    backfill_from_extraction(conn, "trca")
    assert dict(conn.execute("SELECT native_ref,posted_date FROM agency_solicitation")) == {
        url: "2019-08-13", "10021850": None,
    }


def test_pulled_item_preserves_the_application_and_tender_tables_but_no_award(conn):
    buyer = seed_buyers(conn)["trca"]
    ref = "10040951"
    url = _stage(conn, ref)
    db.upsert_row(conn, AgencySolicitation(buyer, ref, CASES[ref]["previous_title"], "awarded",
                  posted_date="2024-02-26", closing_date="2024-03-19", source="trca_board"), overwrite=False)
    for complete in (False, True):
        if complete:
            # The original minutes contain other procurement records. Their
            # PDF alone is enough to establish that this item was pulled.
            minutes, sha, *_ = CASES[ref]["reports"][1]
            db.upsert_row(conn, BackgroundPdf(minutes, kind="agency_board", sha256=sha), overwrite=False)
        backfill_from_extraction(conn, "trca")
        assert len(_bids(conn, url)) == 6 and len(_bids(conn, ref)) == 3
        assert not conn.execute("SELECT * FROM agency_award").fetchone()
        assert tuple(conn.execute(
            "SELECT status,posted_date,closing_date FROM agency_solicitation WHERE native_ref=?", (ref,),
        ).fetchone()) == (None, "2024-11-22", None)


@pytest.mark.parametrize("extra", [False, True])
def test_equal_portal_numbers_require_the_correct_stage_and_dates(conn, extra):
    buyer = seed_buyers(conn)["trca"]
    ref = "10042572"
    url = _stage(conn, ref)
    links = {r["native_ref"]: r for r in reviewed_links("trca_board") if r["portal_ref"] == ref}
    for row in links.values():
        db.upsert_row(conn, PortalListing(buyer, row["portal_url"], ref, row["portal_title"],
                      posted_date=row["portal_posted_date"], closing_date=row["portal_closing_date"],
                      source="bids_tenders"), overwrite=False)
    if extra:
        db.upsert_row(conn, PortalListing(buyer, "https://example.org/again", ref, "Third notice",
                      source="bids_tenders"), overwrite=False)
    backfill_from_extraction(conn, "trca")
    actual = dict(conn.execute("SELECT native_ref,portal_url FROM agency_solicitation"))
    assert actual == {k: None if extra else links[k]["portal_url"] for k in (url, ref)}


def test_copied_name_instead_of_an_applicant_is_corrected_from_the_table(conn):
    seed_buyers(conn)
    url = _stage(conn, "10042488")
    backfill_from_extraction(conn, "trca")
    rows = _bids(conn, url)
    assert len(rows) == 19
    assert {name for name, *_ in rows} == set(dict(CASES["10042488"]["applicants"]))
    assert sum(status == "disqualified" for _, status, *_ in rows) == 6


@pytest.mark.parametrize("change", [
    lambda c: c.update(reference="10099999"), lambda c: c.update(declared_submissions=8),
    lambda c: c.update(posted_date="2020-12-01"), lambda c: c.update(title="Other"),
    lambda c: c["prequalified"].pop(), lambda c: c["invited_to_tender"].pop(),
    lambda c: c["bids"][-1].update(amount_raw="$2.00"), lambda c: c["bids"].pop(),
])
def test_changed_records_stop_before_replacing_an_earlier_review(conn, change):
    seed_buyers(conn)
    url = _stage(conn, "10035559")
    backfill_from_extraction(conn, "trca")
    before = _bids(conn, url)
    _stage(conn, "10035559", mutate=change)
    with pytest.raises(RuntimeError, match="qualification"):
        backfill_from_extraction(conn, "trca")
    assert _bids(conn, url) == before

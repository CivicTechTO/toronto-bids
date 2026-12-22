"""Original office decisions, recap suppression and the later design extension."""

import hashlib
import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.models import AgencyAward, AgencySolicitation, BackgroundPdf
from toronto_bids.sources import trca_office as office, trca_review as review
from toronto_bids.store import db


@pytest.fixture
def annual(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["trca"]
    data = review._minute_books("trca_history_2017.toml")
    data["items"] = {ref: data["items"][ref] for ref in ("10004404", "10004424", "10006270")}
    folder = tmp_path / "agencies" / "trca_history"
    folder.mkdir(parents=True)
    for doc, entry in data["documents"].items():
        content = f"%PDF-1.5\n{doc}".encode()
        entry["sha256"] = hashlib.sha256(content).hexdigest()
        (folder / (entry["sha256"] + ".pdf")).write_bytes(content)
    monkeypatch.setattr(review, "_minute_books", lambda filename: data)
    return buyer, tmp_path


def _cache(conn, doc, contracts):
    digest = office._DIGESTS[doc]
    db.upsert_row(conn, BackgroundPdf(office._URLS[doc], kind="agency_board", sha256=digest), overwrite=False)
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))


def _claim(title, name, date, amount=None, ref=None):
    return {"reference": ref, "title": title, "decision_date": date,
            "awards": [{"supplier_name": name, "amount_raw": amount}]}


def _recap(team):
    return [
        _claim("Project management", "Jones Lang LaSalle Canada (JLL)", "2017-05-17", ref="unknown"),
        _claim("Design services", team, "2017-08-30", ref="unknown"),
        _claim("Construction", "Eastern Construction Company Limited", "2017-11-03", ref="unknown"),
    ]


def _brock(minutes=True):
    amount = "$1,375,000"
    claim = _claim("Brock South", "TACC Construction Ltd", "2020-05-22", amount,
                   "10033336" if minutes else "#10033336")
    firms = ["TACC Construction Ltd", "Gentile Contracting Ltd", "Roni Excavating Ltd."]
    claim.update(posted_date="2020-04-21", declared_submissions=6, declared_compliant=3, bids=[
        {"supplier_name": firm, "rank": rank, "status": "compliant",
         "amount_raw": amount if minutes and rank == 1 else None}
        for rank, firm in enumerate(firms, 1)
    ])
    return claim


@pytest.mark.parametrize("documents", [(5721,), (5859,), (5721, 5859)])
def test_brock_south_ranking_does_not_turn_tipping_revenue_into_a_purchase(conn, documents):
    buyer = seed_buyers(conn)["trca"]
    staff = review._ESCRIBE.replace("FileStream", "filestream") + "5721"
    if 5721 in documents:
        digest = review._DOCUMENTS["5721"]
        db.upsert_row(conn, BackgroundPdf(staff, kind="agency_board", sha256=digest), overwrite=False)
        db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": [_brock(False)]}))
    if 5859 in documents:
        _cache(conn, 5859, [_brock(), {}] + _recap(office._DESIGN))
    db.upsert_row(conn, AgencySolicitation(
        buyer, "10033336", source="trca_board", posted_date="2020-04-21",
        title="Aquatic Park Sailing Club Lease Renewal at Tommy Thompson Park",
    ), overwrite=False)
    raw = list(conn.execute("SELECT sha256, result_json FROM extraction_cache ORDER BY sha256"))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        title, status = conn.execute(
            "SELECT title, status FROM agency_solicitation WHERE native_ref='10033336'"
        ).fetchone()
        assert "topsoil" in title and "Brock South" in title
        assert status == ("awarded" if 5859 in documents else None)
        rows = list(conn.execute("SELECT * FROM agency_bid WHERE native_ref='10033336'"))
        assert len(rows) == 3
        assert {b["bidder_name_raw"] for b in rows} == {b["supplier_name"] for b in _brock()["bids"]}
        for bid in rows:
            assert bid["report_url"] == (staff if 5721 in documents else office._URLS[5859])
            assert bid["bid_price"] is None and bid["bid_price_numeric"] is None
            assert bid["status"] == "compliant" and bid["result_stage"].startswith("Ranked proposals")
        awards = list(conn.execute("SELECT * FROM agency_award WHERE native_ref='10033336'"))
        assert len(awards) == int(5859 in documents)
        for award in awards:
            assert award["supplier_name_raw"] == "TACC Construction Ltd"
            assert award["award_amount"] is None and award["award_amount_numeric"] is None
            assert award["report_url"] == office._URLS[5859]
            assert award["staff_report_url"] == (staff if 5721 in documents else None)
    assert list(conn.execute("SELECT sha256, result_json FROM extraction_cache ORDER BY sha256")) == raw


def test_brock_south_change_to_a_submitted_price_requires_review(conn):
    claim = _brock()
    claim["bids"][1]["amount_raw"] = "$12,345"
    with pytest.raises(RuntimeError, match="rankings changed"):
        review._review_rosters(conn, 5859, [claim])


def test_annual_preserves_submitted_stages_fees_and_authority_dates(conn, annual):
    _, root = annual
    assert review.import_year(conn, root, year=2017) == {
        "agency_solicitation": 3, "agency_bid": 16, "agency_award": 3,
    }
    assert not any(review.import_year(conn, root, year=2017).values())
    assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE closing_date IS NOT NULL").fetchone()
    assert [tuple(r) for r in conn.execute(
        "SELECT native_ref, award_amount_numeric, award_date FROM agency_award ORDER BY native_ref"
    )] == [("10004404", 848630, "2017-05-19"), ("10004424", 3533860, "2017-09-22"),
           ("10006270", 180000, "2017-11-17")]
    bids = {r["bidder_name_raw"]: r for r in conn.execute("SELECT * FROM agency_bid")}
    assert bids["Future Insulation Systems"]["status"] == "disqualified"
    assert bids["Future Insulation Systems"]["bid_price"] is None
    assert bids["Jones Lang LaSalle"]["hst_basis"] == "excluding"
    design = [b for b in bids.values() if b["native_ref"] == "10004424"]
    assert len(design) == 5
    assert all(b["status"] == "compliant" and b["hst_basis"] is None for b in design)
    assert {b["bid_price_numeric"] for b in design} == {2810765, 2948700, 3533860, 3750885, 4070000}
    stage_two = [b for b in bids.values() if b["result_stage"] == "Stage 2 technical and fee proposals"]
    assert {b["bid_price_numeric"] for b in stage_two} == {120000, 180000, 210000}
    assert all("Pre-Construction" in b["price_header"] for b in stage_two)
    for name in ("Gillam Group", "The Atlas Corporation"):
        assert bids[name]["result_stage"] == "Qualification submissions"
        assert bids[name]["bid_price"] is None


def test_recaps_do_not_create_history_without_books_or_move_other_slots(conn, annual):
    _, root = annual
    _cache(conn, 5609, _recap("a team led by " + office._DESIGN))
    other = _claim("Other work", "Other firm", "2020-05-22", "$11")
    _cache(conn, 5859, [_brock(), other] + _recap(office._DESIGN))
    _cache(conn, 4394, [_claim("Construction", office._BUILDER, "2017-11-17", "$180,000")])
    _cache(conn, 5559, [_claim("Construction", office._BUILDER, "2017-11-17", ref="RES.#A216/17"), {}])
    revisions = [{} for _ in range(59)]
    revisions[57] = _claim("Final design", office._REVISION_TEAM, None, "$3,533,860.00")
    revisions[58] = other
    _cache(conn, 5572, revisions)
    raw = list(conn.execute("SELECT sha256, result_json FROM extraction_cache ORDER BY sha256"))

    def refs():
        return {r[0] for r in conn.execute("SELECT native_ref FROM agency_award WHERE source='trca_board'")}

    others = {"10033336", office._URLS[5859] + "#2", office._URLS[5572] + "#59"}
    backfill_from_extraction(conn, "trca")
    assert refs() == others | {office._URLS[4394]}
    review.import_year(conn, root, year=2017)
    assert refs() == others
    backfill_from_extraction(conn, "trca")
    assert refs() == others
    assert list(conn.execute("SELECT sha256, result_json FROM extraction_cache ORDER BY sha256")) == raw


@pytest.mark.parametrize("metadata", [
    {}, {"title": "Different procurement"}, {"closing_date": "2017-04-21"},
    {"posted_date": "2017-04-12"}, {"portal_url": "https://example.org/call"},
])
def test_import_retires_only_exact_unlinked_placeholders(conn, annual, metadata):
    buyer, root = annual
    _cache(conn, 5609, _recap("a team led by " + office._DESIGN))
    url = office._URLS[5609]
    ref = url + "#1"
    fields = {"title": "Project management", "status": "awarded", **metadata}
    db.upsert_row(conn, AgencySolicitation(buyer, ref, source="trca_board", **fields), overwrite=False)
    db.upsert_row(conn, AgencyAward(buyer, ref, office._MANAGER, award_date="2017-05-17",
                                    report_url=url, source="trca_board"), overwrite=False)
    review.import_year(conn, root, year=2017)
    assert not conn.execute("SELECT 1 FROM agency_award WHERE native_ref=?", (ref,)).fetchone()
    row = conn.execute("SELECT * FROM agency_solicitation WHERE native_ref=?", (ref,)).fetchone()
    assert bool(row) == bool(metadata)
    if row:
        assert all(row[k] == v for k, v in metadata.items())


def test_changed_recap_slot_aborts_both_imports(conn, annual):
    _, root = annual
    contracts = _recap("a team led by " + office._DESIGN)
    _cache(conn, 5609, [contracts[1], contracts[0], contracts[2]])
    with pytest.raises(ValueError, match="5609 at slot 1"):
        backfill_from_extraction(conn, "trca")
    with pytest.raises(ValueError, match="5609 at slot 1"):
        review.import_year(conn, root, year=2017)
    assert not conn.execute("SELECT 1 FROM agency_solicitation").fetchone()


def _extension(conn):
    _cache(conn, 15575, [
        _claim("Contract extension", office._DESIGN + " (the Design Team)", "2023-11-17", "$5,500,000"), {},
    ])
    _cache(conn, 15586, [
        _claim(office._STALE["10004424"], office._DESIGN, "2023-11-17", "$5,500,000", "#10004424"),
    ])


def test_existing_extension_reconciles_with_original_and_preserves_caller_transaction(conn, annual):
    buyer, root = annual
    _extension(conn)
    for ref, title in office._STALE.items():
        db.upsert_row(conn, AgencySolicitation(buyer, ref, title, "awarded", source="trca_board"), overwrite=False)
    db.upsert_row(conn, AgencyAward(buyer, "10004424", office._DESIGN, "$5,500,001", award_date="2023-11-17",
                                    report_url=office._URLS[15586], source="trca_board"), overwrite=False)
    with pytest.raises(ValueError, match="10004424"):
        review.import_year(conn, root, year=2017)
    assert conn.in_transaction
    assert conn.execute("SELECT count(*) FROM agency_solicitation WHERE source='trca_board'").fetchone()[0] == 3
    assert not conn.execute("SELECT 1 FROM agency_bid").fetchone()
    conn.execute("UPDATE agency_award SET award_amount='$5,500,000', award_amount_numeric=5500000")
    assert review.import_year(conn, root, year=2017)["agency_solicitation"] == 0
    assert conn.in_transaction
    for _ in range(2):
        assert not any(review.import_year(conn, root, year=2017).values())
        assert [tuple(r) for r in conn.execute(
            "SELECT award_date, award_amount, report_url, staff_report_url FROM agency_award "
            "WHERE native_ref='10004424' ORDER BY award_date"
        )] == [("2017-09-22", "$3,533,860", office._BOOK, None),
               ("2023-11-17", "$5,500,000", office._URLS[15575], office._URLS[15586])]
        assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == 4
        backfill_from_extraction(conn, "trca")


def test_signed_extension_survives_until_staff_report_can_supply_the_number(conn, annual):
    _, root = annual
    _extension(conn)
    conn.execute("DELETE FROM extraction_cache WHERE sha256=?", (office._DIGESTS[15586],))
    backfill_from_extraction(conn, "trca")
    review.import_year(conn, root, year=2017)
    assert conn.execute("SELECT native_ref FROM agency_award WHERE source='trca_board'").fetchone()[0] == (
        office._URLS[15575] + "#1")
    _extension(conn)
    backfill_from_extraction(conn, "trca")
    assert [r[0] for r in conn.execute("SELECT native_ref FROM agency_award WHERE source='trca_board'")] == ["10004424"]
    assert conn.execute("SELECT count(*) FROM agency_solicitation").fetchone()[0] == 3

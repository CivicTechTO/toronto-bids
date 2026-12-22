"""TRCA votes, fee tables and bidder findings on partial and repeated archives."""

import json

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.linking.agency_reference import normalize_agency_reference
from toronto_bids.models import AgencyAward, BackgroundPdf
from toronto_bids.sources import trca_annual, trca_review
from toronto_bids.sources.trca_decisions import Review, _evidence
from toronto_bids.store import db


def _doc(number):
    if number == 12379:
        return trca_annual.cost_register()["documents"][str(number)]
    if number == 20458:
        return trca_review._ESCRIBE + "20458", trca_review._DOCUMENTS["20458"], "agency_board"
    return _evidence()["documents"][str(number)]


def _stage(conn, number, contracts=None):
    url, sha, kind = _doc(number)
    db.upsert_row(conn, BackgroundPdf(url, kind=kind, sha256=sha), overwrite=True)
    if contracts is not None:
        db.mark_extracted(conn, sha, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    return url


def _inputs(ref, number):
    """Build only the recorded slots for this call. Leave other agenda items intact."""
    contracts = []

    def slot(index, raw):
        while len(contracts) < index:
            contracts.append({})
        c = contracts[index - 1]
        c["reference"] = raw or None
        return c

    data = _evidence()
    for item in data["decision"]:
        if item["ref"] != ref:
            continue
        for doc, i, raw, date, *override in item["reports"]:
            if doc != number:
                continue
            pairs = override[0] if override else item["awards"]
            if isinstance(pairs, str):
                pairs = [[name, pairs] for name, _ in item["awards"]]
            slot(i, raw).update(decision_date=date or None, awards=[
                {"supplier_name": name, "amount_raw": price or None} for name, price in pairs
            ])
    for item in data["prices"]:
        if item["ref"] != ref:
            continue
        for doc, i, raw, date, _, bids in item["reports"]:
            if doc == number:
                slot(i, raw).update(decision_date=date or None, bids=[
                    {"supplier_name": name, "amount_raw": price or None, "status": status} for name, price, status in bids
                ])
    for item in data["findings"]:
        if item["ref"] != ref:
            continue
        for name, _, *observations in item["rows"]:
            for doc, i, raw, status, price in observations:
                if doc == number:
                    slot(i, raw).setdefault("bids", []).append(
                        {"supplier_name": name, "amount_raw": price or None, "status": status})
    for item in data["lot_table"]:
        doc, i, raw, date = item["report"]
        if doc == number and normalize_agency_reference("trca", raw) == ref:
            slot(i, raw).update(decision_date=date, bids=[
                {"supplier_name": name, "amount_raw": price or None, "amount_basis": basis or None,
                 "status": status, "rank": rank or None}
                for name, price, basis, status, rank, *_ in item["rows"]
            ])
    assert contracts
    return contracts


def test_unique_document_slots_and_supported_references():
    data = _evidence()
    for group in ("decision", "prices"):
        used = set()
        for item in data[group]:
            if group == "decision":
                doc, page, resolution, date = item["motion"]
                assert _doc(doc) and page and resolution
                assert all(_doc(n) for n in item.get("additional", []))
                assert "alternate" not in item or _doc(item["alternate"])
            for doc, i, raw, *_ in item["reports"]:
                assert _doc(doc) and i > 0 and (doc, i) not in used
                used.add((doc, i))
                if (doc, i) != (5572, 133):
                    assert normalize_agency_reference("trca", raw) == item["ref"]
    for item in data["findings"]:
        assert all(_doc(doc) and pages for doc, pages in item["evidence"])
        for name, status, *observations in item["rows"]:
            assert name and status and observations
            for doc, i, raw, *_ in observations:
                assert _doc(doc) and i > 0 and normalize_agency_reference("trca", raw) == item["ref"]


@pytest.mark.parametrize("order", [(18126, 18215), (18215, 18126)])
def test_printed_bid_and_approved_ceiling_are_independent(conn, order):
    seed_buyers(conn)
    for doc in order:
        _stage(conn, doc, _inputs("10042061", doc))
    cached = list(conn.execute("SELECT * FROM extraction_cache"))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert conn.execute("SELECT COUNT(*) FROM agency_bid").fetchone()[0] == 10
        assert tuple(conn.execute(
            "SELECT bid_price,hst_basis,price_header,report_url FROM agency_bid WHERE bidder_name_raw='Unique Builders Inc.'"
        ).fetchone()) == ("$531,228.00", "excluding", "Fee (Plus HST)", _doc(18126)[0])
        assert list(map(tuple, conn.execute(
            "SELECT award_amount,award_date,report_url,staff_report_url FROM agency_award"
        ))) == [("$531,227.69", "2024-11-22", _doc(18215)[0], _doc(18126)[0])]
        assert list(conn.execute("SELECT * FROM extraction_cache")) == cached
    conn.execute("DELETE FROM background_pdf WHERE url=?", (_doc(18215)[0],))
    backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT 1 FROM agency_award").fetchone()
    assert conn.execute("SELECT status FROM agency_solicitation").fetchone()[0] is None
    assert conn.execute("SELECT COUNT(*) FROM agency_bid").fetchone()[0] == 10


def test_recap_alone_can_supply_only_the_decision(conn):
    seed_buyers(conn)
    _stage(conn, 18215, _inputs("10042061", 18215))
    backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT 1 FROM agency_bid").fetchone()
    assert conn.execute("SELECT award_amount FROM agency_award").fetchone()[0] == "$531,227.69"


def test_meadoway_rejects_misaligned_prices_and_preserves_pending_corrected_table(conn):
    seed_buyers(conn)
    _stage(conn, 3193, _inputs("10009458", 3193))
    backfill_from_extraction(conn, "trca")
    assert tuple(conn.execute("SELECT COUNT(*), COUNT(bid_price) FROM agency_bid").fetchone()) == (12, 0)
    assert not conn.execute("SELECT 1 FROM agency_award").fetchone()
    _stage(conn, 3158, _inputs("10009458", 3158))
    url = _stage(conn, 3217, _inputs("10009458", 3217))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        rows = dict(conn.execute("SELECT bidder_name_raw,bid_price FROM agency_bid"))
        assert len(rows) == 12
        assert rows["Perkins and Will"] == "$245,975"
        assert rows["Moriyama and Teshima Planners Ltd."] == "$324,500"
        assert list(map(tuple, conn.execute("SELECT supplier_name_raw, award_amount, award_date FROM agency_award"))) == [
            ("Perkins+Will", "$245,975", None)]
        conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (url,))


def test_revision_only_retires_the_matching_slot_with_a_numbered_award(conn):
    def row(doc, contracts):
        return {"url": _stage(conn, doc), "sha256": _doc(doc)[1], "result_json": json.dumps({"contracts": contracts})}

    contracts = _inputs("10009458", 5572)
    contracts[-1].update(title="Professional landscape architecture and design services.")
    contracts.append({"title": "Following item", "awards": [{"supplier_name": "Another firm"}]})
    revision = row(5572, contracts)
    Review(conn, [revision]).apply(revision, contracts)
    assert contracts[132]["awards"]
    review = Review(conn, [revision, row(3217, _inputs("10009458", 3217))])
    review.apply(revision, contracts)
    assert not contracts[132]["awards"]
    assert contracts[133]["awards"] == [{"supplier_name": "Another firm"}]


@pytest.mark.parametrize("state", ["pending", "gone", "different_amount", "dead"])
def test_retained_numbered_award_prevents_a_second_revision_key(conn, state):
    buyer = seed_buyers(conn)["trca"]
    report = _doc(3217)[0]
    if state == "dead":
        conn.execute("INSERT INTO background_pdf(url,kind,http_status) VALUES(?,'agency_board',404)", (report,))
    elif state != "gone":
        db.upsert_row(conn, BackgroundPdf(report, kind="agency_board", sha256="pending"), overwrite=False)
    amount = "$245,975" if state != "different_amount" else "$324,500"
    db.upsert_row(conn, AgencyAward(buyer, "10009458", "Perkins+Will", amount, report_url=report,
                                    source="trca_board"), overwrite=False)
    contracts = _inputs("10009458", 5572)
    contracts[-1]["title"] = "Professional landscape architecture and design services."
    row = {"url": _stage(conn, 5572), "sha256": _doc(5572)[1], "result_json": json.dumps({"contracts": contracts})}
    Review(conn, [row]).apply(row, contracts)
    assert bool(contracts[-1]["awards"]) == (state != "pending")


def test_rental_roster_uses_original_members_and_no_per_vendor_extension(conn):
    seed_buyers(conn)
    for doc in (5887, 7569):
        _stage(conn, doc, _inputs("10033257", doc))
    backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT 1 FROM agency_award").fetchone()
    original = _stage(conn, 6091)
    backfill_from_extraction(conn, "trca")
    rows = list(conn.execute("SELECT * FROM agency_award"))
    assert len(rows) == 8
    assert "Cooper Equipment Rentals" in {r["supplier_name_raw"] for r in rows}
    assert {(r["award_amount"], r["award_date"], r["report_url"]) for r in rows} == {(None, "2020-06-26", original)}
    conn.execute("UPDATE background_pdf SET sha256='replacement' WHERE url=?", (original,))
    backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT 1 FROM agency_award").fetchone()


def test_breakwater_revision_records_the_increase_without_repeating_the_tender(conn):
    seed_buyers(conn)
    staff = _stage(conn, 5366, _inputs("10021138", 5366))
    backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT * FROM agency_award").fetchone()
    vote = _stage(conn, 5460, _inputs("10021138", 5460))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert not conn.execute("SELECT * FROM agency_bid").fetchone()
        assert list(map(tuple, conn.execute("""
            SELECT award_amount,award_date,lot,report_url,staff_report_url FROM agency_award
        """))) == [("$3,185,866", "2020-01-24", "Contract price increase", vote, staff)]


@pytest.mark.parametrize("ref,initial,vote,renewal,extension,terms", [
    ("10035339", 6806, 7020, 13995, 18472, ("2021-02-26", "2023-02-17", 4)),
    ("10021054", 4745, 4888, 5884, 6091, ("2019-06-21", "2020-06-26", 5)),
    ("10039254", 14728, 14777, 16368, 16443, ("2023-06-23", "2024-04-19", 8)),
])
def test_shared_roster_extensions_preserve_both_votes_without_prices(
        conn, ref, initial, vote, renewal, extension, terms):
    seed_buyers(conn)
    _stage(conn, initial, _inputs(ref, initial))
    _stage(conn, renewal, _inputs(ref, renewal))
    original = _stage(conn, vote)
    backfill_from_extraction(conn, "trca")
    first, second, count = terms
    assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == count
    latest = _stage(conn, extension)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute("""
            SELECT award_date,report_url,count(*),count(DISTINCT supplier_name_raw),
                   count(award_amount),count(lot)
            FROM agency_award GROUP BY award_date,report_url ORDER BY award_date
        """))) == [(first, original, count, count, 0, 0), (second, latest, count, count, 0, count)]


def test_shared_aggregate_increase_never_creates_per_supplier_prices(conn):
    seed_buyers(conn)
    for doc in (14728, 14777, 16368, 16443, 18125, 18215):
        _stage(conn, doc, _inputs("10039254", doc))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute("""
            SELECT award_date,lot,count(*),count(award_amount)
            FROM agency_award GROUP BY award_date,lot ORDER BY award_date
        """))) == [("2023-06-23", None, 8, 0), ("2024-04-19", "Extension to July 1, 2025", 8, 0)]


def test_humber_bay_original_is_known_before_a_change_is_approved(conn):
    seed_buyers(conn)
    staff = _stage(conn, 18407, _inputs("10036957", 18407))
    backfill_from_extraction(conn, "trca")
    original = ("2022-03-25", "$2,073,169.27", staff)
    sql = "SELECT award_date,award_amount,report_url FROM agency_award ORDER BY award_date"
    assert list(map(tuple, conn.execute(sql))) == [original]
    approval = _stage(conn, 18503)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute(sql))) == [original, ("2025-02-21", "$1,268,147.70", approval)]
        assert list(map(tuple, conn.execute("SELECT bidder_name_raw,bid_price,status FROM agency_bid"))) == [
            ("Hobden Construction Company Ltd.", None, "not_stated")]


@pytest.mark.parametrize("ref,staff,proof,expected", [
    ("10033033", 8546, 14222, ("$1,350,665", None)),
    ("10038523", 14526, 14561, ("$3,022,925", "2023-05-26")),
])
def test_claireville_summary_has_no_vote_date_but_topcliff_minutes_do(conn, ref, staff, proof, expected):
    seed_buyers(conn)
    report = _stage(conn, staff, _inputs(ref, staff))
    backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT * FROM agency_award").fetchone()
    approval = _stage(conn, proof)
    backfill_from_extraction(conn, "trca")
    assert list(map(tuple, conn.execute("""
        SELECT award_amount,award_date,report_url,staff_report_url FROM agency_award
    """))) == [(*expected, approval, report)]


def test_lots_retain_equal_prices_and_keep_unallocated_disqualifications_at_call_level(conn):
    seed_buyers(conn)
    for ref, docs in (("10043380", (19474, 19544)), ("10043790", (19637, 19726))):
        for doc in docs:
            # The full November minutes contain other independently reviewed
            # motions. Their PDF can confirm A150/25 without a cached response.
            _stage(conn, doc, None if doc == 19726 else _inputs(ref, doc))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert dict(conn.execute("SELECT lot,count(*) FROM agency_bid GROUP BY lot")) == {
            "10043380-A": 5, "10043380-B": 5, "10043380-C": 5, "10043380-D": 4,
            "Item Category 1": 5, "Item Category 2": 5, "Item Category 3": 5, "Item Category 4": 5, None: 2,
        }
        assert tuple(conn.execute(
            "SELECT count(*),count(hst_basis),count(bid_price) FROM agency_bid WHERE status='disqualified'"
        ).fetchone()) == (2, 0, 0)
        assert [r[0] for r in conn.execute(
            "SELECT lot FROM agency_bid WHERE bid_price='$914,100' AND hst_basis='excluding' ORDER BY lot"
        )] == ["Item Category 1", "Item Category 2"]
        assert dict(conn.execute("SELECT lot,award_amount FROM agency_award")) == {
            "10043380-A": "$670,892", "10043380-B": "$390,884", "10043380-C": "$413,952",
            "10043380-D": "$191,856", None: "$2,553,594.00",
        }
        assert conn.execute("SELECT COUNT(*) FROM agency_solicitation").fetchone()[0] == 2


def test_humber_west_no_bid_and_non_compliance_are_specific_to_one_lot(conn):
    seed_buyers(conn)
    calls = _inputs("10044455", 20472)
    votes = [{}]
    for c, name, price in zip(calls, ("MRC Building Stone Co. Ltd.", "J.C. Rock Ltd."), ("$1,479,828", "$1,973,977")):
        c["awards"] = [{"supplier_name": name, "amount_raw": price}]
        votes.append({"reference": "Contract #" + c["reference"], "awards": c["awards"], "decision_date": "2026-05-22"})
    rental = next(r for r in trca_review._ROSTERS if r["reference"] == "10040929")
    votes.append({"reference": "RFP Contract No. 10040929", "awards": [
        {"supplier_name": name, "amount_raw": "$1,600,000.00"} for name in rental["names"]]})
    _stage(conn, 20472, calls)
    _stage(conn, 20458, votes)
    backfill_from_extraction(conn, "trca")
    assert list(map(tuple, conn.execute(
        """SELECT lot,status,bid_price_numeric,hst_basis FROM agency_bid
           WHERE bidder_name_raw LIKE 'Drain%' OR bidder_name_raw LIKE '%Windrem%'
           ORDER BY bidder_name_raw,lot"""
    ))) == [("10044455-A", "not_stated", 1798468, "excluding"), ("10044455-B", "non_compliant", None, None),
            ("10044455-A", "not_stated", 1896720, "excluding"), ("10044455-B", "no_bid", None, None)]
    assert tuple(conn.execute("SELECT COUNT(*),COUNT(bid_price) FROM agency_bid").fetchone()) == (16, 13)
    assert [r[0] for r in conn.execute("SELECT lot FROM agency_award ORDER BY lot")] == ["10044455-A", "10044455-B"]
    calls[0]["bids"][1]["amount_raw"] = "$9"
    _stage(conn, 20472, calls)
    with pytest.raises(RuntimeError, match="lots changed"):
        backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT COUNT(*) FROM agency_bid").fetchone()[0] == 16


def test_unreviewed_cache_cannot_assign_a_lot(conn):
    seed_buyers(conn)
    url = "https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=99999"
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256="new"), overwrite=False)
    row = {"supplier_name": "Firm", "lot": "Fake"}
    db.mark_extracted(conn, "new", EXTRACTOR_VERSION, json.dumps({"contracts": [
        {"reference": "10000000", "bids": [row], "awards": [row]}]}))
    backfill_from_extraction(conn, "trca")
    for table in ("agency_award", "agency_bid"):
        assert conn.execute(f"SELECT lot FROM {table}").fetchone()[0] is None


@pytest.mark.parametrize("ref,docs,firm,status,winner", [
    ("10035223", (6652, 6721, 6980), "Bot Construction Limited", "withdrawn", "Dufferin Aggregates"),
    ("10038222", (12540, 12872, 12936), "J.C. Rock Ltd.", "non_compliant", "Gott Natural Stone '99 Inc."),
    ("10020367", (5178, 5240, 5301), "Midome Construction Services Ltd.", "compliant",
     "Midome Construction Services Limited"),
])
def test_bidder_findings_are_independent_of_provisional_winner(conn, ref, docs, firm, status, winner):
    seed_buyers(conn)
    for doc in reversed(docs):
        _stage(conn, doc, _inputs(ref, doc))
    backfill_from_extraction(conn, "trca")
    row = conn.execute("SELECT * FROM agency_bid WHERE bidder_name_raw=?", (firm,)).fetchone()
    assert row["status"] == status
    assert (row["bid_price"] is None) == (ref == "10020367")
    assert [r[0] for r in conn.execute("SELECT supplier_name_raw FROM agency_award")] == [winner]


@pytest.mark.parametrize("change", ["price", "award", "slot", "date", "hash"])
def test_changed_evidence_aborts_before_any_writes(conn, change):
    seed_buyers(conn)
    contracts = _inputs("10042061", 18126)
    _stage(conn, 18126, contracts)
    _stage(conn, 18215)
    backfill_from_extraction(conn, "trca")
    before = list(conn.execute("SELECT * FROM agency_bid"))
    if change == "slot":
        contracts.insert(0, {})
    elif change == "date":
        contracts[0]["decision_date"] = "2025-01-01"
    elif change == "hash":
        conn.execute("UPDATE background_pdf SET sha256='changed' WHERE url=?", (_doc(18126)[0],))
        db.mark_extracted(conn, "changed", EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    else:
        contracts[0]["bids" if change == "price" else "awards"][0]["amount_raw"] = "$10"
    if change != "hash":
        _stage(conn, 18126, contracts)
    with pytest.raises(RuntimeError, match="Reviewed TRCA"):
        backfill_from_extraction(conn, "trca")
    assert list(conn.execute("SELECT * FROM agency_bid")) == before


@pytest.mark.parametrize("staff", [6646, 6721])
def test_heritage_roster_has_fifteen_proposals_and_two_six_firm_terms(conn, staff):
    seed_buyers(conn)
    ref = "10033027"
    _stage(conn, 6980, _inputs(ref, 6980))
    backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT 1 FROM agency_bid").fetchone()
    assert conn.execute("SELECT COUNT(*) FROM agency_award").fetchone()[0] == 6

    proposals = _stage(conn, staff, _inputs(ref, staff))
    _stage(conn, 17924, _inputs(ref, 17924))
    _stage(conn, 17968, _inputs(ref, 17968))
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT COUNT(*) FROM agency_award").fetchone()[0] == 6
    _stage(conn, 18035, _inputs(ref, 18035))
    originals = list(conn.execute("SELECT * FROM extraction_cache"))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        rows = list(conn.execute("SELECT * FROM agency_bid"))
        assert len(rows) == 15
        assert all(r["report_url"] == proposals and r["bid_price"] is None
                   and r["result_stage"] == "RFP evaluation" for r in rows)
        names = {r["bidder_name_raw"]: r["status"] for r in rows}
        assert "RAINFORCES LTD." in names and "RAINF\u041eRCES LTD." not in names
        assert names["Brook Restoration Ltd."] == "not_stated"
        assert names["Adem’s Restoration"] == "compliant"
        assert sum(status == "compliant" for status in names.values()) == 5
        assert list(map(tuple, conn.execute("""
            SELECT award_date, lot, COUNT(*), COUNT(award_amount), report_url, staff_report_url
            FROM agency_award GROUP BY 1,2,5,6 ORDER BY 1
        """))) == [
            ("2021-01-29", None, 6, 0, _doc(6980)[0], proposals),
            ("2024-10-25", "Two-year extension to March 2026", 6, 0, _doc(18035)[0], _doc(17924)[0]),
        ]
        assert list(conn.execute("SELECT * FROM extraction_cache")) == originals


def test_legal_services_preserve_the_submission_and_motion_spellings(conn):
    seed_buyers(conn)
    ref = "10034754"
    _stage(conn, 6884, _inputs(ref, 6884))
    staff = _stage(conn, 6808, _inputs(ref, 6808))
    backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT 1 FROM agency_award").fetchone()
    minutes = _stage(conn, 7020, _inputs(ref, 7020))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        bids = {b["bidder_name_raw"]: b["status"] for b in conn.execute("SELECT * FROM agency_bid")}
        assert len(bids) == 10 and bids["Gardiner Roberts LLP"] == "compliant"
        assert sum(s == "compliant" for s in bids.values()) == 6
        assert bids["Kramer LLP"] == "not_stated"
        decisions = list(conn.execute("SELECT * FROM agency_award"))
        assert len(decisions) == 6 and "Gardener Roberts LLP" in {a["supplier_name_raw"] for a in decisions}
        assert all(a["award_date"] == "2021-02-26" and a["award_amount"] is None and
                   a["report_url"] == minutes and a["staff_report_url"] == staff for a in decisions)


def test_a_new_heritage_bidder_must_be_reviewed_before_replacing_a_recap(conn):
    seed_buyers(conn)
    payload = _inputs("10033027", 6980)
    payload[0]["bids"].append({"supplier_name": "Another firm"})
    _stage(conn, 6980, payload)
    with pytest.raises(RuntimeError, match="bid table"):
        backfill_from_extraction(conn, "trca")


@pytest.mark.parametrize("ref,staff,motion,previous,date,names", [
    ("10040197", 18410, 18503, {"Initial one-year term": "2024-01-01", "One-year extension": None},
     "2025-02-21", 2),
    ("10036778", 15580, 15575, {"Initial two-year term": "2022-01-01"}, "2023-11-17", 3),
    ("10042138", 20933, 21022, {"Original term, January 2025 to December 2026": None}, "2026-10-02", 3),
])
def test_prior_roster_terms_stand_independently_of_proposed_increases(conn, ref, staff, motion, previous, date, names):
    seed_buyers(conn)
    url = _stage(conn, staff, _inputs(ref, staff))
    backfill_from_extraction(conn, "trca")
    rows = list(conn.execute("SELECT * FROM agency_award"))
    assert len(rows) == len(previous) * names
    assert {r["lot"]: r["award_date"] for r in rows} == previous
    assert all(r["report_url"] == url and r["staff_report_url"] is None for r in rows)
    original = {r["id"] for r in rows}
    # The office contract has an independent review of the preceding
    # position in 15575. Exercise that vote before its cache is available.
    vote = _stage(conn, motion, None if motion == 15575 else _inputs(ref, motion))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        rows = list(conn.execute("SELECT * FROM agency_award"))
        assert all(r["award_amount"] is None and r["award_amount_numeric"] is None for r in rows)
        assert {r["id"] for r in rows if r["report_url"] == url} == original
        later = [r for r in rows if r["report_url"] == vote]
        assert len(later) == names and all(r["staff_report_url"] == url and r["award_date"] == date for r in later)
        if ref == "10042138":
            bids = list(conn.execute("SELECT * FROM agency_bid"))
            assert len(bids) == names
            assert all(b["report_url"] == url and b["bid_price"] is None
                       and b["result_stage"].startswith("RFQ submissions") for b in bids)


def test_delegated_topsoil_extension_has_no_individual_amount_or_inferred_vote_day(conn):
    seed_buyers(conn)
    _stage(conn, 20917, _inputs("10042825", 20917))
    backfill_from_extraction(conn, "trca")
    assert tuple(conn.execute("""
        SELECT COUNT(*), COUNT(award_date), COUNT(award_amount), COUNT(lot)
        FROM agency_award WHERE native_ref='10042825'
    """).fetchone()) == (3, 0, 0, 3)


def test_appraisal_arrangement_keeps_two_evaluations_and_one_unpriced_appointment_per_firm(conn):
    seed_buyers(conn)
    for n in (7894, 7962, 8034):
        _stage(conn, n, _inputs("10036307", n))
    backfill_from_extraction(conn, "trca")
    rows = list(conn.execute("SELECT * FROM agency_award"))
    assert len(rows) == 2 and all(r["award_date"] == "2021-11-19" and r["award_amount"] is None for r in rows)
    bids = list(conn.execute("SELECT * FROM agency_bid"))
    assert len(bids) == 2 and all(r["bid_price"] is None and r["report_url"] == _doc(7894)[0] for r in bids)


def _roster_minutes(number, *refs):
    contracts = []
    for decision in _evidence()["decision"]:
        if decision["ref"] not in refs:
            continue
        for doc, pos, raw, title, day, awards, *bids in decision["minutes_items"]:
            if number != doc:
                continue
            while len(contracts) < pos:
                contracts.append({})
            contracts[pos - 1] = dict(reference=raw or None, title=title, decision_date=day, awards=[
                dict(supplier_name=name, amount_raw=amount or None) for name, amount in awards
            ])
            if bids:
                contracts[pos - 1]["bids"] = [
                    dict(supplier_name=name, amount_raw=value or None, status=status) for name, value, status in bids[0]
                ]
    assert contracts
    return contracts


@pytest.mark.parametrize("ref,report,minutes,day,number", [
    ("10037306", 8631, 9224, "2022-04-22", 2),
    ("10038886", 14410, 14491, "2023-04-28", 8),
    ("10040225", 15744, 15799, "2024-01-26", 6),
    ("10042420", 18417, 18503, "2025-02-21", 4),
    ("10041763", 18299, 18503, "2025-02-21", 4),
    ("10043827", 20062, 20117, "2026-03-20", 4),
])
def test_unnumbered_board_roster_remains_unpriced_before_and_after_the_staff_report(
    conn, ref, report, minutes, day, number
):
    seed_buyers(conn)
    vote = _stage(conn, minutes, _roster_minutes(minutes, ref))
    backfill_from_extraction(conn, "trca")
    decisions = list(conn.execute("SELECT * FROM agency_award"))
    assert len(decisions) == number
    assert all(a["native_ref"].startswith(vote + "#") and a["award_amount"] is None for a in decisions)
    staff = _stage(conn, report, _inputs(ref, report))
    cached = list(conn.execute("SELECT * FROM extraction_cache"))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert [r[0] for r in conn.execute("SELECT native_ref FROM agency_solicitation")] == [ref]
        rows = list(conn.execute("SELECT * FROM agency_award"))
        assert len(rows) == number
        assert all(a["award_date"] == day and a["award_amount"] is None and a["native_ref"] == ref
                   and a["report_url"] == vote and a["staff_report_url"] == staff for a in rows)
        assert list(conn.execute("SELECT * FROM extraction_cache")) == cached
    # Previously paired approvals remain protected when the staff cache is unavailable.
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (staff,))
    backfill_from_extraction(conn, "trca")
    assert list(conn.execute("SELECT * FROM agency_award")) == rows


def test_native_seed_and_cleaning_recommendations_require_board_votes(conn):
    buyer = seed_buyers(conn)["trca"]
    refs = "10042522", "10041763"
    _stage(conn, 18384, _roster_minutes(18384, *refs))
    data = _inputs("10042522", 18298)
    data[0].update(posted_date="2023-07-26", closed_date="2023-10-25")
    _stage(conn, 18298, data)
    _stage(conn, 18299, _inputs("10041763", 18299))
    conn.execute("""INSERT INTO agency_solicitation(buyer_id,native_ref,title,status,posted_date,closing_date,source)
                    VALUES (?, '10042522', 'Cleaning', 'awarded', '2023-07-26','2023-10-25','trca_board')""", (buyer,))
    backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT 1 FROM agency_award").fetchone()
    vote = _stage(conn, 18503, _roster_minutes(18503, *refs))
    backfill_from_extraction(conn, "trca")
    assert list(map(tuple, conn.execute("""SELECT native_ref, count(*), count(award_amount)
        FROM agency_award WHERE report_url=? AND award_date='2025-02-21'
        GROUP BY native_ref ORDER BY native_ref""", (vote,)))) == [("10041763", 4, 0), ("10042522", 3, 0)]
    assert tuple(conn.execute("SELECT posted_date,closing_date,status FROM agency_solicitation "
                              "WHERE native_ref='10042522'").fetchone()) == (None, None, "awarded")
    assert {r[0] for r in conn.execute("SELECT native_ref FROM agency_bid")} == {"10041763"}


def test_vehicle_roster_has_eleven_positive_evaluations_and_four_appointments(conn):
    seed_buyers(conn)
    _stage(conn, 20062, _inputs("10043827", 20062))
    _stage(conn, 20117, _roster_minutes(20117, "10043827"))
    backfill_from_extraction(conn, "trca")
    assert list(map(tuple, conn.execute("""SELECT substr(lot,1,1),COUNT(*),COUNT(bid_price)
                                           FROM agency_bid GROUP BY 1 ORDER BY 1"""))) == [
        ("A", 4, 0), ("B", 4, 0), ("C", 3, 0)]
    assert not conn.execute("SELECT 1 FROM agency_bid WHERE bidder_name_raw LIKE 'Curbo%' AND lot LIKE 'C %'").fetchone()
    assert tuple(conn.execute("SELECT COUNT(*),COUNT(award_amount),COUNT(lot) FROM agency_award").fetchone()) == (4, 0, 0)


@pytest.mark.parametrize("change", ["heading", "position", "supplier", "amount", "bids", "reference"])
def test_changed_minutes_cannot_be_retired_by_a_numbered_staff_report(conn, change):
    seed_buyers(conn)
    _stage(conn, 18299, _inputs("10041763", 18299))
    items = _roster_minutes(18503, "10041763")
    slot = items[6]
    if change == "heading":
        slot["title"] = "Another contract"
    elif change == "position":
        items.insert(0, {})
    elif change == "supplier":
        slot["awards"][0]["supplier_name"] = "Another supplier"
    elif change == "amount":
        slot["awards"][0]["amount_raw"] = "$10"
    elif change == "bids":
        slot["bids"] = [dict(supplier_name="Another firm")]
    else:
        slot["reference"] = "10000001"
    _stage(conn, 18503, items)
    with pytest.raises(RuntimeError, match="TRCA"):
        backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT 1 FROM agency_award").fetchone()


def _facilities(doc):
    contracts = []
    for i in range(1, 8):
        ref = str(10006470 + i)
        entry = _inputs(ref, doc)[i - 1]
        entry["title"] = next(c["scope"] for c in _evidence()["decision"] if c["ref"] == ref)
        contracts.append(entry)
    return contracts


@pytest.mark.parametrize("with_staff", [False, True])
def test_seven_facilities_agreements_distinguish_original_and_continuing_firms(conn, with_staff):
    seed_buyers(conn)
    staff = _stage(conn, 3335, _facilities(3335)) if with_staff else None
    if staff:
        backfill_from_extraction(conn, "trca")
        assert not conn.execute("SELECT 1 FROM agency_award").fetchone()
    minutes = _stage(conn, 4383, _facilities(4383))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        rows = list(conn.execute("SELECT * FROM agency_award ORDER BY native_ref"))
        assert len(rows) == 40
        assert all(r["report_url"] == minutes and r["staff_report_url"] == staff for r in rows)
        assert all(r["award_amount"] is None for r in rows)
        original = {(r["native_ref"], r["supplier_name_raw"]) for r in rows
                    if r["lot"] == "2018 original term" and r["award_date"] is None}
        extended = {(r["native_ref"], r["supplier_name_raw"]) for r in rows
                    if r["lot"] == "2019 extension" and r["award_date"] == "2019-02-22"}
        assert len(original) == 21 and len(extended) == 19
        assert original - extended == {("10006473", "ATCO Structures & Logistics"), ("10006474", "Cos Shore")}
        assert ("10006474", "Superior Disposal") in extended
        assert {n for ref, n in extended if ref == "10006477"} == {
            "Miller Waste Systems Inc.", "Draglam Waste", "Kirby Waste Transfer Solutions",
            "Public Disposal and Recycling Inc.", "Superior Disposal"}
        assert len({n for ref, n in extended if ref == "10006476"}) == 4
        assert not conn.execute("SELECT 1 FROM agency_bid").fetchone()


@pytest.mark.parametrize("change", ["title", "moved_vendor", "bid", "dates"])
def test_a_changed_facilities_row_cannot_change_a_neighbouring_contract(conn, change):
    seed_buyers(conn)
    staff = _facilities(3335)
    if change == "title":
        staff[0]["title"] = "New name"
    if change == "moved_vendor":
        staff[6]["awards"].append(staff[5]["awards"].pop())
    if change == "bid":
        staff[4]["bids"] = [dict(supplier_name="Different submission")]
    if change == "dates":
        staff[0]["posted_date"] = "2018-01-01"
    _stage(conn, 3335, staff)
    _stage(conn, 4383, _facilities(4383))
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="TRCA"):
        backfill_from_extraction(conn, "trca")
    assert conn.total_changes == before


@pytest.mark.parametrize("first,other", [(5995, 6095), (6095, 5995)])
def test_electrical_and_mechanical_proposals_have_separate_outcomes(conn, first, other):
    seed_buyers(conn)
    first_url = _stage(conn, first, _inputs("10032967", first))
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT count(*) FROM agency_bid WHERE report_url=?", (first_url,)).fetchone()[0] == 17
    assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == (8 if first == 6095 else 0)
    _stage(conn, other, _inputs("10032967", other))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert tuple(conn.execute(
            "SELECT count(distinct bidder_name_raw),count(bid_price),count(*),sum(status='disqualified'),"
            "sum(status='compliant'),sum(status='not_stated') FROM agency_bid"
        ).fetchone()) == (15, 0, 17, 2, 8, 7)
        assert {tuple(r) for r in conn.execute(
            "SELECT bidder_name_raw,lot,status FROM agency_bid WHERE bidder_name_raw LIKE 'Ainsworth%' "
            "OR status='disqualified'"
        )} == {
            ("Ainsworth Inc.", "Electrical", "compliant"),
            ("Ainsworth Inc.", "Mechanical", "disqualified"),
            ("Everbrite Industries", "Electrical", "disqualified"),
        }
        assert {r[0] for r in conn.execute("SELECT report_url FROM agency_bid")} == {_doc(5995)[0]}
        awards = list(conn.execute("SELECT * FROM agency_award"))
        assert len(awards) == 8
        assert all(a["award_amount"] is None and a["award_date"] == "2020-09-11" for a in awards)
        assert {a["lot"] for a in awards if a["supplier_name_raw"] == "Black Creek Mechanical Ltd."} == {
            "Electrical", "Mechanical"}
        assert sum(a["lot"] == "Mechanical" for a in awards) == 4
        assert all(a["report_url"] == _doc(6095)[0] and a["staff_report_url"] == _doc(5995)[0] for a in awards)


def _central_roster(doc):
    item = next(x for x in _evidence()["access"] if x["ref"] == "10035805")
    _, pos, _, ref, title, date, amount = next(r for r in item["reports"] if r[0] == doc)
    return [{}] * (pos - 1) + [dict(reference=ref, title=title, decision_date=date or None, awards=[
        dict(supplier_name=name, amount_raw=amount or None) for name in item["firms"]
    ])]


@pytest.mark.parametrize("doc", [8057, 8070, 14523])
def test_ontario_central_region_agencies_are_not_individual_trca_selections(conn, doc):
    from toronto_bids.models import AgencySolicitation

    buyer = seed_buyers(conn)["trca"]
    entries = _central_roster(doc)
    url = _stage(conn, doc, entries)
    entry = entries[-1]
    db.upsert_row(conn, AgencySolicitation(buyer, "10035805", entry["title"], source="trca_board"), overwrite=False)
    for a in entry["awards"]:
        db.upsert_row(conn, AgencyAward(buyer, "10035805", a["supplier_name"], a["amount_raw"],
                      award_date=entry["decision_date"], report_url=url, source="trca_board"), overwrite=False)
    assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == 12
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert not conn.execute("SELECT 1 FROM agency_award").fetchone()
        assert not conn.execute("SELECT 1 FROM agency_solicitation").fetchone()
        assert not conn.execute("SELECT 1 FROM agency_bid").fetchone()


@pytest.mark.parametrize("change", ["scope", "supplier", "price", "lot", "submission", "date", "digest", "moved"])
def test_a_changed_staffing_roster_requires_fresh_review(conn, change):
    seed_buyers(conn)
    entries = _central_roster(8070)
    c = entries[-1]
    if change == "scope":
        c["title"] = "A different project"
    if change == "supplier":
        c["awards"].pop()
    if change == "price":
        c["awards"][0]["amount_raw"] = "$1"
    if change == "lot":
        c["awards"][0]["lot"] = "Purchase"
    if change == "submission":
        c["bids"] = [dict(supplier_name="A real bidder")]
    if change == "date":
        c["decision_date"] = "2022-01-28"
    if change == "moved":
        entries.insert(0, {})
    url = _stage(conn, 8070, entries)
    if change == "digest":
        conn.execute("UPDATE background_pdf SET sha256='changed' WHERE url=?", (url,))
        db.mark_extracted(conn, "changed", EXTRACTOR_VERSION, json.dumps({"contracts": entries}))
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="TRCA"):
        backfill_from_extraction(conn, "trca")
    assert conn.total_changes == before


def _equipment_record(doc):
    records = _inputs("10037819", doc)
    records[-1]["title"] = (
        "Rental of construction equipment" if doc == 14390
        else "Vendor of Record Arrangement for Rental of Construction Equipment – Contract Extension"
    )
    return records


def _delegated_rentals():
    return [{}] * 6 + [dict(title="Vendors of Record for Rental of Construction Equipment",
                            decision_date="2022-08-09", awards=[
        dict(supplier_name=name, amount_raw="$1,665,000") for name in (
            "Atlas Dewatering Corporation", "Battlefield Equipment Rentals", "Cooper Equipment Rentals",
            "Matthews Equipment Limited O/A Herc Rentals", "Sunbelt Rentals of Canada, Inc.",
            "United Rentals of Canada Inc.",
        )
    ])]


@pytest.mark.parametrize("first", [12379, 14390, 14491])
def test_equipment_extension_does_not_assign_the_original_ceiling_or_the_disputed_date(conn, first):
    seed_buyers(conn)
    url = _stage(conn, first, _delegated_rentals() if first == 12379 else _equipment_record(first))
    backfill_from_extraction(conn, "trca")
    if first == 12379:
        assert tuple(conn.execute(
            "SELECT count(*),count(award_amount),count(award_date) FROM agency_award WHERE native_ref=?",
            (url + "#7",),
        ).fetchone()) == (6, 0, 0)
    elif first == 14390:
        assert not conn.execute("SELECT 1 FROM agency_award WHERE award_date='2023-04-28'").fetchone()
    for n in (12379, 14390, 14491):
        if n != first:
            _stage(conn, n, _delegated_rentals() if n == 12379 else _equipment_record(n))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert [r[0] for r in conn.execute("SELECT native_ref FROM agency_solicitation")] == ["10037819"]
        assert list(map(tuple, conn.execute(
            "SELECT lot, award_date, count(*), count(award_amount), count(distinct supplier_name_raw) "
            "FROM agency_award GROUP BY lot,award_date ORDER BY 1"
        ))) == [("2022 original term", None, 6, 0, 6), ("Extension through August 1, 2024", "2023-04-28", 6, 0, 6)]


def test_equipment_schedule_cannot_borrow_another_approval_day(conn):
    seed_buyers(conn)
    records = _delegated_rentals()
    records[6]["decision_date"] = "2022-08-01"
    _stage(conn, 12379, records)
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="schedule"):
        backfill_from_extraction(conn, "trca")
    assert conn.total_changes == before


def _two_orders(doc):
    records = _inputs("10032912", doc)
    if doc == 19726:
        # The same minutes begin with a separately reviewed fence rental.
        records[0] = dict(title="Rental of construction fence", awards=[
            dict(supplier_name=name, amount_raw="$875,700")
            for name in ["Sunbelt Rentals of Canada", "Super Save Group of Companies"]
        ])
    field = "scope" if doc == 19636 else "motion_scope"
    for case in _evidence()["decision"]:
        if case["ref"] == "10032912":
            pos, = (r[1] for r in case["reports"] if r[0] == doc)
            records[pos - 1]["title"] = case[field]
    return records


@pytest.mark.parametrize("legacy", [None, "Unit4 Business World", "Rogers Communications", "Reassigned"])
def test_one_printed_order_does_not_relabel_the_other_supplier(conn, legacy):
    from toronto_bids.models import AgencySolicitation

    buyer = seed_buyers(conn)["trca"]
    if legacy:
        db.upsert_row(conn, AgencySolicitation(buyer, "10032912", title=legacy, source="trca_board"), overwrite=False)
    staff = _stage(conn, 19636, _two_orders(19636))
    backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT 1 FROM agency_award").fetchone()
    minutes = _stage(conn, 19726, _two_orders(19726))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute(
            "SELECT native_ref,supplier_name_raw,award_amount,lot,award_date,report_url,staff_report_url "
            "FROM agency_award WHERE native_ref='10032912' ORDER BY 2"
        ))) == [
            ("10032912", "Rogers Communications", "$850,000", "Rogers wireless services increase",
             "2025-11-28", minutes, staff),
            ("10032912", "Unit4 Business World", "$530,000", "Unit4 licence and consulting increase",
             "2025-11-28", minutes, staff),
        ]
        expected = "Reassigned" if legacy == "Reassigned" else (
            "Unit4 Business World and Rogers Communications purchase order increases")
        assert [s[0] for s in conn.execute("SELECT title FROM agency_solicitation WHERE native_ref='10032912'")] == [expected]


def test_swapped_roles_with_the_same_order_number_stop_the_review(conn):
    seed_buyers(conn)
    staff = _two_orders(19636)
    staff[0]["title"], staff[1]["title"] = staff[1]["title"], staff[0]["title"]
    _stage(conn, 19636, staff)
    _stage(conn, 19726, _two_orders(19726))
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="TRCA"):
        backfill_from_extraction(conn, "trca")
    assert conn.total_changes == before


def _shared_schedule(conn, doc, slot):
    from toronto_bids.sources import trca_office

    url, sha, kind = trca_annual.cost_register()["documents"][str(doc)]
    item = trca_annual.shared_rows()[url][slot]
    group = dict(reference=item.raw or None, title=item.title, decision_date=item.date,
                 awards=[dict(supplier_name=name, amount_raw=amount or None) for name, amount in item.claims])
    contracts = [{}] * (slot - 1) + [group]
    for pos, name, amount in trca_office._REVISIONS.get(doc, ()):
        contracts[pos - 1] = dict(awards=[dict(supplier_name=name, amount_raw=amount)])
    db.upsert_row(conn, BackgroundPdf(url, kind=kind, sha256=sha), overwrite=True)
    db.mark_extracted(conn, sha, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    return url


@pytest.mark.parametrize("report,minutes", [(12342, 12311), (12312, 12312)])
def test_custodial_quotes_and_extension_have_distinct_periods(conn, report, minutes):
    seed_buyers(conn)
    earlier = _shared_schedule(conn, 7129, 46)
    _shared_schedule(conn, 14223, 107)
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT count(*) FROM agency_award WHERE supplier_name_raw='Bunzl Canada Inc.'").fetchone()[0] == 2
    staff = _stage(conn, report, _inputs("10033374", report))
    if minutes != report:
        backfill_from_extraction(conn, "trca")
        assert conn.execute("SELECT count(*) FROM agency_bid WHERE native_ref='10033374'").fetchone()[0] == 5
        assert not conn.execute("SELECT 1 FROM agency_award WHERE native_ref='10033374'").fetchone()
        _stage(conn, minutes)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert tuple(conn.execute("""
            SELECT count(*),count(bid_price),count(DISTINCT bidder_name_raw),min(result_stage)
            FROM agency_bid WHERE native_ref='10033374'
        """).fetchone()) == (5, 0, 5, "Second-stage custodial quotations, 2020")
        assert list(map(tuple, conn.execute("""
            SELECT lot, award_date, report_url, count(*), count(award_amount)
            FROM agency_award WHERE native_ref='10033374' GROUP BY 1,2,3 ORDER BY 1
        """))) == [
            ("Extension through June 14, 2024", "2022-09-09", _doc(minutes)[0], 5, 0),
            ("Original term through June 14, 2022", None, earlier, 5, 0),
        ]
        assert not conn.execute("""
            SELECT 1 FROM agency_solicitation WHERE native_ref LIKE '%DocumentId=7129#46'
            OR native_ref LIKE '%DocumentId=14223#107'
        """).fetchone()
        assert staff in {r[0] for r in conn.execute(
            "SELECT report_url FROM agency_bid WHERE native_ref='10033374'"
        )}


def test_custodial_extension_does_not_invent_the_missing_2020_roster(conn):
    seed_buyers(conn)
    _stage(conn, 12342, _inputs("10033374", 12342))
    _stage(conn, 12311)
    backfill_from_extraction(conn, "trca")
    assert tuple(conn.execute("""
        SELECT count(*),count(award_amount),min(lot) FROM agency_award WHERE native_ref='10033374'
    """).fetchone()) == (5, 0, "Extension through June 14, 2024")


@pytest.mark.parametrize("source", [8056, 8070])
def test_provincial_leadership_appendix_needs_trca_appointments(conn, source):
    seed_buyers(conn)
    register = next(x for x in _evidence()["access"] if x["ref"] == "10036736"
                    and any(row[0] == source for row in x["reports"]))
    _, slot, _, raw, title, day, _ = register["reports"][0]
    awards = [dict(supplier_name=name, amount_raw=None) for name in register["firms"]]
    _stage(conn, source, [{}] * (slot - 1) + [
        dict(reference=raw, title=title, decision_date=day, awards=awards)
    ])
    backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT 1 FROM agency_award").fetchone()
    assert not conn.execute("SELECT 1 FROM agency_solicitation").fetchone()

    revision = _shared_schedule(conn, 14223, 122)
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT count(*) FROM agency_award WHERE report_url=? AND native_ref='10036736'",
                        (revision,)).fetchone()[0] == 9
    original = _shared_schedule(conn, 12376, 7)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute("""
            SELECT native_ref, report_url, count(*), count(award_date), count(award_amount)
            FROM agency_award WHERE native_ref='10036736' OR report_url IN (?,?)
            GROUP BY 1,2
        """, (original, revision)))) == [("10036736", original, 9, 0, 0)]
        assert not conn.execute("""
            SELECT 1 FROM agency_award WHERE supplier_name_raw IN ('CareerJoy', 'Alpha Insights', 'Expsyt Inc.')
        """).fetchone()
        assert not conn.execute("SELECT 1 FROM agency_bid").fetchone()


def test_leadership_schedules_without_evidence_of_the_number_keep_the_first_report(conn):
    seed_buyers(conn)
    revision = _shared_schedule(conn, 14223, 122)
    backfill_from_extraction(conn, "trca")
    original = _shared_schedule(conn, 12376, 7)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute("""
            SELECT native_ref,count(*) FROM agency_award WHERE report_url IN (?,?) GROUP BY 1
        """, (original, revision)))) == [(original + "#7", 9)]
        assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref=?", (revision + "#122",)).fetchone()

    # The Board motion independently identifies the agreement. The motion
    # approves more spending without naming another set of suppliers.
    _stage(conn, 8124)
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT count(*) FROM agency_award WHERE native_ref='10036736'").fetchone()[0] == 9
    assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref=?", (original + "#7",)).fetchone()


@pytest.mark.parametrize("first,second", [((12376, 7), (14223, 122)), ((14223, 122), (12376, 7))])
def test_leadership_number_is_conditional_and_pending_appointments_do_not_repeat(conn, first, second):
    seed_buyers(conn)
    minutes = _stage(conn, 8124)
    held = _shared_schedule(conn, *first)
    backfill_from_extraction(conn, "trca")
    _shared_schedule(conn, *second)
    conn.execute("UPDATE background_pdf SET sha256='replacement' WHERE url=?", (held,))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute("""
            SELECT report_url,count(*) FROM agency_award WHERE native_ref='10036736' GROUP BY 1
        """))) == [(held, 9)]
    digest = trca_annual.cost_register()["documents"][str(first[0])][1]
    conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (digest, held))
    conn.execute("UPDATE background_pdf SET sha256='changed' WHERE url=?", (minutes,))
    backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref='10036736'").fetchone()
    assert conn.execute("""
        SELECT count(*) FROM agency_award WHERE native_ref LIKE '%DocumentId=12376#7'
    """).fetchone()[0] == 9


@pytest.mark.parametrize("reports", [(6656,), (6721,), (6656, 6721)])
def test_snow_removal_original_option_and_further_extension(conn, reports):
    seed_buyers(conn)
    for doc in reports:
        _stage(conn, doc, _inputs("10022070", doc))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        expected = {
            ("2019–20 original term", None, _doc(reports[0])[0], 2, 0),
            ("Option through January 15, 2021", None, _doc(reports[0])[0], 2, 0),
        }
        if 6721 in reports:
            expected.add(("Extension through March 31, 2021", "2021-01-15", _doc(6721)[0], 2, 0))
        assert set(map(tuple, conn.execute("""
            SELECT lot, award_date, report_url, count(*), count(award_amount)
            FROM agency_award WHERE native_ref='10022070' GROUP BY 1,2,3
        """))) == expected
        assert {r[0] for r in conn.execute(
            "SELECT supplier_name_raw FROM agency_award WHERE native_ref='10022070'"
        )} == {"AAA Landscaping Company Limited", "Ivy Property Services Inc."}
        assert not conn.execute("SELECT 1 FROM agency_bid").fetchone()


@pytest.mark.parametrize("source,slot", [(5571, 23), (5714, 12), (7130, 166), (7233, 99), (12377, 100)])
def test_snow_removal_schedules_retire_against_the_same_two_operators(conn, source, slot):
    seed_buyers(conn)
    url = _shared_schedule(conn, source, slot)
    backfill_from_extraction(conn, "trca")
    assert conn.execute("""
        SELECT count(*) FROM agency_award WHERE report_url=? AND supplier_name_raw IN (?,?) AND award_amount IS NULL
    """, (url, "AAA Landscaping", "Ivy Property Services")).fetchone()[0] == 2
    _stage(conn, 6721, _inputs("10022070", 6721))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert not conn.execute("""SELECT 1 FROM agency_award WHERE report_url=?
            AND supplier_name_raw IN ('AAA Landscaping','Ivy Property Services')""", (url,)).fetchone()
        assert conn.execute("SELECT count(*) FROM agency_award WHERE native_ref='10022070'").fetchone()[0] == 6
        assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref=?", (url + f"#{slot}",)).fetchone()


@pytest.mark.parametrize("original,extension", [(True, False), (False, True), (True, True)])
def test_erosion_materials_extension_needs_its_own_approval(conn, original, extension):
    seed_buyers(conn)
    _stage(conn, 5588, _inputs("10020448", 5588))
    if original:
        _stage(conn, 4622, _inputs("10020448", 4622))
    if extension:
        _stage(conn, 5714, _inputs("10020448", 5714))
    expected = set()
    if original:
        expected.add(("2019-04-26", _doc(4622)[0], 3, 0))
    if extension:
        expected.add(("2020-04-24", _doc(5714)[0], 3, 0))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert set(map(tuple, conn.execute("""
            SELECT award_date,report_url,count(*),count(award_amount)
            FROM agency_award WHERE native_ref='10020448' GROUP BY 1,2
        """))) == expected


@pytest.mark.parametrize("ref,staff,slot,motion,day,cost", [
    ("10038972", 14347, 1, 14284, "2023-03-24", "$800,130"),
    ("10038154", 14392, 1, 14491, "2023-04-28", "$564,881"),
    ("10038155", 14392, 2, 14491, "2023-04-28", "$641,830"),
    ("10038156", 14392, 3, 14491, "2023-04-28", "$1,221,958"),
    ("10039040", 14391, 1, 14491, "2023-04-28", "$ 315,471"),
    ("10039057", 14524, 1, 14561, "2023-05-26", "$147,465"),
    ("10039061", 14524, 2, 14561, "2023-05-26", "$671,449"),
    ("10038520", 14521, 1, 14561, "2023-05-26", "$1,698,480"),
    ("10038477", 14587, 1, 14777, "2023-06-23", "$870,954"),
    ("10039159", 14582, 1, 14777, "2023-06-23", "$853,852"),
])
def test_2023_single_supplier_costs_require_the_board_vote(conn, ref, staff, slot, motion, day, cost):
    seed_buyers(conn)
    claims = _inputs(ref, staff)
    staff_url = _stage(conn, staff, claims)
    backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT 1 FROM agency_award WHERE native_ref=?", (ref,)).fetchone()
    decision = _stage(conn, motion)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute("""
            SELECT report_url,staff_report_url,award_date,award_amount FROM agency_award WHERE native_ref=?
        """, (ref,)))) == [(decision, staff_url, day, cost)]
    if ref == "10038972":
        assert claims[slot - 1]["awards"][0]["amount_raw"] == "$800,130.40"
    conn.execute("UPDATE background_pdf SET sha256='changed' WHERE url=?", (decision,))
    backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT 1 FROM agency_award WHERE native_ref=?", (ref,)).fetchone()


def test_2023_executive_recommendations_alone_do_not_establish_an_award(conn):
    seed_buyers(conn)
    inputs = []
    for ref in ("10038477", "10039159"):
        inputs.append(_inputs(ref, 14618)[-1])
    _stage(conn, 14618, inputs)
    backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT 1 FROM agency_award").fetchone()
    _stage(conn, 14777)
    backfill_from_extraction(conn, "trca")
    assert dict(conn.execute("SELECT native_ref, award_date FROM agency_award")) == {
        "10038477": "2023-06-23", "10039159": "2023-06-23",
    }


@pytest.mark.parametrize("ref,staff,motion,day,cost", [
    ("10036854", 8055, 8070, "2022-01-14", "$244,381"),
    ("10037002", 8106, 8127, "2022-02-11", "$ 255,500"),
    ("10037233", 8343, 8700, "2022-03-25", "$267,840"),
    ("10037234", 8343, 8700, "2022-03-25", "$1,542,250"),
    ("10037235", 8343, 8700, "2022-03-25", "$682,860"),
    ("10037684", 10719, 10725, "2022-05-06", "$314,860"),
    ("10037083", 10697, 10947, "2022-05-20", "$794,889"),
])
def test_2022_committee_authority_depends_on_the_section(conn, ref, staff, motion, day, cost):
    seed_buyers(conn)
    staff_url = _stage(conn, staff, _inputs(ref, staff))
    if ref == "10037002":
        _stage(conn, 8549, _inputs(ref, 8549))
    if motion == 8700:
        _stage(conn, 8617, _inputs(ref, 8617))
    if motion == 10947:
        _stage(conn, 10725, _inputs(ref, 10725))
    backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT 1 FROM agency_award WHERE native_ref=?", (ref,)).fetchone()
    vote = _stage(conn, motion)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute("""
            SELECT report_url, staff_report_url, award_date, award_amount FROM agency_award WHERE native_ref=?
        """, (ref,)))) == [(vote, staff_url, day, cost)]


def test_claireville_uses_the_carried_motion_when_available(conn):
    seed_buyers(conn)
    staff = _stage(conn, 8546, _inputs("10033033", 8546))
    vote = _stage(conn, 8700)
    for with_summary in (False, True):
        if with_summary:
            _stage(conn, 14222)
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute("""
            SELECT report_url, staff_report_url, award_date, award_amount
            FROM agency_award WHERE native_ref='10033033'
        """))) == [(vote, staff, "2022-03-25", "$1,350,665")]


def test_aggregate_extension_names_only_seven_of_the_eight_original_suppliers(conn):
    seed_buyers(conn)
    original = _stage(conn, 7376, _inputs("10035681", 7376))
    staff = _stage(conn, 8337, _inputs("10035681", 8337))
    _stage(conn, 8617, _inputs("10035681", 8617))
    backfill_from_extraction(conn, "trca")
    query = """SELECT award_date, report_url, staff_report_url, count(*), count(award_amount),
                       sum(supplier_name_raw LIKE 'Atlantis%'), count(lot)
                FROM agency_award WHERE native_ref='10035681' GROUP BY 1, 2, 3 ORDER BY 1"""
    group = ("2021-05-28", original, None, 8, 0, 1, 0)
    assert list(map(tuple, conn.execute(query))) == [group]
    minutes = _stage(conn, 8700)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute(query))) == [
            group, ("2022-03-25", minutes, staff, 7, 0, 0, 7)
        ]


@pytest.mark.parametrize("change_first", [False, True])
def test_humber_bay_packet_supplies_qualification_and_six_priced_tenders(conn, change_first):
    seed_buyers(conn)
    if change_first:
        _stage(conn, 18407, _inputs("10036957", 18407))
        backfill_from_extraction(conn, "trca")
    packet = _stage(conn, 8700)
    for phase in range(3):
        if phase == 1:
            change = _stage(conn, 18407, _inputs("10036957", 18407))
            increase = _stage(conn, 18503, _inputs("10036957", 18503))
        backfill_from_extraction(conn, "trca")
        assert dict(conn.execute("""
            SELECT result_stage, count(*) FROM agency_bid WHERE native_ref=? AND report_url=?
              AND status='not_stated' AND bid_price IS NULL GROUP BY 1
        """, (packet, packet))) == {"Prequalification": 2, "Prequalification passed": 13}
        assert {r[0] for r in conn.execute("""
            SELECT bidder_name_raw FROM agency_bid WHERE native_ref=? AND result_stage='Prequalification'
        """, (packet,))} == {"Bronte Construction Ltd.", "Forest Ridge Landscaping Inc."}
        assert list(map(tuple, conn.execute("""
            SELECT native_ref,posted_date,closing_date FROM agency_solicitation
            WHERE native_ref IN ('10036957',?) ORDER BY 1
        """, (packet,)))) == [
            ("10036957", "2022-01-27", "2022-03-08"), (packet, "2021-11-08", None)
        ]
        rows = list(map(tuple, conn.execute("""
            SELECT bidder_name_raw, bid_price, status FROM agency_bid
            WHERE native_ref='10036957' AND report_url=? AND hst_basis='excluding'
              AND price_header='Total (excluding HST)' ORDER BY bid_price_numeric
        """, (packet,))))
        assert rows == [
            ("Hobden Construction Company Ltd.", "$2,073,169.27", "compliant"),
            ("ORIN Contractors Corporation", "$3,780,000.00", "not_stated"),
            ("Rutherford Contracting Ltd.", "$3,818,886.16", "not_stated"),
            ("Metric Contracting Services Corporation", "$3,995,000.00", "not_stated"),
            ("EllisDon Corporation", "$4,336,353.00", "not_stated"),
            ("Midome Construction Services Ltd.", "$5,144,000.00", "not_stated"),
        ]
        assert conn.execute("SELECT count(*) FROM agency_bid WHERE native_ref='10036957'").fetchone()[0] == 6
        expected = [("2022-03-25", "$2,073,169.27", packet, None)]
        if phase:
            expected.append(("2025-02-21", "$1,268,147.70", increase, change))
        assert list(map(tuple, conn.execute("""
            SELECT award_date,award_amount,report_url,staff_report_url FROM agency_award
            WHERE native_ref='10036957' ORDER BY 1
        """))) == expected
        assert not conn.execute("SELECT 1 FROM extraction_cache WHERE sha256=?", (_doc(8700)[1],)).fetchone()


@pytest.mark.parametrize("field", ["sha256='other'", "kind='agency_board'", "http_status=410"])
def test_humber_bay_change_report_cannot_supply_the_missing_tender_table(conn, field):
    seed_buyers(conn)
    packet = _stage(conn, 8700)
    conn.execute(f"UPDATE background_pdf SET {field} WHERE url=?", (packet,))
    change = _stage(conn, 18407, _inputs("10036957", 18407))
    backfill_from_extraction(conn, "trca")
    assert list(map(tuple, conn.execute("SELECT native_ref,report_url,bid_price FROM agency_bid"))) == [
        ("10036957", change, None)
    ]
    assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref=?", (packet,)).fetchone()


@pytest.mark.parametrize("change", ["packet", "unreviewed"])
def test_humber_bay_preserves_the_last_reviewed_table_on_conflict(conn, change):
    seed_buyers(conn)
    packet = _stage(conn, 8700)
    backfill_from_extraction(conn, "trca")
    sql = "SELECT * FROM agency_bid ORDER BY id"
    before = conn.execute(sql).fetchall()
    assert len(before) == 21
    if change == "packet":
        conn.execute("UPDATE background_pdf SET sha256='other' WHERE url=?", (packet,))
    else:
        conn.execute("INSERT INTO background_pdf(url,kind,sha256) VALUES (?,?,?)",
                     (trca_review._ESCRIBE + "30000", "agency_board", "new"))
        db.mark_extracted(conn, "new", EXTRACTOR_VERSION, json.dumps({"contracts": [
            {"reference": "10036957", "bids": [{"supplier_name": "New evidence"}]}
        ]}))
    with pytest.raises(RuntimeError, match="Humber Bay"):
        backfill_from_extraction(conn, "trca")
    assert conn.execute(sql).fetchall() == before


@pytest.mark.parametrize("ref,staff,motion,day,price", [
    ("10009146", 3333, 4383, "2019-02-22", "$169,775"),
    ("10009033", 4648, 4831, "2019-05-24", "$498,126"),
    ("10009657", 4746, 4833, "2019-06-07", "$299,095.00"),
    ("10022239", 5160, 5240, "2019-11-01", "$347,500"),
    ("10033498", 5882, 5924, "2020-06-12", "$392,250"),
    ("10033092", 5945, 6091, "2020-06-26", "$537,000"),
    ("10034747", 6931, 7021, "2021-03-05", "$295,171"),
    ("10035844", 7411, 7663, "2021-06-25", "$789,750"),
])
def test_original_minutes_determine_the_award_and_date(conn, ref, staff, motion, day, price):
    seed_buyers(conn)
    recommendation = _stage(conn, staff, _inputs(ref, staff))
    if ref == "10035844":
        _stage(conn, 7569, _inputs(ref, 7569))
    if ref == "10009033":
        _stage(conn, 6091, _inputs(ref, 6091))
    backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT 1 FROM agency_award WHERE native_ref=?", (ref,)).fetchone()
    # Several minutes contain unrelated qualification tables. The carried vote
    # is sufficient without staging a partial extraction of those tables.
    approval = _stage(conn, motion)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute("""
            SELECT report_url, staff_report_url, award_date, award_amount
            FROM agency_award WHERE native_ref=?
        """, (ref,)))) == [(approval, recommendation, day, price)]
        if ref == "10033498":
            assert not conn.execute("SELECT 1 FROM agency_bid WHERE native_ref=?", (ref,)).fetchone()


def test_camis_authorized_ceiling_is_not_a_submitted_price(conn):
    seed_buyers(conn)
    for doc in (5160, 5240):
        slots = _inputs("10022239", doc)
        slots[-1]["bids"] = [dict(supplier_name="CAMIS Inc.", amount_raw="$347,500",
                                  status="not_stated", amount_basis="plus_HST")]
        _stage(conn, doc, slots)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute("""
            SELECT bidder_name_raw, bid_price, hst_basis FROM agency_bid WHERE native_ref='10022239'
        """))) == [("CAMIS Inc.", None, None)]
        assert conn.execute("SELECT award_amount FROM agency_award WHERE native_ref='10022239'").fetchone()[0] == "$347,500"


@pytest.mark.parametrize("documents", [(7417,), (7569,), (7417, 7569)])
def test_indian_line_original_approval_and_subsequent_increment(conn, documents):
    seed_buyers(conn)
    urls = [_stage(conn, doc, _inputs("10033306", doc)) for doc in documents]
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute("""
            SELECT bidder_name_raw, bid_price, hst_basis, status
            FROM agency_bid WHERE native_ref='10033306'
        """))) == [("Rapid Plumbing Inc.", None, None, "not_stated")]
        expected = [(None, "$180,400", None, urls[0], None)]
        if 7569 in documents:
            expected.append(("2021-06-11", "$47,508", "2021 extension", urls[-1],
                             urls[0] if len(urls) == 2 else None))
        assert list(map(tuple, conn.execute("""
            SELECT award_date, award_amount, lot, report_url, staff_report_url
            FROM agency_award WHERE native_ref='10033306' ORDER BY 1
        """))) == expected


@pytest.mark.parametrize("renewal", [(18421,), (18503,), (18421, 18503)])
def test_licensing_amended_ceiling_and_undated_prior_renewal(conn, renewal):
    seed_buyers(conn)
    ref = "10021875"
    original = _stage(conn, 5168, _inputs(ref, 5168))
    _stage(conn, 5240, _inputs(ref, 5240))
    backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT 1 FROM agency_award WHERE native_ref=?", (ref,)).fetchone()
    board = _stage(conn, 5301)
    urls = [_stage(conn, doc, _inputs(ref, doc)) for doc in renewal]
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        expected = [
            ("February 2022 three-year renewal", "Long View Systems Corporation", None, None, urls[0], None),
            (None, "Long View Systems Corporation", "2019-11-29", "$594,472", board, original),
        ]
        if 18503 in renewal:
            expected.append(("2025 three-year renewal", "Longview Systems Corporation", "2025-02-21",
                             "$825,000", urls[-1], urls[0] if len(urls) == 2 else None))
        assert list(map(tuple, conn.execute("""
            SELECT lot, supplier_name_raw, award_date, award_amount, report_url, staff_report_url
            FROM agency_award WHERE native_ref=? ORDER BY award_date
        """, (ref,)))) == expected


@pytest.mark.parametrize("ref,documents,amount,error", [
    ("10033306", (7417, 7569), "$263,988", "Conflicting TRCA original value"),
    ("10022070", (6656,), "$170,000", "Changed TRCA roster"),
])
def test_inconsistent_or_shared_prices_cannot_become_individual_awards(
        conn, monkeypatch, ref, documents, amount, error):
    seed_buyers(conn)
    for doc in documents:
        _stage(conn, doc, _inputs(ref, doc))
    case, = [item for item in _evidence()["decision"] if item["ref"] == ref and "previous_terms" in item]
    terms = [row[:4] + [amount] if row[0] == documents[-1] else row for row in case["previous_terms"]]
    monkeypatch.setitem(case, "previous_terms", terms)
    with pytest.raises(RuntimeError, match=error):
        backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT 1 FROM agency_award WHERE native_ref=?", (ref,)).fetchone()


@pytest.mark.parametrize("staff,packet,motion,date,totals", [
    (4421, 4474, 4622, "2019-04-26", {10009905: 527000, 10009906: 470000}),
    (5904, None, 5924, "2020-06-12", {10033247: 248625, 10033248: 253000, 10033300: 259325}),
    (5946, None, 6091, "2020-06-26", {10033249: 575575}),
    (7414, None, 7569, "2021-06-11", {10035839: 373500, 10035841: 366600}),
    (13795, 13962, 18472, "2023-02-17", {
        10038870: 50800, 10038871: 191400, 10038872: 208564, 10038873: 108816,
        10038874: 228420, 10038875: 126952, 10038876: 592200, 10038877: 913680,
    }),
])
def test_stone_orders_share_a_motion_without_combining_materials(conn, staff, packet, motion, date, totals):
    seed_buyers(conn)

    def stage_reports(doc):
        rows = []
        for number in totals:
            slots = _inputs(str(number), doc)
            assert slots
            while len(rows) < len(slots):
                rows.append({})
            for index, slot in enumerate(slots):
                if slot:
                    assert not rows[index]
                    rows[index] = slot
        return _stage(conn, doc, rows)

    report = stage_reports(staff)
    if packet:
        stage_reports(packet)
    if packet == 13962:
        stage_reports(13984)
    backfill_from_extraction(conn, "trca")
    assert not list(conn.execute("SELECT * FROM agency_award"))
    # 18472 is minutes only. Packet 5924 also contains an unrelated
    # qualification table, so stage its verified minutes without an extraction.
    approval = _stage(conn, motion) if motion in (5924, 18472) else stage_reports(motion)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute("""
            SELECT native_ref,award_amount_numeric,award_date,report_url,staff_report_url
            FROM agency_award ORDER BY native_ref
        """))) == [(str(key), amount, date, approval, report) for key, amount in sorted(totals.items())]


def _security_minutes(conn, change=None):
    entry = dict(reference="RES.#A 18/23", decision_date="2023-01-13",
                 title="Uniformed security services for TRCA public use facilities, campgrounds, offices and select properties",
                 awards=[dict(supplier_name="Security Guard Group", amount_raw="$892,020")],
                 bids=[dict(supplier_name="Security Guard Group", amount_raw="$892,020", status="compliant")])
    if change:
        change(entry)
    return _stage(conn, 18834, [entry])


@pytest.mark.parametrize("minutes_first", [True, False])
def test_uniformed_security_annual_fees_are_distinct_from_the_four_year_award(conn, minutes_first):
    seed_buyers(conn)
    ref = "10038755"
    if minutes_first:
        vote = _security_minutes(conn)
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute("SELECT native_ref,award_amount FROM agency_award"))) == [
            ("RES.#A 18/23", "$892,020")
        ]
        assert not list(conn.execute("SELECT * FROM agency_bid"))
    report = _stage(conn, 13698, _inputs(ref, 13698))
    if not minutes_first:
        backfill_from_extraction(conn, "trca")
        assert not list(conn.execute("SELECT * FROM agency_award"))
        vote = _security_minutes(conn)
    cache = list(conn.execute("SELECT * FROM extraction_cache"))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute("""
            SELECT native_ref,bidder_name_raw,bid_price,hst_basis,price_header,report_url
            FROM agency_bid ORDER BY bidder_name_raw
        """))) == [
            (ref, "Neptune Security Services Inc.", "$ 196,608", "excluding", "Annual Fee (Plus HST)", report),
            (ref, "Security Guard Group", "$ 223,005", "excluding", "Annual Fee (Plus HST)", report),
        ]
        assert [r[0] for r in conn.execute("SELECT native_ref FROM agency_solicitation")] == [ref]
        assert list(map(tuple, conn.execute("""
            SELECT native_ref, supplier_name_raw, award_date, award_amount, report_url, staff_report_url
            FROM agency_award
        """))) == [(ref, "Security Guard Group", "2023-01-13", "$892,020", vote, report)]
        assert list(conn.execute("SELECT * FROM extraction_cache")) == cache
    awards = list(conn.execute("SELECT * FROM agency_award"))
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (report,))
    backfill_from_extraction(conn, "trca")
    assert list(conn.execute("SELECT * FROM agency_award")) == awards


@pytest.mark.parametrize("what", ["supplier_name", "amount_raw", "status"])
def test_a_changed_security_bid_in_the_minutes_needs_review(conn, what):
    seed_buyers(conn)
    _stage(conn, 13698, _inputs("10038755", 13698))
    _security_minutes(conn, lambda slot: slot["bids"][0].update({what: "changed"}))
    with pytest.raises(RuntimeError, match="Changed TRCA minutes item in 18834"):
        backfill_from_extraction(conn, "trca")
    assert not list(conn.execute("SELECT * FROM agency_award"))


def test_pending_minutes_and_new_security_report_do_not_duplicate_the_approved_amount(conn):
    seed_buyers(conn)
    vote = _security_minutes(conn)
    backfill_from_extraction(conn, "trca")
    approval, = list(conn.execute("SELECT * FROM agency_award"))
    # A re-indexed copy has verified PDF bytes but still awaits a new cache.
    conn.execute("DELETE FROM extraction_cache")
    _stage(conn, 13698, _inputs("10038755", 13698))
    backfill_from_extraction(conn, "trca")
    assert list(conn.execute("SELECT * FROM agency_award")) == [approval]
    assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 2
    _security_minutes(conn)
    backfill_from_extraction(conn, "trca")
    assert list(map(tuple, conn.execute("SELECT native_ref,award_amount,report_url FROM agency_award"))) == [
        ("10038755", "$892,020", vote)
    ]


def test_pending_url_keyed_cleaning_minutes_do_not_duplicate_the_roster(conn):
    seed_buyers(conn)
    ref = "10041763"
    _stage(conn, 18503, _roster_minutes(18503, ref))
    backfill_from_extraction(conn, "trca")
    before = list(conn.execute("SELECT * FROM agency_award ORDER BY id"))
    assert len(before) == 4
    conn.execute("DELETE FROM extraction_cache")
    _stage(conn, 18299, _inputs(ref, 18299))
    backfill_from_extraction(conn, "trca")
    assert list(conn.execute("SELECT * FROM agency_award ORDER BY id")) == before
    _stage(conn, 18503, _roster_minutes(18503, ref))
    backfill_from_extraction(conn, "trca")
    assert list(map(tuple, conn.execute("SELECT native_ref,count(*) FROM agency_award GROUP BY 1"))) == [(ref, 4)]


def test_lakeview_preserves_seven_tender_tables_and_uses_the_printed_dollar_sign(conn):
    seed_buyers(conn)
    # A231/19, page 56 names six firms across the seven tables on page 57.
    counts = {"10022759": 2, "10022761": 3, "10022763": 2, "10022764": 3,
              "10022635": 5, "10022634": 5, "10022775": 5}
    contracts = [{}]
    for key in counts:
        entry = _inputs(key, 5460)[-1]
        assert entry["reference"] == key
        entry["declared_submissions"] = 6
        contracts.append(entry)
    assert contracts[2]["bids"][0]["amount_raw"] == "£244,000"
    contracts[2]["awards"] = [dict(supplier_name="Glenn Windrem Trucking", amount_raw="$244,000")]
    url = _stage(conn, 5460, contracts)
    before = list(conn.execute("SELECT * FROM extraction_cache"))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert dict(conn.execute("SELECT native_ref,count(*) FROM agency_bid GROUP BY native_ref")) == counts
        assert tuple(conn.execute("""
            SELECT count(*), count(DISTINCT bidder_name_raw), count(bid_price_numeric) FROM agency_bid
            WHERE report_url=? AND price_header='Fee (Plus HST)' AND hst_basis='excluding'
        """, (url,)).fetchone()) == (25, 6, 25)
        assert list(map(tuple, conn.execute("""
            SELECT bidder_name_raw,bid_price,bid_price_numeric FROM agency_bid
            WHERE native_ref='10022761' ORDER BY bid_price_numeric
        """))) == [
            ("Glenn Windrem Trucking", "$244,000", 244000), ("Natural Stone Source", "$313,750", 313750),
            ("Atlantis Marine Construction Inc.", "$355,000", 355000),
        ]
        assert tuple(conn.execute("""
            SELECT native_ref,bid_price_numeric FROM agency_bid WHERE bid_price='$83,662.50'
        """).fetchone()) == ("10022775", 83662.5)
        assert tuple(conn.execute("SELECT native_ref,award_amount FROM agency_award").fetchone()) == (
            "10022761", "$244,000")
        assert list(conn.execute("SELECT * FROM extraction_cache")) == before


@pytest.mark.parametrize("field,value", [
    ("supplier_name", "Other firm"), ("amount_raw", "£244,500"), ("amount_raw", "$245,000"),
])
def test_lakeview_price_correction_requires_the_specific_bidder_and_observation(conn, field, value):
    seed_buyers(conn)
    contracts = _inputs("10022761", 5460)
    contracts[2]["bids"][0][field] = value
    _stage(conn, 5460, contracts)
    with pytest.raises(RuntimeError, match="TRCA bid table"):
        backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT 1 FROM agency_bid").fetchone()


def _winter_report(conn):
    seed_buyers(conn)
    url = "https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=19886"
    digest = "b98eb112594dec97b1f15347db349ee5926bdd745dcf37313481208a63b82e7d"
    contracts = [
        {"reference": "#10043887", "title": "Humber River", "awards": [
            {"supplier_name": "560789 Ontario Limited o/a R&M Erosion Risk Management Construction",
             "amount_raw": "$215,352", "amount_basis": "plus_HST", "contingency_raw": "20%"},
        ]},
        {"reference": "RFT #10043813", "title": "Bruce’s Mill", "awards": [
            {"supplier_name": "Unique Builders Inc.", "amount_raw": "$291,313",
             "amount_basis": "plus_HST", "contingency_raw": "20%"},
        ]},
    ]
    db.upsert_row(conn, BackgroundPdf(url, kind="agency_board", sha256=digest), overwrite=False)
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    return url, digest, contracts


def test_winter_report_keeps_the_staff_title_out_of_the_winning_company_name(conn):
    from toronto_bids.linking.supplier import build_supplier_dimension

    url, _, contracts = _winter_report(conn)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        build_supplier_dimension(conn)
        assert list(map(tuple, conn.execute("""
            SELECT native_ref,supplier_name_raw,award_amount,award_date,report_url
            FROM agency_award ORDER BY native_ref
        """))) == [
            ("10043813", "Unique Builders Inc.", "$291,313", None, url),
            ("10043887", "560789 Ontario Limited o/a R&M Construction", "$215,352", None, url),
        ]
        assert conn.execute("""
            SELECT supplier_key FROM supplier JOIN agency_award USING (supplier_id) WHERE native_ref='10043887'
        """).fetchone()[0] == "#560789"
        assert not conn.execute("SELECT 1 FROM agency_bid").fetchone()
    assert json.loads(conn.execute("SELECT result_json FROM extraction_cache").fetchone()[0])["contracts"] == contracts


@pytest.mark.parametrize("change", ["pdf", "reference", "supplier", "amount", "second_award"])
def test_winter_report_change_requires_review_before_rebuilding_either_contract(conn, change):
    url, digest, contracts = _winter_report(conn)
    backfill_from_extraction(conn, "trca")
    prior = list(conn.execute("SELECT * FROM agency_award"))
    if change == "pdf":
        digest = "f" * 64
        conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (digest, url))
    elif change == "reference":
        contracts[0]["reference"] = "different"
    elif change == "supplier":
        contracts[0]["awards"][0]["supplier_name"] = "Different contractor"
    elif change == "amount":
        contracts[0]["awards"][0]["amount_raw"] = "$215,353"
    else:
        contracts[0]["awards"].append({"supplier_name": "Unknown"})
    db.mark_extracted(conn, digest, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    with pytest.raises(RuntimeError, match="19886"):
        backfill_from_extraction(conn, "trca")
    assert prior == list(conn.execute("SELECT * FROM agency_award"))

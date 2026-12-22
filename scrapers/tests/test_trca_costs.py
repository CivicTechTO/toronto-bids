"""Annual TRCA contract costs are repeated across years and committee papers."""

from importlib import resources
import json
import tomllib

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.linking.agency_reference import normalize_agency_reference
from toronto_bids.models import AgencyAward, AgencySolicitation, BackgroundPdf
from toronto_bids.sources import trca_annual, trca_costs, trca_office
from toronto_bids.store import db


DATA = tomllib.loads(resources.files("toronto_bids.data").joinpath("trca_costs.toml").read_text(encoding="utf-8"))
PURCHASES = {p["ref"]: p for p in DATA["purchase"]}


def _pdf(conn, doc, contracts=None):
    url, sha, kind = DATA["documents"][str(doc)]
    db.upsert_row(conn, BackgroundPdf(url, kind=kind, sha256=sha), overwrite=False)
    if contracts:
        db.mark_extracted(conn, sha, EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    return url


def _schedule(conn, key, doc, *, other=False, change=None):
    _, pos, _, raw, title, names = next(s for s in PURCHASES[key]["schedules"] if s[0] == doc)
    claims = [dict(supplier_name=name, amount_raw=amount or None) for name, amount in names]
    if other:
        claims.append(dict(supplier_name="Dillon Consulting Limited", amount_raw="$24,880"))
    c = dict(title=title, reference=raw or None, bids=[], awards=claims)
    if change:
        change(c)
    url = _pdf(conn, doc, [{}] * (pos - 1) + [c])
    return normalize_agency_reference("trca", raw) or url + "#" + str(pos), title


def _history(conn, buyer, *, amount="$9,077,161", sha_ok=True):
    url = _pdf(conn, 1625703)
    if not sha_ok:
        conn.execute("UPDATE background_pdf SET sha256='other' WHERE url=?", (url,))
    db.upsert_row(conn, AgencySolicitation(buyer, "10007876", "Gibraltar Point", source="trca_history"),
                  overwrite=False)
    db.upsert_row(conn, AgencyAward(buyer, "10007876", "Galcon Marine Ltd.", amount,
                  source="trca_history", award_date="2018-07-20", report_url=url), overwrite=False)


def test_annual_claims_have_exact_sources_and_never_share_a_supplier_position():
    seen = set()
    for item in DATA["purchase"]:
        doc, page, _, _, suppliers = item["original"]
        assert page >= 1 and str(doc) in DATA["documents"]
        assert bool(suppliers) != bool(item.get("provincial_arrangement"))
        for n, pos, pages, raw, title, claims in item["schedules"]:
            assert pages and min(pages) >= 1 and pos > 0 and title and claims and str(n) in DATA["documents"]
            for name, amount in claims:
                assert (n, pos, name, amount) not in seen
                seen.add((n, pos, name, amount))


@pytest.mark.parametrize("first", [True, False])
def test_historical_import_and_schedules_work_in_both_orders(conn, first):
    buyer = seed_buyers(conn)["trca"]
    _schedule(conn, "10007876", 7233)
    if first:
        _history(conn, buyer)
    backfill_from_extraction(conn, "trca")
    if not first:
        assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == 1
        _history(conn, buyer)
        trca_costs.reconcile_import(conn, buyer)
    for _ in range(2):
        assert list(map(tuple, conn.execute("SELECT native_ref,award_amount FROM agency_award"))) == [
            ("10007876", "$9,077,161")]
        assert list(map(tuple, conn.execute("SELECT native_ref FROM agency_solicitation"))) == [("10007876",)]
        backfill_from_extraction(conn, "trca")


@pytest.mark.parametrize("amount,digest", [("$9,077,162", True), ("$9,077,161", False)])
def test_missing_proof_does_not_erase_the_other_source(conn, amount, digest):
    buyer = seed_buyers(conn)["trca"]
    _history(conn, buyer, amount=amount, sha_ok=digest)
    ref, _ = _schedule(conn, "10007876", 7233)
    backfill_from_extraction(conn, "trca")
    trca_costs.reconcile_import(conn, buyer)
    assert {r[0] for r in conn.execute("SELECT native_ref FROM agency_award")} == {"10007876", ref}


def test_bolton_recap_retires_only_after_the_2015_resolution_arrives(conn):
    buyer = seed_buyers(conn)["trca"]
    ref, title = _schedule(conn, "10000181", 7130)
    db.upsert_row(conn, AgencySolicitation(buyer, ref, title, source="trca_board"), overwrite=False)
    db.upsert_row(conn, AgencyAward(
        buyer, ref, "LGA ARCHITECTURAL PARTNERS", "$332,695.00", source="trca_board",
        report_url=DATA["documents"]["7130"][0]), overwrite=False)
    trca_costs.reconcile_import(conn, buyer)
    assert conn.execute("SELECT native_ref FROM agency_award").fetchone()[0] == ref
    url = _pdf(conn, 1328270)
    db.upsert_row(conn, AgencyAward(
        buyer, "10000181", "LGA Architectural Partners", "$332,695.00", source="trca_history",
        award_date="2015-10-30", report_url=url), overwrite=False)
    trca_costs.reconcile_import(conn, buyer)
    for _ in range(2):
        assert list(map(tuple, conn.execute("SELECT native_ref,report_url FROM agency_award"))) == [
            ("10000181", url)]
        assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref=?", (ref,)).fetchone()
        trca_costs.reconcile_import(conn, buyer)


def test_vehicle_adoption_does_not_allocate_the_program_ceiling(conn):
    seed_buyers(conn)
    _schedule(conn, "10022400", 7129)
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT count(*) FROM agency_award").fetchone()[0] == 8
    _pdf(conn, 5426)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert not conn.execute("SELECT 1 FROM agency_award").fetchone()
        assert not conn.execute("SELECT 1 FROM agency_solicitation").fetchone()


@pytest.mark.parametrize("bad", ["title", "amount", "supplier", "confidential", "date", "file"])
def test_changed_schedule_with_a_confirmed_original_aborts_without_writes(conn, bad):
    buyer = seed_buyers(conn)["trca"]
    _history(conn, buyer)
    ref, _ = _schedule(conn, "10007876", 7233)
    url = ref.partition("#")[0]
    def mutate(c):
        if bad == "title":
            c["title"] = "Different project"
        if bad == "amount":
            c["awards"][0]["amount_raw"] = "$1"
        if bad == "supplier":
            c["awards"][0]["supplier_name"] = "Different supplier"
        if bad == "confidential":
            c["awards"][0]["value_confidential"] = True
        if bad == "date":
            c["decision_date"] = "2019-01-02"
    _schedule(conn, "10007876", 7233, change=mutate)
    if bad == "file":
        conn.execute("UPDATE background_pdf SET sha256='changed' WHERE url=?", (url,))
        db.mark_extracted(conn, "changed", EXTRACTOR_VERSION, json.dumps({"contracts": []}))
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="schedule"):
        backfill_from_extraction(conn, "trca")
    assert conn.total_changes == before


def test_recap_does_not_remove_a_different_supplier_or_another_call(conn):
    buyer = seed_buyers(conn)["trca"]
    ref, _ = _schedule(conn, "10007876", 7233, other=True)
    _history(conn, buyer)
    separate = "https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=999988"
    db.upsert_row(conn, BackgroundPdf(separate, kind="agency_board", sha256="unrelated"), overwrite=False)
    db.mark_extracted(conn, "unrelated", EXTRACTOR_VERSION, json.dumps({"contracts": [
        dict(reference="10099887", awards=[dict(supplier_name="GALCON MARINE LTD", amount_raw="$9,077,161.00")])
    ]}))
    backfill_from_extraction(conn, "trca")
    assert dict(conn.execute("SELECT native_ref,supplier_name_raw FROM agency_award")) == {
        "10007876": "Galcon Marine Ltd.", "10099887": "GALCON MARINE LTD", ref: "Dillon Consulting Limited",
    }
    assert conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref=?", (ref,)).fetchone()


def _board(conn, buyer, ref):
    doc, _, date, amount, names = PURCHASES[ref]["original"]
    url = _pdf(conn, doc)
    return [AgencyAward(buyer, ref, name, amount or None, source="trca_board",
                        award_date=date or None, report_url=url) for name in names]


def _review(conn, buyer, awards):
    rows = conn.execute("SELECT p.url,p.sha256,e.result_json FROM background_pdf p "
                        "JOIN extraction_cache e USING (sha256)")
    return trca_costs.Review(conn, buyer, rows, awards)


def test_one_supplier_missing_from_the_roster_keeps_the_whole_schedule(conn):
    buyer = seed_buyers(conn)["trca"]
    group = _board(conn, buyer, "10035681")
    _schedule(conn, "10035681", 12376)
    assert len(group) == 8
    assert not _review(conn, buyer, group[:-1]).repeated
    assert len(_review(conn, buyer, group).repeated) == 8
    for row in group:
        db.upsert_row(conn, row, overwrite=False)
    # Pending extraction protects these same eight approvals from the sweep.
    assert len(_review(conn, buyer, []).repeated) == 8
    db.mark_extracted(conn, DATA["documents"]["7376"][1], EXTRACTOR_VERSION, '{"contracts":[]}')
    assert not _review(conn, buyer, []).repeated


@pytest.mark.parametrize("refs,doc,other", [
    (["10036957", "https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=12379#1"],
     6, [("Glenn Windrem Trucking", "$548,415.00"), ("Glenn Windrem Trucking", "$426,190.00")]),
    (["10036549", "10033680"], 9, []),
    (["10033298"], 14, [("Dillon Consulting Limited", "$24,880.00")]),
])
def test_one_annual_heading_can_cover_different_approvals(conn, refs, doc, other):
    buyer = seed_buyers(conn)["trca"]
    approvals = [_board(conn, buyer, ref)[0] for ref in refs]
    claims = []
    for ref in refs:
        _, _, _, raw, title, names = next(s for s in PURCHASES[ref]["schedules"] if s[:2] == [14383, doc])
        claims.extend(map(tuple, names))
    annual = dict(reference=raw, title=title, bids=[],
                  awards=[dict(supplier_name=n, amount_raw=v) for n, v in claims + other])
    url = _pdf(conn, 14383, [{}] * (doc - 1) + [annual])
    key = normalize_agency_reference("trca", raw) or f"{url}#{doc}"
    for count in range(len(refs) + 1):
        review = _review(conn, buyer, approvals[:count])
        awards = [AgencyAward(buyer, key, name, price, source="trca_board", report_url=url)
                  for name, price in claims + other]
        headings = [AgencySolicitation(buyer, key, title, source="trca_board")]
        review.filter_rows(headings, [], awards)
        assert [(a.supplier_name_raw, a.award_amount) for a in awards] == claims[count:] + other
        assert bool(headings) == bool(awards)


def test_moved_recap_with_a_known_title_fails_before_old_positions_can_be_used(conn):
    buyer = seed_buyers(conn)["trca"]
    _history(conn, buyer)
    _schedule(conn, "10007876", 7233)
    sha = DATA["documents"]["7233"][1]
    cache = json.loads(conn.execute("SELECT result_json FROM extraction_cache WHERE sha256=?", (sha,)).fetchone()[0])
    cache["contracts"].insert(0, {})
    db.mark_extracted(conn, sha, EXTRACTOR_VERSION, json.dumps(cache))
    with pytest.raises(RuntimeError, match="schedule"):
        backfill_from_extraction(conn, "trca")


@pytest.mark.parametrize("update", ["title='Another purchase'", "portal_url='https://example.org/notice'"])
def test_separate_minute_book_import_preserves_a_reassigned_heading(conn, update):
    buyer = seed_buyers(conn)["trca"]
    ref, _ = _schedule(conn, "10007876", 7233)
    backfill_from_extraction(conn, "trca")
    conn.execute(f"UPDATE agency_solicitation SET {update} WHERE native_ref=?", (ref,))
    _history(conn, buyer)
    trca_costs.reconcile_import(conn, buyer)
    assert conn.execute("SELECT 1 FROM agency_award WHERE native_ref=?", (ref,)).fetchone()


@pytest.mark.parametrize("ref,rows", [("10033027", 6), ("10034754", 7)])
def test_legal_and_heritage_schedule_costs_require_the_full_official_roster(conn, ref, rows):
    buyer = seed_buyers(conn)["trca"]
    _schedule(conn, ref, 12376)
    approvals = _board(conn, buyer, ref)
    assert len(approvals) == 6
    assert not _review(conn, buyer, approvals[:-1]).repeated
    assert len(_review(conn, buyer, approvals).repeated) == rows


def _office_claims(doc, contracts):
    # These same revision reports include independently reviewed office rows.
    for pos, supplier, amount in trca_office._REVISIONS.get(doc, ()):
        contracts[pos - 1] = dict(awards=[dict(supplier_name=supplier, amount_raw=amount)])
    return contracts


def _shared_row(doc, pos):
    row = trca_annual.shared_rows()[DATA["documents"][str(doc)][0]][pos]
    return dict(reference=row.raw or None, title=row.title, decision_date=row.date, bids=[],
                awards=[dict(supplier_name=name, amount_raw=amount or None) for name, amount in row.claims])


@pytest.mark.parametrize("doc,pos,count", [(5572, 145, 5), (7129, 46, 5), (12377, 99, 3), (14222, 25, 2),
                                             (14223, 122, 9), (16645, 18, 3)])
def test_single_cost_column_never_becomes_an_individual_price(conn, doc, pos, count):
    seed_buyers(conn)
    entry = _shared_row(doc, pos)
    unrelated = dict(title="A different project", awards=entry["awards"][:1])
    # Pick a slot outside the annual review, even if the first project is reviewed.
    slot = 2 if doc == 14223 else 1
    records = [{}] * (pos - 1) + [entry]
    records[slot - 1] = unrelated
    url = _pdf(conn, doc, _office_claims(doc, records))
    before = conn.execute("SELECT result_json FROM extraction_cache").fetchone()[0]
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        rows = list(map(tuple, conn.execute(
            "SELECT supplier_name_raw,award_amount,award_date,value_confidential FROM agency_award "
            "WHERE native_ref=?", (f"{url}#{pos}",))))
        assert len(rows) == count
        assert sorted(rows) == sorted((a["supplier_name"], None, None, 0) for a in entry["awards"])
        assert conn.execute("SELECT award_amount FROM agency_award WHERE native_ref=?", (f"{url}#{slot}",)).fetchone()[0]
        assert conn.execute("SELECT result_json FROM extraction_cache").fetchone()[0] == before


def test_cost_is_unallocated_before_and_after_original_arrives(conn):
    seed_buyers(conn)
    _schedule(conn, "10022400", 7129)
    backfill_from_extraction(conn, "trca")
    assert tuple(conn.execute("SELECT count(*),count(award_amount) FROM agency_award").fetchone()) == (8, 0)
    _pdf(conn, 5426)
    backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT 1 FROM agency_award").fetchone()


def test_snow_spills_and_seating_are_the_same_rows_in_two_packets(conn):
    seed_buyers(conn)
    _pdf(conn, 5714, [{}]*11 + [_shared_row(5714, i) for i in (12, 13, 14)])
    backfill_from_extraction(conn, "trca")
    assert tuple(conn.execute("SELECT count(*),count(award_date),count(award_amount) FROM agency_award").fetchone()) == (9, 0, 0)
    original = _pdf(conn, 5571, [{}]*22 + [_shared_row(5571, i) for i in (23, 24, 25)])
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert {r[0] for r in conn.execute("SELECT native_ref FROM agency_solicitation")} == {
            f"{original}#{i}" for i in (23, 24, 25)}
        assert tuple(conn.execute("SELECT count(*),count(award_amount),min(report_url),max(report_url) "
                                  "FROM agency_award").fetchone()) == (9, 0, original, original)


def test_identical_supplier_lists_do_not_identify_a_purchase(conn):
    seed_buyers(conn)
    contracts = [{}] * 53
    for pos in (47, 53):
        contracts[pos - 1] = _shared_row(7129, pos)
    _pdf(conn, 7129, contracts)
    backfill_from_extraction(conn, "trca")
    assert tuple(conn.execute("SELECT count(*),count(DISTINCT native_ref),count(DISTINCT supplier_name_raw),"
                              "count(award_amount) FROM agency_award").fetchone()) == (6, 2, 3, 0)


@pytest.mark.parametrize("change", ["title", "reference", "moved", "supplier", "amount", "lot",
                                    "confidential", "date", "bids", "extra", "digest"])
def test_changed_shared_schedule_stops_before_any_write(conn, change):
    seed_buyers(conn)
    entry = _shared_row(12377, 99)
    award = entry["awards"][0]
    if change in ("title", "reference"):
        entry[change] = "Another agreement"
    if change == "supplier":
        award["supplier_name"] = "Someone else"
    if change == "amount":
        entry["awards"][1]["amount_raw"] = "$10"
    if change == "lot":
        award["lot"] = "East"
    if change == "confidential":
        award["value_confidential"] = True
    if change == "date":
        entry["decision_date"] = "2021-01-01"
    if change == "bids":
        entry["bids"] = [dict(supplier_name="Submission")]
    if change == "extra":
        entry["awards"].append(dict(supplier_name="Extra firm"))
    contracts = [{}] * (97 if change == "moved" else 98) + [entry]
    url = _pdf(conn, 12377, _office_claims(12377, contracts))
    if change == "digest":
        conn.execute("UPDATE background_pdf SET sha256='changed' WHERE url=?", (url,))
        db.mark_extracted(conn, "changed", EXTRACTOR_VERSION, json.dumps({"contracts": contracts}))
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="schedule"):
        backfill_from_extraction(conn, "trca")
    assert conn.total_changes == before


@pytest.mark.parametrize("doc,pos,other,slot", [(5571, 23, 5714, 12), (5714, 12, 5571, 23)])
def test_reviewed_rows_do_not_duplicate_a_pending_packet(conn, doc, pos, other, slot):
    seed_buyers(conn)
    first = _pdf(conn, doc, [{}] * (pos - 1) + [_shared_row(doc, pos)])
    backfill_from_extraction(conn, "trca")
    first_sha = DATA["documents"][str(doc)][1]
    _pdf(conn, other, [{}] * (slot - 1) + [_shared_row(other, slot)])
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (first,))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute("SELECT report_url,count(*) FROM agency_award GROUP BY 1"))) == [(first, 2)]
    conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (first_sha, first))
    backfill_from_extraction(conn, "trca")
    assert list(map(tuple, conn.execute("SELECT report_url,count(*) FROM agency_award GROUP BY 1"))) == [
        (DATA["documents"]["5571"][0], 2)]
    assert conn.execute("SELECT count(*) FROM agency_solicitation").fetchone()[0] == 1


def test_reviewed_shared_costs_cover_complete_distinct_lists_and_matching_packet_rows():
    index = trca_annual.shared_rows()
    shared = DATA["shared"]
    keys = [(n, i) for n, i, *_ in shared["rows"]] + list(map(tuple, shared["purchases"]))
    assert len(keys) == len(set(keys))
    for n, i in keys:
        url, sha, kind = DATA["documents"][str(n)]
        entry = index[url][i]
        assert entry.digest == sha and kind == "agency_board"
        names = [name for name, _ in entry.claims]
        assert len(names) == len(set(names)) > 1
        assert len({amount for _, amount in entry.claims if amount}) == 1
    for n, i, date, orig, slot in shared["copies"]:
        copy = index[DATA["documents"][str(n)][0]][i]
        primary = index[DATA["documents"][str(orig)][0]][slot]
        assert copy.date == date and primary.date is None
        assert (copy.title, copy.claims) == (primary.title, primary.claims)


def test_the_continuing_firm_cannot_replace_the_original_two_firm_schedule(conn):
    from dataclasses import replace

    buyer = seed_buyers(conn)["trca"]
    originals = _board(conn, buyer, "10006473")
    _schedule(conn, "10006473", 5572)
    assert not _review(conn, buyer, originals).repeated
    first = [replace(a, lot="2018 original term") for a in originals]
    assert not _review(conn, buyer, first[:1]).repeated
    assert not _review(conn, buyer, [replace(a, lot="2019 extension") for a in originals]).repeated
    assert len(_review(conn, buyer, first).repeated) == 2


def test_shared_workload_requires_all_eight_trade_appointments(conn):
    from dataclasses import replace

    buyer = seed_buyers(conn)["trca"]
    awards = _board(conn, buyer, "10032967")
    _schedule(conn, "10032967", 7129)
    full = [replace(a, lot="Electrical" if i < 4 else "Mechanical") for i, a in enumerate(awards)]
    assert not _review(conn, buyer, awards).repeated
    assert not _review(conn, buyer, full[:4]+full[5:]).repeated
    assert len(_review(conn, buyer, full).repeated) == 7


def test_the_annual_vehicle_table_lists_four_proposals_but_the_vote_selected_one(conn):
    buyer = seed_buyers(conn)["trca"]
    ref, _ = _schedule(conn, "10022750", 7129)
    selected, = _board(conn, buyer, "10022750")
    assert (selected.supplier_name_raw, selected.award_amount) == ("Thomas Solutions", "$765,000")
    review = _review(conn, buyer, [selected])
    assert len(review.repeated) == 4
    assert {a[0] for a in review.repeated} == {ref}
    assert not _review(conn, buyer, []).repeated


@pytest.mark.parametrize("ref,original_count,doc,position,schedule_count", [
    ("10037120", 4, 14222, 23, 6), ("10037158", 5, 14222, 24, 7),
    ("10037306", 2, 14222, 26, 2), ("10036684", 3, 14222, 27, 3),
    ("10038886", 8, 16645, 20, 8), ("10040197", 2, 16645, 19, 2),
])
def test_annual_lists_need_the_whole_original_roster_and_term(conn, ref, original_count, doc, position, schedule_count):
    from dataclasses import replace

    buyer = seed_buyers(conn)["trca"]
    original = _board(conn, buyer, ref)
    alias, _ = _schedule(conn, ref, doc)
    assert len(original) == original_count and all(a.award_amount is None for a in original)
    assert alias.endswith(f"#{position}")
    if ref == "10040197":
        # Sunbelt and Super Save also appear on an extension and a later increase.
        assert not _review(conn, buyer, original).repeated
        assert not _review(conn, buyer, [replace(a, lot="One-year extension") for a in original]).repeated
        original = [replace(a, lot="Initial one-year term") for a in original]
    assert not _review(conn, buyer, original[:-1]).repeated
    assert not _review(conn, buyer, [replace(a, award_date=None) for a in original]).repeated
    entries = _review(conn, buyer, original).repeated
    assert len(entries) == schedule_count
    assert all(key[0] == alias and key[-1] is None for key in entries)
    names = {key[2] for key in entries}
    if ref == "10037120":
        assert "Bullseye" in names and "Bullseye" not in {a.supplier_name_raw for a in original}
    if ref == "10037158":
        assert "The Lowe-Martin Group" in names and "The Lowe-Martin Group" not in {
            a.supplier_name_raw for a in original
        }


def test_alternate_minutes_must_confirm_the_full_roster(conn):
    buyer = seed_buyers(conn)["trca"]
    ref = "10033374"
    item = PURCHASES[ref]
    doc, _, date, _, names = item["original"]
    first = _pdf(conn, doc)
    second = _pdf(conn, item["alternate"][0])
    _schedule(conn, ref, 7129)
    active = conn.execute("""
        SELECT url,sha256,result_json FROM background_pdf JOIN extraction_cache USING(sha256)
    """).fetchall()
    awards = [
        AgencyAward(buyer, ref, name, None, source="trca_board", lot=item["term"],
                    award_date=date, report_url=first if index else second)
        for index, name in enumerate(names)
    ]
    assert not trca_costs.Review(conn, buyer, active, awards).repeated
    awards.append(AgencyAward(buyer, ref, names[0], None, source="trca_board", lot=item["term"],
                              award_date=date, report_url=first))
    assert len(trca_costs.Review(conn, buyer, active, awards).repeated) == 5


@pytest.mark.parametrize("original,earlier,revision,later,total", [(7129, 56, 14223, 113, 3), (12376, 4, 14223, 114, 2)])
@pytest.mark.parametrize("start_with_summary", [True, False])
def test_revision_without_new_appointments_retains_original_firms(
        conn, original, earlier, revision, later, total, start_with_summary):
    seed_buyers(conn)

    def add(doc, slot):
        group = _shared_row(doc, slot)
        return _pdf(conn, doc, _office_claims(doc, [{}] * (slot - 1) + [group]))

    if start_with_summary:
        summary = add(original, earlier)
        backfill_from_extraction(conn, "trca")
        recap = add(revision, later)
    else:
        recap = add(revision, later)
        backfill_from_extraction(conn, "trca")
        summary = add(original, earlier)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute("""
            SELECT native_ref, count(*), count(award_amount)
            FROM agency_award WHERE native_ref IN (?,?) GROUP BY 1
        """, (summary + f"#{earlier}", recap + f"#{later}")))) == [(summary + f"#{earlier}", total, 0)]
        assert not conn.execute("SELECT 1 FROM agency_solicitation WHERE native_ref=?",
                                (recap + f"#{later}",)).fetchone()


def test_schedule_groups_reconcile_complete_matching_appointments():
    index = trca_annual.shared_rows()
    grouped = set()
    for group in DATA["shared"]["group"]:
        members = set()
        for doc, pos in group["positions"]:
            row = index[DATA["documents"][str(doc)][0]][pos]
            assert (doc, pos) not in grouped
            grouped.add((doc, pos))
            members.add(row.suppliers)
        assert len(members) == 1
        assert len(group["positions"]) >= 2
        if "ref" in group:
            assert group["title"] and group["evidence"]
            for doc, page in group["evidence"]:
                assert str(doc) in DATA["documents"] and page > 0


def test_combined_names_in_both_2020_packets_have_no_supplier_amount(conn):
    seed_buyers(conn)
    combined = dict(supplier_name="Aquafor Beech Ltd.; Geo Morphix Ltd.", amount_raw="$163,329.00")
    title = "Master Detailed Designs for City of Toronto Major Maintenance Projects"
    entry = dict(title=title, awards=[combined])
    packet = _pdf(conn, 7130, _office_claims(7130, [{}] * 164 + [entry]))
    before = conn.execute("SELECT result_json FROM extraction_cache").fetchone()[0]
    backfill_from_extraction(conn, "trca")
    assert sorted(map(tuple, conn.execute("""
        SELECT supplier_name_raw,award_amount FROM agency_award WHERE native_ref=?
    """, (packet + "#165",)))) == [("Aquafor Beech Ltd.", None), ("Geo Morphix Ltd.", None)]
    assert conn.execute("SELECT result_json FROM extraction_cache").fetchone()[0] == before
    original = _pdf(conn, 5571, [{}] * 26 + [_shared_row(5571, 27)])
    _pdf(conn, 7233, [{}] * 97 + [_shared_row(7233, 98)])
    _pdf(conn, 12377, _office_claims(12377, [{}] * 102 + [_shared_row(12377, 103)]))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute("""
            SELECT native_ref,count(*),count(award_amount) FROM agency_award
            WHERE supplier_name_raw LIKE '%Aquafor%' OR supplier_name_raw LIKE '%Morphix%' GROUP BY 1
        """))) == [(original + "#27", 2, 0)]
        assert conn.execute("SELECT count(*) FROM agency_solicitation WHERE native_ref=?", (packet + "#165",)).fetchone()[0] == 0


def test_semicolons_in_unreviewed_names_are_left_alone(conn):
    seed_buyers(conn)
    name = "An unrelated business; Services Ltd."
    _pdf(conn, 7130, _office_claims(7130, [{}] * 67 + [
        dict(title="Other services", awards=[dict(supplier_name=name, amount_raw="$4,000.00")]), {},
    ]))
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT award_amount FROM agency_award WHERE supplier_name_raw=?", (name,)).fetchone()[0] == "$4,000.00"


@pytest.mark.parametrize("first", [7130, 7233])
def test_all_reviewed_combined_cells_identify_one_set_of_suppliers_across_packets(conn, first):
    seed_buyers(conn)
    expected = {}
    for doc in (first, 7233 if first == 7130 else 7130):
        slots = {}
        for group in DATA["shared"]["joined"]:
            if doc not in {n for n, *_ in group["rows"]}:
                continue
            pos, page, title = next((i, page, title) for n, i, page, title in group["rows"] if n == doc)
            slots[pos] = _shared_row(doc, pos)
            assert page > 0 and slots[pos]["title"] == title
            assert len(slots[pos]["awards"]) == 1
            assert len(set(group["suppliers"])) == len(group["suppliers"]) > 1
            assert all(";" not in firm for firm in group["suppliers"])
            if doc == first or doc == 7130:
                url = DATA["documents"][str(doc)][0]
                key = group["claim"][0]
                expected[key] = [(url + f"#{pos}", firm) for firm in group["suppliers"]]
        contracts = [slots.get(i, {}) for i in range(1, max(slots) + 1)]
        _pdf(conn, doc, _office_claims(doc, contracts))
        backfill_from_extraction(conn, "trca")
        targets = {row for pairs in expected.values() for row in pairs}
        assert len(expected) == 12 and len(targets) == 54
        rows = conn.execute("""
            SELECT native_ref,supplier_name_raw,award_amount,award_date FROM agency_award
            WHERE native_ref LIKE '%DocumentId=7130#%' OR native_ref LIKE '%DocumentId=7233#%'
        """).fetchall()
        assert {(r[0], r[1]) for r in rows} == targets
        assert len(rows) == len(targets)
        assert all(not r[2] and not r[3] for r in rows)


@pytest.mark.parametrize("number, size", [("10020502", 4), ("10020448", 3), ("10020047", 5), ("10021054", 5)])
def test_combined_cells_retire_only_against_complete_numbered_awards(conn, number, size):
    buyer = seed_buyers(conn)["trca"]
    originals = _board(conn, buyer, number)
    for doc in (7130, 7233):
        _schedule(conn, number, doc)
    assert not _review(conn, buyer, originals[:-1]).repeated
    reviewed = _review(conn, buyer, originals)
    assert len(reviewed.repeated) == 2 * size
    assert all(";" not in name and amount is None for _, _, name, amount in reviewed.repeated)


def test_changed_joined_cell_must_be_reviewed_again(conn):
    seed_buyers(conn)
    row = _shared_row(7233, 97)
    row["awards"][0]["supplier_name"] += "; Unreviewed Ltd."
    _pdf(conn, 7233, [{}] * 96 + [row])
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="Changed TRCA shared schedule"):
        backfill_from_extraction(conn, "trca")
    assert conn.total_changes == before


def _single_appointments(conn, doc, *, extra=False, bad=None):
    rows = []
    for group in DATA["individual"]:
        for num, pos, _, raw, title, name, amount, date in group["rows"]:
            if doc == num and ((doc == 7130 and pos >= 73) or (doc == 7233 and pos >= 6)):
                entry = dict(title=title, reference=raw or None, decision_date=date or None,
                             awards=[dict(supplier_name=name, amount_raw=amount)])
                rows.append((pos, entry))
    assert len(rows) == 90
    slots = dict(rows)
    if extra:
        slots[6]["awards"].append(dict(supplier_name="Other supplier", amount_raw="$500.00"))
    if bad:
        bad(slots)
    contracts = [slots.get(i, {}) for i in range(1, max(slots) + 1)]
    return _pdf(conn, doc, _office_claims(doc, contracts))


@pytest.mark.parametrize("first", [7130, 7233])
def test_individual_costs_keep_the_price_and_the_original_source_when_both_copies_exist(conn, first):
    seed_buyers(conn)
    prior = _single_appointments(conn, first)
    backfill_from_extraction(conn, "trca")
    query = """SELECT id, native_ref, report_url, supplier_name_raw, award_amount FROM agency_award
               WHERE native_ref LIKE '%#%' ORDER BY id"""
    before = list(map(tuple, conn.execute(query)))
    assert len(before) == 90 and all(r[2] == prior and r[4] for r in before)
    _single_appointments(conn, 7233 if first == 7130 else 7130)
    backfill_from_extraction(conn, "trca")
    original = DATA["documents"]["7130"][0]
    after = list(map(tuple, conn.execute(query)))
    assert len(after) == 90 and all(r[2] == original and r[4] for r in after)
    assert (original+"#73", original, "Ambient Mechanical", "$42,009.44") in [row[1:] for row in after]
    if first == 7130:
        assert after == before
    backfill_from_extraction(conn, "trca")
    assert list(map(tuple, conn.execute(query))) == after
    assert conn.execute("SELECT count(*) FROM agency_solicitation WHERE native_ref LIKE '%#%'").fetchone()[0] == 90


@pytest.mark.parametrize("first", [7130, 7233])
def test_pending_copy_protects_original_costs_without_consuming_other_names(conn, first):
    seed_buyers(conn)
    prior = _single_appointments(conn, first, extra=first == 7233)
    backfill_from_extraction(conn, "trca")
    second = 7233 if first == 7130 else 7130
    _single_appointments(conn, second, extra=second == 7233)
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (prior,))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        rows = list(conn.execute(
            "SELECT report_url,supplier_name_raw,award_amount FROM agency_award WHERE native_ref LIKE '%#%'"))
        assert len(rows) == 91
        assert sum(r[0] == prior and r[1] != "Other supplier" for r in rows) == 90
        assert [r[2] for r in rows if r[1] == "Other supplier"] == ["$500.00"]
    conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (DATA["documents"][str(first)][1], prior))
    backfill_from_extraction(conn, "trca")
    rows = list(conn.execute(
        "SELECT supplier_name_raw,award_amount FROM agency_award WHERE report_url=?", (DATA["documents"]["7233"][0],)))
    assert list(map(tuple, rows)) == [("Other supplier", "$500.00")]


@pytest.mark.parametrize("bad", [
    lambda slots: slots[7].update(title="Other work"),
    lambda slots: slots[6]["awards"][0].update(amount_raw="$42,009.00"),
    lambda slots: slots[6]["awards"][0].update(lot="Other"),
    lambda slots: slots.update({1: slots.pop(7)}),
])
def test_repeated_individual_costs_require_the_exact_cache_claim(conn, bad):
    seed_buyers(conn)
    _single_appointments(conn, 7130)
    _single_appointments(conn, 7233, bad=bad)
    before = conn.total_changes
    with pytest.raises(RuntimeError, match="schedule"):
        backfill_from_extraction(conn, "trca")
    assert conn.total_changes == before


def test_individual_cost_groups_do_not_reuse_a_shared_position():
    occupied = {(url, pos) for url, rows in trca_annual.shared_rows().items() for pos in rows}
    pairings = set()
    for group in DATA["individual"]:
        assert len(group["rows"]) >= 2 or (group.get("receipt_only") and group["rows"][0][-1])
        packet = {}
        for doc, slot, page, raw, title, name, price, date in group["rows"]:
            url, digest, kind = DATA["documents"][str(doc)]
            assert (url, slot) not in occupied
            occupied.add((url, slot))
            assert slot > 0 and page > 0 and title and name and price
            assert kind == "agency_board" and len(digest) == 64
            packet[doc] = (slot, page, name, price)
        if 7130 in packet and 7233 in packet:
            a, b, name, price = packet[7130]
            assert packet[7233] == (a - 67, b + 161, name, price)
            pairings.add(a)
    assert pairings == set(range(73, 175)) - set(range(161, 168)) - {169, 170, 171, 172, 173}


def _individual(conn, doc, slot, *, copy=None, mutate=None):
    key = [doc, slot]
    group, = [g for g in DATA["individual"] if any(r[:2] == key for r in g["rows"])]
    row, = [r for r in group["rows"] if r[:2] == key]
    _, _, _, raw, title, name, amount, date = row
    entry = dict(reference=raw or None, title=title, decision_date=date or None,
                 awards=[dict(supplier_name=name, amount_raw=amount)])
    if group.get("cost_as_bid") == key:
        entry["bids"] = [dict(supplier_name=name, amount_raw=amount, amount_basis="net_of_taxes",
                              rank=1, status="compliant")]
    if mutate:
        mutate(entry)
    size = max(slot, 2, max((n for n, *_ in trca_office._REVISIONS.get(doc, ())), default=0))
    contracts = _office_claims(doc, [{} for _ in range(size)])
    contracts[slot - 1] = entry
    url = _pdf(conn, doc, contracts)
    if copy:
        conn.execute("UPDATE background_pdf SET url=? WHERE url=?", (copy, url))
    return copy or url


@pytest.mark.parametrize("order", [(5714, 5571), (5571, 5714)])
def test_2019_summary_attests_an_awarded_bidder_but_no_bid_amount_or_meeting_date(conn, order):
    seed_buyers(conn)
    urls = {doc: _individual(conn, doc, 3) for doc in order}
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute("""
            SELECT a.native_ref, a.report_url, a.award_date, a.award_amount,
                   b.bidder_name_raw, b.bid_price, b.bid_price_numeric, b.status
            FROM agency_award a JOIN agency_bid b USING(buyer_id, native_ref)
        """))) == [("WILEY BRIDGE", urls[5714], None, "$36,325.00", "AMTEC Engineering Ltd.", None, None,
                    "not_stated")]
        assert conn.execute("SELECT count(*) FROM agency_solicitation").fetchone()[0] == 1
    cached = db.get_extraction(conn, DATA["documents"]["5714"][1], EXTRACTOR_VERSION)
    assert json.loads(cached)["contracts"][2]["bids"][0]["amount_raw"] == "$36,325.00"


@pytest.mark.parametrize("change", [
    lambda c: c["bids"][0].update(amount_raw="$37,000.00"),
    lambda c: c["bids"][0].update(status="non_compliant"),
    lambda c: c["bids"].append(dict(supplier_name="Independent proposal")),
])
def test_later_bid_evidence_needs_review_before_price_correction(conn, change):
    seed_buyers(conn)
    _individual(conn, 5714, 3, mutate=change)
    with pytest.raises(RuntimeError, match="schedule"):
        backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT count(*) FROM agency_bid").fetchone()[0] == 0


def test_2020_summary_receipt_is_not_the_day_a_contract_was_awarded(conn):
    seed_buyers(conn)
    _individual(conn, 7233, 5)
    backfill_from_extraction(conn, "trca")
    assert list(map(tuple, conn.execute(
        "SELECT supplier_name_raw, award_amount, award_date FROM agency_award"
    ))) == [("A.W. Hooker Associates Ltd.", "$24,930.00", None)]


@pytest.mark.parametrize("original_available", [True, False])
def test_revision_uses_precise_price_and_accepts_either_2023_copy(conn, original_available):
    seed_buyers(conn)
    second = trca_annual.SCHEDULES[1][1]
    packet = _individual(conn, 16646, 11, copy=second)
    _individual(conn, 12377, 48)
    source = _individual(conn, 14223, 10) if original_available else packet
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        claims = list(map(tuple, conn.execute("SELECT report_url, award_amount_numeric FROM agency_award")))
        assert claims == [(source, 93173.75)]


@pytest.mark.parametrize("first,second", [((5571, 26), (7130, 168)), ((7130, 168), (5571, 26))])
def test_pending_diesel_schedule_matches_the_printed_name_variant(conn, first, second):
    seed_buyers(conn)
    initial = _individual(conn, *first)
    backfill_from_extraction(conn, "trca")
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (initial,))
    _individual(conn, *second)
    backfill_from_extraction(conn, "trca")
    assert list(map(tuple, conn.execute("SELECT report_url,award_amount FROM agency_award"))) == [
        (initial, "$134,498.00")]
    conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (DATA["documents"][str(first[0])][1], initial))
    backfill_from_extraction(conn, "trca")
    assert list(map(tuple, conn.execute("SELECT supplier_name_raw,award_amount FROM agency_award"))) == [
        ("Alpha Oil", "$134,498.00")]


def test_purchases_use_entire_existing_individual_groups():
    claimed = set()
    for item in DATA["purchase"]:
        for doc, slot, pages, raw, title, claims in trca_costs.schedules(item):
            assert pages and title and claims
            for name, cost in claims:
                key = (doc, slot, name, cost)
                assert key not in claimed
                claimed.add(key)
    assert {(n, i) for n, i, *_ in trca_costs.schedules(PURCHASES["10009279"])} == {
        (7130, 80), (7233, 13), (12377, 74),
    }


@pytest.mark.parametrize("n,i", [(7130, 80), (7233, 13), (12377, 74)])
def test_only_the_exact_numbered_approval_replaces_a_later_summary(conn, n, i):
    from dataclasses import replace

    buyer = seed_buyers(conn)["trca"]
    url = _individual(conn, n, i)
    original, = _board(conn, buyer, "10009279")
    assert original.report_url == DATA["documents"]["4940"][0]
    for changes in ({"award_amount": "$2,977,001.00"}, {"award_date": "2019-07-27"},
                    {"supplier_name_raw": "Bronte Construction"}, {"native_ref": "10009280"}):
        assert not _review(conn, buyer, [replace(original, **changes)]).repeated
    key, = _review(conn, buyer, [original]).repeated
    assert key[1] == url


def test_summary_winner_requires_existing_numbered_bid_before_suppression(conn):
    from toronto_bids.models import AgencyBid

    buyer = seed_buyers(conn)["trca"]
    url = _individual(conn, 5714, 9)
    original, = _board(conn, buyer, "10020114")
    alias = normalize_agency_reference("trca", "TRCA New Administrative Office Building")
    recap = AgencyAward(buyer, alias, "Bouygues Energies & Services", "$386,410.79",
                        report_url=url, source="trca_board")
    observation = AgencyBid(buyer, alias, recap.supplier_name_raw, report_url=url,
                            status="not_stated", source="trca_board")
    approved = AgencyBid(buyer, original.native_ref, original.supplier_name_raw,
                         report_url="original", status="not_stated", source="trca_board")
    for proof in ([], [approved]):
        review = _review(conn, buyer, [original, recap])
        bids, awards = [observation, *proof], [original, recap]
        review.filter_rows([], bids, awards)
        assert awards == [original]
        assert bids == (proof or [observation])


def test_port_union_recap_keeps_the_other_two_stone_sizes(conn):
    buyer = seed_buyers(conn)["trca"]
    refs = ["10037003", "10037000", "10037001"]
    originals = [_board(conn, buyer, ref)[0] for ref in refs]
    positions = [next(s for s in PURCHASES[ref]["schedules"] if s[0] == 14383) for ref in refs]
    _, _, _, raw, title, _ = positions[0]
    claims = [dict(supplier_name=entry[5][0][0], amount_raw=entry[5][0][1]) for entry in positions]
    url = _pdf(conn, 14383, [{}] * 9 + [dict(title=title, reference=raw, awards=claims)])
    alias = normalize_agency_reference("trca", raw)
    recaps = [AgencyAward(buyer, alias, c["supplier_name"], c["amount_raw"],
                           report_url=url, source="trca_board") for c in claims]
    for i in range(4):
        awards = originals[:i] + recaps
        _review(conn, buyer, awards).filter_rows([], [], awards)
        assert awards == originals[:i] + recaps[i:]


@pytest.mark.parametrize("document,day", [(8700, "2022-03-25"), (14222, None)])
def test_claireville_revision_needs_the_date_supported_by_the_selected_source(conn, document, day):
    buyer = seed_buyers(conn)["trca"]
    url = _pdf(conn, document)
    _schedule(conn, "10033033", 14223)

    def award(date):
        return AgencyAward(buyer, "10033033", "A. vanEgmond Construction (2005) Ltd", "$1,350,665",
                           source="trca_board", report_url=url, award_date=date)

    assert not _review(conn, buyer, [award(None if day else "2022-03-25")]).repeated
    assert len(_review(conn, buyer, [award(day)]).repeated) == 1


@pytest.mark.parametrize("packet_first", [True, False])
def test_two_flood_projects_in_the_minutes_reprint_keep_each_independent_appointment(conn, packet_first):
    seed_buyers(conn)

    def minutes():
        def companion(entry):
            entry["awards"].insert(0, dict(supplier_name="Morrison Hershfield Limited", amount_raw="$1,716,000.00"))

        return _individual(conn, 14383, 14, mutate=companion)

    def revision():
        return _individual(conn, 14223, 46)

    first, second = (minutes, revision) if packet_first else (revision, minutes)
    source = first()
    backfill_from_extraction(conn, "trca")
    original = conn.execute(
        "SELECT id FROM agency_award WHERE supplier_name_raw='Dillon Consulting Limited'"
    ).fetchone()[0]
    second()
    conn.execute("UPDATE background_pdf SET sha256='pending' WHERE url=?", (source,))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute("""
            SELECT id, report_url, award_amount_numeric FROM agency_award
            WHERE supplier_name_raw='Dillon Consulting Limited'
        """))) == [(original, source, 24880)]
    doc = "14383" if packet_first else "14223"
    conn.execute("UPDATE background_pdf SET sha256=? WHERE url=?", (DATA["documents"][doc][1], source))
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute("""
            SELECT supplier_name_raw, award_amount_numeric, report_url FROM agency_award ORDER BY supplier_name_raw
        """))) == [
            ("Dillon Consulting Limited", 24880, DATA["documents"]["14223"][0]),
            ("Morrison Hershfield Limited", 1716000, DATA["documents"]["14383"][0]),
        ]


def test_highland_creek_keeps_its_first_complete_report_and_retires_only_the_reprint(conn):
    seed_buyers(conn)
    packet = _individual(conn, 14383, 15)
    backfill_from_extraction(conn, "trca")
    assert conn.execute("SELECT report_url FROM agency_award").fetchone()[0] == packet
    first = _individual(conn, 5571, 13)
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert list(map(tuple, conn.execute("""
            SELECT a.report_url, a.award_amount_numeric, s.native_ref FROM agency_award a
            JOIN agency_solicitation s USING(buyer_id,native_ref)
        """))) == [(first, 367158, first + "#13")]
        assert conn.execute("SELECT count(*) FROM agency_solicitation").fetchone()[0] == 1


def test_office_and_paper_have_two_firms_each_with_separate_shared_costs(conn):
    seed_buyers(conn)
    # Page 27 lacks the separator that is visible in the next row on page 28.
    together = "Staples Advantage Canada Grand and Toy Ltd."
    supplies = dict(title="Office Supplies — Supply and delivery of office supplies", declared_submissions=2,
                    awards=[dict(supplier_name=together, amount_raw="$76,000.00")])
    unrelated = dict(title="Unrelated heading", awards=supplies["awards"])
    url = _pdf(conn, 7129, [unrelated] + [{}] * 48 + [supplies, _shared_row(7129, 51)])
    for _ in range(2):
        backfill_from_extraction(conn, "trca")
        assert sorted(map(tuple, conn.execute("""
            SELECT native_ref, supplier_name_raw, award_amount FROM agency_award WHERE native_ref IN (?,?)
        """, (url + "#50", url + "#51")))) == [
            (url + suffix, name, None) for suffix in ("#50", "#51")
            for name in ("Grand and Toy Ltd.", "Staples Advantage Canada")
        ]
        assert tuple(conn.execute("""
            SELECT supplier_name_raw, award_amount FROM agency_award WHERE native_ref=?
        """, (url + "#1",)).fetchone()) == (together, "$76,000.00")
        assert not conn.execute("SELECT 1 FROM agency_bid").fetchone()


@pytest.mark.parametrize("field,value", [
    ("supplier_name", "A Different Company"), ("amount_raw", "$75,000.00"),
])
def test_changed_office_cell_requires_new_review(conn, field, value):
    seed_buyers(conn)
    supplies = dict(title="Office Supplies — Supply and delivery of office supplies", declared_submissions=2,
                    awards=[dict(supplier_name="Staples Advantage Canada Grand and Toy Ltd.", amount_raw="$76,000.00")])
    supplies["awards"][0][field] = value
    _pdf(conn, 7129, [{}] * 49 + [supplies])
    with pytest.raises(RuntimeError, match="Changed TRCA shared schedule"):
        backfill_from_extraction(conn, "trca")
    assert not conn.execute("SELECT 1 FROM agency_award").fetchone()

"""Unresolved submissions stay visible even when several URLs share an extraction."""
import importlib.util
import json
from pathlib import Path

import pytest

from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.qualification import count_discrepancy_report, digest
from toronto_bids.store.db import mark_extracted

SCRIPT = Path(__file__).resolve().parents[2] / "docs/research/verify-count-holds.py"
spec = importlib.util.spec_from_file_location("verify_count_holds", SCRIPT)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)

URL = "https://example.com/report.pdf"
COPY = "https://example.com/copy.pdf"
MINUTES = "https://tpsb.ca/minutes.pdf"
SLICE = MINUTES + "#page=12"


@pytest.fixture
def records(conn):
    result = {"contracts": [{}, {"reference": "One", "title": "Paper", "declared_submissions": 2}]}
    mark_extracted(conn, "a"*64, EXTRACTOR_VERSION, result_json=json.dumps(result))
    conn.executemany("INSERT INTO background_pdf(url,sha256,text) VALUES (?,?,?)", [
        (URL, "a"*64, "Start\fTwo\n  received"), (COPY, "a"*64, "Start\fTwo\n  received"),
        (MINUTES, "b"*64, "Annual minutes"), (SLICE, "c"*64, "For  Paper"),
    ])
    report = count_discrepancy_report(conn)
    hold = {"review_key": report["findings"][0]["review_key"], "contract_index": 1,
            "organization": "Buyer", "review_group": "Count", "reason": "Only the total is given.",
            "source": [1], "related": {SLICE: {"supporting": [1]}}}
    book = {
        URL: {"pdf_sha256": "a"*64, "aliases": [COPY], "holds": [hold],
              "passages": [[2, 0, 12, digest(b"Two received")]]},
        SLICE: {"pdf_sha256": "b"*64, "passages": [[12, 4, 5, digest(b"Paper")]]},
    }
    return book, report


def test_repeated_url_gives_one_review_with_original_position_and_physical_pages(conn, records):
    rows, proofs = audit.verify(conn, *records)
    row, = rows
    assert row["alias_urls"] == COPY
    assert row["position"] == "2" and row["title"] == "Paper" and row["status"] == "hold"
    assert row["evidence_pages"] == "2" and row["related_sources"] == SLICE + " pp. 12"
    assert proofs["b"*64]["passages"] == [(12, "Paper")]
    assert count_discrepancy_report(conn) == records[1]


@pytest.mark.parametrize("failure", [
    "missing", "duplicate", "wrong key", "contract", "alias", "parent", "slice", "reason",
    "offset", "page", "hash", "pointer", "missing context", "alias text", "resolved",
])
def test_reject_incomplete_or_misdirected_register(conn, records, failure):
    book, report = records
    source = book[URL]
    case, = source["holds"]
    if failure == "missing":
        source["holds"].clear()
    elif failure == "duplicate":
        source["holds"].append(case)
    elif failure == "wrong key":
        case["review_key"] = "0"*64
    elif failure == "contract":
        case["contract_index"] = 0
    elif failure == "alias":
        source["aliases"] = []
    elif failure == "parent":
        book[SLICE]["pdf_sha256"] = "c"*64
    elif failure == "slice":
        book[SLICE]["passages"][0][0] = 1
    elif failure == "reason":
        case["reason"] = "  "
    elif failure == "offset":
        source["passages"][0][1] = -1
    elif failure == "page":
        source["passages"][0][0] = 0
    elif failure == "hash":
        source["passages"][0][3] = "0"*64
    elif failure == "pointer":
        case["source"] = [0]
    elif failure == "missing context":
        case["related"] = {}
    elif failure == "alias text":
        conn.execute("UPDATE background_pdf SET text='Different' WHERE url=?", (COPY,))
    elif failure == "resolved":
        report["findings"][0]["resolved"] = True
    with pytest.raises(ValueError):
        audit.verify(conn, book, report)


def test_spreadsheet_cells_treat_possible_formulas_as_text():
    for value in ("=1", "\t-1", "\u200b +1", "＠example", "\ufeff=1", " \n＝1"):
        assert audit.cell(value).startswith("'")
    assert audit.cell("One\n two") == "One two"
    assert audit.cell(None) == ""


def test_pdf_must_match_bytes_page_and_raster(tmp_path, monkeypatch):
    path = tmp_path / "a.pdf"
    path.write_bytes(b"source")
    data = {"passages": [(2, "Two received")], "images": {2: digest(b"PNG")}}
    def fake(args, **kwargs):
        if args[0] == "pdftoppm":
            assert args[args.index("-f")+1] == args[args.index("-l")+1] == "2"
            return b"PNG"
        return b"Two received\fSeparate\f" if "-layout" in args else b"Start\fTwo received\f"
    monkeypatch.setattr(audit.subprocess, "check_output", fake)
    assert audit.physical(path, digest(b"source"), data) == 2
    with pytest.raises(ValueError, match="digest"):
        audit.physical(path, "0"*64, data)
    with pytest.raises(ValueError, match="raster"):
        audit.physical(path, digest(b"source"), dict(data, images={2: digest(b"wrong")}))
    with pytest.raises(ValueError, match="passage"):
        audit.physical(path, digest(b"source"), dict(data, passages=[(2, "Separate Two")]))


def test_pinned_count_queue_has_no_decisions_or_embedded_passages():
    book = audit.register()
    holds = [row for info in book.values() for row in info.get("holds", [])]
    assert len(holds) == len({r["review_key"] for r in holds}) == 1080
    assert all("disposition" not in row and "resolved" not in row for row in holds)
    assert sum(len(v.get("passages", [])) for v in book.values()) == 2856
    assert sum(len(v.get("images", {})) for v in book.values()) == 23


def test_committee_and_police_counts_stay_with_their_original_holds():
    files = [SCRIPT.with_name(f"runtime-count-reviews-2026-12-{d}.json") for d in (17, 18, 22, 23)]
    earlier = audit.load_count_reviews(files[:-1])
    reviews = audit.load_count_reviews(files[-1:])
    book = audit.register()
    holds = {row["review_key"]: (url, row["contract_index"], document["pdf_sha256"])
             for url, document in book.items() for row in document.get("holds", [])}
    assert len(reviews) == 14 and reviews.keys().isdisjoint(earlier)
    for key, review in reviews.items():
        assert holds[key] == (review["url"], review["contract_index"],
                              review.get("minutes_pdf_sha256", review["document_sha256"]))
        assert review["scope"] and review["reason"]
        assert len(review["evidence"]) == len(review["evidence_pages"]) > 0
        if "minutes_pdf_sha256" in review:
            assert review["disposition"] == "unpublished_bidders"
            assert review["flag"] == dict(reference="RFS #2016-04", declared=25, actual=0, delta=-25)
            assert all(p == local + 204 for p, local in zip(review["minutes_pdf_pages"],
                                                            review["evidence_pages"], strict=True))
        else:
            assert review["disposition"] == "published_subset"
            names = review.get("named_bidders") or [review["named_bidder"]]
            assert len(names) == review["flag"]["actual"] < review["flag"]["declared"]
            assert all(any(name in line for line in review["evidence"]) for name in names)
    assert audit.inventory(book, earlier | reviews) == audit.inventory(book, earlier)


def test_legacy_source_pages_cover_only_the_five_preexisting_decisions_and_keep_scores():
    module = SCRIPT.with_name("verify-count-pages.py")
    spec = importlib.util.spec_from_file_location("verify_legacy_pages", module)
    checker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checker)
    path = SCRIPT.with_name("runtime-count-reviews-2026-12-17.json")
    frozen = json.loads(path.read_text(encoding="utf-8"))
    coordinates = checker.legacy_pages(frozen)
    assert len(coordinates) == 5
    assert set(coordinates) == {k for k, r in frozen.items() if "evidence_pages" not in r}
    assert len({r["document_sha256"] for r in coordinates.values()}) == 3
    assert frozen == json.loads(path.read_text(encoding="utf-8"))
    for key, r in coordinates.items():
        assert r["evidence"][:len(frozen[key]["evidence"])] == frozen[key]["evidence"]
        assert len(r["evidence_pages"]) == len(r["evidence"])
    frozen.pop(next(iter(coordinates)))
    with pytest.raises(ValueError):
        checker.legacy_pages(frozen)


def test_joint_inventory_includes_legacy_and_companion_sources_once_by_original_digest():
    decisions = audit.load_count_reviews([SCRIPT.with_name(f"runtime-count-reviews-2026-12-{d}.json")
                                           for d in (17, 18)])
    files = audit.inventory(audit.register(), decisions)
    assert len(files) == 657
    assert all("#page=" not in u for links in files.values() for u in links)
    assert any(len(links) == 2 and any("16696" in u for u in links) for links in files.values())
    assert any("backgroundfile-52208.pdf" in u for links in files.values() for u in links)
    assert all(links == sorted(set(links)) for links in files.values())


def test_supplemental_review_keeps_a_key_until_all_identical_url_warnings_resolve(conn, records):
    rows, _ = audit.verify(conn, *records)
    report = count_discrepancy_report(conn)
    first, second = report["findings"]
    assert audit.remaining(rows, records[1], report) == rows
    first["resolved"] = True
    report["unresolved"] = 1
    assert audit.remaining(rows, records[1], report) == rows
    second["resolved"] = True
    report["unresolved"] = 0
    assert audit.remaining(rows, records[1], report) == []


@pytest.mark.parametrize("problem", ["extra", "missing", "malformed", "unused", "duplicate", "url", "total"])
def test_supplemental_review_cannot_hide_lost_or_new_flags(conn, records, problem):
    rows, _ = audit.verify(conn, *records)
    report = count_discrepancy_report(conn)
    first = report["findings"][0]
    if problem == "extra":
        report["findings"].append(dict(first, review_key="d"*64))
        report["unresolved"] += 1
    if problem == "missing":
        report["findings"].pop()
        report["unresolved"] -= 1
    if problem == "malformed":
        report["malformed"].append({"url": URL})
    if problem == "unused":
        report["unused_review_keys"].append("d"*64)
    if problem == "duplicate":
        report["findings"][1] = first
    if problem == "url":
        first["url"] = "https://example.com/another.pdf"
    if problem == "total":
        report["unresolved"] = 0
    with pytest.raises(ValueError):
        audit.remaining(rows, records[1], report)


def test_housing_sites_check_the_public_pages_without_replacing_any_prior_decision():
    previous = audit.load_count_reviews([SCRIPT.with_name(f"runtime-count-reviews-2026-12-{d}.json")
                                         for d in (17, 18, 22)]) | audit.housing_reviews()
    sites = audit.site_reviews()
    assert len(sites) == 26 and sites.keys().isdisjoint(previous)
    book = audit.register()
    holds = {r["review_key"]: (url, r["contract_index"])
             for url, entry in book.items() for r in entry.get("holds", [])
             if r["organization"] == "Toronto Community Housing"}
    assert all(holds[key] == (s["url"], s["contract_index"]) for key, s in sites.items())
    pairs = [s["vendor_rows"] for s in sites.values() if "vendor_rows" in s]
    assert len(pairs) == 7 and all(len(rows) == 2 for rows in pairs)
    assert sum(a["named_bidder"] == b["named_bidder"] for a, b in pairs) == 2
    proofs = {}
    audit.add_housing_pages(proofs, sites)
    assert len(proofs) == 9 and sum(len(p["passages"]) for p in proofs.values()) == 123
    assert audit.inventory(book, previous | sites) == audit.inventory(book, previous)


def test_housing_supplement_covers_only_open_positions_and_checks_companion_pages():
    earlier = audit.load_count_reviews([SCRIPT.with_name(f"runtime-count-reviews-2026-12-{d}.json")
                                        for d in (17, 18, 22)])
    inventory = audit.register()
    holds = {row["review_key"]: (url, row["contract_index"])
             for url, document in inventory.items() for row in document.get("holds", [])
             if row["organization"] == "Toronto Community Housing"}
    proofs = {}
    reviewed = audit.housing_reviews()
    audit.add_housing_pages(proofs, reviewed)
    assert len(reviewed) == 40 and reviewed.keys().isdisjoint(earlier)
    assert sum("vendor_column" in item for item in reviewed.values()) == 38
    for key, review in reviewed.items():
        assert holds[key] == (review["url"], review["contract_index"])
        assert review["disposition"] == "published_subset" and review["flag"]["actual"] == 1
        assert review["named_bidder"] and review["scope"] and review["reason"]
        for source in (review, review.get("supporting_report")):
            if source:
                pages = proofs[source["document_sha256"]]["passages"]
                quotes = zip(source["evidence_pages"], source["evidence"], strict=True)
                assert all((page, " ".join(text.split())) in pages for page, text in quotes)
    assert len(proofs) == 7 and sum(len(d["passages"]) for d in proofs.values()) == 136
    before = audit.inventory(inventory, earlier)
    after = audit.inventory(inventory, earlier | reviewed)
    extra, = after.keys() - before.keys()
    assert extra in proofs and "lga_change_order" in after[extra][0]


def test_december_supplement_covers_only_bound_holds_without_replacing_earlier_decisions():
    earlier = audit.load_count_reviews([SCRIPT.with_name(f"runtime-count-reviews-2026-12-{d}.json")
                                        for d in (17, 18)])
    inventory = audit.register()
    holds = {row["review_key"]: (url, row["contract_index"])
             for url, document in inventory.items() for row in document.get("holds", [])}
    reviewed = audit.supplement()
    assert len(reviewed) == 52
    assert reviewed.keys().isdisjoint(earlier)
    for key, item in reviewed.items():
        assert holds[key] == (item["url"], item["contract_index"])
        assert item["disposition"] in {"published_subset", "combined_submissions"}
        assert len(item["evidence"]) == len(item["evidence_pages"]) > 0
        assert item["document_sha256"] and item["text_sha256"] and item["response_sha256"]
        assert item["scope"] and item["reason"]
    assert audit.inventory(inventory, earlier | reviewed) == audit.inventory(inventory, earlier)


@pytest.fixture
def committee(conn):
    text = ["Call No.: RFQ 123", "Recommended Bidder: @Example Ltd.", "Number of Bids: Two (2)"]
    sha = "a"*64
    result = {"contracts": [{"reference": "RFQ 123", "declared_submissions": 2, "stage": "single_stage",
                             "bids": [], "awards": [{"supplier_name": "Other"}]}]}
    mark_extracted(conn, sha, EXTRACTOR_VERSION, result_json=json.dumps(result))
    conn.execute("INSERT INTO background_pdf(url,sha256,text) VALUES (?,?,?)", (URL, sha, "\f".join(text)))
    report = count_discrepancy_report(conn)
    key = report["findings"][0]["review_key"]
    hold = dict(review_key=key, contract_index=0, organization="Bid Committee", review_group="empty bidder list",
                reason="Bids missing", source_detail="Appendix 4", source=[1, 2, 3])
    book = {URL: dict(pdf_sha256=sha, holds=[hold],
                      passages=[[i, 0, len(s), digest(s.encode())] for i, s in enumerate(text, 1)])}
    review = dict(position=1, appendix=4, declared=2, stage="single_stage", reference="RFQ 123", count=[3],
                  labels=[["@Example Ltd.", "bidder", [2]]])
    notes = {URL: dict(pdf_sha256=sha, reviews={key: review})}
    rows, proofs = audit.verify(conn, book, report)
    return book, rows, proofs, notes


def test_committee_evidence_preserves_the_open_warning_and_escapes_spreadsheet_names(conn, committee):
    book, rows, proofs, notes = committee
    before = count_discrepancy_report(conn)
    record, = audit.committee_rows(conn, book, rows, proofs, notes)
    assert record["status"] == "hold" and record["review_key"] == rows[0]["review_key"]
    assert record["position"] == "1" and record["source_detail"] == "Appendix 4"
    assert record["participant"] == "'@Example Ltd." and record["role"] == "bidder"
    assert record["participant_pages"] == "2" and record["count_pages"] == "3"
    assert record["printed_count"] == "Number of Bids: Two (2)"
    assert record["declared"] == "2" and record["cached_bid_rows"] == "0"
    assert record["review"] == "partial" and record["cache_stage"] == "single_stage"
    assert record["names_in_call"] == "1"
    assert before == count_discrepancy_report(conn) and before["unresolved"] == 1


@pytest.mark.parametrize("change", [
    "missing", "foreign URL", "wrong key", "PDF", "moved", "appendix", "count", "position", "stage",
    "reference", "other recipient", "other role", "wrong heading", "wrong passage", "wrong count",
    "unbound text", "no labels", "extra name", "duplicate name", "cached bids", "missing bids",
    "duplicate passage", "boolean passage", "unreviewed rule", "closed",
])
def test_committee_queue_rejects_stale_or_unbound_attributions(conn, committee, change):
    book, rows, proofs, notes = committee
    group = notes[URL]
    key = rows[0]["review_key"]
    item = group["reviews"][key]
    name = item["labels"][0]
    if change == "missing":
        notes.clear()
    elif change == "foreign URL":
        notes[COPY] = notes.pop(URL)
    elif change == "wrong key":
        group["reviews"]["0"*64] = group["reviews"].pop(key)
    elif change == "PDF":
        group["pdf_sha256"] = "d"*64
    elif change == "moved":
        rows[0]["source_url"] = COPY
    elif change == "appendix":
        item["appendix"] = 1
    elif change == "count":
        item["declared"] = 1
    elif change == "position":
        item["position"] = 4
    elif change == "stage":
        item["stage"] = "prequalification_then_tender"
    elif change == "reference":
        item["reference"] = "RFP 123"
    elif change == "other recipient":
        name[0] = "Other"
    elif change == "other role":
        name[1] = "proponent"
    elif change == "wrong heading":
        name[1] = "awardee"
    elif change == "wrong passage":
        name[2] = [1]
    elif change == "wrong count":
        item["count"] = [2]
    elif change == "unbound text":
        book[URL]["holds"][0]["source"].remove(2)
    elif change == "no labels":
        item["labels"] = []
    elif change == "extra name":
        item["labels"].append(["Never listed", "bidder", [2]])
    elif change == "duplicate name":
        item["labels"].append(name)
    elif change in ("cached bids", "missing bids"):
        result = json.loads(conn.execute("SELECT result_json FROM extraction_cache").fetchone()[0])
        if change == "cached bids":
            result["contracts"][0]["bids"] = [{"supplier_name": "Already there"}]
        else:
            result["contracts"][0].pop("bids")
        conn.execute("UPDATE extraction_cache SET result_json=?", (json.dumps(result),))
    elif change == "duplicate passage":
        name[2] = [2, 2]
    elif change == "boolean passage":
        name[2] = [True, 2]
    elif change == "unreviewed rule":
        name[1] = "allocation"
    elif change == "closed":
        rows[0]["status"] = "resolved"
    with pytest.raises(ValueError):
        audit.committee_rows(conn, book, rows, proofs, notes)


def test_supplemental_allocation_rule_must_be_verified_on_its_page(conn, committee):
    book, rows, proofs, notes = committee
    rule = "The awards are to the low bidders meeting specifications in each category."
    conn.execute("UPDATE background_pdf SET text=text || ?", ("\f" + rule,))
    group = notes[URL]
    item = group["reviews"][rows[0]["review_key"]]
    item["labels"][0] = ["@Example Ltd.", "allocation", [2, 4]]
    item["passages"] = [[4, 0, len(rule), digest(rule.encode())]]
    record, = audit.committee_rows(conn, book, rows, proofs, notes)
    assert record["participant_pages"] == "2, 4" and record["participant_passages"] == "2, 4"
    assert proofs["a"*64]["passages"][-1] == (4, rule)
    assert audit.committee_rows(conn, book, rows, proofs, notes) == [record]
    assert len(proofs["a"*64]["passages"]) == 4
    item["passages"][0][0] = 3
    with pytest.raises(ValueError, match="Changed passage"):
        audit.committee_rows(conn, book, rows, proofs, notes)


def test_conflict_requires_an_explanation_and_keeps_the_hold_unallocated(conn, committee):
    book, rows, proofs, notes = committee
    item = notes[URL]["reviews"][rows[0]["review_key"]]
    item.update(conflict=[2, 3], labels=[])
    record, = audit.committee_rows(conn, book, rows, proofs, notes)
    assert record["review"] == "conflict" and record["participant"] == record["role"] == ""
    assert record["names_in_call"] == "" and record["status"] == "hold"
    item["labels"] = [["@Example Ltd.", "bidder", [2]]]
    with pytest.raises(ValueError):
        audit.committee_rows(conn, book, rows, proofs, notes)


def test_pinned_committee_notes_cover_only_existing_empty_calls():
    book, notes = audit.register(), audit.committee_notes()
    expected = {h["review_key"] for b in book.values() for h in b.get("holds", [])
                if h["organization"] == "Bid Committee" and h["review_group"] == "empty bidder list"}
    found = {k for g in notes.values() for k in g["reviews"]}
    assert len(notes) == 37 and found == expected and len(found) == 229
    assert sum(len(r["labels"]) for g in notes.values() for r in g["reviews"].values()) == 256
    assert not found.intersection(audit.supplement())
    assert sum(len(r.get("passages", [])) for g in notes.values() for r in g["reviews"].values()) == 2


def test_committee_export_needs_the_correct_release(monkeypatch, tmp_path, capsys):
    out = tmp_path / "open.csv"
    monkeypatch.setattr("sys.argv", [str(SCRIPT), str(tmp_path / "bids.sqlite"), "--committee-csv", str(out)])
    with pytest.raises(SystemExit):
        audit.main()
    assert "--committee-csv requires --through 2026-12-22" in capsys.readouterr().err
    assert not out.exists()


def test_committee_proof_cannot_use_the_generic_selection_statement(conn, committee):
    book, rows, proofs, notes = committee
    shared = "The firm recommended for award is the lowest bidder meeting specifications"
    proofs["a"*64]["passages"].append((4, shared))
    book[URL]["passages"].append([4, 0, len(shared), digest(shared.encode())])
    book[URL]["holds"][0]["source"].append(4)
    item = notes[URL]["reviews"][rows[0]["review_key"]]
    item["labels"] = [["@Example Ltd.", "allocation", [2, 4]]]
    with pytest.raises(ValueError, match="selection"):
        audit.committee_rows(conn, book, rows, proofs, notes)


@pytest.mark.parametrize("problem", ["overflow", "mixed heading", "empty count", "false continuation"])
def test_avoid_promoting_overflow_recipients_or_interpreting_incomplete_headings(conn, committee, problem):
    book, rows, proofs, notes = committee
    item = notes[URL]["reviews"][rows[0]["review_key"]]
    spans = proofs["a"*64]["passages"]
    if problem == "overflow":
        spans[1] = (2, "Recommended Bidder: Parente Garage")
        spans[2] = (3, "Number of Bids: Two (2) Overflow work goes to @Example Ltd.")
        item["labels"][0][2] = [2, 3]
    elif problem == "mixed heading":
        spans[1] = (2, "Recommended Bidder/Proponent: @Example Ltd.")
    elif problem == "empty count":
        spans[2] = (3, "Number of Bids:")
    else:
        spans[1] = (2, "Recommended Bidder:")
        spans[2] = (3, "Number of Bids: Two (2) @Example Ltd. APPENDIX #5")
        item["labels"][0][2] = [2, 3]
    with pytest.raises(ValueError):
        audit.committee_rows(conn, book, rows, proofs, notes)


def test_split_heading_preserves_the_printed_mixed_role_and_appendix(conn, committee):
    book, rows, proofs, notes = committee
    item = notes[URL]["reviews"][rows[0]["review_key"]]
    proofs["a"*64]["passages"][1:] = [
        (2, "Recommended Bidder/Proponent:"), (3, "@Example Ltd. APPENDIX #4"),
        (4, "Number of Bids:"), (5, "Two (2) Compliant Bids APPENDIX #4"),
    ]
    book[URL]["passages"].extend([[4], [5]])
    book[URL]["holds"][0]["source"].extend([4, 5])
    item["labels"][0] = ["@Example Ltd.", "bidder/proponent", [2, 3]]
    item["count"] = [4, 5]
    record, = audit.committee_rows(conn, book, rows, proofs, notes)
    assert record["role"] == "bidder/proponent" and record["participant_pages"] == "2, 3"
    assert record["count_pages"] == "4, 5" and "Two (2)" in record["printed_count"]


def test_wireless_proposals_stay_unallocated_and_the_rules_belong_to_specific_calls():
    notes = audit.committee_notes()
    wireless = notes["https://www.toronto.ca/legdocs/mmis/2009/bd/bgrd/backgroundfile-25877.pdf"]
    record = wireless["reviews"]["3fe73061f9d1572bdffeed287a778d78f49a7cb054f88f16d3f3eb1c8dbc7253"]
    assert record["labels"] == [] and record["conflict"] == [45, 46, 47, 48]
    assert record["declared"] == 4 and record["position"] == 15
    assert all("passages" not in group for group in notes.values())
    allocation_rules = {record["reference"] for group in notes.values()
                        for record in group["reviews"].values() if "passages" in record}
    assert allocation_rules == {"Request for Quotation 4102-10-0137", "Request for Quotation 4303-11-0150"}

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

"""Rebuild the December 18 or 22 submission review queue from a private, read-only release copy."""

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import csv
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import unicodedata

from toronto_bids.extract import EXTRACTOR_VERSION, validate_extraction
from toronto_bids.qualification import (
    _count_review_flags, count_discrepancy_report, digest, identity, load_count_reviews,
)


BASE = Path(__file__).resolve().parent
RELEASE = "11a81053b354153d19c84fffff9a82f7c7038917192314f164ac9c5d80b0db41"
DEC_22_RELEASE = "4bdd90cb69efa39468f1490a69cd0b33e36fc656bef09e95b6199f2301096e53"
DEC_22_REPORT = "4a4be7c820050ff91bf812d58d2c1b4a54dd6b59b7661a605b13ef54acabf3bc"
SUPPLEMENT = "823ba40660cf5b67d931df874139d5c32fe981781c73a052e733bd764633d6f0"
HOUSING = "65995fdbe11392dc5ece84f43f3de78913e6ceaf4a3aee78beb103927cc9a7ac"
HOUSING_REPORT = "243e3c30ab10498e375f8dc0f3b4d7cc1c0d511457d4db1b997b7a62b043de77"
SITES = "8f19cae9aad1d491fa38ba27b74dce757b253b21ff5c6a80c8e4261cf7c4c177"
SITE_REPORT = "05b399995b0a5792d94dcb8c031691f3872327b18f55953c879d24a07996933b"
REPORT = "89dd15c8e586b82b59f9411be0f224295f09b811378839a12fe4a885918c10a3"
REGISTER = "d4794baf2464d319035cf77d81cf1e9dbda6de10627c464df19c836ef3f73568"


def require(condition, what):
    if not condition:
        raise ValueError(what)


def check_file(path, expected):
    with path.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == expected, f"Changed digest for {path}")


def committee_notes():
    path = BASE / "committee-participants-2026-12-22.json"
    check_file(path, "7501602dbf4da55779cb27f9003b597ceab9777fbdb28e277184dc4e935779cb")
    return load_count_reviews([path])


def register():
    # Reject duplicate URLs and fields. These are never count decisions.
    return pinned_reviews("runtime-count-holds-2026-12-18.json", REGISTER)


def pinned_reviews(filename, expected):
    path = BASE / filename
    check_file(path, expected)
    return load_count_reviews([path])


def supplement():
    return pinned_reviews("runtime-count-reviews-2026-12-22.json", SUPPLEMENT)


def housing_reviews():
    return pinned_reviews("housing-count-reviews-2026-12-22.json", HOUSING)


def site_reviews():
    return pinned_reviews("housing-count-reviews-2026-12-23.json", SITES)


def add_housing_pages(proofs, reviews):
    """Check the quoted rows and companion reports against the physical pages too."""
    for review in reviews.values():
        for source in (review, review.get("supporting_report")):
            if source:
                proof = proofs.setdefault(source["document_sha256"], {"passages": [], "images": {}})
                for page, quote in zip(source["evidence_pages"], source["evidence"], strict=True):
                    proof["passages"].append((page, " ".join(quote.split())))


def original(conn, url):
    row = conn.execute("SELECT sha256,text FROM background_pdf WHERE url=?", (url,)).fetchone()
    require(row is not None, f"Missing archived source {url}")
    return tuple(row)


def excerpts(conn, url, record, proof):
    """The archive stores a Police minutes slice from the fragment's page onward."""
    sha, text = original(conn, url)
    for alias in record.get("aliases", []):
        require(original(conn, alias) == (sha, text), f"Changed alias for {url}")
    base, separator, page = url.partition("#page=")
    physical_sha = original(conn, base)[0] if separator else sha
    require(physical_sha == record["pdf_sha256"], f"Changed original for {url}")
    first = int(page) if separator else 1
    pages = [" ".join(p.split()) for p in (text or "").split("\f")]
    for n, offset, length, expected in record.get("passages", []):
        require(first <= n < first + len(pages), f"Invalid physical page {n} for {url}")
        require(offset >= 0 and length > 0, f"Invalid transcript range for {url}")
        quote = pages[n - first][offset:offset + length]
        require(len(quote) == length and digest(quote.encode()) == expected, f"Changed passage {url} p. {n}")
        proof["passages"].append((n, quote))
    for number, raster in record.get("images", {}).items():
        n = int(number)
        require(n >= first and re.fullmatch("[0-9a-f]{64}", raster), f"Invalid image for {url}")
        require(proof["images"].setdefault(n, raster) == raster, f"Conflicting image for {url}")
    return sha


def cached_response(conn, sha):
    row = conn.execute(
        "SELECT result_json FROM extraction_cache WHERE sha256=? AND extractor_version=?", (sha, EXTRACTOR_VERSION)
    ).fetchone()
    require(row is not None, f"Missing cache entry for {sha}")
    return validate_extraction(json.loads(row[0]))


def positions(conn, sha):
    """Use the same ordered validation and repeated-flag handling as extraction-counts."""
    result = cached_response(conn, sha)
    response = identity(result)
    for index, flag in _count_review_flags(result):
        key = identity(dict(document_sha256=sha, prompt_version=EXTRACTOR_VERSION, response_sha256=response, flag=flag))
        yield key, (index, result["contracts"][index].get("title"), flag)


def cell(value):
    literal = " ".join(str(value).split()) if value is not None else ""
    check = unicodedata.normalize("NFKC", literal).lstrip("\ufeff\u200b \t\r\n")
    return "'" + literal if check.startswith(("=", "+", "-", "@")) else literal


def verify(conn, book, report):
    pending = {(f["review_key"], f["url"]) for f in report["findings"] if not f["resolved"]}
    require(len(pending) == report["unresolved"], "Duplicate or missing unresolved URL flag")
    proofs = defaultdict(lambda: {"passages": [], "images": {}})
    used = set()
    expected = set()
    rows = []

    def pages(url, refs):
        require(url in book, f"Unknown supporting document {url}")
        numbers = set()
        passages = book[url].get("passages", [])
        for role in ("source", "context", "supporting"):
            for i in refs.get(role, []):
                require(type(i) is int and 1 <= i <= len(passages), f"Invalid passage index for {url}")
                numbers.add(passages[i - 1][0])
                used.add((url, "text", i))
        for page in refs.get("image_pages", []):
            require(str(page) in book[url].get("images", {}), f"Missing image for {url}")
            numbers.add(page)
            used.add((url, "image", page))
        require(numbers, f"Missing source evidence at {url}")
        return ", ".join(map(str, sorted(numbers)))

    for url, record in book.items():
        sha = excerpts(conn, url, record, proofs[record["pdf_sha256"]])
        expected.update((url, "text", i+1) for i in range(len(record.get("passages", []))))
        expected.update((url, "image", int(i)) for i in record.get("images", {}))
        if "holds" not in record:
            continue
        aliases = record.get("aliases", [])
        contracts = dict(positions(conn, sha))
        for item in record["holds"]:
            key = item["review_key"]
            for source in (url, *aliases):
                require((key, source) in pending, f"Unexpected or duplicate review {key} for {source}")
                pending.remove((key, source))
            require(key in contracts, f"Missing discrepancy {key}")
            index, title, flag = contracts[key]
            require(index == item["contract_index"], f"Wrong contract for {key}")
            require(all(item[field].strip() for field in ("organization", "review_group", "reason")),
                    f"Missing review detail for {key}")
            related = " | ".join(f"{u} pp. {pages(u, refs)}" for u, refs in sorted(item.get("related", {}).items()))
            row = dict(status="hold", organization=item["organization"], review_group=item["review_group"],
                       reference=flag["reference"], meeting_reference=item.get("meeting_reference"), title=title,
                       declared=flag["declared"], cached_bid_rows=flag["actual"], shortfall=-flag["delta"],
                       position=index+1, evidence_pages=pages(url, item), source_detail=item.get("source_detail"),
                       hold_reason=item["reason"], source_url=url, alias_urls=" | ".join(aliases),
                       related_sources=related, review_key=key)
            rows.append({k: cell(v) for k, v in row.items()})
    require(not pending, f"Missing {len(pending)} unresolved URL flags")
    require(used == expected, "Unreferenced or missing source evidence")
    return rows, proofs


def remaining(rows, baseline, report):
    """Keep one row per key if any of its archive URLs still needs review."""
    def pairs(findings):
        return {(f["review_key"], f["url"]) for f in findings}

    require(not report["malformed"] and not report["unused_review_keys"], "Incomplete count review")
    current = pairs(report["findings"])
    require(len(current) == len(report["findings"]) and current == pairs(baseline["findings"]),
            "Changed warning inventory")
    pending = pairs(f for f in report["findings"] if not f["resolved"])
    require(len(pending) == report["unresolved"] and
            pending <= pairs(f for f in baseline["findings"] if not f["resolved"]), "Changed pending warnings")
    keys = {key for key, _ in pending}
    return [row for row in rows if row["review_key"] in keys]


def committee_labels(row, review, allowed, passages, extra):
    """One record per source label, or one unallocated record for a conflict."""
    key = row["review_key"]

    def cite(indices, *, rules=False):
        require(indices and all(type(i) is int and i in allowed for i in indices)
                and len(indices) == len(set(indices)), f"Unbound Committee passage for {key}")
        require(rules or not extra.intersection(indices), f"Unexpected selection rule for {key}")
        pages = sorted({passages[i-1][0] for i in indices})
        return ", ".join(map(str, pages)), " ".join(passages[i-1][1] for i in indices)

    labels = review["labels"]
    count_pages, printed = cite(review["count"])
    require(printed.casefold().startswith("number of ") and any(c.isdigit() for c in printed),
            f"Unconfirmed Committee count for {key}")
    common = dict(row, cache_stage=cell(review["stage"]), printed_count=cell(printed), count_pages=count_pages,
                  count_passages=", ".join(map(str, review["count"])))
    if "conflict" in review:
        indices = review["conflict"]
        pages, evidence = cite(indices)
        require(not labels and set(review["count"]) < set(indices) and "Recommended" in evidence,
                f"Conflicting participants for {key}")
        yield dict(common, review="conflict", names_in_call="", participant="", role="", participant_pages=pages,
                   participant_passages=", ".join(map(str, indices)))
        return

    require(0 < len(labels) <= review["declared"], f"Invalid Committee label count for {key}")
    scope = "names cover count" if len(labels) == review["declared"] else "partial"
    seen = set()
    for name, role, indices in labels:
        pages, quote = cite(indices, rules=role == "allocation")
        normalized = re.sub(r"\W", "", name.casefold())
        require(normalized and normalized not in seen and name in quote, f"Missing or repeated Committee name for {key}")
        seen.add(normalized)
        if role == "allocation":
            # The generic selection language on the report cover applies to
            # the whole meeting. Only call-specific allocations can supply a name.
            require("firm recommended for award" not in quote.casefold()
                    and re.search(r"\blow(?:est)? (?:bidder|price|grand total)", quote, re.I),
                    f"Missing selection rule for {key}")
        else:
            page, text = passages[indices[0]-1]
            heading = re.match(r"Recommended (bidder/proponent|bidder|proponent|respondent)(?:s|\(s\))?(?=[: ])",
                               text, re.I)
            require(heading and heading[1].casefold() == role, f"Unverified Committee role for {key}")
            # IBM's heading and name straddle a page break. A later mention
            # elsewhere on the call (such as an overflow contract) cannot substitute.
            if len(indices) != 1:
                tail = passages[indices[1]-1]
                require(len(indices) == 2 and indices[1] == indices[0] + 1 and text[heading.end():].strip() == ":"
                        and tail == (page + 1, f"{name} APPENDIX #{review['appendix']}"),
                        f"Unconfirmed Committee continuation for {key}")
        yield dict(common, review="expression of interest" if role == "respondent" else scope,
                   names_in_call=str(len(labels)), participant=cell(name), role=role, participant_pages=pages,
                   participant_passages=", ".join(map(str, indices)))


def committee_rows(conn, book, rows, proofs, notes):
    """Attach labels to the verified queue without making any count decisions."""
    pending = {r["review_key"]: r for r in rows
               if r["organization"] == "Bid Committee" and r["cached_bid_rows"] == "0"}
    records = []
    for url, group in notes.items():
        require(url in book and group["pdf_sha256"] == book[url]["pdf_sha256"], f"Changed Committee source {url}")
        sha = group["pdf_sha256"]
        contracts = cached_response(conn, sha)["contracts"]
        holds = {h["review_key"]: h for h in book[url]["holds"]}
        # Supplemental allocation rules follow the original one-based passage numbers.
        held = proofs[sha]["passages"]
        n = len(book[url]["passages"])
        require(len(held) >= n and group["reviews"], f"Ambiguous Committee source {url}")
        passages = held[:n]
        for key, review in group["reviews"].items():
            require(key in pending and key in holds, f"Unknown or repeated Committee hold {key}")
            row = pending.pop(key)
            hold = holds[key]
            index = hold["contract_index"]
            contract = contracts[index]
            require(row["source_url"] == url and row["status"] == "hold" and contract.get("bids") == []
                    and all(type(review[field]) is int for field in ("position", "appendix", "declared"))
                    and int(row["position"]) == index + 1 == review["position"]
                    and row["source_detail"] == f"Appendix {review['appendix']}"
                    and row["reference"] == contract["reference"] == review["reference"]
                    and contract["stage"] == review["stage"]
                    and int(row["declared"]) == contract["declared_submissions"] == review["declared"]
                    and any(review["reference"] in passages[i-1][1] for i in hold["source"]),
                    f"Changed Committee call {key}")
            start = len(passages)
            if "passages" in review:
                supplement = dict(pdf_sha256=sha, passages=review["passages"])
                excerpts(conn, url, supplement, {"passages": passages})
            extra = set(range(start + 1, len(passages) + 1))
            records.extend(committee_labels(dict(row, pdf_sha256=sha), review, set(hold["source"]) | extra,
                                            passages, extra))
            used = {i for _, _, indices in review["labels"] for i in indices}
            require(extra <= used, f"Unused Committee selection rule for {key}")
        require(len(held) == n or held == passages, f"Changed Committee citations for {url}")
        proofs[sha]["passages"] = passages
    require(not pending, "Missing Committee holds")
    return records


def physical(path, sha, proof):
    check_file(path, sha)

    def extract(*options):
        raw = subprocess.check_output(["pdftotext", *options, "-enc", "UTF-8", str(path), "-"])
        return [" ".join(p.split()) for p in raw.decode().removesuffix("\f").split("\f")]

    layout = extract("-layout")
    plain = None
    for n, quote in proof["passages"]:
        require(1 <= n <= len(layout), f"Invalid page {n} for {path}")
        if quote not in layout[n - 1]:
            if plain is None:
                plain = extract()
            require(n <= len(plain) and quote in plain[n - 1], f"Missing passage on {path} p. {n}")
    for n, expected in proof["images"].items():
        require(1 <= n <= len(layout), f"Invalid image page {n} for {path}")
        raster = subprocess.check_output([
            "pdftoppm", "-singlefile", "-png", "-r", "110", "-f", str(n), "-l", str(n), str(path)
        ])
        require(digest(raster) == expected, f"Different raster for {path} p. {n}")
    return len(layout)


def checked_report(conn, decisions, expected):
    report = count_discrepancy_report(conn, reviews=decisions)
    encoded = (json.dumps(report, indent=2, ensure_ascii=False) + "\n").encode()
    require(digest(encoded) == expected, f"Different count report, expected {expected}")
    return report


def inventory(book, decisions):
    """Map both audits and the hold register to the original PDFs, including companion reports."""
    files = defaultdict(set)
    for url, entry in book.items():
        for source in (url, *entry.get("aliases", [])):
            files[entry["pdf_sha256"]].add(source.partition("#page=")[0])
    legacy = load_count_reviews([BASE / "legacy-count-pages-2026-12-17.json"])
    for key, review in decisions.items():
        for record in (legacy.get(key, review), review.get("supporting_report")):
            if record:
                sha = record.get("minutes_pdf_sha256", record["document_sha256"])
                files[sha].add(record["url"].partition("#page=")[0])
    return {k: sorted(v) for k, v in sorted(files.items())}


def write_csv(path, rows):
    with path.open("x", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="Public bids.sqlite for the selected date")
    parser.add_argument("--through", choices=["2026-12-18", "2026-12-22"], default="2026-12-18",
                        help="Release and review cutoff. Defaults to the original December 18 audit.")
    parser.add_argument("--housing", action="store_true", help="Apply the additional December 22 Housing reviews")
    parser.add_argument("--housing-sites", action="store_true",
                        help="Apply the December 22 and 23 Housing reviews, including multiple selections per call")
    parser.add_argument("--pdf-dir", type=Path, help="Check original <sha256>.pdf files with Poppler")
    parser.add_argument("--csv", type=Path, help="Write a new CSV for review, one row per unresolved key")
    parser.add_argument("--sources", type=Path, help="Write an inventory of original PDF digests and URLs")
    parser.add_argument("--committee-csv", type=Path, help="Write participant evidence for open Committee holds")
    args = parser.parse_args()

    with_housing = args.housing or args.housing_sites
    if with_housing and args.through != "2026-12-22":
        parser.error("Housing reviews require --through 2026-12-22")
    latest = args.through == "2026-12-22"
    if args.committee_csv and not latest:
        parser.error("--committee-csv requires --through 2026-12-22")
    check_file(args.database, DEC_22_RELEASE if latest else RELEASE)
    book = register()
    decisions = load_count_reviews([BASE / f"runtime-count-reviews-2026-12-{d}.json" for d in (17, 18)])
    with closing(sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
        report = checked_report(conn, decisions, REPORT)
        rows, proofs = verify(conn, book, report)
        require(len(rows) == len({r["review_key"] for r in rows}) == 1080, "Incomplete hold register")
        if latest:
            supplements = [(supplement(), DEC_22_REPORT)]
            if with_housing:
                supplements.append((housing_reviews(), HOUSING_REPORT))
            if args.housing_sites:
                supplements.append((site_reviews(), SITE_REPORT))
            for extra, expected in supplements:
                require(decisions.keys().isdisjoint(extra), "A supplement replaces an earlier decision")
                decisions.update(extra)
                updated = checked_report(conn, decisions, expected)
            rows = remaining(rows, report, updated)
            report = updated
        if args.committee_csv:
            annotations = committee_rows(conn, book, rows, proofs, committee_notes())
    require(len(proofs) == 466, "Incomplete original document inventory")
    if with_housing:
        for reviews, _ in supplements[1:]:
            add_housing_pages(proofs, reviews)
        require(len(proofs) == 467, "Incomplete Housing document inventory")

    if args.pdf_dir:
        def check(sha):
            return physical(args.pdf_dir.resolve() / (sha + ".pdf"), sha, proofs[sha])

        with ThreadPoolExecutor(max_workers=3) as pool:
            n = sum(pool.map(check, proofs))
        require(n == (13182 if with_housing else 13176), "Different physical page count")
        print(f"Verified text and raster citations across {n} pages in {len(proofs)} original PDFs.")
    if args.sources:
        files = inventory(book, decisions)
        with args.sources.open("x", encoding="utf-8") as out:
            json.dump(files, out, ensure_ascii=False, indent=2)
            out.write("\n")
    if args.csv:
        write_csv(args.csv, rows)
    if args.committee_csv:
        write_csv(args.committee_csv, annotations)
        names = sum(bool(r["participant"]) for r in annotations)
        print(f"Verified {names} Committee participant labels. Unallocated holds total {len(annotations) - names}.")
    print(f"Verified {len(rows)} review keys covering {report['unresolved']} open URL warnings.")
    if not args.pdf_dir:
        print("Only release transcripts were checked. Supply --pdf-dir to check original pages and scans.")


if __name__ == "__main__":
    main()

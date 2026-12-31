"""Check dated count evidence against content-addressed, original public PDFs."""

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import subprocess


def pages(path, *, layout):
    args = ["pdftotext", "-enc", "UTF-8"]
    if layout:
        args.append("-layout")
    data = subprocess.check_output([*args, str(path), "-"]).decode("utf-8")
    return [" ".join(page.split()) for page in data.removesuffix("\f").split("\f")]


def legacy_pages(reviews):
    """Locate every earlier quote and the full count phrase without changing the reviewed report."""
    source = Path(__file__).with_name("legacy-count-pages-2026-12-17.json")
    coordinates = json.loads(source.read_text(encoding="utf-8"))
    if set(coordinates) != {k for k, v in reviews.items() if "evidence_pages" not in v}:
        raise ValueError("Missing or unexpected legacy count keys")
    return {
        key: dict(document_sha256=record["document_sha256"],
                  evidence_pages=[*record["evidence_pages"], record["count_page"]],
                  evidence=[*reviews[key]["evidence"], record["count_quote"]])
        for key, record in coordinates.items()
    }


def verify(reviews, directory):
    quotes = defaultdict(list)
    for key, review in reviews.items():
        sources = [review]
        if "supporting_report" in review:
            sources.append(review["supporting_report"])
        for source in sources:
            digest = source.get("minutes_pdf_sha256", source["document_sha256"])
            if not re.fullmatch("[a-f0-9]{64}", digest):
                raise ValueError(f"Invalid PDF digest for {key}")
            numbers = source.get("minutes_pdf_pages", source["evidence_pages"])
            for page, quote in zip(numbers, source["evidence"], strict=True):
                quotes[digest].append((page, " ".join(quote.split()), key))

    page_count = 0
    for digest, evidence in quotes.items():
        path = directory / (digest + ".pdf")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"Changed PDF at {path}")
        layout = pages(path, layout=True)
        page_count += len(layout)
        plain = None
        for number, quote, key in evidence:
            if type(number) is not int or not 1 <= number <= len(layout) or not quote:
                raise ValueError(f"Invalid quote or page for {key}")
            if quote in layout[number - 1]:
                continue
            # Wrapped lines sometimes require reading order instead of fixed columns.
            if plain is None:
                plain = pages(path, layout=False)
            if quote not in plain[number - 1]:
                raise ValueError(f"Missing evidence for {key} on page {number} of {path}")
    return len(quotes), page_count, sum(map(len, quotes.values()))


TOTALS = {
    "2026-12-17": (263, 6624, 5334),
    "2026-12-18": (7, 27, 26),
    "2026-12-22": (27, 1657, 189),
    "2026-12-23": (16, 389, 93),
}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Directory of <sha256>.pdf files")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--date", choices=TOTALS, default="2026-12-17",
                       help="Verify a dated runtime audit")
    group.add_argument("--candidate", action="store_true", help="Verify the December 18 candidate trial review")
    group.add_argument("--legacy", action="store_true", help="Check the five reviews predating the dated audits")
    args = parser.parse_args()
    if args.candidate:
        source = Path(__file__).with_name("candidate-count-reviews-2026-12-18.json")
        expected = (3, 18, 61)
    else:
        source = Path(__file__).with_name(f"runtime-count-reviews-{args.date}.json")
        expected = TOTALS[args.date]
    reviews = json.loads(source.read_text(encoding="utf-8"))
    if not args.candidate and args.date == "2026-12-17":
        prior = legacy_pages(reviews)
        if args.legacy:
            reviews, expected = prior, (3, 18, 21)
        else:
            reviews = {k: v for k, v in reviews.items() if k not in prior}
    totals = verify(reviews, args.directory.resolve())
    if totals != expected:
        raise ValueError(f"Incomplete evidence set {source.name}: {totals}")
    print(f"Verified {totals[2]} passages across {totals[0]} PDFs containing {totals[1]} pages.")

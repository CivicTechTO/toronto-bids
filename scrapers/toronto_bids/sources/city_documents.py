"""Check or fetch City coverage and submission table evidence (#164, #302)."""

import argparse
import hashlib
from pathlib import Path
import time

from toronto_bids.http import HttpClient
from toronto_bids.linking import archived_calls, city_overlap
from toronto_bids.sources import city_panel, city_prices, city_submissions, highland_creek, joint_fuel


def receipts(*, bid_tables=False):
    """Return each local path once, even when two reviews rely on the same receipt."""
    files = {}

    def add(folder, url, digest, filename=None):
        path = Path(folder) / (filename or f"{digest}.pdf")
        if path.is_absolute() or ".." in path.parts or files.setdefault(path, (url, digest)) != (url, digest):
            raise ValueError(f"Invalid or conflicting City receipt at {path}")

    if bid_tables:
        from toronto_bids.sources import city_bid_tables

        for table in city_bid_tables.tables():
            for url, digest in table["files"]:
                add("documents/council", url, digest, url.rsplit("/", 1)[1])
        return files

    for url, (_, digest) in joint_fuel.REPORTS.items():
        folder = "documents/city_bulk" if url == joint_fuel.CITY_REPORT else "agencies/ttc_history/documents"
        add(folder, url, digest)
    add("documents/council", highland_creek.REPORT, highland_creek.SHA256, highland_creek.REPORT.rsplit("/", 1)[1])
    for name, item in archived_calls.manifest()["files"].items():
        add("documents/archived_calls", item["url"], item["sha256"], name)
    for report in city_prices.reports():
        add("documents/city_bulk", report["url"], report["sha256"])
    for call in city_panel.calls():
        for url, digest in call["files"]:
            add("documents/council", url, digest, url.rsplit("/", 1)[1])
    for url, digest in city_submissions.REPORTS.items():
        add("documents/city_bulk", url, digest)
    for report in city_overlap.REPORTS.values():
        add("documents/committee_award", report["url"], report["sha256"])
    return files


def stage(root, fetch=None, *, files=None):
    """Verify held originals offline. An explicit fetcher may supply any missing files."""
    added = 0
    if files is None:
        files = receipts()
    for relative, (url, digest) in files.items():
        path = root / relative
        if fetch is None or path.exists():
            with path.open("rb") as src:
                if hashlib.file_digest(src, "sha256").hexdigest() != digest:
                    raise ValueError(f"Unexpected content at {path}")
            continue
        time.sleep(5.2 if url.startswith("https://web.archive.org/") else 1)
        content = fetch(url)
        if hashlib.sha256(content).hexdigest() != digest:
            raise ValueError(f"Unexpected response at {url}")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as out:
            out.write(content)
        added += 1
    return added


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_dir", type=Path)
    parser.add_argument("--download", action="store_true", help="Fetch missing public files")
    parser.add_argument("--bid-tables", action="store_true", help="Select only the city-bid-tables review")
    args = parser.parse_args()
    files = receipts(bid_tables=args.bid_tables)
    if args.download:
        client = HttpClient()
        try:
            added = stage(args.data_dir, client.get_bytes, files=files)
        finally:
            client.close()
    else:
        added = stage(args.data_dir, files=files)
    print(f"Verified {len(files)} City review files ({added} downloaded).")


if __name__ == "__main__":
    main()

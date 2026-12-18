"""Read-only overlap audit for the City's large-award cohort (#164)."""

import argparse
from collections import Counter
from contextlib import closing
import csv
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

from toronto_bids.amount import parse_bid_price
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.linking.council import council_document_links
from toronto_bids.sources.reviewed import verify_pdf

# The archived city_bulk_bid_evidence receipts identify contract 0 of these
# exact extractions. Both withheld prices and statuses for the bulk rows.
_BULK_SEEN = "2026-11-07 04:44:40"
REPORTS = {
    "2305234907": {
        "url": "https://www.toronto.ca/legdocs/mmis/2021/cc/bgrd/backgroundfile-166407.pdf",
        "page": 8,
        "sha256": "fd744df3133d0b37057758be4c7fa5b93b0703ffed74acf7216050ae3baf9b7f",
        "result_sha256": "e342f8217b93357d475977ff303cee715ce3bce15a03d62620cedf92b86aafd9",
        "proof_sha256": "ec5628114f9fa0657f36ed8c400541a8f0b91362b5cf57c2039af5710eb853a7",
        "odata_id": "897b2dcb-f168-40fc-ab81-4cff6518fea9",
        "issued": "2020-03-09",
        "closed": "2020-05-12",
        "rows": [
            ("Asplundh Canada ULC", None, "not_stated"),
            ("Davey Tree Expert Co. of Canada, Limited", None, "not_stated"),
            ("Diamond Tree Care & Consulting Inc.", None, "not_stated"),
            ("Ontario Line Clearing & Tree Experts Inc.", None, "not_stated"),
            ("Tree Doctors Inc.", None, "not_stated"),
            ("W.M Weller Tree Service Ltd", None, "not_stated"),
        ],
    },
    "4553928310": {
        "url": "https://www.toronto.ca/legdocs/mmis/2024/gg/bgrd/backgroundfile-248375.pdf",
        "page": 6,
        "sha256": "e56c21abb982e175e606cdf7bb3086e6cd31d02d66192a412987a6d63f526afb",
        "result_sha256": "9384a7c0b0c071b4cdd997275295b1f78a90f0315ea4692792969a5dfc14df01",
        "proof_sha256": "843282c9e6a632fa40416ee38a053547ff4f3d8fd05b865e544866159ad2aa9a",
        "odata_id": "54cc0cbd-2349-4df6-9926-1b1ba8ca29fb",
        "issued": "2024-05-03",
        "closed": "2024-06-07",
        "rows": [
            ("GFL Environmental Inc.", "$36,182,930.00*", "compliant"),
            ("Halton Recycling Ltd.", "$37,247,071.64", "not_stated"),
        ],
    },
}


def _verify(conn, folder, doc, report):
    verify_pdf(folder / (report["sha256"] + ".pdf"), report["sha256"])
    records = conn.execute("""
        SELECT s.odata_id,s.issue_date,s.submission_deadline,p.url,p.sha256,p.kind,p.http_status,p.reference
        FROM solicitation s JOIN background_pdf p USING (document_number)
        WHERE s.document_number=? AND s.source='odata' AND s.status='Awarded' AND s.rfx_type='RFQ'
    """, (doc,))
    expected = (report["odata_id"], report["issued"], report["closed"], report["url"],
                report["sha256"], "committee_award", None, None)
    if list(map(tuple, records)) != [expected]:
        raise ValueError(f"Different call or source for {doc}")
    cached = conn.execute("SELECT result_json FROM extraction_cache WHERE sha256=? AND extractor_version=?",
                          (report["sha256"], EXTRACTOR_VERSION)).fetchone()
    if not cached:
        raise ValueError(f"Pending extraction for {doc}")
    canonical = json.dumps(json.loads(cached[0]), sort_keys=True, separators=(",", ":"))
    if hashlib.sha256(canonical.encode()).hexdigest() != report["result_sha256"]:
        raise ValueError(f"Different extraction for {doc}")


def _pairs(conn, doc, report, count):
    records = conn.execute("""
        SELECT source,bidder_name_raw,id,supplier_id,first_seen,status,bid_price,bid_price_numeric
        FROM bid WHERE document_number=? AND reference IS NULL AND hst_basis IS NULL AND price_header IS NULL
    """, (doc,))
    pairs = {(src, name): tuple(fields) for src, name, *fields in records}
    reviewed = report["rows"]
    expected = {(src, name) for name, _, _ in reviewed for src in ("committee_award", "city_bulk")}
    if count != len(expected) or pairs.keys() != expected:
        raise ValueError(f"Different roster for {doc}")
    # Both status fields on the two curbside bids were empty in the release.
    # An ordinary committee replay supplies both cached statuses together.
    statuses = [pairs["committee_award", name][3] for name, _, _ in reviewed]
    if statuses != [s for _, _, s in reviewed] and not (doc == "4553928310" and statuses == [None, None]):
        raise ValueError(f"Different committee statuses for {doc}")
    for name, price, _ in reviewed:
        bulk = pairs["city_bulk", name]
        key, supplier, _, status, raw, numeric = pairs["committee_award", name]
        if (supplier is None or bulk[1:] != (supplier, _BULK_SEEN, None, None, None)
                or (raw, numeric) != (price, parse_bid_price(price))):
            raise ValueError(f"Different source rows for {doc}, {name}")
        yield dict(document_number=doc, bidder_name_raw=name, supplier_id=supplier,
                   committee_award_id=key, city_bulk_id=bulk[0], committee_price=raw, committee_status=status,
                   price_basis="Excluding HST and contingency" if price else None,
                   report_url=report["url"], page=report["page"], report_sha256=report["sha256"],
                   result_sha256=report["result_sha256"], bulk_proof_sha256=report["proof_sha256"])


def audit(conn, data_dir, out):
    """Export both primary keys only after validating the two complete evidence sets."""
    cohort = {r[0] for r in conn.execute("""
        SELECT DISTINCT a.document_number FROM award a JOIN solicitation s USING (document_number)
        WHERE a.source='odata' AND a.award_date >= '2020-01-01' AND a.award_amount_numeric >= 3000000
    """)}
    links = council_document_links(conn)
    docs = {r[0] for r in conn.execute("SELECT document_number FROM solicitation")}
    counts = Counter(doc if doc in docs else links.get(ref)
                     for ref, doc in conn.execute("SELECT reference, document_number FROM bid"))
    pairs = []
    for doc, report in REPORTS.items():
        if doc not in cohort:
            raise ValueError(f"Call outside the reviewed cohort: {doc}")
        _verify(conn, Path(data_dir) / "documents/committee_award", doc, report)
        pairs.extend(_pairs(conn, doc, report, counts[doc]))
    writer = csv.DictWriter(out, fieldnames=pairs[0].keys())
    writer.writeheader()
    writer.writerows(pairs)
    total = sum(counts[d] for d in cohort)
    return dict(cohort=len(cohort), covered=len(cohort & counts.keys()), linked_rows=total,
                overlaps=len(pairs), after_overlaps=total - len(pairs))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_dir", type=Path)
    args = parser.parse_args()
    uri = (args.data_dir / "bids.sqlite").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        conn.execute("BEGIN")
        print(json.dumps(audit(conn, args.data_dir, sys.stdout)), file=sys.stderr)


if __name__ == "__main__":
    main()

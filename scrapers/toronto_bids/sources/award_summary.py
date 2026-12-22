"""Download Award Summary Form PDFs from the Toronto Bids OData API (post-BAP, >= 2025-10-01)."""

from pathlib import Path
from urllib.parse import quote

import httpx

from toronto_bids import config
from toronto_bids.linking.document_number import normalize_document_number
from toronto_bids.models import BackgroundPdf
from toronto_bids.store import db

_DATA = (
    "https://secure.toronto.ca/c3api_data/v2/DataAccess.svc/pmmd_solicitations/"
    "feis_solicitation_published"
)
_UPLOAD = "https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/"

_AWARDED_FILTER = (
    "Ready_For_Posting eq 'Yes' and Solicitation_Form_Type eq 'Awarded "
    "Contracts' and Awarded_Cancelled eq 'No'"
)
_PAGE = 500

# Page 1 of both forms declares six bids. The sixth price is printed in a
# separate row with an empty name and number. Only the first has an asterisk.
_UNNAMED_ROWS = {
    "5634455529": (
        "L_-F9nonWcH2w_3zQBSXcg", "57432f6c2cb4062e0e5e0d00263a3fbc6ed387896b76c03f8cb238ee346f77f6",
        [
            ("7850891 Canada Inc.o/a Egnatia Paving", "$3,899,759.50"),
            ("Joe Pace and Sons Contracting Inc.", "$4,657,588.25"),
            ("Civicon Corporation", "$4,955,837.13"),
            ("Kingsgate Restoration Inc.", "$4,170,201.92"),
            ("Martinway Contracting Ltd.", "$3,300,168.00"),
        ],
        "$5,283,340.00", "non_compliant",
    ),
    "5796093805": (
        "dIk6BF9K-5zcw2DF-SM9UQ", "140046694e618799b480ae35a0cd6b538055f1aa06da335e5ac6b0f9018318b6",
        [
            ("ACHIEVA HEALTH", "$941,500.00"),
            ("Novo Healthnet Limited", "$1,022,000.00"),
            ("LIFEMARK HEALTH CORP.", "$1,283,625.00"),
            ("Augury Healthcare Inc.", "$1,557,500.00"),
            ("EMPOWER PEOPLE TALENT INC.", "$1,575,000.00"),
        ],
        "$1,618,575.00", "not_stated",
    ),
}


def review_unnamed_bids(row, contracts):
    """Keep priced blank cells in memory, preserving the raw extraction and count flags."""
    from toronto_bids.extract import UNNAMED_BIDDER

    if len(contracts) != 1:
        return
    contract = contracts[0]
    bids = contract.get("bids", [])
    if row["document_number"] == "5802358727":
        # The response describes the sixth row as unnamed. Keep ordinal
        # labels from other forms and lots distinct even at equal prices.
        if (row["url"] == _UPLOAD + "hu9OosqEOlRClP0ZtmBteA"
                and row["sha256"] == "d900c69d02dc26ef01e57469373a34751353bdafa9bd7f847e8db3cf721f4e07"
                and contract.get("declared_submissions") == len(bids) == 7
                and bids[5]["supplier_name"] == "Unknown (row 6 supplier name not shown)"
                and bids[5].get("amount_raw") == "$5,179,037.27"):
            bids[5]["supplier_name"] = UNNAMED_BIDDER
        return

    review = _UNNAMED_ROWS.get(row["document_number"])
    if not review or contract.get("declared_submissions") != 6:
        return
    upload, digest, entries, amount, status = review
    if (row["url"] == _UPLOAD + upload and row["sha256"] == digest
            and [(b["supplier_name"], b.get("amount_raw")) for b in bids] == entries):
        bids.append({"supplier_name": UNNAMED_BIDDER, "amount_raw": amount, "amount_basis": "plus_HST",
                     "price_header": "Bid Price (Excluding HST)", "status": status})


def fetch_awarded_records(http, log=lambda _m: None) -> list:
    """Page through awarded-contract records from the OData API."""
    out, total = [], None
    while True:
        page = http.get_json(
            f"{_DATA}?$format=application/json;odata.metadata=none&$count=true"
            f"&$skip={len(out)}&$top={_PAGE}&$filter={quote(_AWARDED_FILTER)}"
            f"&$orderby=Latest_Date_Awarded desc"
        )
        rows = page.get("value") or []
        if total is None:
            total = page.get("@odata.count")
        out.extend(rows)
        log(f"    {len(out)}" if total is None else f"    {min(len(out), total)}/{total}")
        if total is not None and len(out) >= total:
            return out
        if not rows:
            if total is None:
                return out
            raise RuntimeError(f"Award summary search returned an empty page after {len(out)} of {total} records")


def award_summary_files(record: dict) -> list:
    """Return (url, name) pairs for Award Summary Form attachments on a record."""
    out = []
    for f in record.get("uploadedFilesStaff") or []:
        bin_id = f.get("bin_id")
        if bin_id and "award summary" in str(f.get("name", "")).lower():
            out.append((_UPLOAD + bin_id, f.get("name")))
    return out


def _held_award_summary_is_valid(row, log=lambda _m: None) -> bool:
    """Return False when a cached Award Summary Form on disk is corrupt/non-PDF so it can be recaptured."""
    from toronto_bids.sources.council import validate_pdf_file

    local_path = row["local_path"]
    if not local_path:
        return True
    path = Path(local_path)
    if not path.is_file():
        return row["text"] is not None
    try:
        # Validate structure; also run pdftotext when text is NULL to distinguish scanned PDFs from corrupt ones.
        validate_pdf_file(path, layout=True, check_text=(row["text"] is None))
        return True
    except ValueError as exc:
        log(f"    invalid cached form {row['url'].rsplit('/', 1)[-1]} ({exc}); scheduling recapture")
        return False


def download_award_summaries(conn, http, dest_dir=None, log=lambda _m: None, failures=None) -> int:
    """Download and archive uncached or invalid Award Summary Form PDFs. Idempotent."""
    from toronto_bids.sources.council import download_pdf

    dest_dir = dest_dir if dest_dir is not None else config.AWARD_SUMMARY_DIR
    have = set()
    for r in conn.execute(
        "SELECT url, kind, local_path, text, http_status FROM background_pdf "
        "WHERE sha256 IS NOT NULL OR http_status IN (404, 410)"
    ):
        if r["http_status"] in db.PERMANENT_HTTP_STATUSES:
            have.add(r["url"])
        elif r["kind"] != "award_summary" or _held_award_summary_is_valid(r, log=log):
            have.add(r["url"])
    log("  award summary forms: querying the portal")
    records = fetch_awarded_records(http, log=log)
    wanted = [
        (url, name, rec)
        for rec in records
        for url, name in award_summary_files(rec)
        if url not in have
    ]
    log(f"  award summary forms to fetch: {len(wanted)}")
    stored = 0
    for i, (url, _name, rec) in enumerate(wanted, 1):
        try:
            info = download_pdf(http, url, dest_dir, layout=True)
            db.upsert_row(
                conn,
                BackgroundPdf(
                    url=url,
                    kind="award_summary",
                    reference=None,
                    document_number=normalize_document_number(
                        rec.get("Solicitation_Document_Number")
                    ),
                    local_path=info["local_path"],
                    sha256=info["sha256"],
                    text=info["text"],
                ),
                overwrite=True,
            )
            conn.execute("UPDATE background_pdf SET http_status=NULL WHERE url=?", (url,))
            conn.commit()
            stored += 1
        except httpx.HTTPStatusError as exc:
            conn.rollback()
            bin_id = url.rsplit("/", 1)[-1]
            if exc.response.status_code in db.PERMANENT_HTTP_STATUSES:
                db.upsert_row(
                    conn,
                    BackgroundPdf(
                        url=url,
                        kind="award_summary",
                        reference=None,
                        document_number=normalize_document_number(
                            rec.get("Solicitation_Document_Number")
                        ),
                    ),
                    overwrite=False,
                )
                conn.execute(
                    "UPDATE background_pdf SET http_status=?, last_seen=datetime('now') WHERE url=?",
                    (exc.response.status_code, url),
                )
                conn.commit()
                log(
                    f"    warning: permanent HTTP {exc.response.status_code} for {bin_id}; "
                    f"marked unavailable"
                )
            else:
                log(f"    skipped {bin_id}: {exc}")
                if failures is not None:
                    failures.append((f"award_summary_download:{bin_id}", str(exc)))
        except Exception as exc:  # noqa: BLE001
            conn.rollback()
            bin_id = url.rsplit("/", 1)[-1]
            log(f"    skipped {bin_id}: {exc}")
            if failures is not None:
                failures.append((f"award_summary_download:{bin_id}", str(exc)))
        if i % 25 == 0:
            log(f"    {i}/{len(wanted)}")
    return stored


def store_award_summary_bids(conn, log=lambda _m: None, failures=None) -> int:
    """Extract and backfill bid rows from cached LLM extractions."""
    from toronto_bids.extraction import extract_and_backfill

    result = extract_and_backfill(conn, "award_summary", log=log, failures=failures)
    return result["bids_written"]

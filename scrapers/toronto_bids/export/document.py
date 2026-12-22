import json
from datetime import datetime, timezone

from toronto_bids import config
from toronto_bids.linking.council import council_document_links
from toronto_bids.store import db


def _rows(conn, sql):
    return [dict(r) for r in conn.execute(sql).fetchall()]


def _drop(record: dict, *keys) -> dict:
    return {k: v for k, v in record.items() if k not in keys}


def _parse_json(record: dict, key: str) -> dict:
    raw = record.get(key)
    if raw:
        try:
            record[key] = json.loads(raw)
        except (TypeError, ValueError):
            pass
    return record


def _ext(name: str | None) -> str | None:
    if not name:
        return None
    leaf = name.rsplit("/", 1)[-1]
    dot = leaf.rfind(".")
    return leaf[dot + 1:].lower() if dot != -1 else None


def _attribution() -> list[dict]:
    """Collect attribution statements for enabled portals, sorted by slug and URL."""
    return [
        {
            "slug": p["slug"],
            "body": p["body"],
            "statement": p["attribution"],
            "source_url": p["portal_url"],
            "permission": p["permission"],
        }
        for p in sorted(
            config.BIDS_TENDERS_PORTALS + config.BONFIRE_PORTALS + config.MERX_PORTALS,
            key=lambda p: (p["slug"], p["portal_url"]),
        )
        if p["enabled"] and p.get("attribution")
    ]


def build_export_document(conn, generated_at: str | None = None) -> dict:
    """Assemble the nested solicitation-centric export document.

    Awards, postings, documents, and bids nest under matching solicitations.
    Bids without a solicitation can nest under council items; unmatched rows
    go into unlinked_* lists.
    """
    if generated_at is None:
        generated_at = datetime.now(timezone.utc).isoformat()

    sol_docs = {
        r["document_number"]
        for r in _rows(conn, "SELECT document_number FROM solicitation")
    }

    awards_by_doc: dict[str, list] = {}
    unlinked_awards: list = []
    for award in _rows(conn, "SELECT * FROM award ORDER BY document_number, id"):
        doc = award["document_number"]
        cleaned = _drop(award, "id")
        if doc in sol_docs:
            awards_by_doc.setdefault(doc, []).append(_drop(cleaned, "document_number"))
        else:
            unlinked_awards.append(cleaned)

    postings_by_doc: dict[str, list] = {}
    unlinked_postings: list = []
    for posting in _rows(conn, "SELECT * FROM ariba_posting ORDER BY rfx_id"):
        posting = _parse_json(_drop(posting, "raw_json"), "categories")
        doc = posting.get("document_number")
        if doc and doc in sol_docs:
            postings_by_doc.setdefault(doc, []).append(_drop(posting, "document_number"))
        else:
            unlinked_postings.append(posting)

    documents_by_doc: dict[str, list] = {}
    for att in _rows(
        conn,
        "SELECT document_number, filename, COALESCE(path, filename) AS path, file_size "
        "FROM ariba_attachment ORDER BY document_number, path",
    ):
        leaf = att["path"].rsplit("/", 1)[-1]
        documents_by_doc.setdefault(att["document_number"], []).append({
            "source": "ariba_attachment",
            "name": leaf,
            "path": att["path"],
            "type": _ext(leaf),
            "size_bytes": att["file_size"],
            "url": None,
        })
    for form in _rows(
        conn,
        "SELECT document_number, url FROM background_pdf "
        "WHERE kind='award_summary' AND (http_status IS NULL OR http_status NOT IN (404, 410)) "
        "ORDER BY document_number, url",
    ):
        documents_by_doc.setdefault(form["document_number"], []).append({
            "source": "award_summary",
            "name": "Award Summary Form.pdf",
            "path": "Award Summary Form.pdf",
            "type": "pdf",
            "size_bytes": None,
            "url": form["url"],
        })

    # Nest staff reports and bids by council reference when unambiguously linked to one solicitation.
    bridge = council_document_links(conn)

    for report in _rows(
        conn,
        "SELECT kind, reference, document_number, url FROM background_pdf "
        "WHERE (kind='bgrd' OR (kind='city_bulk' AND sha256 IS NOT NULL)) "
        "AND (http_status IS NULL OR http_status NOT IN (404, 410)) "
        "ORDER BY reference, url",
    ):
        # Reviewed city_bulk reports already identify the exact City solicitation.
        doc = report["document_number"] if report["kind"] == "city_bulk" else bridge.get(report["reference"])
        if doc in sol_docs:
            name = report["url"].rsplit("/", 1)[-1]
            documents_by_doc.setdefault(doc, []).append({
                "source": "staff_report",
                "name": name,
                "path": name,
                "type": _ext(name),
                "size_bytes": None,
                "url": report["url"],
            })

    council_items = _rows(conn, "SELECT * FROM council_item ORDER BY reference")
    council_refs = {item["reference"] for item in council_items}

    bids_by_ref: dict[str, list] = {}
    bids_by_doc: dict[str, list] = {}
    unlinked_bids: list = []
    for bid in _rows(conn, "SELECT * FROM bid ORDER BY reference, document_number, bidder_name_raw, id"):
        cleaned = _drop(bid, "id")
        ref, doc = bid["reference"], bid["document_number"]
        bridged = bridge.get(ref) if ref is not None else None
        if doc not in sol_docs and bridged in sol_docs:
            # Keep a reviewed alternate panel number visible alongside its OData parent.
            bids_by_doc.setdefault(bridged, []).append(
                cleaned if doc is not None else _drop(cleaned, "document_number")
            )
        elif ref is not None and ref in council_refs:
            bids_by_ref.setdefault(ref, []).append(cleaned)
        elif doc in sol_docs:
            bids_by_doc.setdefault(doc, []).append(_drop(cleaned, "document_number"))
        else:
            unlinked_bids.append(cleaned)

    solicitations = []
    for sol in _rows(conn, "SELECT * FROM solicitation ORDER BY document_number"):
        sol = _drop(sol, "odata_id")
        doc = sol["document_number"]
        sol["awards"] = awards_by_doc.get(doc, [])
        sol["ariba_postings"] = postings_by_doc.get(doc, [])
        sol["documents"] = documents_by_doc.get(doc, [])
        sol["bids"] = bids_by_doc.get(doc, [])
        solicitations.append(sol)

    noncompetitive = []
    for nc in _rows(conn, "SELECT * FROM noncompetitive ORDER BY workspace_number"):
        nc = _parse_json(_drop(nc, "odata_id"), "recipients")
        if nc["recipients"] is None:
            recipient = {key: nc[key] for key in ("supplier_name_raw", "contract_amount", "contract_date")}
            nc["recipients"] = [recipient] if any(value is not None for value in recipient.values()) else []
        noncompetitive.append(nc)

    capital_projects = _rows(conn, "SELECT * FROM capital_project ORDER BY name")

    suspended_firms = [
        _drop(firm, "id")
        for firm in _rows(conn, "SELECT * FROM suspended_firm ORDER BY supplier_name_raw, council_authority")
    ]

    suppliers = [
        _parse_json(dict(s), "variants")
        for s in _rows(conn, "SELECT * FROM supplier ORDER BY display_name")
    ]

    sources = _rows(
        conn,
        "SELECT source, status, finished_at, rows_fetched, rows_upserted FROM sync_run ORDER BY id",
    )

    pdf_cols = [
        r[1]
        for r in conn.execute("PRAGMA table_info(background_pdf)")
        if r[1] not in ("id", "text", "local_path")
    ]
    pdfs_by_ref: dict[str, list] = {}
    for pdf in _rows(
        conn,
        f"SELECT {', '.join(pdf_cols)} FROM background_pdf "
        "WHERE reference IS NOT NULL ORDER BY reference, url",
    ):
        pdfs_by_ref.setdefault(pdf["reference"], []).append(pdf)

    for ci in council_items:
        ci["background_pdfs"] = pdfs_by_ref.get(ci["reference"], [])
        ci["bids"] = bids_by_ref.get(ci["reference"], [])

    buyers_out = []
    for buyer in _rows(conn, "SELECT * FROM buyer ORDER BY slug"):
        bid_ = buyer["id"]
        buyers_out.append(
            _drop(buyer, "id")
            | {
                "solicitations": [
                    _drop(r, "id", "buyer_id")
                    for r in _rows(
                        conn,
                        f"SELECT * FROM agency_solicitation WHERE buyer_id={bid_} ORDER BY native_ref",
                    )
                ],
                "portal_listings": [
                    _drop(r, "id", "buyer_id")
                    for r in _rows(
                        conn,
                        f"SELECT * FROM portal_listing WHERE buyer_id={bid_} ORDER BY portal_url",
                    )
                ],
                "bonfire_documents": [
                    _drop(r, "id", "buyer_id")
                    for r in _rows(
                        conn,
                        f"SELECT * FROM bonfire_document WHERE buyer_id={bid_} "
                        "ORDER BY portal_url, filename, sha256, source_url",
                    )
                ],
                "awards": [
                    _drop(r, "id", "buyer_id")
                    for r in _rows(
                        conn,
                        f"SELECT * FROM agency_award WHERE buyer_id={bid_} "
                        "ORDER BY native_ref, supplier_name_raw, lot",
                    )
                ],
                "bids": [
                    _drop(r, "id", "buyer_id")
                    for r in _rows(
                        conn,
                        f"SELECT * FROM agency_bid WHERE buyer_id={bid_} "
                        "ORDER BY native_ref, bidder_name_raw, lot",
                    )
                ],
            }
        )

    return {
        "meta": {
            "generated_at": generated_at,
            "counts": db.counts(conn),
            "sources": sources,
            "attribution": _attribution(),
        },
        "solicitations": solicitations,
        "noncompetitive": noncompetitive,
        "suspended_firms": suspended_firms,
        "suppliers": suppliers,
        "capital_projects": capital_projects,
        "council_items": council_items,
        "buyers": buyers_out,
        "unlinked_ariba_postings": unlinked_postings,
        "unlinked_awards": unlinked_awards,
        "unlinked_bids": unlinked_bids,
    }

import argparse
from functools import partial
import json
import os
from pathlib import Path
import sqlite3
import sys

import httpx

from toronto_bids import __version__, config, nightly, notify, pipeline
from toronto_bids.export.bundle import export_all
from toronto_bids.extraction import CORPORA
from toronto_bids.http import HttpClient
from toronto_bids.sources.bonfire import DOCUMENT_KINDS
from toronto_bids.store import db

# Re-exported test seams used by CLI/nightly unit tests.
_is_first_of_month = nightly.is_first_of_month
_run_step = nightly._run_step
_open_db = nightly._open_db


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tb", description="Toronto Bids scraper")
    parser.add_argument("--version", action="version", version=f"tb {__version__}")
    sub = parser.add_subparsers(dest="command")

    p_sync = sub.add_parser("sync", help="Fetch core City feeds into the local store")
    p_sync.add_argument("--only", help="Comma-separated source names to run")

    sub.add_parser("status", help="Show row counts and last run per source")

    p_export = sub.add_parser("export", help="Write JSON, CSV, Parquet, and frozen SQLite exports")
    p_export.add_argument("--out", help="Output path (default: <DATA_DIR>/export/bids.json)")

    p_manifest = sub.add_parser("manifest", help="Write manifest.json with file sizes for release assets")
    p_manifest.add_argument("files", nargs="+", help="Artifact files to size")
    p_manifest.add_argument("--out", required=True, help="Output path for manifest.json")

    p_record = sub.add_parser("record-step", help="Record a sync_run row for an external deploy step")
    p_record.add_argument("name", help="Step name, e.g. 'publish' or 'r2_mirror'")
    p_record.add_argument("status", choices=["ok", "failed"])
    p_record.add_argument("--error", help="Error detail for status=failed")

    sub.add_parser("nightly", help="Run the full scheduled pipeline, export, and post Slack summary")

    p_amounts = sub.add_parser("amounts", help="Inspect unparseable raw amount strings")
    p_amounts.add_argument("action", choices=["unlabelled"])

    p_council = sub.add_parser("enrich-council", help="Fetch TMMIS decisions/PDFs for suspended firms")
    p_council.add_argument("--virtual-display", action="store_true", help="Run headed Chromium under Xvfb")

    p_awards = sub.add_parser("enrich-awards", help="Download and extract City Award Summary Forms")
    p_awards.add_argument("--download", action="store_true", help="Fetch new PDFs before extracting")

    p_committee = sub.add_parser("enrich-committee-awards", help="Archive bids from committee/Council award reports")
    p_committee.add_argument("--scrape", action="store_true", help="Refresh voting records and download PDFs")
    p_committee.add_argument("--virtual-display", action="store_true", help="Run headed Chromium under Xvfb")

    p_ariba = sub.add_parser("enrich-ariba-attachments", help="Capture or index open Ariba attachment bundles")
    p_ariba.add_argument("--capture", action="store_true", help="Capture open postings via Chromium")
    p_ariba.add_argument("--ingest", metavar="DIR", help="Index Doc*.zip bundles already in DIR")
    p_ariba.add_argument("--headless", action="store_true", help="Run Chromium headless")
    p_ariba.add_argument("--reindex", action="store_true", help="Rebuild index from bundles on disk")
    p_ariba.add_argument("--virtual-display", action="store_true", help="Run headed Chromium under Xvfb")
    p_ariba.add_argument("--document", action="append", metavar="N", help="Capture only this open document number")

    p_review = sub.add_parser("import-reviewed", help="Import reviewed records from verified local documents")
    p_review.add_argument("collection", choices=_reviewed_collections())

    p_ag = sub.add_parser("enrich-agencies", help="Capture agency board reports and bids&tenders portals")
    p_ag.add_argument("--only", choices=list(nightly.AGENCY_BODIES), help="Run one agency instead of all")
    p_ag.add_argument("--fetch", action="store_true", help="Fetch new board PDFs over HTTP")
    p_ag.add_argument("--scrape", action="store_true", help="Discover TMMIS agendas via Chromium (implies --fetch)")
    p_ag.add_argument("--virtual-display", action="store_true", help="Run headed Chromium under Xvfb")
    p_ag.add_argument("--portal", action="store_true", help="Capture permitted bids&tenders portal listings")
    p_ag.add_argument("--record", action="store_true", help="With --portal, also save raw JSON snapshots")

    p_bonfire = sub.add_parser("capture-bonfire-listings", help="Capture public Bonfire portal listings")
    p_bonfire.add_argument("--only", choices=[p["slug"] for p in config.BONFIRE_PORTALS])

    details = sub.add_parser("capture-bonfire-details", help="Capture award notices and supporting files")
    details.add_argument("--only", choices=[p["slug"] for p in config.BONFIRE_PORTALS])
    details.add_argument("--opportunity", help="Exact URL of one archived public Bonfire listing")
    details.add_argument("--limit", type=int, default=20)
    details.add_argument("--storage-state", type=Path, help="Private Playwright session file outside the repository")
    details.add_argument("--headed", action="store_true")
    details.add_argument("--refresh", action="store_true", help="Revisit completed opportunities")

    listing_check = sub.add_parser("verify-bonfire-listings", help="Replay a public Bonfire listing capture offline")
    listing_check.add_argument("folder", type=Path, help="Saved Bonfire buyer directory")
    listing_check.add_argument("--on", required=True, help="UTC date or landing manifest SHA-256")
    listing_check.add_argument("--compare", metavar="EARLIER", help="Earlier UTC date or landing manifest SHA-256")
    listing_check.add_argument("--database", type=Path, help="Check against a saved release read-only")

    check = sub.add_parser("verify-bonfire-details", help="Check capture receipts against the archive offline")
    check.add_argument("--only", choices=[p["slug"] for p in config.BONFIRE_PORTALS])
    check.add_argument("--database", type=Path, help="Read a saved SQLite release instead of the working database")

    p_docs = sub.add_parser("archive-bonfire-document", help="Archive a publisher file for an existing Bonfire listing")
    p_docs.add_argument("--opportunity", required=True)
    p_docs.add_argument("--source-url", required=True)
    p_docs.add_argument("--kind", required=True, choices=DOCUMENT_KINDS)
    p_docs.add_argument("--file", type=Path, required=True)

    p_bt = sub.add_parser("capture-bids-tenders", help="Snapshot a permitted bids&tenders portal without Board extraction")
    p_bt.add_argument("--only", required=True, choices=[p["slug"] for p in config.BIDS_TENDERS_PORTALS if p["enabled"]])

    p_calendar = sub.add_parser("verify-trca-calendar", help="Check eSCRIBE minutes against local archived PDFs")
    p_calendar.add_argument("calendars", nargs="+", type=Path, help="Saved GetCalendarMeetings JSON files")
    p_calendar.add_argument("--compare", type=Path, action="append", default=[],
                            help="Earlier calendar whose meetings and PDF links must remain present (repeatable)")
    p_calendar.add_argument("--database", type=Path, default=config.DB_PATH, help="SQLite archive to read")
    p_calendar.add_argument("--reports-dir", type=Path, default=config.TRCA_REPORTS_DIR, help="Local TRCA document folder")
    p_calendar.add_argument("--attachments-dir", type=Path,
                            help="Check attachments on saved Agenda, PostAgenda, Merged and PostMinutes pages")
    p_calendar.add_argument("--compare-attachments-dir", type=Path,
                            help="Earlier meeting pages corresponding to --compare, for use with --attachments-dir")

    p_verify = sub.add_parser("verify-bids-tenders", help="Verify a completed public listing snapshot offline")
    p_verify.add_argument("manifest", type=Path)
    p_verify.add_argument("--compare", type=Path, metavar="EARLIER", help="Compare with an earlier verified capture")
    p_verify.add_argument("--database", type=Path, help="Also compare with a saved SQLite release read-only")

    sub.add_parser("backfill-portal-metadata", help="Fill missing buyer labels, result notices and MERX publication dates from held responses")

    p_merx = sub.add_parser("capture-merx", help="Capture public MERX listings and award/bid result tabs")
    p_merx.add_argument("--only", choices=[p["slug"] for p in config.MERX_PORTALS])
    p_merx.add_argument("--backfill", action="store_true", help="Walk full history instead of recent window")
    p_merx.add_argument("--resume", action="store_true", help="Reuse cached historical pages during backfill")
    p_merx.add_argument("--details", action="store_true", help="Fetch bid-results and award detail tabs")
    p_merx.add_argument("--section", choices=["open", "closed", "results", "awarded"], action="append")
    p_merx.add_argument("--keywords", help="Capture a bounded buyer-scoped search query")
    p_merx.add_argument("--query", action="append", default=[], help="Additional backfill search query")
    p_merx.add_argument("--max-requests", type=int, default=300, help="Per-buyer request budget (default 300)")

    p_wf = sub.add_parser("capture-waterfront-awards", help="Fetch and extract Waterfront Toronto monthly awards")
    p_wf.add_argument("--limit", type=int, help="Max new LLM extraction requests (0 replays cache only)")

    p_extract = sub.add_parser("extract", help="Run LLM extraction for a document (--dry-run) or corpus")
    p_extract.add_argument("--dry-run", action="store_true", help="Print extraction result without storing")
    p_extract.add_argument("--corpus", choices=sorted(CORPORA), help="Extract documents in this corpus")
    p_extract.add_argument("--limit", type=int, help="Max documents to extract (0 uses only the local corpus cache)")
    p_extract.add_argument("--model", help="Override LLM model")
    p_extract.add_argument("--backfill", action="store_true", help="Backfill store tables from cache")
    p_extract.add_argument("--batch", action="store_true", help="Queue extraction through the selected provider")
    p_extract.add_argument("sha256", nargs="?", help="Single background_pdf sha256 (requires --dry-run)")

    p_batch = sub.add_parser("extraction-batches", help="Manage the selected provider's extraction batches")
    p_batch.add_argument(
        "action",
        choices=["status", "submit", "collect", "refresh", "acknowledge", "attach", "recover-upload", "retry", "list-remote"],
    )
    p_batch.add_argument("ids", nargs="*", help="attach: LOCAL_ID REMOTE_ID; retry: JOB_ID")
    p_batch.add_argument("--manifest", help="Publication handoff file for refresh/acknowledge")
    p_batch.add_argument("--limit", type=int, default=100, help="Max requests per submission (1-100)")

    return parser


def _cmd_record_step(args) -> int:
    conn = _open_db()
    try:
        run_id = db.start_sync_run(conn, args.name)
        db.finish_sync_run(conn, run_id, status=args.status, error=args.error)
    finally:
        conn.close()
    return 0


def _cmd_sync(args) -> int:
    conn = _open_db()
    http = HttpClient()
    only = [n.strip() for n in args.only.split(",")] if args.only else None
    if only is not None:
        known = {s.name for s in pipeline.default_sources()}
        unknown = [name for name in only if name not in known]
        if unknown:
            print(f"Warning: unknown source name(s): {', '.join(unknown)}")
    try:
        failures = pipeline.sync(conn, http, only=only)
        counts = db.counts(conn)
        print("Row counts:", ", ".join(f"{k}={v}" for k, v in counts.items()))
        for name, error in failures:
            print(f"FAILED  {name}: {error}", file=sys.stderr)
        print("Sync complete" if not failures else f"Sync finished with {len(failures)} failed source(s)")
    finally:
        http.close()
        conn.close()
    return 1 if failures else 0


def _cmd_status(_args) -> int:
    conn = _open_db()
    try:
        for table, n in db.counts(conn).items():
            print(f"{table:20s} {n}")
        runs = db.last_runs(conn)
        if runs:
            print("\nLast run per source:")
            for r in runs:
                line = f"  {r['source']:22s} {r['status']:8s} {r['started_at']}  rows={r['rows_upserted']}"
                print(line + (f"\n    error: {r['error']}" if r["error"] else ""))
    finally:
        conn.close()
    return 0


def _cmd_export(args) -> int:
    conn = _open_db()
    try:
        out_path = Path(args.out) if args.out else config.DATA_DIR / "export" / "bids.json"
        result = export_all(conn, out_path)
        counts = db.counts(conn)
        buyers = counts.get("buyer", 0)
        detail = (
            f"{counts['solicitation']} solicitations + {buyers} agency buyer(s)"
            if buyers
            else f"{counts['solicitation']} solicitations"
        )
        print(f"Wrote Parquet + CSV bulk exports to {result['export_dir']}")
        print(f"Exported {detail} to {result['json_path']}")
        print(f"Wrote schema dictionary to {result['schema_path']}")
    finally:
        conn.close()
    return 0


def _cmd_manifest(args) -> int:
    from toronto_bids.export.schema_export import build_manifest_document

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    document = build_manifest_document(args.files)
    out_path.write_text(json.dumps(document, indent=2), encoding="utf-8")
    print(f"Wrote manifest ({len(document['artifacts'])} artifacts) to {out_path}")
    return 0


def _cmd_nightly(args) -> int:
    from toronto_bids.batch_extraction import configured_batching, nightly_batching

    try:
        enabled = configured_batching()
    except ValueError as exc:
        report = {"ok": False, "failures": [("batch configuration", str(exc))]}
        text = notify.summarize(report)
        print(text)
        notify.post(text, log=lambda m: print(m, file=sys.stderr))
        return 1
    with nightly_batching(enabled=enabled):
        return nightly.run_nightly(args)


def _cmd_amounts(_args) -> int:
    from toronto_bids.linking.amount_labels import load_labels, unlabelled_amounts

    conn = _open_db()
    try:
        pending = unlabelled_amounts(conn)
        if not pending:
            print(f"No unlabelled amounts ({len(load_labels())} labels in data/amount_labels.toml).")
            return 0
        print(f"{len(pending)} amount string(s) with no parse and no label:\n")
        print(f"  {'table':16s} {'rows':>5s}  raw")
        for row in pending:
            print(f"  {row['table']:16s} {row['rows']:5d}  {row['raw']!r}")
        print("\nAdd a verdict for each to toronto_bids/data/amount_labels.toml.")
    finally:
        conn.close()
    return 1


def _cmd_enrich_council(args) -> int:
    from toronto_bids.sources.council import enrich_council, fetch_agenda_item

    conn = _open_db()
    http = HttpClient()
    fetch = partial(fetch_agenda_item, virtual_display=args.virtual_display)
    try:
        n = enrich_council(conn, http, fetch=fetch)
        counts = db.counts(conn)
        print(f"Enriched {n} council items; background_pdf={counts['background_pdf']}")
    finally:
        http.close()
        conn.close()
    return 0


def _cmd_enrich_awards(args) -> int:
    from toronto_bids.sources.award_summary import download_award_summaries, store_award_summary_bids

    conn = _open_db()
    download_failures: list[tuple[str, str]] = []
    out = lambda m: print(m, flush=True)
    try:
        before = conn.execute("SELECT COUNT(*) FROM bid").fetchone()[0]
        if args.download:
            http = HttpClient()
            try:
                n = download_award_summaries(conn, http, log=out, failures=download_failures)
                print(f"  award summary forms archived: {n}")
            finally:
                http.close()
        else:
            n = conn.execute(
                "SELECT COUNT(*) FROM background_pdf WHERE kind='award_summary' AND text IS NOT NULL"
            ).fetchone()[0]
            if not n:
                print("No Award Summary Forms on disk — run with --download to fetch them.")
        src_before = nightly.bid_count(conn, "award_summary")
        store_award_summary_bids(conn, log=out)
        print(f"  bids from award summaries   : {nightly.bid_delta(src_before, nightly.bid_count(conn, 'award_summary'))}")
        after = conn.execute("SELECT COUNT(*) FROM bid").fetchone()[0]
        print(f"\nBids: {before} -> {after} ({after - before:+d})")
        if download_failures:
            for name, err in download_failures:
                print(f"FAILED  {name}: {err}", file=sys.stderr)
            return 1
    finally:
        conn.close()
    return 0


def _cmd_enrich_ariba_attachments(args) -> int:
    from toronto_bids.sources import ariba_attachments as aa

    conn = _open_db()
    out = lambda m: print(m, flush=True)
    try:
        before = conn.execute("SELECT COUNT(*) FROM ariba_attachment").fetchone()[0]
        if args.reindex:
            print(f"  bundles reindexed: {aa.reindex_bundles(conn, log=out)}")
        elif args.ingest:
            print(f"  bundles ingested: {aa.ingest_downloads(conn, args.ingest, log=out)}")
        elif args.capture:
            try:
                n = aa.capture_attachments(
                    conn, log=out, headless=args.headless,
                    virtual_display=args.virtual_display, only=args.document,
                )
            except ValueError as exc:
                print(f"  refused --document: {exc}", file=sys.stderr)
                return 2
            print(f"  bundles captured: {n}")
        else:
            open_n = len(aa.open_solicitation_events(conn))
            docs = conn.execute("SELECT COUNT(DISTINCT document_number) FROM ariba_attachment").fetchone()[0]
            print(f"Open solicitations with Ariba link: {open_n}")
            print(f"Solicitations archived so far     : {docs}")
            return 0
        after = conn.execute("SELECT COUNT(*) FROM ariba_attachment").fetchone()[0]
        docs = conn.execute("SELECT COUNT(DISTINCT document_number) FROM ariba_attachment").fetchone()[0]
        print(f"\nIndexed files: {before} -> {after} ({after - before:+d}) across {docs} solicitation(s)")
    finally:
        conn.close()
    return 0


def _reviewed_collections():
    from toronto_bids.linking import archived_calls, ep_city
    from toronto_bids.sources import (
        ttc_authorizations, ttc_changes, ttc_commission, ttc_confirmations, ttc_direct, ttc_expenditures, ttc_review, ttc_schedules,
        ttc_stages, ttc_submissions,
        tchc_awards, tchc_consulting, tchc_pac, tchc_votes, tshc_review,
        ep_consulting, ep_history, ep_review, zoo_calls, zoo_consulting, zoo_history,
        bonfire_publishers, city_bid_tables, city_panel, city_prices, city_submissions,
        createto_history, createto_review,
        highland_creek, joint_fuel,
        taf_review, tpasc_review, tpl_archives, tpl_highlights, tpl_history, tplc_history,
        tpsb_minutes, tpsb_review, trca_board, trca_review, waterfront_review,
    )

    return {
        "createto": ("createto", createto_review.import_history),
        "createto-history": ("createto", createto_history.import_history),
        "tplc-history": ("createto", tplc_history.import_history),
        "bonfire-files": (None, bonfire_publishers.import_files),
        "bonfire-reports": (None, bonfire_publishers.import_reports),
        "bonfire-decisions": (None, bonfire_publishers.import_decisions),
        "taf": (taf_review.BUYER, taf_review.import_history),
        "taf-rosters": (taf_review.BUYER, taf_review.import_rosters),
        "tpasc": ("toronto-pan-am-sports-centre", tpasc_review.import_history),
        "trca": ("trca", trca_review.import_history),
        "trca-attachments": (None, trca_board.import_attachments),
        "trca-packets": (None, trca_board.import_packets),
        "trca-1983-2012": ("trca", trca_review.import_minute_books),
        **{f"trca-{year}": ("trca", partial(trca_review.import_year, year=year))
           for year in trca_review.HISTORY_YEARS},
        "joint-fuel": ("toronto-transit-commission", joint_fuel.import_joint_fuel),
        "highland-creek": (None, highland_creek.import_highland_creek),
        "archived-calls": (None, archived_calls.import_links),
        "city-bid-prices": (None, city_prices.import_prices),
        "city-panel-review": (None, city_panel.import_review),
        "city-bid-tables": (None, city_bid_tables.import_review),
        "city-submissions": (None, city_submissions.import_submissions),
        "ttc-history": ("toronto-transit-commission", ttc_review.import_history),
        "ttc-minutes": ("toronto-transit-commission", ttc_review.import_minutes),
        "ttc-confirmations": ("toronto-transit-commission", ttc_confirmations.import_history),
        "ttc-commission": ("toronto-transit-commission", ttc_commission.import_history),
        "ttc-changes": ("toronto-transit-commission", ttc_changes.import_history),
        "ttc-direct": ("toronto-transit-commission", ttc_direct.import_history),
        "ttc-submissions": ("toronto-transit-commission", ttc_submissions.import_history),
        "ttc-stages": ("toronto-transit-commission", ttc_stages.import_history),
        "ttc-schedules": ("toronto-transit-commission", ttc_schedules.import_history),
        "ttc-expenditures": ("toronto-transit-commission", ttc_expenditures.import_history),
        "ttc-authorizations": ("toronto-transit-commission", ttc_authorizations.import_history),
        "tshc": ("toronto-community-housing", tshc_review.import_history),
        "tchc-awards": ("toronto-community-housing", tchc_awards.import_awards),
        "tchc-history": ("toronto-community-housing", tchc_awards.import_legacy),
        "tchc-votes": ("toronto-community-housing", tchc_votes.import_votes),
        "tchc-pac": ("toronto-community-housing", tchc_pac.import_pac),
        "housing-consulting": ("toronto-community-housing", tchc_consulting.import_orders),
        "tpl": ("toronto-public-library", tpl_history.import_history),
        "tpl-history": ("toronto-public-library", tpl_archives.import_history),
        "tpl-tenders": ("toronto-public-library", tpl_archives.import_tenders),
        "tpl-highlights": ("toronto-public-library", tpl_highlights.import_history),
        "tpsb": ("toronto-police-service", tpsb_review.import_history),
        "tpsb-minutes": ("toronto-police-service", tpsb_minutes.import_history),
        "ep": ("exhibition-place", ep_review.import_results),
        "ep-history": ("exhibition-place", ep_history.import_history),
        "ep-consulting": ("exhibition-place", ep_consulting.import_orders),
        "ep-tender-169": (None, ep_city.isolate),
        "zoo": ("toronto-zoo", zoo_history.import_history),
        "zoo-calls": ("toronto-zoo", zoo_calls.import_history),
        "zoo-consulting": ("toronto-zoo", zoo_consulting.import_orders),
        "waterfront": ("waterfront-toronto", waterfront_review.import_history),
        "waterfront-rosters": ("waterfront-toronto", waterfront_review.import_rosters),
    }


def _cmd_import_reviewed(args) -> int:
    from toronto_bids.buyers import DEFAULT_BUYERS
    from toronto_bids.linking.supplier import build_supplier_dimension

    slug, load = _reviewed_collections()[args.collection]
    conn = _open_db()
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            if slug and not conn.execute("SELECT 1 FROM buyer WHERE slug=?", (slug,)).fetchone():
                buyer = next(b for b in DEFAULT_BUYERS if b.slug == slug)
                db.upsert_row(conn, buyer, overwrite=False)
            added = load(conn, config.DATA_DIR)
            if any(count for table, count in added.items() if table not in ("solicitation_link", "background_pdf", "bonfire_document")):
                build_supplier_dimension(conn)
        print(json.dumps(added, indent=2))
        return 0
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"Reviewed import ({args.collection}): {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()


def _cmd_enrich_agencies(args) -> int:
    from toronto_bids.buyers import seed_buyers
    from toronto_bids.linking.supplier import build_supplier_dimension

    conn = _open_db()
    out = lambda m: print(m, flush=True)
    failures: list[tuple[str, str]] = []
    try:
        seed_buyers(conn)
        bodies = [args.only] if args.only else list(nightly.AGENCY_BODIES)
        failures.extend(
            nightly.capture_agency_bodies(
                conn, bodies=bodies, fetch=args.fetch, scrape=args.scrape,
                virtual_display=args.virtual_display, out=out,
            )
        )
        if args.portal:
            try:
                from toronto_bids.sources.bids_tenders import run_portal_capture

                portal_slug = {"trca": "trca", "zoo": "toronto-zoo"}.get(args.only)
                if args.only and portal_slug is None:
                    print(f"  portal listings: {args.only} has no bids&tenders portal — skipping")
                else:
                    res = run_portal_capture(
                        conn, record=args.record, only={portal_slug} if portal_slug else None, log=out
                    )
                    print(f"  portal listings: {res}")
                    for slug, v in res.items():
                        if isinstance(v, str) and v.startswith("FAILED"):
                            failures.append((f"portal:{slug}", v))
            except Exception as exc:
                failures.append(("portal", str(exc)))
        try:
            print(f"  suppliers: {build_supplier_dimension(conn)}")
        except Exception as exc:
            failures.append(("supplier_linking", str(exc)))
    finally:
        conn.close()
    for name, error in failures:
        print(f"FAILED  {name}: {error}", file=sys.stderr)
    return 1 if failures else 0


def _cmd_enrich_committee_awards(args) -> int:
    from toronto_bids.linking.supplier import build_supplier_dimension
    from toronto_bids.sources.committee_awards import (
        award_items_from_voting_record,
        discover_report_urls,
        download_committee_reports,
        fetch_voting_records,
        store_committee_bids,
    )

    conn = _open_db()
    out = lambda m: print(m, flush=True)
    failures: list[tuple[str, str]] = []
    try:
        if args.scrape:
            http = HttpClient()
            try:
                csvs = fetch_voting_records(http)
                items, seen = [], set()
                for text in csvs:
                    for item in award_items_from_voting_record(text):
                        if item["document_number"] not in seen:
                            seen.add(item["document_number"])
                            items.append(item)
                have_bids = {
                    r[0]
                    for r in conn.execute("SELECT DISTINCT document_number FROM bid WHERE document_number IS NOT NULL")
                }
                spine = {r[0] for r in conn.execute("SELECT document_number FROM solicitation")}
                items = [i for i in items if i["document_number"] in spine and i["document_number"] not in have_bids]
                url_map = discover_report_urls(
                    items, config.COMMITTEE_ITEMS_DIR, virtual_display=args.virtual_display, log=out
                )
                by_doc = {i["reference"]: i["document_number"] for i in items}
                url_to_doc = {url: by_doc[ref] for ref, url in url_map.items() if ref in by_doc}
                print(f"  reports downloaded: {download_committee_reports(conn, http, url_to_doc, log=out)}")
            except Exception as exc:
                failures.append(("scrape", str(exc)))
            finally:
                http.close()

        try:
            before = nightly.bid_count(conn, "committee_award")
            store_committee_bids(conn, log=out)
            print(f"  committee bids: {nightly.bid_delta(before, nightly.bid_count(conn, 'committee_award'))}")
        except Exception as exc:
            failures.append(("store_committee_bids", str(exc)))

        try:
            print(f"  suppliers: {build_supplier_dimension(conn)}")
        except Exception as exc:
            failures.append(("supplier_linking", str(exc)))
    finally:
        conn.close()
    for name, error in failures:
        print(f"FAILED  {name}: {error}", file=sys.stderr)
    return 1 if failures else 0


def _cmd_capture_listings(args) -> int:
    if args.command == "capture-bids-tenders":
        from toronto_bids.sources.bids_tenders import run_portal_capture as capture
    else:
        from toronto_bids.sources.bonfire import run_bonfire_capture as capture

    conn = _open_db()
    try:
        results = capture(
            conn, only=[args.only] if args.only else None, log=lambda m: print(m, flush=True)
        )
        if args.command == "capture-bids-tenders" and not results.get(args.only):
            print(f"No listings to snapshot for {args.only}", file=sys.stderr)
            return 1
        return int(any(isinstance(v, str) and v.startswith("FAILED") for v in results.values()))
    finally:
        conn.close()


def _cmd_bonfire_details(args) -> int:
    import fcntl
    from playwright.sync_api import Error as BrowserError
    from toronto_bids.linking.supplier import build_supplier_dimension
    from toronto_bids.sources.bonfire_details import capture_details

    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    with (config.DATA_DIR / ".pipeline.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Another archive job owns the pipeline lock", file=sys.stderr)
            return 1
        conn = _open_db()
        try:
            reports = capture_details(
                conn, config.DATA_DIR, only=args.only, opportunity=args.opportunity,
                limit=args.limit, storage_state=args.storage_state or os.getenv("BONFIRE_STORAGE_STATE"),
                refresh=args.refresh, headed=args.headed, log=lambda line: print(line, file=sys.stderr),
            )
            if any(r["award_rows"] for r in reports):
                build_supplier_dimension(conn)
            print(json.dumps(reports, indent=2))
            return int(any(r["state"] != "complete" for r in reports))
        except BrowserError:
            print("Could not use Chromium or the supplied Bonfire session", file=sys.stderr)
            return 1
        except (OSError, ValueError, sqlite3.Error) as exc:
            print(f"Bonfire capture failed: {exc}", file=sys.stderr)
            return 1
        finally:
            conn.close()


def _cmd_verify_bonfire_listings(args) -> int:
    from toronto_bids.sources.bonfire_snapshot import verify_snapshot

    try:
        report = verify_snapshot(args.folder, args.on, args.database, compare=args.compare)
    except (OSError, ValueError, TypeError, KeyError, OverflowError, sqlite3.Error) as exc:
        print(f"Bonfire listing verification failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


def _cmd_verify_bonfire_details(args) -> int:
    from toronto_bids.sources.bonfire_details import verify_details

    database = args.database or config.DB_PATH
    try:
        conn = sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            conn.row_factory = sqlite3.Row
            report = verify_details(conn, config.DATA_DIR, only=args.only)
        finally:
            conn.close()
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"Bonfire verification failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return int(bool(report["missing_buyers"]) or not report["opportunities"]
               or any(row["state"] != "complete" for row in report["opportunities"]))


def _cmd_archive_bonfire_document(args) -> int:
    from toronto_bids.sources.bonfire import archive_document

    conn = _open_db()
    try:
        report = archive_document(conn, config.DATA_DIR, args.opportunity, args.source_url, args.kind, args.file)
        print(json.dumps(report, indent=2))
        return 0
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"Bonfire archive failed: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()


def _cmd_verify_calendar(args) -> int:
    from toronto_bids.sources.trca_calendar import verify

    try:
        report = verify(args.calendars, args.database, args.reports_dir, compare=args.compare,
                        attachments_dir=args.attachments_dir, compare_attachments_dir=args.compare_attachments_dir)
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as exc:
        print(f"TRCA calendar verification failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return int(not report["verified"])


def _cmd_verify_snapshot(args) -> int:
    from toronto_bids.sources.bids_tenders import verify_snapshot

    try:
        print(json.dumps(verify_snapshot(args.manifest, args.database, compare=args.compare), indent=2))
        return 0
    except (OSError, ValueError, TypeError, OverflowError, sqlite3.Error) as exc:
        print(f"Snapshot verification failed: {exc}", file=sys.stderr)
        return 1


def _cmd_backfill_portal_metadata(args) -> int:
    from toronto_bids.sources.portal_metadata import backfill

    conn = _open_db()
    try:
        print(json.dumps(backfill(conn), indent=2))
        return 0
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"Portal metadata: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()


def _cmd_capture_merx(args, parser) -> int:
    from toronto_bids.sources.merx import capture_portal

    if args.resume and not args.backfill:
        parser.error("--resume requires --backfill")
    if args.max_requests < 1:
        parser.error("--max-requests must be positive")
    conn = _open_db()
    failed = False
    try:
        for portal in config.MERX_PORTALS:
            if not portal["enabled"] or (args.only and args.only != portal["slug"]):
                continue
            try:
                report = capture_portal(
                    conn, portal, backfill=args.backfill, resume=args.resume,
                    details=args.details, sections=args.section, queries=args.query,
                    keyword=args.keywords, max_requests=args.max_requests,
                    log=lambda m: print(m, flush=True),
                )
                print(json.dumps(report, indent=2))
                failed |= bool(report["failures"] or report["detail_gaps"])
            except Exception as exc:
                print(f"FAILED merx:{portal['slug']}: {exc}", file=sys.stderr)
                failed = True
        return int(failed)
    finally:
        conn.close()


def _cmd_capture_waterfront(args, parser) -> int:
    from toronto_bids.linking.supplier import build_supplier_dimension
    from toronto_bids.sources.waterfront import capture_awards

    if args.limit is not None and args.limit < 0:
        parser.error("--limit must be nonnegative")
    conn = _open_db()
    http = HttpClient()
    try:
        result = capture_awards(conn, http, limit=args.limit, log=lambda m: print(m, flush=True))
        build_supplier_dimension(conn)
        print(
            f"{result['blocks']} blocks; {result['months']} months; "
            f"{result['awards']} awards; {len(result['failures'])} failed months"
        )
        for source, error in result["failures"]:
            print(f"{source}: {error}", file=sys.stderr)
        return 1 if result["failures"] else 0
    finally:
        http.close()
        conn.close()


def _cmd_extract(args) -> int:
    from toronto_bids.extract import EXTRACTOR_VERSION, ExtractionClient
    from toronto_bids.extraction import backfill_from_extraction, extract_corpus

    if args.backfill and not args.corpus:
        print("--backfill requires --corpus", file=sys.stderr)
        return 1
    if args.limit is not None and (args.limit < 0 or not args.corpus):
        print("--limit requires --corpus and a nonnegative value", file=sys.stderr)
        return 1
    if args.batch and args.limit == 0:
        print("Offline replay (--limit 0) cannot submit --batch jobs", file=sys.stderr)
        return 1
    if args.batch:
        if not args.corpus or args.dry_run:
            print("--batch requires --corpus and cannot be combined with --dry-run", file=sys.stderr)
            return 1
        from toronto_bids.batch_extraction import BatchQueue, nightly_batching

        try:
            queue = BatchQueue()
            with nightly_batching(enabled=True):
                rc = _cmd_extract(argparse.Namespace(**(vars(args) | {"batch": False})))
                if rc == 2:
                    print(json.dumps(queue.submit()))
                return rc
        except (ValueError, TypeError, httpx.HTTPError, sqlite3.Error, OSError) as exc:
            print(f"Batch extraction: {exc}", file=sys.stderr)
            return 1

    if args.corpus:
        print(f"Extractor version: {EXTRACTOR_VERSION}")
        print(f"Corpus: {args.corpus}")
        conn = _open_db()
        try:
            rc = 0
            if args.limit == 0:
                print("Offline replay, no extraction requests")
            else:
                client = ExtractionClient(models=[args.model] if args.model else None)
                stats = extract_corpus(conn, args.corpus, client=client, limit=args.limit, log=print)
                print("\nResults:")
                for key, val in stats.items():
                    print(f"  {key}: {val}")
                rc = 1 if stats["errors"] else 2 if stats["pending"] else 0
            if args.backfill:
                from toronto_bids.linking.supplier import build_supplier_dimension

                before = conn.total_changes
                result = backfill_from_extraction(conn, args.corpus, log=print)
                if conn.total_changes != before:
                    with conn:
                        build_supplier_dimension(conn)
                print(f"\nBackfill ({args.corpus}):")
                for key, val in result.items():
                    print(f"  {key}: {val}")
            return rc
        except (ValueError, RuntimeError, sqlite3.Error) as exc:
            print(f"Extraction ({args.corpus}): {exc}", file=sys.stderr)
            return 1
        finally:
            conn.close()

    if not args.sha256:
        print("Provide either --corpus or a sha256 argument", file=sys.stderr)
        return 1
    if not args.dry_run:
        print("Single-document extraction requires --dry-run", file=sys.stderr)
        return 1

    conn = _open_db()
    try:
        row = conn.execute("SELECT sha256, text FROM background_pdf WHERE sha256=?", (args.sha256,)).fetchone()
        if row is None or not row["text"]:
            print(f"No text found for background_pdf sha256={args.sha256}", file=sys.stderr)
            return 1
        print(f"Extractor version: {EXTRACTOR_VERSION}")
        print(f"Document text: {len(row['text'])} chars")
        client = ExtractionClient(models=[args.model] if args.model else None)
        print(json.dumps(client.extract(row["text"]), indent=2))
        return 0
    finally:
        conn.close()


def _cmd_extraction_batches(args) -> int:
    from toronto_bids.batch_extraction import BatchQueue

    try:
        queue = BatchQueue()
        if args.action == "status":
            print(json.dumps(dict(queue.status(), requests=queue.jobs()), indent=2))
        elif args.action == "submit":
            print(json.dumps(queue.submit(limit=args.limit), indent=2))
        elif args.action in ("collect", "refresh"):
            conn = _open_db()
            try:
                if args.action == "refresh":
                    if not args.manifest:
                        raise ValueError("refresh requires --manifest")
                    from toronto_bids.batch_refresh import refresh

                    def _batch_export():
                        export_all(conn)
                        return 0

                    result = refresh(queue, conn, export=_batch_export, manifest_path=args.manifest)
                else:
                    result = queue.collect(conn)
                print(json.dumps(result, indent=2))
                return 1 if result["errors"] else 0
            finally:
                conn.close()
        elif args.action == "acknowledge":
            if not args.manifest:
                raise ValueError("acknowledge requires --manifest")
            manifest = json.loads(Path(args.manifest).read_text())
            documents = manifest.get("documents") if isinstance(manifest, dict) else None
            if not isinstance(documents, list) or any(not isinstance(d, str) for d in documents):
                raise ValueError("Invalid publication manifest")
            queue.acknowledge(documents)
            print(f"{len(documents)} documents acknowledged after publication")
        elif args.action == "attach":
            if len(args.ids) != 2:
                raise ValueError("attach requires LOCAL_ID REMOTE_ID")
            queue.attach(*args.ids)
            print("Receipt attached; run extraction-batches collect")
        elif args.action == "recover-upload":
            if len(args.ids) != 1:
                raise ValueError("recover-upload requires LOCAL_ID")
            queue.recover_upload(args.ids[0])
            print("Unsubmitted upload released. Retry individual jobs explicitly.")
        elif args.action == "retry":
            if len(args.ids) != 1:
                raise ValueError("retry requires JOB_ID")
            queue.retry(args.ids[0])
            print("Failed request requeued; run extraction-batches submit")
        else:
            print(json.dumps(queue.list_remote(), indent=2))
        return 0
    except (ValueError, TypeError, httpx.HTTPError, sqlite3.Error, OSError) as exc:
        print(f"Batch extraction: {exc}", file=sys.stderr)
        return 1


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        "sync": _cmd_sync,
        "status": _cmd_status,
        "export": _cmd_export,
        "manifest": _cmd_manifest,
        "record-step": _cmd_record_step,
        "nightly": _cmd_nightly,
        "amounts": _cmd_amounts,
        "enrich-council": _cmd_enrich_council,
        "enrich-awards": _cmd_enrich_awards,
        "enrich-committee-awards": _cmd_enrich_committee_awards,
        "enrich-ariba-attachments": _cmd_enrich_ariba_attachments,
        "import-reviewed": _cmd_import_reviewed,
        "enrich-agencies": _cmd_enrich_agencies,
        "capture-bonfire-listings": _cmd_capture_listings,
        "archive-bonfire-document": _cmd_archive_bonfire_document,
        "capture-bonfire-details": _cmd_bonfire_details,
        "verify-bonfire-listings": _cmd_verify_bonfire_listings,
        "verify-bonfire-details": _cmd_verify_bonfire_details,
        "capture-bids-tenders": _cmd_capture_listings,
        "verify-trca-calendar": _cmd_verify_calendar,
        "verify-bids-tenders": _cmd_verify_snapshot,
        "backfill-portal-metadata": _cmd_backfill_portal_metadata,
        "extract": _cmd_extract,
        "extraction-batches": _cmd_extraction_batches,
    }
    if args.command == "capture-merx":
        return _cmd_capture_merx(args, parser)
    if args.command == "capture-waterfront-awards":
        return _cmd_capture_waterfront(args, parser)
    handler = dispatch.get(args.command)
    if handler is not None:
        return handler(args)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

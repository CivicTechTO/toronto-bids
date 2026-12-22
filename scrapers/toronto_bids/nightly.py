"""Nightly unattended pipeline orchestration and agency board capture helpers."""

from datetime import datetime
from functools import partial
import os
from pathlib import Path
import sys
import time
from zoneinfo import ZoneInfo

from toronto_bids import config, notify, pipeline
from toronto_bids.export.bundle import export_all
from toronto_bids.http import HttpClient
from toronto_bids.store import db

AGENCY_BODIES = ("trca", "zoo", "ep", "tpa", "ttc_tmmis", "tchc", "tpl", "tpsb")


def is_first_of_month(now=None) -> bool:
    """Monthly gate for council enrichment in America/Toronto time."""
    toronto = ZoneInfo("America/Toronto")
    current = datetime.now(toronto) if now is None else now.astimezone(toronto)
    return current.day == 1


def _open_db():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = db.connect(config.DB_PATH)
    db.init_db(conn)
    return conn


def _run_step(steps: list, failures: list, name: str, fn, conn=None):
    """Run and time one nightly step, recording status in steps, failures, and optional sync_run."""
    from toronto_bids.batch_extraction import pending_events

    pending_before = pending_events()
    t = time.monotonic()
    run_id = db.start_sync_run(conn, name) if conn is not None else None
    try:
        detail = fn()
        pending = pending_events() > pending_before
        if pending:
            detail = (detail + "; " if detail else "") + "extraction pending"
        steps.append(
            {
                "name": name,
                "status": "pending" if pending else "ok",
                "detail": detail or "",
                "seconds": time.monotonic() - t,
                "error": None,
            }
        )
        if run_id is not None:
            db.finish_sync_run(conn, run_id, status="pending" if pending else "ok")
    except Exception as exc:
        steps.append(
            {
                "name": name,
                "status": "fail",
                "detail": "",
                "seconds": time.monotonic() - t,
                "error": str(exc),
            }
        )
        failures.append((name, str(exc)))
        if run_id is not None:
            db.finish_sync_run(conn, run_id, status="failed", error=str(exc))
    return run_id


def _mark_if_swallowed_failures(steps, failures, conn, run_id, before: int) -> None:
    """Mark the last step failed when it appended per-item errors instead of raising."""
    if steps[-1]["status"] == "fail":
        return
    new = failures[before:]
    if not new:
        return
    steps[-1]["status"] = "fail"
    if run_id is not None:
        db.finish_sync_run(
            conn, run_id, status="failed", error="; ".join(f"{n}: {e}" for n, e in new)
        )


def _report_sources(conn, after_id: int) -> list:
    names = {s.name for s in pipeline.default_sources()} - {"schema_check"}
    return [r for r in db.sync_runs_since(conn, after_id) if r["source"] in names]


def _sync_detail(conn, after_id: int) -> str:
    rows = db.sync_runs_since(conn, after_id)
    if not rows:
        return "nothing recorded"
    pass_names = {name for name, _fn in pipeline.linking_passes()}
    checks = sum(1 for r in rows if r["source"] == "schema_check")
    passes = sum(1 for r in rows if r["source"] in pass_names)
    failed = sum(1 for r in rows if r["status"] != "ok")

    def n(count, singular, plural):
        return f"{count} {singular if count == 1 else plural}"

    parts = []
    if checks:
        parts.append("schema check" if checks == 1 else n(checks, "schema check", "schema checks"))
    parts.append(n(len(rows) - checks - passes, "source", "sources"))
    parts.append(n(passes, "pass", "passes"))
    if failed:
        parts.append(f"{failed} FAILED")
    return " · ".join(parts)


def bid_count(conn, source: str) -> int:
    return conn.execute("SELECT COUNT(*) FROM bid WHERE source=?", (source,)).fetchone()[0]


def bid_delta(before: int, after: int) -> str:
    return f"{after - before:+d} bids ({after} total)"


def _source_row_counts(conn, source: str) -> tuple[int, int, int]:
    return tuple(
        conn.execute(f"SELECT COUNT(*) FROM {table} WHERE source=?", (source,)).fetchone()[0]
        for table in ("agency_solicitation", "agency_award", "agency_bid")
    )


def _stored_line(label: str, got: dict, before: tuple[int, int, int], after: tuple[int, int, int]) -> str:
    line = (
        f"  {label} stored : {after[0]} solicitations ({after[0] - before[0]:+d}), "
        f"{after[1]} awards ({after[1] - before[1]:+d})"
    )
    upserts = [str(got["solicitations"]), str(got["awards"])]
    if "bids" in got:
        line += f", {after[2]} bids ({after[2] - before[2]:+d})"
        upserts.append(str(got["bids"]))
    return line + f"  [upserts {'/'.join(upserts)}]"


def _capture_http_board(conn, label, source, download_fn, store_fn, *, fetch, out, failures):
    if fetch:
        http = HttpClient()
        try:
            print(f"  {label} reports fetched : {download_fn(conn, http, log=out, failures=failures)}")
        finally:
            http.close()
    before = _source_row_counts(conn, source)
    got = store_fn(conn, log=out, failures=failures)
    print(_stored_line(label, got, before, _source_row_counts(conn, source)))


def _capture_tmmis_board(
    conn, label, source, scrape_fn, cached_fn, download_fn, store_fn, *,
    fetch, scrape, virtual_display, out, failures, accepts_failures=False,
):
    agendas = scrape_fn(virtual_display=virtual_display, log=out) if scrape else cached_fn()
    print(f"  {label} agendas : {len(agendas)} ({'scraped' if scrape else 'cached'})")
    if agendas and (fetch or scrape):
        http = HttpClient()
        try:
            kwargs = {"log": out, "failures": failures} if accepts_failures else {"log": out}
            print(f"  {label} reports fetched : {download_fn(conn, http, agendas, **kwargs)}")
        finally:
            http.close()
    before = _source_row_counts(conn, source)
    got = store_fn(conn, log=out, failures=failures)
    print(_stored_line(label, got, before, _source_row_counts(conn, source)))


def capture_agency_bodies(conn, *, bodies, fetch, scrape, virtual_display, out) -> list[tuple[str, str]]:
    """Capture enabled agency board reports in isolation and return any failures."""
    failures: list[tuple[str, str]] = []

    if "trca" in bodies:
        try:
            from toronto_bids.sources.trca_board import download_reports, store_trca_reports
            _capture_http_board(conn, "trca", "trca_board", download_reports, store_trca_reports,
                                fetch=fetch, out=out, failures=failures)
        except Exception as exc:
            failures.append(("trca", str(exc)))

    if "zoo" in bodies:
        try:
            from toronto_bids.sources.zoo_board import (
                cached_zb_agendas, download_zoo_reports, scrape_zb_agendas, store_zoo_reports,
            )
            _capture_tmmis_board(conn, "zoo", "zoo_board", scrape_zb_agendas, cached_zb_agendas,
                                 download_zoo_reports, store_zoo_reports, fetch=fetch, scrape=scrape,
                                 virtual_display=virtual_display, out=out, failures=failures)
        except Exception as exc:
            failures.append(("zoo", str(exc)))

    if "ep" in bodies:
        try:
            from toronto_bids.sources.ep_board import (
                cached_ep_agendas, download_ep_reports, scrape_ep_agendas, store_ep_reports,
            )
            _capture_tmmis_board(conn, "ep", "ep_board", scrape_ep_agendas, cached_ep_agendas,
                                 download_ep_reports, store_ep_reports, fetch=fetch, scrape=scrape,
                                 virtual_display=virtual_display, out=out, failures=failures)
        except Exception as exc:
            failures.append(("ep", str(exc)))

    if "tpa" in bodies:
        try:
            from toronto_bids.sources.tpa_board import (
                cached_pa_agendas, download_tpa_reports, scrape_pa_agendas, store_tpa_reports,
            )
            _capture_tmmis_board(conn, "tpa", "tpa_board", scrape_pa_agendas, cached_pa_agendas,
                                 download_tpa_reports, store_tpa_reports, fetch=fetch, scrape=scrape,
                                 virtual_display=virtual_display, out=out, failures=failures,
                                 accepts_failures=True)
        except Exception as exc:
            failures.append(("tpa", str(exc)))

    if "ttc_tmmis" in bodies:
        try:
            from toronto_bids.sources.ttc_tmmis_board import (
                cached_ttc_agendas, download_ttc_tmmis_reports, scrape_ttc_agendas, store_ttc_tmmis_reports,
            )
            _capture_tmmis_board(conn, "ttc_tmmis", "ttc_tmmis_board", scrape_ttc_agendas,
                                 cached_ttc_agendas, download_ttc_tmmis_reports, store_ttc_tmmis_reports,
                                 fetch=fetch, scrape=scrape, virtual_display=virtual_display,
                                 out=out, failures=failures, accepts_failures=True)
        except Exception as exc:
            failures.append(("ttc_tmmis", str(exc)))

    if "tchc" in bodies:
        try:
            from toronto_bids.sources.tchc_board import download_tchc_reports, store_tchc_reports
            _capture_http_board(conn, "tchc", "tchc_board", download_tchc_reports, store_tchc_reports,
                                fetch=fetch, out=out, failures=failures)
        except Exception as exc:
            failures.append(("tchc", str(exc)))

    if "tpl" in bodies:
        try:
            from toronto_bids.sources.tpl_board import download_tpl_reports, store_tpl_reports
            _capture_http_board(conn, "tpl", "tpl_board", download_tpl_reports, store_tpl_reports,
                                fetch=fetch, out=out, failures=failures)
        except Exception as exc:
            failures.append(("tpl", str(exc)))

    if "tpsb" in bodies:
        try:
            from toronto_bids.sources.tpsb_board import download_tpsb_reports, store_tpsb_reports
            _capture_http_board(conn, "tpsb", "tpsb_board", download_tpsb_reports, store_tpsb_reports,
                                fetch=fetch, out=out, failures=failures)
        except Exception as exc:
            failures.append(("tpsb", str(exc)))

    return failures


def run_nightly(args=None) -> int:
    """Run the full unattended nightly pipeline and post a summary to Slack."""
    from toronto_bids.sources.award_summary import download_award_summaries, store_award_summary_bids

    started = time.monotonic()
    out = lambda m: print(m, flush=True)
    failures: list[tuple[str, str]] = []
    before: dict = {}
    after: dict = {}
    export_bytes = None
    conn = None
    steps: list[dict] = []
    sources: list[dict] = []
    near_close: list[dict] = []
    near_close_error = None
    training_restrictions: list[dict] = []
    batch_queue = None
    batch_status = {}

    try:
        conn = _open_db()
    except Exception as exc:
        failures.append(("open_db", str(exc)))

    if conn is not None:
        try:
            before = db.counts(conn)
        except Exception as exc:
            failures.append(("counts", str(exc)))

    if conn is not None:
        from toronto_bids.batch_extraction import batching_enabled

        if batching_enabled() or os.environ.get("TB_LLM_PROVIDER", "openai") == "anthropic":
            try:
                from toronto_bids.batch_extraction import BatchQueue, note_pending

                batch_queue = BatchQueue()
                if batch_queue.has_work():
                    def _collect_batch():
                        result = batch_queue.collect(conn)
                        if result["errors"]:
                            raise ValueError("; ".join(result["errors"]))
                        jobs = result["queue"]["jobs"]
                        if any(jobs.get(s, 0) for s in ("queued", "submitting", "submitted")):
                            note_pending()
                        return f"{result['cached']} documents cached"

                    _run_step(steps, failures, "batch collection", _collect_batch, conn=conn)
            except Exception as exc:
                failures.append(("batch queue", str(exc)))

        http = None
        try:
            http = HttpClient()
        except Exception as exc:
            failures.append(("http_client", str(exc)))

        if http is not None:
            try:
                try:
                    sync_cutoff = conn.execute("SELECT COALESCE(MAX(id), 0) FROM sync_run").fetchone()[0]
                except Exception:
                    sync_cutoff = 0

                sync_failures: list = []

                def _sync():
                    sync_failures.extend(pipeline.sync(conn, http))
                    failures.extend(sync_failures)
                    return _sync_detail(conn, sync_cutoff)

                _run_step(steps, failures, "sync", _sync)
                if sync_failures:
                    steps[-1]["status"] = "fail"

                try:
                    sources.extend(_report_sources(conn, sync_cutoff))
                except Exception as exc:
                    failures.append(("sync_detail", str(exc)))

                def _awards():
                    download_award_summaries(conn, http, log=out, failures=failures)
                    n_before = bid_count(conn, "award_summary")
                    store_award_summary_bids(conn, log=out, failures=failures)
                    return bid_delta(n_before, bid_count(conn, "award_summary"))

                before_len = len(failures)
                run_id = _run_step(steps, failures, "award summaries", _awards, conn=conn)
                _mark_if_swallowed_failures(steps, failures, conn, run_id, before_len)

                def _portal():
                    from toronto_bids.sources.bids_tenders import run_portal_capture

                    res = run_portal_capture(conn, log=out)
                    for slug, v in res.items():
                        if isinstance(v, str) and v.startswith("FAILED"):
                            failures.append((f"portal:{slug}", v))
                    total = sum(v for v in res.values() if isinstance(v, int))
                    return f"{total} listings" if total else "no listings"

                before_len = len(failures)
                run_id = _run_step(steps, failures, "portal", _portal, conn=conn)
                _mark_if_swallowed_failures(steps, failures, conn, run_id, before_len)

                def _bonfire():
                    from toronto_bids.sources.bonfire import run_bonfire_capture

                    res = run_bonfire_capture(conn, log=out)
                    for slug, value in res.items():
                        if isinstance(value, str) and value.startswith("FAILED"):
                            failures.append((f"bonfire:{slug}", value))
                    total = sum(v for v in res.values() if isinstance(v, int))
                    return f"{total} listings"

                before_len = len(failures)
                run_id = _run_step(steps, failures, "bonfire listings", _bonfire, conn=conn)
                _mark_if_swallowed_failures(steps, failures, conn, run_id, before_len)

                def _merx():
                    from toronto_bids.sources.merx import run_merx_capture

                    def counts():
                        return tuple(
                            conn.execute(f"SELECT COUNT(*) FROM {t} WHERE source='merx'").fetchone()[0]
                            for t in ("agency_bid", "agency_award")
                        )

                    bids_before, awards_before = counts()
                    results = run_merx_capture(conn, log=out)
                    for slug, result in results.items():
                        failures.extend((f"merx:{slug}", err) for err in result["failures"])
                        failures.extend(
                            (f"merx:{slug}:{gap['notice_id']}", gap["reason"])
                            for gap in result["detail_gaps"]
                        )
                    bids_after, awards_after = counts()
                    listings = sum(r["listings"] for r in results.values())
                    return (
                        f"{listings} listings · {bids_after - bids_before:+d} bids · "
                        f"{awards_after - awards_before:+d} awards"
                    )

                before_len = len(failures)
                run_id = _run_step(steps, failures, "merx", _merx, conn=conn)
                _mark_if_swallowed_failures(steps, failures, conn, run_id, before_len)

                def _ariba():
                    from toronto_bids.sources import ariba_attachments as aa

                    n = aa.capture_attachments(
                        conn, log=out, virtual_display=True, failures=failures,
                        training_restrictions=training_restrictions,
                    )
                    detail = f"+{n} bundles"
                    if training_restrictions:
                        detail += f" · {len(training_restrictions)} training restrictions"
                    return detail

                before_len = len(failures)
                run_id = _run_step(steps, failures, "ariba attachments", _ariba, conn=conn)
                _mark_if_swallowed_failures(steps, failures, conn, run_id, before_len)

                def _agencies():
                    from toronto_bids.buyers import seed_buyers

                    a0 = db.counts(conn)
                    seed_buyers(conn)
                    failures.extend(
                        capture_agency_bodies(
                            conn, bodies=AGENCY_BODIES, fetch=True, scrape=True,
                            virtual_display=True, out=out,
                        )
                    )
                    a1 = db.counts(conn)
                    da = a1["agency_award"] - a0["agency_award"]
                    db_ = a1["agency_bid"] - a0["agency_bid"]
                    return f"{da:+d} awards, {db_:+d} bids"

                before_len = len(failures)
                run_id = _run_step(steps, failures, "agencies", _agencies, conn=conn)
                _mark_if_swallowed_failures(steps, failures, conn, run_id, before_len)

                def _waterfront():
                    from toronto_bids.sources.waterfront import capture_awards

                    before_n = conn.execute(
                        "SELECT COUNT(*) FROM agency_award WHERE source='waterfront'"
                    ).fetchone()[0]
                    result = capture_awards(conn, http, log=out)
                    failures.extend(result["failures"])
                    after_n = conn.execute(
                        "SELECT COUNT(*) FROM agency_award WHERE source='waterfront'"
                    ).fetchone()[0]
                    return f"{after_n - before_n:+d} awards; {result['blocks']} blocks"

                before_len = len(failures)
                run_id = _run_step(steps, failures, "waterfront awards", _waterfront, conn=conn)
                _mark_if_swallowed_failures(steps, failures, conn, run_id, before_len)

                if is_first_of_month():
                    def _council():
                        from toronto_bids.sources.council import enrich_council, fetch_agenda_item

                        fetch = partial(fetch_agenda_item, virtual_display=True)
                        return f"{enrich_council(conn, http, fetch=fetch)} items"

                    _run_step(steps, failures, "council", _council, conn=conn)
                else:
                    steps.append(
                        {"name": "council", "status": "skip", "detail": "not the 1st", "seconds": 0.0, "error": None}
                    )
            finally:
                try:
                    http.close()
                except Exception as exc:
                    failures.append(("http_close", str(exc)))

        if batch_queue is not None:
            try:
                from toronto_bids.batch_extraction import batching_enabled, note_pending

                if batching_enabled() and batch_queue.has_work() and batch_queue.status()["jobs"].get("queued", 0):
                    def _submit_batch():
                        result = batch_queue.submit()
                        if result.get("submitted"):
                            note_pending()
                        if result.get("budget_blocked"):
                            raise ValueError(result["budget_blocked"])
                        return f"{result['submitted']} requests submitted"

                    _run_step(steps, failures, "batch submission", _submit_batch, conn=conn)
                if batch_queue.path.exists():
                    batch_status = batch_queue.status()
            except Exception as exc:
                failures.append(("batch queue", str(exc)))

        def _supplier():
            from toronto_bids.linking.supplier import build_supplier_dimension

            return f"{build_supplier_dimension(conn)} suppliers"

        _run_step(steps, failures, "supplier rebuild", _supplier, conn=conn)

        def _export():
            nonlocal export_bytes
            result = export_all(conn, Path(config.DATA_DIR) / "export" / "bids.json")
            export_bytes = result["json_bytes"]
            return f"{export_bytes / 1_048_576:.1f} MiB"

        _run_step(steps, failures, "export", _export, conn=conn)

        try:
            from toronto_bids.sources import ariba_attachments as aa

            near_close = aa.near_close_uncaptured(conn)
        except Exception as exc:
            near_close_error = str(exc)

        try:
            after = db.counts(conn)
        except Exception as exc:
            failures.append(("counts", str(exc)))

        try:
            conn.close()
        except Exception as exc:
            failures.append(("conn_close", str(exc)))

    report = {
        "ok": not failures,
        "steps": steps,
        "sources": sources,
        "before": before,
        "after": after,
        "failures": failures,
        "export_bytes": export_bytes,
        "elapsed_s": time.monotonic() - started,
        "ariba_near_close": near_close,
        "ariba_near_close_error": near_close_error,
        "ariba_training_restrictions": training_restrictions,
        "batch_extraction": batch_status,
    }
    text = notify.summarize(report)
    print(text)
    for name, error in failures:
        print(f"FAILED  {name}: {error}", file=sys.stderr)
    notify.post(text, log=lambda m: print(m, file=sys.stderr))
    return 1 if failures else 0

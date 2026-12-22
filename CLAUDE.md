# CLAUDE.md

Engineering reference for working in this repository.

## Overview

A volunteer CivicTechTO project that collects City of Toronto and agency procurement data into a local SQLite database and exports public JSON, CSV, Parquet, and SQLite datasets. All active code lives in `scrapers/` (`uv`-managed Python 3.12+, installing the `tb` CLI).

Core `tb sync` requires no browser, login, or API key. Optional stages use the direct OpenAI API (`OPENAI_API_KEY`, default `gpt-6-luna` on Flex; opt-in `ANTHROPIC_API_KEY` or `OPENROUTER_API_KEY`) for PDF extraction and headed Chromium under Xvfb (`playwright` + `pyvirtualdisplay`) for Akamai-gated TMMIS pages, Ariba attachments, and TRCA verification fallback.

## Commands

Run from `scrapers/`:

```shell
cd scrapers
uv sync                          # install deps (includes dev/pytest)
uv run pytest                    # offline fixture-based test suite
uv run tb sync                   # fetch core City feeds into files/bids.sqlite
uv run tb status                 # row counts and last run per source
uv run tb export                 # write full export bundle
uv run tb nightly                # full scheduled run + Slack summary
```

- **No linter, formatter, or typechecker is configured.**
- **CI** (`.github/workflows/tests.yml`) runs `uv sync --locked && uv run pytest`. Always re-lock and commit `uv.lock` after dependency changes.
- **Poppler**: Council/PDF tests need `pdftotext` (`brew install poppler` / `apt-get install -y poppler-utils`) and skip if absent.
- **`TB_DATA_DIR`** relocates the SQLite database and downloads (default `scrapers/files/`).
- **Browser deps** (`playwright`, `pyvirtualdisplay`, `python-dotenv`) are mandatory base dependencies; install Chromium separately with `uv run playwright install chromium`.

## Architecture

Data flow: sources fetch and normalize (`sources/`) -> SQLite upsert (`store/db.py`) -> linking passes (`linking/`) -> optional PDF extraction (`extraction.py`) -> export (`export/`).

### Key modules
- `pipeline.py`: Runs `default_sources()` (`schema_check`, OData, CKAN, Ariba Discovery, suspended firms) in isolation, then `linking_passes()` (`title_cleanup`, `ariba_bridge`, `amount_backfill`, `amount_labels`, `supplier_dimension`).
- `nightly.py` & `cli.py`: `cli.py` defines the `tb` CLI; `nightly.py` runs the unattended schedule, per-step `sync_run` logging, agency board orchestration, and Slack reporting (`notify.py`).
- `sources/`:
  - Core feeds: `odata.py`, `ckan.py`, `ariba.py`, `suspended_firms.py`, `schema_check.py`.
  - City enrichments: `award_summary.py`, `committee_awards.py`, `council.py`, `ariba_attachments.py` (+ `ariba_files.py`, `zip_index.py`).
  - Agency boards: `tmmis.py` (shared TMMIS agenda scraper for `zoo_board`, `ep_board`, `tpa_board`, `ttc_tmmis_board`), `trca_board.py`, `tchc_board.py`, `tpl_board.py`, `tpsb_board.py`.
  - Agency portals & awards: `bids_tenders.py`, `bonfire.py`, `bonfire_details.py`, `merx.py` (+ `merx_browser.py`), `waterfront.py`.
- `linking/`: `document_number.py`, `call_number.py`, `ariba.py`, `amount_labels.py`, `supplier.py`, `agency_reference.py`.
- `extraction.py`, `extract.py`, `classify.py`, `openai_client.py`, `openai_responses.py`, `claude.py`, `llm_budget.py`, `batch_extraction.py`, `batch_refresh.py`: Shared LLM extraction, offline classifier gate (`data/document_classifier.json.gz`), monthly spend budget, and optional async Claude Message Batches.
- `store/schema.sql` & `store/db.py`: 21 SQLite tables, with 19 in `EXPORT_TABLES`. `extraction_cache` and `merx_notice` are internal-only. `init_db()` applies additive column upgrades and idempotently drops retired tables on older databases.
- `export/`: `document.py` shapes `bids.json` deterministically; `bundle.py` stages and atomically swaps `bids.json`, `schema.json`, `bids-csv.zip`, `*.parquet`, frozen `bids.sqlite`, and `.export-complete.json`.

### Upsert & failure semantics
- Feed rows are never deleted (`first_seen`/`last_seen` archive semantics). OData runs with `overwrite=True`, CKAN backfill with `overwrite=False` (except `ckan_pipeline` which uses `overwrite=True`).
- Derived tables (`supplier`, `ariba_attachment`, extraction-backed `bid`/`agency_bid`/`agency_award`) are rebuilt via mark-and-sweep (`db.rebuild_rows`), preserving `id` and `first_seen` for retained keys.
- `pipeline.run_source` isolates per-source failures into `sync_run` and exits non-zero on failure. Nightly steps use `_run_step` + `_mark_if_swallowed_failures` so real errors always surface in `sync_run`, Slack, and exit code.

## Gotchas

- **Never aggregate raw `TEXT` amounts (`award_amount`, `contract_amount`).** Aggregate `award_amount_numeric` / `contract_amount_numeric` (`REAL`). Manual overrides for unparseable strings live in `data/amount_labels.toml` (`*_labelled` / `*_verdict` columns, omitted from source models so syncs cannot overwrite them).
- **Filter `award` to `source = 'odata'`** before aggregating (both OData and `ckan_awarded` store rows in `award`).
- **Do not deduplicate `award` by `(document_number, supplier_name_raw)`.** Standing-offer call-ups repeat the same supplier; uniqueness uses `award_line_key`, and `db._CONFLICT_TARGETS` must match `schema.sql` exactly.
- **Do not edit upstream City errors in normalizers.** Store what was published; use `amount_labels.toml` for unparseable strings.
- **Update `sources/schema_check.py`** whenever an OData or CKAN normalizer reads a new field.
- **Ariba detail calls often return HTTP 500.** Reruns fill missing bridges idempotently.
- **CKAN resource UUIDs rotate on refresh.** Resolve them at runtime via `package_show`.
- **Keep `docs/permissions/` intact.** Enabled portals in `config.py` must have recorded permission and attribution.

## Docs

- [`docs/sources.md`](docs/sources.md): City feeds, Ariba attachments, supplier normalization.
- [`docs/agencies.md`](docs/agencies.md): Agency boards, portals (bids&tenders, Bonfire, MERX), Waterfront awards.
- [`docs/extraction.md`](docs/extraction.md): LLM extraction, classifier gate, provider queues and budget.
- [`deploy/README.md`](deploy/README.md): Systemd timers, R2 mirror, GitHub Releases publishing.

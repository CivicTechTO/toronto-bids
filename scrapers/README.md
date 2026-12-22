# Toronto Bids scraper

A `uv`-managed Python 3.12+ package (`tb` CLI) that collects City of Toronto and agency procurement data into a local SQLite database and exports JSON, CSV, Parquet, and frozen SQLite bundles.

## Usage

```shell
cd scrapers
uv sync
uv run tb sync                            # fetch core City sources into files/bids.sqlite
uv run tb sync --only odata_solicitations,ckan_awarded
uv run tb status                          # row counts and last run per source
uv run tb export [--out PATH]             # write bids.json, schema.json, CSV, Parquet, bids.sqlite
uv run tb nightly                         # full scheduled run + Slack summary
uv run pytest                             # offline fixture-based test suite
```

Set `TB_DATA_DIR` to store `bids.sqlite` and downloads somewhere other than `scrapers/files/`.

## Commands

### Core & operations
- `tb sync [--only ...]` — Fetch core City feeds (`schema_check`, OData solicitations & non-competitive, 4 CKAN datasets, Ariba Discovery, suspended firms) and run post-sync linking passes (placeholder title cleanup, Ariba bridge, numeric amounts & `amount_labels.toml`, canonical `supplier` table).
- `tb nightly` — Run the full unattended pipeline (batch collection, core sync, Award Summary Forms, bids&tenders, Bonfire, MERX, Ariba attachments, 8 agency boards, Waterfront awards, 1st-of-month council enrichment, batch submission, supplier rebuild, export, and Slack summary).
- `tb export [--out PATH]` — Build `bids.json`, `schema.json`, `bids-csv.zip`, `<table_name>.parquet` for all 19 exported tables, frozen `bids.sqlite`, and `.export-complete.json`.
- `tb status` — Print table counts and last run per source.
- `tb amounts unlabelled` — List raw amount strings that failed parsing and have no verdict in `data/amount_labels.toml`.
- `tb manifest` / `tb record-step` — Release-publishing helpers called by `deploy/publish-data.sh`.

### Ongoing capture & enrichment
- `tb enrich-awards [--download]` — Download and extract City Award Summary Form PDFs.
- `tb enrich-committee-awards [--scrape] [--virtual-display]` — Discover and extract post-2025-10-01 standing committee/Council award reports.
- `tb enrich-council [--virtual-display]` — Fetch TMMIS council items and PDFs for suspended firms.
- `tb enrich-ariba-attachments [--capture|--ingest DIR|--reindex] [--headless|--virtual-display] [--document N]` — Capture or index open Ariba attachment zip bundles.
- `tb enrich-agencies [--only BODY] [--fetch] [--scrape] [--virtual-display] [--portal] [--record]` — Capture agency board reports (`trca`, `zoo`, `ep`, `tpa`, `ttc_tmmis`, `tchc`, `tpl`, `tpsb`) and permitted bids&tenders portals.
- `tb capture-bids-tenders --only {trca,toronto-zoo}` — Capture one permitted public listing grid and [verify the snapshot](../docs/agencies.md#verifying-a-bidstenders-snapshot) without running Board extraction.
- `tb verify-bids-tenders MANIFEST [--database FILE]` — Check a saved snapshot offline, optionally comparing each listing to a saved database read-only.
- `tb backfill-portal-metadata` — Fill missing buyer labels and result indicators from previously captured Bonfire and MERX responses, offline.
- `tb capture-bonfire-listings [--only SLUG]` — Capture public Bonfire portal listings.
- `tb capture-bonfire-details`, `tb verify-bonfire-details` and `tb archive-bonfire-document` — [Visit public opportunities, verify receipts and keep supporting files](../docs/bonfire-listings.md).
- `tb capture-merx [--only SLUG] [--backfill] [--resume] [--details] ...` — Capture public MERX listings and award/bid-result tabs.
- `tb capture-waterfront-awards [--limit N]` — Fetch and extract Waterfront Toronto monthly awards into `agency_award`.

- `tb import-reviewed COLLECTION` — Check local evidence and apply reviewed records. See the [City review guide](../docs/research/issue-164-bid-coverage.md#rehearse-on-a-release-copy) for six City collections, source files and an audit. The [Waterfront guide](../docs/research/issue-385-waterfront.md) covers `tb import-reviewed waterfront` and its source files. See [CreateTO and Pan Am](../docs/agencies.md#createto-and-toronto-pan-am-sports-centre) for four more collections.

### LLM extraction
- `tb extract --corpus CORPUS [--limit N] [--backfill] [--batch]` — Extract bids and awards from PDFs with the configured provider. Preview one document with `tb extract --dry-run <sha256>`.
- `tb extraction-batches {status,submit,collect,refresh,acknowledge,attach,recover-upload,retry,list-remote}` — Manage the selected [OpenAI or Claude queue](../docs/extraction.md#batch-extraction).

## Keyspaces & data caveats

- **City competitive**: 10-digit normalized `document_number`.
- **City non-competitive**: `workspace_number` (separate keyspace).
- **Agency board reports**: `(buyer_id, native_ref)` in `agency_solicitation`, `agency_award`, `agency_bid`.
- **Agency portal pages**: `(buyer_id, portal_url)` in `portal_listing` because printed `native_ref` values can be missing or reused across unrelated postings.
- **Aggregating amounts**: Never aggregate raw `TEXT` columns (`award_amount`, `contract_amount`); aggregate `award_amount_numeric` / `contract_amount_numeric` (`REAL`). Filter `award` to `source = 'odata'` before summing to avoid double-counting CKAN backfill rows.

See [`docs/sources.md`](../docs/sources.md), [`docs/agencies.md`](../docs/agencies.md), and [`docs/extraction.md`](../docs/extraction.md) for details.

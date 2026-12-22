# Agency Boards & Procurement Portals

City agencies and corporations publish procurement records outside the central PMMD OData feed. All non-City buyers are seeded in `buyer` (`buyers.py`) and exported under `buyers[]` in `bids.json`.

## Board report scrapers (`tb enrich-agencies`)

All 8 active boards run nightly:

- **TMMIS-hosted boards** (shared headed-Chromium scraper in `sources/tmmis.py`):
  - **Toronto Zoo (`zoo`, `sources/zoo_board.py`)** — ZB committee agendas + legdocs PDFs.
  - **Exhibition Place (`ep`, `sources/ep_board.py`)** — EP committee agendas + legdocs PDFs.
  - **Toronto Parking Authority (`tpa`, `sources/tpa_board.py`)** — PA committee agendas + legdocs PDFs.
  - **TTC Board 2025+ (`ttc_tmmis`, `sources/ttc_tmmis_board.py`)** — TTC agendas on TMMIS + legdocs PDFs.
- **Plain-HTTP boards**:
  - **TRCA (`trca`, `sources/trca_board.py`)** — eSCRIBE calendar JSON + meeting PDFs, with an anonymous browser fallback for eSCRIBE verification interstitials.
  - **TCHC (`tchc`, `sources/tchc_board.py`)** — BIFAC & Board past-meeting procurement PDFs.
  - **Toronto Public Library (`tpl`, `sources/tpl_board.py`)** — Board meeting procurement PDFs.
  - **Toronto Police Service Board (`tpsb`, `sources/tpsb_board.py`)** — Public Minutes PDFs sliced by `Subject:` headers into per-report `#page=N` rows.

Each board downloads PDFs into `background_pdf` (`kind='agency_board'`) and extracts bids and awards via the shared LLM pipeline into `agency_solicitation`, `agency_award`, and `agency_bid`. Reference normalization per agency lives in `linking/agency_reference.py`.

## Replaying Exhibition Place, Toronto Zoo and Parking Authority results

Run from `scrapers/` with `TB_DATA_DIR` set to an archive copy. Keep the original Board PDF records, extraction cache and portal listings together. The commands below use the saved responses. A PDF replacement that still needs extraction keeps its earlier results until the replacement is ready.

```sh
uv run --locked tb extract --corpus ep --limit 0 --backfill
uv run --locked tb extract --corpus zoo --limit 0 --backfill
uv run --locked tb extract --corpus tpa --limit 0 --backfill
```

The [Parking Authority review](research/issue-379-tpa.md) uses those records alone. For the other two buyers, stage the additional documents listed in each review before running `uv run --locked tb import-reviewed COLLECTION`. Each collection checks the archived files and the affected records.

| Source | Collection |
| --- | --- |
| [Exhibition Place cancelled tender](research/issue-375-ep.md#standalone-tabulations) | `ep` |
| [Earlier tenders and adopted minutes](research/issue-375-ep.md#earlier-approvals-and-original-tenders) | `ep-history` |
| [Exhibition Place consulting orders](research/ep-consulting.md) | `ep-consulting` |
| [City title and link for tender 169-2016](research/ep-city-tender-169.md) | `ep-tender-169` |
| [Zoo historical agreements](research/issue-383-zoo.md#offline-replay) | `zoo` |
| [Original Zoo invitations and deadlines](research/zoo-calls.md) | `zoo-calls` |
| [Zoo consulting orders](research/zoo-consulting.md) | `zoo-consulting` |

The bid tables preserve separately priced lots, phases, options and explicit no-bids. Count distinct suppliers within each call and exclude no-bids when measuring participation.

## Toronto Police Service Board

The [Police review](research/issue-380-tpsb.md#replay-totals) distinguishes procurement records from annual summaries and the separate MERX results. Start from an archive copy with the cached reports, then stage the [earlier decisions](research/issue-380-tpsb.md#reproduce-the-historical-import) and [complete meeting packages](research/tpsb-complete-minutes.md#rehearse-on-a-copy).

```sh
uv run --locked tb extract --corpus tpsb --limit 0 --backfill
uv run --locked tb import-reviewed tpsb
uv run --locked tb import-reviewed tpsb-minutes
```

A page extracted from a meeting package can support a new portal link only when the archived parent and page both match the reviewed digests.

## Toronto Public Library

Use a copy of the archive with the [staff reports and minutes](research/issue-381-library.md), [tender schedules](research/tpl-tenders.md) and [Board highlights](research/tpl-highlights.md). From `scrapers/`, set `TB_DATA_DIR` to the copy and run these steps in order.

```sh
uv run tb extract --corpus tpl --limit 0 --backfill
uv run tb import-reviewed tpl
uv run tb import-reviewed tpl-history
uv run tb import-reviewed tpl-tenders
uv run tb import-reviewed tpl-highlights
```

These commands read local evidence. A recommendation alone cannot establish an award. The [decision review](research/tpl-decisions.md) and [contract histories](research/tpl-commitments.md) explain how to distinguish a renewal, a change in scope and the original selection. Separate lots can give multiple prices for a single bidder.

## Historical TRCA minute books

The [1983–2012 review](research/trca-minute-books.md) links each year to the original opening tables and resolutions. Use `tb import-reviewed trca-YYYY` for one reviewed year, or `tb import-reviewed trca-1983-2012` for all 100 archived PDFs. Both commands require local files with matching hashes.

## CreateTO and Toronto Pan Am Sports Centre

The [public results review](research/createto-tpasc.md) and [169 notices with outstanding questions](research/merx-publication-gaps.md) distinguish shared MERX listings, named clients and independent decisions. Use `tb import-reviewed` with the verified local documents on a release copy.

| Source | Collection |
| --- | --- |
| [CreateTO and Build Toronto competitions](research/createto-tpasc.md#reproduce-the-createto-import) | `createto` |
| [Leslie Slip and modular housing](research/createto-history.md) | `createto-history` |
| [Toronto Port Lands Company purchases](research/tplc-history.md) | `tplc-history` |
| [Toronto Pan Am Sports Centre auditor](research/tpasc-results.md) | `tpasc` |

## Public procurement portals

Portal listings are stored in `portal_listing`, keyed by `(buyer_id, portal_url)` because printed `native_ref` labels can be missing or reused across unrelated postings. Only portals with written permission in `docs/permissions/` are enabled in `config.py`, and their attribution strings are exported in `meta.attribution`.

- **bids&tenders (`tb enrich-agencies --portal`, `sources/bids_tenders.py`)**: Toronto Zoo and TRCA public JSON grids.
- **Bonfire (`tb capture-bonfire-listings`, `sources/bonfire.py`)**: TPL, TCHC/TSHC, Waterfront Toronto, Exhibition Place, TAF, and TTC (`open_only=True`).
- **MERX (`tb capture-merx`, `sources/merx.py`)**: TTC, TPS, TPA, CreateTO, and TPASC. Rate-limited (5.2s) with a headless Playwright cookie fallback (`sources/merx_browser.py`) for AWS WAF challenges; also captures advertised public bid-results and award AJAX tabs into `agency_bid` and `agency_award` (keyed by `portal_url`).

## Waterfront Toronto awards (`tb capture-waterfront-awards`)

`sources/waterfront.py` fetches Waterfront Toronto's monthly awarded-contracts HTML page, saves content-addressed HTML snapshots under `<DATA_DIR>/waterfront/`, extracts each month via the shared LLM cache (`extraction_cache`), and writes awards directly into `agency_award` (`source='waterfront'`).

For the March 2023 Chamber CC6567 dewatering work, the [monthly ledger](https://www.waterfrontoronto.ca/opportunities/procurement/awarded-contracts) gives the $313,750 award value and names Ellis Don as the awarding manager. The [Finance, Audit and Risk Management Committee package, p. 27](https://www.waterfrontoronto.ca/sites/default/files/2023-05/Meeting%20Book%20-%20Finance%2C%20Audit%20%26%20Risk%20Management%20Committee%20-%20May%2029%2C%202023_0.pdf#page=27) identifies WJ Groundwater on the same job under TPBR182 / CM#2023-03. The correction requires the exact ledger entry and corresponding extraction. The dashboard's estimate and approved budget remain separate from the award value. Neither source supplies competing bids.

For offline review, use [the competition evidence](research/issue-385-waterfront.md) with `tb import-reviewed waterfront`. Published submissions and the [monthly award references](research/waterfront-references.md) have separate sources. The [consulting comparison](research/waterfront-consulting.md) exports a separate CSV and does not write to the ledger.

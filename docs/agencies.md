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

## Public procurement portals

Portal listings are stored in `portal_listing`, keyed by `(buyer_id, portal_url)` because printed `native_ref` labels can be missing or reused across unrelated postings. Only portals with written permission in `docs/permissions/` are enabled in `config.py`, and their attribution strings are exported in `meta.attribution`.

- **bids&tenders (`tb enrich-agencies --portal`, `sources/bids_tenders.py`)**: Toronto Zoo and TRCA public JSON grids.
- **Bonfire (`tb capture-bonfire-listings`, `sources/bonfire.py`)**: TPL, TCHC/TSHC, Waterfront Toronto, Exhibition Place, TAF, and TTC (`open_only=True`).
- **MERX (`tb capture-merx`, `sources/merx.py`)**: TTC, TPS, TPA, CreateTO, and TPASC. Rate-limited (5.2s) with a headless Playwright cookie fallback (`sources/merx_browser.py`) for AWS WAF challenges; also captures advertised public bid-results and award AJAX tabs into `agency_bid` and `agency_award` (keyed by `portal_url`).

## Waterfront Toronto awards (`tb capture-waterfront-awards`)

`sources/waterfront.py` fetches Waterfront Toronto's monthly awarded-contracts HTML page, saves content-addressed HTML snapshots under `<DATA_DIR>/waterfront/`, extracts each month via the shared LLM cache (`extraction_cache`), and writes awards directly into `agency_award` (`source='waterfront'`).

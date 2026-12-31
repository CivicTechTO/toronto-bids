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

## Community and Seniors Housing

These organizations share a [single procurement profile](research/issue-377-housing.md). Preserve the department on each listing. The Board review checks the organization, notice, date and supporting report before adding a link. A joint notice can still identify a single organization as the approving body.

With `TB_DATA_DIR` set to an archive copy containing the [decision records](research/issue-377-housing-decisions.md) and the corresponding public files, run from `scrapers/`.

```sh
uv run tb extract --corpus tchc --limit 0 --backfill
uv run tb import-reviewed tshc
uv run tb import-reviewed tchc-awards
uv run tb import-reviewed tchc-history
uv run tb import-reviewed tchc-votes
uv run tb import-reviewed tchc-pac
uv run tb import-reviewed housing-consulting
```

The Board backfill comes first so [earlier awards](research/issue-377-housing-history.md) can reuse the original heading when later changes are present. The [minutes](research/issue-377-housing-votes.md), [Procurement Award Committee results](research/issue-377-housing-pac.md) and [consulting orders](research/issue-377-housing-orders.md) have separate evidence requirements. A spending ceiling or change order can share a call number with an earlier award. Check the cited dates and scope before aggregating amounts.

## Toronto Transit Commission

The [TTC review](research/issue-382-ttc.md) distinguishes bid prices from recommendations, approvals and amendments. Use a working copy of the archive containing the earlier TTC staff reports, extracted results and [meeting records](research/ttc-recovered-approvals.md). Set `TB_DATA_DIR` to the copy, then run from `scrapers/`.

```sh
uv run tb extract --corpus ttc_tmmis --limit 0 --backfill
uv run tb import-reviewed ttc-history
uv run tb import-reviewed ttc-minutes
uv run tb import-reviewed ttc-confirmations
uv run tb import-reviewed ttc-changes
uv run tb import-reviewed ttc-direct
uv run tb import-reviewed ttc-submissions
uv run tb import-reviewed ttc-stages
uv run tb import-reviewed ttc-schedules
uv run tb import-reviewed ttc-expenditures
uv run tb import-reviewed ttc-authorizations
uv run tb import-reviewed ttc-commission
```

The [earlier TTC calls](research/ttc-early-stages.md) include prequalifications and requests for information. Their unpriced responses belong to the earlier call even when a later tender report supplies the names.

The [joint fuel purchase](research/issue-164-bid-coverage.md) also includes TTC results. Run `uv run tb import-reviewed joint-fuel` with the accompanying City records to include it. [Purchase order schedules](research/ttc-expenditures.md) can list payments for work authorized earlier. Use the [source register](research/ttc-remaining-recommendations.md) to identify proposals whose outcomes remain uncertain.

## Toronto and Region Conservation Authority

The [TRCA review](research/issue-384-trca.md) documents carried minutes, missing attachments and the limits of the pre-amalgamation capture. With the verified files on a copy of the archive, import missing packets before rebuilding Board decisions. The attachment and historical imports follow the Board replay.

```sh
uv run --locked --offline tb import-reviewed trca-packets
uv run --locked --offline tb extract --corpus trca --limit 0 --backfill
uv run --locked --offline tb import-reviewed trca-attachments
uv run --locked --offline tb import-reviewed trca
```

For the [pre-amalgamation calendar check](research/agency-transition-2026-12-22.md#replaying-saved-calendars), run `tb verify-trca-calendar` against the saved eSCRIBE years, the SQLite release and the matching local files. Review missing minutes and supplements before relying on the capture. To include [attachments from saved meeting pages](research/agency-transition-2026-12-22.md#checking-meeting-attachments-offline), add `--attachments-dir` and the directory containing the HTML.

### Historical TRCA minute books

Use the [annual register](research/issue-384-trca.md#historical-import) for the 1979–2018 collections. Each year checks its own original documents. The 30-year batch below covers only 1983–2012.

The [1983–2012 review](research/trca-minute-books.md) links each year to the original opening tables and resolutions. Use `tb import-reviewed trca-YYYY` for one reviewed year, or `tb import-reviewed trca-1983-2012` for all 100 archived PDFs. Both commands require local files with matching hashes.

## CreateTO and Toronto Pan Am Sports Centre

The [public results review](research/createto-tpasc.md) and [169 notices with outstanding questions](research/merx-publication-gaps.md) distinguish shared MERX listings, named clients and independent decisions. Use `tb import-reviewed` with the verified local documents on a release copy.

| Source | Collection |
| --- | --- |
| [CreateTO and Build Toronto competitions](research/createto-tpasc.md#reproduce-the-createto-import) | `createto` |
| [Leslie Slip and modular housing](research/createto-history.md) | `createto-history` |
| [Toronto Port Lands Company purchases](research/tplc-history.md) | `tplc-history` |
| [Toronto Pan Am Sports Centre auditor, parking and food services](research/tpasc-results.md) | `tpasc` |

## Public procurement portals

Portal listings are stored in `portal_listing`, keyed by `(buyer_id, portal_url)` because printed `native_ref` labels can be missing or reused across unrelated postings. Only portals with written permission in `docs/permissions/` are enabled in `config.py`, and their attribution strings are exported in `meta.attribution`.

- **bids&tenders (`tb enrich-agencies --portal`, `sources/bids_tenders.py`)**: Toronto Zoo and TRCA public JSON grids.
- **Bonfire (`tb capture-bonfire-listings`, `sources/bonfire.py`)**: TPL, TCHC/TSHC, Waterfront Toronto, Exhibition Place, TAF, and TTC (`open_only=True`). See the [Bonfire collection guide](bonfire-listings.md) for supervised award and document capture and offline receipt checks.
- **MERX (`tb capture-merx`, `sources/merx.py`)**: TTC, TPS, TPA, CreateTO, and TPASC. Rate-limited (5.2s) with a headless Playwright cookie fallback (`sources/merx_browser.py`) for AWS WAF challenges; also captures advertised public bid-results and award AJAX tabs into `agency_bid` and `agency_award` (keyed by `portal_url`).

The [Atmospheric Fund review](research/taf-finance.md) covers 23 reported procurement decisions. Use `tb import-reviewed taf` for the finance schedules, `tb import-reviewed taf-rosters` for 16 prequalification observations and `tb import-reviewed bonfire-files` for original files published by the buyers.

### Verifying a bids&tenders snapshot

Successful nonempty captures save a dated SHA-256 manifest under `agencies/portal_recordings/snapshots/`. It covers just the listings returned by that complete All search. Historical versions and rows from interrupted searches remain in the parent directory. The scraper checks the page totals and distinct listing IDs, verifies every raw file, and writes the manifest only after storing the listings. Redirects, record corruption and an empty response for a previously populated buyer surface as failures. The standalone command also fails if there is nothing to archive.

For the [TRCA transition](https://github.com/CivicTechTO/toronto-bids/issues/318), run from `scrapers/` with the archive's `TB_DATA_DIR` set. Use the manifest path printed by **this run**. Preserve the manifest and its listed files together.

```sh
uv run --locked tb capture-bids-tenders --only trca
manifest="$TB_DATA_DIR/agencies/portal_recordings/snapshots/trca-<UTC>-<count>-<digest>.sha256"
uv run --locked tb verify-bids-tenders "$manifest" --database "$TB_DATA_DIR/bids.sqlite"
```

Substitute the filename printed by the capture. The verifier works offline. It checks the manifest digest, number of entries, buyer, filter, file names, full file hashes and unique listing IDs. It returns a count of the different printed references so repeated tender numbers remain visible.

With `--database`, the verifier also opens the supplied file read-only and checks the buyer, URL, reference, title, status and dates for every listing. Older records can coexist with this snapshot. A later release may have new statuses. Use a database saved at capture time or omit `--database` to check only the saved originals. Store the digest independently with the capture date.

To compare two saved captures, set `earlier` to the previous manifest. Both files must come from the same buyer. If you supply a database it must match the later capture.

```sh
uv run --locked tb verify-bids-tenders "$manifest" --compare "$earlier" --database "$TB_DATA_DIR/bids.sqlite"
```

The verifier checks both manifests and all referenced files. It lists added and removed detail URLs, then reports the old and new values for each changed reference, title, status or date. A missing URL alone cannot establish cancellation. A status of Awarded supplies no award amount or supplier.

On December 17, 2026 at 14:14 UTC, six pages returned 260 unique listings. All files verified against manifest digest `170cdfc2b6ec551e622269be66d025545fc654280cd3e847d3ff06d4424aee61`. IDs, references, titles, statuses and dates matched the 11:27 UTC release. This is an interim baseline. Repeat before February 1, 2027 and check [eSCRIBE minutes](research/issue-384-trca.md) for late December and January publications. After the transition, check each original endpoint and any official successor notice before changing the configured buyer or capture schedule. The [TRCA permission](permissions/2026-07-18-trca.md) covers public listing metadata at the existing venue.

The December 18, 2026 manifest at 10:54:39 UTC has digest `f186a78f85265dad7237330fcbd589d36e70abf228f965a7be2ab20235621983`. All 261 files matched the 261 listings and 254 references in the release. The [December 22 comparison](research/agency-transition-2026-12-22.md) found the same 261 URLs, one later closing date and one change from Closed to Awarded. The final pre-amalgamation snapshot, eSCRIBE check and post-transition checks are still pending.

### Shared profiles and result notices

Use `portal_listing.buyer_label` to distinguish a named buyer within a shared profile. On the housing portal, the project’s department ID must resolve in the same Bonfire response to Toronto Community Housing, Toronto Seniors Housing, or the joint TCHC/TSHC label.

On CreateTO’s MERX profile, a nonblank Owner Organization takes precedence. If it is absent or blank, the verified notice must name the exact shared issuer and open its description by declaring one recognized organization as the Client. Mixed or alternative clients stay unlabelled. Only configured organizations qualify. A shared issuer, project title or repeated reference alone cannot establish the contracting entity or a supplier award. The [CreateTO and TPASC review](research/createto-tpasc.md) lists the results still needed from the publishers and explains a historical change to a roster supplier name.

`result_notice` records what a source made visible. Null means no observation for that field.

| Source | Value | Meaning |
| --- | --- | --- |
| Bonfire | `public_award`, `no_public_award` | The publisher explicitly set `IsPublicAward` to true or false. Supplier, value and date require independent detail evidence. |
| MERX | `award_tab`, `bid_results_tab`, `bid_results_and_award_tabs` | Advertised tabs on a verified notice. A tab may explicitly show no award or no results. |
| MERX | `no_result_tabs` | The public notice advertised neither tab. |
| MERX | `legacy_gated` | An older account-gated notice. Only the public listing is retained. |

Read `bidder_disclosure` in the MERX `capture.json` receipt by notice ID, including leading zeros. A successful listing search can still have no public bidder names. The receipt describes only its requested buyer, sections and search. A resumed backfill can reuse verified pages. `reused_pages` counts reads from the local cache.

| State | Evidence in this capture |
| --- | --- |
| `bidder_rows` | One or more named rows. These can include “No Bid” or an unpublished price. |
| `no_result_tabs`, `award_tab` | No result tabs or only an award tab. |
| `empty_bid_results` | The bid tab explicitly said “No Files” with no named rows. |
| `access_required` | The public listing points to a gated notice. |
| `failed`, `not_checked`, `not_requested` | A failed detail, a detail left unchecked after a stop, or a listing-only run. |

`bidder_disclosure_complete` requires a complete capture with at least one notice and named rows for every notice. It cannot establish how many firms submitted or whether the buyer published every name. If two different notices in the capture advertise the same bid results URL, both fail the check. MERX prints no reference on those results, so the importer keeps the listings and withholds the ambiguous details.

Run `tb backfill-portal-metadata` to fill gaps from the latest successfully archived Bonfire collections and MERX notice pages. It checks manifest and content hashes and matches existing URLs within each buyer and source. It never contacts a portal, creates listings, replaces populated fields or advances observation dates. Each buyer's changes commit together. Subsequent live captures update the observations.

The [MERX index review](research/merx-publication-dates.md) checks every saved Bid Results and Awarded page for publication dates. These can be visible even when a notice is gated. Use the detailed award or an independent decision to establish the award date, supplier and amount.

For the other [shared-services check](https://github.com/CivicTechTO/toronto-bids/issues/318), the [Toronto Seniors Housing procurement policy](https://www.torontoseniorshousing.ca/policies/procurement-policy/) describes procurement administered by Toronto Community Housing. The December 18 release has 912 Toronto Community Housing listings, 22 Toronto Seniors Housing listings and 35 joint listings. After December 31, 2026 check the current policy, any new procurement venue and the department on new notices. Retain historical buyer labels if the service changes.

On a copy of the December 18 release, replaying the held pages added result indicators to 3,545 MERX listings. Across all buyers, 5,305 listings had a result indicator. Four more had a buyer label alone. A second pass changed no fields. If two latest records share a timestamp and disagree, the review stops for that buyer.

To identify the exact notices a publisher could fill, use the listing URL and MERX reference together. For CreateTO and the Toronto Pan Am Sports Centre, distinguish explicit no-award tabs from notices with no public results. The following query counts all historical award observations, including past supplier names.

```sql
SELECT b.slug, p.portal_url, p.native_ref, p.buyer_label, p.result_notice,
       count(a.id) AS award_lines, count(a.award_amount_numeric) AS priced_lines
FROM portal_listing p JOIN buyer b ON b.id = p.buyer_id
LEFT JOIN agency_award a ON a.buyer_id = p.buyer_id AND a.source = p.source
                       AND a.native_ref = p.portal_url
WHERE p.source = 'merx' AND b.slug IN ('createto', 'toronto-pan-am-sports-centre')
GROUP BY p.id
ORDER BY b.slug, p.portal_url;
```

## Waterfront Toronto awards (`tb capture-waterfront-awards`)

`sources/waterfront.py` fetches Waterfront Toronto's monthly awarded-contracts HTML page, saves content-addressed HTML snapshots under `<DATA_DIR>/waterfront/`, extracts each month via the shared LLM cache (`extraction_cache`), and writes awards directly into `agency_award` (`source='waterfront'`).

For the March 2023 Chamber CC6567 dewatering work, the [monthly ledger](https://www.waterfrontoronto.ca/opportunities/procurement/awarded-contracts) gives the $313,750 award value and names Ellis Don as the awarding manager. The [Finance, Audit and Risk Management Committee package, p. 27](https://www.waterfrontoronto.ca/sites/default/files/2023-05/Meeting%20Book%20-%20Finance%2C%20Audit%20%26%20Risk%20Management%20Committee%20-%20May%2029%2C%202023_0.pdf#page=27) identifies WJ Groundwater on the same job under TPBR182 / CM#2023-03. The correction requires the exact ledger entry and corresponding extraction. The dashboard's estimate and approved budget remain separate from the award value. Neither source supplies competing bids.

For offline review, use [the competition evidence](research/issue-385-waterfront.md) with `tb import-reviewed waterfront`. Published submissions and the [monthly award references](research/waterfront-references.md) have separate sources. The [consulting comparison](research/waterfront-consulting.md) exports a separate CSV and does not write to the ledger.

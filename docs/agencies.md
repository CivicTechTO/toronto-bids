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

On December 17, 2026 at 14:14 UTC, six pages returned 260 unique listings. All files verified against manifest digest `170cdfc2b6ec551e622269be66d025545fc654280cd3e847d3ff06d4424aee61`. IDs, references, titles, statuses and dates matched the 11:27 UTC release. This is an interim baseline. Repeat before February 1, 2027 and check [eSCRIBE minutes](research/issue-384-trca.md) for late December and January publications. After the transition, check each original endpoint and any official successor notice before changing the configured buyer or capture schedule. The [TRCA permission](permissions/2026-07-18-trca.md) covers public listing metadata at the existing venue.

The December 18, 2026 manifest at 10:54:39 UTC has digest `f186a78f85265dad7237330fcbd589d36e70abf228f965a7be2ab20235621983`. All 261 files matched the 261 listings and 254 references in the release. The final pre-amalgamation snapshot, eSCRIBE check and post-transition checks are still pending.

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

Run `tb backfill-portal-metadata` to fill gaps from the latest successfully archived Bonfire collections and MERX notice pages. It checks manifest and content hashes and matches existing URLs within each buyer and source. It never contacts a portal, creates listings, replaces populated fields or advances observation dates. Each buyer's changes commit together. Subsequent live captures update the observations.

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

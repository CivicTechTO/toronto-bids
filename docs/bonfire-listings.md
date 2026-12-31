# Bonfire listings, awards and supporting documents

The [collection permission](permissions/2026-10-22-bonfire.md) covers six configured public portals. Run commands from `scrapers/` with the archive's normal `TB_DATA_DIR`. Only the public listing capture runs nightly. The other commands below are for a supervised collection.

## What the listing tells us

`uv run tb capture-bonfire-listings` archives Open and Past collections. TTC only exposes the Open collection. Keep the exact opportunity URL because a buyer can reuse a printed reference. The Housing profile retains the department label for Toronto Community Housing, Toronto Seniors Housing and joint projects.

`portal_listing.result_notice` records an explicit `IsPublicAward` flag as `public_award` or `no_public_award`. A missing flag remains null. A listing can be Closed even with a public award flag. None of these observations identifies a supplier or proves that the buyer made no award.

## Verify and compare saved listings

Run from `scrapers/` with the original portal directory. The verification reads the local response files and makes no network requests.

```sh
uv run tb verify-bonfire-listings "$TB_DATA_DIR/agencies/bonfire/toronto-community-housing" \
    --on 2026-12-22 --compare 2026-12-18 --database /path/to/bids.sqlite
```

Use the UTC date of the successful landing response. If more than one run started on that date, the command lists the possible landing manifest hashes. Use the full hash in place of the date. Omit `--compare` to inspect one capture. Omit `--database` to compare only what the portal published.

Each new listing capture adds the same `capture_id` to the response manifests for that run, including retries. A comparison starts with the earliest recorded attempt. The verifier rejects overlapping runs, extra retries and responses after a mandatory deferral within the same run. Older files lack that ID. The verifier labels these `legacy_sequence` and takes only a consecutive, strictly ordered landing, Open and Past sequence on the same UTC day before the next landing. That order cannot prove the files came from one process. TTC has only the Open section. The verifier checks the buyer, endpoints, HTTP status, manifests and raw response hashes, then applies the collector's listing checks at the final response time.

The comparison uses the opportunity URL. `added` and `removed` give the observed fields for each URL present in just one capture. They describe only those two captures. A removal from the Open feed does not establish a cancellation. Check `changed` for shifts in the normalized buyer label, dates, publication flags or status. When a Housing department ID has no recognized name, `unrecognized_departments` reports the ID and the name if available. The listing stays unlabelled until the mapping is reviewed. A missing award flag is `unspecified`. Neither supplies a supplier or price.

The optional release opens read-only. Every later listing must agree with its saved fields. Older listings outside the later capture appear in `database_only`. A database can retain an earlier label when the latest response omits it. Investigate a mismatch using the two saved captures before changing any buyer assignment. A failed check exits nonzero. Keep landing pages and raw responses in the local archive.

## Check the current archive offline

```sh
uv run tb verify-bonfire-details --only the-atmospheric-fund
uv run tb verify-bonfire-details --database /path/to/bids.sqlite > bonfire-review.json
```

The verifier opens SQLite read-only and uses the files in `TB_DATA_DIR`. Keep the database and its files together. It reports totals by buyer and one entry per enabled listing. The `missing_buyers` list names authorized profiles with no stored listings in the selected scope. An archive with receipts for only one profile can pass its own `--only` check while a full check still fails. A nonzero exit means a missing buyer, another gap, an empty selection or an error.

| State | How to read it |
|---|---|
| missing | No visit receipt. Award rows and documents are unknown. |
| blocked | A challenge, permission failure, redirect or request limit interrupted the visit. |
| partial | Read the gaps, including sign-in requirements, unavailable files, incomplete tables and advertised awards without visible rows. |
| stale | The listing reference, title, buyer label, posting date, closing date, status or award indicator changed. Earlier successes without these fields need a new visit. |
| invalid | The receipt, saved snapshot, database rows or original bytes failed verification. Inspect the archive before retrying. |
| complete | The visit finished without recorded gaps and the evidence still verifies. An empty award table is only an observation at the time of that visit. |

Read `award_table_observed` with `award_rows`. A visible, empty table gives `true` and `[]`. A missing table gives `false` and `null`. A visit that could not check the table gives `null` for both. A filtered view cannot establish an empty table. Conflicts appear separately in `conflicting_award_rows`. An interrupted visit can leave older verified records in the archive.

Verification checks every Bonfire award for that buyer and opportunity, including its report URL and the numeric value derived from the published amount. Resolve a conflict before refreshing the result.

## Capture one opportunity

Use an environment with normal access to Bonfire and Playwright Chromium. Use only an authorized archival supplier session to download sign-in-only material. Keep its Playwright storage state in a private file outside the repository and data archive, with mode 0600. Set `BONFIRE_STORAGE_STATE` to its path or use `--storage-state`. Never post a session, cookies or signed URLs. Without a session only public controls are available.

```sh
uv run tb capture-bonfire-details --only the-atmospheric-fund \
  --opportunity https://taf.bonfirehub.ca/opportunities/97473
```

For [25Pr02](https://taf.bonfirehub.ca/opportunities/97473), compare the rendered Award Notices table and original `Contract Award Notification.pdf` to the receipt. The [human review](https://github.com/CivicTechTO/toronto-bids/issues/376) saw Buy Social Canada with blank award date and value. November 25, 2025 at 3:17 p.m. EST is the file posting time. Keep that timestamp on the document. A missing or different award row stays open for review. The collector preserves a conflicting table separately from earlier awards.

Compare the downloaded notification with the table before relying on the result. The browser’s suggested filename must match the displayed filename. The automatic check for this opportunity also compares the attachment time, excludes known copies of the RFP and uses Poppler’s `pdftotext` to look for both the printed reference and the supplier. It repeats those checks on the saved file during offline verification. A scan or differently worded PDF can require manual review. Check the original even if the text matches. The two names alone cannot establish what the notice says.

## Backfill in small batches

```sh
uv run tb capture-bonfire-details --only the-atmospheric-fund --limit 5
uv run tb capture-bonfire-details --limit 20
```

Each run is serial and bounded. It takes the pipeline lock, prioritizes flagged awards among unseen listings and rotates incomplete visits by last attempt. Completed, verified listings are skipped. An explicit opportunity always revisits that page. Use `--refresh` to download files again, including replacements with unchanged names and timestamps. `--headed` opens a visible browser.

In the receipt, `current: true` identifies a file downloaded on this visit or matched to the previous visit by filename, description and posting time. A failed refresh leaves the old bytes available with `current: false`. The next ordinary capture retries that download. A complete table must account for all the rows the portal says it displays.

On sign-in requirements, access challenges or rate limits the batch stops. The detail and listing collectors share each buyer’s saved Retry-After deadline. Respect any further instructions from the publisher. Never bypass a challenge or try private projects. If the page only shows part of a table, inspect it before counting the visit as complete. A conflicting award table stays in `conflicting_award_rows` for review. A failed check does not remove earlier awards or supporting files.

Each latest receipt lives at `agencies/bonfire/<buyer>/details/<id>.json`. A sibling directory named for the ID retains each receipt by SHA-256. The archive stores unmodified files at `agencies/bonfire/documents/<sha256>.bin`. Buyer exports contain `bonfire_documents` with source, opportunity, filename, kind, hash, size and relative path. Browser downloads use the opportunity as the stable source. Supplier rows use the exact URL as the agency award reference and report URL with source `bonfire`. Review evidence from other sources separately.

## Attach a public publisher file

After verifying the issuer, file and listing, keep the publisher's stable HTTPS link. This command never downloads a URL or creates a visit receipt.

```sh
uv run tb archive-bonfire-document \
  --opportunity https://taf.bonfirehub.ca/opportunities/97473 \
  --source-url https://taf.ca/custom/uploads/2025/10/RFP-Social-Contracting-Guide-for-Construction-and-Retrofits.pdf \
  --kind solicitation --file /path/to/RFP-Social-Contracting-Guide-for-Construction-and-Retrofits.pdf
```

Use `solicitation`, `award_notice`, `addendum` or `supporting`. File revisions retain distinct hashes. The command rejects empty files, incomplete PDFs or files without a readable page according to Poppler’s `pdfinfo`, unknown listings and URLs containing session parameters.


## Reuse verified publisher PDFs

Three offline imports attach public records to the same opportunities as a browser visit. They do not create a supplier result, change an award flag or mark a visit complete. A report may establish a decision even where Bonfire has no award flag. To review that evidence, follow the exported `source_url` and use the separate agency bid and award records.

1. For `uv run tb import-reviewed bonfire-files`, collect the [registered publisher files](../scrapers/toronto_bids/data/bonfire_publishers.json) in `$TB_DATA_DIR/agencies/bonfire/publisher/<sha256>/<filename>`. Keep the last segment of each publisher URL as written, including percent escapes. Shared sources need only one file. This includes [TAF](research/taf-finance.md), [Quayside’s combined RFQ and eight addenda](https://www.waterfrontoronto.ca/sites/default/files/2022-04/Quayside%20Request%20for%20Qualifications%20%2B%20Addenda%201-8%20%282021%29.pdf), cancelled Exhibition Place tenders and the shared Housing profile’s individual, committee and joint records.
2. For `uv run tb import-reviewed bonfire-reports`, use the original PDFs from the [Exhibition Place](../scrapers/toronto_bids/data/ep_links.toml), [Library](../scrapers/toronto_bids/data/tpl_links.toml) and [Housing](../scrapers/toronto_bids/data/tchc_links.toml) reviews. Include the three `original_report` entries and the [2019–22 Housing schedules](../scrapers/toronto_bids/data/tchc_awards.toml). Include the [additional report references](../scrapers/toronto_bids/data/bonfire_supporting.toml) for rosters and related proceedings. Keep the 184 distinct PDFs as `$TB_DATA_DIR/agencies/<folder>/<sha256>.pdf`, using `ep`, `tpl`, `tchc` and `tchc_awards` respectively. Two report links already appear in the first import.
3. For `uv run tb import-reviewed bonfire-decisions`, retain the Board reports from step 2. Add the [decision and supporting PDFs](../scrapers/toronto_bids/data/bonfire_decisions.toml) as `$TB_DATA_DIR/agencies/<folder>/<sha256>.pdf`. The folder is the registered `collection` except that `tpl_minutes` uses `tpl`. Both Housing folders are needed, `tchc` for staff reports and `tchc_votes` for minutes. The [first review](research/bonfire-decisions.md) explains how to distinguish approvals, changes and deferrals.

Each command checks the publisher hashes, buyer, exact opportunity URL, printed reference, title, closing time and published department. If the source or listing changed, review the discrepancy before updating the register. The transaction preserves prior registrations on error. Each archived file uses one content hash even if a report covers many opportunities.

### Earlier stages in later reports

The [additional register](../scrapers/toronto_bids/data/bonfire_supporting.toml) identifies the PDF page for each match. The four annual Housing schedules support 11 more roster notices. The printed call distinguishes the original fire alarm roster from its second round. The year is the disclosure year, which can follow the notice year. The importer adds no supplier prices for roster entries.

Five Housing reports discuss [RFP 21126](https://torontohousing.bonfirehub.ca/opportunities/43028). Three also discuss [RFP 22091](https://torontohousing.bonfirehub.ca/opportunities/53695). The [2022 history, p. 2](https://torontohousing.ca/sites/default/files/2023-11/item_13_-_change_order_contract_extension_for_the_appliance_program_final1_a.pdf#page=2) describes one qualified proponent on the first call and none on the second. The [2023 report, p. 4](https://torontohousing.ca/sites/default/files/2023-06/item_7a_-_2023-39_-_change_order_contract_extension_for_the_appliance_supply_program_r.pdf#page=4) confirms both cancellations. Contract extensions for the incumbent and RFP 22278 remain separate.

The [Library review](research/issue-381-library.md#december-22-bonfire-follow-up) adds four Board links and two earlier qualification stages. The [Waterfront review](research/issue-385-waterfront.md#ookwemin-minising-block-a) verifies five shortlisted teams directly against two issuer pages. Those HTML pages do not count as PDFs.

### December 22, 2026 replay before the additional Board review

The figures below describe the first 499 report links and 148 decision links. The [additional Board review](research/bonfire-linked-reports.md) adds 90 report links and 109 decision links on 113 of the same notices. It explains how to read the conflicting Library reports and reproduce the larger import.

On a copy of the [public release](https://github.com/CivicTechTO/toronto-bids-data/releases/tag/latest), the first two imports preserved 224 PDFs with 548 associations. Adding the third brought the total to 333 PDFs (242,389,208 bytes) with 696 associations. Running all three again inserted zero rows. The two Housing reports for RFP 22278 concern the same notice and retain distinct hashes. The combined Quayside PDF counts once.

The register includes [Library application instructions and a business continuity posting](research/issue-381-library.md#library-application-deadlines-and-the-business-continuity-posting). The December 22 Library review added seven links to seven original files across six notices.

| Buyer | Opportunities with files | Distinct PDFs | File links | Opportunities flagged for an award |
|---|---:|---:|---:|---:|
| Exhibition Place | 41 | 49 | 50 | 38 |
| The Atmospheric Fund | 13 | 20 | 20 | 8 |
| Shared Housing profile | 406 | 153 | 493 | 357 |
| Toronto Public Library | 61 | 110 | 132 | 0 |
| Waterfront Toronto | 1 | 1 | 1 | 0 |
| TTC | 0 | 0 | 0 | 0 |
| Total | 522 | 333 | 696 | 403 |

The remaining 119 of these 522 listings explicitly lack a public award notice. Another 1,084 of the 1,606 archived listings have no file from these imports. The independent portal receipt audit still applies to every listing.

### Visit receipts across all six profiles

On the December 22 copy the verifier found **1,603 listings without a visit receipt and three blocked visits**. The blocked visits were [TAF 25Pr02](https://taf.bonfirehub.ca/opportunities/97473), [Exhibition Place 62685](https://explace.bonfirehub.ca/opportunities/62685) and [TTC 110871](https://ttc.bonfirehub.ca/opportunities/110871). All three stopped before the award table and file list. The receipts cannot show which individual downloads require sign-in.

Across 1,606 listings, 733 carry a public award flag, 840 explicitly lack one and 33 have no recorded flag. The publisher imports left the visit results and flags unchanged. The original TAF award notification still needs an authorized visit.

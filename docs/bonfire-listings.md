# Bonfire listings, awards and supporting documents

The [collection permission](permissions/2026-10-22-bonfire.md) covers six configured public portals. Run commands from `scrapers/` with the archive's normal `TB_DATA_DIR`. Only the public listing capture runs nightly. The other commands below are for a supervised collection.

## What the listing tells us

`uv run tb capture-bonfire-listings` archives Open and Past collections. TTC only exposes the Open collection. Keep the exact opportunity URL because a buyer can reuse a printed reference. The Housing profile retains the department label for Toronto Community Housing, Toronto Seniors Housing and joint projects.

`portal_listing.result_notice` records an explicit `IsPublicAward` flag as `public_award` or `no_public_award`. A missing flag remains null. A listing can be Closed even with a public award flag. None of these observations identifies a supplier or proves that the buyer made no award.

## Check the current archive offline

```sh
uv run tb verify-bonfire-details --only the-atmospheric-fund
uv run tb verify-bonfire-details --database /path/to/bids.sqlite > bonfire-review.json
```

The verifier opens SQLite read-only and uses the files in `TB_DATA_DIR`. Keep the database and its files together. It reports totals by buyer and one entry per enabled listing. A nonzero exit means a gap, an empty selection or an error.

| State | How to read it |
|---|---|
| missing | No visit receipt. Award rows and documents are unknown. |
| blocked | A challenge, permission failure, redirect or request limit interrupted the visit. |
| partial | Read the gaps, including sign-in requirements, unavailable files, incomplete tables and advertised awards without visible rows. |
| stale | The listing status or award indicator changed. |
| invalid | The receipt, saved snapshot, database rows or original bytes failed verification. Inspect the archive before retrying. |
| complete | The visit finished without recorded gaps and the evidence still verifies. An empty award table is only an observation at the time of that visit. |

## Capture one opportunity

Use an environment with normal access to Bonfire and Playwright Chromium. Use only an authorized archival supplier session to download sign-in-only material. Keep its Playwright storage state in a private file outside the repository and data archive, with mode 0600. Set `BONFIRE_STORAGE_STATE` to its path or use `--storage-state`. Never post a session, cookies or signed URLs. Without a session only public controls are available.

```sh
uv run tb capture-bonfire-details --only the-atmospheric-fund \
  --opportunity https://taf.bonfirehub.ca/opportunities/97473
```

For [25Pr02](https://taf.bonfirehub.ca/opportunities/97473), compare the rendered Award Notices table and original `Contract Award Notification.pdf` to the receipt. The [human review](https://github.com/CivicTechTO/toronto-bids/issues/376) saw Buy Social Canada with blank award date and value. November 25, 2025 at 3:17 p.m. EST is the file posting time. Keep that timestamp on the document. A publisher copy of the RFP or a Board report cannot establish that the original notice was downloaded.

## Backfill in small batches

```sh
uv run tb capture-bonfire-details --only the-atmospheric-fund --limit 5
uv run tb capture-bonfire-details --limit 20
```

Each run is serial and bounded. It takes the pipeline lock, prioritizes flagged awards among unseen listings and rotates incomplete visits by last attempt. Completed, verified listings are skipped. An explicit opportunity always revisits that page. Use `--refresh` to download files again, including replacements with unchanged names and timestamps. `--headed` opens a visible browser.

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

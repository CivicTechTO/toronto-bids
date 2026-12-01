# Public Bonfire listings (#110, #134)

`tb capture-bonfire-listings` captures public opportunity metadata for enabled Bonfire buyers (`--only toronto-public-library` runs a single buyer). It also runs as the isolated `bonfire listings` step in `tb nightly`.

Enabled buyers are configured in `BONFIRE_PORTALS` (with written permission recorded in [permissions/2026-10-22-bonfire.md](permissions/2026-10-22-bonfire.md)):

- Toronto Public Library (`tpl.ca` links to `torontopubliclibrary.bonfirehub.ca`)
- Shared TCHC / TSHC portal (`torontohousing.bonfirehub.ca`)
- Waterfront Toronto (`waterfrontoronto.bonfirehub.ca`)
- Exhibition Place (`explace.bonfirehub.ca`)
- The Atmospheric Fund (`taf.bonfirehub.ca`)
- Toronto Transit Commission (`ttc.bonfirehub.ca`, configured with `open_only: True` because TTC disables Past Public Opportunities and 307-redirects that endpoint to `/portal`; #313)

Other Bonfire buyers can be added after checking their live portal responses and updating config and fixtures.

## Endpoints and validation

Bonfire's public portal JS (`BFUtil.loadSection`) loads complete Open and Past collections with two anonymous GET requests (no server-side pagination):

- `/PublicPortal/getOpenPublicOpportunitiesSectionData`
- `/PublicPortal/getPastPublicOpportunitiesSectionData` (skipped only when a portal is explicitly configured `open_only: True`)

The adapter checks `success == 1`, the project map, required fields, public visibility, dates, and known workflow codes. Unknown envelope fields fail validation so newly introduced pagination cannot be missed silently. Empty collections are valid; missing collections, login HTML, redirects, or `success = false` fail the capture.

## Rate limits and backoff

- Each buyer capture makes three serial GET requests (landing page, Open, Past — or two for `open_only` portals) with at least 1 second between requests (including retries) and an identifying project `User-Agent`.
- Transport errors, 429s, and 5xx errors retry up to 3 times with 2s, 4s, and 8s backoff, extended by `Retry-After` if present. Delays over 60 seconds abort with a failure and persist the deadline in `retry-not-before.txt` so subsequent runs wait. Other 4xx errors and redirects stop immediately.
- Although `robots.txt` generally disallows bots, access is covered by explicit permission. The adapter never logs in or downloads bid documents, private opportunities, or submissions.

## Storage, interpretation, and export

- **Raw archives**: Original bytes (`.bin`, content-addressed by SHA-256) and request manifests (URL, status, timestamp, SHA-256, `Content-Type`, `Retry-After`, no cookies/auth) are written to `<DATA_DIR>/agencies/bonfire/<buyer-slug>/` before parsing, including error responses.
- **Database**: Each public project becomes a `portal_listing` keyed by `(buyer, /opportunities/<ProjectID>)`. Printed `ReferenceID` values are optional, non-unique labels and are not joined to board reports. All records are validated before any DB write. Refreshes update non-null fields while keeping IDs, `first_seen`, and prior values for missing fields; absent listings are never deleted or closed.
- **Dates and statuses**: `DateClose` is interpreted as UTC (`+00:00`), matching the portal's JS. No posting date is invented. Statuses map to the portal UI's public labels (`Open`, `Closed`, `Awarded`, `Cancelled`) rather than raw internal codes. Cancelled listings keep their scheduled close date; reopened listings require unambiguous prior-open-period evidence. An `Awarded` badge never creates a supplier or dollar award row.
- **Exports**: Published under `buyers[].portal_listings` in JSON and in `portal_listing` for CSV/Parquet (with `source = 'bonfire'` and source attribution). Per-buyer failures surface in exit codes and `sync_run` without blocking supplier rebuild or export.

## Supporting documents

Register existing publisher-supplied files against the exact archived Bonfire opportunity URL. Use a stable public provenance URL, such as the opportunity page when the publisher provides a session-specific download URL. The command reads a local original and stores its bytes by SHA-256. Repeating the import keeps the same record, and changed bytes are retained as a separate version.

```sh
uv run tb archive-bonfire-document \
  --opportunity 'https://taf.bonfirehub.ca/opportunities/97473' \
  --source-url 'https://taf.ca/custom/uploads/2025/10/RFP-Social-Contracting-Guide-for-Construction-and-Retrofits.pdf' \
  --kind solicitation \
  --file ./RFP-Social-Contracting-Guide-for-Construction-and-Retrofits.pdf
```

The SQLite `bonfire_document` table and buyer-level `bonfire_documents` export preserve the filename, document kind, provenance URL, size, and hash. The content stays in the local archive under `agencies/bonfire/documents/`. The listing URL distinguishes separate opportunities with the same printed reference.


## Award notices and portal downloads

The detail collector uses the same Playwright dependency as Ariba. It reads the visible Award Notices table and the project's Supporting Documentation controls. Each award uses the exact Bonfire opportunity URL for its procurement identity. Supplier, decision date, and value come from separate columns, with empty fields kept null. File publication times stay in the capture receipt. An `Awarded` badge helps prioritize backfill and supplies no award fact.

Authenticate a dedicated archival account in the usual Bonfire interface from a machine that can reach the opportunity. Save a Playwright session file outside the repository with owner-only access. For example, an interactive `playwright codegen --save-storage /private/path/bonfire.json <opportunity-url>` session saves the browser state on exit. Set its mode to `0600` and reuse it from the same approved capture machine. Use `--headed` when that machine has a desktop available.

```sh
uv run tb capture-bonfire-details \
  --only the-atmospheric-fund \
  --opportunity https://taf.bonfirehub.ca/opportunities/97473 \
  --storage-state /private/path/bonfire.json
```

Then run bounded batches by buyer using `--only <buyer-slug> --limit 20`. A normal batch resumes incomplete opportunities and skips complete captures with the same listing status and verified bytes. Use `--refresh` to check for new notices or file versions on complete opportunities. JSON receipts under `agencies/bonfire/<buyer>/details/` record visible award fields, original-file hashes, and unresolved download gaps. The command returns nonzero for a blocked or partial capture. A Cloudflare challenge ends the batch so it does not repeatedly contact the blocked portal.

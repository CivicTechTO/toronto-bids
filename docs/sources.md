# City Sources, Ariba Attachments & Supplier Linking

## Core City feeds (`tb sync`)

Run in order by `pipeline.default_sources()`:

1. **`schema_check`** (`sources/schema_check.py`): Samples OData and CKAN feeds on every sync and reports renamed/dropped upstream fields without blocking ingestion.
2. **OData (`sources/odata.py`, `overwrite=True`)**: Authoritative feeds for competitive solicitations (`feis_solicitation_published`, including nested `Awarded_Suppliers`) and sole-source contracts (`feis_non_competitive_published`).
3. **CKAN Open Data (`sources/ckan.py`, `overwrite=False`)**: Historical backfill and cross-check (`tobids-awarded-contracts`, `tobids-all-open-solicitations`, `tobids-non-competitive-contracts`), plus the forward-looking `capital-project-pipeline` (`overwrite=True`). Resource UUIDs rotate on refresh and are resolved at runtime via `package_show`.
4. **SAP Ariba Discovery (`sources/ariba.py`)**: Public JSON search + detail APIs capturing open City postings before closing dates pass. Detail requests frequently return HTTP 500; subsequent runs fill gaps idempotently.
5. **Suspended & Disqualified Firms (`sources/suspended_firms.py`)**: Parses the City's public suspension registry.

## Ongoing City enrichments

- **Award Summary Forms (`tb enrich-awards --download`)**: Downloads post-2025-10-01 Award Summary Form PDFs linked from OData and extracts participating/losing bids via the `award_summary` corpus.
- **Committee / Council awards (`tb enrich-committee-awards --scrape`)**: Discovers post-2025-10-01 committee and Council procurement award reports via CKAN voting records + TMMIS, downloads staff reports, and extracts bids via the `committee` corpus.
- **Suspended-firm council decisions (`tb enrich-council`)**: Scrapes TMMIS council items referenced by `suspended_firm.council_authority` using headed Chromium (Akamai blocks headless browsers). Runs on the 1st of each month in `tb nightly`.
- **Ariba attachments (`tb enrich-ariba-attachments --capture`)**: Logs into Ariba behind the Respond gate with headed Chromium (`playwright` + `pyvirtualdisplay`), downloads files from open solicitations into `<DATA_DIR>/ariba/attachments/Doc<n>.zip`, and indexes recursive ZIP contents into `ariba_attachment`. Bundle bytes stay on disk and are not published; `bids.json` exports the file index.

## Post-sync linking passes (`pipeline.linking_passes()`)

1. **`title_cleanup`** (`title.py`): Clears placeholder titles (like `Doc-3524228095`) to `NULL` so real titles can backfill via `COALESCE`.
2. **`ariba_bridge`** (`linking/ariba.py`): Links `ariba_posting` rows to `solicitation` using `/RfxEvent/preview/<id>` in `ariba_posting_link`.
3. **`amount_backfill` & `amount_labels`** (`linking/amount_labels.py`): Parses single CAD dollar values into `*_numeric` and applies manual verdicts from `data/amount_labels.toml` to `*_labelled` / `*_verdict`.
4. **`supplier_dimension`** (`linking/supplier.py`): Rebuilds canonical `supplier` rows and backfills `supplier_id` FKs across `award`, `noncompetitive`, `suspended_firm`, `bid`, `agency_award`, and `agency_bid`.

### Supplier normalization rules (`supplier_key`)

1. Strip footnote markers, appendix wrappers and trailing non-compliance notes. Omit pure footnotes, unnamed-party labels and publication or cancellation statuses from the supplier directory. Keep each original observation and amount. For example, [TTC P31CA18428](https://www.merx.com/ttc/ttcpurchasingandsales/solicitations/REQUEST-FOR-BIDS-FOR-THE-SUPPLY-OF-TANDEM-AXLE-TRACTORS-BID-NO-P31CA18428/0000146921) retains `Undisclosed` and $160,000.00 with an empty supplier ID. Status checks match the whole label, so a name like `Confidential Solutions Inc.` still gets a supplier ID.
2. Extract 6–7 digit Ontario/Canada/Quebec corporation numbers as `#<number>`.
3. For trade-name markers (`o/a`, `operating as`, `c.o.b.`, `d.b.a.`, `t/a`), keep the legal base (unless generic like `"ontario ltd"`).
4. Lowercase, strip punctuation, and collapse whitespace (preserving legal suffixes like `inc`/`ltd` to avoid false merges).

# Toronto Bids Project

The Toronto Bids Project makes public procurement data from the City of Toronto and its agencies accessible and searchable after bids close. The City and its agencies publish solicitations and awards across fragmented feeds and portals, and much of that record becomes hard to reach once closing dates pass. This project collects those records into a local SQLite database and exports them as public JSON, CSV, Parquet, and SQLite datasets.

## Quick start

All code lives in [`scrapers/`](scrapers/), a `uv`-managed Python 3.12+ package that installs the `tb` CLI. Core syncing requires no browser, login, or API keys.

```shell
cd scrapers
uv sync
uv run tb sync      # fetch core City sources into files/bids.sqlite
uv run tb status    # row counts and last run per source
uv run tb export    # write JSON, CSV, Parquet, and frozen SQLite exports
uv run pytest       # offline test suite (uses local fixtures)
```

See [`scrapers/README.md`](scrapers/README.md) for CLI commands, [`docs/README.md`](docs/README.md) for architecture and source guides, and [`deploy/README.md`](deploy/README.md) for nightly scheduling and publishing.

## What it collects

- **City solicitations & awards**: Open, awarded, and cancelled procurements from the City's OData feed, backfilled from CKAN Open Data, including split awards and standing-offer call-ups.
- **Non-competitive contracts**: Sole-source awards, recipients, and stated justifications.
- **Bids**: Participating and losing bidders extracted from post-2025 Award Summary Forms and standing committee/Council award reports.
- **Ariba Discovery postings & attachments**: Open postings archived before closing dates pass, plus a file index of solicitation attachments.
- **Suspended & disqualified firms**: The City's public suspension registry, linked to authorizing City Council items.
- **Agency & corporation records**: Board reports (TRCA, Toronto Zoo, Exhibition Place, TPA, TTC 2025+, TCHC, TPL, TPSB), public portal listings (bids&tenders, Bonfire, MERX), and Waterfront Toronto monthly awards.
- **Suppliers**: A canonical `supplier` table linking awards, bids, non-competitive contracts, and suspensions across sources.

## Attribution

Some agency portal listings are collected under written permission on condition that each body is credited as the source. Attribution notices are included in `meta.attribution` in the exported JSON, with permission records in [`docs/permissions/`](docs/permissions/). Keep those notices intact if you republish agency data.

## Project status

The scraper runs on a nightly schedule and publishes open data releases to `CivicTechTO/toronto-bids-data` for the static frontend at `CivicTechTO/toronto-bids-frontend`.

## Contributing

This is a [CivicTechTO](https://civictech.ca/) project. Issues and pull requests are welcome.

The test suite runs offline against local fixtures with no database, credentials, or network access:

```shell
cd scrapers
uv sync
uv run pytest
```

Council and PDF tests invoke `pdftotext` and skip if missing; install Poppler (`brew install poppler` on macOS or `apt-get install -y poppler-utils` on Debian/Ubuntu) to run them locally.

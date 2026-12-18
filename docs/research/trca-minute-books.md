# TRCA minute books from 1983 through 2012

The [historical review for #384](https://github.com/CivicTechTO/toronto-bids/issues/384) adds **1,224 procurements, 8,301 bid observations and 1,340 approvals** from 100 distinct public PDFs. Individual year guides below identify the resolutions, printed prices and exceptions. The year denotes the collection. Some decisions were made the next year.

| Evidence on a procurement | Calls |
| --- | ---: |
| Bid and approval | 1,066 |
| Bid only | 113 |
| Approval only | 39 |
| Heading only | 6 |
| **Total** | **1,224** |

The observations include 5,139 distinct pairs of procurement reference and printed bidder name. A firm can quote several lots or appear at qualification and again at tender. Of the 8,301 rows, 4,376 identify a lot, 7,479 have a numeric price, 364 have only price text and 458 have no price. A numeric value can be a unit rate. Read `price_header`, `lot`, `result_stage`, `status` and `hst_basis` with it. Published awards include changes, ceilings and roster decisions. Adding every amount would double count some commitments.

For example, the [2011 opening table, page 2](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=426330&dbid=0#page=2) says the column includes HST, but Strachan’s cell explicitly says “$899,300.00 + HST”. Its row keeps the full text, a numeric value of 899300 and the exclusion. [A51/11](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=421563&dbid=0#page=122) records the disqualification and the separate $961,598 selection. No tax is added or removed.

## The six headings without individual results

- The [1986 report](trca-history-1986.md) refers two vehicle purchases, FOD86-14 and FOD86-15, to management. It gives no names or decisions for those calls.
- The [1989 comparison](trca-history-1989.md) lists ED89-08 beside ED89-07. The common price schedule appears once under ED89-07. Two budgets shared by all three sites appear once under ED89-06. The same volume records 35 unnamed replies to an accounting request for information. The later request for proposals has its own named submissions.
- The [1996 mural review](trca-history-1996.md#don-valley-brick-works) separates 11 first-stage submissions without a full name list from the subsequent design proposals.
- The [1997 Kortright invitation](trca-history-1997.md) names a delegated selection process. Three invitations do not establish three submissions.

## Reproduce the review

Work from `scrapers/`. Set `TB_DATA_DIR` to a scratch directory containing a copy of the release database named `bids.sqlite`. For each selected year, stage the PDF files listed in its guide at `$TB_DATA_DIR/agencies/trca_history/<sha256>.pdf`. The full collection occupies about 3.6 GB. The same book can supply a tender opening in one year and a later approval in another.

Use the PDFs preserved for the [historical collection](https://github.com/CivicTechTO/toronto-bids/issues/224) when available. The public Laserfiche links identify the sources. A direct request can return a viewer page or an empty response. Only the archived edition with the listed SHA-256 is accepted.

This optional check lists any missing files, their expected names and the public source links. It checks all 30 years offline. Set `years = [2011]` to check a single year.

```sh
uv run --locked python - <<'PY'
from pathlib import Path
import hashlib
import os

from toronto_bids.sources.trca_review import _minute_books, _url

years = range(1983, 2013)
folder = Path(os.environ["TB_DATA_DIR"]) / "agencies/trca_history"
checked = set()
missing = 0
for year in years:
    books = _minute_books(f"trca_history_{year}.toml")["documents"]
    for doc, entry in books.items():
        sha = entry["sha256"]
        if sha in checked:
            continue
        checked.add(sha)
        path = folder / (sha + ".pdf")
        if not path.is_file():
            print(_url(doc), path.name)
            missing += 1
            continue
        with path.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != sha:
                raise ValueError(f"Changed TRCA book {doc}")
print(f"Verified {len(checked) - missing} files, {missing} missing")
if missing:
    raise SystemExit(1)
PY
```

Run `uv run --locked tb import-reviewed trca-2011` for 2011, or `uv run --locked tb import-reviewed trca-1983-2012` after staging all 100 PDFs. The [importer](../../scrapers/toronto_bids/sources/trca_review.py) works offline. It checks each file’s SHA-256 digest and the existing database rows before inserting the reviewed material. One conflicting record or missing file stops the collection. A full run verifies each shared book once and refreshes supplier links once if rows were added.

On copies of the December 18, 2026 release, both chronological orders and the single command produced identical `trca_history` facts. The original six calls, 37 bids and five approvals remained in place. The resulting totals were **1,230 calls, 8,338 bid observations and 1,345 approvals**. Repeating either approach added zero rows.

## Annual sources

The PDF column counts the books required by each year. The total counts distinct files. The two numeric columns show how many of the preceding observations have parseable amounts.

| Review | PDFs | Calls | Bid rows | Numeric prices | Approvals | Numeric amounts |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [1983](trca-history-1983.md) | 2 | 58 | 281 | 269 | 91 | 76 |
| [1984](trca-history-1984.md) | 1 | 60 | 391 | 348 | 82 | 75 |
| [1985](trca-history-1985.md) | 2 | 25 | 214 | 179 | 25 | 23 |
| [1986](trca-history-1986.md) | 2 | 26 | 335 | 279 | 25 | 21 |
| [1987](trca-history-1987.md) | 2 | 41 | 383 | 359 | 45 | 33 |
| [1988](trca-history-1988.md) | 4 | 51 | 542 | 487 | 47 | 40 |
| [1989](trca-history-1989.md) | 6 | 45 | 212 | 177 | 42 | 39 |
| [1990](trca-history-1990.md) | 6 | 32 | 308 | 279 | 29 | 27 |
| [1991](trca-history-1991.md) | 6 | 40 | 349 | 309 | 58 | 35 |
| [1992](trca-history-1992.md) | 4 | 25 | 314 | 282 | 45 | 22 |
| [1993](trca-history-1993.md) | 5 | 32 | 248 | 214 | 32 | 28 |
| [1994](trca-history-1994.md) | 9 | 57 | 396 | 361 | 88 | 62 |
| [1995](trca-history-1995.md) | 5 | 42 | 291 | 250 | 41 | 34 |
| [1996](trca-history-1996.md) | 3 | 51 | 282 | 275 | 46 | 41 |
| [1997](trca-history-1997.md) | 6 | 43 | 230 | 220 | 44 | 39 |
| [1998](trca-history-1998.md) | 5 | 45 | 410 | 393 | 39 | 35 |
| [1999](trca-history-1999.md) | 5 | 38 | 270 | 256 | 41 | 33 |
| [2000](trca-history-2000.md) | 6 | 41 | 188 | 181 | 38 | 33 |
| [2001](trca-history-2001.md) | 5 | 28 | 151 | 144 | 31 | 30 |
| [2002](trca-history-2002.md) | 5 | 31 | 193 | 174 | 39 | 32 |
| [2003](trca-history-2003.md) | 4 | 37 | 152 | 146 | 37 | 35 |
| [2004](trca-history-2004.md) | 6 | 67 | 268 | 247 | 66 | 59 |
| [2005](trca-history-2005.md) | 7 | 52 | 447 | 405 | 53 | 35 |
| [2006](trca-history-2006.md) | 4 | 43 | 182 | 167 | 39 | 39 |
| [2007](trca-history-2007.md) | 5 | 23 | 156 | 145 | 24 | 20 |
| [2008](trca-history-2008.md) | 4 | 37 | 197 | 191 | 40 | 39 |
| [2009](trca-history-2009.md) | 5 | 25 | 221 | 193 | 25 | 23 |
| [2010](trca-history-2010.md) | 4 | 30 | 124 | 98 | 33 | 32 |
| [2011](trca-history-2011.md) | 5 | 50 | 296 | 247 | 50 | 45 |
| [2012](trca-history-2012.md) | 4 | 49 | 270 | 204 | 45 | 44 |
| **Total** | **100** | **1,224** | **8,301** | **7,479** | **1,340** | **1,129** |

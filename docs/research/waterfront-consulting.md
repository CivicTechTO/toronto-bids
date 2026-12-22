# Waterfront Toronto and the City consulting registers

The [monthly ledger](https://www.waterfrontoronto.ca/opportunities/procurement/awarded-contracts) remains the source for Waterfront Toronto awards. The [consulting comparison](../../scrapers/toronto_bids/linking/waterfront_consulting.py) writes a separate CSV. It does not insert or change awards, solicitations, supplier identities or bids.

## What the workbook records mean

The City’s [2017–2021](https://ckan0.cf.opendata.inter.prod-toronto.ca/dataset/91cf5765-3d3f-4d55-9eea-acb1d4222928/resource/8e5bde15-436d-45d7-b9a9-ad28992b12f2/download/2017-2021-consulting-database-xlsx.xlsx), [2022–2023](https://ckan0.cf.opendata.inter.prod-toronto.ca/dataset/91cf5765-3d3f-4d55-9eea-acb1d4222928/resource/e5aedced-8db9-429c-9cb4-c01cf1393160/download/2022-2023-consulting-database-xlsx.xlsx), [2024](https://ckan0.cf.opendata.inter.prod-toronto.ca/dataset/91cf5765-3d3f-4d55-9eea-acb1d4222928/resource/8f0725a9-8010-464a-925e-0208b5151a8d/download/2024-consulting-database-xlsx.xlsx) and [2025](https://ckan0.cf.opendata.inter.prod-toronto.ca/dataset/91cf5765-3d3f-4d55-9eea-acb1d4222928/resource/52eea9e1-444c-490a-b5a6-28007d47373c/download/2025-consulting-database-xlsx.xlsx) registers give 190 annual observations under **Toronto Waterfront Revitalization Corporation** in column E. The worksheet totals from 2019 to 2025 are 34, 26, 31, 30, 27, 22 and 20. The [2012–2016 register](https://ckan0.cf.opendata.inter.prod-toronto.ca/dataset/91cf5765-3d3f-4d55-9eea-acb1d4222928/resource/09ded087-6958-4487-81b4-33e1e4ce1954/download/2012-2016-consulting-database-xlsx.xlsx) contains no rows for that reporting body.

The export keeps the worksheet and physical row, F’s contract or order date, G’s complete reference cell, H’s payee and I’s description. It omits the annual payments in J. Dates in F sometimes predate both the worksheet year and the ledger’s publication month. Keep repeated payments and compound cells intact. The 115 distinct reference cells are not a count of contracts.

| Review result | Annual rows | Distinct cells |
| --- | ---: | ---: |
| One plausible ledger entry for comparison | 39 | 22 |
| Multiple references or a range in the same cell | 47 | 25 |
| Unresolved suffix | 39 | 23 |
| Other related or ambiguous work | 18 | 12 |
| Conflicting payees | 2 | 1 |
| Single number without an established link | 45 | 32 |

The [register](../../scrapers/toronto_bids/data/waterfront_consulting.toml) records comparison reasons and source hashes. An absent link can reflect differences in reporting scope. No City order number appears as a matching ledger reference. The names, dates and scope support review, without establishing which supplier submitted a proposal or whether a ledger entry represents the same order.

* Ketchum’s 2352 recurs in 2019 row 177, 2020 row 181 and 2021 row 254. Compare the November 2019 fundraising entry `2019-11#3`. Eleven of the 22 candidate reference cells share a month with the corresponding ledger entry.
* The 2021 workbook names Weirfolds in row 512 for utility relocations involving CreateTO easements. `2021-05#2` names Weirfoulds. Preserve both spellings. On the marine strategy update, 2296 names Lura Consulting and `2019-06#2` names WSP. Leave that one unlinked.
* On the 2023 worksheet, rows 231 and 232 both say `2640.R03`. They name Pallett Valo LLP and Miller Thomson LLP and carry different dates. Keep the payees separate, including when reviewing the broader `2640.R01-R07` range.
* The City’s Waterfront Secretariat accounts for twelve excluded rows. They occur in 2015 (59, 77), 2016 (76, 184), 2017 (217), 2018 (257), 2019 (329–330), 2024 (161–162) and 2025 (156–157).

## Reproduce the comparison

Use a copy of the December 18, 2026 release. Place the [five workbooks and archived ledger](../../scrapers/toronto_bids/data/waterfront_consulting.toml) at `agencies/consulting/<sha256>.xlsx` and `waterfront/<ledger_sha256>.html` in `TB_DATA_DIR`. Existing shared workbooks under `agencies/zoo/` are also recognized. From `scrapers/` run the following.

```sh
uv run --locked python -m toronto_bids.linking.waterfront_consulting "$TB_DATA_DIR" > waterfront-consulting.csv
```

Totals go to standard error. The exporter validates all input files, the 517 publication blocks and the ordered content of the 516 award rows before emitting a CSV. A changed publication or ledger requires a fresh comparison. On an isolated copy the export was byte-identical before and after two opposite orders of monthly replay and the [48-submission review](issue-385-waterfront.md). The original award IDs stayed intact.

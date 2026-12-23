# What the Bid Committee and Police reported about submissions

The [December 23 review](research/runtime-count-reviews-2026-12-23.json) explains **14 of the 1,028 open cases** in the [December 22 audit](extraction-count-audit-2026-12-22.md). The remaining 1,014 cases cover 1,029 URL warnings. Of those cases, 762 have an empty cached bid list and 252 have a partial one.

These decisions concern reported counts. They leave the original extraction, supplier identities, prices, votes and qualification scores unchanged.

## City Bid Committee

Thirteen reports concern ten competitions. The appendices total 61 reported bids or proposals and 17 cached names when counted by report. Three competitions appear twice. Never add a replacement report to the participation count for the original call.

| Call | Reported / named in each report | Evidence and limits |
| --- | --- | --- |
| 113-2009 | 6 / 1 | The [appendix](https://www.toronto.ca/legdocs/mmis/2009/bd/bgrd/backgroundfile-21625.pdf#page=8) names Kretcon. It prints 09TE-126TU where the [summary](https://www.toronto.ca/legdocs/mmis/2009/bd/bgrd/backgroundfile-21625.pdf#page=2) prints 09TE-126T. |
| 3907-09-5159 | 4 / 1 twice | The [original](https://www.toronto.ca/legdocs/mmis/2009/bd/bgrd/backgroundfile-22449.pdf#page=7) and [revision](https://www.toronto.ca/legdocs/mmis/2009/bd/bgrd/backgroundfile-22469.pdf#page=3) include one informal bid and name Martinway at 89 Northline. The [cover](https://www.toronto.ca/legdocs/mmis/2009/bd/bgrd/backgroundfile-22469.pdf#page=1) also prints 3907-07-5159. |
| 134-2009 | 3 / 1 | [Two formal bids and one informal bid](https://www.toronto.ca/legdocs/mmis/2009/bd/bgrd/backgroundfile-22829.pdf#page=9) include Nu-Con. The [option report](https://www.toronto.ca/legdocs/mmis/2010/bd/bgrd/backgroundfile-33729.pdf#page=9) says two. Its separate warning stays open. |
| 9108-08-7117 | 6 / 1 then 6 / 2 | The [original](https://www.toronto.ca/legdocs/mmis/2009/bd/bgrd/backgroundfile-23993.pdf#page=8) names 4 Mode. The [replacement](https://www.toronto.ca/legdocs/mmis/2010/bd/bgrd/backgroundfile-27314.pdf#page=6) records cancellation, an unnamed bidder who failed Fair Wage and Guardian agreeing to honour its bid. Both count six including two disqualifications. |
| 97-2010 | 10 / 4 | [Fifteen firms qualified](https://www.toronto.ca/legdocs/mmis/2010/bd/bgrd/backgroundfile-32072.pdf#page=11), ten bid and [four were selected](https://www.toronto.ca/legdocs/mmis/2010/bd/bgrd/backgroundfile-32072.pdf#page=12). Keep the original spelling of each name. The upset limits cannot establish bid prices. |
| 8001-10-5095 | 2 / 1 twice | The [first request](https://www.toronto.ca/legdocs/mmis/2010/bd/bgrd/backgroundfile-33351.pdf#page=19) names Heddle Marine Service Inc. [Adding a third ferry](https://www.toronto.ca/legdocs/mmis/2010/bd/bgrd/backgroundfile-33731.pdf#page=1) leaves the [same RFQ dates and count](https://www.toronto.ca/legdocs/mmis/2010/bd/bgrd/backgroundfile-33731.pdf#page=4). |
| 6112-11-3023 | 2 / 1 | The [appendix](https://www.toronto.ca/legdocs/mmis/2011/bd/bgrd/backgroundfile-37605.pdf#page=11) names East-Court Ford Lincoln. The [cover](https://www.toronto.ca/legdocs/mmis/2011/bd/bgrd/backgroundfile-37605.pdf#page=2) omits the last digit of the RFQ. |
| 0504-11-0085 | 8 / 1 | The [revised appendix, pp. 13–14](https://www.toronto.ca/legdocs/mmis/2012/bd/bgrd/backgroundfile-45288.pdf#page=13) names Medical Mart. The [earlier appendix](https://www.toronto.ca/legdocs/mmis/2011/bd/bgrd/backgroundfile-39729.pdf#page=5) prints “One (8)”. Its warning stays open. |
| 71-2012 | 5 / 1 | The [appendix](https://www.toronto.ca/legdocs/mmis/2012/bd/bgrd/backgroundfile-47871.pdf#page=3) counts four formal bids and one informal bid. It omits “Company” from the [cover’s Aquicon label](https://www.toronto.ca/legdocs/mmis/2012/bd/bgrd/backgroundfile-47871.pdf#page=1). |
| 3405-12-3117 | 3 / 1 | The [appendix, pp. 14–15](https://www.toronto.ca/legdocs/mmis/2012/bd/bgrd/backgroundfile-52635.pdf#page=14) identifies RIVA MODELLING SYSTEMS as proponent. The [cover](https://www.toronto.ca/legdocs/mmis/2012/bd/bgrd/backgroundfile-52635.pdf#page=2) uses the singular. The City feed’s RFQ label remains unresolved. |

Another 77 partial Bid Committee cases stay open. For example, [3303-11-3015, pp. 17–18](https://www.toronto.ca/legdocs/mmis/2011/bd/bgrd/backgroundfile-39286.pdf#page=17) reports eleven. The sixth cached name breaks across a footer and an appendix heading. Neither page independently verifies the full name.

## Toronto Police Service Board

In [RFS 2016-04, P159, p. 207](https://tpsb.ca/wp-content/uploads/download-manager-files/acminutes_june17_public.pdf#page=207), 49 firms downloaded the package, 25 submitted responses and the résumés covered 74 candidates. The [three interviews](https://tpsb.ca/wp-content/uploads/download-manager-files/acminutes_june17_public.pdf#page=208) concern candidates. The public report names no responding firm. The review binds the excerpt starting at page 205 to the complete minutes. It covers only the original request.

## Reproduce the review

Start at the qualification branch root with the dependencies installed. Set `TB_DATA_DIR` to a folder containing an original December 22 `bids.sqlite` copy with SHA-256 `4bdd90cb69efa39468f1490a69cd0b33e36fc656bef09e95b6199f2301096e53`. Use the [original PDF inventory](extraction-count-audit-2026-12-22.md) with files named `<sha256>.pdf` under `PDF_DIR`. The sixteen PDFs were already in that inventory.

```sh
uv run --locked --offline --project scrapers python docs/research/verify-count-pages.py \
  "$PDF_DIR" --date 2026-12-23
uv run --locked --offline --project scrapers tb extraction-counts \
  --reviews docs/research/runtime-count-reviews-2026-12-17.json \
  --reviews docs/research/runtime-count-reviews-2026-12-18.json \
  --reviews docs/research/runtime-count-reviews-2026-12-22.json \
  --reviews docs/research/runtime-count-reviews-2026-12-23.json \
  --out count-discrepancies-23.json
```

The page check verifies 93 passages across 16 PDFs containing 389 pages. This includes supporting citations in the companion reports. The count command exits with status 1 because cases remain open. It reads 4,945 cached documents by URL and reports 2,176 warnings, 1,147 explained. It reports no malformed results or unused decisions. The JSON SHA-256 is `509cee201ce8c063d7a271acb7b5d647fdc5a068d903f96278936a57e89a85d9`. The command omits the optional Housing reviews so the totals can be reproduced independently.

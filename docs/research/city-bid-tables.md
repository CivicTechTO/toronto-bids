# City submissions, group prices and repeated reports

A check of the December 22, 2026 [release](https://github.com/CivicTechTO/toronto-bids-data/releases/tag/latest) for [#302](https://github.com/CivicTechTO/toronto-bids/issues/302) found bid rows named for totals, lots and accounting codes. Eleven competitions in the retired City panel import had at least one such row. A twelfth report repeats a competition. The [register](../../scrapers/toronto_bids/data/city_bid_tables.toml) records the **entire** earlier and reviewed tables, including the amounts associated with misleading labels.

On a release copy, 147 rows become 118 observations, including 50 numeric prices. An observation may describe one supplier in one group, a refusal to bid on one lot, or a non-compliant submission. Counting rows alone cannot establish how many firms responded. The review leaves two printed counts unresolved.

| Council report and physical PDF pages | Original → reviewed | Evidence and limits |
| --- | ---: | --- |
| [2015.BD3.2, pp. 1–3](https://www.toronto.ca/legdocs/mmis/2015/bd/bgrd/backgroundfile-74058.pdf#page=3) | 7 → 4 | The call summary identifies four proposals. Wireless Systems Solutions and Baka supplied hardware for Telus and Bell. The funding table includes both dealers and a grand total. The four proposal prices remain blank. |
| [2017.BA16.6, pp. 1, 3 and 5](https://www.toronto.ca/legdocs/mmis/2017/ba/bgrd/backgroundfile-102530.pdf#page=5) | 7 → 5 | Nine declared, **four unnamed**. The table gives five separate respondents. The double asterisk explains why Spencer R. Higgins fell below the Panel's review threshold. The title and table identify 9118-16-7240 despite the footer discrepancy. |
| [2019.BA4.8, pp. 6–7](https://www.toronto.ca/legdocs/mmis/2019/ba/bgrd/backgroundfile-123033.pdf#page=6) | 60 → 22 | The City reports 24 bids. The 12 groups show **22 base prices** from nine named suppliers. The two missing entries remain unexplained. Use the net column. A single asterisk identifies a corrected amount and two indicate non-compliance. Table 2 spells the Apogee supplier Siemens Canada Inc. Option years and totals belong to the financial summary. |
| [2019.BA40.10, p. 3](https://www.toronto.ca/legdocs/mmis/2019/ba/bgrd/backgroundfile-136551.pdf#page=3) | 11 → 5 | GFL's single bid covers schedules A–E. The five prices total $909,775 before HST. [Pages 1–2](https://www.toronto.ca/legdocs/mmis/2019/ba/bgrd/backgroundfile-136551.pdf#page=1) exclude $177,075 in unbalanced Schedule C items from the award. The $732,700 net award matches OData. |
| [2019.BA40.11, p. 3](https://www.toronto.ca/legdocs/mmis/2019/ba/bgrd/backgroundfile-136561.pdf#page=3) | 10 → 4 | CBRE and ACML both bid on two lots. Prices include HST. Contingency applies to the awards. |
| [2020.BA105.1, pp. 5–7](https://www.toronto.ca/legdocs/mmis/2020/ba/bgrd/backgroundfile-157180.pdf#page=6) | 12 → 41 | 37 Standard entries and four SAP entries identify 39 proponents. 2iSolutions and InnoAgile appear twice. Preserve the printed suffixes for each category. One star means the proposal failed Stage 1, two mean the score fell below the Stage 2A threshold, three identify Stage 2B. All 41 prices remain blank. |
| [2021.BA155.4, pp. 4–5](https://www.toronto.ca/legdocs/mmis/2021/ba/bgrd/backgroundfile-171239.pdf#page=4) and [2021.BA158.1, pp. 3–4](https://www.toronto.ca/legdocs/mmis/2021/ba/bgrd/backgroundfile-171857.pdf#page=3) | 27 → 13 | Both name the same 13 proponents. The [September item was withdrawn](https://secure.toronto.ca/council/agenda-items.do?meeting=2021.BA155). Keep both reports and attach the bids once to the [October decision](https://secure.toronto.ca/council/agenda-item.do?item=2021.BA158.1). The later report marks 11 firms below 75%. Star and Garda were selected. |
| [2022.BA200.13, pp. 5–6](https://www.toronto.ca/legdocs/mmis/2022/ba/bgrd/backgroundfile-229148.pdf#page=6) | 5 → 13 | Four districts, ten prices before HST, two explicit no-bids and one non-compliant Eagle Autowerks row across the table. |
| [2023.BA12.4, p. 4](https://www.toronto.ca/legdocs/mmis/2023/ba/bgrd/backgroundfile-234003.pdf#page=4) | 3 → 5 | Two suppliers, three lots. Prices exclude HST and miscellaneous cost. Toromont declined lot 2. Cubex declined lots 1 and 3. These two identical Cubex cells share a bid key and one header records both lot numbers. |
| [2023.BA18.6, p. 3](https://www.toronto.ca/legdocs/mmis/2023/ba/bgrd/backgroundfile-234865.pdf#page=3) | 2 → 3 | Wilcox Door Service priced three groups using first-year quantities before HST. |
| [2023.BA27.5, pp. 2–3](https://www.toronto.ca/legdocs/mmis/2023/ba/bgrd/backgroundfile-236519.pdf#page=3) | 3 → 3 | Move three zone labels out of the Armstrong Monitoring Corporation's name. Annual quantities exclude HST and markup. |

The `price_header` field retains each column's scope. The two category lists keep their printed name suffixes because the same proponent can have different outcomes. The supplier links join those variants. Only explicit non-compliance and no-bid cells set the corresponding statuses. The source reviews above explain the other threshold and eligibility notes.

## Identifiers and dates

The wireless call number 2104-14-3019 matches OData `2104143019` after removing separators. Both sources give July 9 and August 18, 2014 as the issue and closing dates. The Council report describes an RFP and OData labels it RFQ. The review creates one explicit link and preserves both descriptions. The second explicit link keeps the withdrawn report with Doc2991705089 once the repeated rows are removed.

The three existing 2019 crosswalks stay in place. For 4305-18-5085 the report gives RFQ and September 18, 2018. OData gives RFT and October 5. Both show November 16 as the deadline. For 6037-18-0250 the report gives December 18, 2018 as the issue date and OData gives January 23, 2019. Both give March 7, 2019 as the deadline. The security, material handling and door service reports give closing dates of July 2, 2021, December 23, 2022 and January 31, 2023 respectively. The corresponding OData dates are July 1, December 20 and January 27. The review leaves those dates as published. The heritage and IT reports have no matching solicitation row in this release.

## Reproduce on a copy

Use the SQLite release with SHA-256 `4bdd90cb69efa39468f1490a69cd0b33e36fc656bef09e95b6199f2301096e53`. Set `TB_DATA_DIR` to a scratch directory with a copy as `bids.sqlite`. From `scrapers/`, download the 15 original PDFs once. The second command verifies them offline. The existing [#164 verification](issue-164-bid-coverage.md) has a separate file set.

```sh
uv run python -m toronto_bids.sources.city_documents "$TB_DATA_DIR" --bid-tables --download
uv run python -m toronto_bids.sources.city_documents "$TB_DATA_DIR" --bid-tables
uv run tb import-reviewed city-bid-tables
uv run tb import-reviewed city-bid-tables
```

The [import](../../scrapers/toronto_bids/sources/city_bid_tables.py) checks each PDF digest, report set, title, solicitation, crosswalk and complete bid table before changing any competition. Both security reports are checked together. The release has no local decision text for these items. If Council supplies a decision later, check it before replaying. The first pass removes 101 earlier rows, revises 28 in place, adds 72 and creates the two links. Retained keys keep their IDs and first-seen times. The CLI rebuilds supplier links in the same transaction.

The second pass reports zero changes. Fixed-time JSON exports agreed across both passes. Bids with both a Council reference and a matching document number stay under their Council item. The two security reports also appear under the solicitation. Replaying the Award Summary and Bid Committee caches preserved all panel rows. The original reports, awards, extraction cache and unrelated panel bids were unchanged by the import.

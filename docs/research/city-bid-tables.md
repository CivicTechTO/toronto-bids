# City submissions, group prices and repeated reports

A check of the December 22, 2026 [release](https://github.com/CivicTechTO/toronto-bids-data/releases/tag/latest) for [#302](https://github.com/CivicTechTO/toronto-bids/issues/302) found bid rows named for totals, lots and accounting codes. Eleven competitions in the retired City panel import had at least one such row. A twelfth report repeats a competition. The [register](../../scrapers/toronto_bids/data/city_bid_tables.toml) records the **entire** earlier and reviewed tables, including the amounts associated with misleading labels.

On a release copy, 147 rows become 118 observations, including 50 numeric prices. An observation may describe one supplier in one group, a refusal to bid on one lot, or a non-compliant submission. Counting rows alone cannot establish how many firms responded. The first eleven competitions leave two printed counts unresolved. The [six additional calls](#six-calls-with-missing-submission-tables) add 187 observations to the same review. Across all 17 calls the result is 305 observations including 63 prices.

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

## Identifiers and dates for the first eleven competitions

The wireless call number 2104-14-3019 matches OData `2104143019` after removing separators. Both sources give July 9 and August 18, 2014 as the issue and closing dates. The Council report describes an RFP and OData labels it RFQ. The review creates one explicit link and preserves both descriptions. The second explicit link keeps the withdrawn report with Doc2991705089 once the repeated rows are removed.

The three existing 2019 crosswalks stay in place. For 4305-18-5085 the report gives RFQ and September 18, 2018. OData gives RFT and October 5. Both show November 16 as the deadline. For 6037-18-0250 the report gives December 18, 2018 as the issue date and OData gives January 23, 2019. Both give March 7, 2019 as the deadline. The security, material handling and door service reports give closing dates of July 2, 2021, December 23, 2022 and January 31, 2023 respectively. The corresponding OData dates are July 1, December 20 and January 27. The review leaves those dates as published. The heritage and IT reports have no matching solicitation row in this release.

## Six calls with missing submission tables

The [position register](city-bid-categories.csv) preserves 777 printed entries. The bid table needs only 187 additional observations. A supplier can respond in multiple categories and receive different evaluations. The register keeps each mark in its printed context. It separates the 435 submission positions and 30 district prices from 166 recommendations, 51 rankings, five amendment entries and 90 superseded positions. The 187 rows comprise 13 distinct name and price combinations and 174 unpriced labels. A name in two calls counts once in each call.

For a spot check, use the report number in the CSV to find `backgroundfile-<report>.pdf` in the [file register](../../scrapers/toronto_bids/data/city_bid_tables.toml). Pages are one-based, including covers. Lines count blank lines in `pdftotext -layout` output, starting again after each form feed. Position is list order within the printed group, including the order on each amendment. Only the separate rank column records an explicit ranking. The scope column uses a common description from the submission list. Appendix headings can vary for the same category. The original spelling and punctuation help identify unresolved discrepancies.

### Vehicle repairs

[2018.BA64.1, p. 4](https://www.toronto.ca/legdocs/mmis/2018/ba/bgrd/backgroundfile-112819.pdf#page=4) reports nine bids for RFQ 6102-17-0253. [Attachment 1](https://www.toronto.ca/legdocs/mmis/2018/ba/bgrd/backgroundfile-112820.pdf) prints nine names across 30 district entries. Thirteen distinct prices include HST and any prompt-payment discount shown. The light and medium vehicle group and the heavy duty group have different totals. Preserve Maaco’s $234,971.748 exactly. Do not multiply the prices by the 70/30 assignment shares.

An asterisk identifies a mandatory requirement failure. A plus identifies the unsuccessful heavy duty site visit. The [2019 amendment, pp. 1–2](https://www.toronto.ca/legdocs/mmis/2019/ba/bgrd/backgroundfile-123034.pdf#page=2) identifies the February 21, 2018 adoption and requests a legal name change. Keep A&M’s original submission label. The initial report prints February 12, 2017 despite the November 2017 issue date.

### Employment services

[2019.BA54.2, pp. 5–8](https://www.toronto.ca/legdocs/mmis/2019/ba/bgrd/backgroundfile-139808.pdf#page=5) states 157 bids and 90 proponents. Its three lists give 50, 24 and 41 positions across 88 literal labels. A single asterisk means below 65% and a double asterisk means non-compliant. The [adopted report](https://secure.toronto.ca/council/report.do?meeting=2019.BA54&type=decisions) also recommends Riverdale Immigrant Women’s Centre for a program whose submission list omits it. Keep the 80 recommendation positions separate.

The [first amendment, p. 2](https://www.toronto.ca/legdocs/mmis/2020/ba/bgrd/backgroundfile-141662.pdf#page=2) and [second amendment, p. 3](https://www.toronto.ca/legdocs/mmis/2020/ba/bgrd/backgroundfile-147044.pdf#page=3) refer to 9155-19-7127. The number wraps over two lines. Of [three January additions](https://secure.toronto.ca/council/report.do?meeting=2020.BA62&type=decisions) and [two April additions](https://secure.toronto.ca/council/report.do?meeting=2020.BA75&type=decisions), four had an earlier threshold mark. Only Hammer Heads Program adds a name. The new scores and the balance of the stated 157 bids remain unknown. The January minutes date the report to 2020 while its cover prints 2019.

### Professional development

The [December 24 decision](https://secure.toronto.ca/council/report.do?meeting=2019.BA60&type=decisions) rescinded [2019.BA57.1, pp. 8–10](https://www.toronto.ca/legdocs/mmis/2019/ba/bgrd/backgroundfile-140734.pdf#page=8) and adopted [2019.BA60.5, pp. 9–11](https://www.toronto.ca/legdocs/mmis/2019/ba/bgrd/backgroundfile-141318.pdf#page=9). Both reports print 90 positions with the same names and marks. Their 29 literal labels do not reconcile with 28 proponents and 94 bids. Keep the two Skillsoft labels and both spellings of the Institute on Governance. Count the revised table once. B1 repeats the same marked name at positions 3 and 6. D4 received no bids. An asterisk means the proponent fell below the threshold for one or more topics.

### Industrial supplies

[2020.BA77.1, p. 4](https://www.toronto.ca/legdocs/mmis/2020/ba/bgrd/backgroundfile-147084.pdf#page=4) names four proponents under Ariba 2056216916. Canadian Bearings, Guillevin International and Wurth Canada fell below 75%. The report gives no prices for individual offers. It gives November 21 as the close. The cancelled OData entry for 6302190229 shows November 4. The review preserves the printed Ariba number on the four bids and adds no link to that entry.

### Supplier qualifications

[2021.BA124.4, pp. 9–13](https://www.toronto.ca/legdocs/mmis/2021/ba/bgrd/backgroundfile-164459.pdf#page=9) lists all 138 category submissions but gives 25 proponents for 26 literal names. An asterisk indicates non-compliance and a caret indicates a score below 70%. [Appendix A, pp. 15–17](https://www.toronto.ca/legdocs/mmis/2021/ba/bgrd/backgroundfile-164459.pdf#page=15) lists 86 recommendations. D2 includes WOOD in submissions and AMEC Foster Wheeler in recommendations. Leave the discrepancy visible. The appendix also changes punctuation on two STEER entries.

[2022.BA197.1, pp. 5–8](https://www.toronto.ca/legdocs/mmis/2022/ba/bgrd/backgroundfile-228858.pdf#page=5) lists all 88 submissions from 26 names. A single asterisk indicates non-compliance, a double asterisk a technical shortfall and a caret failure to rank after pricing. [Appendix A, pp. 12–14](https://www.toronto.ca/legdocs/mmis/2022/ba/bgrd/backgroundfile-228858.pdf#page=12) ranks 51 entries. Category 10 had six submissions but only one passed. The City cancelled that category. The ranks cover prequalification across categories. Only categories 6–9 were proposed for rotational blanket contracts on page 2. Agreement ceilings give no individual bid price.

The two qualifications have printed Ariba numbers. The release has no matching OData entries. The employment and professional development calls stay with Council. Both employment dates agree with OData. For professional development the two reports give January 9, 2019 for issue and OData gives December 17, 2018. The closing dates agree. The compact RFQ and RFP numbers in the register guard against a conflicting import. No new solicitation links are needed for these six calls.

## Reproduce on a copy

Use the SQLite release with SHA-256 `4bdd90cb69efa39468f1490a69cd0b33e36fc656bef09e95b6199f2301096e53`. Set `TB_DATA_DIR` to a scratch directory with a copy as `bids.sqlite`. From `scrapers/`, download the 26 original PDFs once. The second command verifies them offline. The existing [#164 verification](issue-164-bid-coverage.md) has a separate file set.

```sh
uv run python -m toronto_bids.sources.city_documents "$TB_DATA_DIR" --bid-tables --download
uv run python -m toronto_bids.sources.city_documents "$TB_DATA_DIR" --bid-tables
uv run tb import-reviewed city-bid-tables
uv run tb import-reviewed city-bid-tables
```

The [import](../../scrapers/toronto_bids/sources/city_bid_tables.py) checks each PDF digest, report set, title, solicitation, crosswalk and complete bid table before changing any competition. Both security reports are checked together. The release has no local decision text for these items. If Council supplies a decision later, check it before replaying. The first pass removes 101 earlier rows, revises 28 in place, adds 259 and creates the two links. An upgrade from [the first 11 calls](https://github.com/CivicTechTO/toronto-bids/pull/428) adds 187 observations and changes none of the earlier 118. Retained keys keep their IDs and first-seen times. The CLI rebuilds supplier links in the same transaction.

The second pass reports zero changes. Both the full import and the upgrade produced repeatable fixed-time JSON exports. Bids with both a Council reference and a matching document number stay under their Council item. The two security reports also appear under the solicitation. Replaying the Award Summary and Bid Committee caches preserved all panel rows. The original reports, awards, extraction cache and unrelated panel bids were unchanged by the import.

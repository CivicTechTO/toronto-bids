# TRCA annual procurement summaries, 2019–23

The first review of the [five annual tables](../../scrapers/toronto_bids/data/trca_procurements.toml) accounted for **747 additional purchases and 854 named bid observations** in the December 18, 2026 offline replay for [#384](https://github.com/CivicTechTO/toronto-bids/issues/384). Each observation comes from the supplier cell on a specific competitive row. The response counts alone cannot identify other bidders.

| Annual summary | Rows checked | New cost and bidder | New cost only | Bidder on existing cost | Already represented | Roster | Held |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [2019](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5571) | 346 | 133 | 64 | 84 | 44 | 18 | 3 |
| [2020](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=7129) | 233 | 94 | 0 | 56 | 67 | 16 | 0 |
| [2021](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=12376) | 225 | 109 | 27 | 44 | 23 | 18 | 4 |
| [2022](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=14222) | 271 | 114 | 43 | 58 | 34 | 12 | 10 |
| [2023](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=16645) | 249 | 114 | 49 | 48 | 29 | 6 | 3 |
| Total | 1,324 | 564 | 183 | 290 | 197 | 70 | 20 |

## Evidence and scope

The review compared two independent readings of 150 PDF pages. One used the PDF table geometry. The other mapped words from Poppler to cell borders in the rendered page. Row numbers count data rows on each page, including subtotals in the ordinal and excluding headings. The two roster entries at the top of [2020, p. 26](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=7129#page=26) repeat the last two on p. 25. The totals above exclude these two copies and four 2023 subtotals. [Roster costs](trca-annual-costs.md) require separate checks on shared values and actual appointments.

* The contract cost excludes the contingency column and revisions. Keep the printed supplier, project and scope. Remove spacing within a monetary value. The summary provides no submitted price, individual compliance finding or decision date. The 183 additions from limited tendering supply only the cost and supplier.
* Unnumbered calls use the canonical report URL and a page and row fragment. Both 2023 copies cite the available PDF and share the same row identity. The [import](../../scrapers/toronto_bids/sources/trca_procurements.py) checks the PDF digest, source text and ordered extraction before supplementing a summary. An unverified or changed record cannot establish a new link.
* The 290 links require the precise reviewed award, including its report, supplier spelling, contract value and date where supplied. Four are from the [October 28, 2022 minutes](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=12936) and three from the [June 23, 2023 minutes](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=14777). The remaining links are to existing schedule entries. For 10039753, the [2023 table, p. 5](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=16645#page=5) gives $567,648.75 for 6,425 tonnes. The motion authorizes $567,648. Keep the motion value and add only the named bidder. The adjoining row for 10039751 uses the trading name printed in the same motion.
* Similar amounts alone supply no identity. The [2019 roof replacement, p. 37](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5571#page=37) and a separate legal survey both cost $10,500. Keep all three $90,000 orders with Gordon Food Service for [Albion Hills](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=14222#page=5), [Claremont](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=14222#page=7) and [Lake St George](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=14222#page=10). The two 2021 oil tank and furnace repair orders cover properties in different regions.
* The 2022 and 2023 wagon ride rows show different selection methods and different numbers of responses. The goose relocation rows explicitly identify 2021 and 2023. The 2023–24 Laserfiche renewal has an explicit term. Other identical assurance plan costs remain open.

## Twenty rows held out of the supplement

| Report | Physical page and data row | Reason |
| --- | --- | --- |
| 2019 | 9.2, 47.4, 50.1 | Partial repeat in a supplier cell, Lallemand and Bioforest together, and an assurance plan with an unclear term. |
| 2021 | 1.7, 7.5, 26.4, 27.4 | Fuel repeats the 2020 wording, totals and counts. Partners in Project Green combines development and support while [report 8510](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=8510) describes them separately. Two more cells repeat the Lallemand and assurance plan ambiguities. |
| 2022 | 1.8, 3.11, 7.10, 9.17, 12.3, 12.6, 12.7, 16.3, 18.7, 20.3 | Three cells combine firms, three names are visibly clipped on [p. 12](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=14222#page=12), and the Tyler amount differs from 10033543. The gift shop, assurance plan and website entries lack a secure distinction from earlier work. |
| 2023 | 2.8, 5.8, 14.6 | One empty supplier cell and two combined names. The golf cart cost also differs from 10040280. |

The visible name at [2023, p. 15, row 3](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=16645#page=15) is S.L. NATURAL FIBRE PRODUCTS INC. Both text readers include two stray letters before it. The register follows the rendered page.

## Four appointments missing from the 70 roster entries

A separate pass over the vendor-of-record tables identified four more arrangements with 11 published supplier names. The tables give a shared contract cost for each arrangement. Keep the names as unpriced appointments with no inferred award date, bid price, or extra bidder. The shared costs remain in the review register.

| Report and row | Appointment | Named | Responded | Contract cost |
| --- | --- | ---: | ---: | ---: |
| [2019, p. 56, row 1](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5571#page=56) | Construction waste disposal | 4 | 5 | $90,200 |
| [2019, p. 57, row 2](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5571#page=57) | Phase 1 environmental site assessment | 2 | 2 | $240,000 |
| [2019, p. 57, row 3](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5571#page=57) | Pool chemicals | 3 | 3 | $95,830.08 |
| [2021, p. 23, row 7](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=12376#page=23) | Sweeper and flusher truck services | 2 | 4 | $118,957 |

The [2019 revisions, p. 20](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5572#page=20) show a different $90,000 woody debris arrangement. The [2021 construction waste roster](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=12376#page=21) names only two suppliers. The [2022 schedules, pp. 13–14](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=14222#page=13) give a different Phase 1 roster and also name Trinity and PGL on appraisal work. The [2023 pool purchase](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=16645#page=4) names Glen Chemicals alone. The [2019 sweeper entry](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5571#page=55) names a single firm at a different cost. These entries remain distinct.

The four additions bring the supplement to 751 new headings, 758 awards and 854 unpriced bid observations. The 747 individually priced awards and 11 unpriced roster appointments account for all 758 awards.

## Arithmetic checks

The printed contract-cost totals reconcile to the cent in 2019, 2020 and 2022. The 2021 rows sum to $45,025,445.18, $3.18 above the whole-dollar total. In 2023 the rows sum to $51,865,599.78 against a printed $51,814,893.37. The $13,956.41 difference in the low-bid subtotal equals the [rotary tiller on p. 7](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=16645#page=7). The remaining $36,750 difference in limited tendering and the $3,675 contingency difference are unresolved. The register preserves individual contract amounts. These tables can repeat procurements from earlier periods and cannot be summed as new spending.

Run `uv run tb extract --corpus trca --limit 0 --backfill` in `scrapers` against a disposable copy with the reviewed caches. [Tests](../../scrapers/tests/test_trca_procurements.py) cover missing and pending reports, changed extractions, separate scopes at equal prices, duplicate publication URLs and replay. Before later decision reconciliation, the TRCA Board results moved from 987 calls, 1,342 bids and 1,354 awards to 1,734 calls, 2,196 bids and 2,101 awards. All 64 portal links and the existing rows survived.

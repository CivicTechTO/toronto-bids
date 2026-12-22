# City awards of CAD $3 million or more

[Issue #164](https://github.com/CivicTechTO/toronto-bids/issues/164) asks which City OData solicitations have at least one linked bid. The [public release](https://github.com/CivicTechTO/toronto-bids-data/releases/tag/latest) used here was generated December 17, 2026 at 11:27 UTC. Its SQLite SHA-256 was `a4b24366833aa6b2bd28cdbb7b567e1a44b30984a89a15338cccb91b69259d73`.

| Read-only audit or rehearsal on a copy | Linked / 434 | Linked bid rows | Missing | CAD without linked bids |
| --- | ---: | ---: | ---: | ---: |
| Release, exact document numbers alone | 402 | 1,966 | 32 | $394,227,095.54 |
| Release, including unambiguous council references | 419 | 2,049 | 15 | $261,782,454.45 |
| Release, also resolving four reviewed alternate documents | 423 | 2,062 | 11 | $216,165,040.29 |
| Copy after importing the joint fuel competition | 424 | 2,066 | 10 | $136,964,205.59 |
| Same copy after importing Highland Creek | 425 | 2,072 | 9 | $122,469,805.59 |
| Same copy after matching archived City notices | 428 | 2,084 | 6 | $91,339,488.54 |

The measure uses each solicitation’s largest qualifying OData line from January 1, 2020 onward. It measures archive coverage. A gap does not imply that nobody bid. The last three rows are local rehearsals. The first four aliases change attribution without adding bids. The fuel and Highland Creek imports add ten City bids. [Three archived notice matches](city-archived-calls.md) link twelve existing bids without changing any result.

## Seven solicitations issued since 2021

The December release already contains the nine named submissions recovered in [PR #372](https://github.com/CivicTechTO/toronto-bids/pull/372). Rechecking the four reports against their original hashes confirmed the receipt lists below. The three other solicitations still need a publisher record of submissions at closing.

| Document | Outcome and evidence |
| --- | --- |
| `3872270278` | Two nRFP submissions. The [procurement section, p. 5](https://www.toronto.ca/legdocs/mmis/2023/gg/bgrd/backgroundfile-237724.pdf#page=5) identifies the correct Doc despite a title misprint. |
| `4502108451` | Two nRFP submissions. The [receipt list, p. 5](https://www.toronto.ca/legdocs/mmis/2025/gg/bgrd/backgroundfile-253128.pdf#page=5) and [fairness monitor](https://www.toronto.ca/legdocs/mmis/2025/gg/bgrd/backgroundfile-253129.pdf) resolve the conflicting footer. |
| `5060162215` | Three proposals for PM9A/PM9B. The [staff report, p. 7](https://www.toronto.ca/legdocs/mmis/2025/gg/bgrd/backgroundfile-256852.pdf#page=7) separates the RFP responses from eligibility under `3279961432`. |
| `4589616736` | Two submissions for the invitational RFS. See [panel table 2, p. 3](https://www.toronto.ca/legdocs/mmis/2024/ba/bgrd/backgroundfile-247006.pdf#page=3). |
| `5078202940` | Hold. The [shelter renovations attachment, p. 2](https://www.toronto.ca/legdocs/mmis/2025/gg/bgrd/backgroundfile-260447.pdf#page=2) names three awardees. The [City record](https://www.toronto.ca/business-economy/doing-business-with-the-city/searching-bidding-on-city-contracts/toronto-bids-portal/#awarded/952c62c2-6125-474a-b7a6-83604267c921) has no staff attachment identifying submissions. |
| `4348716584` | Hold. The [subsequent RFP](https://www.toronto.ca/business-economy/doing-business-with-the-city/searching-bidding-on-city-contracts/toronto-bids-portal/#awarded/5d592752-a3f6-42b5-8811-0409fb653488) lists four eligible suppliers. The [Maximo RFSQ](https://www.toronto.ca/business-economy/doing-business-with-the-city/searching-bidding-on-city-contracts/toronto-bids-portal/#awarded/b18e60e6-7814-4040-9826-256c035acae7) and Kidstown `4275189070` both show Rutherford’s $19.8M award on May 8, 2024. Retain both published lines pending clarification. |
| `5111227848` | Hold. The [City’s only attachment](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/Y7iLOmLIOFjxZnvI_ysonw) is a notice of intended procurement. The [2020 receipt list](https://secure.toronto.ca/council/agenda-item.do?item=2020.BA92.1) concerns `2278656726`, a different competition for similar work. |

## Historical references

The [four reviewed panel records](../../scrapers/toronto_bids/data/panel_aliases.toml) apply only when the OData identifier, stored report URL, hash, target and complete bidder list agree. The panel Doc must have no solicitation of its own. The JSON export keeps that printed number on the bid under its OData parent. SQLite, CSV and Parquet retain the source rows.

| OData document | Panel Doc | Bid rows | Evidence |
| --- | --- | ---: | --- |
| `3405190301` | `2115727879` | 3 | [BA71.3](https://www.toronto.ca/legdocs/mmis/2020/ba/bgrd/backgroundfile-146746.pdf) gives call 3405-19-0301. |
| `8720190000` | `1844251415` | 4 | [BA64.5](https://www.toronto.ca/legdocs/mmis/2020/ba/bgrd/backgroundfile-145213.pdf) gives tender 87-2019. |
| `3412190273` | `2036198510` | 2 | [BA65.4](https://www.toronto.ca/legdocs/mmis/2020/ba/bgrd/backgroundfile-145732.pdf) gives RFQ 3412-19-0273. |
| `2678413650` | `2678423650` | 4 | [BA124.1](https://www.toronto.ca/legdocs/mmis/2021/ba/bgrd/backgroundfile-164441.pdf) and the [archived City award](https://web.archive.org/web/20210423093936id_/https://wx.toronto.ca/inter/pmmd/callawards.nsf/postedawards?OpenView) identify Gardiner assignment nRFP-20ECS-TI-01GE. The table heading misprints the number of an [unrelated tender](https://secure.toronto.ca/council/agenda-item.do?item=2021.BA117.2). |

Three historical holds remain after these imports. The [original City award list](https://web.archive.org/web/20201206015126id_/https://wx.toronto.ca/inter/pmmd/callawards.nsf/postedawards?OpenView&Start=1&ExpandView) explicitly identifies tender 16-2020 as Doc `2401515363`. Its $25,018,223.55 Sanscon award differs by one cent from `1620200000`, with different opening and closing dates. Keep the four submissions under the identified Doc pending confirmation of a duplicate. See the [original historical review](https://github.com/CivicTechTO/toronto-bids/blob/fc13501ff9ebabb50d32f137a3087a579c6ed68e/docs/research/issue-164-bid-coverage-follow-up.md#remaining-historical-records-for-disclosure) for the other holds and the [draft routine disclosure request](https://github.com/CivicTechTO/toronto-bids/blob/fc13501ff9ebabb50d32f137a3087a579c6ed68e/docs/research/issue-164-bid-coverage-follow-up.md#routine-disclosure-for-the-three-modern-holds).

### Evidence on the other two historical holds

| OData document | Published evidence and the remaining question |
| --- | --- |
| [0203190221](https://www.toronto.ca/business-economy/doing-business-with-the-city/searching-bidding-on-city-contracts/toronto-bids-portal/#awarded/6cf9e39e-7068-4f1c-a17b-1398ac372d23) | The [July notice of intended procurement](https://web.archive.org/web/20190825013057id_/https://wx.toronto.ca/inter/pmmd/calls.nsf/goodsservices?OpenView) and [November listing](https://web.archive.org/web/20191122190548id_/https://wx.toronto.ca/inter/pmmd/calls.nsf/goodsservices?OpenView) both describe custodial services. The [later call](https://web.archive.org/web/20191122190959id_/https://wx.toronto.ca/inter/pmmd/calls.nsf/51cd9fe98e5ad4ec8525729e00504f29/ea0834de6138c283852584a4006aabc2?OpenDocument) gives Doc `1960427682`. Its [attachment](https://web.archive.org/web/20191122190956id_/https://wx.toronto.ca/inter/pmmd/calls.nsf/EA0834DE6138C283852584A4006AABC2/$file/NOIP%20Doc.%201960427982.pdf) gives `1960427982` and SAP event `7293168`. The July call package or a City record mapping both identifiers to one sourcing event could resolve the link. |
| [0904197171](https://www.toronto.ca/business-economy/doing-business-with-the-city/searching-bidding-on-city-contracts/toronto-bids-portal/#awarded/27243f75-6bdd-47c7-9cf0-54f441b3a2b9) | The [play-space inspection award](https://web.archive.org/web/20200812040946id_/https://wx.toronto.ca/inter/pmmd/callawards.nsf/posted+awards?OpenView&ExpandView) identifies only At Home & Play Inspections. Its printed `$33,732,60` cannot confirm OData’s $3,373,260. The bid-opening register and signed purchase order would establish the participants and amount. |

For custodial services, the three original supplier amounts of $14,886,269, $5,179,267 and $4,393,328 each identify only `0203190221` in the release. The [staff report, pp. 2–3 and 10](https://www.toronto.ca/legdocs/mmis/2020/gl/bgrd/backgroundfile-147394.pdf#page=10) gives September 19, 2019 as the issue date. The [fairness monitor, p. 6](https://www.toronto.ca/legdocs/mmis/2020/gl/bgrd/backgroundfile-147396.pdf#page=6) gives September 18 and the October 23 original closing seen in OData. Both reports describe 14 addenda and a December 2 final closing. Eight initial proposals and six best-and-final offers belong to separate stages.

## Outstanding submission records on December 18

Rechecking the [City OData feed](https://secure.toronto.ca/c3api_data/v2/DataAccess.svc/pmmd_solicitations/feis_solicitation_published) by all six document numbers and then their `Parent_Id` values returned the same six awarded records. Searching `id` for those parent values returned no additional publication. OData and CKAN agree on ten supplier, amount and date combinations. These are awards. They do not establish the original receipt lists.

The City’s [November 2020 routine disclosure plan, pp. 4–5](https://www.toronto.ca/wp-content/uploads/2020/10/9717-PMMD-Routine-Disclosure-Plan.pdf#page=4) directs requests for earlier solicitation documents and pre-evaluation results to `citybids@toronto.ca`. It describes names for RFPs and RFSQs, and names and totals for RFQs and tenders. The following requests remain unsent.

| Call and published closing | Record needed |
| --- | --- |
| `0203-19-0221`, October 23, 2019 | July notice and addenda linking the call to the SAP event, if any. The later [2023](https://www.toronto.ca/legdocs/mmis/2023/gg/bgrd/backgroundfile-236820.pdf#page=3) and [2024](https://www.toronto.ca/legdocs/mmis/2024/gg/bgrd/backgroundfile-248402.pdf#page=5) reports trace the contracts to 1960427682. The July identifier is still missing. |
| `0904-19-7171`, September 30, 2019 | Receipt list and value on the signed order. The [December award archive](https://web.archive.org/web/20201206015126id_/https://wx.toronto.ca/inter/pmmd/callawards.nsf/postedawards?OpenView&Start=1&ExpandView) repeats the malformed amount from August. |
| `1620200000`, May 5, 2020 | Confirmation of the relation to [16-2020, Doc2401515363](https://www.toronto.ca/legdocs/mmis/2020/ie/bgrd/backgroundfile-148333.pdf#page=7), which the feed says opened May 8 and closed June 8. Request a separate tender register if unrelated. |
| `4348716584`, March 5, 2024 | RFSQ receipt list for SAP event 18256361 and the source of the Rutherford line. The later [phase 1](https://www.toronto.ca/legdocs/mmis/2025/ba/bgrd/backgroundfile-256642.pdf#page=2) and [phase 3](https://www.toronto.ca/legdocs/mmis/2025/ba/bgrd/backgroundfile-256271.pdf#page=2) reports identify two submissions each under their own documents. Keep the different supplier spellings printed there. |
| `5078202940`, June 26, 2025 | Receipt list for SAP event 22958376 covering all three shelters, with any site allocations as submitted. The [City summary](https://www.toronto.ca/legdocs/mmis/2025/gg/bgrd/backgroundfile-260446.pdf) and its schedule cover awards. |
| `5111227848`, August 8, 2025 | Receipt list for SAP event [23201007](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/Y7iLOmLIOFjxZnvI_ysonw#page=2). The [November–February schedule, p. 6](https://www.toronto.ca/legdocs/mmis/2026/gg/bgrd/backgroundfile-284588.pdf#page=6) names GHD on storm outfalls under Doc5231927599. No 5111227848 or corresponding City award link appeared there or in the [February](https://www.toronto.ca/legdocs/mmis/2026/gg/bgrd/backgroundfile-285441.pdf), [revised February](https://www.toronto.ca/legdocs/mmis/2026/gg/bgrd/backgroundfile-285863.pdf), [March](https://www.toronto.ca/legdocs/mmis/2026/gg/bgrd/backgroundfile-286489.pdf) or [April](https://www.toronto.ca/legdocs/mmis/2026/gg/bgrd/backgroundfile-287142.pdf) schedules through May 12, 2026. |

## Joint fuel call 6907-19-0145

The [City report, pp. 6–7](https://www.toronto.ca/legdocs/mmis/2019/gl/bgrd/backgroundfile-139305.pdf#page=6) and [TTC report, pp. 1 and 5](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2019/November_12/Reports/5_Supply_of_Diesel_Fuel.pdf?rev=2f3d66d2896b496d9ea5040f534f605c&hash=B137653EE6C37D6FAAC4A13DF8F6C655#page=5) both name Canada Clean Fuels Inc., Mansfield of Canada, ULC, Suncor Energy Products Partnership and 4Refuel Canada LP at initial closing. Both specify May 15 to June 21, 2019. Only three advanced. Keep the four initial names with blank bid prices in each buyer’s records. Count the shared competition once when combining buyers.

The [City feed record](https://www.toronto.ca/business-economy/doing-business-with-the-city/searching-bidding-on-city-contracts/toronto-bids-portal/#awarded/315265ee-34e3-4fff-97de-cc4d1e41331d) labels `6907190145` an RFQ while both reports call it an nRFP. The published OData label stays intact. The seven January 1, 2020 Fleet Services award lines for Canada Clean Fuels total $81,517,565.25. Page 1 gives $81,517,566 net of HST and $82,952,275 net of recoveries. Multiplying each OData line by the ratio of those two published bases ($82,952,275 / $81,517,566) reproduces all seven first-term divisional totals to within $1.14 each, allowing for five rounded annual amounts per division in [tables 2–8](https://www.toronto.ca/legdocs/mmis/2019/gl/bgrd/backgroundfile-139305.pdf#page=12). The unique date pair, identical supplier, start date and seven components distinguish this call from other fuel purchases.

For [#382](https://github.com/CivicTechTO/toronto-bids/issues/382), the [TTC Board decision](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2019/November_12/Reports/Decisions/5_Supply_of_Diesel_Fuel_Decision.pdf?rev=3df1dbe124fb45f88f66de5e526b3ac4&hash=7632DAF295D8D8F522FF4780AB5E6EC1) and [approved minutes, item 5](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2019/December_12/Minutes/Minutes_November_12_2019.pdf?rev=2ba43be4d24d4d8ab3b837dcb09220c9) authorize a separate $632M tax-inclusive five-year ceiling on November 12, 2019. Actual spending may differ. The $280M extension option is excluded.

## Highland Creek tender 213-2019

The [original City construction tender list](https://web.archive.org/web/20190825011908id_/https://wx.toronto.ca/inter/pmmd/calls.nsf/construction?OpenView) identifies 213-2019 as Highland Creek’s new Beechgrove Influent Chamber, issued July 31, 2019. The [addenda index](https://web.archive.org/web/20190825014825id_/https://wx.toronto.ca/inter/pmmd/calls.nsf/Addenda?OpenView) dates the notice, summary and viewing copy July 31. This matches the [City feed’s `2132019000`](https://www.toronto.ca/business-economy/doing-business-with-the-city/searching-bidding-on-city-contracts/toronto-bids-portal/#awarded/6c3124fe-fd9e-4755-8755-ab32da030f2a), including the mandatory visit at 51 Beechgrove Drive. The early listing showed September 25 closing. The [panel report, p. 2](https://www.toronto.ca/legdocs/mmis/2020/ba/bgrd/backgroundfile-147737.pdf#page=2) says July 30 issue, seven addenda and October 17 closing. The feed and [panel decision](https://secure.toronto.ca/council/agenda-item.do?item=2020.BA84.6) agree on the final closing date and June 10, 2020 award of $14,494,400 to Clearway Construction Inc.

The import links six received bids through `2020.BA84.6`. The published HST-inclusive prices retain the correction marks on Clearway and Drainstar and the non-compliance mark on Varcon. The awarded amount includes contingency. It remains separate from the submitted price.

## Rehearse on a release copy

Run from `scrapers/` with Poppler’s `pdftotext` available. The December 18 release contains the required solicitation, roster, award and extraction records. Keep the original database intact.

```sh
export TB_DATA_DIR="$(mktemp -d)"
cp /path/to/bids.sqlite "$TB_DATA_DIR/bids.sqlite"
uv run python -m toronto_bids.sources.city_documents "$TB_DATA_DIR" --download
uv run python -m toronto_bids.sources.city_documents "$TB_DATA_DIR"
```

The [file checker](../../scrapers/toronto_bids/sources/city_documents.py) checks 54 files against their SHA-256 digests, including [archived City notices](city-archived-calls.md#reproduction). Only `--download` requests missing files. A changed response fails the check. A retry verifies earlier files before resuming. With all originals on hand, omit the download command. This step leaves SQLite untouched.

Run the six imports in order. Each checks the source files and database records for that collection before committing changes. The first three reach 2,084 linked bid rows. The last three add price and status details, remove three stray rows and recover one omitted proposal, leaving 2,082. On an unchanged copy, a second pass reports zero changes.

```sh
uv run tb import-reviewed joint-fuel
uv run tb import-reviewed highland-creek
uv run tb import-reviewed archived-calls
uv run tb import-reviewed city-bid-prices
uv run tb import-reviewed city-panel-review
uv run tb import-reviewed city-submissions
```

[Run the coverage audit](#rerun-the-coverage-audit) on that copy to check the count. [Audit the overlaps](#eight-overlapping-rows-from-two-committee-reports) separately to identify the eight pairs.

## Published prices for existing submissions

The December 18, 2026 [release](https://github.com/CivicTechTO/toronto-bids-data/releases/tag/latest) has the same 434-call cohort. Its SQLite SHA-256 is `11a81053b354153d19c84fffff9a82f7c7038917192314f164ac9c5d80b0db41`. With the reviewed aliases, it starts at 423 covered and 2,062 linked bid rows. On a copy, the three imports above reach 428 and 2,084. The six gaps represent $91,339,488.54.

The [price register](../../scrapers/toronto_bids/data/city_bid_prices.toml) covers 33 of the 53 reports with `city_bulk` participation in this cohort after the fuel import. It records the physical page, price scope and corresponding bidders. The 105 updated submissions across 34 calls include 104 published prices, 27 including HST and 77 excluding it. The reports establish 80 compliant and ten non-compliant submissions. Fifteen have no confirmed status. Applying these facts leaves coverage and row identity unchanged.

* The [2020 road tenders, pp. 4–6](https://www.toronto.ca/legdocs/mmis/2020/ie/bgrd/backgroundfile-146571.pdf#page=5) have separate price tables. Table 3 lists five compliant bids for 2155284733 (20ECS-TI-13LR). Table 4 lists five for 2155392775 (20ECS-TI-14LR). D. Crupi & Sons submitted the lowest bid for both. Winning the first barred it from the second award. The second table gives Sanscon’s bid as $37,179,485 including HST.
* The [16-2020 comparison, p. 7](https://www.toronto.ca/legdocs/mmis/2020/ie/bgrd/backgroundfile-148333.pdf#page=7) prices all four bids under `2401515363`. Sanscon bid $24,583,124 including HST before contingency. The other OData entry remains unlinked.
* [Clean Water Works, p. 3](https://www.toronto.ca/legdocs/mmis/2020/ie/bgrd/backgroundfile-141319.pdf#page=3) was non-compliant with no price printed. The [truck quotation, p. 4](https://www.toronto.ca/legdocs/mmis/2024/gg/bgrd/backgroundfile-241679.pdf#page=4) prints `$0**` for Avery and marks its quote non-compliant. The eight-unit prices exclude options.
* The [electrical supplies comparison, p. 3](https://www.toronto.ca/legdocs/mmis/2020/gl/bgrd/backgroundfile-146372.pdf#page=3) gives totals after rebates. Province and Gerrie carry correction marks. Keep Gerrie’s printed $4,371,589.91. The four displayed district amounts sum to $4,371,589.90.
* The [sewer assessment report, pp. 4–5](https://www.toronto.ca/legdocs/mmis/2024/gg/bgrd/backgroundfile-245633.pdf#page=4) identifies M. E. Andrews and Associates as the only supplier to reach cost evaluation. Its first two-year bid was $31,068,041 before taxes. The price heading follows the scope stated in the text. The City estimated $32,524,608 and recommended an $80,522,567 ceiling with options. Capital Sewer Services met the submission requirements but missed the technical threshold. Its cost envelope stayed closed.
* The [roads table, p. 4](https://www.toronto.ca/legdocs/mmis/2024/gg/bgrd/backgroundfile-245815.pdf#page=4) gives one conforming bid each for D. Crupi & Sons and Viola Management, excluding HST and contingency. Both the table and the paragraph below repeat Four Seasons with two prices. Its existing row stays unpriced.
* The [organics table, p. 5](https://www.toronto.ca/legdocs/mmis/2025/gg/bgrd/backgroundfile-252956.pdf#page=5) shows Miller and Biogenie bidding on 40,000 tonnes of yard waste annually and GFL on 25,000 tonnes of digester solids annually. The price headings retain these scopes. Miller’s price reflects a haul distance adjustment. Walker priced both columns and remains unpriced in the single row. Every supplier on the [waste transport schedules, p. 6](https://www.toronto.ca/legdocs/mmis/2019/ie/bgrd/backgroundfile-134694.pdf#page=6) supplied two district prices. Keep them separate.

### Replay the price review

The [price import](../../scrapers/toronto_bids/sources/city_prices.py) checks the local bytes, linked report, OData identity and entire roster for every call before filling the original rows. A conflicting price, status, submission or replaced file stops the import. Rerunning `uv run tb import-reviewed city-bid-prices` after all 105 updates reports zero changes.

## Reviewed panel headings and footnotes

The legacy panel importer included two category headings and a footnote as bidders. The [panel register](../../scrapers/toronto_bids/data/city_panel.toml) verifies each complete table before removing those three rows. The two cases keep all ten genuine bid records, with the original prices, IDs, supplier links and observation times.

* In [2021.BA167.5, pp. 2–3](https://www.toronto.ca/legdocs/mmis/2021/ba/bgrd/backgroundfile-174002.pdf#page=2), the note below Durham applies to the star on NexGen Municipal Inc.’s $2,116,384.28 bid including HST. NexGen remains a bidder with a non-compliant submission.
* [2024.BA89.1, pp. 4–5](https://www.toronto.ca/legdocs/mmis/2024/ba/bgrd/backgroundfile-247843.pdf#page=4) lists four suppliers for both soft or resilient flooring (A) and hard flooring (B). The six numeric bids use the first year’s annual quantities. Both entries for Shaw Industries show `NA` and mark its incomplete submission non-compliant. The existing row represents both categories because the name and price text are identical. The table covers the combined City and Toronto Police Services requirements. Police contracts require a separate award process. The [financial schedule](https://www.toronto.ca/legdocs/mmis/2024/ba/bgrd/backgroundfile-247846.pdf) describes recommended commitments.
* The flooring report gives January 9, 2023 as the issue date for 4239852944. The [City feed](https://www.toronto.ca/business-economy/doing-business-with-the-city/searching-bidding-on-city-contracts/toronto-bids-portal/#awarded/a4942847-680b-4c65-9039-cb6cbe7fc8c2) gives January 9, 2024. Both identify February 13, 2024 as closing. The review preserves the published City feed dates.

Stage the three PDFs under `documents/council/` using the original filenames. With the release copy selected, run `uv run tb import-reviewed city-panel-review`. The [import](../../scrapers/toronto_bids/sources/city_panel.py) verifies the receipt digests, original Council and solicitation records, and either the complete original or complete corrected state for each call. A repeat run reports zero changes. The retired importer no longer runs. Replaying the committee and award summary caches preserves the panel rows.

On the December 18 release the correction alone changes 2,062 linked bid rows to 2,059. With all the imports above, **428 of 434** calls have linked bids, totalling **2,081 rows** after the correction. The same six gaps represent $91,339,488.54. No solicitation links or awards change.

## Furniture proposals on Doc4711617964

The [May 19, 2026 staff report, pp. 7–9](https://www.toronto.ca/legdocs/mmis/2026/gg/bgrd/backgroundfile-287132.pdf#page=7) names five suppliers. The [fairness monitor, pp. 4–6](https://www.toronto.ca/legdocs/mmis/2026/gg/bgrd/backgroundfile-287133.pdf#page=4) confirms receipt of all five through SAP Ariba and explains the evaluation.

* OWO Management Inc. submitted on both lots. Its proposal failed the mandatory technical review at stage 2A. The staff report says four passed stage 1, while the monitor records five. Both identify OWO as the single technical rejection. Count one unpriced, non-compliant submission.
* CTI bid on both lots and withdrew its task chair proposal after sample testing. The staff report lists CTI for office furniture only. POI reached pricing on both lots. Ergocentric and Nightingale bid on task chairs. Keep the four existing supplier rows and their original prices and statuses.
* The [CTI summary form, p. 2](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/_XMJJgZ8jo2u-lXO8hgQWQ) prints $79,695,950.67 in its bid table. The staff report’s $75,900,905 proposed ceiling is a different figure. The [chair summary, p. 2](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/I1gQ3a0FTrWCUkUPiUglUQ) names three suppliers without individual prices. Leave those bids unpriced.

Stage both reports under `documents/city_bulk/<sha256>.pdf` using the [receipt register](../../scrapers/toronto_bids/sources/city_submissions.py). Run `uv run tb import-reviewed city-submissions` after loading the four award summary uploads (two distinct PDF contents). Replaying those forms preserves the new submission and both supporting reports. With all imports above, **428 of 434** calls have **2,082 linked bid rows**. The six gaps and award values are unchanged.

## Eight overlapping rows from two committee reports

Two legacy bulk imports repeat committee bids from the very same report and extraction. Their archived receipts identify contract 0, explicitly withhold prices and statuses, and record the supplier lists in the same order. The [read-only audit](../../scrapers/toronto_bids/linking/city_overlap.py) pins both receipt hashes, the original bulk observation time, each PDF and the canonical extraction result. The historical receipt table was retired. The audit verifies the current report and cache against those pins and checks both complete rosters and supplier IDs.

* [Doc2305234907, pp. 8–9](https://www.toronto.ca/legdocs/mmis/2021/cc/bgrd/backgroundfile-166407.pdf#page=8) lists six proponents. All six passed the mandatory stage and reached negotiations. Some did not bid or meet the threshold on particular forestry services. No individual proposal prices are given. The City feed classifies the call as an RFQ while the report calls it a negotiated RFP.
* [Doc4553928310, p. 6](https://www.toronto.ca/legdocs/mmis/2024/gg/bgrd/backgroundfile-248375.pdf#page=6) lists GFL Environmental Inc. at $36,182,930.00 and Halton Recycling Ltd. at $37,247,071.64 for District 2. Both figures exclude HST and contingency. The GFL footnote concerns contingency in the award. The December 18 release has two empty committee statuses. A cache replay supplies `compliant` and `not_stated` respectively.

Place both PDFs under `documents/committee_award/<sha256>.pdf`. From `scrapers/`, run the following after the imports above.

```sh
uv run python -m toronto_bids.linking.city_overlap "$TB_DATA_DIR" > reviewed-overlap.csv
```

The CSV gives both bid IDs for each pair. Totals go to standard error. A missing or changed source or an inconsistent table stops the export. Retain all **2,082 linked rows** in storage so a future committee refresh cannot remove the last record of those suppliers. Counting each of these eight documented pairs once gives **2,074 rows** across the same **428 calls**. The untouched release has 2,062 linked rows and 2,054 after these overlaps. Neither adjusted count measures distinct bidders or resolves any other multi-lot entries.

## Rerun the coverage audit

Use the same command on the untouched release or the rehearsal database. The original issue’s `bid_coverage` module was retired in [PR #386](https://github.com/CivicTechTO/toronto-bids/pull/386).

```sh
uv run python - "$TB_DATA_DIR/bids.sqlite" <<'PY'
import pathlib, sqlite3, sys
from toronto_bids.linking.council import council_document_links

uri = pathlib.Path(sys.argv[1]).resolve().as_uri() + "?mode=ro"
with sqlite3.connect(uri, uri=True) as conn:
    cohort = dict(conn.execute("""
        SELECT a.document_number, MAX(a.award_amount_numeric)
        FROM award a JOIN solicitation s USING (document_number)
        WHERE a.source='odata' AND a.award_date >= '2020-01-01'
          AND a.award_amount_numeric >= 3000000
        GROUP BY a.document_number
    """))
    links = council_document_links(conn)
    docs = {r[0] for r in conn.execute("SELECT document_number FROM solicitation")}
    covered = [doc if doc in docs else links.get(ref)
               for ref, doc in conn.execute("SELECT reference, document_number FROM bid")]
    missing = sorted(cohort.keys() - set(covered))
    print(len(cohort), len(cohort) - len(missing), len(missing),
          f"{sum(cohort[d] for d in missing):.2f}")
    print(sum(d in cohort for d in covered), "linked bid rows")
    print(*missing)
PY
```

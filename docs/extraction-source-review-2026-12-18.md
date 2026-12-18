# Source review of the November extraction trials

On December 18 we traced all **72 missing exact matches in 26 responses** from the [November 22 bid row replay](extraction-price-evidence-replay-2026-12-17.md). This [#302](https://github.com/CivicTechTO/toronto-bids/issues/302) review pairs each unexpected observation with one missing expected relationship in the same response. It preserves the seven scoring fields, repeated claims and frozen results. The candidate still has **376 of 448 exact matches**, **384 numeric matches** and **46 of 72 exact responses**. It remains unqualified.

## Where the differences arose

| Difference | Sync | Batch | Source and effect |
| --- | ---: | ---: | --- |
| Reference prefix | 25 | 0 | [TRCA, pp. 23–25](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=6095#page=23) prints “No. 10032967”. One response kept the prefix on 17 bids and eight awards. The frozen reference is `10032967`. |
| Legal name punctuation | 2 | 2 | [Zoo, pp. 1–2](https://www.toronto.ca/legdocs/mmis/2025/zb/bgrd/backgroundfile-260182.pdf#page=1) uses “Imperial Fence, Inc.” in the recommendation and “Imperial Fence Inc.” for the bid. Each response used the comma for the bid. |
| Currency spacing or symbol | 4 | 4 | [Award Summary, p. 2](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/-3hMGUGF-EZ2gZFQw2N5dQ#page=2) prints a space after the dollar sign. All eight numeric prices agree for Pomerleau and ASCO. |
| Tax wording inside the amount | 0 | 1 | [2009 appendix, p. 3](https://www.toronto.ca/legdocs/mmis/2009/bd/bgrd/backgroundfile-20026.pdf#page=3) places “net of G.S.T.” after $8,780,550.50. One response kept the suffix inside the amount. The numeric parser does not accept that string. |
| Technical threshold | 4 | 4 | [Engineering proposals, pp. 3–4](https://www.toronto.ca/legdocs/mmis/2025/gg/bgrd/backgroundfile-255013.pdf#page=3) marks two of five unsuccessful. All four responses omitted the passing status for Hatch and WSP. |
| Meeting specifications | 6 | 8 | The [2009](https://www.toronto.ca/legdocs/mmis/2009/bd/bgrd/backgroundfile-20026.pdf#page=2) and [2012](https://www.toronto.ca/legdocs/mmis/2012/bd/bgrd/backgroundfile-52208.pdf#page=2) composite reports state the eligibility condition for each recommendation. The responses left compliance unstated on 14 named bids. |
| Explicit tax basis | 3 | 6 | Six [waste bids, p. 6](https://www.toronto.ca/legdocs/mmis/2024/gg/bgrd/backgroundfile-248375.pdf#page=6), two Zoo recommendations and one [roofing award, p. 1](https://www.toronto.ca/legdocs/mmis/2013/bd/bgrd/backgroundfile-62292.pdf#page=1) returned an unknown basis despite explicit local wording. |
| Contingency | 1 | 1 | [IBI Group, p. 1](https://www.toronto.ca/legdocs/mmis/2013/bd/bgrd/backgroundfile-54702.pdf#page=1) gives a $598,190.50 base plus $25,000 contingency. Two responses missed the printed $623,190.50 total. |
| Missing quotation support | 0 | 1 | The first batch response supplied the [Kemira price, p. 2](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/N2ZEiEmfR4s4nNjBa65fHw#page=2) with only a column heading as evidence. The validator removed the price and basis. The raw response still contains both. |
| **Total** | **45** | **27** | **29 false joins, 43 attribute errors, no fabrications or duplicates.** |

The single TRCA prefix accounts for 25 of the 45 synchronous misses. This concentration in one response limits any inference about batch quality. Twenty-two compliance differences, nine tax-basis differences and two contingency errors still affect the facts a reader sees. Fixing typography alone would leave them unresolved.

TRCA’s two identical Black Creek Mechanical bids and two awards each have two possible source labels. The review keeps both occurrences for each role and lists the possible labels together. It cannot assign a service category to either identical claim. The two Ainsworth bids have different statuses, so the compliant and disqualified relationships remain distinct. The original trial used an excerpt. The source check below used all 134 pages of the original book.

## Original evidence across five cohorts

We checked 29 distinct text inputs across 80 selections in the pretrial, adjudicated baseline, comparison and two follow-up files. The same inputs and labels recur. These checks cover 559 label occurrences, including 72 Waterfront relationships. The negative documents have no positive relationship labels. They remain in the inventory and require matching input and source digests.

The [physical source check](research/verify-qualification-sources.py) verified the SHA-256 digests of **26 original PDFs with 441 pages** and the archived Waterfront publication. It found all 1,613 cited passages. These comprise 1,329 relationship citations, 208 reference aliases, 40 supplier aliases and 36 submission count citations. It reports every possible physical page for the 565 passages that occur on multiple pages. Text matching alone cannot resolve ambiguity about a supplier, lot or amount. The check verifies the passages and source files. It does not require a PDF to reproduce a whole text snapshot in the same layout.

Of these citations, 138 match the precise month and immutable award block in the Waterfront ledger. Three occurrences of the same supplementary citation match [the original committee book, p. 27](https://www.waterfrontoronto.ca/sites/default/files/2023-05/Meeting%20Book%20-%20Finance%2C%20Audit%20%26%20Risk%20Management%20Committee%20-%20May%2029%2C%202023_0.pdf#page=27). The March 2023 ledger provides the $313,750 price for the Chamber CC6567 work. The tracker identifies WJ Groundwater for TPBR182 and CM#2023-03. Its separate $332,261.25 approval does not replace the published price. The original response-specific admission check and [#282](https://github.com/CivicTechTO/toronto-bids/issues/282) review remain in force.

## Reproduce offline

Run these commands from the qualification branch root. The [discrepancy review](research/review-candidate-errors.py) uses the existing campaign verifier before tracing responses. The second command lists the expected original PDF URLs by SHA-256. The last command takes a local directory containing those files named `<sha256>.pdf` and requires Poppler’s `pdftotext`. All three print JSON to standard output. They require no API keys and make no provider calls.

```sh
uv run --locked --offline --project scrapers python docs/research/review-candidate-errors.py
uv run --locked --offline --project scrapers python docs/research/verify-qualification-sources.py
uv run --locked --offline --project scrapers python docs/research/verify-qualification-sources.py /path/to/pdfs
```

Response and label indices start at zero. Page numbers start at one. Join a discrepancy to the November 22 physical evidence by document, `field = relations` and each index in `possible_labels`. The retrospective explanation accepts only the reviewed pairs of field values on the specified inputs. It cannot certify a new prompt, relax the threshold, approve an award or resolve the [runtime count audit](extraction-count-audit-2026-12-18.md).

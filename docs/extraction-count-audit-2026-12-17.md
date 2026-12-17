# Cached submission count audit, December 17, 2026

The 11:27 UTC public SQLite release produced **2,168 warnings, 2,096 unresolved**. The previous audit left 2,164 unresolved. A warning means the cached response declares more submissions than it lists in `bids`. The count alone cannot establish missing bidders, prices, or model failures. This check uses no provider calls and changes no extracted facts.

| Measure | Count |
| --- | ---: |
| Cached responses for `v1-b63aa8c835ae` | 5,083 |
| Responses linked to a public background document hash | 4,855 |
| Matched document URLs including aliases | 4,916 |
| URLs with warnings | 636 |
| Distinct review keys after allowing for identical documents at multiple URLs | 2,151 |
| Resolved warnings, including four prior decisions | 72 |
| Distinct unresolved review keys | 2,079 |
| Malformed responses or unused review keys | 0 |

The audit excludes 228 cache entries without a matching `background_pdf` hash. A response with no declaration can also omit bids without triggering this check.

## Contract identity

In [TRCA document 5571](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5571), ten contracts share the reference `unknown`, two declared submissions and zero extracted bids. Their subjects range from toner to fencing. One historical review key could clear all ten. Across the release this affected 176 warnings at 24 URLs.

Only repeated flags in the same response now include the zero-based `contract_index` from the complete, ordered `contracts` array. Each key also binds the document hash, prompt version, response hash and exact discrepancy. An ambiguous old key stays unused until each contract is reviewed separately. The remaining 1,992 warnings keep their original keys. No key repeats within a URL. Seventeen warnings repeat across URLs for identical documents.

If a review records an index, URL, named bidder, evidence page numbers or other identifying fields, those must also match the source and cached result. An inconsistent review leaves its warning open and preserves the warnings on other contracts in the response.

## Direct checks

The [2012 composite report](https://www.toronto.ca/legdocs/mmis/2012/bd/bgrd/backgroundfile-52208.pdf) names Guillevin for 6302-12-0219 (six bids), Accrue for 3917-12-7226 (two) and Steelcore for 192-2012 (eleven). The [Zoo report](https://www.toronto.ca/legdocs/mmis/2025/zb/bgrd/backgroundfile-260182.pdf) names Imperial Fence for RFT-42 (four). Each cached response includes its named participant. These four [existing reviews](ground-truth/extraction-qualification/runtime-count-reviews.json) still resolve only the count gaps. The contract award amounts cannot substantiate individual bid prices.

The [TRCA 10040951 report](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=18300) distinguishes six prequalification submissions from three tenders. All three tenderers appear in the cache, but the declared count uses the earlier stage. This remains unresolved.

The largest gap, [Doc2525386941, table 2](https://www.toronto.ca/legdocs/mmis/2021/ba/bgrd/backgroundfile-164459.pdf#page=9), reports 138 bids from 25 proponents. Counting the supplier rows on pages 9–13 gives 138 entries in 17 categories and 26 distinct printed names after removing the two status markers. The cache lists 25 of those names and omits [ALTAPLANNING + DESIGN in C3](https://www.toronto.ca/legdocs/mmis/2021/ba/bgrd/backgroundfile-164459.pdf#page=11). The printed names alone cannot establish distinct legal entities. Keep the warning open for category-level review.

One flagged [City report, p. 3](https://www.toronto.ca/legdocs/mmis/2013/bd/bgrd/backgroundfile-59545.pdf#page=3) lacks text in the release. The [image review for 2013.BD129.6](research/city-image-pdf-review-2026-11-06.json) matches both the PDF and cached response hashes. It identifies Goodbye Graffiti and Sparkleen Mobile Wash among six submissions, with no individual prices. The text-based audit leaves that warning open.

## Reports containing multiple contracts

| Additional count decisions | Warnings resolved | Submissions declared | Named bidders in the corresponding cached calls |
| --- | ---: | ---: | ---: |
| City Bid Committee, April 2009 | 16 | 110 | 16 |
| TTC contracts over $5 million, two attachments | 19 | 75 | 0 |
| Toronto Community Housing, Q4 2022 | 16 | 69 | 16 |
| Toronto Public Library, 17 reports | 17 | 110 | 17 |

Each row counts bidder positions across the reviewed calls. A supplier may submit to more than one call.

**City.** The [April 29 Bid Committee report, pp. 3–23](https://www.toronto.ca/legdocs/mmis/2009/bd/bgrd/backgroundfile-20609.pdf#page=3) identifies only the recommended bidder or proponent for each of the 16 flagged calls. Appendix 9 names its only bidder and has no warning. Pages 12 and 19 include one unnamed informal bid each. The 16 cached prices repeat recommended amounts net of GST. These prices remain unverified. Page 16 mentions a mathematical correction and pages 20–21 include potential option years.

**TTC.** The [2025](https://www.toronto.ca/legdocs/mmis/2026/ttc/bgrd/backgroundfile-264668.pdf) and [2026](https://www.toronto.ca/legdocs/mmis/2026/ttc/bgrd/backgroundfile-289561.pdf) attachments identify contract recipients alongside aggregate counts. Nineteen rows describe no firm in a submitting role. Keep eleven single-bidder rows open, along with both occurrences of T62CZ25297. The [replacement note, p. 3](https://www.toronto.ca/legdocs/mmis/2026/ttc/bgrd/backgroundfile-289561.pdf#page=3) identifies Cheema and TBM as bidders on that same competition. The twenty initial terms in the 2026 attachment sum to $574,737,528, one dollar above its printed total.

**Housing.** The [Q4 2022 report, pp. 2 and 4–6](https://torontohousing.ca/sites/default/files/2023-10/item_6_-_q4_2022_procurement_award_committee_awards_and_revenue_contracts_w_attachment_a.pdf#page=4) ties each selection to the supplier's response. For the 16 reviewed calls the cached bidder matches the single selected vendor. The submitted count differs from the number of envelopes opened. Twelve names wrap over several lines. For those names the verifier checks the entire quoted row, its physical page, and the exact supplier column. Page and line numbers start at one, line ranges include both ends, and column offsets use zero-based Python slices. Keep four repeated or combined calls open. Another 51 warnings in [Q2 2021](https://torontohousing.ca/sites/default/files/2023-11/item-202i-20-20q2-202021-20pac-20awards-20and-20revenue-20contracts-20w-20attachment_a.pdf#page=3) and [Q2 2022](https://torontohousing.ca/sites/default/files/2023-11/item_9_-_q2_2022_pac_awards-revenue_contracts_w_attachment1_a.pdf#page=4) have empty bidder lists in the original responses. Correcting downstream records leaves those historical omissions open.

## Toronto Public Library

Of 71 warnings, **17 resolve as published subsets and 54 stay open**. Across the 82 pages of the 17 reports, the Library records 110 submissions and identifies one bidder per competition. All 17 named bidders appear in the corresponding cached bid lists. The difference of 93 submissions supplies no additional names or prices.

The [dated review file](research/runtime-count-reviews-2026-12-17.json) preserves the five earlier reviews and adds 68 count decisions. Each addition identifies the report URL, PDF hash, prompt, response, contract index, discrepancy and any named bidder. Each quote has a corresponding one-based PDF page in `evidence_pages`. The review also requires the SHA-256 of the entire UTF-8 transcript in `background_pdf.text`. If reprocessing reveals a new name elsewhere in the report, even unchanged quotes cannot close the gap. These decisions leave all prices and tax treatment unverified, including the `net_of_taxes` labels for Runnymede, Eglinton Square and Albion.

At [Locke, p. 4](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/18-locke-branch-award-of-contract.pdf#page=4), eight firms were invited, seven attended the walkthrough and three submitted bids. The report separately confirms all three complied and identifies Rossclair. At [Centennial, p. 5](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/13-centennial-branch-award-of-construction-tender.pdf#page=5), every one of the five shortlisted firms submitted a bid. Only Chandos is named. The [North York Central design report, p. 3](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/16-nycl-architect-award-of-contract.pdf#page=3) distinguishes 13 original proposals from five interview finalists and the later phase 2 engagement.

Of the 54 remaining warnings, 35 have empty cached bid lists and 19 have at least one bid. Examples illustrate why they stay open.

| Report | Evidence requiring further review |
| --- | --- |
| [Back-office renovations, p. 4](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2026/06/13-2026-back-office-renovations-award-of-contracts.pdf#page=4) | Staff reviewed submissions from Creative Concepts and MJK. Both appear only as awards in the cached contract. |
| [Deer Park, p. 3](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/18-deer-park-branch-general-contractor-award-of-contract.pdf#page=3) | Nine firms were invited. Seven compliant bids establish no total for all submissions. |
| [Perth/Dupont, pp. 5–6](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/15_relocation-of-perthdupont-to-299-campbell-award-of-contract.pdf#page=5) | Three bids on page 5 become three compliant bids plus a late disqualification on page 6. The supplier name also varies. |
| [Chiller replacements, pp. 2–3](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/15-nycl-award-of-tender-chiller-replacements-combined.pdf#page=2) | The report describes prequalification before tender. The cache labels the contract single stage. |
| [Firewall upgrade, pp. 1–3](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/16-check-point-firewall-upgrade-award-of-contract.pdf#page=1) | Two vendors responded and only one qualified. The cached bid price repeats a five-year cost estimate. |
| [Fire and life safety, p. 3](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2026/04/22-fire-and-life-safety-services-increase-to-contract.pdf#page=3) | The 12 compliant proposals belong to the joint City call. The Library's bidder count remains uncertain. |

## Reproduce

From the repository root, point `TB_DATA_DIR` at the directory containing the unmodified release. The CLI opens `bids.sqlite` read-only. Both checks exit with status 1 because unresolved warnings remain. The first reproduces the previous audit. The second changes only the 68 findings above. Neither command evaluates the frozen qualification trials.

```sh
export TB_DATA_DIR=/path/to/2026-12-17-release
sha256sum "$TB_DATA_DIR/bids.sqlite" docs/research/runtime-count-reviews-2026-12-17.json
uv run --locked --project scrapers tb extraction-counts \
  --reviews docs/ground-truth/extraction-qualification/runtime-count-reviews.json \
  --out /tmp/count-report.json
uv run --locked --project scrapers tb extraction-counts \
  --reviews docs/research/runtime-count-reviews-2026-12-17.json \
  --out /tmp/count-report-reviewed.json
sha256sum /tmp/count-report.json /tmp/count-report-reviewed.json
```

| File | SHA-256 |
| --- | --- |
| `bids.sqlite` | `a4b24366833aa6b2bd28cdbb7b567e1a44b30984a89a15338cccb91b69259d73` |
| `count-report.json` | `6510fb832f6ace2bd4d42f5f9ab746d16d1e46aca99bbc0ecbdca996e3c8d896` |
| `runtime-count-reviews-2026-12-17.json` | `041d8e3eea41478e0a6b3303155ddc7d3242f19fa43114fd4dd20e2863d82509` |
| `count-report-reviewed.json` | `2a5afcb1454de3d4fcce8443c7d799ef6ca730f74305366ac27ccfd8f01ad31f` |

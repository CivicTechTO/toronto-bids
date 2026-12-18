# Cached submission count audit, December 17, 2026

[December 18 supplement](extraction-count-audit-2026-12-18.md) adds seven decisions for newly cached Library reports. The figures below use only the December 17 release.

The 11:27 UTC public SQLite release produced **2,168 warnings, 1,094 unresolved**. The previous audit left 2,164 unresolved. A warning means the cached response declares more submissions than it lists in `bids`. The count alone cannot establish missing bidders, prices, or model failures. This check uses no provider calls and changes no extracted facts.

| Measure | Count |
| --- | ---: |
| Cached responses for `v1-b63aa8c835ae` | 5,083 |
| Responses linked to a public background document hash | 4,855 |
| Matched document URLs including aliases | 4,916 |
| URLs with warnings | 636 |
| Distinct review keys after allowing for identical documents at multiple URLs | 2,151 |
| Resolved warnings, including four prior decisions | 1,074 |
| Distinct unresolved review keys | 1,079 |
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

## Dated count decisions

| Source | Review keys | Submissions declared | Named bidders in the corresponding cached calls |
| --- | ---: | ---: | ---: |
| City Bid Committee, 2009–12 and 2015 | 829 | 4,788 | 945 |
| City Bid Award Panel | 8 | 111 | 19 |
| Exhibition Place | 6 | 24 | 9 |
| Toronto Parking Authority | 7 | 30 | 8 |
| Toronto Zoo | 10 | 59 | 12 |
| TTC contracts over $5 million, two attachments | 19 | 75 | 0 |
| TTC archived staff reports | 11 | 117 | 43 |
| Toronto Community Housing | 126 | 705 | 140 |
| Toronto Public Library | 20 | 125 | 20 |
| Toronto and Region Conservation Authority | 23 | 162 | 48 |
| Toronto Police Service Board | 9 | 26 | 9 |
| **Total** | **1,068** | **6,222** | **1,253** |

Each row counts bidder positions across the reviewed calls. A supplier may submit to more than one call. The [dated review file](research/runtime-count-reviews-2026-12-17.json) retains the five legacy decisions and adds 1,068 keys. These cover 1,070 URL warnings because TTC reports G85-358 and G85-357 also appear under decision URLs. A duplicate staff report cannot prove Board approval.

The 1,068 reviews include 975 cached items with a single named bidder, 69 with multiple names and 24 without published bidder names. Each binds the report URL, original content hash, prompt, response, contract index, discrepancy, transcript hash and any ordered list of bidders. In reports with multiple contracts the evidence also has to identify the specific call when a reference is available. All 109 fixed-width vendor checks require a whole quoted row. Text changes elsewhere in the document invalidate a dated review even if the quotes still match.

The remaining 1,094 warnings include 778 empty lists and 316 partial lists. Fifteen unresolved keys repeat at a second URL. The audit cannot assess submissions omitted from responses without declared counts.

### Cooperative purchases

Three Bid Award Panel reports explicitly link a firm to the upstream evaluation. [Ontario’s office products arrangement, pp. 1–3](https://www.toronto.ca/legdocs/mmis/2017/ba/bgrd/backgroundfile-105209.pdf) names Novexco Inc. among four submissions. [Hamilton’s C5-02-20, pp. 1–4](https://www.toronto.ca/legdocs/mmis/2022/ba/bgrd/backgroundfile-222894.pdf) identifies Ontario Medical Supply in a two-proponent competition. [Kinetic GPO 20-26, pp. 9–10](https://www.toronto.ca/legdocs/mmis/2022/ba/bgrd/backgroundfile-228987.pdf#page=9) identifies Grand & Toy Limited among three. The three decisions concern the counts on those reports. They do not establish additional City solicitations or validate the values of local orders. A named dealer alone cannot account for an upstream submission.

### A single total for several parts

Five warnings describe two whole-call declarations. The table above sums the declared count on each warning. Counting these declarations once each reduces the sum by eight to 6,214. Suppliers and documents may still repeat across different calls and years.

- [Doc2628085685, p. 6](https://www.toronto.ca/legdocs/mmis/2021/ba/bgrd/backgroundfile-163455.pdf#page=6) gives one total of three, then names Cardinal Health, Medline Canada and Medical Pharmacies Group in Parts A, B and C respectively. The response repeats three on each part.
- [RFQ 3905-12-0073, pp. 5–6](https://www.toronto.ca/legdocs/mmis/2012/bd/bgrd/backgroundfile-53865.pdf#page=5) gives one total of two and identifies Coco Paving for North and West and D. Crupi for East. The [earlier report, pp. 17–18](https://www.toronto.ca/legdocs/mmis/2012/bd/bgrd/backgroundfile-52405.pdf#page=17) included South. Keep the change in district scope and amounts outside this count decision.
- In [RFQ 3102-10-3182, pp. 26–27](https://www.toronto.ca/legdocs/mmis/2010/bd/bgrd/backgroundfile-33945.pdf#page=26), staff identify Spicers as lowest bidder. They refer to a proposed contract with Xerox without identifying a submitted bid for that part. Both warnings remain open.

The `shared_declaration` check requires the same cited count, supporting documents, stage, call reference and transcript across all parts in the response. Each part must name one distinct bidder, and together they must cover the whole count. A missing or mismatched review leaves the group open. The [2015 automatic transfer switch report, pp. 1 and 3](https://www.toronto.ca/legdocs/mmis/2015/bd/bgrd/backgroundfile-79751.pdf#page=3) is a separate single-call case. Its four named bidders out of eight all appear in the cache.

### Counts verified against more than one table

The [City gloves report, p. 4](https://www.toronto.ca/legdocs/mmis/2020/ba/bgrd/backgroundfile-157016.pdf#page=4) reports 91 responses for all products. The gloves subset lists 13, matching all 13 cached suppliers in order. The [Corporate Real Estate Management report, pp. 2–3](https://www.toronto.ca/legdocs/mmis/2024/ba/bgrd/backgroundfile-249229.pdf#page=2) counts two bids and refers to a confidential attachment for the names. That reference cannot identify a supplier.

Three TRCA reviews require a second document. The annual summaries confirm [three respondents for Rapid Plumbing’s campground project, p. 18](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=7129#page=18) in two accounts of 10033306 and [six for the Humber Bay boardwalk, p. 8](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=14222#page=8) in 10036957. A missing or changed supporting publication leaves the count unresolved. The check requires the archived URL, original PDF hash, transcript hash and quoted passages on the indicated pages. The supporting source requires no extraction.

The [Disco Road report, p. 2](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=14528#page=2) says six submissions. The [annual table, p. 11](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=7129#page=11) shows six vendors and three responses against the same contractor and $173,415. That discrepancy stays open.

**City.** The [April 29 Bid Committee report, pp. 3–23](https://www.toronto.ca/legdocs/mmis/2009/bd/bgrd/backgroundfile-20609.pdf#page=3) identifies only the recommended bidder or proponent for each of the 16 flagged calls. Appendix 9 names its only bidder and has no warning. Pages 12 and 19 include one unnamed informal bid each. The 16 cached prices repeat recommended amounts net of GST. These prices remain unverified. Page 16 mentions a mathematical correction and pages 20–21 include potential option years.

Across the other 130 City reports in the initial 676-call review, 557 cached bid prices appear among contract figures and remain unverified as submissions. Seventy-eight mentions of price corrections occur in 57 reports. Six reports addressed to the Bid Committee have 32 records labelled Bid Award Panel. None of those fields changes in this audit. For example, [117-2009 and 118-2009](https://www.toronto.ca/legdocs/mmis/2009/bd/bgrd/backgroundfile-22304.pdf#page=5) each name one recommended firm despite four and six submissions respectively. [144-2010, p. 16](https://www.toronto.ca/legdocs/mmis/2010/bd/bgrd/backgroundfile-33769.pdf#page=16) gives eight formal bids, four informal bids and a total of four. That count remains open.

A second review of 150 Bid Committee items across 73 reports accounts for 1,023 declared submissions and 263 named bidder positions. The [RFQ 6119-11-3075 schedules, pp. 9–10](https://www.toronto.ca/legdocs/mmis/2011/bd/bgrd/backgroundfile-37683.pdf#page=9) show why a recommendation alone can miss a bidder. The recommendation names Birchmount Auto Spring for schedules A and C. The report also describes Hardick Spring Service Ltd. as the lowest bidder meeting specification for schedule B. For [Tender 242-2011, p. 15](https://www.toronto.ca/legdocs/mmis/2011/bd/bgrd/backgroundfile-43083.pdf#page=15), a [later report, p. 2](https://www.toronto.ca/legdocs/mmis/2012/bd/bgrd/backgroundfile-45745.pdf#page=2) identifies the same two bidders in a request to reverse the original outcome. A count decision leaves recommendation amounts, options, rescissions and corrected prices unverified. The individual reviews flag those issues separately.

**Parking, Zoo and Exhibition Place.** The 23 additional reviews cover 113 declared submissions and 29 named positions. Distinguish [two East End landscaping bids](https://www.toronto.ca/legdocs/mmis/2019/pa/bgrd/backgroundfile-132530.pdf) from [four West End bids](https://www.toronto.ca/legdocs/mmis/2019/pa/bgrd/backgroundfile-132531.pdf). The [polar bear project, pp. 1–2](https://www.toronto.ca/legdocs/mmis/2024/zb/bgrd/backgroundfile-247615.pdf) names Pine Valley. Its [separate attachment](https://www.toronto.ca/legdocs/mmis/2024/zb/bgrd/backgroundfile-247616.pdf) supplies further evidence. The [Food Building](https://www.toronto.ca/legdocs/mmis/2024/ep/bgrd/backgroundfile-244923.pdf) and [Princes’ Gates](https://www.toronto.ca/legdocs/mmis/2027/ep/bgrd/backgroundfile-291419.pdf) each received four bids and name the three compliant bidders. Keep the distinct supplier spellings printed in their tables.

**TTC.** The [2025](https://www.toronto.ca/legdocs/mmis/2026/ttc/bgrd/backgroundfile-264668.pdf) and [2026](https://www.toronto.ca/legdocs/mmis/2026/ttc/bgrd/backgroundfile-289561.pdf) attachments identify contract recipients alongside aggregate counts. Nineteen rows describe no firm in a submitting role. Keep eleven single-bidder rows open, along with both occurrences of T62CZ25297. The [replacement note, p. 3](https://www.toronto.ca/legdocs/mmis/2026/ttc/bgrd/backgroundfile-289561.pdf#page=3) identifies Cheema and TBM as bidders on that same competition. The twenty initial terms in the 2026 attachment sum to $574,737,528, one dollar above its printed total.

**Housing.** The [Q4 2022 report, pp. 2 and 4–6](https://torontohousing.ca/sites/default/files/2023-10/item_6_-_q4_2022_procurement_award_committee_awards_and_revenue_contracts_w_attachment_a.pdf#page=4) ties each selection to the supplier's response. For the 16 reviewed calls the cached bidder matches the single selected vendor. The submitted count differs from the number of envelopes opened. Twelve names wrap over several lines. For those names the verifier checks the entire quoted row, its physical page, and the exact supplier column. Page and line numbers start at one, line ranges include both ends, and column offsets use zero-based Python slices. Keep four repeated or combined calls open. Another 51 warnings in [Q2 2021](https://torontohousing.ca/sites/default/files/2023-11/item-202i-20-20q2-202021-20pac-20awards-20and-20revenue-20contracts-20w-20attachment_a.pdf#page=3) and [Q2 2022](https://torontohousing.ca/sites/default/files/2023-11/item_9_-_q2_2022_pac_awards-revenue_contracts_w_attachment1_a.pdf#page=4) have empty bidder lists in the original responses. Correcting downstream records leaves those historical omissions open.

Each of 23084-PP, 23057 and 23218-PP appears twice with matching scope and counts on different meeting dates. Each printed occurrence has its own cache check. Count these as three calls for procurement analysis. See [Q3 2023, p. 4](https://torontohousing.ca/sites/default/files/2023-10/item_11_-_2023-121_-_q3_2023_procurement_award_committee_awards_and_revenue_contracts_r_w_attach.pdf#page=4) and [Q4 2023, pp. 4–5](https://torontohousing.ca/sites/default/files/2024-03/item_10_-_2024-34_-_q4_2023_procurement_award_committee_awards_and_revenue_contracts_w_atth.pdf#page=4).

The [Q3 2025 table, p. 7](https://torontohousing.ca/sites/default/files/2025-11/item_10_-_2025-104_-_q3_2025_procurement_award_committee_pac_awards_and.pdf#page=7) reports three submissions and two opened envelopes on RFP 25057. [The separate evaluation, pp. 4–5](https://torontohousing.ca/sites/default/files/2025-09/item_14a_-_2025-84_-_lawrence_heights_ned_mun._infrastructure_contract-_calican.pdf#page=4) identifies Calican. On the same quarterly page, review RFQ 25181-PP only for 1025 Scarlett Road. The [Q4 entry, p. 5](https://torontohousing.ca/sites/default/files/2026-01/item_10_-_2026-06_-_q4_2025_procurement_award_committee_awards_and_revenue_contracts_w_attach.pdf#page=5) names Paladin at another site. Keep its result separate from Capital Fire & Security at Scarlett Road.

[RFP 21032, pp. 1–3](https://torontohousing.ca/sites/default/files/2023-11/item_7b_-_contractor_award_demand_general_repairs_program_rfp_21032_final_a.pdf#page=1) reports 25 submissions and names 13 vendors for the roster. All 13 occur in the cached list. The named roster alone cannot identify the other 12.

**TRCA.** [Document 5714, pp. 53–57](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=5714#page=53) separates the number of vendors from the highest-ranked supplier. [Document 12379, p. 3](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=12379#page=3) records cancellation of the Humber Bay Park East pump tender because its only bid exceeded the budget. No bidder is identified.

**Police.** Nine reports appear as sections of eight minutes PDFs. Their section-relative page numbers must agree with the parent PDF hash, physical pages and text. For example, [RFQ 10000109-26](https://tpsb.ca/wp-content/uploads/2026/07/Public-Meeting-Minutes-May-14-2026.pdf#page=498) begins on physical page 498. Its two submissions yield one named bidder, ACCEO Solutions Inc.

## Toronto Public Library

Of 71 warnings, **20 resolve as published subsets and 51 stay open**. Across the 95 pages of the 20 reports, the Library records 125 submissions and identifies one bidder per competition. All 20 named bidders appear in the corresponding cached bid lists. The difference of 105 submissions supplies no additional names or prices.

These decisions leave all prices and tax treatment unverified, including the `net_of_taxes` labels for Runnymede, Eglinton Square and Albion.

At [Locke, p. 4](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/18-locke-branch-award-of-contract.pdf#page=4), eight firms were invited, seven attended the walkthrough and three submitted bids. The report separately confirms all three complied and identifies Rossclair. At [Centennial, p. 5](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/13-centennial-branch-award-of-construction-tender.pdf#page=5), every one of the five shortlisted firms submitted a bid. Only Chandos is named. The [North York Central design report, p. 3](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/16-nycl-architect-award-of-contract.pdf#page=3) distinguishes 13 original proposals from five interview finalists and the later phase 2 engagement.

[St. Clair/Silverthorn, pp. 4–5](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/13-st-clair-silverthorn-award-of-tender-branch-closure-alternative-service-plan-combined.pdf#page=4) distinguishes 21 prequalification responses from four tenders. [York Woods, p. 3](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/16-york-woods-architect-award-of-contract.pdf#page=3) distinguishes nine responses from two interviews. For the [firewall upgrade, pp. 1–3](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/16-check-point-firewall-upgrade-award-of-contract.pdf#page=1), two vendors responded and only Access 2 Networks qualified. The $1,502,500 five-year cost remains unverified as a bid price.

Of the 51 remaining warnings, 35 have empty cached bid lists and 16 have at least one bid. Examples illustrate why they stay open.

| Report | Evidence requiring further review |
| --- | --- |
| [Back-office renovations, p. 4](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2026/06/13-2026-back-office-renovations-award-of-contracts.pdf#page=4) | Staff reviewed submissions from Creative Concepts and MJK. Both appear only as awards in the cached contract. |
| [Deer Park, p. 3](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/18-deer-park-branch-general-contractor-award-of-contract.pdf#page=3) | Nine firms were invited. Seven compliant bids establish no total for all submissions. |
| [Perth/Dupont, pp. 5–6](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/15_relocation-of-perthdupont-to-299-campbell-award-of-contract.pdf#page=5) | Three bids on page 5 become three compliant bids plus a late disqualification on page 6. The supplier name also varies. |
| [Chiller replacements, pp. 2–3](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/15-nycl-award-of-tender-chiller-replacements-combined.pdf#page=2) | The report describes prequalification before tender. The cache labels the contract single stage. |
| [Fire and life safety, p. 3](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2026/04/22-fire-and-life-safety-services-increase-to-contract.pdf#page=3) | The 12 compliant proposals belong to the joint City call. The Library's bidder count remains uncertain. |

## Reproduce

From the repository root, point `TB_DATA_DIR` at the directory containing the unmodified release. The CLI opens `bids.sqlite` read-only. Both checks exit with status 1 because unresolved warnings remain. The first reproduces the previous audit. The second resolves 880 additional findings. Neither command evaluates the frozen qualification trials.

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
| `runtime-count-reviews-2026-12-17.json` | `946a6324c4419a98e8b1680d226f59722e5679764cd2ddd6cdfe77d8049dd9fc` |
| `count-report-reviewed.json` | `b3df7ff930c1f97cd0eabf0ac7f65a49f64b284544ac2ec1fe5d28520cecfde5` |

### Check the original PDF pages

Collect the 263 published PDFs in a directory under their SHA-256 filenames, each ending in `.pdf`. For minutes use the entire parent PDF at the URL before `#page=`. The review file gives `minutes_pdf_sha256` for these and `document_sha256` otherwise. Include the PDFs listed in `supporting_report`. With Poppler's `pdftotext` on the path, run the following from the repository root.

```sh
uv run --locked --project scrapers python docs/research/verify-count-pages.py /path/to/count-evidence
```

All 5,334 quotes matched their physical pages in 263 PDFs containing 6,624 pages, including blank sheets. The check uses layout text first and reading order for wrapped lines. Poppler reported damaged compressed streams on pages 17–18 of [TRCA 20666](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=20666) and an invalid annotation destination on page 37 of TRCA 5714. All 125 cited TRCA passages matched. This checks the cited passages only. It cannot establish completeness of text extraction on other pages or validate price, tax or award fields.

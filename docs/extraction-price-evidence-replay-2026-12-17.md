# Bid price evidence replay, December 17, 2026

**Checking the quoted bidder row restored 22 exact relationships across six document responses.** This offline [#302](https://github.com/CivicTechTO/toronto-bids/issues/302) replay used the [November 22 campaign](ground-truth/extraction-qualification/followups/2026-11-22/) unchanged. Its 18 inputs each have two synchronous and two batch responses. All 72 responses have distinct IDs and verified provenance. The original trials recorded USD 0.985214. This replay made no requests, incurred no additional charges and accessed no production cache.

| Measurement | Exact relationships | Numeric relationships | Exact document responses |
| --- | ---: | ---: | ---: |
| Original prompt output | 377/448 | 385/448 | 47/72 |
| Original contiguous quote check | 354/448 | 362/448 | 40/72 |
| Bid row check | **376/448** | **384/448** | **46/72** |

The [November report](extraction-sonnet-evidence-followup-2026-11-22.md) grouped all 23 rejections as discontiguous quotes. Reviewing the actual rows found two different cases.

* The [Exhibition Place table](ground-truth/extraction-qualification/followups/2026-11-22/sources/ep-bus-duct.txt) separates the submitted price from the recommended contract price. All 20 quoted bids over four passes contained the correct bidder and price. The quotes also included introductory text several lines above the row. Two [Award Summary](ground-truth/extraction-qualification/followups/2026-11-22/sources/award-summary.txt) quotes had the same problem.
* The first batch response for that Award Summary quoted only the column heading. The source supports the Kemira price, but the quote contains neither the bidder nor the amount. The projected result clears this price and records the reason. The original response retains it.

The new rule accepts 123 of 124 submitted price observations. It checks the complete amount against a quoted supplier row or an explicit submission sentence. It handles split currency symbols, footnotes and supplier names wrapped around a price. It checks the first price column only and requires a matching local reference for multi-contract documents. Unrecognized layouts can still lose valid prices. This replay measures a change to the validator on already inspected examples. It cannot establish a general accuracy rate or production qualification.

A separate regression test uses the [TRCA D02 tables](ground-truth/extraction-qualification/followups/2026-11-22/sources/trca-D02.txt). Four firms bid different prices for two contracts. When the response omits either contract, validation keeps all four prices from the stated contract and rejects the other four. Tests also cover truncated amounts, invented quotes, inconsistent request hashes and duplicate response IDs. These synthetic cases are excluded from the 72 measured responses.

The [December 18 source review](extraction-source-review-2026-12-18.md) traces all 72 missing exact relationships to individual responses and verifies the evidence for all five cohorts.

## Results by corpus

| Corpus | Exact document responses | Exact relationships | Numeric matches | Attribute errors | False joins |
| --- | ---: | ---: | ---: | ---: | ---: |
| Award Summary | 3/8 | 11/20 | 19 | 9 | 0 |
| BA report | 4/4 | 8/8 | 8 | 0 | 0 |
| BD report | 5/8 | 53/56 | 53 | 3 | 0 |
| Committee | 1/8 | 22/36 | 22 | 14 | 0 |
| Composite | 2/8 | 25/40 | 25 | 15 | 0 |
| Exhibition Place | 12/12 | 24/24 | 24 | 0 | 0 |
| TRCA | 11/12 | 191/216 | 191 | 0 | 25 |
| TTC | 4/4 | 16/16 | 16 | 0 | 0 |
| Waterfront | 4/4 | 24/24 | 24 | 0 | 0 |
| Zoo | 0/4 | 2/8 | 2 | 2 | 4 |
| **Total** | **46/72** | **376/448** | **384** | **43** | **29** |

There were 72 omitted exact relationships, zero fabrications and zero duplicates. The strict scorer counted 25 reference mismatches on one TRCA response using `No. 10032967` and four punctuation mismatches on the Zoo bidder as false joins. The source labels remain frozen. The totals include repeated observations of the same documents. Synchronous results matched 179/224 and batch results matched 197/224. All seven originally held-out sources retained their prompt-only scores, 95/116 exact and 103/116 numeric.

## Count review and limits

Twenty count warnings persisted across four passes. In each case the response includes the participant named in the selected text. The [2012 composite](ground-truth/extraction-qualification/followups/2026-11-22/sources/composite.txt) names one recommended bidder per call despite reporting six bids for 6302-12-0219, two for 3917-12-7226 and eleven for 192-2012. The [2009 appendix](ground-truth/extraction-qualification/followups/2026-11-22/sources/held-composite.txt) identifies Sanscon among six bids. The [Zoo report](ground-truth/extraction-qualification/followups/2026-11-22/sources/zoo-fence.txt) identifies Imperial Fence among four and points to a separate comparison attachment. These observations explain the limited rosters in those inputs. The replay leaves all response-bound warnings open for review.

A separate declaration error remains on the first synchronous [TRCA D01](ground-truth/extraction-qualification/followups/2026-11-22/sources/trca-D01.txt) pass. All three tender bids were extracted, but the declaration is null. The report distinguishes six prequalification submissions from three actual tenders. Other unresolved adjudications include the committee award term, the TRCA excerpt and service-category limits, and the distinction between Zoo recommendation and approval.

## Reproduce

From the repository root, run both checks offline. Both print JSON to standard output. The first reproduces the [original summary](ground-truth/extraction-qualification/followups/2026-11-22/summary.json) byte for byte. The second includes corpus totals, validation interventions, source review keys and unresolved adjudications.

```sh
campaign=docs/ground-truth/extraction-qualification/followups/2026-11-22
uv run --locked --project scrapers python -m toronto_bids.qualification_candidate "$campaign"
uv run --locked --project scrapers python -m toronto_bids.qualification_candidate "$campaign" --price-rule bid_row_v2
```

Both runs use the retained Sonnet 5.5 high-effort responses to `eval-ba22775bee20`. The separately prepared prompt `eval-dfa9426d4ae9` adds examples for local HST, compliance, complete threshold rosters and inclusive contingency totals. Its schema remains `29ef423d8d1d` with string-valued `amount_evidence`. **The new prompt has not been run against a model.** A fresh paired evaluation is needed to assess the wording.

## Post-trial count decisions, December 18

The [supplemental review](research/candidate-count-reviews-2026-12-18.json) resolves 20 warnings from the frozen campaign. They cover five calls in three source PDFs over two synchronous and two batch runs. The two synchronous responses for the 2009 appendix have different response IDs but identical extraction content. The 20 occurrences therefore share 19 distinct review keys. All 61 evidence passages match the physical pages of the three original PDFs.

| Call | Reported submissions | Named in this input | Evidence |
| --- | ---: | --- | --- |
| 48-2009 | 6 | Sanscon | [2009 appendix, p. 3](https://www.toronto.ca/legdocs/mmis/2009/bd/bgrd/backgroundfile-20026.pdf#page=3). One submission was informal. |
| 6302-12-0219 | 6 | Guillevin | [2012 appendix, pp. 4–5](https://www.toronto.ca/legdocs/mmis/2012/bd/bgrd/backgroundfile-52208.pdf#page=4). Four formal bids and two informal bids. |
| 3917-12-7226 | 2 | Accrue | [2012 appendix, pp. 6–7](https://www.toronto.ca/legdocs/mmis/2012/bd/bgrd/backgroundfile-52208.pdf#page=6). The count belongs to the preceding quotation. |
| 192-2012 | 11 | Steelcore | [2012 appendix, p. 9](https://www.toronto.ca/legdocs/mmis/2012/bd/bgrd/backgroundfile-52208.pdf#page=9). Ten formal bids and one informal bid. |
| RFT-42 | 4 | Imperial Fence | [Zoo report, pp. 1–3](https://www.toronto.ca/legdocs/mmis/2025/zb/bgrd/backgroundfile-260182.pdf). The report lists the comparison as a separate attachment. The trial input covers the report alone. |

Each decision explains why the supplied document identifies a subset. It applies only to the recorded input, response, prompt, call, position, counts and supplier. A change to the evidence leaves the discrepancy open or requires a new review. This review does not establish the missing identities, confirm the Zoo award or clear any warning in the [separate runtime audit](extraction-count-audit-2026-12-18.md).

One declaration error remains. The [TRCA opening record, p. 3](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=18300#page=3) distinguishes six prequalification responses from three issued tender packages and three prices. The first synchronous response lists the three tenderers but lacks the declared count. Both batch passes and the second synchronous response give three.

The supplemental report showed **20 resolved warnings, zero unresolved count warnings, one declaration error and zero unused keys**. All relationship metrics, validation interventions, adjudications and the qualification result agree with the unreviewed replay. The candidate remains unqualified.

Run from the qualification branch root. The optional review inputs are read separately from the frozen cohort and original trials. For the second command, save each linked PDF under its SHA-256 digest with a `.pdf` suffix.

```sh
campaign=docs/ground-truth/extraction-qualification/followups/2026-11-22
uv run --locked --offline --project scrapers python -m toronto_bids.qualification_candidate "$campaign" \
  --price-rule bid_row_v2 --reviews docs/research/candidate-count-reviews-2026-12-18.json
uv run --locked --offline --project scrapers python docs/research/verify-count-pages.py \
  /path/to/count-evidence --candidate
```

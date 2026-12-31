# OpenAI extraction trial on the December cohort

**Qualification remains incomplete.** The December 22, 2026 campaign covered 23 reviewed inputs across all 11 active corpora. The same inputs ran twice through the OpenAI Responses API at the default service tier and twice through the Batch API. It used `gpt-6-luna`, high reasoning effort, prompt `eval-dfa9426d4ae9` and strict schema SHA-256 `29ef423d8d1d4da3795d25a847646b856351017c938ea973f28748a9981791a2`. Flex was outside this experiment. [Issue #302](https://github.com/CivicTechTO/toronto-bids/issues/302) · [December cohort and thresholds](../2026-12-22/README.md)

## Coverage and usage

| Run | Answers retained | Exact relationships | Expected in retained answers | Input tokens | Output tokens | Reasoning tokens within output | Verified usage charge (USD) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Synchronous, two repeats | 46 | 172 | 216 | 176,992 | 69,160 | 51,994 | $0.052299 |
| Batch, first repeat | 23 | 75 | 108 | 88,496 | 35,550 | 27,288 | $0.013325 |
| Batch, second repeat | 0 of 23 | — | — | 88,496* | 32,985* | 23,756* | — |
| **Retained** | **69 of 92** | **247** | **324** | **265,488** | **104,710** | **79,282** | **$0.065624** |

The starred token counts are provider aggregates for Batch repeat 2, including 23 completed and zero failed requests. The last status check before the pause still showed the job in progress. OpenAI reports completion at 11:18 UTC on December 23. On December 31 the output file returned HTTP 404. The campaign requested two-day file retention. Replay carries the 23 answers as pending evidence with an attached terminal Batch record. It has zero scored relationships and zero verified per-request charges for that repeat. The US$2.403224 reservation for those calls remained in the local ledger. The original campaign cap was US$6. [Batch file retention](https://developers.openai.com/api/docs/guides/batch)

## Relationship results

All seven labeled fields must agree. The exact count uses supplier, reference, stage, bid or award role, amount, basis and status together. The evidence check reruns the frozen `bid_row_v2` rule against the same answers.

| Corpus | Exact, synchronous (two repeats) | Exact, Batch (one repeat) | Exact after evidence checks, both modes |
| --- | ---: | ---: | ---: |
| City award summaries | 8 / 10 | 3 / 5 | 9 |
| City Bid Award Panel and Bid Committee | 11 / 18 | 3 / 9 | 11 |
| Exhibition Place | 6 / 12 | 0 / 6 | 6 |
| Toronto Community Housing | 4 / 8 | 3 / 4 | 7 |
| Toronto Parking Authority | 17 / 22 | 10 / 11 | 19 |
| Toronto Public Library | 6 / 8 | 1 / 4 | 6 |
| Toronto Police Service Board | 5 / 6 | 2 / 3 | 7 |
| TRCA | 99 / 108 | 43 / 54 | 140 |
| TTC Council reports | 2 / 8 | 4 / 4 | 6 |
| Waterfront Toronto | 12 / 12 | 6 / 6 | 18 |
| Toronto Zoo | 2 / 4 | 0 / 2 | 2 |
| **Total** | **172 / 216** | **75 / 108** | **231 / 324** |

The 69 retained answers contained 328 observed relationships. The prompt-only check found 49 false joins and two relationships flagged as fabrications against the reviewed labels. Most false joins used the wrong contract reference. Both flagged supplier strings occur in the underlying sources. The flags concern the unsupported relationship and need source adjudication before any change to the labels.

The evidence check removed 16 exact matches from the frozen evaluation. Eight were Parking Authority price rows with a separate percentage column. The other eight were two award-summary prices, three Committee relationships, two TRCA relationships and one Library relationship. The results retain those errors for review. [Parking Authority table, page 2](https://www.toronto.ca/legdocs/mmis/2018/pa/bgrd/backgroundfile-116762.pdf#page=2)

Across the synchronous repeats, 17 inputs varied in their structured extractions, four in contract results and 11 in relationships. Five inputs had full extraction agreement across the available answers in both modes, 18 agreed on contract results and nine agreed on relationships. The missing repeat prevents measuring repeat variability within Batch. Nine evidence reviews explain ten of the 15 count warnings, including a repeated warning. Five warnings, two declaration errors and five unchecked count comparisons remain visible. [Count reviews](reviews.json)

## Reproduce offline

Rebuild the 23 inputs with the [December cohort instructions](../2026-12-22/README.md). The exact cohort hash is `2b7d1fd2cc26e93f64b98b64b952c276c8b0f8f3cfbeb772de8dd6af6b446723`. Run from the repository root with the rebuilt cohort in `$OUT`.

```sh
trial=docs/ground-truth/extraction-qualification/followups/2026-12-22-openai
uv run --locked --project scrapers python -m toronto_bids.qualification_receipts \
  "$OUT/cohort.json" "$trial/receipts.json" --reviews "$trial/reviews.json" > "$OUT/openai-summary.json"
sha256sum "$OUT/openai-summary.json"
```

The summary SHA-256 is `7b813c4114de213382b1e17af869aa5323ac0d882396592d0c868f0c5d940700`. The replay rebuilds requests, verifies per-answer identities and costs, and reports the unavailable Batch output separately. The published receipts contain extraction text, content digests and measured usage. Provider account fields, raw IDs and private reasoning blocks stay in the local originals. [Receipts](receipts.json)

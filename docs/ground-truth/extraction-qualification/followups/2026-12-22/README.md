# Extraction coverage on December 22, 2026

**The candidate remains unqualified.** [Issue #302](https://github.com/CivicTechTO/toronto-bids/issues/302) asks whether the extractor preserves supplier, contract, stage, role, amount, tax basis and status together. All seven fields must agree for an exact match. Each corpus requires exact precision and recall, supported request and response identities, both execution modes and two independent attempts per mode for these difficult inputs. Open adjudications and incomplete review also prevent a pass.

Cohort version 2 follows the [December production inventory](https://github.com/CivicTechTO/toronto-bids/blob/2cd267bf9cf8f26e9cf28c6732f3f20b7b0427e5/scrapers/toronto_bids/extraction.py) and adds Waterfront. Version 1 still reports the ten November groups. The [new review](review.json) names the twelve retained inputs and eleven additional Board inputs. Together they cover 23 distinct texts, 108 labeled relationships and 268 passages in 21 PDFs and the Waterfront ledger. Both Police excerpts come from one meeting. The sample was selected for specific problems and cannot estimate archive-wide accuracy.

## Reproduce the check

Use a new local output directory. From the repository root, the first command lists the 21 required original PDFs by SHA-256 and URL. Save the originals as `<sha256>.pdf` under `$PDFS`. The November ledger is already in the repository. The verifier requires Poppler's `pdftotext`. The second command downloads the [December 1 snapshot](https://github.com/CivicTechTO/toronto-bids-data/releases/tag/snapshot-2026-12-01) into an empty directory. The final command runs offline.

```sh
uv run --locked --project scrapers python docs/research/prepare-current-qualification.py
gh release download snapshot-2026-12-01 -R CivicTechTO/toronto-bids-data -p bids.sqlite -D "$RELEASE"
uv run --locked --project scrapers python docs/research/prepare-current-qualification.py \
  "$RELEASE/bids.sqlite" "$PDFS" "$OUT" > "$RELEASE/summary.json"
```

Compare the last output with [summary.json](summary.json). The [script](../../../../research/prepare-current-qualification.py) opens the standalone database read-only, checks source texts before reading cache entries and verifies each quotation against the original PDF or publication block. It limits Police matches to the individual minute pages. It never loads stored bid or award rows. Keep the generated texts, prompts and working files local. The exit status signals whether reconstruction succeeded. Read `qualified` for the decision.

| Artifact | SHA-256 |
| --- | --- |
| December 1 SQLite | `cc5081db9b256d493ddafbb31fc567cfc2f2bd1c04470fdce9b86f721f188dda` |
| December 22 SQLite | `4bdd90cb69efa39468f1490a69cd0b33e36fc656bef09e95b6199f2301096e53` |
| Rebuilt cohort | `2b7d1fd2cc26e93f64b98b64b952c276c8b0f8f3cfbeb772de8dd6af6b446723` |
| Full report | `bf63017eff55545d3b1f3769b9721911361c48e088cf3894474d127c358ecb0e` |

Both releases produced identical cohort, cache, report and summary bytes. The report keeps the 56 out-of-scope run/input pairs as `not_selected`. A missing cache record stays visible as `missing`. The totals below cover only the selected rows in each group.

## Retained experimental responses

The [November campaign](../2026-11-22/campaign.manifest) binds the Sonnet model, high effort, experimental prompt and schema. Each retained response includes its original mode, request, response identity and usage. This replay scores the original extractions before the later evidence checks. The [November review](../../../../extraction-sonnet-evidence-followup-2026-11-22.md) covers the full historical sample.

| Corpus | Inputs | Exact | Observed | Expected | False joins | Attribute errors |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Award summaries | 2 | 12 | 20 | 20 | 0 | 8 |
| Committee | 2 | 22 | 36 | 36 | 0 | 14 |
| Exhibition Place | 3 | 24 | 24 | 24 | 0 | 0 |
| TRCA | 3 | 191 | 216 | 216 | 25 | 0 |
| Waterfront | 1 | 24 | 24 | 24 | 0 | 0 |
| Zoo | 1 | 2 | 8 | 8 | 4 | 2 |
| **Total** | **12** | **275** | **328** | **328** | **29** | **24** |

Each repeat had 82 expected relationships. Synchronous runs recovered 49 and 77. Batch runs recovered 75 and 74. The partial TRCA D04 excerpt alone ranged from 9 to 34 exact matches. Across 48 retained responses, recorded usage was 142,380 input tokens, 55,580 output tokens and 661,947 microdollars. This replay made no provider calls.

TRCA D04 preserves two disqualifications, repeated suppliers and two contract numbers. Its omitted pages and the missing category field limit assessment. One synchronous result also omitted the submission count in D01. The Committee report leaves the term behind $284,250,333 unresolved. The Zoo report names one bidder out of four. All four raw Zoo observations retain a count flag in this replay. See [#282](https://github.com/CivicTechTO/toronto-bids/issues/282) for the decision and identity work.

## Historical production cache

The five other groups have one cached output per input under `v1-b63aa8c835ae`. The digest of each cache record is preserved in the report. The original model, effort, request, schema, response ID, mode, repeats and cost remain unverified. These observations cannot count toward mode coverage.

| Corpus | Inputs | Exact | Observed | Expected | Attribute errors | Missing rows |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| TTC Council reports | 2 | 3 | 4 | 4 | 1 | 0 |
| Parking Authority | 2 | 6 | 7 | 11 | 1 | 4 |
| Community Housing | 3 | 1 | 2 | 4 | 1 | 2 |
| Library | 2 | 1 | 3 | 4 | 2 | 1 |
| Police | 2 | 1 | 2 | 3 | 1 | 1 |
| **Total** | **11** | **12** | **18** | **26** | **6** | **8** |

Neither group produced a fabricated relationship or duplicate. The scorer includes a mismatched attribute or join among omitted exact relationships. The eight missing rows above exclude those substitutions. The pending PMO notice produced an extra contract with no relationships, which the separate contract check caught.

The cache copied the TTC initial award into a bid, omitted four Parking invitations and used the sprinkler base price for an award that included contingency. Both Housing reports, the Locke Library roof and the Police wagon purchase each name one bidder that the output omitted. The counts 10, 4, 6 and 4 remain flagged. The Library count describes compliant bids only. The reports do not support manufacturing missing names or treating a confidential list as complete. A non-response stays in the relationship check and contributes zero submissions.

### Corrections during review

The initial source labels for the five new groups gave 5 exact matches against 20 expected. Reviewing discrepancies against [the Parking table, p. 2](https://www.toronto.ca/legdocs/mmis/2018/pa/bgrd/backgroundfile-116762.pdf#page=2) identified a prequalification stage, five invitations and Forest City’s explicit non-response. Four firms submitted. The correction added six expected relationships and six matches. Reviewing the printed RFP and RFQ references added three evidence-bound aliases and one more match. The final 12 of 26 is a diagnostic after review. Independent adjudication and verified fresh trials remain outstanding.

# Housing submissions in the December 22 release

The [40 additional decisions](research/housing-count-reviews-2026-12-22.json) explain why a Housing report can give a submission total and name just one responding firm. Applying them to the [December 22 audit](extraction-count-audit-2026-12-22.md) leaves **988 distinct cases across 1,003 URL warnings**. The 763 empty bid lists still need review. Of the 225 partial lists, 40 belong to Housing. The decisions change no cache, supplier record, bid, award, price or compliance status.

## What the winning vendor column establishes

The Procurement Award Committee reports give the number of submissions and the number of envelopes opened in separate columns. In 38 cases one vendor appears beside a single winning bid for that scope. The cache names that vendor. The tables do not identify the other submissions for that row.

| Report | Reviewed rows | Scope check |
| --- | ---: | --- |
| [Q1 2021, pages 3–6](https://torontohousing.ca/sites/default/files/2023-11/item_2f_-_pac_awards_q1_2021_w_attachment_a.pdf#page=3) | 13 | RFQ 20284 has 14 submissions for Mornelle and 12 for Kingston. The report gives no individual compliance finding for the winners. |
| [Q3 2021, pages 3–5](https://torontohousing.ca/sites/default/files/2023-11/item_2f_-_q3_2021_pac_awards_and_revenue_contracts_w_attachment_a.pdf#page=3) | 10 | The vendor and price for 21147 wrap across lines. The evidence covers the entire row. |
| [Q1 2022, pages 3–5](https://torontohousing.ca/sites/default/files/2023-11/item_13_-_q1_2022_pac_awards_and_revenue_contracts_w_attachment_0_a.pdf#page=3) | 15 | Trinity Roofing appears three times for RFQ 22025-PP. Symington has six submissions. Yorkwoods and Weston Bellevue each have seven, with different prices. |

Do not add site counts to estimate the number of firms. A firm could submit for more than one location. The audit checks the submitted and opened columns together, then looks for any cached bid price on the quoted vendor row. A repeated count with no bid price stays open when the vendor column alone cannot distinguish the sites. The price helps distinguish sites. Its presence does not validate the amount or tax basis. The separate stages for RFP 20123-PP and the repeated Enform entry at Jane Street remain open.

## Two reports with companion evidence

* [Lawrence Avenue East, pages 1–3](https://torontohousing.ca/sites/default/files/2023-11/item-202e-20-20contractor-20award-20comprehensive-20final_a.pdf#page=1) names Trinity Services as the lowest submitter. The heading gives 20317 PP and the purpose gives 20137-PP. The [design amendment, pages 2–3](https://torontohousing.ca/sites/default/files/2023-11/item_8j_-_lga_change_order_award_-_vac_21360_lga_architectural_design_and_contract_admin_211026_a.pdf#page=3) connects RFQ 20317 to VAC 21159 at 4100 Lawrence and VAC 21158 at 4110 Lawrence. Six submissions cover the call. The site totals are unknown.
* [855 Roselawn, page 3](https://torontohousing.ca/sites/default/files/2023-11/item_6d_-_ca_over_cladding_window_and_mechanical_upgrades_at_855_roselawn_rfp_22114_final1_a.pdf#page=3) names Brook Restoration. The [2195 Jane report, page 3](https://torontohousing.ca/sites/default/files/2023-11/item_9c_-_ca_over_cladding_window_and_roof_replacement_at_2195_jane_st_rfp_22114-pp_vac_22562_final_1_a.pdf#page=3) names Trinity. Both give six submissions and four qualifying submissions across RFP 22114-PP. Count these once. Neither report establishes that either firm submitted at both sites. Only the Roselawn warning is addressed here.

## Reproduce the review

Start at the repository root. Use the same untouched release as the [original audit](extraction-count-audit-2026-12-22.md#reproduce-the-audit-offline). Set `TB_DATA_DIR` to the directory containing that copy of `bids.sqlite`. The first command returns 1 because warnings remain.

```sh
uv run --locked --offline --project scrapers tb extraction-counts \
  --reviews docs/research/runtime-count-reviews-2026-12-17.json \
  --reviews docs/research/runtime-count-reviews-2026-12-18.json \
  --reviews docs/research/runtime-count-reviews-2026-12-22.json \
  --reviews docs/research/housing-count-reviews-2026-12-22.json \
  --out housing.json

uv run --locked --offline --project scrapers python docs/research/verify-count-holds.py \
  "$TB_DATA_DIR/bids.sqlite" --through 2026-12-22 --housing \
  --csv housing-open.csv --sources housing-sources.json
```

The JSON report covers 4,945 cached documents and 2,176 warnings. SHA-256 is `243e3c30ab10498e375f8dc0f3b4d7cc1c0d511457d4db1b997b7a62b043de77`. The open CSV contains all buyers. Filter `organization` to Toronto Community Housing for the remaining 328 Housing cases.

Add `--pdf-dir` with the directory of original files named `<sha256>.pdf` to check physical pages. The additional six-page design amendment brings the check to 467 original PDFs and 13,182 pages. The Housing review checks 136 quotations in seven PDFs, including both companion reports. The source inventory also lists earlier decisions outside this physical check. Omitting `--housing` reproduces the 1,028-case baseline.

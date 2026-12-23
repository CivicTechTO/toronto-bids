# Reading Housing submission counts by site

The [26 additional reviews](research/housing-count-reviews-2026-12-23.json) explain why the number of named vendors in a selection table can be smaller than the number submitted. After the [earlier Housing review](extraction-count-housing-2026-12-22.md), this leaves **962 unresolved cases across 977 URL warnings** on the December 22 release. Of those cases, 302 concern Housing. The audit records 288 empty and 14 partial lists for Housing.

These schedules identify selected vendors. They do not establish the names of all respondents, a score for any particular envelope or the final award terms. The review matches prices only to identify rows. It preserves the cached responses and the archive’s decisions on bids and awards.

## Seven calls with two selection rows

Each row of [RFP 22213-PP](https://torontohousing.ca/sites/default/files/2023-10/item_6_-_q4_2022_procurement_award_committee_awards_and_revenue_contracts_w_attachment_a.pdf#page=4) reports nine submissions. The table gives three envelopes opened at 1615 Dundas Street East and two at 1525 Dundas Street West. Neither 18 distinct submissions nor five distinct firms can be inferred. Similarly, Moose Power and Firenza each appear twice on their respective calls.

| Call and physical page | Cache index | Submitted on each row | Opened, first / second | Named selections in order |
| --- | ---: | ---: | ---: | --- |
| [RFP 22213-PP](https://torontohousing.ca/sites/default/files/2023-10/item_6_-_q4_2022_procurement_award_committee_awards_and_revenue_contracts_w_attachment_a.pdf#page=4) | 0 | 9 | 3 / 2 | Ainsworth Inc. and Bomben Plumbing & Heating Ltd. |
| [RFP 22170-PP](https://torontohousing.ca/sites/default/files/2023-10/item_6_-_q4_2022_procurement_award_committee_awards_and_revenue_contracts_w_attachment_a.pdf#page=4) | 1 | 8 | 3 / 3 | APlus General Contractors Corp. and Martinway Contracting Ltd. |
| [RFQ 22227-PP](https://torontohousing.ca/sites/default/files/2023-10/item_6_-_q4_2022_procurement_award_committee_awards_and_revenue_contracts_w_attachment_a.pdf#page=5) | 9 | 4 | 4 / 4 | Gablie Construction and Fabrication Inc. and Richview Renovations and Restorations Ltd. |
| [RFQ 22292-PP](https://torontohousing.ca/sites/default/files/2023-10/item_6_-_q4_2022_procurement_award_committee_awards_and_revenue_contracts_w_attachment_a.pdf#page=6) | 21 | 4 | 4 / 4 | Moose Power Inc. at both sites |
| [21139 PP](https://torontohousing.ca/sites/default/files/2023-11/item_2f_-_q3_2021_pac_awards_and_revenue_contracts_w_attachment_a.pdf#page=4) | 9 | 6 | 5 / 5 | Eurotech Safety Inc. and Greater Toronto Fire Protection Ltd. |
| [21116-PP](https://torontohousing.ca/sites/default/files/2023-11/item_2f_-_q3_2021_pac_awards_and_revenue_contracts_w_attachment_a.pdf#page=5) | 14 | 4 | 4 / 4 | Firenza Plumbing & Heating Ltd. at both sites |
| [21175‐PP](https://torontohousing.ca/sites/default/files/2023-11/item_2f_-_q3_2021_pac_awards_and_revenue_contracts_w_attachment_a.pdf#page=5) | 15 | 8 | 8 / 8 | Green Leaf Contracting Inc. and Cypruss Contracting Inc. |

For these cases, `vendor_rows` gives one vendor column and one envelope count per cached bid. Each selection must match a complete quoted row for that reference. The check reads the submitted and opened values under the page headings, the adjacent price and the printed name, including wrapped names. The rows must be in order without overlap. A missing second row, a different amount or a mismatched count keeps the warning open. The separate check for lists of multiple named proponents still requires distinct names.

## Nineteen single selections

The index in both tables counts contracts from zero inside one extraction. Pages and lines count from one in `pdftotext -layout` output. RFQ 23221 covers separate groups of 129, 114 and 98 elevators. The two Elcan rows have different prices. The Enform row of RFQ 21250 covers 2999 Jane Street. The earlier review of Baird at 91 Augusta Avenue has a different position in the same schedule.

| Release file, page and lines | Cache index | Reference | Submitted | Opened | Named vendor |
| --- | ---: | --- | ---: | ---: | --- |
| [688779 p. 5 lines 63–65](https://torontohousing.ca/sites/default/files/2024-05/item_12_-_bifac-2024-54_q1_2024_pac_awards_and_revenue_contracts_w_atth.pdf#page=5) | 11 | RFQ 23221 | 6 | 5 | Elcan Industries Inc. o/a Elcan Elevator Ltd. |
| [688779 p. 6 lines 13–15](https://torontohousing.ca/sites/default/files/2024-05/item_12_-_bifac-2024-54_q1_2024_pac_awards_and_revenue_contracts_w_atth.pdf#page=6) | 12 | RFQ 23221 | 5 | 4 | TK Elevator (Canada) Limited |
| [688779 p. 6 lines 22–24](https://torontohousing.ca/sites/default/files/2024-05/item_12_-_bifac-2024-54_q1_2024_pac_awards_and_revenue_contracts_w_atth.pdf#page=6) | 15 | RFQ 23221 | 6 | 5 | Elcan Industries Inc. o/a Elcan Elevator Ltd. |
| [688784 p. 4 lines 17–19](https://torontohousing.ca/sites/default/files/2024-09/item_15_-_bifac-2024-84_q2_2024_procurement_award_committee_awards_and_revenue_contracts_w_attachments.pdf#page=4) | 0 | RFQ 23257-PP | 8 | 7 | Riviera Restoration Services Ltd. |
| [688784 p. 4 lines 23–27](https://torontohousing.ca/sites/default/files/2024-09/item_15_-_bifac-2024-84_q2_2024_procurement_award_committee_awards_and_revenue_contracts_w_attachments.pdf#page=4) | 2 | RFP 23240 | 8 | 1 | OnX Enterprise Solutions Ltd. |
| [688802 p. 4 lines 55–59](https://torontohousing.ca/sites/default/files/2025-05/item_9_-_q1_2025_procurement_award_committee_awards_and_revenue_contracts.pdf#page=4) | 5 | RFQ 24161-PP | 8 | 8 | Amlin Contracting Ltd. |
| [688802 p. 4 lines 60–64](https://torontohousing.ca/sites/default/files/2025-05/item_9_-_q1_2025_procurement_award_committee_awards_and_revenue_contracts.pdf#page=4) | 6 | RFQ 24086-PP | 3 | 3 | Martinway Contracting Ltd. |
| [688802 p. 5 lines 21–25](https://torontohousing.ca/sites/default/files/2025-05/item_9_-_q1_2025_procurement_award_committee_awards_and_revenue_contracts.pdf#page=5) | 11 | RFP 24113-PP | 8 | 4 | Limen Group Const (2019) Ltd. |
| [688784 p. 4 lines 43–45](https://torontohousing.ca/sites/default/files/2024-09/item_15_-_bifac-2024-84_q2_2024_procurement_award_committee_awards_and_revenue_contracts_w_attachments.pdf#page=4) | 6 | RFPQ 23248-PP | 13 | 11 | Riveira Restoration Services Ltd. |
| [688832 p. 4 lines 18–19](https://torontohousing.ca/sites/default/files/2026-11/item_7e_-_2026-113_-_q3_2026_procurement_award_committee_awards_and_revenue_contracts_w_attach.pdf#page=4) | 1 | RFPQ 25281 | 18 | 12 | Clane Restoration Inc. |
| [688832 p. 4 lines 49–50](https://torontohousing.ca/sites/default/files/2026-11/item_7e_-_2026-113_-_q3_2026_procurement_award_committee_awards_and_revenue_contracts_w_attach.pdf#page=4) | 10 | RFPQ 25315 | 6 | 6 | 1108575 Ontario Ltd. o/a Kon-Strutt Construction |
| [688832 p. 6 lines 34–35](https://torontohousing.ca/sites/default/files/2026-11/item_7e_-_2026-113_-_q3_2026_procurement_award_committee_awards_and_revenue_contracts_w_attach.pdf#page=6) | 34 | RFPQ 26085-PP | 5 | 3 | Bosch Building Technologies Inc. |
| [688832 p. 6 lines 36–37](https://torontohousing.ca/sites/default/files/2026-11/item_7e_-_2026-113_-_q3_2026_procurement_award_committee_awards_and_revenue_contracts_w_attach.pdf#page=6) | 35 | RFPQ 26085-PP | 5 | 3 | ABC Security Access Systems |
| [688832 p. 6 lines 38–39](https://torontohousing.ca/sites/default/files/2026-11/item_7e_-_2026-113_-_q3_2026_procurement_award_committee_awards_and_revenue_contracts_w_attach.pdf#page=6) | 36 | RFPQ 26085-PP | 5 | 3 | Bosch Building Technologies Inc. |
| [688836 p. 5 lines 35–36](https://torontohousing.ca/sites/default/files/2026-09/Item%209D%20-%202026-91%20-%20Q2%202026%20Procurement%20Award%20Committee%20Awards%20and%20Revenue%20Contracts%20w%20attach%20%28revised%29.pdf#page=5) | 22 | RFPQ 25281 | 18 | 16 | Amlin Contracting Ltd. |
| [688836 p. 6 lines 10–11](https://torontohousing.ca/sites/default/files/2026-09/Item%209D%20-%202026-91%20-%20Q2%202026%20Procurement%20Award%20Committee%20Awards%20and%20Revenue%20Contracts%20w%20attach%20%28revised%29.pdf#page=6) | 26 | RFPQ 25281 | 13 | 13 | Uniqueco Building Restoration Inc. |
| [688677 p. 3 lines 65–67](https://torontohousing.ca/sites/default/files/2023-11/item_13_-_q1_2022_pac_awards_and_revenue_contracts_w_attachment_0_a.pdf#page=3) | 13 | RFQ 21250 | 5 | 5 | Enform Architects Inc. |
| [688610 p. 3 lines 33–35](https://torontohousing.ca/sites/default/files/2023-11/item_2f_-_q3_2021_pac_awards_and_revenue_contracts_w_attachment_a.pdf#page=3) | 6 | 211-3-PP | 6 | 6 | Bird Mechanical Ltd. |
| [688610 p. 4 lines 27–29](https://torontohousing.ca/sites/default/files/2023-11/item_2f_-_q3_2021_pac_awards_and_revenue_contracts_w_attachment_a.pdf#page=4) | 11 | 21163-PP | 5 | 5 | Cypruss Contracting Inc. |

The [earlier quarterly return](https://torontohousing.ca/sites/default/files/2023-11/item_2d_-_q4_2021_pac_awards_and_revenue_contracts_w_attachment1_a.pdf#page=4) differs in date and term for Enform. The [Kingston entry on page 3](https://torontohousing.ca/sites/default/files/2023-11/item_2d_-_q4_2021_pac_awards_and_revenue_contracts_w_attachment1_a.pdf#page=3) names Martinway where the earlier row names Cypruss. Both versions retain five submitted and five opened. The two companion responses have no cached bidders and remain open. Keep the incomplete boiler reference 211-3-PP as printed.

## Reproduce offline

Use the [December 22 public database](extraction-count-audit-2026-12-22.md#reproduce-the-audit-offline) and an empty output directory. Run from the repository root. Set `TB_DATA_DIR` to the database directory and `OUT` to the output directory.

```sh
uv run --locked --offline --project scrapers tb extraction-counts \
  --reviews docs/research/runtime-count-reviews-2026-12-17.json \
  --reviews docs/research/runtime-count-reviews-2026-12-18.json \
  --reviews docs/research/runtime-count-reviews-2026-12-22.json \
  --reviews docs/research/housing-count-reviews-2026-12-22.json \
  --reviews docs/research/housing-count-reviews-2026-12-23.json \
  --out "$OUT/housing-sites.json"

uv run --locked --offline --project scrapers python docs/research/verify-count-holds.py \
  "$TB_DATA_DIR/bids.sqlite" --through 2026-12-22 --housing-sites \
  --csv "$OUT/open.csv" --sources "$OUT/sources.json"
```

The first command returns 1 for the remaining warnings. The second verifies the release and report digests and writes one row per open key. Supply `--pdf-dir` with the original files named `<sha256>.pdf` to verify the physical pages too. In the offline replay, 123 additional passages matched nine PDFs with 49 pages. All nine belong to the earlier inventory of 467 PDFs and 13,182 pages.

The original `--housing` check still reports 988 cases. With the 14 separate decisions in [#436](https://github.com/CivicTechTO/toronto-bids/pull/436), adding `--reviews docs/research/runtime-count-reviews-2026-12-23.json` to the first command leaves 948 cases across 963 warnings. Those 14 decisions are outside the fixed Housing comparison.

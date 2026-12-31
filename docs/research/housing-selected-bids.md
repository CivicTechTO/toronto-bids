# Selected prices in Toronto Community Housing committee reports

The [Procurement Award Committee review](issue-377-housing.md#selected-bids-in-the-procurement-award-committee-tables) recovers **121 prices across 103 references**. The column headed “Total Value of Selected Bids (excl. taxes)” identifies the selected amount. These tables do not establish an earlier offer, ranking or individual compliance. The source gives counts of bids submitted and envelopes opened, but rarely the names of all respondents.

On the December 22 release, rebuilding the same 268 reports at [34fe6fe](https://github.com/CivicTechTO/toronto-bids/commit/34fe6fef0fc0a4650da5db1d976b517db1a45245) produced 584 bid observations, including 269 prices. With this review there are 607, including 390 prices. Of the 121 additional prices, 98 fill existing observations and 23 need another row. The same 593 calls and 1,013 awards or changes remain. The selected amounts already appear in the award ledger. Adding them to awards would double count CAD $143,200,531.94.

## Check a price

Use the PDF links and the one-based pages below. The [review register](../../scrapers/toronto_bids/data/tchc_review.toml) records each digest. The `sites` entries recover rows previously collapsed to the last price for a supplier. Positions under `priced` identify individual figures previously held as awards. The value at each position is the number of envelopes opened. For an entry with several printed figures, read the counts and scopes in order. The table counts the preferred source for repeated selections.

| Schedule | PDF pages | Selected prices | Newly priced | With a site or group |
| --- | ---: | ---: | ---: | ---: |
| [2022 Q2](https://torontohousing.ca/sites/default/files/2023-11/item_9_-_q2_2022_pac_awards-revenue_contracts_w_attachment1_a.pdf#page=4) | 4–6 | 27 | 27 | 11 |
| [2022 Q4](https://torontohousing.ca/sites/default/files/2023-10/item_6_-_q4_2022_procurement_award_committee_awards_and_revenue_contracts_w_attachment_a.pdf#page=6) | 6 | 2 | 1 | 2 |
| [2023 Q1](https://torontohousing.ca/sites/default/files/2023-06/item_11_-_2023-62_-_q1_2023_procurement_award_committee_awards_and_revenue_contracts_r_w_attach.pdf#page=4) | 4–5 | 10 | 10 | 2 |
| [2023 Q2](https://torontohousing.ca/sites/default/files/2023-09/item_10_-_2023-104_-_q2_2023_procurement_award_committee_awards_and_revenue_contracts_r_w_attach.pdf#page=4) | 4–6 | 20 | 20 | 3 |
| [2023 Q3](https://torontohousing.ca/sites/default/files/2023-10/item_11_-_2023-121_-_q3_2023_procurement_award_committee_awards_and_revenue_contracts_r_w_attach.pdf#page=4) | 4–5 | 5 | 2 | 5 |
| [2024 Q1](https://torontohousing.ca/sites/default/files/2024-05/item_12_-_bifac-2024-54_q1_2024_pac_awards_and_revenue_contracts_w_atth.pdf#page=5) | 5–6 | 5 | 2 | 5 |
| [2024 Q3](https://torontohousing.ca/sites/default/files/2024-10/item_14_-_2024-98_-_q3_2024_procurement_award_committee_awards_and_revenue_contracts_r_w_attach.pdf#page=4) | 4–6 | 9 | 9 | 4 |
| [2024 Q4](https://torontohousing.ca/sites/default/files/2025-03/Public%20Item%2012%20-%20BIFAC2025-20%20-%20Q4%202024%20PAC%20Awards%20and%20Revenue%20Contracts%20w%20attachment.pdf#page=4) | 4–5 | 9 | 9 | 1 |
| [2025 Q2](https://torontohousing.ca/sites/default/files/2025-09/item_12_-_2025-72_-_q2_2025_pac_awards_and_revenue_contracts.pdf#page=4) | 4–6 | 9 | 9 | 0 |
| [2025 Q3](https://torontohousing.ca/sites/default/files/2025-11/item_10_-_2025-104_-_q3_2025_procurement_award_committee_pac_awards_and.pdf#page=5) | 5–7 | 7 | 4 | 7 |
| [2025 Q4](https://torontohousing.ca/sites/default/files/2026-01/item_10_-_2026-06_-_q4_2025_procurement_award_committee_awards_and_revenue_contracts_w_attach.pdf#page=5) | 5–7 | 17 | 17 | 2 |
| [2026 Q1](https://torontohousing.ca/sites/default/files/2026-05/item_9c_-_2026-44_-_q1_2026_procurement_award_committee_awards_and_revenue_contracts_w_attach.pdf#page=4) | 4–5 | 9 | 9 | 0 |
| [2026 Q2](https://torontohousing.ca/sites/default/files/2026-09/Item%209D%20-%202026-91%20-%20Q2%202026%20Procurement%20Award%20Committee%20Awards%20and%20Revenue%20Contracts%20w%20attach%20%28revised%29.pdf#page=4) | 4–5 | 4 | 1 | 4 |
| [2026 Q3](https://torontohousing.ca/sites/default/files/2026-11/item_7e_-_2026-113_-_q3_2026_procurement_award_committee_awards_and_revenue_contracts_w_attach.pdf#page=6) | 6 | 3 | 1 | 3 |
| **Total** | | **136** | **121** | **49** |

- RFQ 22292-PP has one supplier and two solar carport prices in one cached contract. Page 6 of the 2022 Q4 report shows $1,040,820 for 75 Tandridge Crescent and $1,148,320 for 90 Parma Court. The cover dates of February 3, 2022 and October 10, 2022 precede the periods covered by the 2022 Q4 and 2023 Q3 schedules. Keep the printed committee dates.
- [RFQ 23221](https://torontohousing.bonfirehub.ca/opportunities/71724) covers 341 elevators. The March 5 and March 15, 2024 selections cover 129, 114 and 98 elevators. Some solicitation titles still describe only the first site. Use `lot` for each scope. RFP 25022-PP retains 17 Brimley Road as printed in the committee schedule. The [listing](https://torontohousing.bonfirehub.ca/opportunities/90740) uses Avenue.
- [RFP 24017-PP](https://torontohousing.bonfirehub.ca/opportunities/76744) combines four July sites with the October selection at 3181 Eglinton Avenue East. Trinity appears in both quarters. In contrast, four individually priced September decisions including RFP 23262-PP repeat in the Q4 report. Use that report when available and retain the Q3 evidence as a fallback.
- RFP 24122 spells the supplier “PPL Aquatic, Fitness and Spa for Group Inc.” Keep its one amount together. RFP 22018 names two firms with different prices and opening counts. Neither table assigns an amount to an inferred East or West split.
- RFPQ 26085-PP reports three selected prices. Preserve its printed reference and scopes without inferring another procurement stage or an identity with a differently numbered posting. A committee selection alone does not establish approval authority under any particular spending limit.

## Replay and interpretation

From `scrapers/`, set `TB_DATA_DIR` to the directory containing a copy of the database and its files. Run `uv run --locked tb extract --corpus tchc --limit 0 --backfill` twice. The zero limit replays the cache without contacting an extraction provider. Keep all writers on a version that understands these reviewed scopes. Rebuilding with earlier code can collapse separate rows and change IDs.

```sql
SELECT native_ref, bidder_name_raw, lot, bid_price, price_header, report_url
FROM agency_bid
WHERE source = 'tchc_board'
  AND result_stage = 'Selected bid (Procurement Awards Committee)'
ORDER BY native_ref, bidder_name_raw, lot;
```

The query returns 163 observations for 114 calls on the reviewed copy. The 27 unpriced observations include 26 names under shared amounts or limits and one Ainsworth selection repeated with conflicting dates. The three RFPQ 21215 prequalification submissions use a different stage. Keep the literal price header and leave `hst_basis` empty because the schedules say taxes generally.

On upgrade a surviving price keeps its identifier at the matching site. An earlier unpriced supplier row has no site. Its ID follows the first verified selection by that supplier in its original report. Additional observations receive new IDs. A pending replacement preserves the previous evidence. Running the review twice preserved every ID and first observation time and produced the same export after excluding refresh timestamps.

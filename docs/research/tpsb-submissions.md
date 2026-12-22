# Toronto Police bids named in evaluation reports

The first fourteen Board reports identify **16 named submissions** among 69 responses. Each report already had an award record. Its evaluation section ties the named supplier to a submission through scoring, compliance or pricing. The other 53 responses remain unnamed. None of these reports quotes a submitted bid price for a named firm, so all 16 bid prices remain empty.

The [source list](../../scrapers/toronto_bids/data/tpsb_submissions.toml) identifies 14 meeting packages, 15 extracted reports, procurement numbers, supplier names and votes, including [the two-part cargo pants tender](#two-parts-of-the-cargo-pants-tender). The [review](../../scrapers/toronto_bids/sources/tpsb_submissions.py) checks both document hashes and the original extraction before adding a named response. Bids link to their evaluation report. A Board award links to the vote and retains the staff report as supporting evidence. An award below the Board threshold can cite only the report announcing it.

| Procurement | Named / received | Evidence | Board decision |
| --- | ---: | --- | --- |
| RFQ 1159509 | 1 / 4 | [Weldexperts submitted the lowest bid meeting specifications, p. 158](https://tpsb.ca/wp-content/uploads/download-manager-files/aeminutes_feb24_public.pdf#page=158) | [P36, February 24, 2016](https://tpsb.ca/wp-content/uploads/download-manager-files/aeminutes_feb24_public.pdf#page=159) |
| 1293307-19 | 1 / 5 | [Paladin Technologies scored highest, pp. 50–51](https://tpsb.ca/wp-content/uploads/download-manager-files/36public_minutes_feb25.pdf#page=50) | [P26, February 25, 2020](https://tpsb.ca/wp-content/uploads/download-manager-files/36public_minutes_feb25.pdf#page=8) |
| 1391553-20 | 1 / 3 | [Kerr Industries Limited submitted the lowest bid meeting requirements, p. 103](https://tpsb.ca/wp-content/uploads/download-manager-files/5cpublic_minutes_oct22.pdf#page=103) | [P165, October 22, 2020](https://tpsb.ca/wp-content/uploads/download-manager-files/5cpublic_minutes_oct22.pdf#page=8) |
| 1387630-20 | 1 / 5 | [Mega Technical Holdings Ltd. met requirements and submitted the lowest price, p. 105](https://tpsb.ca/wp-content/uploads/download-manager-files/5cpublic_minutes_oct22.pdf#page=105) | [P166, October 22, 2020](https://tpsb.ca/wp-content/uploads/download-manager-files/5cpublic_minutes_oct22.pdf#page=9) |
| RFS 1468901-21 | 1 / 2 | [Slalom Consulting scored highest among two proposals from provincial vendors of record, pp. 253–254](https://tpsb.ca/wp-content/uploads/download-manager-files/23public_minutes_may2.pdf#page=253) | [P2022-0502-11.0, May 2, 2022](https://tpsb.ca/wp-content/uploads/download-manager-files/23public_minutes_may2.pdf#page=13) |
| RFP 2022-01 | 1 / 6 | [Paladin Technologies Inc. scored highest for audio visual services, pp. 236–238](https://tpsb.ca/wp-content/uploads/download-manager-files/20public_meeting_minutes_july27.pdf#page=236) | [P2022-0727-9.0, July 27, 2022](https://tpsb.ca/wp-content/uploads/download-manager-files/20public_meeting_minutes_july27.pdf#page=13) |
| RFP 1360105-21 | 1 / 3 | [Forrest Green Solutions Ltd. scored highest after all three proponents met mandatory requirements, p. 106](https://tpsb.ca/wp-content/uploads/2026/04/PUBLIC_MINUTES_MARCH-02.pdf#page=106) | [P2023-0302-10.0, March 2, 2023](https://tpsb.ca/wp-content/uploads/2026/04/PUBLIC_MINUTES_MARCH-02.pdf#page=9) |
| 1515373-22 | 1 / 5 | [POI Business Interiors L.P. submitted pricing, pp. 203–205](https://tpsb.ca/wp-content/uploads/2026/04/PUBLIC_MINUTES_APRIL28.pdf#page=203) | [P2023-0428-6.0, April 28, 2023](https://tpsb.ca/wp-content/uploads/2026/04/PUBLIC_MINUTES_APRIL28.pdf#page=11) |
| 1565172-22 | 1 / 4 | [SEB Administrative Services Inc. scored highest in both service areas, pp. 42–43](https://tpsb.ca/wp-content/uploads/2026/04/PUBLIC_MINUTES_JUNE22.pdf#page=42) | [P2023-0622-6.0, June 22, 2023](https://tpsb.ca/wp-content/uploads/2026/04/PUBLIC_MINUTES_JUNE22.pdf#page=7) |
| 1591155-23 | 1 / 3 | [Paladin Technologies Inc. scored highest after all three reached pricing, p. 125](https://tpsb.ca/wp-content/uploads/download-manager-files/f4public_minutes_may31.pdf#page=125) | [P2024-0531-6.0, May 31, 2024](https://tpsb.ca/wp-content/uploads/download-manager-files/f4public_minutes_may31.pdf#page=7) |
| 1697431-24 | 1 / 5 | [Vipond Inc. submitted the lowest compliant bid, p. 123](https://tpsb.ca/wp-content/uploads/download-manager-files/b5public_minutes_march_4_2025.pdf#page=123) | [P2025-0304-9.0, March 4, 2025](https://tpsb.ca/wp-content/uploads/download-manager-files/b5public_minutes_march_4_2025.pdf#page=9) |
| 1701164-24 | 1 / 5 | [NEC Corporation of America scored highest after demonstrations and pricing, p. 165](https://tpsb.ca/wp-content/uploads/download-manager-files/34public_minutes_-_july_17_2025.pdf#page=165) | [P2025-0717-7.0, July 17, 2025](https://tpsb.ca/wp-content/uploads/download-manager-files/34public_minutes_-_july_17_2025.pdf#page=7) |
| 1838982-25 | 1 / 4 | [Ventin Group Ltd. met the mandatory and lowest pricing requirements among four bids from seven invited firms, p. 221](https://tpsb.ca/wp-content/uploads/2026/09/Public-Board-Minutes-April-13-2026.pdf#page=221) | [P2026-0413-16.0, April 13, 2026](https://tpsb.ca/wp-content/uploads/2026/09/Public-Board-Minutes-April-13-2026.pdf#page=14) |
| 10000519-26 | 3 / 15 | [H.N. Construction Limited, PAC Building Group and BDA Inc. met requirements and earned the three highest scores, pp. 131–132](https://tpsb.ca/wp-content/uploads/2026/10/Public-Minutes-July-23-2026_.pdf#page=131) | [P2026-0723-3.0, July 23, 2026](https://tpsb.ca/wp-content/uploads/2026/10/Public-Minutes-July-23-2026_.pdf#page=5) |

## Award terms

* The [Weldexperts purchase](https://tpsb.ca/wp-content/uploads/download-manager-files/aeminutes_feb24_public.pdf#page=158) includes taxes in the approved $582,515.
* The [Slalom vote, pp. 13–14](https://tpsb.ca/wp-content/uploads/download-manager-files/23public_minutes_may2.pdf#page=13) supplies the missing decision date. It approves $1,258,290 for the first year. A separate $300,000 is provisional and the second year is optional.
* The [Forrest Green vote](https://tpsb.ca/wp-content/uploads/2026/04/PUBLIC_MINUTES_MARCH-02.pdf#page=9) sets the public fee at $5.95 per check during the first five years and $7.50 during extensions, both excluding HST. The initial rate stays in the text field and has no numeric contract total.
* [SEB’s three-year estimate](https://tpsb.ca/wp-content/uploads/2026/04/PUBLIC_MINUTES_JUNE22.pdf#page=39) is $1.7 million. The $2.6 million five-year estimate includes two optional years.
* Seven motions give a total estimate including discretionary extensions. Each record retains the estimate as text, with the option years indicated in the lot. Mega Technical and the 2022 Paladin agreement cover one initial year and four optional years. POI covers five plus five. The 2024 Paladin agreement and Ventin cover three plus two, Vipond two plus three, and NEC five plus four. The estimates remain outside the numeric totals for initial terms.
* The [2026 repair roster, p. 130](https://tpsb.ca/wp-content/uploads/2026/10/Public-Minutes-July-23-2026_.pdf#page=130) projects $600,000 per firm for small rotational assignments. Larger projects require further competition for an estimated $5.7 million. The $7.5 million ceiling covers both categories. No individual award amount follows from the prequalification vote.

## Portal and replay checks

The following discrepancies leave the Board references intact and the portal links unset. The review checks for existing bids under both published references and the notice URL.

* Weldexperts appears under RFQ 1159509 in the minutes. The [legacy notice](https://www.merx.com/public/supplier/interception/view-notice/879621178) adds a year suffix, 1159509-15.
* For 1293307-19 the Board gives October 7, 2019 as the closing date. The [MERX listing](https://www.merx.com/torontopolice/solicitations/Enterprise-Closed-Circuit-Television-CCTV-Management-Services/0000159239) gives October 22.
* For Paladin RFP 2022-01, the [July 27 vote, pp. 13–14](https://tpsb.ca/wp-content/uploads/download-manager-files/20public_meeting_minutes_july27.pdf#page=13) distinguishes the June 29 report date from the approval date. The extracted transcript header gives June 22. The [audio visual notice](https://www.merx.com/torontopolice/solicitations/Vendor-of-Record-for-Audio-Video-Services/0000215456) has a separate July 1 result of $4.07. The Board approved a five-year estimate of $4.07 million. The later RFPQ 2022-01 concerns a different purchase.
* The [reference checks notice](https://www.merx.com/torontopolice/solicitations/Police-Reference-Check-Online-Solution/0000211023) uses 136905-21. The Board prints 1360105-21.

The archive contains no corresponding public notices for the Slalom and Ventin invitations.

From `scrapers/`, run `python -m pytest -q tests/test_tpsb_submissions.py`. A December 17 check replayed all 156 Police reports on private copies of the original release and reviewed archive. Running both history imports before or after the first backfill preserved the same 16 bids and all 23 previously [reviewed portal links](../../scrapers/toronto_bids/data/tpsb_links.toml). Repeating the backfill and imports did not change the results, MERX records or extraction cache.


## Two parts of the cargo pants tender

The [MERX bid result](https://www.merx.com/public/solicitations/2967091066/abstract/bid-results) for [1702810 - 24](https://www.merx.com/torontopolice/solicitations/Uniform-Cargo-Pants-and-Alternative-Cargo-Pants/0000272807) names The Uniform Experts North America Inc. once. It gives no lot. The [staff report, pp. 197–198](https://tpsb.ca/wp-content/uploads/download-manager-files/5epublic_minutes_dec12.pdf#page=198) names the same firm as the lowest compliant bidder for each part. Its 48 downloads do not establish participation.

| Scope | Submissions | What the record establishes |
| --- | ---: | --- |
| Part 1, uniform cargo pants | 12 | [P2024-1212-7.0, pp. 12–13](https://tpsb.ca/wp-content/uploads/download-manager-files/5epublic_minutes_dec12.pdf#page=12) approved the contract on December 12, 2024. The $1.46 million estimate covers two years plus two optional years. |
| Part 2, alternative cargo pants | 8 | Page 198 records an award below the $1 million Board threshold. Neither an exact amount nor an award date is stated. |

The two bid observations have no submitted prices. The two awards use distinct lot labels. The MERX observation stays under its notice URL and the two Board observations stay under the printed reference. Count one named supplier across the two parts and both sources. Keep the original count discrepancy open because the cached response has no bids and its declared total covers only Part 1.

On the December 18 release, two offline Police replays retained the separate MERX result. After the [historical extensions review](tpsb-historical-extensions.md) and [consulting purchases review](tpsb-consulting.md), the Police Board backfill has 60 bid observations and 1,093 award records. Including the historical and portal sources gives [301 bids and 1,413 awards](issue-380-tpsb.md#replay-totals). The submission check requires the section and meeting package hashes. A different supplier, lot, report URL or price on the MERX observation stops the projection for review.

# TRCA qualification applications and tender responses

The [review register](../../scrapers/toronto_bids/data/trca_qualifications.toml) lists **208 named applications in 22 competitions** in printed order, with PDF hashes, physical pages and the positions of the related extracts. The first 15 reports below identify 141 applicants. Of these, 80 advanced, 16 were disqualified and eight failed a requirement. Another 37 have no stated outcome.

For a qualification with no distinct number, the [backfill](../../scrapers/toronto_bids/sources/trca_qualifications.py) uses the report URL as the qualification key and the printed number for the tender. Only firms named as submitting in the first stage get unpriced applications. Qualification does not establish a tender, compliance at the next stage, an award or a price. The original responses and the counts they declare remain available for [#302](https://github.com/CivicTechTO/toronto-bids/issues/302).

| Related tender and report | Applicants | Advanced | Excluded | Outcome unstated | Priced tenders in this report |
| --- | ---: | ---: | ---: | ---: | ---: |
| [10021138, pp. 3–4](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=4890#page=3) | 11 | 8 | 0 | 3 | 4 |
| [10009279, pp. 23–25](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=4926#page=23) | 11 | 7 | 4 | 0 | 5 |
| [10020533, pp. 2–3](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=4952#page=2) | 5 | 5 | 0 | 0 | 4 |
| [10021850, pp. 2–3](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5063#page=2) | 3 | 2 | 0 | 1 | 2 |
| [10033095, pp. 2–3](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5885#page=2) | 11 | 3 | 8 | 0 | 2 |
| [10035353, pp. 2–4](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=6928#page=2) | 15 | 12 | 0 | 3 | 8 |
| [10035559, pp. 3–4](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=7289#page=3) | 10 | 7 | 3 | 0 | 5 |
| [10035673, pp. 3–4](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=7602#page=3) | 7 | 5 | 2 | 0 | 0 |
| [10036918, pp. 14–16](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=8723#page=14) | 5 | 3 | 0 | 2 | 3 |
| [10040104, pp. 3–4](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=15151#page=3) | 5 | 4 | 1 | 0 | 4 |
| [10038326, pp. 2–3](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=16656#page=2) | 7 | 5 | 0 | 2 | 2 |
| [10040951, pp. 2–3](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=18300#page=2) | 6 | 3 | 0 | 3 | 3 |
| [10042488, pp. 2–4](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=18897#page=2) | 19 | 6 | 6 | 7 | 5 |
| [10042572, pp. 2–4](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=18943#page=2) | 12 | 5 | 0 | 7 | 4 |
| [10042320, pp. 4–5](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=19188#page=4) | 14 | 5 | 0 | 9 | 4 |
| **Total** | **141** | **80** | **24** | **37** | **55** |

## Exceptions affecting participation

* In 10033095 four applicants submitted incomplete packages, three lacked experience and one failed a reference check. Galcon Marine Ltd. qualified, then explicitly declined. In 10035353 Canada Construction Limited submitted by email and was disqualified. Retain this unpriced tender alongside eight prices.
* In 10035559 Dynex and Loc-Pave were barred from submitting after missing the site meeting. In 10038326 Metric also missed the mandatory meeting. Neither report shows tender submissions from those firms. Each qualification record retains the subsequent disqualification.
* In 10035673 the RFT dates are prospective. Orin and Pacific Paving failed the experience requirement. The [later procurement record](issue-384-trca.md#cudmore-creek) provides the actual low tender and separate approvals.
* In 10009279 all three printed lists use Dagmar Construction Inc. In 10021138 the application table gives longer names for McNally and Dean than the invitation list. In 10042488 R&M appears twice across the two cached lists and Buildscapes was missing. The applicant table supplies all 19 names.

## Dates and shared numbers

March 29 for 10021138 is a receipt date. The reported June 17 tender opening precedes the June 21 closing. Retain the stated closing and leave the qualification closing empty. For 10021850 the stated tender issue year is 2010 among 2019 events. Leave it empty.

The [notice register](../../scrapers/toronto_bids/data/trca_links.toml) connects both stages for four projects. Each link checks one URL and the corresponding source document. A third notice with that number prevents a new match.

* **Yellow Creek, 10040951.** Qualification closed March 19, 2024. The report and tender notice both give November 22 for issue. Only the notice supplies December 19 for closing. The Board gives a December 20 opening, leaving its tender closing date empty.
* **East Humber, 10042488.** Qualification closed January 31, 2025. The report dates tender issue to March 6 and the portal shows March 7. The precise subject, reference and April 16 deadline agree. Both dates remain available.
* **Jim Tovey, 10042572.** The March 4 qualification closing and April 16 tender closing correspond to separate listings.
* **Scarborough Waterfront, 10042320.** The RFPQ in the report is labelled RFSQ on the portal. Both give October 31 to November 29, 2024. The tender ran April 7 to May 12, 2025.

Replaying with each of the 28 source and companion files awaiting a replacement in turn retained the same 141 applications. Starting with empty Board tables and upgrading the December 17 release both yield eight distinct links for the four projects.

## Seven additional qualification tables

The following reports count the later bids in the extraction. The qualification tables provide 49 names from five complete lists and another 18 names from two qualified subsets. Of these 67, 45 advanced and two were disqualified. The reports do not establish a disqualification for the other 20.

| Call and evidence | Named applications | Advanced | Later bids | What the report establishes |
| --- | ---: | ---: | ---: | --- |
| [Rose Park Crescent 10020367, pp. 2–4](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5178#page=3) | 8 | 7 | 5 | Digregorio was disqualified at qualification. The RFP opened on July 25, 2019. Midome’s $1,100,000 is an award ceiling. |
| [East Don 10021137, pp. 3–4](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5910#page=3) | 9 | 6 | 4 | March 14, 2019 is a receipt date. Leave the qualification closing date blank. The RFP was issued March 13, 2020. |
| [Home Smith Park 10022883, pp. 2–3](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=6356#page=2) | 3 | 3 | 1 | Only Dynex submitted a proposal. [A161/20, p. 7](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=6383#page=7) authorizes up to $522,095 plus taxes and separate contingency. The bid price stays blank. |
| [Meadoway 10040440, pp. 3–5](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=18302#page=4) | 11 | 6 | 4 | Both cached lists hold the six firms that advanced. The application table adds CSL Group, disqualified for a blank submission, and four other firms. |
| [East Highland 10045110, pp. 3–5](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=21063#page=4) | 18 | 5 | 3 | Thirteen applicants were outside the five highest ranked. Their compliance is unstated. Use the [July qualification](https://trca.bidsandtenders.ca/Module/Tenders/en/Tender/Detail/b35f9214-ba37-47ce-8e86-501f710a58da) and [September tender](https://trca.bidsandtenders.ca/Module/Tenders/en/Tender/Detail/9182e2c8-0b83-40f1-854d-40b3d5d2292b) separately. |
| [Boyd Centre 10021391, pp. 53–56](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=5240#page=53) | 5 of 18 | 5 | 5 | The top five applicants are named. The tender table gives Fresco $278,531 and B119/19 authorizes the same base with $11,000 in provisional items and a separate contingency. |
| [Master RFPQ 10043326, pp. 2–3](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=21060#page=2) | 13 in Category A1 | 13 | 6 in Canyon | The four-scope qualification has no stated total. Use its own printed number. The [portal notice](https://trca.bidsandtenders.ca/Module/Tenders/en/Tender/Detail/dad6de8c-2b34-474e-84a2-158e108dde34) supplies both dates. Keep the Board date fields blank. |

[German Mills](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=20603#page=2) and [Kevi](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=19546#page=2) also draw on the Category A1 list. Count those 13 applications once using the numbered Canyon table. The later reports agree on Rutherford Contracting Ltd. Kevi prints Rutherford Construction Ltd. Retain the printed spelling at each stage. East Highland used a separate qualification.

Testing each of 36 related documents with a pending replacement preserved all 208 applications. Removing one cached response at a time while retaining the PDF identities preserved the full Board result on replay. The [qualification tests](../../scrapers/tests/test_trca_qualifications.py) cover missing and changed lists, independent tender dates and a separate master identifier.

## Votes following tender

The [February 7, 2025 Executive Committee minutes, p. 3](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=18386#page=3) say Yellow Creek item 8.2 was pulled. The attachment on page 14 still contains the proposed $2,947,485 award to Dynex. The tender notice remained closed. The portal’s awarded status belongs to qualification. Keep three priced tenders and leave the supplier award unconfirmed.

For the Ashbridges Bay breakwaters the [four bids, pp. 4–5](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=4890#page=4) exclude HST. [A146/19, July 26, 2019](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=4940#page=22) awards $27,363,894 to H.R. Doornekamp. [A227/19, January 24, 2020](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=5460#page=46) approves a **$3,185,866 increase**. The $30,549,760 revised ceiling includes both. Exclude the optional contingencies.

| Tender | First carried decision and scope |
| --- | --- |
| 10021850 | [B105/19, October 4](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=5104#page=10) approved $257,180 for CSL. |
| 10033095 | [A103/20, June 26](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=6091#page=84) approved $1,552,253 for R&M following the June 12 recommendation. |
| 10035353 | [B8/21, March 5](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=7021#page=15) approved $253,767 for McPherson-Andrews. The [Board](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=7294#page=139) received the decision on March 26. |
| 10035559 | [A73/21, April 30](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=7329#page=45) approved $782,583 for CSL. |
| 10040104 | [A167/23, October 20](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=15163#page=3) approved $805,058 for Dynex. |
| 10042488 | [B23/25, May 9](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=18941#page=6) approved $293,684 for Dynex under Executive action. [A83/25](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=19018#page=22) repeats that decision. |
| 10042572 | [A69/25, May 23](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=19018#page=9) approved $509,333 for Ashland. |
| 10042320 | [A90/25, June 27](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=19236#page=3) approved $6,020,222 for Sanscon. |

## Humber Bay Park East boardwalk and bridges

The recovered [March 25, 2022 packet, pp. 33–36](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=8700#page=33) adds a further 15 qualification applications to the 208 above. Its report is included in the combined minutes outside the extraction cache. The [review](../../scrapers/toronto_bids/sources/trca_humber_bay.py) uses the packet only when the original URL, document kind and SHA-256 agree.

* Qualification was advertised November 8, 2021. Fifteen applications were received November 25. No separate number or closing date is stated. Thirteen firms received the tender January 27, 2022. Bronte and Forest Ridge appear only on the first list. No reason is given.
* Eleven firms attended the February 9 site meeting. Only six appear in the [tender table, p. 36](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=8700#page=36) at the March 8 close of 10036957. Prices exclude HST. The report confirms compliance only for Hobden.
* [A25/22, pp. 3–4](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=8700#page=3) approved $2,073,169.27 plus contingency and HST. The [February 2025 change report](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=18407) independently confirms the original award. Without the packet it supplies only one unpriced bidder observation. Keep the [2025 increase](trca-annual-costs.md) separate.

The December 18 release copy gained 20 observations. The existing Hobden row acquired its printed price and both awards kept their IDs. The two review orders, a changed packet and conflicting additional submissions are covered by [tests](../../scrapers/tests/test_trca_decisions.py).

## Lakeview Waterfront aggregate tenders

[Resolution A231/19, pp. 55–56](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=5460#page=55) records the January 24, 2020 vote. The six firms listed on page 56 submitted across seven contracts for the Lakeview Waterfront Connection Project. They appear 25 times in the [fee tables on page 57](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=5460#page=57). The [combined packet](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=5978#page=57) repeats all seven tables. Count each named submission only on the tender where it appears.

| Tender | Published fees | Lowest fee, plus HST |
| --- | ---: | ---: |
| 10022759 | 2 | $330,150 |
| 10022761 | 3 | $244,000 |
| 10022763 | 2 | $965,600 |
| 10022764 | 3 | $826,800 |
| 10022635 | 5 | $169,425 |
| 10022634 | 5 | $154,380 |
| 10022775 | 5 | $74,750 |

Both PDFs print $244,000 for Glenn Windrem Trucking on 10022761. The cached extraction uses a pound sign for this bid. The [reviewed tables](../../scrapers/toronto_bids/data/trca_decisions.toml) require the same PDF, tender, position, decision date and ordered bid observations before applying the correction. The raw response remains available. Its count of six against each tender still triggers the original warnings.

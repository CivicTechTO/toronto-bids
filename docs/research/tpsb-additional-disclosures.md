# Toronto Police purchases tied to earlier Board votes

Three annual entries cite earlier decisions. The [review list](../../scrapers/toronto_bids/data/tpsb_disclosures.toml) preserves the reported purchases and identifies their source packages. The [backfill](../../scrapers/toronto_bids/sources/tpsb_disclosures.py) uses the votes to record initial awards and a separately approved extension. The original disclosures and extraction cache remain available. None of these records establishes a new bid to Toronto Police.

## Footwear

[P122/17, May 23, 2017](https://tpsb.ca/wp-content/uploads/download-manager-files/a3minutes_may23_public.pdf#page=11) approved purchases through provincial agreements. The [staff report, pp. 355–356](https://tpsb.ca/wp-content/uploads/download-manager-files/a3minutes_may23_public.pdf#page=355) estimates the initial cost through March 31, 2020, including taxes.

| Supplier | Items | Estimated initial cost |
| --- | --- | ---: |
| The Shoe Network Inc. | 4 and 7, high-cut summer and insulated winter boots | $1,000,000 |
| Universal Safety Inc. | 5, low-cut summer boots | $140,000 |

Two additional years depended on the ministry exercising its options and satisfactory performance. The [2022 disclosure, p. 209](https://tpsb.ca/wp-content/uploads/2026/04/PUBLIC_MINUTES_MAY18-1.pdf#page=209) identifies only The Shoe Network Incorporated and cites P122/17. Its **$3.015 million** excludes HST and covers a term ending March 31, 2023. The table starts on May 24, 2017 and its footnote starts on April 1, 2017. The vote supplies the approval date. The disclosure gives no separate price for the final extension.

## Vehicle equipment

The [2016 sole-source purchases, pp. 72–74](https://tpsb.ca/wp-content/uploads/download-manager-files/fbminutes_apr20_public.pdf#page=72) show **$634,746** in emergency equipment and repairs from D&R Electronics Co. Ltd. The footnote points to [P53/16, March 17, 2016, pp. 66–68](https://tpsb.ca/wp-content/uploads/download-manager-files/19minutes_mar17_public.pdf#page=66). The Board approved D&R Electronics as vendor of record for mobile workstation mounting hardware and power supply systems from March 1, 2016 to January 31, 2019. The $300,000 budget varies with vehicle replacements. Neither the purchase total nor the budget prices the full agreement.

[P168/18, August 23, 2018, pp. 9–10](https://tpsb.ca/wp-content/uploads/download-manager-files/78minutes_public_august23.pdf#page=9) extended the arrangement from February 1, 2019 through January 31, 2020. The [extension report, p. 92](https://tpsb.ca/wp-content/uploads/download-manager-files/78minutes_public_august23.pdf#page=92) identifies P53/16. The [2023 history, p. 112](https://tpsb.ca/wp-content/uploads/2026/04/PUBLIC_MINUTES_MARCH-02.pdf#page=112) identifies both votes. Each has its own minute reference and an unknown amount. The later decision on lights, sirens and weapon mounts retains its existing reference and $2 million estimate.

## Bell Canada network services

[P164/20, October 22, 2020](https://tpsb.ca/wp-content/uploads/download-manager-files/5cpublic_minutes_oct22.pdf#page=8) approved approximately **$1.3 million annually** from October 23, 2020 to September 30, 2025. The [staff report, pp. 98–100](https://tpsb.ca/wp-content/uploads/download-manager-files/5cpublic_minutes_oct22.pdf#page=98) places wide area network services under the City’s `RFP #2104-09-3006`. The [2025 disclosure, pp. 323–324](https://tpsb.ca/wp-content/uploads/2026/10/Public-Minutes-July-23-2026_.pdf#page=323) reports $1,512,931 excluding HST, cites the same vote and ends December 31, 2025. It provides no additional approval or incremental price. The City reference retains one dated award at the approved annual estimate.

## Verification

From `scrapers/`, run `python -m pytest -q tests/test_tpsb_disclosures.py`. The tests cover missing and changed source packages, conflicting supplier awards, repeated backfills and the positions of neighbouring purchases.

In a local replay of the 156 cached Police reports, the four decisions above yielded five award rows. All 23 [reviewed portal links](../../scrapers/toronto_bids/data/tpsb_links.toml) matched on both the initial and repeat run. Repeating the check from an empty set of derived Police Board records produced the same five awards and links.

# When MERX published a result

The [Bid Results](https://www.merx.com/ttc/solicitations/bidresults-bids?selectedContent=BUYER) and [Awarded](https://www.merx.com/ttc/solicitations/awarded-bids?selectedContent=BUYER) lists can show dates even when the detail page requires an account. Read `portal_listing.bid_results_publication_date` and `portal_listing.award_publication_date` as evidence from those public indexes. Keep the supplier, award date, price, disclosure status and any Board approval separate. A blank field leaves publication unknown.

For [TTC notice 0000331101](https://www.merx.com/ttc/ttcpurchasingandsales/solicitations/REQUEST-FOR-BIDS-FOR-THE-SUPPLY-OF-MCC-CONDENSER-BID-NO-T06BI26599/0000331101), MERX shows the following sequence in 2026.

| Event | Date |
| --- | --- |
| Solicitation posted | September 1 |
| Closed | September 16 |
| Bid results published | September 17 |
| Contract awarded | October 5 |
| Award published | October 8 |

Compare the [Awarded row](../../scrapers/tests/fixtures/merx/awarded.html) with the [award detail](../../scrapers/tests/fixtures/merx/award-fragment.js). Across all four profiles with comparable award details, the index date matched every stored MERX publication date for 1,624 notices. Only 206 notices had at least one matching award date. Count a notice once even if it has multiple suppliers.

## Replay on the December 22, 2026 release

We checked 857 successful public index responses with 680 distinct bodies. A search page can change without changing its URL, so the replay checks every saved version. A row must match the buyer, MERX source, URL and original posting day. The backfill adds dates only to existing listings. It warns about different dates, inconsistent postings and results dated before posting or closing. It preserves any existing value.

A live capture waits for the requested sections before checking chronology. On a full backfill it compares the same notices on the final page-one check. A changed publication or posting day requires review. A later listing that would move the close past an existing publication leaves the earlier record intact and the capture incomplete.

| Buyer profile | Listings with dates | Bid Results dates | Awarded dates | Gated listings with dates |
| --- | ---: | ---: | ---: | ---: |
| Toronto Transit Commission | 2,331 | 1,780 | 1,744 | 774 |
| Toronto Police Service | 192 | 2 | 190 | 19 |
| Toronto Parking Authority | 8 | 0 | 8 | 0 |
| CreateTO and shared buyers | 86 | 0 | 86 | 0 |
| Toronto Pan Am Sports Centre | 0 | 0 | 0 | 0 |
| **Total** | **2,617** | **1,782** | **2,028** | **793** |

The two date columns overlap. [879555835](https://www.merx.com/public/supplier/interception/view-notice/879555835) and [879704594](https://www.merx.com/public/supplier/interception/view-notice/879704594) appear in both TTC indexes and still require an account for details. The Toronto Pan Am Sports Centre’s [47 outstanding notices](merx-publication-gaps.md) still need independent results.

Eight Police Bid Results entries said `Not Available`. Two TTC Awarded dates precede the original posting. We left those dates blank as well. The saved pages below are identified by the SHA-256 of the response body because the live search order changes.

| Notice | Posted | Closed | Awarded index | Saved page |
| --- | --- | --- | --- | --- |
| [879614103](https://www.merx.com/public/supplier/interception/view-notice/879614103) | 2017-05-02 | 2017-05-23 | 2017-04-23 | [16](https://www.merx.com/ttc/solicitations/awarded-bids?selectedContent=BUYER&sortBy=publicationDate&sortDirection=ASC&pageNumber=16) `3393a2521d10851c5d07d51ad38ad65f90ac362fb92115b6b233b947e307eec4` |
| [879705055](https://www.merx.com/public/supplier/interception/view-notice/879705055) | 2014-01-21 | 2014-03-06 | 2014-01-02 | [2](https://www.merx.com/ttc/solicitations/awarded-bids?selectedContent=BUYER&sortBy=publicationDate&sortDirection=ASC&pageNumber=2) `9bead1d63d33260a90671b76390e54bf07bd5959c8f36005c9da48a6231c67b7` |

## Check a copy offline

Use a separate data directory with a copy of `bids.sqlite` and the saved responses under `agencies/merx/<buyer slug>/`. Run from `scrapers/`. The command also fills missing portal labels and result indicators when supported. It counts each changed listing once.

```sh
TB_DATA_DIR="${copy:?Set copy to the separate data directory}" uv run --locked tb backfill-portal-metadata
sqlite3 -readonly "$copy/bids.sqlite" <<'SQL'
SELECT b.slug,
       count(p.bid_results_publication_date) AS results,
       count(p.award_publication_date) AS awards,
       count(coalesce(p.bid_results_publication_date, p.award_publication_date)) AS listings,
       count(*) FILTER (WHERE p.result_notice = 'legacy_gated' AND
         coalesce(p.bid_results_publication_date, p.award_publication_date) IS NOT NULL) AS gated
FROM portal_listing AS p JOIN buyer AS b ON b.id = p.buyer_id
WHERE p.source = 'merx'
GROUP BY b.slug;
SQL
```

The existing backfill recognized 1,147 gated URLs on the release copy. With these labels in place, replaying the index files changed only the two new fields. The agency bids, awards, MERX notice links and prior listing fields stayed identical. A second pass made no changes and still warned about the two early dates.

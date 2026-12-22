# City award summary rows

## Published prices without names

[Issue #394](https://github.com/CivicTechTO/toronto-bids/issues/394) concerned a completed batch whose response had a price but no supplier name. The December 18, 2026 [public release](https://github.com/CivicTechTO/toronto-bids-data/releases/tag/latest) contains all eight bids for `5713434353`. Seven names have supplier identities. The sixth row shows $73,571,824.34 excluding HST and a blank name. PDF SHA-256 is `a1b126c1d5b0b10ce9c89ae6b4b3b4f796dfccc0120f71790072361714ad45ed`.

### Collector verification on December 18

The delivered SQLite file has SHA-256 `11a81053b354153d19c84fffff9a82f7c7038917192314f164ac9c5d80b0db41`. Its most recent recorded batch collection is the December 17 failure. The corresponding working queue marks the document applied. All 102 batch submissions had ended, with zero failed or queued requests.

On isolated copies, both `tb extraction-batches collect` and `tb extraction-batches refresh` exited 0 with no errors and no documents awaiting publication. A second test simulated restoring an older archive before acknowledgement. It removed only this cached response and the eight derived bids from the copy and set the copied document to cached. Refresh rebuilt the same response from the completed job and exported all eight bids, with exactly one document in the handoff. The request count and total charged were unchanged. HTTP calls and new submissions were disabled throughout. No live job, publication or acknowledgement was needed.

### Opening the December 18 release

The release contains 17 groups of agency awards and 104 groups of agency bids that need the lot column to distinguish their rows. Opening a disposable copy with `b94e456` tried to drop the newer columns during initialization and failed when rebuilding the award index. The [schema](../../scrapers/toronto_bids/store/schema.sql) now accepts those keys, the staff report paired with each decision and the additional portal metadata. An older archive is upgraded before the lot indexes are created.

The rehearsal checked all 10,405 agency bids, 7,794 awards, 5,726 notices and 4,470 headings against the release before and after startup and export. The source fields, lot distinctions and 681 staff report links survived. Supplier IDs and last-seen timestamps were excluded from this comparison because they can be rebuilt.

### Other forms with unnamed prices

The four City forms below have a separately ruled row with a printed price, blank name and blank row number. The [reviewed replay](../../scrapers/toronto_bids/sources/award_summary.py) preserves each price excluding HST and displays `[Unnamed bidder]`. The supplier ID stays empty.

| City PDF, page 1 | Named rows | Total bids | Unnamed price | Evidence |
| --- | ---: | ---: | ---: | --- |
| [5713434353](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/MX4RYn6lNmffSUDHLrZ0nA) | 7 | 8 | $73,571,824.34 | The recovered response includes this row. |
| [5634455529](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/L_-F9nonWcH2w_3zQBSXcg) | 5 | 6 | $5,283,340.00 | The sixth row carries the non-compliance asterisk. |
| [5796093805](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/dIk6BF9K-5zcw2DF-SM9UQ) | 5 | 6 | $1,618,575.00 | The sixth row carries no marker. |
| [5802358727](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/hu9OosqEOlRClP0ZtmBteA) | 6 | 7 | $5,179,037.27 | The cached response described the blank in words and previously created a supplier identity. |

The two six-bid forms had only five rows in the cached response. The correction requires the matching document number, URL, SHA-256, declared count and five printed names and prices in order. A complete or changed response takes precedence. The row description on form 5802358727 is normalized only for the verified sixth position and amount. Numbered unnamed suppliers in other forms retain their distinct labels. This preserves the original response and its count warning for [#302](https://github.com/CivicTechTO/toronto-bids/issues/302). The two corrections restore missing observations without inferring who submitted them.

### Restoring the archive between collection and publication

The batch queue and the extraction cache live in separate databases. If an older archive is restored before acknowledgement, a ready document can have a matching PDF and no cached extraction. The collector now reconstructs a missing result from the original ordered jobs when the manifest and current extractor version still match. Existing results, including explicit empty results, survive. The operation submits no replacement request. Applied, stale and superseded documents are excluded.

The [batch tests](../../scrapers/tests/test_batch_extraction.py) exercise the missing entry, multi-part results, failed export, lost jobs and mismatched manifests. A missing, null or malformed result stays out of the publication handoff. A damaged manifest cannot be acknowledged, even when the digest happens to point to another valid cache entry. A valid result for a different document can still proceed.

## Counts that cannot establish additional bids

* [5425112657, page 2](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/SGT0nTXgOc2V8kHBGf6Pzg#page=2) records two bids and ends before a bidder list. The approved supplier on page 1 does not establish a complete receipt list.
* [4711617964, page 2](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/_XMJJgZ8jo2u-lXO8hgQWQ#page=2) declares three bids and lists CTI. [Another form under the same number](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/I1gQ3a0FTrWCUkUPiUglUQ#page=2) lists POI, Nightingale and Ergocentric. Keep the observations separate. The source does not establish that the three names fill the two missing slots.

## Matching a submitted price to the right bid

These [source checks](../../scrapers/toronto_bids/sources/summary_review.py) use the document number, upload URL, PDF hash and original bid claims. They change only the derived bids and leave the OData awards intact.

| City PDF | What the bid table establishes |
| --- | --- |
| [5344643057, page 3](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/nknfhQL-1N8doO6sw783PA#page=3) | The four contracts share one price table. Rafat bid $6,166,500 and Defina bid $14,701,100 across the tender. Count each offer once. |
| [4898583303, pages 1–2](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/FKPCFKSXFFcIS4k-Bflhlg) | Section 5 names eight bidders with empty price cells. Section 2 explicitly reports four initial supplier bid prices. Retain $19.5 million each for COSAR and Active Mechanical and $4.875 million each for Index and South Central, with the original section 2 header. The other four bidders have no published price. |
| [5225334319, pages 1–2](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/5f-ziP9b9F-9mHmgEw1WrA) | The nine bidder names begin with printed row numbers. Sections 2 and 3 agree on the $120,280 initial price for Online Enterprises, the seventh bidder. |
| [5593828804, page 2](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/032Q7oJ7TOrgyQxQpN0C9Q#page=2) | Stormfisher priced Alternate Bid 1. GFL, Convertus and Envest/Seacliff priced Alternate Bid 2 at $3,100,000, $4,495,500 and $4,687,500 respectively. Each no-bid cell concerns the other option. |
| [5388672059, page 2](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/724IhaE7imnBuFfKkfte-w#page=2) | Row 8 gives Denys Petika’s $40,336,703.70 price and marks the submission non-compliant. |
| [5646005967, page 2](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/prrea2Hmw_tOUy9es5b-yg#page=2) | Hi-Bims submitted $102,763,000 for 26TW-CPI-09PCU and was marked non-compliant. Its [separate bid for 26TW-CPI-10PCU](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/aim-DANv4vSBBZTYtG-5RA#page=2) was $172,582,000. |

## Other open questions

The December 17 release contains 342 award-summary URLs. The 335 with a cached response include 331 without a declared-count warning. A solicitation may have several forms. Replaying the 335 on a copy gives 1,495 bid observations. The six bid-table corrections add eight named prices and remove four redundant unpriced rows. The two six-bid forms add two unnamed prices.

Adding the separate December 17 recovery for #394 gives 1,503 observations. Of these, 1,068 have text in the price field and 1,049 have a numeric CAD price. The remaining 19 include USD quotes, multi-price entries, a dash and explicit no-value notes.

* [4851119233](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/M79GZttWOPeabmTMX6FPxA) has 13 declared submissions and 14 printed lines. Do not infer which supplier the standalone catering line belongs to. [5133333306](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/opkdYnfVf2Mf64xLbB3bIw) gives seven submissions per scope and six visible per scope. [5017501246](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/1t1LYjb92o069FF_F6nTnA) includes separate cancelled tables.
* [5258263392](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/3sxUlobVNFPYkuOBXjWrWQ) gives $720,760.53 and $524,495.53 in different sections. [5237479908](https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/YegdCyDp1USdClpcF0dRdw) lists two amounts against the same supplier without a sufficient lot identifier.

## Reproduce

Use a copy of the December 18 release. All 343 award-summary URLs have matching responses. The 340 distinct document digests include reports held under more than one URL. The replay returns 1,534 bid observations, of which 1,077 have a text price and 1,058 a numeric CAD price. Four responses still have submission-count warnings. The original responses remain in the extraction cache.

On an isolated copy, two offline replays reproduced all 22,237 City bid rows, including their IDs, supplier links and first-seen dates. After we removed just the four unnamed observations on a disposable copy, the next replay recovered all four. A further replay left their replacement IDs stable. All 5,112 cached responses stayed unchanged. The check matched 21 archived City PDFs to the release by URL and digest.

```sh
uv run --locked tb extract --corpus award_summary --limit 0 --backfill
```

```sql
SELECT document_number, bid_price, hst_basis, status, supplier_id
FROM bid
WHERE source = 'award_summary' AND bidder_name_raw = '[Unnamed bidder]'
ORDER BY document_number;
```

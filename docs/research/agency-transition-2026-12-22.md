# December 22, 2026 evidence for the agency transition checks

Keep [#318](https://github.com/CivicTechTO/toronto-bids/issues/318) open. After December 31, check where Housing posts procurements. Preserve a final TRCA capture before February 1 and check both the original and successor sites after the transition.

## Housing governance and procurement have different dates

[Council item 2025.EX20.4](https://secure.toronto.ca/council/agenda-item.do?item=2025.EX20.4) set December 31, 2026 as the end of the City Manager or designate’s non-voting seat on the Toronto Seniors Housing board. On **November 18–19, 2026**, Council [adopted 2027.CC1.3, decision 1](https://secure.toronto.ca/council/agenda-item.do?item=2027.CC1.3) and extended that seat to December 31, 2027. [Schedule 1, section 6.1.3](https://www.toronto.ca/legdocs/mmis/2027/cc/bgrd/backgroundfile-291098.pdf#page=3) identifies the board role. The amendment leaves the procurement venue unspecified.

The [procurement policy](https://www.torontoseniorshousing.ca/policies/procurement-policy/) assigns procurement and final award notices to Toronto Community Housing. A [separate vote, pages 16–17](https://www.torontoseniorshousing.ca/wp-content/uploads/2026/03/TSHC-Board-of-Directors-Public-Material-Package-April-2-2026.pdf#page=16) extends the service delivery fee through February 2027. The [January 5 budget update](https://www.torontoseniorshousing.ca/about/board-of-directors/board-meetings/) was listed without linked papers on December 22. Recheck the policy and the labels on new listings after year-end. The December 22 release still has 912 Community Housing, 22 Seniors Housing and 35 joint listings. Those counts cover the release only.

## TRCA schedule and notices

[Ontario’s December 14 decision](https://ero.ontario.ca/notice/026-0740) directs municipal appointments before the February 1, 2027 transition. [Central Lake Ontario Conservation Authority](https://www.cloca.com/post/conservation-authority-amalgamation-update-project-executive-selected-for-central-lake-ontario-regi) identifies the successor as Central Lake Ontario Regional Conservation Authority. Neither source establishes when the existing procurement and minutes sites will change.

The December 22 [TRCA bids&tenders](https://trca.bidsandtenders.ca/) capture at 10:33:28 UTC passed the [offline verifier](https://github.com/CivicTechTO/toronto-bids/blob/2cd267bf9cf8f26e9cf28c6732f3f20b7b0427e5/scrapers/toronto_bids/sources/bids_tenders.py#L246) against the [public SQLite release](https://github.com/CivicTechTO/toronto-bids-data/releases/tag/latest) generated at 11:11:19 UTC. The manifest SHA-256 was `f93c2ee3b58776aef593ea04a3a19e405bfc0e9b5bfa85b5236faef0728f98dc`. SQLite SHA-256 was `4bdd90cb69efa39468f1490a69cd0b33e36fc656bef09e95b6199f2301096e53`.

All 261 listing URLs and 254 distinct references persisted from the [December 18 baseline](https://github.com/CivicTechTO/toronto-bids/blob/2cd267bf9cf8f26e9cf28c6732f3f20b7b0427e5/docs/agencies.md#public-procurement-portals). Comparing parsed fields by URL with [the offline command](../agencies.md#public-procurement-portals) found two changes. No URLs entered or left the list.

| TRCA listing | December 18 | December 19 | December 22 |
| --- | --- | --- | --- |
| [10045559, Morningside Creek channel realignment](https://trca.bidsandtenders.ca/Module/Tenders/en/Tender/Detail/1e96a93c-a8b1-4e96-9ac6-b02f9d63860d) | Closes Jan 14, 2027 at 21:00 UTC | Jan 26 at 21:00 UTC | Jan 26 at 21:00 UTC |
| [10045708, Village at Black Creek parking lot paving](https://trca.bidsandtenders.ca/Module/Tenders/en/Tender/Detail/eb06ba58-0294-4221-bd16-1e2d04d7611f) | Closed | Closed | Awarded |

These are observation dates. The status change supplies no recipient, amount or decision date. Source credit belongs to TRCA. The [listing permission](https://github.com/CivicTechTO/toronto-bids/blob/2cd267bf9cf8f26e9cf28c6732f3f20b7b0427e5/docs/permissions/2026-07-18-trca.md) covers the existing portal. Retain and compare the final manifest by URL.

## Calendar and documents

Fresh [eSCRIBE calendar queries](https://pub-trca.escribemeetings.com/MeetingsCalendarView.aspx) at 14:20–14:23 UTC returned the same 22 entries for 2026 as the held calendar and zero for 2027. The November–December range returned only November 6 and 18. Repeat the [collector’s POST](https://pub-trca.escribemeetings.com/MeetingsCalendarView.aspx/GetCalendarMeetings) with `calendarStartDate` and `calendarEndDate` in YYYY-MM-DD format. The [January 22 AGM, page 3](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=20496#page=3) still warrants a check. Absence from the calendar cannot establish cancellation.

The [November 6](https://pub-trca.escribemeetings.com/Meeting.aspx?Id=988cf12c-877f-4c7a-a551-7db65ca36141&Agenda=PostMinutes&lang=English) and [November 18](https://pub-trca.escribemeetings.com/Meeting.aspx?Id=4c4d79d9-c16b-47f2-b238-86dd06a39b49&Agenda=PostMinutes&lang=English) minutes retained all 35 and seven attachment positions respectively. [Minutes 21107, pages 3–4 and 11–15](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=21107#page=3) record the five carried motions. The five reports, 28 separately indexed minutes and all 33 additional attachments including [19754](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=19754) now have transcripts in the December 22 release. All 66 hashes matched the saved PDFs.

Across the 238 calendar entries for 2019–2026, all 123 standalone minutes and 86 of the 95 packet-only records matched archived PDFs. The [nine other packets](https://github.com/CivicTechTO/toronto-bids/blob/2cd267bf9cf8f26e9cf28c6732f3f20b7b0427e5/scrapers/toronto_bids/data/trca_packets.toml) were verified in the offline import and remain absent from the public release.

Twenty entries lacked both standard minutes fields. The 2022 calendar lists [March 11 Executive Committee minutes 8657](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=8657) and [March 22 Partners in Project Green minutes 9554](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=9554) as `AdditionalDocuments`. The release includes 9554. A request for 8657 returned HTTP 403. [8617](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=8617) already covers March 11. Equivalence remains unverified. The April 22 listing labels [8729](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=8729) as a draft for March 25. Retain [8700](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=8700#page=7) as the decision evidence.

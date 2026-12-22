# Toronto and Region Conservation Authority records

For [#384](https://github.com/CivicTechTO/toronto-bids/issues/384), the December 17, 2026 review checked the [eSCRIBE calendar](https://pub-trca.escribemeetings.com/MeetingsCalendarView.aspx) and the [historical shortlist](https://github.com/CivicTechTO/toronto-bids/blob/2fded42a017963172f9a727929e3c3378ed3ca18/docs/research/issue-316-trca-procurement-candidates.tsv). Counts below come from a local copy of the [December 17 release](https://github.com/CivicTechTO/toronto-bids-data/releases/tag/latest). The final archive and successor checks remain open in [#318](https://github.com/CivicTechTO/toronto-bids/issues/318).

## Pre-transition calendar check on December 17, 2026

For [#318](https://github.com/CivicTechTO/toronto-bids/issues/318), eSCRIBE returned no entries for December 2026, January 2027 or the full 2027 query. The [Board normally recesses in December](https://trca.ca/about/governance/board-members/). The [published schedule](https://trcaca.s3.ca-central-1.amazonaws.com/app/uploads/2026/01/22132820/2026-2027-Toronto-and-Region-Conservation-Authority-Schedule-of-Meetings.pdf) and [May 22 Board report, page 3](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=20496#page=3) identify **January 22, 2027** as the annual general meeting. No agenda, minutes or cancellation appeared for it. The [collector configuration](../../scrapers/toronto_bids/config.py) already includes 2027. Recheck for revisions before treating the archive as final.

The [October 2 minutes, page 35](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=21022#page=35) explicitly cancel the November 6 Executive Committee meeting and replace it with a special Board meeting that day. The printed November 27 Board date has no separate eSCRIBE entry or confirmed cancellation. The latest listed meeting was the [November 18 Regional Watershed Alliance](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=21126#page=3). Its [staff report](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=21108) describes February 1, 2027 as the earliest indicated amalgamation date and leaves the timing uncertain.

The two November agendas accounted for 41 archived document links. All five [November 6 procurement attachments](https://pub-trca.escribemeetings.com/Meeting.aspx?Id=988cf12c-877f-4c7a-a551-7db65ca36141&Agenda=PostMinutes&lang=English) matched their agenda versions by SHA-256. The [November 18 posted minutes](https://pub-trca.escribemeetings.com/Meeting.aspx?Id=4c4d79d9-c16b-47f2-b238-86dd06a39b49&Agenda=PostMinutes&lang=English) added presentations on [wetland restoration](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=21122), the [International River Symposium](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=21121) and [The Village at Black Creek](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=21119).

For 17 meetings without a bundled minutes PDF, the [collector](../../scrapers/toronto_bids/sources/trca_board.py) archived 33 additional PDFs as `trca_minutes_attachment`, outside automated extraction. It compares agenda item, attachment position and filename within each meeting. A replacement using all three original fields may escape detection. A second offline run needed no further minutes-page or PDF downloads. The archive covers individual attachments and omits combined agenda copies.

The collector caches minutes HTML at `agencies/trca/post_minutes/<minutes-PDF-ID>.html`. A new minutes PDF ID triggers a fresh check. For the final review, move the cached HTML aside in a working copy to catch later page edits under unchanged IDs.

## December 18 attachment recovery

The [December 18 release](https://github.com/CivicTechTO/toronto-bids-data/releases/tag/latest) records two separate events for [#318](https://github.com/CivicTechTO/toronto-bids/issues/318). At 10:54:39 UTC the All search finished with 261 distinct notices and 254 references. All 261 archived responses matched the completion manifest and the released listings. [10045939, Albion Hills Park](https://trca.bidsandtenders.ca/Module/Tenders/en/Tender/Detail/2cb9ad6e-9828-44fe-8c6e-7a8dd5920ac3) accounts for the additional notice since December 17. Seven references appear twice, each with two different public IDs.

The separate eSCRIBE run from 11:31 to 11:46 UTC recorded HTTP 429 for [attachment 19754](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=19754). The downloader deferred the remaining 20 requests. It had already stored all 28 standalone minutes and 12 of 33 additional attachments. The 11 older Board files with permanent 404 responses are outside this queue.

The [attachment register](../../scrapers/toronto_bids/data/trca_attachments.toml) binds the 33 public PDF hashes to items on 14 posted minutes pages in the earlier archive. For example, [19753](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=19753) and 19754 are separate files under different items of [19758](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=19758), though both describe the same waste-reduction pilots. Matching by text alone would lose a document.

To recover an interrupted run on a copy of the database, retain the archived `agencies/trca/post_minutes/<minutes-ID>.html` and `agencies/trca/<sha256>.pdf` files under `TB_DATA_DIR`. From `scrapers/` run `uv run --locked --offline tb import-reviewed trca-attachments`. This checks the registered minutes URL and digest in the database, each public link's document ID, item, sequence and filename, the PDF digest and a readable transcript. It fills only empty indexed attachment rows. It leaves completed files, unlisted documents, permanent errors, observation dates and sync history intact. Missing evidence for any eligible row stops the entire import.

On the release copy, 21 attachments were recovered and a repeat added zero. All 61 PDF hashes and transcripts matched the earlier archive. The restored presentations remain outside the extraction queue. This is an interim check. The last pre-transition review still needs a fresh calendar and portal snapshot and a subsequent check of the publishing endpoints.

## Minutes available only in combined packets

The [calendar](https://pub-trca.escribemeetings.com/MeetingsCalendarView.aspx) listed 95 meetings from 2019 through 2026 with a `MinutesWithAttachments` PDF and no separate `PostMinutes` PDF. Later agendas had already supplied 86 of those documents. The [remaining nine](../../scrapers/toronto_bids/data/trca_packets.toml) cover 1,155 pages. These include the [March 25, 2022 vote on three armourstone tenders, pp. 7–8](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=8700#page=7). The [March 11 committee minutes, pp. 3–4](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=8617#page=3) alone establish only the recommendation.

During `tb enrich-agencies --only trca --fetch`, the [collector](../../scrapers/toronto_bids/sources/trca_board.py) prefers the standalone minutes PDF. It checks all agendas before adding missing packets as `trca_minutes`. This keeps attachments already collected as staff reports out of a second extraction. The browser transfers large files in pieces. The [September 25, 2020 packet](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=6402) is 90,993,943 bytes. Only a registered packet with a matching document ID, length and SHA-256 can exceed the browser’s usual 64 MiB limit.

To restore the nine files on a copy of the December 18 release, place the original PDFs in `$TB_DATA_DIR/agencies/trca/<sha256>.pdf`. Run `uv run --locked --offline tb import-reviewed trca-packets` from `scrapers/` **before** `uv run --locked --offline tb extract --corpus trca --limit 0 --backfill`. The register gives the meeting ID, date and document number for each copy. The offline import verifies every missing packet before writing. A replay of all eight calendars on a release copy gave the same nine hashes and page transcripts as the offline import. Repeating either operation added zero files and left the extraction queue unchanged.

## November 6 Board decisions

The [published minutes](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=21107) record all five motions as carried. Amounts are in Canadian dollars before applicable taxes and separate contingency allowances.

| Resolution and PDF pages | TRCA reference and staff report | Decision |
| --- | --- | --- |
| A159/26, pp. 3–4 | [10009966](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=21037) | Stantec change order of $368,215.98 for the Highland Creek study. The $412,667.50 figure describes earlier work. Keep the [2019 award](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=4747) separately. |
| A165/26, pp. 11–12 | [10045642](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=21044) | Doane Grant Thornton LLP, two-year ceiling of $171,595. This includes $30,410 subject to separate Foundation Board approval. |
| A166/26, pp. 12–13 | [10042420](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=21030) | Authority to extend the roster to March 2029 and increase its shared limit by $35,700,000 to $68,877,500, subject to annual budgets. No new supplier allocations. |
| A167/26, pp. 13–14 | [10044924](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=21060) | Dynex Construction Inc., $1,118,988.00 for Canyon Avenue. |
| A168/26, pp. 14–15 | [10045110](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=21063) | 614128 Ontario Ltd. o/a Trisan Construction, $761,536.00 for East Highland Creek. |

The [February 21, 2025 minutes, A14/25, pp. 5–6](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=18503#page=5) name four equipment vendors under a shared $28,850,000 limit with a $4,327,500 contingency. The four awards retain blank individual amounts. The [staff report](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=18417) remains the source for submissions.

The calendar supplied 123 standalone `PostMinutes` PDFs across 2019–2026, all from 2022 onward. Agendas already supplied 95. The other 28 are archived as `trca_minutes`, outside automated extraction. Calendar capture works even when no subsequent agenda links the minutes. During a TRCA backfill the [review](../../scrapers/toronto_bids/sources/trca_review.py) matches staff report URL, hash and reference, then checks the minutes URL and hash. Missing or changed minutes leave the matched recommendations without supplier awards. Cached extraction results stay intact.

Before the portal and roster review, replaying 1,040 cached documents retained 1,091 `trca_board` bids, corrected one stale solicitation title and replaced 13 award rows with eight, bringing that source to 2,396 awards. [A40/20](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=5714) records a single unsuccessful brewery submission at each of the September 2019 and February 2020 closings. Both bids retain their separate dates and non-compliant status. Neither descriptive phrase for the unnamed respondent becomes a supplier.

## Original competition notices

The December 17 archive held 260 TRCA bids&tenders notices with 253 distinct printed numbers. Of the 78 numbers also present in `trca_board`, **51 identify a single notice with a matching subject and closing date in the report**. The staff work wear notice, Albion Hills reissue, [five qualification and tender pairs plus the Category A1 roster](trca-qualification-stages.md) bring the total to **64 links** across 59 portal numbers. The [reviewed links](../../scrapers/toronto_bids/data/trca_links.toml) pin the listing URL, number, title and full deadline, Board title, known closing dates and the supporting PDF URL and SHA-256. Some titles differ between an existing archive and a fresh rebuild. Both exact forms are recorded where needed.

| Reason for leaving a number unlinked | Count | Evidence |
| --- | ---: | --- |
| Board closing missing | 15 | The [delegated awards](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=20917) illustrate why a decision or extension date cannot supply a closing date. |
| Conflicting closing dates | 5 | 10039976, 10041459, 10042359, 10042329 and 10044246. [Crawley Park](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=17970) records an initial June 19 closing and a final July 5 closing. The only archived notice was terminated. |

[Albion Hills, p. 2](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=15702#page=2) identifies tender 10039863, issued October 24 and closed November 13, 2023. [A19/24, p. 13](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=15799#page=13) approved AVERTEX. Use the [October reissue](https://trca.bidsandtenders.ca/Module/Tenders/en/Tender/Detail/d3c0a9c1-9306-433d-aa14-3fdc7bdfe6aa) for the eight bids and approval. The [August notice](https://trca.bidsandtenders.ca/Module/Tenders/en/Tender/Detail/991d8ad0-d3ce-4217-b570-09cd8f608190) closed September 22 and was terminated. In contrast, [10045110](trca-qualification-stages.md#seven-additional-qualification-tables) has distinct qualification and tender notices, each with its own set of submissions.

The Board reports distinguish the **solicitation number** from the recommended contract. The [fencing report](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=19635) identifies RFQ 10043863, October 10–27, 2025 and mentions contract 10043792. The [invasive plants report](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=19889) identifies RFP 10042179, October 2–28, 2025 and mentions contract 10040929. Both notices match on subject, issue and closing dates. Preserve the competing numbers in the original reports. Using 10040929 for the RFP would join it to the 2024 equipment roster.

For [staff work wear](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=16589), both the report and [A82/24](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=16635) print 100041036. The portal prints 10041036. The buyer, distinctive subject, March 20, 2024 issue and April 12 closing identify one notice. Preserve both references in their original sources. The report lists eight submissions. The motion awards FM Embroidery up to $268,523.91 plus taxes for the initial three years. The earlier truncated 10004103 heading and the alternate spelling in the minutes add no separate award.

The first review identified fourteen stored titles belonging to other agenda items. The cache already had the correct subjects for ten linked calls and four unlinked calls. Comparing fresh and populated builds then identified [36 more corrections](trca-titles.md). Each [unlinked correction](../../scrapers/toronto_bids/data/trca_unlinked_titles.toml) requires the reviewed PDF, call, cached title, date or explicit absence of a date, and previous database title. For [Ashbridges Bay](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=19474) and [Humber Bay](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=20472), the competition title replaces a first-lot title on fresh builds. These links cover entire competitions. Individual bid and award rows can identify a specific lot within them.

## Decisions and shared ceilings

The [roster evidence](../../scrapers/toronto_bids/data/trca_rosters.toml) and [Board decisions](../../scrapers/toronto_bids/data/trca_decisions.toml) cover the 13 competitions below. Twelve identify 60 supplier selections across their rosters. Each supplier amount stays blank because the authorized maximum applies to the arrangement. The amounts below are Canadian dollars before applicable taxes.

| Competition | Evidence and unallocated maximum |
| --- | --- |
| 10040929, equipment rentals | [A81/24](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=16635) sets $1,125,000 for five vendors. [A108/25](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=19467) adds $875,000. [A72/26](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=20458) permits a $1,600,000 extension. Neither extension selects new vendors. |
| 10041763, native seed | [Executive Committee B4/25](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=18384#page=4) recommended the roster. [A25/25](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=18503#page=13) approved $450,000 plus 10% contingency on February 21, 2025. |
| 10042141, portable toilets | [A56/26](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=20220) adds up to $133,875 and permits a $230,500 extension including contingency. The original supplier selection date remains unknown. |
| 10042692, erosion control materials | [A55/25](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=18856) sets $950,000. |
| 10042823, aggregates | [A68/25](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=19018) sets $10,400,000. |
| 10043400, temporary staffing | [A153/25](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=19726) authorizes $836,982.10 plus 10% contingency for three unnamed vendors and permits negotiations with lower-ranked proponents. Keep the [15 proposals](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=19648) and withhold the three proposed awards. |
| 10043668, 10043669 and 10043670, plumbing, electrical and mechanical services | [A18/26](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=19982) sets $205,000 for each trade. Four vendors share each arrangement. |
| 10043803, plant materials | [A53/26](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=20220) sets $5,750,000 including optional terms. |
| 10043863, fence rentals | [A148/25, p. 9](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=19726#page=9) authorizes $875,700 across two suppliers. Keep Super Save’s $479,680 and Sunbelt’s $729,750 as bids only. |
| 10042179, invasive plant management | [A9/26](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=19982) authorizes $1,035,000 across eight suppliers. |
| 10044658, sign production | [A113/26](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=20757) sets $395,000. |

[A158/23](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=15010) approved one $288,195 award to Lyncon for the Albion Hills walkway. Differences in final punctuation repeated its bid and the [Dilisado disqualification](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=15702) for the electrical upgrades. For Centennial Park, [A142/24](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=18035) and the [submission table](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=17926) both give $301,617.00. The staff narrative also says $301,617.21. [A71/26](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=20458) awards $1,479,828 for armourstone and $1,973,977 for pebbles. A space in J.C. Rock’s name had repeated the second award.

[Executive Committee B132/19](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=5426#page=39) authorizes use of Ontario’s vehicle arrangement OSS-00634452. Ontario chose the eight manufacturers and two outfitters. TRCA made no individual purchase in that motion. The [staff report](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5303), [minutes](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=5341) and full package retain the names. Rebuilding excludes those 30 duplicate or misattributed supplier awards.

For Brock South RFP 10033336, [A61/20 on page 30](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=5859#page=30) approves TACC Construction Ltd for topsoil placement. The [staff report on page 3](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5721#page=3) and [minutes on page 32](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=5859#page=32) explain the financial direction. TRCA expected $1,375,000 in tipping fee revenue from 250,000 cubic metres at $5.50 each. Both the approved selection and the ranked submissions keep blank purchase amounts. Six proposals arrived. The published ranking names only TACC Construction Ltd, Gentile Contracting Ltd and Roni Excavating Ltd. The previous sailing club heading belonged to another item.

The [Lower Don Trail and Humber Bay East review](trca-tenders.md) separates three qualification submissions from the single final Lower Don proposal and two declines. It dates the four Humber Bay approvals to the Board vote and removes five repeated contract costs from later schedules.

### Heritage restoration and legal services

[The 2021 schedule, page 21](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=12376#page=21) lists an overall cost of $400,000 for the Black Creek heritage arrangement and $1,500,000 for legal services. The six heritage recipients span multiple lines. The legal row splits Fasken Martineau DuMoulin LLP across a line break. The cached response treats the two parts as separate firms. The [schedule review](../../scrapers/toronto_bids/data/trca_costs.toml) retires these thirteen repeated entries only when all six original appointments for the corresponding procurement are present.

* **10033027.** The [staff report, pp. 2–3](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=6646#page=2) lists 15 proposals after 61 downloads. [The agenda copy, pp. 40–41](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=6721#page=40) also prints RAINFORCES LTD. The cached copy used a Cyrillic O. The application says Brook Restoration Ltd. while the selected list says Brooks Restoration. Preserve both readings and leave the applicant’s status open. [A224/20, pp. 117–118](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=6980#page=117) approved six firms on January 29, 2021. Repeated selection names supply no additional bids.
* **10033027 extension.** [B64/24](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=17968#page=3) went to the Board. [A141/24, pp. 9–10](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=18035#page=9) carried on October 25, 2024 for an additional two years ending March 2026. Its shared $650,000 limit covers all six firms. The [staff copy](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=17924) carries a later November meeting label. The vote supplies the decision date.
* **10034754.** The [report, pp. 2–3](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=6808#page=2) names ten proposers and six firms meeting the requirements. It gives an estimated $500,000 to $750,000 annually across the roster. [The committee recommendation](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=6884#page=14) preceded [A33/21, pp. 269–270](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=7020#page=269) on February 26, 2021. The staff submission list uses Gardiner Roberts LLP and Hicks Morley. The Board’s motion uses Gardener Roberts LLP and Hicks Morley LLP. Keep each source’s wording in its own role.

These two cases leave 25 proposals across the two calls and 18 unpriced supplier decisions across three votes. Neither annual count warning has been cleared. The schedule’s vendor and response counts cannot establish participation independently of the original proposal lists.

### Extensions with no individual prices

| Decision | Evidence and treatment |
| --- | --- |
| [A13/25, construction fence](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=18503#page=4) | [10040197, p. 2](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=18410#page=2) names the two lowest bidders. TRCA awarded the initial term on January 1, 2024 with a $195,500 ceiling. An undated extension raised it by $50,000. The February 21, 2025 motion added $186,500 across the same firms. The later RFQ 10043863 is a separate purchase. |
| [A179/23, portable toilets](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=15575#page=3) | [10036778, p. 2](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=15580#page=2) identifies the original three low bidders and the January 1, 2022 start of the two-year arrangement. The November 17, 2023 vote extends all three for a shared $105,662 plus $15,849 contingency. The name with a slash describes one supplier. |
| [A130/26, construction waste](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=21022#page=10) | [10042138, pp. 1–2](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=20933#page=1) names three successful proponents of the original RFQ. Its 2025–2026 service dates do not establish an approval day. The October 2, 2026 vote authorizes up to $130,000 for 2027 subject to annual budget approval. |
| [Delegated topsoil extension](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=20917#page=4) | 10042825 has three named suppliers, with no individual prices. [Page 6](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=20917#page=6) separates the $208,875 original value and $255,000 extension. July 1, 2026 through June 30, 2027 identifies the second year of supply. No precise approval day appears. |

The [appraisal report for 10036307](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=7894) lists two proponents. [A238/21, p. 160](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=8034#page=160) approved both on November 19, 2021. Leave the $300,000 joint estimate unallocated. The planning update in the same motion concerns a different competition.

### Four increases under three printed order numbers

Both [A149/25, pp. 10–11](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=19726#page=10) and [the November 2025 report, pp. 2–6](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=19636#page=2) print `RO#10032912` for Unit4 Business World and Rogers Communications. Preserve that number and distinguish the $530,000 software increase and $850,000 wireless increase by supplier and scope. The motion also adds $30,000 to Burnside’s order 10021137 and $198,000 to Thomas Solutions’ vehicle rental order 10022750. The revised ceilings include earlier spending.

For 10022750, the [original evaluation, p. 2](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5586#page=2) lists four proposals from ten downloads. [A26/20, p. 142](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=5714#page=142) awarded the three-year contract to Thomas Solutions for $765,000 plus a 10% contingency. The [annual table, p. 28](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=7129#page=28) repeats the four names. Retain those firms as bidders, with just the one award and the later increase.

### Rental equipment term and extension

The [request to delegate, p. 2](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=12025#page=2) anticipated a July decision on 10037819 with an August 1, 2022 effective date. The [delegated award table, p. 4](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=12379#page=4) gives August 9, 2022. The [extension report, pp. 2–3](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=14390#page=2) and [A66/23, pp. 5–6](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=14491#page=5) give August 1. Leave the exact original decision day blank.

The six names and $1,665,000 agreement value plus 15% contingency identify the same appointments, including the longer Matthews Equipment trading name for Herc Rentals. April 28, 2023 authorized another year through August 1, 2024 with no increase. Keep six original memberships and six renewals without per-supplier amounts. Retain the [annual schedule, p. 14](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=14222#page=14) separately. It also lists Toromont, which the six-member decision does not explain.

### Ontario’s temporary help arrangement

[Tender-6484](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=8057#page=2) lists twelve Central Region agencies selected by Ontario. The [January 14 committee minutes, pp. 28–29](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=8070#page=28) and [May 2023 report, p. 2](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=14523#page=2) repeat these firms. The documents establish no individual TRCA selection or amount.

[A266/21, January 28, 2022](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=8124#page=244) approved an additional $500,000 for 10035805 and made a further $500,000 conditional on Ontario extending the arrangement. The conditional clause prints 10003585. Keep the discrepancy in the source. The [later account of A96/23](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=19648#page=2) confirms that on May 26, 2023 the Board allowed another $1,200,000 up to $2,200,000 before tax and contingency.

The release copy had twelve $500,000 awards plus twelve unpriced awards against 10035805. Replaying the reviewed reports removes both repetitions and their unused heading. The subsequent TRCA RFP 10043400 retains fifteen proposals. [A153/25, pp. 14–15](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=19726#page=14) authorizes a roster of three without naming them.

### Electrical and mechanical proposals for 10032967

[The two-column submission table, p. 2](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5995#page=2) prints 15 proponents. The first two rows span both columns. Ainsworth Inc. and Black Creek Mechanical Ltd. each bid on both trades. The 17 evaluations cover eight electrical and nine mechanical offers. Ainsworth’s mechanical offer and Everbrite’s electrical offer failed to acknowledge Addendum 2. Ainsworth’s electrical offer qualified. Seven other evaluations have no explicit status.

[Executive resolution B54/20, pp. 23–25](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=6095#page=23) selected four contractors for each trade on September 11, 2020. Black Creek appears in both groups. The Board [received the decision under A153/20, p. 575](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=6329#page=575). Keep the Executive vote date.

The staff estimate of $400,000 depends on workload and guarantees no minimum hours. The [annual summary, p. 27](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=7129#page=27) lists seven names under that cost. Reconcile the summary only when all eight appointments match. The separate list in the [2022 summary, p. 13](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=14222#page=13) has different firms and a $225,000 cost.

### Seven 2019 construction extensions

[A16/19, pp. 3–5](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=4383#page=3) carried on February 22, 2019. The [staff table, p. 2](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=3335#page=2) and the ruled table on page 4 of the minutes give 21 original appointments under the seven January 2018 agreements. The source gives no exact award day for those appointments. Cos Shore and ATCO Structures & Logistics did not acknowledge the extension, leaving 19 appointments through December 31, 2019.

| Agreement | Service | Original firms | Continuing firms | Increase | Revised ceiling |
| --- | --- | ---: | ---: | ---: | ---: |
| 10006471 | Construction fence | 2 | 2 | $95,000 | $190,000 |
| 10006472 | Dyed diesel | 2 | 2 | $100,000 | $250,000 |
| 10006473 | Office trailers and storage | 2 | 1 | $40,000 | $110,000 |
| 10006474 | Steel road plates | 3 | 2 | $40,000 | $105,000 |
| 10006475 | Street sweeping and flusher trucks | 3 | 3 | $110,000 | $200,000 |
| 10006476 | Portable toilets | 4 | 4 | $50,000 | $130,000 |
| 10006477 | Woody debris | 5 | 5 | $50,000 | $140,000 |

The ceilings apply to the agreements before HST. Even the trailers ceiling spans two terms with different membership. The vote also authorizes a 2% unit rate increase for street sweeping and woody debris. Neither a ceiling nor a percentage provides an individual price.

The horizontal rules place Superior Disposal in both steel plates and woody debris. Miller Waste Systems Inc. and Draglam Waste belong in woody debris. The [annual revision rows, pp. 20–21](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5572#page=20) match the services, start and end dates, increase amounts and resulting ceilings. They retain original members who declined the extension. The diesel row includes a separate $65,000 change in 2018. The schedule prints Durham Power Sweeping where the motion prints Durham Power Services. The [register](../../scrapers/toronto_bids/data/trca_costs.toml) preserves the schedule text. The numbered terms use the names in the motion, without a global supplier alias.

The seven rows move from standalone shared costs to the [original authorization review](trca-annual-costs.md). That leaves 48 of the original 55 schedule positions, with 174 unpriced supplier names. A partial archive retains the schedule until all original members are accounted for.

### Seven votes matched to unnumbered minutes entries

Seven adopted items have no usable call number in the cached minutes. The [decision register](../../scrapers/toronto_bids/data/trca_decisions.toml) checks each staff PDF, minutes PDF, item position, title, date, recipient list and amount before retiring a second copy. With only the motion present, keep the named firms on the report key without assigning any shared amount. A committee recommendation alone supplies no appointment.

| Competition and staff evidence | Board decision and scope |
| --- | --- |
| [10037306, native seed](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=8631#page=2) | [A43/22, p. 5](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=9224#page=5) names two firms sharing a $450,000 maximum. Graham Turf Seeds did not meet the threshold. The later seed call has four firms and a separate limit. |
| [10038886, plant stock](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=14410#page=2) | [A65/23, p. 5](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=14491#page=5) names the same eight nurseries in order. Sheridan was disqualified. |
| [10040225, legal services](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=15744#page=2) | [A10/24, p. 8](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=15799#page=8) names six firms for February 2024 to January 2027. The motion gives the full Willms & Shier name. |
| [10042420, operated equipment](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=18417#page=1) | [A14/25, pp. 5–6](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=18503#page=5) sets a $28,850,000 limit for four firms. The staff PDF agrees. Its cached amount is $500 higher. |
| [10042522, custodial supplies](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=18298#page=2) | [A23/25, pp. 11–12](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=18503#page=11) authorizes three customer-supplier agreements through March 2028. The 2023 posting and closing dates belong to OECM’s master RFP. The subsequent TRCA selection has no disclosed bid list or closing day. |
| [10041763, native seed](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=18386#page=27) | [A25/25, p. 13](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=18503#page=13) confirms four firms. The staff report uses Ecoman while the vote prints Eco Man. The submission list gives Quality Seeds Ltd. and the selection gives Quality Seed Ltd. |
| [10043827, rental vehicles](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=20062#page=3) | [A37/26, p. 8](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=20117#page=8) lacks punctuation between two firms. The four proposals on page 2 and category lists on page 3 distinguish Thomas Solutions and Curbo. Four firms qualified for passenger vehicles, four for light-duty and three for medium-duty. Retain eleven positive evaluations and four supplier appointments. |

Replaying the December 18 release after the preceding corrections retired eight duplicate headings and 34 repeated award observations. Both original seed competitions retain their own dates. All 64 reviewed TRCA notice links survived.

### Cudmore Creek

The [change order report, pp. 1–2](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=16135) gives CSL Group Ltd.’s November 2022 low tender of **$2,390,759.45**. Removing the lookouts and footbridge reduced the scope to **$1,089,452.80**, awarded March 9, 2023 under 10035673. The CEO approved a further **$579,720.31** for the revised structures on January 11, 2024. The [March minutes, A42/24](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=16263#page=6) record receipt for information. The [2023 revision schedule, p. 5](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=16646#page=5) repeats the reduced contract cost. Its changes draw on contingency.

The [summer 2024 delegated approvals, pp. 1–3](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=16854#page=3) report a replacement tender. Read the columns separately. The description names Collaborative Structures Limited as unable to complete the work. The adjacent value column gives Pine Valley Corporation’s low bid of **$488,521.69 plus HST**. Keep this procurement under its report reference. The table supplies neither a tender number nor a closing date that establishes a match to notice 10041424. The letter agreement with the City covers funding for the project.

## Conflicting awards and submission tables

The [decision review](../../scrapers/toronto_bids/data/trca_decisions.toml) identifies 236 archived PDFs by URL, kind and SHA-256 at this step. It reconciles 312 cached items to **98 decisions and one pulled item across 92 calls**, including original approvals, amendments and delegated purchases. The [tender decisions](trca-qualification-stages.md#votes-following-tender) include an increase to the Ashbridges Bay contract and the withdrawal of Yellow Creek from the agenda. Its [replay](../../scrapers/toronto_bids/sources/trca_decisions.py) checks the exact item, raw reference, date and supplier claims before making a correction. Bids survive a missing vote. The award requires the supporting record. Unrelated items keep their original positions, which matter for references derived from the report URL.

- **Rental equipment, 10033257.** The [Board on June 26, 2020](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=6091#page=83) approved eight suppliers. The [2021 extension](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=7663#page=143) covered seven and set a shared $415,920 limit. Keep Cooper Equipment Rentals among the original eight and leave all individual prices blank.
- **Meadoway, 10009458.** The [earlier fee column](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=3193#page=2) is sorted independently of the names. The [corrected table and ranks](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=3217#page=12) give Perkins and Will $245,975 and Moriyama and Teshima $324,500. The [annual disclosure](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5571#page=39) confirms the first amount. A207/18 approves an award report. The original approval day remains unknown.
- **Unique Builders, 10042061.** The [fee table](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=18126#page=2) prints $531,228.00. The [Board](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=18215#page=7) authorizes $531,227.69. For [10040440](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=18302#page=5), Dynex bid $2,133,769.50 and the [Board approved $2,133,770.00](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=18503#page=12). An award recap alone supplies no competing bids.
- **East Don Trail, 10021137.** [A140/24](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=18035#page=8) identifies the June 26, 2020 approval of $409,040 and revises the total to $579,944. [A149/25](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=19726#page=11) adds $30,000, naming the project in place of its consultant. The published total of $609,974 differs by $30 from the sum. Preserve the approved increment and avoid summing cumulative values as new work.

Nine disputed bid tables yield 52 submissions after resolving two duplicate spellings. Of 151 conflicting bidder statuses, the documents support 58 compliant, 76 without an express finding, one [withdrawal](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=6980#page=118) and one [failed inspection](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=12872#page=4). The other 15 remain outside this status correction. Twelve concern the previously reviewed trades rosters. Three have mismatched names on different lists. The ceilings for Midome on 10020367 and Baird on 10035896 supply no bid prices.

## Bids on separate lots

The earlier key merged each firm's responses across a call. Three reports with 21 bidder rows now supply **55 submissions or disqualifications and two explicit no-bids**. All 52 prices exclude HST. Only the ten lowest bids have explicit findings that they met the requirements. The 42 other prices carry no individual compliance finding. A missing name in a particular table supplies no evidence of a decline.

| Staff tables and minutes | Observations |
| --- | --- |
| [Ashbridges Bay, pp. 3–4](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=19474#page=3) and [A127/25](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=19544#page=2) | Six firms submitted 19 prices across lots A–D. Rock to Shore won A and B at $670,892 and $390,884, Stonescape won C at $413,952 and Glenn Windrem won D at $191,856. |
| [Colonel Sam Smith Park, pp. 3–5](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=19637#page=3) and [A150/25](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=19726#page=11) | Five firms quoted four categories each. Three firms quoted identical prices on the first two. J.C. Rock and Dufferin were disqualified over bonds, with no category stated. A single $2,553,594.00 award covers all four categories. |
| [Humber Bay Park West, p. 4](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=20472#page=4) and [A71/26](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=20458#page=3) | Drain bid $1,896,720 for armourstone and declined pebbles. Miller declined armourstone and bid $2,849,300 for pebbles. Glen Windrem bid $1,798,468 on A. The non-compliance finding applies only to B, which has no price. |

Before the schedule and qualification corrections, two offline passes over 1,040 cached documents left **1,518 Board solicitations, 1,133 bid observations and 2,180 awards**. Starting with empty TRCA Board tables reproduced those counts and the initial 52 links on both passes. Two headings without a supplier result remain, 10034683 and [document 6329, item 3](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=6329).

## The two copies of the 2023 schedules

TRCA published its [procurement summary](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=16645) and [revision schedule](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=16646) a second time as [16696](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=16696) and [16697](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=16697). The two copies of each attachment have identical bytes. Earlier processing used the URL and table position as the identifier for unnumbered purchases, counting each copy independently.

The [schedule check](../../scrapers/toronto_bids/sources/trca_annual.py) keeps all four documents. It counts a position once within its pair, preserving separate purchases from the same supplier. This removes 21 repeated headings and 38 award records in the summary, plus 142 repeated headings and 142 award records in the revisions. The revision schedule includes historical contract costs. Summing the values would overstate new spending.

With the same supporting documents, the release and the upgraded copy both produced **1,355 Board solicitations, 1,133 bid observations and 2,000 award records** at this step. Reversing SQLite's unordered reads and marking each URL pending in turn preserved all result IDs. The [tests](../../scrapers/tests/test_trca_annual.py) also cover a single available copy, a partially populated archive and a changed PDF.

After [Cudmore Creek](#cudmore-creek) and the [qualification review](trca-qualification-stages.md), both copies produce 1,369 Board solicitations, 1,271 bid observations and 2,000 award records. The net increase of 138 bids comprises 141 applications and the removal of three firms disqualified at mandatory meetings from the later tenders.

The [annual cost review](trca-annual-costs.md) then checked 206 supplier entries in 102 positions against their original approvals. With the [historical decisions](trca-historical-decisions.md), [2015](trca-history-2015.md) and [2016 records](trca-history-2016.md) and [seven further qualification lists](trca-qualification-stages.md#seven-additional-qualification-tables), both replay paths produce 1,270 Board solicitations, 1,337 bids and 1,768 awards at this step.

The [review of shared costs](trca-annual-costs.md#agreements-with-one-cost-and-several-names) covers 104 positions with 452 supplier entries across 13 documents, counting identical attachments once. The [2020 revision lists](trca-annual-costs.md#supplier-lists-printed-together-in-the-2020-revisions) include 24 positions in two differently paginated documents. These include [five custodial suppliers](trca-annual-costs.md#custodial-quotations-and-extension) whose original term and extension have separate evidence. Suppliers share an agreement cost even where the extraction attached it to the first firm. Three repeated positions in the 2019 report and its meeting packet account for nine duplicate awards.

### A CreateTO procurement reported to TRCA

The [staff update, pp. 1–2](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=15739) identifies CreateTO as issuer on TRCA’s behalf. It gives both names for the Black Creek site, the MERX posting and closing dates, 15 proposals, two interviews and one successful proponent. [A15/24, p. 11](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=15799#page=11) records receipt of information on January 26, 2024. The [subsequent update, pp. 1–2](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=20685) describes the same selection and the condition on the second phase.

Keep the award under [CreateTO’s RFP#2023-016](https://www.merx.com/buildtorontotplc/solicitations/Architectural-Services-1000-Murray-Ross-Parkway/0000256775). The three TRCA reports contain no additional purchase. Checking each report against its original bytes and contract position brings the Board projection to **1,267 solicitations, 1,337 bids and 1,765 awards**. The two cached responses reporting 15 submissions still have empty bid lists. Both discrepancies stay open.

## Historical import

The independent collections identify each minute book by Laserfiche ID and SHA-256. The records give one-based PDF pages and resolutions. Replaying the 40 collections against the December 22 release brought `trca_history` to **1,824 solicitations, 10,874 bids and 1,992 awards**, including earlier historical records. A second run added zero rows. The table counts all records in each collection. Seven existing Board solicitations, including the three office contracts and the Camis contract, moved to `trca_history` in place.

| Collection | PDFs | Solicitations | Bids | Awards |
| --- | ---: | ---: | ---: | ---: |
| [1979 meetings](../../scrapers/toronto_bids/data/trca_history_1979.toml) (`trca-1979`) | 2 | 101 | 403 | 142 |
| [1980 meetings](../../scrapers/toronto_bids/data/trca_history_1980.toml) (`trca-1980`) | 5 | 62 | 270 | 82 |
| [1981 meetings](../../scrapers/toronto_bids/data/trca_history_1981.toml) (`trca-1981`) | 4 | 60 | 208 | 67 |
| [1982 meetings](../../scrapers/toronto_bids/data/trca_history_1982.toml) (`trca-1982`) | 7 | 60 | 44 | 92 |
| [1983 meetings](../../scrapers/toronto_bids/data/trca_history_1983.toml) (`trca-1983`) | 2 | 58 | 281 | 91 |
| [1984 meetings](../../scrapers/toronto_bids/data/trca_history_1984.toml) (`trca-1984`) | 1 | 60 | 391 | 82 |
| [1985 meetings](../../scrapers/toronto_bids/data/trca_history_1985.toml) (`trca-1985`) | 2 | 25 | 214 | 25 |
| [1986 meetings](../../scrapers/toronto_bids/data/trca_history_1986.toml) (`trca-1986`) | 2 | 26 | 335 | 25 |
| [1987 meetings](../../scrapers/toronto_bids/data/trca_history_1987.toml) (`trca-1987`) | 2 | 41 | 383 | 45 |
| [1988 meetings](../../scrapers/toronto_bids/data/trca_history_1988.toml) (`trca-1988`) | 4 | 51 | 542 | 47 |
| [1989 meetings](../../scrapers/toronto_bids/data/trca_history_1989.toml) (`trca-1989`) | 6 | 45 | 212 | 42 |
| [1990 meetings](../../scrapers/toronto_bids/data/trca_history_1990.toml) (`trca-1990`) | 6 | 32 | 308 | 29 |
| [1991 meetings](../../scrapers/toronto_bids/data/trca_history_1991.toml) (`trca-1991`) | 6 | 40 | 349 | 58 |
| [1992 meetings](../../scrapers/toronto_bids/data/trca_history_1992.toml) (`trca-1992`) | 4 | 25 | 314 | 45 |
| [1993 meetings](../../scrapers/toronto_bids/data/trca_history_1993.toml) (`trca-1993`) | 5 | 32 | 248 | 32 |
| [1994 meetings](../../scrapers/toronto_bids/data/trca_history_1994.toml) (`trca-1994`) | 9 | 57 | 396 | 88 |
| [1995 meetings](../../scrapers/toronto_bids/data/trca_history_1995.toml) (`trca-1995`) | 5 | 42 | 291 | 41 |
| [1996 meetings](../../scrapers/toronto_bids/data/trca_history_1996.toml) (`trca-1996`) | 3 | 51 | 282 | 46 |
| [1997 meetings](../../scrapers/toronto_bids/data/trca_history_1997.toml) (`trca-1997`) | 6 | 43 | 230 | 44 |
| [1998 meetings](../../scrapers/toronto_bids/data/trca_history_1998.toml) (`trca-1998`) | 5 | 45 | 410 | 39 |
| [1999 meetings](../../scrapers/toronto_bids/data/trca_history_1999.toml) (`trca-1999`) | 5 | 38 | 270 | 41 |
| [2000 meetings](../../scrapers/toronto_bids/data/trca_history_2000.toml) (`trca-2000`) | 6 | 41 | 188 | 38 |
| [2001 meetings](../../scrapers/toronto_bids/data/trca_history_2001.toml) (`trca-2001`) | 5 | 28 | 151 | 31 |
| [2002 meetings](../../scrapers/toronto_bids/data/trca_history_2002.toml) (`trca-2002`) | 5 | 31 | 193 | 39 |
| [2003 meetings](../../scrapers/toronto_bids/data/trca_history_2003.toml) (`trca-2003`) | 4 | 37 | 152 | 37 |
| [2004 meetings](../../scrapers/toronto_bids/data/trca_history_2004.toml) (`trca-2004`) | 6 | 67 | 268 | 66 |
| [2005 meetings](../../scrapers/toronto_bids/data/trca_history_2005.toml) (`trca-2005`) | 7 | 52 | 447 | 53 |
| [2006 meetings](../../scrapers/toronto_bids/data/trca_history_2006.toml) (`trca-2006`) | 4 | 43 | 182 | 39 |
| [2007 meetings](../../scrapers/toronto_bids/data/trca_history_2007.toml) (`trca-2007`) | 5 | 23 | 156 | 24 |
| [2008 meetings](../../scrapers/toronto_bids/data/trca_history_2008.toml) (`trca-2008`) | 4 | 37 | 197 | 40 |
| [2009 meetings](../../scrapers/toronto_bids/data/trca_history_2009.toml) (`trca-2009`) | 5 | 25 | 221 | 25 |
| [2010 meetings](../../scrapers/toronto_bids/data/trca_history_2010.toml) (`trca-2010`) | 4 | 30 | 124 | 33 |
| [2011 meetings](../../scrapers/toronto_bids/data/trca_history_2011.toml) (`trca-2011`) | 5 | 50 | 296 | 50 |
| [2012 meetings](../../scrapers/toronto_bids/data/trca_history_2012.toml) (`trca-2012`) | 4 | 49 | 270 | 45 |
| [2013 meetings](../../scrapers/toronto_bids/data/trca_history_2013.toml) (`trca-2013`) | 4 | 64 | 481 | 45 |
| [2014 meetings](../../scrapers/toronto_bids/data/trca_history_2014.toml) (`trca-2014`) | 4 | 58 | 235 | 62 |
| [2015 meetings](../../scrapers/toronto_bids/data/trca_history_2015.toml) (`trca-2015`) | 3 | 38 | 184 | 38 |
| [2016 meetings](../../scrapers/toronto_bids/data/trca_history_2016.toml) (`trca-2016`) | 4 | 51 | 210 | 42 |
| [2017 annual books](../../scrapers/toronto_bids/data/trca_history_2017.toml) (`trca-2017`) | 2 | 75 | 392 | 55 |
| [2018 meetings](../../scrapers/toronto_bids/data/trca_history.toml) (`trca`) | 12 | 27 | 115 | 22 |

### 1979 meetings

The [1979 review](trca-history-1979.md) links 82 calls with named submissions and 19 award-only procurements to the original Executive Committee minutes. Thirteen approvals fall in 1980. The later decisions supersede a rescinded gravel purchase and a deferred building award. The quotations for both remain visible.

### 1980 meetings

The [1980 review](trca-history-1980.md) covers 33 tender opening entries, 196 quotations and 41 proposals. The Milne Dam rejection and the September retender remain separate. Seven appointments lack published submissions. Later changes retain their approval dates.

### 1981 meetings

The [1981 review](trca-history-1981.md) separates the visitor centre study, the architect selection and an additional 1985 authorization. The Humber Bay West paving contract includes the $12,673 change in resolution 235. The mapping quotations and later approvals keep the two published Northway names. The missing Executive Committee minutes leave two cases open.

### 1982 meetings

The [1982 review](trca-history-1982.md) distinguishes 28 tender rows, 14 quotations and two proposals. It keeps the original Dalmar term separate from later approvals and records the index correction to the playground reference.

### 1983 meetings

The [1983 review](trca-history-1983.md) covers 237 distinct reference and bidder pairs. It separates four text prices from 269 numeric prices and eight unpriced observations. The Sonterlan Phase II work retains its original award and six separate changes. Six approvals are from 1984.

### 1984 meetings

The [1984 review](trca-history-1984.md) preserves 213 distinct bidder and reference pairs and six approvals from January 1985 filed in the same volume. It distinguishes the original construction commitments and later changes.

### 1985 meetings

The [1985 review](trca-history-1985.md) distinguishes 107 bidder and reference pairs from 214 observations, including hourly rates and separate moving charges. It preserves the irregular van price and the unpriced approval.

### 1986 meetings

The [1986 review](trca-history-1986.md) distinguishes two referrals with no recorded decision and keeps the later office furniture proposal separate from the original tender. Four observations lack prices.

### 1987 meetings

The [1987 review](trca-history-1987.md) distinguishes hourly rates and estimates, grouped stone deliveries and undated staff purchases. Five approvals omit a price.

### 1988 meetings

The [1988 review](trca-history-1988.md) separates the mislabeled four-wheel-drive truck approval from both openings. It keeps 202 equipment rental rates and distinguishes the original environmental assessment ceiling from the later increase.

### 1989 meetings

The [1989 review](trca-history-1989.md) covers tenders, consulting selections and one 1991 follow-on that cites the original 1989 motion. Keep the 35 unnamed responses to the request for information separate from the accounting systems competition and its three respondents.

### 1990 meetings

The [1990 review](trca-history-1990.md) keeps the individual shoreline tenders distinct from the shared authorization. It follows the mapping work into the 1991 decision and leaves six staff awards undated.

### 1991 meetings

The [1991 review](trca-history-1991.md) distinguishes the Domtar demolition award and later changes to the smokestack scope. The Polyresins agreement paid for demolition through the sale of equipment. The record preserves the stated terms without assigning an inferred price.

### 1992 meetings

The [1992 review](trca-history-1992.md) distinguishes prices per lift from the shared waste estimate. A single decision on stone for Kingsbury and Fishleigh supplies a combined amount for each material.

### 1993 meetings

The [1993 review](trca-history-1993.md) covers 84 equipment rates, lake and river work and a combined armour stone approval. The Don watershed votes approve the management plans and reject the extra $5,000 for meetings.

### 1994 meetings

The [1994 review](trca-history-1994.md) distinguishes 252 call and supplier pairs across 396 observations. It preserves each waste service site as its own lot and follows the engineering and landscaping engagements across later meetings. The 18 unpriced waste collection approvals share a pooled estimate.

### 1995 meetings

The [1995 review](trca-history-1995.md) keeps the two stone supply opening tables separate and records one shared authorization for ES95-20 and ES95-21. Three quoted prices retain the trailing punctuation printed in the books. Commission-based work has no approved total.

### 1996 meetings

The [1996 review](trca-history-1996.md) covers the quarry stone schedules, two Brick Works stages and four design submissions. Three quotes keep terminal punctuation outside the numeric parser. Where unrelated reports reuse ES96-16, ES96-25 or ES96-26, the separate contracts use source-page identifiers. Three approvals appear in early 1997.

### 1997 meetings

The [1997 review](trca-history-1997.md) pins the Port Union design increments to their own decisions. It also records the issued Kortright request without a bid or award, and keeps the three rejected Claireville proposals.

### 1998 meetings

The [1998 review](trca-history-1998.md) keeps the Arsenal Lands rates by line and records the two January 1999 approvals against their earlier calls. It separates the joint audit expression of interest from the annual fee proposals.

### 1999 meetings

The [1999 review](trca-history-1999.md) pairs the opening register with the Executive and Authority decisions. It records the two Coatsworth Cut dredging proposals and separates Black Creek’s contingent success fee from the initial consulting ceiling.

### 2000 meetings

The [2000 review](trca-history-2000.md) tracks 41 calls across six books. It distinguishes rental renewals in 2001 and 2002 from the first approval and separates the three Lambton phases from the subsequent change.

### 2001 meetings

The [2001 review](trca-history-2001.md) includes 17 opening tables. For the T1 link, B145/01 awards Telus the monthly rate of $2,896.20. Conflicting wording on the following page leaves Bell’s price blank.

### 2002 meetings

The [2002 review](trca-history-2002.md) traces 31 calls through the Authority and Finance Board minutes. Seven approvals came in 2003 and two have no confirmed decision date.

### 2003 meetings

The [2003 review](trca-history-2003.md) keeps 119 distinct call and supplier pairs across 152 observations. It records the separate hourly charges and follows the later vote replacing the conditional second architectural phase. The current meter comparison names manufacturers and identifies an approved model without identifying a seller.

### 2004 meetings

The [2004 review](trca-history-2004.md) covers six books. It separates submitted budgets from approved amounts, retains no-bid responses and distinguishes a documentary replacement vote from an earlier decision. The laboratory and bridge tables use the totals printed in the reports.

### 2005 meetings

The [2005 review](trca-history-2005.md) pairs tender openings with later votes, including the fleet purchases and separate waste collection locations. Keep the 144 site and service prices distinct from the 14 unpriced location decisions.

### 2006 meetings

The [2006 review](trca-history-2006.md) distinguishes the initial Port Union fence tender and its reissue under the same number. The arena review separates 15 and 11 sites. One printed price has a misplaced comma and remains available as text only.

### 2007 meetings

The [2007 review](trca-history-2007.md) uses the Tender Opening and Authority minutes to check a gap in the Executive book. It distinguishes two benefit awards with no stated ceiling and the Albion Hills Field Centre design from separate work at Tommy Thompson Park.

### 2008 meetings

The [2008 review](trca-history-2008.md) preserves the two Visitor’s Centre roof tenders separately and both disqualifications at Morningside. The half-year register gives nine approvals without an exact day.

### 2009 meetings

The [2009 review](trca-history-2009.md) covers 23 original awards and two later changes. The 19 expressions of interest concern neighbourhood retrofits. A separate Partners in Project Green report identifies the respondent selected for its communication strategy.

### 2010 meetings

The [2010 review](trca-history-2010.md) separates 99 printed prices, 23 other unpriced submissions, one unpriced disqualification and one withdrawal. The U.S. quote retains its original currency. GST-only columns leave the HST treatment open. The two increases accompany 31 original decisions.

### 2011 meetings

The [2011 review](trca-history-2011.md) distinguishes 247 prices, 33 qualification applications, 12 unpriced roster proposals and four unpriced disqualifications. Four other disqualified firms have printed prices. It keeps five changes separate from the 45 original approvals and records the HST basis for each price when the schedule mixes tax treatments.

### 2012 meetings

The [2012 review](trca-history-2012.md) covers 204 prices, 65 qualification applications and one unpriced proposal. It distinguishes 41 original decisions from four contract changes. Two changes have only annual approval evidence, so their dates remain empty.

### 2013 meetings

The [2013 review](trca-history-2013.md) includes 457 prices, 22 successful prequalification applications and two disqualifications with no price. It reconciles six Port Union prices in place and adds the approval. The last pages of the 2012 Tender Opening book contain 2013 prices, including a “No Bid” that the later table shows as zero. The import excludes the disputed rate. The cable projects and equipment schedules show multiple bids by the same firm across different lots. Keep the printed unit and lot when comparing those figures.

### 2014 meetings

The [2014 review](trca-history-2014.md) distinguishes nine prequalification applications, 208 prices, five unpriced disqualifications and 13 unpriced successful bids. It uses the 2013 tender opening for PMO13-03 and the approval summaries printed in 2015. Check the named lots and the six changes before aggregating amounts.

### 2015 meetings

The [2015 review](trca-history-2015.md) identifies 28 applications for prequalification separately from the later competitions. It also traces the campground software approval to A246/15 and the original Bolton Camp fees to A203/15. Keep the later campground procurement under 10022239 separate.

### 2016 meetings

The [2016 review](trca-history-2016.md) links six Locust Hill tender prices printed in 2016 to the 2017 decision under 10003342. Count the call once across these two collections. The bidder and the decision use different BRC names. Preserve both as printed. The 2016 import also requires the 2017 Executive Committee book to establish the undated original cost of 10000745.

### 2017 annual books

- The [Executive Committee tables](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452958&dbid=0#page=114) give 27 tenders across five Lakeview lots. The [Authority approved all five](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452956&dbid=0#page=103) on April 21. The ten later [aggregate rate sheets](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452956&dbid=0#page=228) show 65 submissions, including partial quotes omitted from the rankings. Unit rates and scores have no total price.
- [A24/17](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452956&dbid=0#page=23) names TMI and Sartor, each with no guaranteed allocation. A107–109 and A140 specify roster sizes or selection rules only. Keep their bids without assigning awards. [B62/17](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452958&dbid=0#page=296) approves NOVEXCO through Ontario’s contract. Ontario’s four submissions stay outside TRCA. Preferred and sole sources likewise have no bid rows.
- Preserve the [Brookbanks](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452956&dbid=0#page=88) malformed total as text and the [Whitburn](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452956&dbid=0#page=496) $1,593,000 offer separately from the $1,893,000 ceiling including provisional disposal. The [Humber](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452958&dbid=0#page=123) and [Newbold-Beaton](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452956&dbid=0#page=142) motions also differ from the offers. Tax basis stays blank where unspecified.
- Adopted minutes correct three meeting headers to [February 24, 2017](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452956&dbid=0#page=18), [January 5, 2018](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452956&dbid=0#page=656) and [January 26, 2018](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1625657&dbid=0#page=4). The last date also appears in the [2017 book](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452956&dbid=0#page=703). The inconsistent Guild Park and Bolton references and the conditional bridge decision remain outside the import. [Later implementation records](trca-historical-decisions.md) corroborate both conditional East Don Trail awards.

### 2018 meetings

- Count only submitted bids in each lot, including four disqualifications with no price. [Wilket Creek](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1625663&dbid=0#page=23) had ten site visitors and seven tenders. The [Rotary Peace Park tables](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1625678&dbid=0#page=58) distinguish late tenders from explicit no-bids. Four direct awards have no bid rows.
- Preserve the price basis, including [annual clothing estimates](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1625658&dbid=0#page=112) against a two-year award. Cite [Gibraltar Point submissions](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1623516&dbid=0#page=14) separately from the [Board decision](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1625703&dbid=0#page=56).
- Keep bids only for [10008142](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1625678&dbid=0#page=55) because the motion prints a different number, and for [10007978](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1625703&dbid=0#page=35) because City approval remained outstanding. The [Franklin Pond schedules](trca-historical-decisions.md#franklin-childrens-garden-and-the-meadoway) confirm implementation for 10008321.

### Earlier submissions in the 2017 and 2018 books

The [2017](../../scrapers/toronto_bids/data/trca_history_2017.toml) and [2018](../../scrapers/toronto_bids/data/trca_history.toml) imports distinguish an additional **138 named entries across 11 application processes**. Each earlier process uses the URL and first physical page naming its applicants. This keeps the tender number available for the later offers even if the report reuses it at both stages. The report URL itself has no fragment. The entries carry no price, tax basis or award. The dates on which staff received documents establish closing dates only where the report expressly calls them deadlines.

| Final contract | Earlier entries | How to read the list |
| --- | ---: | --- |
| 10003497 | 11 | [A24/17, pp. 23–24](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452956&dbid=0#page=23) names all 11 applicants and the seven selected to receive tender documents. |
| 10003762 | 11 | [A77/17, p. 139](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452956&dbid=0#page=139) reports 16 applications, 13 qualified and 11 named prequalified attendees. |
| 10004141 | 4 | [A141/17, p. 383](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452956&dbid=0#page=383) identifies four of six applicants. Two submitted tenders. |
| 10004424 | 49 | [A156/17, pp. 423–426](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452956&dbid=0#page=423) gives applicant and shortlist tables by discipline. |
| 10005809 | 4 | [A182/17, p. 503](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452956&dbid=0#page=503) identifies the four successful applicants out of five. |
| 10002482 | 5 | [B7/17, pp. 17–18](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452958&dbid=0#page=17) names five approved after the EOI review. Twenty-nine downloaded files and three submitted later proposals. |
| 10005933 and 10006438 | 15 | [B114/17, pp. 584–585](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452958&dbid=0#page=584) gives one list for both East Don phases. Nine qualified. |
| 10006369 | 15 | [B128/17, pp. 653–654](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452958&dbid=0#page=653) prints 11 mechanical and four electrical applications. The later text says nine passed while listing 13. Leave those outcomes open. |
| 10007876 | 12 | [B62/18, p. 15](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1623516&dbid=0#page=15) prints Deen and Doornekamp Costruction. The later invitation list uses Dean and Doornekamp Construction. Keep each spelling in its own context. |
| 10008321 | 8 | [A120/18, p. 36](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1625703&dbid=0#page=36) gives eight applications, five qualified, four attendees and three final bidders. |
| 10007289 | 4 | [A148/18, p. 32](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1625711&dbid=0#page=32) names four who qualified from five. The printed Friday and March 13, 2018 conflict. Leave that deadline open. Bronte’s disqualification applies to the later tender. |

RFSQ 10004424 includes 12 architectural, nine landscape, seven civil, six electrical, six mechanical and nine structural entries. Five qualified in each discipline. NAK Design Strategies submitted a landscape application but was disqualified. The [five integrated proposals](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452956&dbid=0#page=426) retain their fixed fees. A firm can appear in multiple disciplines. Each joint submission counts once per discipline.

The [Humber River mapping report](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452958&dbid=0#page=124) and two 2018 reports on [p. 24](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1625711&dbid=0#page=24) and [p. 28](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1625711&dbid=0#page=28) describe prior public prequalification. They list RFP invitees without identifying the underlying qualification calls. Those invitation lists remain outside the 138.

### Reproduce from the public PDFs

Run from `scrapers/` on a copy of the data directory. Stage each collection's preserved PDFs under `$TB_DATA_DIR/agencies/trca_history/<sha256>.pdf`. Some direct Laserfiche requests return an empty response or an HTML page. The [1983–2012 guide](trca-minute-books.md#reproduce-the-review) shows how to verify the archived editions offline.

Use `uv run --locked tb import-reviewed trca-2017` for the 2017 collection, for example. Replace `trca-2017` with the collection in the table for a different year. A single `uv run --locked tb import-reviewed trca-1983-2012` checks all 100 shared PDFs for those 30 years and imports them in one transaction. Each of the other years needs its own command.

The historical import is independent of calendar collection. It seeds a missing TRCA buyer, preserves other sources and rebuilds supplier links when it adds records.

## Administrative office at 5 Shoreham Drive

The 2017 Authority minutes identify three separate competitions. The 16 submissions include 13 published fees. The dates of openings and receipt do not establish closing dates.

| Contract and decision | Submissions and approved amounts |
| --- | --- |
| 10004404, [A83/17, May 19](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452956&dbid=0#page=152) | Five complete proposals and a disqualified submission from Future Insulation Systems. Jones Lang LaSalle received $848,630 plus HST with a separate 20% contingency. |
| 10004424, [A156/17, September 22](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452956&dbid=0#page=422) | [Five RFP teams](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452956&dbid=0#page=426) submitted fixed fees after prequalification. ZAS Architects Inc. and Bucholz McEvoy Architects Ltd. received a joint award of $3,533,860 plus HST with a separate 10% contingency. |
| 10006270, [A216/17, November 17](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452956&dbid=0#page=608) | Five firms submitted. Gillam Group and The Atlas Corporation have qualification records only. Eastern Construction Company Limited received a $180,000 pre-construction fee and 1.90% of direct construction costs, plus HST, subject to reference checks. |

The [stage two comparison](https://laserfiche.trca.ca/WebLink/ElectronicFile.aspx?docid=1452956&dbid=0#page=610) applies the three proposed markups to an assumed $53 million. Only pre-construction fees enter the dollar columns. Chandos proposed $210,000 and 2.98%, EllisDon $120,000 and 3.00%. The [strategy report](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=4394#page=2) confirms Eastern's $180,000 and supports that amount until the original decision is imported.

The [April update](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5609) and [May 2020 minutes](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=5859#page=53) repeat the decisions with dates of May 17, August 30 and November 3. The [geo-exchange report](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5469) and [February minutes](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=5559#page=5) cite A216/17 as background. Replay excludes these recaps even without the annual books.

The [2019](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5572#page=9), [2020](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=7130#page=3), [2021](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=12377#page=8) and [2022](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=14223#page=1) contract revision schedules repeat contract costs beside changes. Eight entries for these firms remain in the archived extracts. Eastern's $48,067,141 appears twice as a contract cost. [A232/19](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=5460#page=61) records permission to proceed within the $65,538,000 project budget. Neither figure establishes a new award to Eastern.

The [staff report](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=15586) identifies 10004424 for the extension carried in [A178/23 on November 17, 2023](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=15575#page=2). Its **$5,500,000 is the revised total ceiling** through December 31, 2024. Adding that amount to the original design award would double count the original fee. Replaying the 1,040 cached documents before and after the annual import preserved one extension and all three original decisions.

# Historical TTC procurement approvals

The [December 18 rehearsal and additional evidence](ttc-recovered-approvals.md) brought the local copy with the joint fuel import to **693 Board solicitations, 3,754 Board bid observations and 1,108 Board awards or amendments**. Including MERX gives 8,852 bid observations and 3,216 awards or amendments across TTC sources. The update added no portal listings. A subsequent [management expenditure review](ttc-expenditures.md) adds eight contract headings, 83 explicitly labeled order headings and 91 supplier awards outside the original 285 recommendations. The later [inline approvals, two single-source reports and streetcar competitions](ttc-authorizations.md) add 116 headings, 62 bid observations and 147 awards, including 44 [itemized supplier limits](ttc-authorizations.md#approvals-with-itemized-supplier-limits). The [Patten Building confirmation](#patten-building-m1-89) and [nine more completion certificates](ttc-completion-certificates.md) establish ten awards on existing calls. A [conditional award at Lawrence Station](ttc-completion-certificates.md#lawrence-station-y60-6) is now confirmed by the contractor’s performance and a contemporary account. The [Highway 407 Station history](ttc-completion-certificates.md#highway-407-station-a35-26) confirms one award to a Canadian partnership independently of the Spanish bid. [Five more delegated awards](ttc-completion-certificates.md#five-notices-with-site-specific-confirmation) have corroborating certificates that identify the contractor, site and work. The [contract histories and cancellation](ttc-changes.md) add a $2 million on-call contract and $18,771,550 in four increases. An independent [award schedule for early works at Finch West](#finch-west-early-works-a35-19) confirms A35-19. The [2006 and 2014 IT rosters](ttc-technology-rosters.md) add 59 named responses and 22 TTC contracts. The [direct purchases and City and provincial agreements](ttc-direct.md) add 30 headings, 28 bid observations and 56 awards or limits, including three [earlier workcar competitions](ttc-direct.md#earlier-workcar-competitions) and six [Bell Canada funding approvals](ttc-direct.md#bell-canada-funding-and-extensions). The [2016 benefit contracts](#joint-benefit-contracts-9105-16-7020) confirm two previously contingent awards. [A35-17](#tysse-completion-services-a35-17) adds three reduced-scope prices and one award. The [medical contract history](#medical-assessments) confirms three approvals on one call. The [2005 rock salt decision](#rock-salt-rfq-6619-05-3277) confirms a conditional TTC order. The [Lawrence West and Malvern votes](#lawrence-west-a45-14-and-malvern-h1-15) confirm two supplier selections on existing tenders. The [streetcar review](#streetcar-propulsion-and-refurbishment) separates the propulsion award from a cancelled rebuild. With the nine collections and joint fuel the copy has **935 TTC headings, 9,006 bid observations and 3,565 awards or amendments**. Of the headings, 83 identify purchase orders. The [Wilson Station confirmation](#wilson-station-a45-10) verifies a previously withheld outcome using an existing MERX award. Of the original 285 recommendations, 271 now have 456 newly confirmed supplier awards or amendments and one uses an existing MERX award. That gives **272 procurements with a confirmed award or amendment**, **one confirmed cancellation** and **12 wholly withheld**. The separate 2008 data-entry extension leaves both 2005 lots unresolved. The totals below record the December 17 baseline and distinguish the original 285 recommendations from the later additions.

## December 17 review

[Issue #382](https://github.com/CivicTechTO/toronto-bids/issues/382) tracks 285 historical recommendations withheld in the November decision review. The three historical reviews support **437 supplier awards across 252 of those procurements**. Two of the 252 have partially confirmed supplier lists. Another covers only the GPS prototype. At that point 33 procurements remained wholly withheld. A procurement may have multiple successful suppliers. An approved limit is distinct from the eventual expenditure.

The [December 17, 2026 public release](https://github.com/CivicTechTO/toronto-bids-data/releases/tag/latest) had 2,758 TTC listings, 461 board solicitation rows, 7,289 bids and 2,368 awards across all sources. These local rehearsals used a copy of the [same SQLite file as the City audit](issue-164-bid-coverage.md).

| Collection | Evidence | Existing procurements with new approvals | New supplier awards |
| --- | --- | ---: | ---: |
| `ttc-history` | 25 PDF minute books (2008–2013 and 2021), 55 staff reports | 55 | 83 |
| `ttc-minutes` | 79 meeting pages from 2000–2018, 169 staff reports and two follow-up PDFs | 169 | 310 |
| `ttc-confirmations` | 19 meeting pages, 28 original reports and 28 corroborating PDFs | 28 | 44 |
| All historical collections | 252 distinct staff reports | 252 | 437 |

All three imports preserve the original TTC bid references and bidder lists. Each award records the decision or corroborating record in `report_url` and its associated staff report in `staff_report_url`. Sixteen awards lack a verified decision day and retain a null `award_date`. Empty solicitation statuses become `awarded`. All 437 new rows linked to suppliers after rebuilding the supplier dimension. Repeating the imports changed zero rows. An earlier rehearsal of the two minutes collections on a copy with 355 approved awards filled missing staff links after verifying every other claim, preserved the IDs and added 38 awards. The separate [City and TTC fuel call](issue-164-bid-coverage.md#joint-fuel-call-6907-19-0145) adds one TTC solicitation, four TTC bids and one TTC award outside the 285. After the historical and fuel imports, before the current Board review, the copy had 462 Board solicitation rows, 7,293 bids and 2,806 awards. No portal records changed.

On the historical imports alone, 382 of 437 new awards have a supplier ID matching a bidder on that procurement. The other 55 have name variations. For example, the [October 2004 staff report](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2004/October-20/Other/Procurement_Authoriz1.pdf?rev=ab776b3605ef4f59afa8d6ea9aa87348&hash=F57D3BBE339D2933A69F027FE6574738) names Humberview Motors Inc. for the $505,055.85 award and lists Humberview Trucks at that price in the bid table. Both names remain as printed. The historical collections bring the totals for `ttc_board` to 2,155 bids and 625 awards.

The [current Board review](ttc-current-decisions.md) then removed duplicate and unsupported awards and recovered two in-tunnel advertising RFI responses and two cleaning bids. Across all TTC sources the resulting copy has **457 Board solicitations, 7,297 bid observations and 2,795 awards or amendments**. MERX and the Board can report the same award, so adding the amounts across sources can count a contract twice.

## Additional submissions and decisions from 2000–2024

The [review of 236 staff reports](../../scrapers/toronto_bids/data/ttc_submissions.toml) covers competitions outside the original 285. On a December 18 public copy the current collection adds **243 solicitations, 1,535 bid observations and 455 awards or amendments**. The number of portal listings stays at 2,758.

* 990 bid observations quote a price and 988 have numeric prices. The statuses cover 559 compliant, 251 non-compliant, six disqualified, four withdrawn and 89 explicit no-bids. The other 626 have no stated status. A firm may appear on several lots.
* 225 calls have an approved outcome. Of the 455 awards or amendments, 438 have numeric amounts. One combines USD and CAD and keeps both amounts as printed. The other 16 have no confirmed amount. Six calls are cancelled and 12 have no confirmed award or cancellation.
* The import checks 328 TTC PDFs, three City PDFs and 76 complete meeting pages. It uses the staff report for bids and the independent decision or later confirmation for awards. Where a meeting was deferred, it checks the original evidence as well as the subsequent decision. See the [import checks](../../scrapers/toronto_bids/sources/ttc_submissions.py) and [regression cases](../../scrapers/tests/test_ttc_submissions.py).

The [ranked proposals review](ttc-ranked-proposals.md) covers 12 of these submissions and awards across two engineering calls and one accessible taxi service. The taxi decision date stays blank because the vote delegated the award.

### How to read the results

**Submitted price and approved limit.** On [joint fuel RFQ 6902-10-3153, p. 20](https://www.toronto.ca/legdocs/mmis/2010/bd/bgrd/backgroundfile-33945.pdf#page=20), four firms responded across the City scopes. Only two quoted for TTC delivery. The [TTC table, p. 5](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2011/March-1/Reports/Procurement_Authoriz1.pdf?rev=fd2f88756f874d379e4f4594d886b755&hash=9D2696F7B67C8726FF6B37BFEB1B480F#page=5) gives $314,861,000 from Suncor and $318,754,250 from Ultramar at November 5 spot prices. The February 4 comparison reprices the same bids. The [March 1, 2011 minutes](https://www.ttc.ca/All-public-meetings/board/2011/board-meetings-mar-1) approve a $513 million limit. The City hedging roster stays outside the TTC bids.

**Separate lots and shared limits.** [Benefit plan competition 3518771019](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2023/November-22/12_PA_Benefit_Plan_Carrier_for_the_Provision_of_Employee_and_Pensioner_B.pdf?rev=f1dc1d1bab794590a2cb34923cc0845d&hash=CBC17B83107877BF7EAA0CDAC46F5504) lists 16 submissions across five categories. The [Board](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2023/November-22/2077_12_PA_Benefit_Plan_Carrier_for_the_Provision_of_Employee_and_Pensio.pdf?rev=460ab93f15264ae79af71276d6abbfe1&hash=6A0DF4936D9C62E9160ADA80D9722D41) authorizes three supplier limits. Categories A and E share one and B and C share another. TC85-1 likewise has 13 submissions and four approvals. For rock salt in 2008, the [City decisions, pp. 12–13](https://www.toronto.ca/legdocs/mmis/2008/pw/decisions/2008-09-08-pw18-dd.pdf#page=12) distinguish five district RFQs. The [TTC summary, p. 3](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2008/October-23/Reports/Supply_of_Rock_Salt_.pdf#page=3) covers three yards in two districts. Its $1.1 million authorization stays on the TTC report key.

**Revised decisions.** For Woodbine station DC9-4, staff [recommended Carillion](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2013/October-23/Reports/Procurement_Authoriz.pdf?rev=508114fd91404134b20070cebcfc849c&hash=8CDE897AB258AA9DF7F5CA578F786FEA). After a deferral, [the November 18, 2013 minutes](https://www.ttc.ca/All-public-meetings/board/2013/board-meetings-nov-18) approve Aecon for $19,682,340. P34PZ13766 similarly keeps the [April solicitation evidence](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2014/April-30/Reports/Procurement_Authorization_Sedan_MeterBased_Taxi_Service_for_.pdf?rev=74febb18a1254bd9bae1cef2f099f759&hash=BD49735A01D5E3C3992354F88D0573D8) alongside the [May 28, 2014 decision](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2014/May_28/Decisions---Supplementary_Reports/PA_Sedan_Meter_Based.pdf?rev=47218f9586324e32b6bfeb03b8e53c23&hash=FE13D43743BD0AB0D3170E50714D3C6A) approving $40 million limits each for Beck and Co-Op. [H1-15](#lawrence-west-a45-14-and-malvern-h1-15) retains its six bids with one unpriced award. The minutes name the same contractor as the recommendation but give a different amount.

**Base price, options and bonding.** The [2007 hybrid bus report](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2007/December-6/Other/Purchase_of_Forthy_F.pdf?rev=f68ebca52fbd4f9e9d27ef3942b09f2b&hash=42065D59D0FB36285E7415339C59A675) lists Daimler’s base bid of $89,299,538.95 for 130 buses. Options of $525,766.80 and bonding of $167,311.19 reconcile to the [subsequently confirmed December 6 approval](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2008/August-27/ProcurementAuthorizationAmendmentSupplyOfFortyFootLowFloorCityBusesProvisionOfBusSecurityCameraSyste.pdf?rev=13420a4b997c40c78901c1c8b0897dd5&hash=42313CBE6791437A00AD3248D2818D62) of $89,992,616.94. Two other reports independently identify the same contract C32PY08704, supplier and approval month. On the two [Wilson Yard contracts](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2014/February-24/Supplementary_Reports/Procurement-Authoriz.pdf?rev=ea079a1804814e15bef639e0559668e3&hash=1A7F5856E514847736D8E9D213C6BA12), a credit reduces $15,683,989.81 to $11,755,189.81 on A70-14 while options raise $11,324,846.44 to $24,354,732.44 on A70-18.

## Earlier bid schedules

The [18 original price schedules](ttc-schedules.md) separate configurations, phases, options and credits that had been stored together. This adds 92 bid observations without adding any bidder or changing a decision. With this final step the copy has **679 Board solicitations, 8,728 bid observations and 3,190 awards or amendments** across TTC sources. The schedules can be reviewed independently of the decision imports.

## Matching MERX notices

The [TMMIS review](../../scrapers/toronto_bids/data/ttc_tmmis_links.toml) connects eight Board records to MERX. The 2026 [contract list](https://www.toronto.ca/legdocs/mmis/2026/ttc/bgrd/backgroundfile-289561.pdf) and the [advertising report](https://www.toronto.ca/legdocs/mmis/2025/ttc/bgrd/backgroundfile-260684.pdf) give the purchasing references. For R01AD25638 the earlier request for information had two responses, while the advance contract award notice received only one. Keep only that one response on the notice. [R01AD22728](https://www.merx.com/ttc/ttcpurchasingandsales/solicitations/REQUEST-FOR-INFORMATION-IN-TUNNEL-ADVERTISING-RFI-NO-R01AD22728/0000236622) keeps the two RFI responses. [P25PN24819](https://www.merx.com/ttc/torontotransitcommission/solicitations/P25PN24819-Mobile-Data-Terminal-and-Automatic-Vehicle-Location-Solution/0000287356) matches the Wheel-Trans data terminal [report, page 2](https://www.toronto.ca/legdocs/mmis/2026/ttc/bgrd/backgroundfile-285843.pdf#page=2) by the distinctive scope, February 12, 2025 issue date and April 9 closing. The Board reference remains its original report URL.

The `ttc-history` import also links the [2019 temporary customer service call](../../scrapers/toronto_bids/data/ttc_links.toml) to [P31PE18942](https://www.merx.com/ttc/torontotransitcommission/solicitations/P31PE18942-TEMPORARY-CUSTOMER-SERVICE-ASSISTANCE/0000138986). Its five bid observations and three Board awards were already present. The parallel MERX awards corroborate those purchases. Counting both sources together would duplicate reported amounts.

The additional archive review matches 17 more MERX notices covering 90 Board bid observations and 28 awards. The [G85-381 design proposals](ttc-ranked-proposals.md#design-services) add one more link covering three bid observations and three awards. The [LED screens, Wilson Station and diesel bus records](ttc-additional-confirmations.md#three-related-merx-notices) add three more links. Twelve of the 17 are gated legacy notices. Thirteen give the purchasing number only in the title. All 17 require the exact portal title, notice URL and dates, a matching Board title and posting date, and an unchanged staff PDF. Ten also give the same closing day in the Board record. Seven lack a Board closing date. Another notice carrying the number, including a differently formatted repost, blocks a new link. A linked notice adds no bids or awards of its own.

The [later review of older MERX notices](ttc-additional-confirmations.md#older-merx-notices) adds 52 links for a total of **82 notices**, including 74 historical Board links and eight TMMIS links. The 52 new matches cover 374 Board bid observations and 103 Board awards. Existing MERX records for the same competitions contain 152 bid observations and 41 awards. Keep each source’s prices, participant labels and dates separate.

## How to check the decisions

The [PDF review](../../scrapers/toronto_bids/data/ttc_history.toml) records the exact minutes and report paths, their SHA-256 digests, the page containing each decision, and the recipients and amounts. The minutes often appear under a later meeting’s agenda. Use the date printed in the minutes. Where the existing TTC procurement uses its report URL as its identifier, retain that URL.

* [November 26, 2008, p. 13](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2008/December-17/Minutes/1903M-November_26-08.pdf?rev=949035487856477f90b24074ecec7f82#page=13) approves three $125 million allocations for TC85-3. Those allocations exhaust the $375 million ceiling.
* [February 17, 2010, p. 10](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2010/March-24/Minutes/1917M_Feb_17_2010.pdf?rev=935b8f318a274638bcf625c118bae03d#page=10) approves the $3,290,700 St. Andrew station elevator contract. The additional $1,732,500 elevator depended on resolving property issues and is excluded.
* [September 27, 2012, pp. 6–7](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2012/October-24/Minutes/Minutes_-_September_.pdf?rev=231274f65778465bb171254c08aaf873#page=6) adopts the bus cleaning report with reporting and subcontracting conditions. The [January 2013 update](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2013/January-21/Reports/Update_Bus_Servicing.pdf?rev=3cd6cd68529c41ceb30d592031b28691&hash=A35D006BF221E9A65EED242B310F5F96) confirms notices to Hallcon Corporation for $4,000,000 and Topnotch Building Maintenance Ltd. for $3,250,000. The $15.9 million allowance for six additional garages remains excluded.
* [July 24, 2013, pp. 5–6](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2013/September-25/Minutes/1961M_July_24_2013.pdf?rev=c9242beb25c041f88e9e226839217fd8#page=5) records separate carried motions approving G85-313 and G85-314. Further motions requested detailed reporting. Stantec’s $11.5 million award excludes the separate $3.5 million amendment allowance.
* [September 15, 2021, p. 8](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2021/November_29/Minutes_TTC_Board_2057_September_15_2021.pdf?rev=e573677fbaff4e5c96919d06c0cef367#page=8) records the carried motion for contract M60-88. The full minutes approve $19,221,300 including taxes for Maystar General Contractors Inc. The [individual decision](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2021/September_15/Decisions/2057_11_Duncan_Shop_Bus_Hoist_Replacement_in_Revenue_Repair_.pdf?rev=82624629b9f343a1a1b41788b278cb0c&hash=4AA19DB49F3961DE172FA73C8504EA4C) omits the amount.

For [minutes published directly on the meeting page](../../scrapers/toronto_bids/data/ttc_minutes.toml), 149 recommendations match an explicitly approved passage after normalizing typography. The other 20 decisions require the exact item heading, a reviewed passage through the vote and the agenda link to the verified staff PDF. Each review digest covers the meeting date and URL, existing references, report URLs, approved passages and supplier allocations. Page navigation can change independently. Any mismatch blocks the collection before rows are added.

* The [December 13, 2000 minutes](https://www.ttc.ca/All-public-meetings/board/2000/board-meetings-dec-13) give Mark IV Industries a $293,000 limit in item 12. Item 11 gives two brake drum suppliers a combined ceiling without individual allocations. Those two amounts stay withheld.
* The [September 22, 2003 meeting](https://www.ttc.ca/All-public-meetings/board/2003/board-meetings-sep-22) approves the two-year power cable contract P31PJ03824. The staff report’s September 17 date differs from the date of the meeting.
* The [June 13, 2007 minutes](https://www.ttc.ca/All-public-meetings/board/2007/board-meetings-jun-13) list 24 suppliers of autojobber parts. The individual allocations sum to the stated $2,633,500. The total adds no award row.
* The [April 11, 2018 minutes](https://www.ttc.ca/All-public-meetings/board/2018/board-meetings-apr-11) record approvals for items 13–17. The approval wording on this page supplies the evidence missing from the individual PDFs. The numeral in `1 DRP (Design Relief Partners)` is part of the supplier name in both the minutes and the report.

Six approved amounts retain their printed units. Two amounts expressed in millions have numeric values. The four abbreviated amounts remain text only. [Sunoco Inc.](https://www.ttc.ca/All-public-meetings/board/2001/board-meetings-feb-27) received a `$35 million` limit. [G85-246, p. 5](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2008/March-26/Minutes/MinutesFebruary27.pdf?rev=d8943afa1e6b4ef5b7652c1afad480b2#page=5) assigns `$2.5M` each to Delcan, LEA Consulting, Morrison Hershfield and Totten Sims Hubicki Associates (1997). [TC85-5, p. 10](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2009/February-18/Minutes/1905M-January_21-09.pdf?rev=322d887a92864868bc3b60c06fd0d3d3#page=10) assigns `$46 million` to P B Americas, Inc.

### Corrected rail enclosure award

The [January 31, 2007 minutes](https://www.ttc.ca/All-public-meetings/board/2007/board-meetings-jan-31) authorized $2,500,000 for Polycorp Limited and $332,000 for Iron Horse Engineering. A [follow-up report, pp. 1–4](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2007/Mar-21/Other/Supply_Of_Track_Encl.pdf?rev=2a8c49875eae4c86a186d3fc13f5c1b1&hash=3BD3DD23E64545E95FAC4D4F52278ABA) documents a currency conversion error before the orders were placed. The [March 21 decision, item i](https://www.ttc.ca/All-public-meetings/board/2007/board-meetings-mar-21) rescinds Iron Horse's authorization and awards $294,000 to International Track Systems Incorporated. The new line points to the March report and decision. Polycorp retains its January sources. Both appendices list the same five offers covering two items. They remain on the original solicitation.

The `ttc-minutes` import verifies both votes and the correction report before retiring the exact earlier authorization. A different prior amount, date or decision URL stops the import. The 310 lines above include the March replacement.

## Twenty approvals checked individually

Ten staff recommendations differ from the minutes in wording or spelling. The [November 22, 2000 vote](https://www.ttc.ca/All-public-meetings/board/2000/board-meetings-nov-22) uses “approve” where staff wrote “approves” for M31T0107. The same parties and amounts appear for F45-2, Y45-1, WT1-16, M1-66, [KONE](https://www.ttc.ca/All-public-meetings/board/2003/board-meetings-jun-18), [Family Guidance Group](https://www.ttc.ca/All-public-meetings/board/2003/board-meetings-jul-16) and the [four Sprague parts suppliers](https://www.ttc.ca/All-public-meetings/board/2004/board-meetings-jul-14). The [February 27, 2007 minutes](https://www.ttc.ca/All-public-meetings/board/2007/board-meetings-feb-27) give Yolles Partnership and Morrison Hershfield $300,000 each for G85-229. The $600,000 total adds no third award.

For subway air filters the [February 22, 2006 minutes](https://www.ttc.ca/All-public-meetings/board/2006/board-meetings-feb-22) print “Carnfil”. The [staff allocation table on page 3](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2006/February-22/Other/Purchase_Of_Subway_C.pdf?rev=03a5c11b43c64d7a999445e9c71871c6&hash=67F87BE13F79AA9951AFE3CDC235C4EE#page=3) gives Puraire Incorporated four parts at $561,000 and Camfil Farr (Canada) Incorporated one at $200,000. Both prices agree with the approved item. The awards use the table's names.

Eight more approvals needed a separate reading of the motion or prices.

* The [January 25, 2001 vote](https://www.ttc.ca/All-public-meetings/board/2001/board-meetings-jan-25) carried E3-15 by 7–2 for $4,811,000. [Maximo support](https://www.ttc.ca/All-public-meetings/board/2001/board-meetings-may-14) went to Asset Computer Personnel for $225,000.
* The [August 29, 2001 motion](https://www.ttc.ca/All-public-meetings/board/2001/board-meetings-aug-29) approved eight initial $650,000 purchase orders for P25W01762. They exhaust the $5.2 million first-year limit. Later reallocations and the remaining four years add no amounts.
* The [G85-160 vote](https://www.ttc.ca/All-public-meetings/board/2002/board-meetings-nov-20) gives two suppliers $1 million each. The [currency packaging](https://www.ttc.ca/All-public-meetings/board/2004/board-meetings-jul-14) and [lubricants](https://www.ttc.ca/All-public-meetings/board/2007/board-meetings-mar-21) votes separately price two suppliers each. [G60-210](https://www.ttc.ca/All-public-meetings/board/2012/board-meetings-dec-19) lists four $7.5 million allocations and a $30 million total.
* The [March 1, 2011 minutes](https://www.ttc.ca/All-public-meetings/board/2011/board-meetings-mar-1) record receipt of confidential information in clause 1. Clause 2 explicitly awards Intercon Security Limited a $9.6 million limit for P27PW11712.

Two later meetings adopted deferred reports by reference. The review verifies both meeting passages and assigns the later decision date.

* [December 15, 2004 item 8](https://www.ttc.ca/All-public-meetings/board/2004/board-meetings-dec-15) referred the truck purchase back to staff. [January 12, 2005 item 11](https://www.ttc.ca/All-public-meetings/board/2005/board-meetings-jan-12) approved that report by number, date and title. Its [proposal](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2004/December-15/Other/Supply_Of_Crew_Cab_P.pdf) names Humberview Trucks at $230,687.15 for five crew cab pickups including options.
* [December 15, 2010](https://www.ttc.ca/All-public-meetings/board/2010/board-meetings-dec-15) deferred WM60-1. [February 2, 2011](https://www.ttc.ca/All-public-meetings/board/2011/board-meetings-feb-2) approved the attached report. The [follow-up PDF, pp. 2 and 7](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2011/February-2/Supplementary_Reports/Follow_up_P_Low_Floo.pdf?rev=125ccc2922b04d2183a0584e638f0d21&hash=38C3CFEFE69D49EF48A776E4BBD79D88#page=7) repeats the original recommendation for EllisDon Corporation & GFL Waste and Recycling Solutions Corp. at $51,357,735.36. The meeting highlights round it to $51.4 million.

## Additional decisions and subsequent confirmations

The [reviewed records](../../scrapers/toronto_bids/data/ttc_confirmations.toml) pair each original staff report and winning bidder with separate evidence of approval or a subsequent record of an actual award. Both the original and confirming PDFs must match their archived URLs, roles and hashes. A digest also covers the exact minutes passages, dates, allocations and links. For new awards, the first listed source supplies the award link. The review rejects a duplicate under another TTC reference.

The [additional confirmation review](ttc-additional-confirmations.md) adds 11 awards, including the $7 million base contract on U85-12, six unpriced awards and four mixed-currency amounts. The GPS prototype and Union Station artwork lack verified award dates. The amended Nova order records 325 buses and excludes the 440-bus price.

### Base awards and delegated contracts

* The [May 14](https://www.ttc.ca/All-public-meetings/board/2001/board-meetings-may-14) and [July 18, 2001 votes](https://www.ttc.ca/All-public-meetings/board/2001/board-meetings-jul-18) approve $4,370,000 for Royal Laser on SH-00-Z01 and $3,470,000 for Grascan on SH-00-C6. Separate $375,000 and $694,000 amendment allowances add no awards. The [January 25, 2006 vote](https://www.ttc.ca/All-public-meetings/board/2006/board-meetings-jan-25) approves one $35 million limit for the G85-211 joint venture. The initial $7 million release sits within that ceiling.
* The [August 2002 notice](https://www.ttc.ca/All-public-meetings/board/2002/board-meetings-aug-28) names Aim Waste Management Inc. for $1,094,999.92 on B3-9. The [January 2003 vote on change B3-9-3](https://www.ttc.ca/All-public-meetings/board/2003/board-meetings-jan-24) independently confirms the contractor and remediation project. The original approval day is unknown. The increase and revised limit for the change add no award.
* The [July 2005 notice](https://www.ttc.ca/All-public-meetings/board/2005/board-meetings-jul-13) gives Torcom’s original $3,751,000 award for X1-4. The Commission subsequently approved [change 25](https://www.ttc.ca/All-public-meetings/board/2005/board-meetings-dec-16) and [change 26](https://www.ttc.ca/All-public-meetings/board/2006/board-meetings-apr-19) on that contract with Torcom. Neither change alters the recorded base amount or supplies the original decision date.
* The [2008 maintenance clothing renewal, p. 2](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2008/November-26/Reports/Supply_of_Maintenanc.pdf?rev=a84821c6d2534c839970f81dce5cfc64&hash=2DFDC3CD0A2719D631A169E0B8CCEB80#page=2) confirms contracts with all five firms on the [December 2006 notice](https://www.ttc.ca/All-public-meetings/board/2006/board-meetings-dec-13). Initial limits of $600,000, $500,000, $400,000, $300,000 and $200,000 could be reallocated. The renewal dates approval to the meeting that received the notice, so the exact delegated approval day remains unknown.
* The [October 2009 expenditure summary, pp. 1 and 3](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2009/December-16/Reports/Summary_of_Authorize.pdf?rev=32510ea964c04ad2bcf2236520c3b744&hash=1C6D17C12B683F5107244AAB1497B3E3#page=3) records $1,644,000 for Torbridge on the Keele Trestle Bridge. The [BC5-2 notice](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2009/October-29/Reports/Keele_Trestle_Bridge.pdf) gives the same amount, five bids and matching scope. The $3.2 million project provision also includes engineering and TTC work. No approval day is given.
* For W45-11 the [delegated award notice](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2019/January_10/12_Notice_of_Award_Making_Runnymede_Station_Accessible.pdf?rev=af777609633e464c9f9b800f1adf60c6&hash=C502D4DF2B0F0980CBBEDAFB184D3634) explicitly records September 27, 2018 and $13,991,660 including all taxes. A [later contractor review, p. 3](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2019/July_10/Reports/6_Russell_Carhouse_LFLRV_Sand_Silo_and_Delivery_System.pdf?rev=8b85e167457b43fda213dd424c3e25e2&hash=57E30FCDE96FCB93FE6A30A78B34B8BE#page=3) confirms Duron was performing the same contract at Runnymede Station.

### Approvals following a deferral or condition

The [April 27, 2009 motion](https://www.ttc.ca/All-public-meetings/board/2009/board-meetings-apr-27) delegated a decision on the YUS automatic train control contract. The [July change notice, pp. 1–2](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2009/July-9/Other/Notice_of_Award_-_PA.pdf#page=2) names Alstom Transportation Information and Security Inc. and records the May 1 award at **$52,056,498.59**. This supersedes the GST-inclusive CAD proposal of $50,757,369.60 on P31PV08752. The [2011 contract table, pp. 1–2](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2011/April-6/Reports/Procurement_Auth_Ame.pdf?rev=0c28025dc5994aba9feb0d4ef2a3e999&hash=EA7923ED41D4CA650FA6D107E9FFB764#page=2) repeats that original award amount and date under C31PV08752 and Alstom Transportation Canada Inc. The [2021 history, p. 3](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2021/December-8/5_Automatic_Train_Control_Lessons_Learned_and_Program_Update.pdf?rev=fc5521def78c419292db3148979f4529&hash=26924FAD58B28A31143E75435D2D2360#page=3) describes April 27 as approval, but the motion expressly deferred the award. The import excludes the separate $4,614,656 CSS change, other options and the proposal’s broader expenditure ceiling.

The [2013 change notice](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2013/September-25/Reports/Notice_of_Award_Unio.pdf?rev=8f2fe7689b1c49ba8fbd24e4d58adf62&hash=BC9B6BF42B4EFD5CC671380D9864E8B3) and [2017 settlement history, pp. 1–2](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2017/September-5/6_Contract_U2-7_Union_Station_Second_Platform_Claim.pdf?rev=fe81110282fd4aba959238487d3822e0&hash=9B2893FFD58B154B0AED4EE8350B7FEE#page=2) confirm the January 16, 2011 award of U2-7 to EllisDon for $161,550,000 including HST, after the conditional [December 2010 motion](https://www.ttc.ca/All-public-meetings/board/2010/board-meetings-dec-15). The separate $137.5 million funding agreement adds no award.

### Separate supplier decisions

In [Rockwell Meritor item 21](https://www.ttc.ca/All-public-meetings/board/2006/board-meetings-jul-19) and [Ford item 23](https://www.ttc.ca/All-public-meetings/board/2006/board-meetings-jun-21) the votes approve new contracts for New Flyer at $17,000 and Donway at $286,000, including applicable taxes. The votes also increase existing orders, which stay outside the new awards.

Three more lists are now complete. The [Lift-U vote](https://www.ttc.ca/All-public-meetings/board/2006/board-meetings-may-17) establishes Orion’s $147,000 CAD contract. The [bearings and steel wheels votes](https://www.ttc.ca/All-public-meetings/board/2007/board-meetings-apr-18) establish eight and two CAD limits respectively, including applicable taxes. Midwest and Penn quoted in USD and ZF in EUR. The full currency expressions stay in the award text and the numeric fields stay empty. The bearings minutes print “North American” where the staff report and bidder list identify DaimlerChrysler Commercial Buses North America.

Two lists remain partially covered. The [December 2007 expenditure summary, pp. 1–2](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2008/February-27/Other/Summary_of_Authorize.pdf?rev=fd94a5c5d8dd451882aff4cd61dcfc4c&hash=3AB722014FCBC632F924F821CD2AA953#page=2) independently records two approved limits for December 10, 2007 through December 9, 2010. Guillevin received $272,000 for [electric jobber parts](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2007/December-6/Other/Supply_of_Electric_J.pdf?rev=561c3af5090044f2b3d3d37e738663a7&hash=5E0C28330CE04DD9BB9E8F5547FB5825) and MCI received $247,000 for [various bus parts](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2007/December-6/Other/Supply_of_Various_Bu.pdf?rev=5a18ca3baa4845d18c02693c2303f6ef&hash=F85DC7E52FDC3D816E6C8A3A2AAE0148). Both original allocations include applicable taxes. The remaining 11 and nine recommended recipients lack approval evidence. Contract start dates do not establish the day of approval.

### Nova Bus and the first 27 articulated buses

The [September 2012 notice, p. 1](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2012/September-27/Reports/Notice_of_Award_-_Pr5.pdf?rev=06ad1d01db574432a261ef0d85222948&hash=EB96243A2F3D13410DF542C4F7336164#page=1) and [minutes, p. 10](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2012/October-24/Minutes/Minutes_-_September_.pdf?rev=231274f65778465bb171254c08aaf873#page=10) split the $25,070,000.00 authorization into **$24,392,745.00** including taxes for 27 buses and a separate allowance of up to $677,255.00 for changes, options, alternatives, tools and parts. The [March 2013 amendment, pp. 1–2](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2013/March-27/Reports/Procurement_Authoriz2.pdf?rev=195dc809883f428889fc63c148ab5fa7&hash=2FCBE392930845723F4F839258707FD1#page=2) confirms that Nova Bus, a Division of Volvo Group Canada Inc., won the initial order under C32PM12729. The award keeps the original report URL as its key. It excludes the allowance and the subsequent order for 126 more buses.

The amendment gives August 2, 2012 as the award date. The [2012 draft accounts, p. 39](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2013/May-24/Reports/DRAFT_CONSOLIDATED_F.pdf?rev=8295c9abed244bc5be6ec1a9630dab4f&hash=710F46418CA2FE4CC462F368BDFF3330#page=39) record a rounded $24.4 million for the same 27 buses and attribute approval to January 17. The [2016 draft accounts, p. 43](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2017/June-15/14_Draft_Consolidated_Financial_Statements_of_TTC_for_Year_E.pdf?rev=2157ac7bc3a54174b2c589ab4aac921f&hash=6789963E471AED997F69086952F48089#page=43) distinguish January funding from July authority to proceed. The award date remains empty.

### Three original subway contract amounts with uncertain dates

The [October 2012 schedule, p. 3](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2012/October-24/Supplementary_Reports/TYSSE_Schedule_Statu.pdf?rev=85bd5d19641d4c44983b2449f755f218&hash=56AA99BB55AE95269997006BC5231639#page=3) records awards and construction progress. Later contract histories confirm the suppliers and base amounts, with discrepancies in the dates. All three awards leave `award_date` empty.

* **A35-25, Sheppard West and the southern tunnels.** The [December 2019 history, pp. 1–2](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2019/December_12/Reports/5_Toronto-York_Spadina_Subway_Downsview_Park_Station.pdf?rev=a8d684b8de4c49a1971c7d3466a26971&hash=3B4C3BE2F57DEA859D3318796F19B0E5#page=1) records **$279,078,688.00** for Aecon Buildings, a Division of Aecon Construction Group Inc. It dates the original award to November 18, 2010 and separately gives the revised value of $318,389,055.90. The [July 2015 settlement notice, pp. 1–2](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2015/July-29/Reports/Notice-Claim_Settlement-Contract_A35-25.pdf?rev=b9a34192df7146f1ad29b9e49bcc8e26&hash=EB27A7626801806ED63D7A89CAD42E1E#page=1) gives November 25 and identifies MKA as a subcontractor. Only Aecon receives the original award.
* **A27-1, Finch West.** The [December 2012 change notice, pp. 2–3](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2012/December-19/Reports/Notice_of_Award_-_Pr.pdf?rev=928f947bb86c4a0cb11e6b31d9a79190&hash=CC3DF040955841E2FDF972DCC9F48957#page=2) records authorization on May 11, 2011 for Bondfield Construction Company Limited at **$125,630,118.00**. Its table separates the original contract from $2,051,396.11 in approved changes and up to $2,958,587.03 for change 57. The [2017 history, pp. 1–2](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2017/June-15/3_Additional_Mitigation_Measures_at_Finch_West_Station_A27_1.pdf?rev=514ab7444d9e42bea7dcce28fa8e1e3b&hash=85952050B42804BB79EE44506F8E4138#page=1) dates the award to April 20, 2011 and the schedule says June 2. The [May 11 minutes](https://www.ttc.ca/All-public-meetings/board/2011/board-meetings-may-11) omit the approval line.
* **A31-1, Steeles West.** The [notice, p. 1](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2011/October-19/Reports/TYSSE_Steeles_West_S.pdf?rev=540f96e0527b4c488b46d7c215e387a4&hash=1405332DEB505F517011EBCF34AD3D8E#page=1) and [April 2016 settlement history, p. 1](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2016/April-27/Reports/5_TYSSE_PAA-_Contract_A31-1_Steeles_West_Station_Settlement_.pdf?rev=d47a5c0a62464ef0a49f5dde776c8127&hash=14412B85AF7CA929312CEAF80EE068E6#page=1) give Walsh Construction Company Canada **$165,925,000.00**. The [tender table, p. 3](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2011/October-19/Reports/TYSSE_Steeles_West_S.pdf?rev=540f96e0527b4c488b46d7c215e387a4&hash=1405332DEB505F517011EBCF34AD3D8E#page=3) prints `$165,925.000.00` and the bid keeps that spelling. The schedule says September 2, 2011. The settlement history says September 22.

### Wilson Station A45-10

The [January 10, 2019 TTC notice, p. 1](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2019/January_10/13_Notice_of_Award_Making_Wilson_Station_Accessible.pdf?rev=79d207c53dbb42d08605e709ecd4f023&hash=F4CA2A41DBE58A57DD7F4CBDE277E882#page=1) records delegated approval on September 27, 2018 for EllisDon Civil Ltd. at **$13,413,896.65 including all taxes**. [Page 6](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2019/January_10/13_Notice_of_Award_Making_Wilson_Station_Accessible.pdf?rev=79d207c53dbb42d08605e709ecd4f023&hash=F4CA2A41DBE58A57DD7F4CBDE277E882#page=6) lists three bidders. All three prices match the [MERX bid results](https://www.merx.com/public/solicitations/817801567/abstract/bid-results) for [T11PF18870, A45-10](https://www.merx.com/ttc/torontotransitcommission/solicitations/T11PF18870-A45-10-EASIER-ACCESS-PHASE-III-WILSON-STATION/0000123180). The [MERX award](https://www.merx.com/public/solicitations/817801567/abstract/award) records EllisDon Corporation at the same amount with an award and publication date of September 28, 2018.

The [public Form 9, p. 1](https://canada.constructconnect.com/dcn/certificate-attachments/19308--2021-02-16_20-47-48A45-10-Certificate-of-Substantial-Performance-Form-9-Construction-Act.pdf#page=1) names TTC as owner and EllisDon Civil Ltd. as contractor on A45-10 at Wilson Station. It records substantial performance on December 18, 2020 and was signed February 16, 2021. This confirms the contract independently. The amount and approval date come from the TTC notice.

The [confirmation record](../../scrapers/toronto_bids/data/ttc_confirmations.toml) keeps both names and dates. It makes no claim that the two corporate names denote the same legal entity. The import verifies the original notice, certificate, existing portal listing, all three prices on both schedules and the single MERX award. It marks the original TTC heading as awarded and restores its reviewed portal link if absent. Both sets of bids and the one original award stay unchanged.

### Patten Building M1-89

The [September 18, 2008 notice, p. 1](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2008/September-18/Reports/Notice_of_Award_of_P.pdf#page=1) identifies delegated authorization for Aplus General Contractors Corp. at **$778,000.00** on M1-89, Patten Building structural rehabilitation. [Pages 2–3](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2008/September-18/Reports/Notice_of_Award_of_P.pdf#page=2) show three submissions from five invitations and list the Aplus tender at the same price. The $750,000 engineer's estimate is separate.

The [public certificate of completion](https://canada.constructconnect.com/dcn/certificates-and-notices/230AAC46-EF06-4FDA-A250-763F590C6917) prints the reference as M189. The project title, TTC ownership and exact contractor name confirm the same contract. The certificate gives March 31, 2010 for substantial performance, April 26 for signature and May 5 for publication. Neither record establishes the day of delegated approval. The award keeps a blank date, links to the certificate and retains the TTC notice as the staff report.

### Finch West early works A35-19

The [delegated notice, pp. 1–3](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2010/July-14/Reports/TYSSE_Finch_West_Roa.pdf#page=1) identifies **VARCON Construction Corporation at $12,469,413.00** for A35-19. The work extended Tangiers Road north of Finch Avenue West and relocated watermains and sewers on Keele Street in advance of station construction. The April 22, 2010 request drew three compliant tenders. The $13.3 million estimate was separate. The report bears June 10 and file 03-04-000006579.

The [major contract schedule, pp. 1–3](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2010/July-14/Reports/TYSSE_Major_Contract.pdf#page=1), prepared June 16 under 03-04-000006342, lists the Tangiers Road extension and utility work at Finch West Station among contracts already awarded. This is a separate account of the same work. It gives no supplier or contract number. It distinguishes the Finch fire hall, the Highway 407 bridge and utility work, and the future Finch West station tender. The [July 14 minutes, p. 10](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2010/August-23/Minutes/1921M_July_14_2010.pdf?rev=b40582bc916b47e0973f6125a7bfaecc#page=10) record receipt of the named award. The delegation day remains unknown, so `award_date` stays empty.

The [later expenditure summary, p. 6](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2010/December-15/Reports/Summary_of_Authorize.pdf?rev=9328e9a314644fe9bcfcb8c7d3ce249d&hash=905B0E6487518F9AB05B370AB3DAAD52#page=6) identifies separate gas and power relocations by Enbridge and Toronto Hydro. Neither covers the road extension. [Varcon’s portfolio](https://varconconstruction.com/portfolio/york-spadina-subway-extension-utilities-reconstruction/) lists subway utility work in Toronto without identifying the station or contract. Only the three TTC records of the delegated award, schedule and receipt support the import. A competing call for that scope or reference requires fresh review.

### TYSSE completion services A35-17

The [staff report, pp. 1–3](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2016/December-20/Reports/4_TYSSE_Procurement_Authorization_Contract_A35_17_Completion.pdf?rev=19ca50060aef4f569b42bcb9160cacaa&hash=D76D1F2D94EF212F9DF3949855AFFFE7#page=1) permitted a partial award. Staff removed mechanical, electrical and signage work priced by unit and recommended the remaining lump sum to Grascan Construction Ltd. The [two price columns, p. 4](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2016/December-20/Reports/4_TYSSE_Procurement_Authorization_Contract_A35_17_Completion.pdf?rev=19ca50060aef4f569b42bcb9160cacaa&hash=D76D1F2D94EF212F9DF3949855AFFFE7#page=4) show three submissions, each with a total and the component retained for award.

| Bidder | Original total | Lump sum only |
| --- | ---: | ---: |
| Grascan Construction Ltd | $20,500,082.00 | $14,745,109.13 |
| The State Group | $21,668,940.98 | $15,498,461.00 |
| Black and McDonald Limited | $20,596,526.14 | $17,212,024.68 |

The [decision](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2016/December-20/Decisions/PA_TYSSE_Completion-Services.pdf?rev=671aad2e87ec4744a306604c8751d603&hash=A66458192A99336418E2B8AA3AC1BD73#page=1) adopted the staff recommendation for **$14,745,109.13 including HST**. The [December 20, 2016 minutes, item 4 on p. 5](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2017/January-18/December_20_2016_Minutes.pdf?rev=4eb60c33388246d89d55fd197855eb8d&hash=80FE97F1A5F8002AC169631210E4D836#page=5) record approval of that precise amount. Both refer to the successful bidder without restating the name. Only the recommended company’s lump sum matches. This confirms one award to Grascan for the retained work.

The full and reduced prices are separate observations of the same three submissions. Their sum is not a price. No unit-price contract follows from these figures.

### Joint benefit contracts 9105-16-7020

The [staff report, pp. 5–8](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2016/July-11/Reports/14_PA_Benefit-_Plan_Carrier_-for_Provision_of_Employee_and_P.pdf?rev=cdc0cb564d644241860bc9affa1a3410&hash=C6A8374911B33F2A68F9B0DA56026CA1#page=5) records two respondents. Green Shield Canada passed the Category A health and dental evaluation. The Manufacturers Life Insurance Company (Manulife) did not pass the Category A threshold after interview and qualified in Category B for disability, life and accident benefits. Sun Life Financial and Great West Life declined. All five prior observations retain their IDs, statuses and blank prices.

The [July 11, 2016 Board decision, pp. 1–2](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2016/July-11/Decisions/PA_Benefit_Plan_Carrier_for_Provision_of_Benefits.pdf?rev=9e8707fb860d45adafbfa2293221fb08&hash=701ED7F588BB296D859BD5B13331A7ED#page=1) approved both TTC contracts on condition that the City and Police also contract with the carriers. The [2023 history, p. 6](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2023/November-22/12_PA_Benefit_Plan_Carrier_for_the_Provision_of_Employee_and_Pensioner_B.pdf?rev=f1dc1d1bab794590a2cb34923cc0845d&hash=CBC17B83107877BF7EAA0CDAC46F5504#page=6) identifies both TTC selections and confirms the other two employers entered agreements with the same vendors and terms. [Page 2](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2023/November-22/12_PA_Benefit_Plan_Carrier_for_the_Provision_of_Employee_and_Pensioner_B.pdf?rev=f1dc1d1bab794590a2cb34923cc0845d&hash=CBC17B83107877BF7EAA0CDAC46F5504#page=2) describes the incumbents.

The awards use the TTC approval day. The initial terms ran from January 1, 2017 through December 31, 2021. The tax-inclusive figures of $15,141,000 and $23,786,000 are projected expenses. Neither becomes an award value or bid. The optional years and the later five-category competition 3518771019 remain separate.

### Streetcar propulsion and refurbishment

Two Canadian Light Rail Vehicle (CLRV) procurements had different outcomes.

**Propulsion controls.** The [September 2005 report, pp. 2–4](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2005/September-21/Other/DesignSupplyOfC.pdf?rev=e12beecdb5584352aa62397a5b590001&hash=D2797B377FF854A46007231A9FB8AAFF#page=2) names four initial proponents, identifies Siemens Canada Limited as the lowest compliant bidder and records the July 28 authorization to cancel and negotiate. [City clause 19, p. 5](https://www.toronto.ca/legdocs/2005/agendas/council/cc050928/pof8rpt/cl019.pdf#page=5) gives the March 17, 2005 close and the sole compliant bidder’s **$8,784,000** quote for two prototypes. The four original whole-offer prices stay blank. The separate prototype amount cannot be added to the later options.

* Siemens offered $26,146,639.20 and $28,147,073.40 for 102 units. [Item 9 on September 21](https://www.ttc.ca/All-public-meetings/board/2005/board-meetings-sep-21) names Siemens and makes the $29,650,000 limit conditional on City financing. The limit includes $3.5 million for parts, options and changes. [Council’s adoption as amended, pp. 1–2](https://www.toronto.ca/legdocs/2005/agendas/council/cc050928/pof8rpt/cl019.pdf#page=1) covers project CTT050 for 102 sets of three major vehicle systems. The project funding covers more than propulsion.
* The [April 2006 contract update, p. 3](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2006/April-19/Other/Contract_Cost-Guaran.pdf?rev=1ac2990c87b84347808ef54abb0759b8&hash=0A9F80EB99DBD4D7BE30F1B8E58B61BE#page=3) confirms an **October 26, 2005** award for 100 base and two spare units, including the prototypes. The table prints **$26,146,639**. This matches Option 1 to the dollar. The bid retains its cents. Neither the higher option nor the separate optional quantities enter awards.
* The [2016 history, p. 3](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2016/March-23/Reports/Overhaulof30CanadianLightRailVehiclesCLRVandMaint.pdf?rev=12a21a615eb84bf8beea8209e67bfb4f&hash=6A84A443778854F131C05FE22540D3EC#page=3) records the decision to stop the program while in prototyping in 2007. It does not give a Siemens cancellation date, deliveries or spending. The row records the historical award.

**Rebuild P32PD06771.** [Item 10 on October 25, 2006](https://www.ttc.ca/All-public-meetings/board/2006/board-meetings-oct-25) identifies a proposal submitted by Bombardier Inc., Bombardier Transportation for refurbishment of 100 vehicles. The amended authorization was $41,983,432 CAD. The [May 2007 summary, p. 6](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2007/May-8/Other/Summary_Of_Authorize.pdf?rev=10a120d11bbf42158088656aaf027846&hash=F3E7B0E816D6DEEEC09995221B35A5FE#page=6) records cancellation of that exact proposal after the decision to purchase low-floor streetcars. Its $45 million figure is an estimate. The call remains cancelled with one unpriced proposal, no award and no inferred cancellation day.

### Medical assessments

The [April 2005 report, p. 2](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2005/April-6/Other/Services_For_Pre-Pla.pdf?rev=8bccbdd634164faeb7bc55cb08abc931&hash=D0C33199A0304D9732D7782E81881D9B#page=2) identifies six responses to the November 2003 request. [Appendix A, p. 4](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2005/April-6/Other/Services_For_Pre-Pla.pdf?rev=8bccbdd634164faeb7bc55cb08abc931&hash=D0C33199A0304D9732D7782E81881D9B#page=4) has four complete columns of three-year prices. It cuts off the fifth bidder's name and omits the sixth column. Only the four complete responses enter the review. The MDS Executive Health Services total of **$342,000** comprises $114,000 for year one and $228,000 for the optional two years.

| Approval | Increase in authority | Evidence |
| --- | ---: | --- |
| Staff, February 2004 | $125,000 | One-year limit as reported. The source describes $114,000 plus 10% contingency. The printed limit is $400 below that calculation. |
| Staff, day unknown | $30,000 | Interim extension through April 30, 2005. The [performance report, p. 3](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2005/April-6/Other/Services_For_Pre-Pla.pdf?rev=8bccbdd634164faeb7bc55cb08abc931&hash=D0C33199A0304D9732D7782E81881D9B#page=3) records 591 assessments in the first year. |
| [Commission, April 6, 2005, item 58](https://www.ttc.ca/All-public-meetings/board/2005/board-meetings-apr-6) | $352,000 | Option exercised for May 1, 2005 through April 30, 2007. The report explains the $250,000 allowance and $102,000 for additional assessments. |

The three approvals reconcile to **$507,000**. This ceiling does not produce another award. The first two cite the 2005 report as their retrospective source. The original approval memos and exact dates are unavailable. The third cites the report and the vote.

### Rock salt RFQ 6619-05-3277

[Item 4 of the September 21, 2005 TTC meeting](https://www.ttc.ca/All-public-meetings/board/2005/board-meetings-sep-21) authorized **$748,000** for Canadian Salt Company Limited from October 15, 2005 to April 30, 2008, subject to Council approval of the named three-winter procurement. The date is the TTC vote. The separate motion to study ways to reduce salt use also carried.

* The [TTC report, pp. 1–2](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2005/September-21/Other/Supply_Of_Rock_Salt_.pdf?rev=430a15f18b4e4b5a9c935ac5a77225c4&hash=4CC65D08291B5AD4CCFA60DFA3112157#page=1) identifies one quotation and four unnamed no-bids. The TTC limit includes a 10% weather allowance. [Appendix A, p. 4](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2005/September-21/Other/Supply_Of_Rock_Salt_.pdf?rev=430a15f18b4e4b5a9c935ac5a77225c4&hash=4CC65D08291B5AD4CCFA60DFA3112157#page=4) gives **$679,500** across two districts and three winters. The existing bid retains this total and the original staff URL as its key.
* [Policy and Finance Report 8, clause 29, pp. 1–3](https://www.toronto.ca/legdocs/2005/agendas/council/cc050928/pof8rpt/cl029.pdf#page=1) confirms that Council adopted the exact report without amendment at the September 28–30 meeting. Page 2 gives a July 25, 2005 RFQ closing date and names the same supplier. The **$38,143,804.19** authorized for the City includes all charges and applicable taxes. This is separate from the TTC ceiling. The import adds no City award.

### Lawrence West A45-14 and Malvern H1-15

For Lawrence West, the [staff report, pp. 1–3](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2012/November-21/Reports/Procurement_Authoriz1.pdf?rev=4821aeb77c3c4070ab36f7f066d582c6&hash=609B36AFB3A0C0DF2683156B5DEC9997#page=1) identifies two lower bids with errors and recommends **Buttcon Limited at $5,921,200.00** for the elevator and associated accessibility work. [Item 4(a) on November 21, 2012](https://www.ttc.ca/All-public-meetings/board/2012/board-meetings-nov-21) records two carried motions. The first requests a policy review for bids containing errors. The second adopts A45-14 as amended. The meeting highlights expressly name Buttcon for this elevator and round the award to $5.9 million. The [follow-up register, p. 11](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2012/December-19/Reports/Outstanding_Items_Co.pdf?rev=180537a7037443978dfbad629dc6e71b&hash=0D349CFC2B3F4C4EF642C061E101F874#page=11) identifies A45-14 and the policy referral. Neither option for bus platform or bridge work is included. The Commission [approved the minutes of meeting 1953 on December 19](https://www.ttc.ca/All-public-meetings/board/2012/board-meetings-dec-19).

For Malvern, the [staff recommendation, p. 1](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2013/January-21/Reports/Procurement_Authoriz.pdf?rev=0fada4b679d844b18ea874a92f44072e&hash=2AE6BB14D5A9B884A2F1E17D581148B5#page=1) and [six bids, p. 3](https://cdn.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Public-Meetings/Board/2013/January-21/Reports/Procurement_Authoriz.pdf?rev=0fada4b679d844b18ea874a92f44072e&hash=2AE6BB14D5A9B884A2F1E17D581148B5#page=3) give **$2,836,300.00** for Matheson Constructors. Page 2 explains why R-Chad's lower bid was passed over. The [January 21, 2013 vote](https://www.ttc.ca/All-public-meetings/board/2013/board-meetings-jan-21) approves H1-15 for Matheson at **$2,386,300.00**. Both the recommendation and motion include all taxes. The [February 25 meeting](https://www.ttc.ca/All-public-meetings/board/2013/board-meetings-feb-25) approves the minutes of meeting 1955. No correction reconciles the amounts. The award retains the vote date, supplier and a blank price. The bid retains the appendix price.

The checks use the inline minutes for both votes and subsequent approvals. The two linked PDFs titled for meetings 1953 and 1955 contain different meetings.

## The 12 recommendations wholly withheld

The [individual source register](ttc-remaining-recommendations.md) identifies each notice, its disposition and the evidence required to confirm it. The 12 calls retain 79 bid observations, including four recorded non-responses.

| Reason | Count | References or short titles |
| --- | ---: | --- |
| Delegation or receipt without sufficient independent confirmation | 10 | A35-5, P11PW02763, F7-12, data entry, industrial computers, 1500 MCM cable, A85-95, G85-294, A65-33, LED screens |
| Deferred or no recorded outcome | 2 | [Application software services](https://www.ttc.ca/All-public-meetings/board/2005/board-meetings-jan-12), [uniform suits](https://www.ttc.ca/All-public-meetings/board/2007/board-meetings-dec-6) |

Later records resolve only part of several other cases.

* The [Kipling certificate](https://canada.constructconnect.com/dcn/certificates-and-notices/DA127D70-6FCA-4CD6-9578-81066F23EB72) names Empire Paving on F7-16, Phase II. The outstanding notice concerns F7-12, Phase I.
* The [2008 Uptown extension](ttc-changes.md#data-entry-recruiting-services) approves more funding under a title that does not identify the earlier data-entry lot.

## Rehearse on a copy

Run from `scrapers/`. For the original three collections each procurement needs its original TTC solicitation, staff report and at least one bid linked to that report. A repeat import restores missing awards created by the review. It cannot reconstruct missing bidders. The importer runs offline and reads PDFs under `agencies/ttc_history/documents/<sha256>.pdf`. The confirmations import additionally checks the named winning bidders against the original report. For [A35-26](ttc-completion-certificates.md#highway-407-station-a35-26), the import requires the original three offers, two TTC contract histories and a completion certificate. It keeps the executing partnership distinct from every bidder. For A45-10 it requires the existing MERX evidence and verifies the supporting Form 9 by SHA-256 in the same directory. For M1-89 and [nine further contracts](ttc-completion-certificates.md) the importer checks each completion page under `pages/<sha256>.html` against its archived hash, URL, contract, parties and dates. The [site and scope checks](ttc-completion-certificates.md#five-notices-with-site-specific-confirmation) verify five certificates without contract numbers. Lawrence Station also requires a [construction report](ttc-completion-certificates.md#lawrence-station-y60-6) under the same hashed HTML convention. These records stay outside the Board archive table. Both collections using inline minutes read the held `pages/<archive>.html` or a freshly staged `pages/YYYY-MM-DD.html` and check the meeting date in the page title. Each collection can run independently. The additional `ttc-submissions` collection verifies complete HTML snapshots by digest and requires the archived PDF rows, including the joint fuel report. It reads the 2005 [streetcar](#streetcar-propulsion-and-refurbishment) and [rock salt](#rock-salt-rfq-6619-05-3277) clauses directly from the hash-checked PDFs with Poppler. These pre-TMMIS decisions stay outside the TTC Board archive table. It can create new procurements. The December 18 update also verifies later contract histories against their archived page text and upgrades one complete supplemental price schedule. The [ttc-changes collection](ttc-changes.md) checks the original and replacement calls before marking the original tender as cancelled. It checks both [on-call approval tables and decisions](ttc-changes.md#on-call-miscellaneous-services-c13sb17600) and verifies all nine PDFs and three HTML pages by hash. Re-run the supplier build or export after the imports.

```sh
export TB_DATA_DIR="$(mktemp -d)"
cp /path/to/bids.sqlite "$TB_DATA_DIR/bids.sqlite"
```

The following staging example uses the original public links. To reuse local copies, set `TTC_ARCHIVE` to the directory containing the original `documents/` and `pages/` folders. Pass only the collections you want to stage. A changed or unavailable source requires a new review.

```sh
uv run python - ttc-history ttc-minutes ttc-confirmations ttc-submissions ttc-schedules ttc-expenditures ttc-authorizations ttc-changes ttc-direct <<'PY'
import hashlib, os, pathlib, sqlite3, sys, time, urllib.request
from toronto_bids.sources import ttc_authorizations, ttc_changes, ttc_confirmations, ttc_direct, ttc_expenditures, ttc_minutes, ttc_review, ttc_schedules, ttc_submissions

base = pathlib.Path(os.environ["TB_DATA_DIR"]).resolve()
root = base / "agencies/ttc_history"
archive = pathlib.Path(os.environ.get("TTC_ARCHIVE", root))

confirmations = ttc_confirmations.confirmations()
certificates = {
    url for url, _, kind in ttc_confirmations.documents(confirmations)
    if kind == "ttc_certificate"
}
certificates.update(url for url, _, _ in ttc_confirmations.certificates(confirmations))
certificates.update(url for url, _, _ in ttc_confirmations.articles(confirmations))

def stage(url, name, digest=None, dated=None):
    source = archive / name
    dest = root / name
    if source.is_file():
        body = source.read_bytes()
    else:
        clauses = {ttc_submissions.SALT_CLAUSE, ttc_submissions.CLRV_CLAUSE}
        if (url not in clauses and url not in certificates and
                not url.startswith((ttc_review.BOARD, ttc_minutes.ARCHIVE, "https://www.toronto.ca/legdocs/mmis/"))):
            raise ValueError(url)
        time.sleep(5.2)
        with urllib.request.urlopen(url, timeout=30) as response:
            body = response.read()
        if dated:
            dest = root / "pages" / (dated + ".html")
    if digest and hashlib.sha256(body).hexdigest() != digest:
        raise ValueError(f"Unexpected source content at {url}")
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(body)

if "ttc-direct" in sys.argv:
    for url, sha, kind in ttc_direct.documents(ttc_direct.reports()):
        stage(url, f"pages/{sha}.html" if kind == "inline" else f"documents/{sha}.pdf", sha)
if "ttc-changes" in sys.argv:
    for url, sha, kind in ttc_changes.documents(ttc_changes.reports()):
        stage(url, f"pages/{sha}.html" if kind == "inline" else f"documents/{sha}.pdf", sha)
if "ttc-authorizations" in sys.argv:
    for url, sha, kind in ttc_authorizations.documents(ttc_authorizations.reports()):
        stage(url, f"pages/{sha}.html" if kind == "inline" else f"documents/{sha}.pdf", sha)
if "ttc-expenditures" in sys.argv:
    for url, sha, _ in ttc_expenditures.documents(ttc_expenditures.reports()):
        stage(url, f"documents/{sha}.pdf", sha)
if "ttc-schedules" in sys.argv:
    for record in ttc_schedules.reports():
        sha = record["sha256"]
        stage(record["url"], f"documents/{sha}.pdf", sha)
if "ttc-submissions" in sys.argv:
    for url, sha, kind in ttc_submissions.documents(ttc_submissions.reports()):
        stage(url, f"pages/{sha}.html" if kind == "inline" else f"documents/{sha}.pdf", sha)
if "ttc-history" in sys.argv:
    for url, sha, _ in ttc_review.documents(ttc_review.meetings()):
        stage(url, f"documents/{sha}.pdf", sha)
if "ttc-confirmations" in sys.argv:
    review = confirmations
    for url, filename, digest in ttc_confirmations.certificates(review):
        stage(url, filename, digest)
    for url, filename, digest in ttc_confirmations.articles(review):
        stage(url, filename, digest)
    for url, sha, _ in ttc_confirmations.documents(review):
        stage(url, f"documents/{sha}.pdf", sha)
    for url, sha, date in ttc_confirmations.pages(review):
        stage(url, f"pages/{sha}.html", dated=date)
if "ttc-minutes" in sys.argv:
    with sqlite3.connect((base / "bids.sqlite").as_uri() + "?mode=ro", uri=True) as db:
        for date, record in ttc_minutes.meetings().items():
            stage(ttc_minutes.ARCHIVE + record["page"], f"pages/{record['archive']}.html", dated=date)
            documents = [(sha, "ttc_board") for sha in record["reports"]]
            documents.extend((item["attachment"], "ttc_archive_document")
                             for item in record.get("items", []) if "attachment" in item)
            documents.extend((item["sha256"], "ttc_archive_document")
                             for item in record.get("corrections", []))
            for sha, kind in documents:
                (url,), = db.execute(
                    "SELECT url FROM background_pdf WHERE kind=? AND sha256=?", (kind, sha)
                )
                stage(url, f"documents/{sha}.pdf", sha)
PY
uv run tb import-reviewed ttc-history
uv run tb import-reviewed ttc-minutes
uv run tb import-reviewed ttc-confirmations
uv run tb import-reviewed ttc-submissions
uv run tb import-reviewed ttc-schedules
uv run tb import-reviewed ttc-expenditures
uv run tb import-reviewed ttc-authorizations
uv run tb import-reviewed ttc-changes
uv run tb import-reviewed ttc-direct
```

# Toronto Pan Am Sports Centre procurement results

Toronto Pan Am Sports Centre Inc. (TPASC) reported **two external auditor RFQs and three approved terms for Welch LLP**. The City published the reports with its annual shareholder materials. These procurements sit outside the 47 TPASC notices in the [MERX review](createto-tpasc.md#toronto-pan-am-sports-centre). All 47 still need results from the publisher.

## External auditor

| RFQ | Board action | Fiscal years | Evidence |
| --- | --- | --- | --- |
| 2014 | Engaged Welch LLP on November 10, 2014 | 2014–2018 | [Appointment of auditor, p. 4](https://www.toronto.ca/legdocs/mmis/2015/ex/bgrd/backgroundfile-81552.pdf#page=4) identifies the quotation process and Audit Committee oversight. |
| 2014 | Exercised the five-year option on March 14, 2019 | 2019–2023 | [Shareholder report, pp. 3–4](https://www.toronto.ca/legdocs/mmis/2019/ex/bgrd/backgroundfile-134809.pdf#page=4) ties the option to the original RFQ. |
| 2024 | Approved a further five-year extension after another RFQ. Exact Board date unknown. | 2024–2028 | [2024 overview, p. 2](https://www.toronto.ca/legdocs/mmis/2025/ex/bgrd/backgroundfile-257050.pdf#page=2) and [2025 overview, p. 2](https://www.toronto.ca/legdocs/mmis/2026/ex/bgrd/backgroundfile-289440.pdf#page=2) describe the same decision. |

TPASC distinguishes the Board’s multi-year procurement decisions from annual shareholder appointments. For example, [City Council’s July 2024 resolution](https://secure.toronto.ca/council/agenda-item.do?item=2024.EX16.26) reappointed the auditors until the next annual meeting or succession. [Council acted again in July 2025](https://secure.toronto.ca/council/agenda-item.do?item=2025.EX25.27). The [July 2026 reappointment](https://secure.toronto.ca/council/agenda-item.do?item=2026.EX33.22) leaves fees to the directors. These resolutions supply no date for the 2024 Board decision. The March dates in section 6 of the two overviews concern approval of financial statements.

The [reviewed import](../../scrapers/toronto_bids/sources/tpasc_review.py) uses the first report page identifying each RFQ as its reference. The reports give no printed solicitation numbers, posting or closing dates, named submissions or fees. The award lines use the lot field to distinguish the three terms. All amounts remain empty. The import checks the City PDF digests, existing document records and conflicting agency facts before writing. Replaying the same evidence preserves the rows and their supplier links.

## A 2023 parking award and the proposed replacement

The [March 24, 2026 TPASC Board minutes, pp. 5–6](https://www.toronto.ca/legdocs/mmis/2026/ex/bgrd/backgroundfile-289439.pdf#page=6) report a **2023 parking management system award to LocoMobi World**. The original five-year term was scheduled from November 1, 2023 through October 31, 2028. Page 5 identifies the Planning Committee, whose update continues on page 6 under item III. [Council item EX33.22](https://secure.toronto.ca/council/agenda-item.do?item=2026.EX33.22) identifies these minutes as Attachment 1b.

The committee instructed management to proceed with early termination and a new RFP. The **$38,750** is the penalty in that recommendation. The minutes do not establish a payment, actual termination date, original award price, exact award day, printed call number or replacement contractor. Preserve the original term as scheduled. Use the March minutes URL with `#page=6` as the historical reference, record the printed supplier spelling, and leave the price, decision day, portal link and bids empty.

| Public listing | Evidence and limits |
| --- | --- |
| [0000217577, printed 02/09/2022](https://www.merx.com/torontopanamsportscentre/solicitations/PARKING-MANAGEMENT-SYSTEM/0000217577) | The RFP requested one-time delivery in March–June 2022, with reuse and complete replacement options. It closed February 18, 2022. No number connects this to the 2023 contract. |
| [0000318504, printed TPASCRFP01-parking system](https://www.merx.com/torontopanamsportscentre/solicitations/TPASCRFP01-Parking-Management-System/0000318504) | Published March 25, 2026, one day after the committee update was reported to the Board. The new call covers installation, upgrades and integration. It closed April 22 and requested delivery on May 22. The timing supports a follow-up inquiry. The notice supplies no result. |

For [#378](https://github.com/CivicTechTO/toronto-bids/issues/378), seek the executed 2023 agreement and its procurement identifier, any termination record and the replacement decision separately. Avoid inferring the award date from the effective date.

## Food and beverage agreement

The [2014 annual report, printed p. 16](https://tpasc.ca/sites/default/files/resources/tpasc_f14_annual_report_final.pdf#page=17) says TPASC signed an agreement with Aramark as its food and beverage agency of record. Record one agreement with the printed name and that page as the reference. The report identifies the first operating year. It gives no precise signing date, price, term, bid list or procurement number.

The [City licence register](https://open.toronto.ca/dataset/municipal-licensing-and-standards-business-licences-and-permits/) lists ARAMARK CANADA LTD at 875 Morningside Ave under B71-4428327. October 29, 2014 and May 3, 2017 are licence dates. They do not establish the agreement dates or signatory. TPASC also identifies Team Aquatics as a tenant. The [retail fixtures RFP](https://www.merx.com/public/supplier/interception/view-notice/879553951) still lacks an identified contractor.

## Replay on a working copy

The five [City PDFs](../../scrapers/toronto_bids/sources/tpasc_review.py) are listed in `REPORTS` by URL and SHA-256. Store each verified PDF at `$TB_DATA_DIR/agencies/tpasc/<sha256>.pdf`. From `scrapers/`, run `uv run --locked tb import-reviewed tpasc`. On a December 22 release copy the first run added three procurements and four award terms. A copy with the two auditor RFQs already loaded gained just the parking procurement and its award. Neither repeat wrote any rows. All 47 MERX listings remained unchanged.

For the food and beverage agreement add the annual report to the same folder. The five City PDFs can still be reviewed independently. After the first import of the annual report, every replay checks that file too.

```sh
curl --fail --location --output "$TB_DATA_DIR/agencies/tpasc/9a98e85e2c11bdd51e8e64402e1491ac7b531c38a7de79ea81a8d110669f8322.pdf" \
  'https://tpasc.ca/sites/default/files/resources/tpasc_f14_annual_report_final.pdf'
uv run --locked tb import-reviewed tpasc
```

On a December 22 release copy, importing all six PDFs together and adding the annual report to a copy with the earlier review produced identical exports for TPASC procurement counts. Both had four procurements, five unpriced award or agreement entries, zero bids and the original 47 MERX listings. Both repeat runs added zero rows.

## MERX results still needed

On December 17, 2026, we matched all 47 listing URLs, MERX IDs, printed references, titles, dates and statuses across the public release and the review database. For 33 notices, all 983 successful archived public detail responses matched the issuer, references, title and dates and advertised no result tabs. A December 22 recheck of 1,058 successful detail responses for the same 33 notices still found no result tabs. The cleaning and paving notices from 2018 and 2021 show amended closing dates. The other 14 records retain only public listing metadata. A closed listing alone leaves the decision unknown.

We replayed the public pages offline on a December 22 release copy. The [MERX receipt](../agencies.md) showed 25 recent notices with `no_result_tabs`. The full listing search returned 47 IDs. With detail capture enabled, the same 47 IDs split into 33 with `no_result_tabs` and 14 with `access_required`. No gated page was requested. A resumed backfill reused 38 pages and rechecked the first page of each of four sections. The notice IDs and states matched exactly. All three scopes left `bidder_disclosure_complete` false and added no bids or awards.

| Notice | Public evidence | What remains unverified |
| --- | --- | --- |
| [Cleaning, 0000239348](https://www.merx.com/torontopanamsportscentre/solicitations/CLEANING-SERVICES-SUPPLIES/0000239348) | [ION Facility Services Inc.](https://ionfs.ca/making-a-splash/) announced a new TPASC janitorial contract on March 30, 2023. Its May 15 start matches the RFP. [Security](https://www.merx.com/torontopanamsportscentre/solicitations/SECURITY-SERVICES/0000239937) and [waste removal](https://www.merx.com/torontopanamsportscentre/solicitations/WASTE-RECYCLING-REMOVAL/0000240448) share that start date. | ION gives no RFP number. Ask TPASC to confirm the contracting entity and the award against printed reference `1/16/2023`. The [cleaning budget, p. 2](https://www.toronto.ca/legdocs/mmis/2024/ex/bgrd/backgroundfile-247105.pdf#page=2) covers a fiscal year. |
| [LED retrofit, 0000263056](https://www.merx.com/torontopanamsportscentre/solicitations/LED-Sport-Lighting-Retrofit-Project/0000263056) | [Musco](https://www.musco.com/project/toronto-pan-am-sports-centre/) reports that TPASC selected its lighting in a 2024 public tender. The pool and field house scope matches. [TPASC, p. 12](https://www.toronto.ca/legdocs/mmis/2025/ex/bgrd/backgroundfile-257056.pdf#page=12) confirms the September 7 unveiling in the competition pool. | Musco gives no reference or legal prime contractor. TPASC’s [capital request, item 1](https://www.toronto.ca/legdocs/mmis/2024/ex/bgrd/backgroundfile-247106.pdf#page=1) gives a $1,675,000 budget. The contract price remains unknown. |
| [Clinic qualifications, 0000257068](https://www.merx.com/torontopanamsportscentre/solicitations/SPORTS-INJURY-CLINIC-BUSINESS-OPPORTUNITY-REQUEST-FOR-QUALIFICATIONS/0000257068) | [TPASC, p. 11](https://www.toronto.ca/legdocs/mmis/2025/ex/bgrd/backgroundfile-257056.pdf#page=11) confirms Athlete’s Care opened in December 2024. The [operating budget, p. 1](https://www.toronto.ca/legdocs/mmis/2024/ex/bgrd/backgroundfile-247105.pdf#page=1) treats the clinic as revenue. | The RFQ describes a multiphase process. Ask for qualification results and any later operating agreement separately. |
| [Competition pool deck, 0000242120](https://www.merx.com/torontopanamsportscentre/solicitations/Swimming-Pool-Deck-Regrouting/0000242120) | The [2024 dive pool RFP](https://www.merx.com/torontopanamsportscentre/solicitations/Dive-Pool-Tile-Grout-Projects-RFP/0000264497) confirms the adjoining competition pool deck was regrouted in 2023. | It gives no contractor, bids or price. Preserve the two projects separately. |

The [2014 report, printed p. 15](https://tpasc.ca/sites/default/files/resources/tpasc_f14_annual_report_final.pdf#page=16) assigns cleaning, security, grounds and snow, waste, pest control and mechanical maintenance to Building Operations. This identifies a department for seven of the [14 legacy notices](merx-publication-gaps.md#toronto-pan-am-sports-centre-14), including both grounds cycles. The [expense statement, printed p. 10](https://tpasc.ca/sites/default/files/resources/tpasc_f14_annual_report_final.pdf#page=11) combines contracted services. It cannot establish a price per call.

The [2023 annual report, p. 3](https://tpasc.ca/sites/default/files/resources/web_2023_tpasc_annual_report.pdf#page=3) records completion of Fitness Centre and Field House work in December. The [flooring](https://www.merx.com/torontopanamsportscentre/solicitations/2023-Fitness-Center-Re-Flooring-RFP/0000248954), [curtains](https://www.merx.com/torontopanamsportscentre/solicitations/Field-House-Curtains-Replacement-Project/0000250706), [cardio](https://www.merx.com/torontopanamsportscentre/solicitations/Fitness-Centre-Cardio-Equipment-Order/0000256350) and [strength](https://www.merx.com/torontopanamsportscentre/solicitations/Fitness-Centre-Strength-Equipment-Order/0000256298) calls still need individual decisions. Keep the two equipment references separate.

### Budget decisions and contract records

The Board approved the 2024 capital budget on December 19, 2023. Its $1,675,000 LED lighting provision and $549,000 dive pool tiling provision predate MERX postings 0000263056 and 0000264497 by 34 and 56 days respectively. Keep both as budget figures. The separate $226,000 provision covers pool mechanical maintenance. [Budget approval, page 3](https://www.toronto.ca/legdocs/mmis/2024/ex/bgrd/backgroundfile-247100.pdf#page=3) · [2024 capital request, items 1, 10 and 14](https://www.toronto.ca/legdocs/mmis/2024/ex/bgrd/backgroundfile-247106.pdf#page=1)

The Board approved the 2023 capital budget on December 5, 2022. Its $545,800 pool maintenance and restoration provision predates both the competition pool deck notice 0000242120 and the filter notice 0000242102 by 81 days. Both opened on February 24, 2023 and closed on different dates. The grouped budget supplies no price for either call. [Budget approval, page 3](https://www.toronto.ca/legdocs/mmis/2023/ex/bgrd/backgroundfile-237869.pdf#page=3) · [2023 capital request, item 9](https://www.toronto.ca/legdocs/mmis/2023/ex/bgrd/backgroundfile-237877.pdf#page=1)

TPASC's by-law assigns custody of corporate documents to its Secretary unless the Board designates another custodian. The Treasurer arranges the accounting records. A public contract index or purchase-order extract could connect the project to the named supplier and accepted price. The by-law also allows the Board to designate signing officers, so missing public minutes leave the decision open. [By-law No. 1, sections 2.1, 5.3 and 5.4](https://www.toronto.ca/legdocs/mmis/2014/ex/bgrd/backgroundfile-67378.pdf#page=10)

For a publisher export, pair each MERX ID and URL with the printed solicitation number, title and dates. Preserve leading zeros and literal references such as `09/20/20234` on the 2023 cardio equipment notice. Request any cancellation or reissue, the public submission register and prices by lot, and the decision record with legal recipient, award date, approved amount and term. For the two audit RFQs, request the original references, evaluated quotes and the 2024 Board decision separately. Exclude personal contacts, signatures and account data.

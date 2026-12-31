# The Atmospheric Fund’s quarterly procurement disclosures

December 22, 2026 · [Issue #376](https://github.com/CivicTechTO/toronto-bids/issues/376)

The Fund names selected providers and contract limits in the procurement tables of its unaudited financial reports. Six reports support **23 observations across 22 procurement records**. One row expands a previous engagement. The five reports covering January 2025 through September 2026 have 22 rows. The sixth documents an earlier solar design contract.

The [2024 procurement policy, section 5.2](https://taf.ca/custom/uploads/2025/03/TAF-Procurement-Policy_2024.pdf#page=2) describes the quarterly reporting requirement. [The October 2026 review](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-290697.pdf#page=1) dates the earlier policy to February 2024. Later reviews should check the [November 2026 policy](https://taf.ca/custom/uploads/2026/11/Procurement-Policy_Approved-Nov-2026.pdf) and subsequent finance reports. The six schedules establish only the rows they contain.

## Reproduce the imports

Run from `scrapers/` on a working copy. Both commands work offline. Use the unchanged publisher files and preserve their hashes.

1. Save each report in [the report register](../../scrapers/toronto_bids/sources/taf_review.py) as `$TB_DATA_DIR/agencies/taf/<sha256>.pdf`. Run `uv run tb import-reviewed taf`. This verifies six original files and checks for conflicting rows. A first import adds 22 agency records and 23 awards or changes. It leaves the portal untouched.
2. For the separate document import, start with the exact Bonfire listings and [publisher manifest](../../scrapers/toronto_bids/data/bonfire_publishers.json). Put each file under `$TB_DATA_DIR/agencies/bonfire/publisher/<sha256>/<publisher filename>`. Use the final path segment of `source_url` as the filename. Run `uv run tb import-reviewed bonfire-files`. All file links must match the manifest and the exact archived listing. Existing, unchanged registrations are safe to replay. The [individual archive command](../bonfire-listings.md#attach-a-public-publisher-file) also supports partial collections.

The [publisher imports](../bonfire-listings.md#reuse-verified-publisher-pdfs) include 14 TAF solicitation files for 13 references, five addenda, one Q&A and five supporting PDFs for the Social Contracting Guide. Both versions of 2025-TAF-04 survive. These are original public publisher copies. No file in this set is a Bonfire award notification.

## How to read the records

The schedules omit tender numbers, exact award dates and unsuccessful submissions. `source='taf_review'` keeps the records separate from any later browser observations. The source PDF, page and one-based procurement row identify each record. Continue numbering across pages. The expansion references the original plan and cites its own report. The two building groups are separate financial observations. The `lot` field records the process and tax basis. The title describes the scope.

`award_amount` preserves each “Up to” expression. It is a ceiling before applicable taxes. The numeric field remains empty so downstream sums do not treat a limit as actual spend. TAF gives no winning bid prices or precise award dates in these tables. The first page establishes the reporting period when the running footer repeats a previous quarter.

[2024.TA8.8, page 2](https://www.toronto.ca/legdocs/mmis/2024/ta/bgrd/backgroundfile-250276.pdf#page=2) records an invitational RFP for Dunsky Energy + Climate Advisors, up to $109,450 plus applicable taxes, to design a local solar and storage program. The subsequent delivery contract concerns a different procurement. [The next report](https://www.toronto.ca/legdocs/mmis/2025/ta/bgrd/backgroundfile-253067.pdf#page=2) records no significant procurements for Q4 2024.

| Item | Period | Report date | Public procurement table | Rows |
|---|---|---|---|---:|
| [2025.TA11.8](https://secure.toronto.ca/council/report.do?meeting=2025.TA11&type=minutes) | January to March 2025 | 2025-07-04 | [257152 p. 2](https://www.toronto.ca/legdocs/mmis/2025/ta/bgrd/backgroundfile-257152.pdf#page=2) | 1 |
| [2025.TA12.6](https://secure.toronto.ca/council/report.do?meeting=2025.TA12&type=minutes) | April to September 2025 | 2025-11-07 | [259910 p. 2](https://www.toronto.ca/legdocs/mmis/2025/ta/bgrd/backgroundfile-259910.pdf#page=2) | 7 |
| [2026.TA13.4](https://secure.toronto.ca/council/report.do?meeting=2026.TA13&type=agenda) | October to December 2025 | 2026-01-30 | [284265 p. 2](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-284265.pdf#page=2) | 6 |
| [2026.TA15.3](https://secure.toronto.ca/council/report.do?meeting=2026.TA15&type=minutes) | January to March 2026 | 2026-06-26 | [288976 p. 2](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-288976.pdf#page=2) | 3 |
| [2026.TA16.4](https://secure.toronto.ca/council/report.do?meeting=2026.TA16&type=minutes) | April to September 2026 | 2026-10-20 | [290745 pp. 2–3](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-290745.pdf#page=2) | 5 |

## Comparing the eight notices flagged for awards

The independent match uses published scope, timing and contract terms. The schedules do not print the Bonfire IDs. The table below documents the comparison without assigning inferred portal links to the financial rows. The additional provider for 2025-TAF-05 accounts for nine selections across eight scopes.

| Original notice and closing date | Finance page and row | Selected provider | Printed limit | Scope connecting the sources |
|---|---|---|---|---|
| [2025-TAF-01](https://taf.ca/custom/uploads/2025/02/RFP-Creative-Services.pdf), Mar 24 2025 | [259910 p. 2 r2](https://www.toronto.ca/legdocs/mmis/2025/ta/bgrd/backgroundfile-259910.pdf#page=2) | Hypenotic | `Up to $ 286,400` | Three years of creative, web and content services on demand. |
| [2025-TAF-02](https://taf.ca/custom/uploads/2025/03/Development-of-a-Public-EV-Charging-Action-Plan.pdf), May 5 2025 | [259910 p. 2 r3](https://www.toronto.ca/legdocs/mmis/2025/ta/bgrd/backgroundfile-259910.pdf#page=2) | 6893449 Canada Inc. (Dunsky Energy + Climate Advisors) | `Up to 132,604` | Public EV charging plan for Toronto, including stakeholder and business model work. |
| [2025-TAF-03](https://taf.ca/custom/uploads/2025/04/RFP-Grant-Writing-Services.pdf), Apr 28 2025 | [259910 p. 2 r4](https://www.toronto.ca/legdocs/mmis/2025/ta/bgrd/backgroundfile-259910.pdf#page=2) | iPlume Writing Inc. | `Up to $50,000` | Two years of grant writing for TAF’s own fundraising. |
| [2025-TAF-04](https://taf.ca/custom/uploads/2025/06/RFP-Government-Relations-Support-1.pdf), Jul 2 2025 | [259910 p. 2 r6](https://www.toronto.ca/legdocs/mmis/2025/ta/bgrd/backgroundfile-259910.pdf#page=2) | Counsel Public Affairs | `Up to $ 80,000` | One year of strategic government relations and advocacy support. |
| [2025-TAF-05](https://taf.ca/custom/uploads/2025/05/RFP-EV-ready-MURBs-Electrical-Engg-Firms.pdf), Jun 11 2025 | [259910 p. 2 r7](https://www.toronto.ca/legdocs/mmis/2025/ta/bgrd/backgroundfile-259910.pdf#page=2) | H.H. Angus and Associates Limited | `Up to $ 106,500` | Feasibility assessment and detailed EV-ready electrical design in nine GTHA multifamily buildings. |
| [2025-TAF-05](https://taf.ca/custom/uploads/2025/05/RFP-EV-ready-MURBs-Electrical-Engg-Firms.pdf), Jun 11 2025 | [284265 p. 2 r4](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-284265.pdf#page=2) | Murbly - Consulting Services | `Up to $40,000` | Same scope in two GTHA multifamily buildings. |
| [2025-TAF-06](https://taf.ca/custom/uploads/2025/06/RFP-EV-Charging-System-supply-and-management-in-GTHA-multi-family-buildings.pdf), Jul 23 2025 | [288976 p. 2 r1](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-288976.pdf#page=2) | Elocity Technologies Inc. | `Up to $769,055` | Supply and operate Level 2 charging infrastructure in up to eleven buildings, with expansion possible. |
| [2025-TAF-07](https://taf.ca/custom/uploads/2025/08/RFP-Solar-and-Storage.pdf), Sep 19 2025 | [284265 p. 2 r5](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-284265.pdf#page=2) | Glean Sustainability Inc. | `Up to $1,300,391` | Three years of GTHA homeowner support, installer coordination and reporting for solar and storage. |
| [25Pr02](https://taf.ca/custom/uploads/2025/10/RFP-Social-Contracting-Guide-for-Construction-and-Retrofits.pdf), Oct 29 2025 | [284265 p. 2 r2](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-284265.pdf#page=2) | Buy Social Canada CCC Ltd. | `Up to $63,025` | Research and produce the social contracting guide for construction and retrofits. |

The original ceilings total CAD 2,827,975 when the printed 132,604 is read as CAD. [The charging plan’s pricing instructions, p. 37](https://taf.ca/custom/uploads/2025/03/Development-of-a-Public-EV-Charging-Action-Plan.pdf#page=37) require CAD and separate HST. The eight rows with a printed dollar sign alone total CAD 2,695,371.

[Q1 2026, p. 2, row 3](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-288976.pdf#page=2) describes additional services from the original public charging plan supplier for non-municipal land in Toronto. The non-competitive limit of $52,408.50 stays separate from the original selection. Dunsky’s early design assignment and its $20,000 EV retrofit support assignment are separate again.

[The November CEO report, p. 4](https://www.toronto.ca/legdocs/mmis/2025/ta/bgrd/backgroundfile-261359.pdf#page=4) confirms both the charging plan and the selection of two engineering providers. [The engineering RFP, p. 25](https://taf.ca/custom/uploads/2025/05/RFP-EV-ready-MURBs-Electrical-Engg-Firms.pdf#page=25) allows multiple firms across eleven buildings. The two financial reports account for nine and two buildings. [The government relations RFP, p. 25](https://taf.ca/custom/uploads/2025/06/RFP-Government-Relations-Support-1.pdf#page=25) gives the same one-year term and $80,000 limit as the finance table.

TAF reports four qualifying solar proposals without identifying the other three bidders. The [program presentation, p. 11](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-286272.pdf#page=11) uses Glean Energy. The award preserves Glean Sustainability Inc. as printed in the schedule. For creative services, [the 2025 carbon inventory](https://carbon.taf.ca/2025) corroborates Hypenotic. The spelling in [the annual report, p. 18](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-264725.pdf#page=18) differs.

## Twelve more schedule rows, January 2025 through September 2026

| Source and ordinal | Selected provider | Printed value | Procurement and rationale |
|---|---|---|---|
| [257152 p. 2 r1](https://www.toronto.ca/legdocs/mmis/2025/ta/bgrd/backgroundfile-257152.pdf#page=2) | Dunsky Energy + Climate Advisors | `Up to $20,000 plus applicable taxes` | Extra technical support from the existing supplier on EV-ready retrofits in multifamily buildings. Distinct from the subsequent public charging plan. |
| [259910 p. 2 r1](https://www.toronto.ca/legdocs/mmis/2025/ta/bgrd/backgroundfile-259910.pdf#page=2) | Building Up | `Up to $150,000` | Construction services with employment opportunities, technical reasons. |
| [259910 p. 2 r5](https://www.toronto.ca/legdocs/mmis/2025/ta/bgrd/backgroundfile-259910.pdf#page=2) | JSC SAF Tehnika | `Up to $ 120,000` | Indoor environmental quality monitoring devices, cloud and technical support over two years, technical reasons. |
| [284265 p. 2 r1](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-284265.pdf#page=2) | QEA Tech Inc. | `Up to $100,000` | Two years of building envelope energy audits, 3D models and customer portal, technical reasons. |
| [284265 p. 2 r3](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-284265.pdf#page=2) | Énska Advisors Ltd. | `Up to $150,000` | Deep retrofit development and CCDC 30 preparation for an Indigenous community under a third-party vendor requirement. |
| [284265 p. 2 r6](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-284265.pdf#page=2) | Euna Solutions Inc. | `Up to $38,840` | Three-year procurement platform service, additional work by the original supplier. |
| [288976 p. 2 r2](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-288976.pdf#page=2) | Rathco Eng Limited | `Up to $47,500` | Thermal storage retrofit feasibility study, urgent circumstances. |
| [290745 p. 2 r1](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-290745.pdf#page=2) | SmartyGrants | `Up to $45,000` | Grants software platform, competitive RFP. See the cancellation conflict below. |
| [290745 p. 2 r2](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-290745.pdf#page=2) | Énska Advisors Ltd. | `Up to $30,000` | Integrated Project Delivery facilitation and procurement support on a deep retrofit. Expertise, project knowledge and timing. No direct reference to the earlier contract. |
| [290745 p. 3 r3](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-290745.pdf#page=3) | Purpose Building | `Up to $454,050.` | Right-sizing pilot for domestic hot water heat pumps, expertise and timing. |
| [290745 p. 3 r4](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-290745.pdf#page=3) | Canadian Viewpoint | `Up to $120,000` | Resident recruitment and survey work on retrofits, invitational quotation. |
| [290745 p. 3 r5](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-290745.pdf#page=3) | OPEN Technologies. | `Up to $118,750` | Virtual decarbonization plans for multifamily properties, interoperability and timing. |

## Nine other listings

Six closed and three were cancelled. All nine explicitly lacked a public award flag in the December 22 release. [TAF’s provider roster](https://retrofits.taf.ca/service-providers) describes qualifications. The [April 2026 CEO report, p. 4](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-286210.pdf#page=4) describes the role of these lists. No individual award or price follows from roster membership. Dates below are submission deadlines.

| Reference | Status and bid closing date | Evidence and limit |
|---|---|---|
| [24Pr01](https://taf.ca/custom/uploads/2025/06/RFSQ-Enhanced-Reserve-Fund-Studies-ERFS.pdf) | Closed, Jul 7 2025 | Enhanced reserve fund study. [RFSQ p. 15](https://taf.ca/custom/uploads/2025/06/RFSQ-Enhanced-Reserve-Fund-Studies-ERFS.pdf#page=15) describes the limits of prequalification. The [October roster](https://taf.ca/custom/uploads/2025/10/ERFS-Roster_Oct25.pdf) and [November roster](https://taf.ca/custom/uploads/2025/11/ERFS-Roster_Nov25.pdf) list nine providers, as does the live page. The PDFs use “Synergy Engineers” where the live list uses “Synergy Partners”. Retain version-specific labels. |
| [24Pr02](https://taf.ca/custom/uploads/2025/10/RFSQ-Engineering-Feasibility-Study-Requirements.pdf) | Closed, Nov 24 2025 | Engineering feasibility study services. The live list identifies ten approved engineering firms. |
| [25Pr01](https://taf.ca/custom/uploads/2025/06/RFSQ-Prefabricated-Overcladding-Panels.pdf) | Closed, Sep 17 2025 | Prefabricated overcladding panels. The live list shows three pre-assembled and four pre-engineered systems across six suppliers. [TAF’s earlier announcement](https://taf.ca/demand-for-prefabricated-overcladding-is-here-supply-is-catching-up/) identifies the original three products. [The annual report, p. 10](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-264725.pdf#page=10) describes four additions. The current roster alone cannot date an individual selection. |
| [2025-TAF-08](https://taf.ca/custom/uploads/2025/08/RFP-EDI-Survey-and-Reporting.pdf) | Cancelled, Sep 19 2025 | EDI survey and reporting. Canadian Viewpoint’s invitational purchase concerns resident research for retrofits. A different scope and process give no basis for linking it. |
| [2025-TAF-09](https://taf.ca/custom/uploads/2025/12/RFSQ_Electrical-Contractors_EV-Ready-MURBS.pdf) | Closed, Jan 23 2026 | Electrical contractor qualification. The [April 2026 CEO report, p. 2](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-286210.pdf#page=2) confirms a shortlist without naming its members. Elocity’s charging service and the two engineering procurements are separate. |
| 2026-RFSQ-01 | Closed, Feb 20 2026 | Measurement and verification for deep retrofits. The live roster identifies six providers, with no submission amounts. |
| 2026-RFP-03 | Cancelled, Apr 29 2026 | Grants lifecycle management. [March committee minutes, p. 2](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-286207.pdf#page=2) refer to an active software RFP. [October committee minutes, p. 2](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-290679.pdf#page=2) describe procurement and implementation updates. [Finance p. 2](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-290745.pdf#page=2) confirms a competitive SmartyGrants selection, without an identifier or explanation of cancellation. Preserve the standalone award and the cancellation separately. |
| 2026-RFQ-10 | Closed, Sep 9 2026 | [CEO report dated October 20, p. 2](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-290671.pdf#page=2) confirms competitive selection of a managed IT provider. No supplier or amount appears there. The latest finance table ends September 30. Review the next report for this scope. |
| 2026-RFP-14 | Cancelled, Nov 20 2026 | Reconciliation advice. The Énska procurements concern retrofit development and facilitation and both predate this closing date. |

## Sixteen prequalification observations

Save the six files in `ROSTERS` from [the same register](../../scrapers/toronto_bids/sources/taf_review.py) under `$TB_DATA_DIR/agencies/taf/<sha256>.pdf`. Run `uv run tb import-reviewed taf-rosters`. The three qualification processes have no award status or portal link. Each published result is an unpriced `agency_bid` with `source='taf_rosters'` and `result_stage='Prequalification passed'`. No record identifies a project-specific bidder or fixes a submission price.

* The [first published study roster](https://taf.ca/custom/uploads/2025/10/ERFS-Roster-1.pdf#page=1) expressly attributes the nine consultants to a completed qualification. The two later PDF versions listed above corroborate the same nine firms. The records preserve Synergy Engineers as printed. The live directory now says Synergy Partners. [The solicitation, p. 24](https://taf.ca/custom/uploads/2025/06/RFSQ-Enhanced-Reserve-Fund-Studies-ERFS.pdf#page=24) allows additions, so the list alone cannot establish the full applicant pool.
* [The first panel results, section 3.3](https://taf.ca/custom/uploads/2024/11/TAF_WSP-Prefabricated-Overcladding-Solutions-for-Deep-Retrofits.pdf#page=15) list three products after the April 2024 competition. Two products came from Quantum Passivhaus. Each has its own product name in `lot`.
* [The January 2026 CEO report, p. 4](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-284307.pdf#page=4) lists seven products after the second round. Removing the three earlier products yields four additions, matching [the annual report, p. 10](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-264725.pdf#page=10). These are Primewall, SEED Panels, ENNVELOP and the UnitiWall High Performance Wall System. The second roster prints Toketree Passive Homes. The [live roster](https://retrofits.taf.ca/service-providers) spells it Tooketree. The four attributions to the second round rely on this comparison.

The reports identify the processes by scope and period. They do not identify the Bonfire call number. The engineering and measurement lists may have changed since the respective calls. They remain outside the import.

## Outstanding evidence

[The guide’s cover](https://taf.ca/custom/uploads/2026/06/SocialContractingGuide_ConstructionRetrofits-WorkBook-Final.pdf#page=1) credits Buy Social Canada. The 2025 year-end report independently names Buy Social Canada CCC Ltd. with a $63,025 limit. Preserve the blank date and value observed in the Bonfire spot-check. [25Pr02](https://taf.bonfirehub.ca/opportunities/97473) still needs a verified original award notification PDF and authorized browser receipt. Until then the financial record remains the source for the contract limit.

[Appendix A §D.3, page 25](https://taf.ca/custom/uploads/2025/10/RFP-Social-Contracting-Guide-for-Construction-and-Retrofits.pdf#page=25) calls for a guide and supporting templates. The [publisher’s guide page](https://taf.ca/publications/social-contracting-guide/) links the named workbook and the following tools. Their contents also appear inside the workbook. The four standalone PDFs accompany the named deliverable. They do not independently name a selected supplier.

| TAF file | Physical pages in the [guide](https://taf.ca/custom/uploads/2026/06/SocialContractingGuide_ConstructionRetrofits-WorkBook-Final.pdf) |
| --- | --- |
| [Phase 1 survey](https://taf.ca/custom/uploads/2026/06/SocialContractingGuide-Phase1-Survey.pdf) | 18–20 |
| [Phase 1 directory](https://taf.ca/custom/uploads/2026/06/SocialContractingGuide-Phase1-Directory.pdf) | 21 |
| [Phase 2 checklist](https://taf.ca/custom/uploads/2026/06/SocialContractingGuide-Phase2-Checklist.pdf) | 28 |
| [Phase 3 survey](https://taf.ca/custom/uploads/2026/06/SocialContractingGuide-Phase3-Survey.pdf) | 35 |

The [CEO report, pp. 4 and 6](https://www.toronto.ca/legdocs/mmis/2026/ta/bgrd/backgroundfile-290671.pdf#page=4) links the guide and records its distribution. The five public files use `kind='supporting'` on 25Pr02. The spreadsheet shown on page 34 is outside the PDF import. None of the five carries the call number, records an award date or proves that a Bonfire visit succeeded.

# Waterfront Toronto competition submissions

The [#385](https://github.com/CivicTechTO/toronto-bids/issues/385) review and [December 22 follow-up](#ookwemin-minising-block-a) found **53 unpriced submission records**. Fourteen link directly to three qualification notices. Another 39 link to 12 entries in the [monthly awards ledger](https://www.waterfrontoronto.ca/opportunities/procurement/awarded-contracts). These comprise 15 final designs, five initial public art proposals, seven public art qualification records, six selected pilot technologies, two shortlisted photography proposals and four selected art applications or proposals. The import preserves the ledger and the Bonfire notices. The `result_stage` field distinguishes the stages.

The [read-only City consulting comparison](waterfront-consulting.md) separates 190 expenditure entries from the monthly award ledger. It produces no additional bid or award records.

## Design competitions

| Ledger reference | Final submissions | Supporting evidence |
| --- | --- | --- |
| `2019-03#2` | Five teams for York Street Park | [Canadian Competitions Catalogue, competition 520](https://www.ccc.umontreal.ca/fiche_concours.php?cId=520&lang=en) |
| `2020-05#2` | Five teams for Rees Street Park | [Canadian Competitions Catalogue, competition 530](https://ccc.umontreal.ca/fiche_concours.php?cId=530&lang=en) |
| `2024-01#2` | Five lead firms for Keating Channel Pedestrian Bridge | [Waterfront Toronto’s presentation materials](https://www.waterfrontoronto.ca/news/tell-us-what-you-think-of-keating-channel-pedestrian-bridge-design-competition-proposals) |

Waterfront Toronto’s [2018 results report, page 2](https://www.waterfrontoronto.ca/sites/default/files/connect/waterfront/10a726d7-e943-42ad-9395-e7bebdcd1a61/final-winning-designs-announced-for-waterfront-parks-design-competition-oct-9-2018.pdf#page=2) confirms the exhibition of all ten park designs. The Université de Montréal archive lists the competitors and links their projects. Each team stays together as one submission, using the archive’s spelling. Individual team members, jurors and earlier qualification responses do not generate separate bids.

The bridge [RFQ #2023-12](https://waterfrontoronto.bonfirehub.ca/opportunities/66605) attracted [13 qualification responses](https://www.waterfrontoronto.ca/news/shortlisted-proponents-keating-channel-pedestrian-bridge). Five teams later presented design proposals on September 28, 2023, as documented in the [public engagement summary, page 7](https://www.waterfrontoronto.ca/sites/default/files/2024-05/Keating%20Channel%20Pedestrian%20Bridge%20Design%20Competition%20-%20Public%20Engagement%20Summary%20-%20May%20to%20October%202023%20-%20updated%20-%20Final%20UA.pdf#page=7). The presentation page credits Entuitive, EXP, Henning Larsen, RJC Engineers and Zeidler Architecture Inc. as lead firms. The five design entries identify the final competition. The earlier qualification entries below carry a separate stage and notice key.

## Public art

| Ledger reference | Awarded contract | Recorded stage |
| --- | --- | --- |
| `2023-07#1` | Sherbourne Water’s Edge Public Art, Recherche Antimodular Inc., $4,550,000 | Five initial proposals |
| `2022-06#3` | King/Queen Triangle, IOTA Studios Inc., $1,000,000 | Three shortlisted RFQ entries |
| `2022-06#5` | Indigenous Hub plaza, Ludovic Boney, $750,000 | Four shortlisted RFQ entries |

### Sherbourne Common

Waterfront Toronto’s [strategic plan, page 27](https://www.waterfrontoronto.ca/sites/default/files/documents/rolling-five-year-strategic-plan-2021-2022---2025-26-.pdf#page=27) names Monica Bonvicini, Olafur Eliasson, Futurefarmers, Rafael Lozano-Hemmer and Adrian Villar Rojas as five artists drawn from over 80 submitted proposals. The [2020–21 annual report, page 69](https://www.waterfrontoronto.ca/sites/default/files/documents/waterfront-toronto-integrated-annual-report-2020-2021--for-online-.pdf#page=69) confirms the five had already submitted proposals before planned site visits to refine them. The [result](https://www.waterfrontoronto.ca/news/waterfront-toronto-announces-destination-art-piece-for-sherbourne-common) identifies Lozano-Hemmer’s *Unfinished Arch* at Sherbourne Common and describes Antimodular Research as part of his atelier. The source does not confirm that all five submitted refined designs.

### West Don Lands

The [2021–22 annual report, page 55](https://www.waterfrontoronto.ca/sites/default/files/2022-07/Waterfront%20Toronto%20Integrated%20Annual%20Report%202021-2022.pdf#page=55) reports 27 responses to the Request for Qualifications (RFQ) and seven shortlisted artists or teams. The [published results of that stage](https://www.waterfrontoronto.ca/news/waterfront-toronto-announces-shortlist-artists-major-public-indigenous-artworks) place Jay Havens and Ludovic Boney on both site lists. Amy Malbeuf and Jordan Bennett form one team at the triangle. Lindsey Lickers and Rolande Souliere appear individually at the Indigenous Hub. Count one record per shortlisted lead artist or team per site. The seven records need not correspond to seven different application packages.

The [RFQ, pages 19 and 21](https://www.waterfrontoronto.ca/sites/default/files/documents/indigenous-public-art-west-don-lands-rfq-final--updated-.pdf#page=19) allows applicants to compete at both sites and reserves detailed concept development for the subsequent proposal stage. The [June 2022 announcement](https://www.waterfrontoronto.ca/news/Winning-designs-revealed-for-major-Indigenous-public-artworks) links Malbeuf and Bennett with IOTA Studios and identifies Boney’s *In Equilibrium* at the Indigenous Hub. It credits the shortlisted candidates collectively. The [2022–23 annual report, page 69](https://www.waterfrontoronto.ca/sites/default/files/2023-08/WT_IAR_2022-2023-ua_4.pdf#page=69) confirms that the committee selected two winning designs. Neither result certifies receipt of a formal second-stage proposal from each candidate, so the import records only the RFQ stage.

## Port Lands field-scale pilots

The September 2017 ledger groups four awards under `2017-09#1`, *Port Lands Area – Soil & Groundwater Remediation and Treatment Technologies – Part B: Field-Scale Pilot Testing*. The Toronto and Region Conservation Authority (TRCA) [final report, physical page 14](https://trcaca.s3.ca-central-1.amazonaws.com/app/uploads/2021/10/15121423/20210126_Treatment-Technology-Evaluation-Program-Final-Report.pdf#page=14) says the selection considered pilot proposals, earlier bench tests and the available budget. Its second list names the six technologies selected for the pilots and the consortium leads. Each row keeps the technology in `lot` and the published lead or lead team in `bidder_name_raw`.

| Technology | Consortium lead as listed on page 14 | Ledger recipient and grouped award |
| --- | --- | --- |
| Biological Soil Stabilization | Groundwater Technology BV | Groundwater Technology BV, $313,022 |
| Block and Adsorb Technology | WSP Canada Inc. and Vertex Environmental | WSP Canada, $340,335 across two technologies |
| Surfactant and Oxidant Treatment | EthicalChem | Ethical Solutions, $278,100 |
| STAR | Geosyntec Limited | Geosyntec Consultants, $869,110 across two technologies |
| STARx | Geosyntec Limited | Same Geosyntec award |
| Enhanced Aerobic Biodegradation | WSP Canada Inc. | Same WSP award |

[Page 48](https://trcaca.s3.ca-central-1.amazonaws.com/app/uploads/2021/10/15121423/20210126_Treatment-Technology-Evaluation-Program-Final-Report.pdf#page=48) cites separate Geosyntec Part B technical proposals for STAR and STARx and pilot proposals from Groundwater Technology and EthicalChem. The EthicalChem citation labels the work 2017 but ends with a 2019 date, so it supplies no reliable filing date. [Page 49](https://trcaca.s3.ca-central-1.amazonaws.com/app/uploads/2021/10/15121423/20210126_Treatment-Technology-Evaluation-Program-Final-Report.pdf#page=49) names both WSP Part B testing submissions from 2018. The evidence for WSP's competitive participation comes from the selection on page 14. The report and ledger use different names for some teams. Their scopes match by treatment method, including the paired in-situ and ex-situ work and the two WSP technologies.

These six records count the selected technologies. The report does not establish the number of distinct proposal packages or prices. The four award amounts remain on the original awards. The first list on page 14 covers the earlier bench tests and cannot establish a pilot proposal for every team.

## Port Lands photography

The July 2019 ledger entry `2019-07#2`, *Photography Services for Port Lands Flood Protection Project*, names Vid Ingelevics as the recipient of $150,000. [Toronto Metropolitan University's October 22, 2019 announcement](https://www.torontomu.ca/the-creative-school/news-events/news/2019/10/ima-faculty-alumni-duo-take-the-lead-on-five-year-project-for-wa/) confirms that Ingelevics and Ryan Walker submitted their proposal in May and won in June. Further down, the paragraph beginning “Of the four proposals short-listed” identifies two teams from the School of Image Arts.

* Vid Ingelevics and Ryan Walker
* Robert Burley and Eliot Wright

[Waterfront Toronto's interview with the photographers](https://www.waterfrontoronto.ca/news/how-artists-see-port-lands-project-differently) confirms the commission and site. The two team records represent **two of four shortlisted proposals**. The other two teams remain unidentified. The sole ledger recipient and July publication month remain unchanged.

## Named submissions where only the selected work is public

Earlier reviews left these projects out because the competing teams were unnamed. Each of the four sources below establishes participation by the selected team. The importer records one unpriced submission per project and retains the stated ledger payee. The award amounts cannot establish bid prices. The names of other applicants remain unknown.

| Ledger reference and recipient | Public evidence |
| --- | --- |
| `2017-03#2` Studio North Inc., $300,000 | [Waterfront Toronto](https://www.waterfrontoronto.ca/our-projects/aitken-place-park) names Caitlind Brown, Wayne Garrett and Studio North for Aitken Place Park. The [artists’ account](https://incandescentcloud.com/2019/12/09/light-keeper/) and [proposal illustration](https://lightkeeperca.wordpress.com/2019/09/06/light-keepers/) document the application and illustrate the submitted *Light Keeper* design. |
| `2024-06#1` Javid Jah Art & Design Inc., $80,000 | The [2024 announcement](https://www.waterfrontoronto.ca/news/new-floating-artwork-features-messages-about-water) identifies Javid Jah’s *Upcycle* as one of 30 submissions. Design, fabrication and evaluation credits do not establish other entries. |
| `2025-06#1` Everyday Studio Inc., $80,000 | The [2025 floating art competition](https://www.waterfrontoronto.ca/news/new-floating-artwork-animates-torontos-inner-harbour) invited 12 artists and received seven proposals. The announcement identifies Ben Johnston’s winning *It Comes in Waves* and the evaluators. |
| `2026-05#3` TF Dean Studio Inc., $100,000 | The [2026 selection announcement](https://www.waterfrontoronto.ca/news/introducing-global-convenience-torontos-new-floating-artwork) credits *Global Convenience* to Trevor Wheatley and Cosmo Dean in collaboration with Puncture. The [artists’ interview](https://www.waterfrontoronto.ca/news/inside-global-convenience-conversation-artists) describes their work on the proposal. |

## Qualifications linked directly to archived notices

Each of the 14 records below uses the archived notice URL as its key, as for other direct portal results. The matching buyer, printed reference, title, deadline and URL must agree. The importer rejects multiple notices under one reviewed reference. It leaves the existing notices and the monthly awards unchanged.

### Ookwemin Minising Block A

The [project page](https://www.waterfrontoronto.ca/our-projects/ookwemin-minising) points to the [shortlist](https://www.waterfrontoronto.ca/node/6574) for [RFQ #2026-10](https://waterfrontoronto.bonfirehub.ca/opportunities/107633). The importer checks that link as well as the text of both articles. The archived call closed on August 14, 2026 at 2 p.m. Toronto time.

* Hazelview Developments Inc.
* The Rose Corporation
* Tricon Lifestyle Rentals Investment LP
* Windmill Developments
* WoodGreen & EllisDon Community Builders Block A Consortium

Each entry identifies one shortlisted team. The announcement gives no total received, compliance status, price or final award. The [December 3 Board agenda](https://www.waterfrontoronto.ca/board-meeting-agenda-december-3-2026) lists the developer selection in closed session.

### Quayside Development Opportunity

The [original call and addenda, pp. 1 and 134](https://www.waterfrontoronto.ca/sites/default/files/2022-04/Quayside%20Request%20for%20Qualifications%20%2B%20Addenda%201-8%20%282021%29.pdf#page=134) identify RFQ #2020-14 and the May 28, 2021 deadline at 2 p.m. Toronto time. The [July 21 results](https://www.waterfrontoronto.ca/news/waterfront-toronto-announces-shortlist-proponents-quayside-development-opportunity) identify four shortlisted proponents from ten compliant submissions. We retain the published team names and the compliant status.

* Hines Canada Management II ULC
* KMT Quayside Developments Inc.
* Quayside Impact LP
* The Daniels Corporation and Hullmark Developments Ltd.

The [process summary, p. 2](https://www.waterfrontoronto.ca/sites/default/files/2022-04/Backgrounder%20-%20Quayside%20Development%20Opportunity%20%28February%2015%2C%202022%29.pdf#page=2) reports four compliant proposals on November 12 and identifies a preferred proponent. It provides no complete list of names for that second stage. The development opportunity has no corresponding partnership award in the ledger. The February 2022 WSP contract concerns infrastructure and public realm design. Eastern Construction’s subsequent construction management procurement is also separate.

### Keating Channel Pedestrian Bridge

The [August 10, 2023 shortlist](https://www.waterfrontoronto.ca/news/shortlisted-proponents-keating-channel-pedestrian-bridge) reports 13 RFQ submissions. It names Entuitive, EXP, Henning Larsen, RJC Engineers and Zeidler Architecture Inc. as the five selected leads. RFQ #2023-12 closed June 19. The announcement gives no separate compliance designation. The five September presentations described above are later observations for those same firms. Across both stages there are five identified leads and ten records. Use the stage when counting participation. The remaining eight applicants are unidentified.

## Supporting files on eight archived opportunities

The December 22 release supplied the exact buyer, opportunity URL, reference, title and closing time for these links. The documents come from Waterfront Toronto’s website. They support the archived opportunities and appear as `supporting` files. The existing Quayside RFQ and addenda package remains a `solicitation` file.

| Archived opportunity | Evidence from the issuer |
| --- | --- |
| [RFP #2019-42, Queens Quay East Extension and Cherry Street design](https://waterfrontoronto.bonfirehub.ca/opportunities/32855) | The May 2021 Finance Committee book gives the scope, Stantec Consulting Ltd. and the $9,955,611 contract value to date, which matches ledger entry `2021-02#2`. [Finance Committee book, p. 36](https://www.waterfrontoronto.ca/sites/default/files/documents/meeting-book---finance--audit---risk-management-committee---may-27--2021--amended-5-27-21-.pdf#page=36) |
| [RFQ #2020-14, Quayside Development Opportunity](https://waterfrontoronto.bonfirehub.ca/opportunities/39388) | The backgrounder gives the May 28 close, ten compliant qualifications, four shortlisted teams and four later proposals. It reports a recommendation to negotiate. [Backgrounder, p. 2](https://www.waterfrontoronto.ca/sites/default/files/2022-04/Backgrounder%20-%20Quayside%20Development%20Opportunity%20%28February%2015%2C%202022%29.pdf#page=2) |
| [RFP #2021-08, Accessibility Framework](https://waterfrontoronto.bonfirehub.ca/opportunities/40806) | The completed guidelines credit Human Space, BDP Quadrangle’s inclusive design practice, as the successful spring 2021 proponent. City consulting order 2593 bridges the request and deliverable titles under Quadrangle. [Guidelines, p. 11](https://www.waterfrontoronto.ca/sites/default/files/2024-01/Waterfront_Accessibility_Design_Guidelines_%28Version_1.0_December_2023%29_FINAL-ua.pdf#page=11) · [City 2021 workbook, row 521](https://ckan0.cf.opendata.inter.prod-toronto.ca/dataset/91cf5765-3d3f-4d55-9eea-acb1d4222928/resource/8e5bde15-436d-45d7-b9a9-ad28992b12f2/download/2017-2021-consulting-database-xlsx.xlsx) · [City 2025 workbook, row 259](https://ckan0.cf.opendata.inter.prod-toronto.ca/dataset/91cf5765-3d3f-4d55-9eea-acb1d4222928/resource/52eea9e1-444c-490a-b5a6-28007d47373c/download/2025-consulting-database-xlsx.xlsx) |
| [RFP #2021-21-NDA, Quayside infrastructure and public realm design](https://waterfrontoronto.bonfirehub.ca/opportunities/45272) | The Design Review Panel lists West 8, DTAH and WSP as the design team. Waterfront names WSP as lead consultant, consistent with ledger entry `2022-02#1`. The panel records design participation. [Design Review Panel minutes, p. 3](https://www.waterfrontoronto.ca/sites/default/files/2022-10/July%2027%202022%20WDRP%20Minutes%20-%20Adopted_0.pdf#page=3) · [Issuer project account](https://www.waterfrontoronto.ca/news/leading-with-ecology-quaysides-infrastructure-and-public-realm) |
| [RFP #2022-04-NDA, Quayside construction management](https://waterfrontoronto.bonfirehub.ca/opportunities/51298) | The 2023 Board book reports Eastern Construction’s June 2022 selection. The Finance Committee reports an initial $1.9 million release and estimates the contract at $163 million. [Finance Committee book, p. 53](https://www.waterfrontoronto.ca/sites/default/files/2022-09/Board%20Book%20-%20Finance%2C%20Audit%20%26%20Risk%20Management%20Committee%20Meeting%20-%20September%2022%2C%202022.pdf#page=53) · [Board book, p. 109](https://www.waterfrontoronto.ca/sites/default/files/2023-06/Meeting%20Book%20-%20Board%20of%20Directors%20-%20June%2012%2C%202023%20%28amended%29.pdf#page=109) |
| [RFP #2022-27, Water Taxi and Seabus Feasibility Study](https://waterfrontoronto.bonfirehub.ca/opportunities/64978) | The study prints Agreement 2835 and names CPCS as lead consultant. The City’s order under the same number and ledger entry `2023-07#2` give the matching scope and supplier. The shuttle operator is a separate procurement. [Study, p. 1](https://www.waterfrontoronto.ca/sites/default/files/2026-01/Seabus_Feasibility_Study_UA_Secured.pdf#page=1) · [Consultant credit, p. 154](https://www.waterfrontoronto.ca/sites/default/files/2026-01/Seabus_Feasibility_Study_UA_Secured.pdf#page=154) · [City 2023 workbook, row 513](https://ckan0.cf.opendata.inter.prod-toronto.ca/dataset/91cf5765-3d3f-4d55-9eea-acb1d4222928/resource/e5aedced-8db9-429c-9cb4-c01cf1393160/download/2022-2023-consulting-database-xlsx.xlsx) |
| [RFP #2023-10 - NDA, Broadview Eastern Flood Protection construction management](https://waterfrontoronto.bonfirehub.ca/opportunities/64609) | The Finance Committee names PCL Constructors Canada and gives the $440,000 initial release for pre-construction and the $176 million contract estimate. Later phases depend on funding. [Finance Committee book, pp. 5 and 61](https://www.waterfrontoronto.ca/sites/default/files/2023-09/Finance%2C%20Audit%20%26%20Risk%20Management%20Committee%20Meeting%20-%20September%2021%2C%202023.pdf#page=61) |
| [RFQ #2023-12, Keating Channel Pedestrian Bridge](https://waterfrontoronto.bonfirehub.ca/opportunities/66605) | The engagement summary gives 13 responses and five shortlisted proponents. It links to the issuer’s shortlist and covers the later design presentations. [Engagement summary, p. 3](https://www.waterfrontoronto.ca/sites/default/files/2024-05/Keating%20Channel%20Pedestrian%20Bridge%20Design%20Competition%20-%20Public%20Engagement%20Summary%20-%20May%20to%20October%202023%20-%20updated%20-%20Final%20UA.pdf#page=3) |

The opportunity links use the project scope and timing to associate the issuer files. Several reports omit the solicitation number. The finance schedules distinguish initial commitments from estimates for the full contract. For replay, stage the exact filenames and SHA-256 hashes using the publisher register and run `uv run tb import-reviewed bonfire-files` on an archive copy. The command adds evidence links. The existing procurement records, ledger amounts and portal visit history retain their prior values. [Publisher replay instructions](../bonfire-listings.md#reuse-verified-publisher-pdfs) · [File register](../../scrapers/toronto_bids/data/bonfire_publishers.json)

## Reproduce the import

Monthly replay allows blank ledger positions so that the remaining contracts keep their original references. When a response is empty or includes contracts without recipients, the importer checks earlier awards for that month before replacing any rows. A missing recipient or amount rolls back the month, including any changes to placeholder references. The other months can still be processed.

Use a database containing the corresponding monthly ledger entries. From `scrapers/`, set and export `TB_DATA_DIR` to the local data directory, then save the public sources under `waterfront/design/`.

```sh
dir="${TB_DATA_DIR:?Set TB_DATA_DIR to the local data directory}/waterfront/design"
mkdir -p "$dir"
curl --fail --location --output "$dir/parks.pdf" 'https://www.waterfrontoronto.ca/sites/default/files/connect/waterfront/10a726d7-e943-42ad-9395-e7bebdcd1a61/final-winning-designs-announced-for-waterfront-parks-design-competition-oct-9-2018.pdf'
curl --fail --location --output "$dir/york.html" 'https://www.ccc.umontreal.ca/fiche_concours.php?cId=520&lang=en'
curl --fail --location --output "$dir/rees.html" 'https://ccc.umontreal.ca/fiche_concours.php?cId=530&lang=en'
curl --fail --location --output "$dir/bridge.pdf" 'https://www.waterfrontoronto.ca/sites/default/files/2024-05/Keating%20Channel%20Pedestrian%20Bridge%20Design%20Competition%20-%20Public%20Engagement%20Summary%20-%20May%20to%20October%202023%20-%20updated%20-%20Final%20UA.pdf'
curl --fail --location --output "$dir/bridge.html" 'https://www.waterfrontoronto.ca/news/tell-us-what-you-think-of-keating-channel-pedestrian-bridge-design-competition-proposals'
```

For the 12 public art records, also stage the following eight sources. An existing five-file archive can still load the original 15 competition entries. Once the `art/` directory exists or the database holds any of those 12 records, the importer requires the complete set.

```sh
art="$dir/art"
mkdir -p "$art"
curl --fail --location --output "$art/sherbourne-proposals.pdf" 'https://www.waterfrontoronto.ca/sites/default/files/documents/rolling-five-year-strategic-plan-2021-2022---2025-26-.pdf'
curl --fail --location --output "$art/sherbourne-report.pdf" 'https://www.waterfrontoronto.ca/sites/default/files/documents/waterfront-toronto-integrated-annual-report-2020-2021--for-online-.pdf'
curl --fail --location --output "$art/sherbourne-results.html" 'https://www.waterfrontoronto.ca/news/waterfront-toronto-announces-destination-art-piece-for-sherbourne-common'
curl --fail --location --output "$art/west-don-lands-rfq.pdf" 'https://www.waterfrontoronto.ca/sites/default/files/documents/indigenous-public-art-west-don-lands-rfq-final--updated-.pdf'
curl --fail --location --output "$art/west-don-lands-applications.pdf" 'https://www.waterfrontoronto.ca/sites/default/files/2022-07/Waterfront%20Toronto%20Integrated%20Annual%20Report%202021-2022.pdf'
curl --fail --location --output "$art/west-don-lands-selection.pdf" 'https://www.waterfrontoronto.ca/sites/default/files/2023-08/WT_IAR_2022-2023-ua_4.pdf'
curl --fail --location --output "$art/west-don-lands-shortlist.html" 'https://www.waterfrontoronto.ca/news/waterfront-toronto-announces-shortlist-artists-major-public-indigenous-artworks'
curl --fail --location --output "$art/west-don-lands-results.html" 'https://www.waterfrontoronto.ca/news/Winning-designs-revealed-for-major-Indigenous-public-artworks'
```

For the six pilot records and the two photography proposals, stage the sources below. The pilot report SHA-256 is `a04a2e7bee5c7d51c53b1baf2b7a46aef21b5c8e21f4e0f9b2a8fa9ec33e87e2`. The photography check verifies the article’s Open Graph URL and the SHA-256 of the whitespace-normalized article paragraphs joined with newlines, `2bd738bf11a4501258c1bdd56536350331b988556fb2b50e90b519067134266b`. Each source becomes required after the first import of its records. The art, pilot and photography sources can be added independently.

```sh
curl --fail --location --output "$dir/port-lands-pilots.pdf" 'https://trcaca.s3.ca-central-1.amazonaws.com/app/uploads/2021/10/15121423/20210126_Treatment-Technology-Evaluation-Program-Final-Report.pdf'
curl --fail --location --output "$dir/port-lands-photography.html" 'https://www.torontomu.ca/the-creative-school/news-events/news/2019/10/ima-faculty-alumni-duo-take-the-lead-on-five-year-project-for-wa/'
```

For the four selected public art projects, stage one or more of the groups below. Each group needs all of its listed pages. The importer checks the canonical URL and article text. On artist sites it uses paragraphs and captions from the article body to exclude advertisements, sharing buttons and comments. Once a project is imported, subsequent imports require its sources.

```sh
curl --fail --location --output "$dir/aitken-park.html" 'https://www.waterfrontoronto.ca/our-projects/aitken-place-park'
curl --fail --location --output "$dir/aitken-application.html" 'https://incandescentcloud.com/2019/12/09/light-keeper/'
curl --fail --location --output "$dir/aitken-proposal.html" 'https://lightkeeperca.wordpress.com/2019/09/06/light-keepers/'

curl --fail --location --output "$dir/floating-2024.html" 'https://www.waterfrontoronto.ca/news/new-floating-artwork-features-messages-about-water'

curl --fail --location --output "$dir/floating-2025.html" 'https://www.waterfrontoronto.ca/news/new-floating-artwork-animates-torontos-inner-harbour'

curl --fail --location --output "$dir/floating-2026.html" 'https://www.waterfrontoronto.ca/news/introducing-global-convenience-torontos-new-floating-artwork'
curl --fail --location --output "$dir/floating-2026-interview.html" 'https://www.waterfrontoronto.ca/news/inside-global-convenience-conversation-artists'
```

To include the Quayside qualification round, stage the three files below. Keating needs its own shortlist. Block A needs both the project page and the shortlist. These groups are optional until staged or imported. The check uses existing notices and makes no portal requests.

```sh
curl --fail --location --output "$dir/quayside-rfq.pdf" 'https://www.waterfrontoronto.ca/sites/default/files/2022-04/Quayside%20Request%20for%20Qualifications%20%2B%20Addenda%201-8%20%282021%29.pdf'
curl --fail --location --output "$dir/quayside.html" 'https://www.waterfrontoronto.ca/news/waterfront-toronto-announces-shortlist-proponents-quayside-development-opportunity'
curl --fail --location --output "$dir/quayside.pdf" 'https://www.waterfrontoronto.ca/sites/default/files/2022-04/Backgrounder%20-%20Quayside%20Development%20Opportunity%20%28February%2015%2C%202022%29.pdf'

curl --fail --location --output "$dir/keating-rfq.html" 'https://www.waterfrontoronto.ca/news/shortlisted-proponents-keating-channel-pedestrian-bridge'

curl --fail --location --output "$dir/block-a-project.html" 'https://www.waterfrontoronto.ca/our-projects/ookwemin-minising'
curl --fail --location --output "$dir/block-a-rfq.html" 'https://www.waterfrontoronto.ca/node/6574'
```

Run the same import for any of these archives.

```sh
uv run --locked tb import-reviewed waterfront
```

The [importer](../../scrapers/toronto_bids/sources/waterfront_review.py) checks PDF hashes, competition names and entrants, public art article text and canonical links, and the matching award titles, suppliers, months, amounts and source URL. It checks both West Don Lands sites together because they share the published RFQ results. A changed list, a missing award or a conflicting bid stops the import before it writes rows.

On an in-memory copy of the December 17, 2026 release, the earlier import added 35 records. Upgrading the original 15 design records added 20. Upgrading a copy with the 27 design and public art records added eight. Replaying all 113 cached ledger months twice preserved all 516 awards and the 35 bid IDs on both the fresh and upgraded copies. Repeat imports added zero rows.

On a copy of the December 18, 2026 release, the ledger-linked review added 39 records. With both qualification notices included, three successive runs added 48, zero and zero records to a fresh copy. Each replay of the 113 months preserved all 516 awards, 81 notices and the bid identifiers.

With the December 22 release and all earlier submissions in place, adding the Block A pages inserted five rows. A second run inserted zero. The export contained 53 submissions. All 48 earlier records, 81 notices, 508 calls and 516 award records stayed unchanged.

After import, the monthly capture checks that each linked competition still has the same reference, title, recipients, amounts and month. The four Port Lands awards can appear in any order. A duplicate, changed or missing entry stops that month's replacement. A malformed extraction also leaves the prior awards in place. The affected month is reported for review and the other months continue independently.


## Vendor of Record appointments

Waterfront Toronto’s [Vendors of Record](https://www.waterfrontoronto.ca/node/6573) page names firms retained through a competitive process for recurring services. The [second-stage qualification list](https://www.waterfrontoronto.ca/node/6574) serves a different purpose. Count each named firm once per service category on its RFP. For example, Rutherford Contracting Ltd. appears under three separate maintenance categories. The legal services entry prints the specialty after each firm’s name.

| Bonfire opportunity | RFP | Service | Appointments | Firms on this RFP |
| --- | --- | --- | ---: | ---: |
| [102151](https://waterfrontoronto.bonfirehub.ca/opportunities/102151) | 2026-03 | Land surveying | 4 | 4 |
| [85020](https://waterfrontoronto.bonfirehub.ca/opportunities/85020) | 2024-12 | Innovation and sustainability | 8 | 8 |
| [81755](https://waterfrontoronto.bonfirehub.ca/opportunities/81755) | 2024-09 | Cost consulting and quantity surveying | 5 | 5 |
| [71207](https://waterfrontoronto.bonfirehub.ca/opportunities/71207) | 2023-18 | Environmental, geotechnical and hydrogeological | 6 | 6 |
| [67169](https://waterfrontoronto.bonfirehub.ca/opportunities/67169) | 2023-09 | Communications | 5 | 3 |
| [61493](https://waterfrontoronto.bonfirehub.ca/opportunities/61493) | 2022-30 | Operations and maintenance | 8 | 6 |
| [58470](https://waterfrontoronto.bonfirehub.ca/opportunities/58470) | 2022-28 | Rendering and visual content | 3 | 3 |
| [54242](https://waterfrontoronto.bonfirehub.ca/opportunities/54242) | 2022-17 | Media monitoring | 1 | 1 |
| [53883](https://waterfrontoronto.bonfirehub.ca/opportunities/53883) | 2022-11 | Scheduling | 1 | 1 |
| [45460](https://waterfrontoronto.bonfirehub.ca/opportunities/45460) | 2021-04 | Legal services | 6 | 6 |

The roster prints `RFP# 2022-30` where Bonfire has `RFP #2022-30`. The other nine references agree literally. The [risk assessment notice](https://waterfrontoronto.bonfirehub.ca/opportunities/63305) adds the suffix `-NDA` and work on Quayside. Leave it unresolved. No archived notice matches either insurance RFP from 2016 and 2017. External procurement arrangements also fall outside this review.

For [#376](https://github.com/CivicTechTO/toronto-bids/issues/376) keep the original Bonfire record unchanged. All ten notices have the listing flag `no_public_award`. The issuer’s page supplies a separate source for 47 appointments under 43 printed names. Each `agency_award` row uses `source=waterfront_roster`, the exact opportunity URL as `native_ref`, the issuer page as `report_url` and the designation and service group in `lot`. The term start is not an award date. The page establishes neither a renewal nor a purchase. Exclude these rows when counting orders. No amounts, payment dates, submission counts or bids can be recovered from this list.

### Replay the standing arrangements

Use a copy of the December 22 archive. Save the [issuer page](https://www.waterfrontoronto.ca/node/6573) as `waterfront/vendors-of-record.html` under the copy’s `TB_DATA_DIR`. The December 22 copy has byte SHA-256 `6f7a7bf59bb308b823e8c1e91e4857eb579724746dfec2e9e1eb747f7431162d`. The [importer](../../scrapers/toronto_bids/sources/waterfront_review.py) checks the canonical URL, normalized article text and structured placements to allow changes outside the article. It requires the archived references, exact titles, deadlines and URLs. Review a changed roster, competing notice or earlier conflicting result before applying any of the ten lists. If a later Bonfire capture shows an award at a roster notice, the receipt keeps the new table for review in `conflicting_award_rows`. An empty table leaves the roster in place.

Run `uv run tb import-reviewed waterfront-rosters` from `scrapers/`. On a release copy and one with the design submissions already imported, this added 47 rows and then zero. On each copy, repeating both imports produced an identical fixed-time export. The 516 monthly awards, 508 ledger headings, 53 design submissions and 81 notices stayed unchanged.

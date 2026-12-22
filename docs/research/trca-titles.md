# Corrected TRCA Board titles (#384)

Some earlier imports used a neighbouring agenda item's heading for an unrelated
purchase. Comparing existing records with an empty Board rebuild after the 2017
history import surfaced 29 mismatches with no alphabetic word of four or more
letters in common. Seven others shared only generic words such as “West” or
“project”. We checked the printed identifiers, subjects and available closing
dates in 28 archived PDFs. The text comparison served only to find candidates.

The [title corrections](../../scrapers/toronto_bids/data/trca_unlinked_titles.toml)
pin each report URL and SHA-256, reference, closing date, prior heading and
replacement. The report must contain the matching contract with supplier facts.
The three amendments or extensions without a closing date require a missing
close in both records. Eight entries also list an exact alternate heading that
can appear on a fresh build. For instance, the four Humber Bay tenders shared
“2022 UNFUNDED PRIORITIES” on the older projection and a general revetment
description on the fresh one. Report 10689 separates the quantities and grades.

## Source checks

Page numbers refer to the PDF. A dash indicates that the document establishes
the subject of an existing contract without a closing date.

| Reference | Verified subject | Closed | Report and pages |
| --- | --- | --- | --- |
| 10003898 | End-user computing devices and services, extension | — | [7884](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=7884) 1–2 |
| 10009033 | Rockcliffe Special Policy Area flood and transportation study | 2019-04-08 | [4648](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=4648) 1, 4 |
| 10009657 | Glen Haffy hydro service replacement | 2019-04-04 | [4746](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=4746) 1–2 |
| 10020114 | New administrative office facility management | 2019-03-13 | [4623](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=4623) 23–24 |
| 10021054 | Restoration and construction aggregates | 2019-05-21 | [4833](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=4833) 57–58 |
| 10022885 | Plant materials for restoration and environmental initiatives | 2020-03-03 | [5859](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=5859) 35–36 |
| 10033027 | Black Creek Pioneer Village heritage restoration | 2020-08-21 | [6721](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=6721) 39–41 |
| 10034734 | Brimley Road South multi-use trail design | 2020-07-23 | [6212](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=6212) 1–2, 4–6 |
| 10034817 | West Segment shoreline and multi-use trail design | 2020-09-04 | [6212](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=6212) 1–2, 4–6 |
| 10035223 | Ashbridges Bay, 30,600 tonnes of 100–700 mm core stone | 2020-11-30 | [6652](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=6652) 1, 3–4 |
| 10035225 | Ashbridges Bay, 35,300 tonnes of 4–6 tonne armour stone | 2020-11-30 | [6652](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=6652) 1, 3–4 |
| 10035552 | Erosion and sediment control materials | 2021-02-04 | [7021](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=7021) 4–5 |
| 10035681 | Various aggregates | 2021-04-05 | [7302](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=7302) 1–2 |
| 10035844 | Jim Tovey Lakeview, 100–200 mm cobble stone | 2021-04-14 | [7569](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=7569) 104–105 |
| 10036543 | 193–195 Hudson Drive slope stabilization | 2022-01-14 | [10702](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=10702) 1–2 |
| 10036684 | Liquid fuels | 2021-10-05 | [7883](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=7883) 1–2 |
| 10036710 | Brock North Phase II soil placement | 2021-10-29 | [7977](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=7977) 1–2 |
| 10037083 | Gaffney Park erosion control and drainage | 2022-04-08 | [10697](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=10697) 1–2 |
| 10037120 | Marketing sign production | 2022-02-01 | [8633](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=8633) 1–2 |
| 10037151 | Colonel Samuel Smith Park maintenance design | 2022-04-14 | [10842](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=10842) 1–2 |
| 10037158 | Marketing printing services | 2022-02-01 | [8632](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=8632) 1–2 |
| 10037330 | Humber Bay East, 6,300 tonnes of 2–4 tonne non-stackable armour stone | 2022-03-30 | [10689](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=10689) 1, 3–4 |
| 10037331 | Humber Bay East, 2,350 tonnes of 3–5 tonne stackable armour stone | 2022-03-30 | [10689](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=10689) 1, 3–4 |
| 10037333 | Humber Bay East, 4,700 tonnes of 300–600 mm rip rap | 2022-03-30 | [10689](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=10689) 1, 3–4 |
| 10037422 | Humber Bay East, 4,600 tonnes of 3–5 tonne non-stackable armour stone | 2022-03-30 | [10689](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=10689) 1, 3–4 |
| 10037473 | New administration building audio-visual equipment | 2022-04-06 | [10732](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=10732) 1–2 |
| 10037622 | Jim Tovey Lakeview, 3,500 tonnes of 0.2–0.5 tonne armourstone | 2022-05-04 | [10868](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=10868) 1–4 |
| 10037623 | Jim Tovey Lakeview, 3,850 tonnes of 2–5 tonne non-stackable armourstone | 2022-05-04 | [10868](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=10868) 1–4 |
| 10037624 | Jim Tovey Lakeview, 8,750 tonnes of 3–5 tonne non-stackable armourstone | 2022-05-04 | [10868](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=10868) 1–4 |
| 10037627 | Jim Tovey Lakeview, 13,800 tonnes of 100–200 mm cobble stone | 2022-05-04 | [10868](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=10868) 1–4 |
| 10037684 | Coatsworth Cut channel dredging | 2022-04-28 | [10719](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=10719) 1–2 |
| 10039817 | 150 Kilgour Road stormwater outfall remediation | 2023-08-29 | [15441](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=15441) 1, 3 |
| 10040440 | Meadoway multi-use trail, Section 3 | 2024-11-26 | [18302](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=18302) 1, 4 |
| 10040463 | Lower Don Trail Phase 4 access upgrades | 2024-01-22 | [16296](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=16296) 1–3 |
| 10041619 | Centennial Park temporary construction fence rental, amendment | — | [19255](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=19255) 1 |
| 10042472 | Earl Bales stormwater pond maintenance, amendment | — | [19243](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=19243) 1 |

**Brimley identification.** Report 6212 pp. 1–2 names 10034734. Its narrative
on p. 5 gives a different number and amount. The carried [A141/20 motion](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=6329)
p. 543 and [subsequent Board record](https://pub-trca.escribemeetings.com/FileStream.ashx?DocumentId=8034)
p. 142 both identify 10034734 as Brimley. [RFP 10034747](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=6931)
p. 1 covers Toronto Island Park. The correction keeps these calls separate
and leaves all prices unchanged.

## Offline verification

On in-memory copies of the December 17 release and the staged archive, the
review corrected 36 existing titles and eight fresh-build titles. The two
builds then agreed on all 36. Replaying again produced no further changes.
No dates, links, bidders, suppliers or award values changed. Run
`python -m pytest tests/test_trca_titles.py` from `scrapers` for the source,
date, alternate heading and existing-link checks.

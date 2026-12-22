# Toronto Police Service Board procurement review

The [#380](https://github.com/CivicTechTO/toronto-bids/issues/380) review checked the **complete** [public Board meeting packages](https://tpsb.ca/home/current-and-past-meetings/), including decisions outside the report sections selected for automatic extraction. Thirteen more of the 246 legacy MERX notices in [#317](https://github.com/CivicTechTO/toronto-bids/issues/317) have publicly documented results. All 13 match the archived legacy gap list from capture 20 by notice ID. The public listing supplies the portal link. The Board record supplies the procurement number, submissions and award.

On a copy of the December 17, 2026 [public release](https://github.com/CivicTechTO/toronto-bids-data/releases/tag/latest), the optional `tpsb_history` import added **13 procurements, 45 named bids and 27 award rows**. Repeating it before and after an automated Board backfill added zero rows. MERX listings and results were unchanged.

The [second review of complete packages](tpsb-complete-minutes.md) now covers 53 other calls and identifies 44 additional MERX notices. The [historical extensions review](tpsb-historical-extensions.md) adds seven of those calls and reconciles later increases, including the Paladin and Environics decisions. A separate [disclosure review](tpsb-additional-disclosures.md) reconciles the annual tables with earlier footwear, equipment and telecommunications decisions. The [evaluation reports](tpsb-submissions.md) name 16 of 69 submissions across 14 previously extracted competitions.

The [December 18 cargo pants review](tpsb-submissions.md#two-parts-of-the-cargo-pants-tender) adds the two separately evaluated lots and identifies the second award. Both parts name the same firm already recorded on MERX.

The [consulting register comparison](tpsb-consulting.md) identifies six orders or order groups from seven annual lines, confirms the original $560,000 Environics approval and reconciles a $38,975 Alteryx purchase already included in the later increase.

## Historical decisions

The [source list](../../scrapers/toronto_bids/data/tpsb_history.toml) contains the full-package hashes, public listing IDs, supplier spellings, PDF pages and decision dates. Named bids require evidence of submission. They can represent a subset of a larger field. Amounts retain the published form, including abbreviated estimates such as `$4.15M`. Unallocated limits, budget forecasts and option-inclusive totals do not establish initial supplier prices.

| Procurement | Board evidence and scope |
| --- | --- |
| [1147646-15](https://tpsb.ca/wp-content/uploads/download-manager-files/a42015-03-19.pdf#page=121) | P70, two desktop proposals. OnX explicitly declined. |
| [1148127-15](https://tpsb.ca/wp-content/uploads/download-manager-files/ec2015-04-16.pdf#page=86) | P99, two named low bids on different parts. Only the Lexmark award went to the Board. |
| [1149033-15](https://tpsb.ca/wp-content/uploads/download-manager-files/f52015-05-14.pdf#page=122) | P129, two parking ticket lots. The printed bidder and awardee suffixes differ on Part B. |
| [1151563-15](https://tpsb.ca/wp-content/uploads/download-manager-files/682015-07-16.pdf#page=82) | P191, 13 architectural teams submitted. The Board gives May 19 as closing. The [listing](https://www.merx.com/public/supplier/interception/view-notice/879454571) retains May 14. |
| [1154446-15](https://tpsb.ca/wp-content/uploads/download-manager-files/70minutes_oct19_public.pdf#page=71) | P264, two proposals and separate server support mandates. |
| [1159144-15](https://tpsb.ca/wp-content/uploads/download-manager-files/baminutes_apr20_public.pdf#page=244) | P85, IBM submitted one of four proposals. The [later integration award](https://tpsb.ca/wp-content/uploads/download-manager-files/51minutes_nov17_public_web.pdf#page=110) was outside the original scope. |
| [1170436-16 and 1170438-16](https://tpsb.ca/wp-content/uploads/download-manager-files/36minutes_may19_public.pdf#page=112) | P117–118, separate automotive parts calls. The GM/AC Delco notice has a conflicting number in its title. Its native reference and scope match P118. |
| [1161012-16](https://tpsb.ca/wp-content/uploads/download-manager-files/36minutes_may19_public.pdf#page=116) | P119, 44 divisional submissions. The Board names 12 lowest compliant suppliers. Repeated assignments count once per supplier, with the shared estimate left unallocated. |
| [1163976-16](https://tpsb.ca/wp-content/uploads/download-manager-files/f7minutes_july21_public.pdf#page=101) | P182, five proponents. The motion separately authorizes construction management and construction, both awarded to Eastern. |
| [1175040-16](https://tpsb.ca/wp-content/uploads/download-manager-files/3fminutes_oct20_public.pdf#page=101) | P246, one online auction bid. |
| [1184592-16](https://tpsb.ca/wp-content/uploads/download-manager-files/51minutes_nov17_public_web.pdf#page=99) | P262, one meal supplier. Keep $4.75 per meal before tax. The printed two-year estimate conflicts with the annual estimate. |
| [1182802-16](https://tpsb.ca/wp-content/uploads/download-manager-files/3aminutes_dec19_public.pdf#page=66) | P283, two networking proposals and one vendor of record. |

### Reproduce the historical import

From `scrapers/`, use an archive with the eleven original PDFs in `$TB_DATA_DIR/agencies/tpsb/<sha256>.pdf` or download them to a fresh directory. The command checks the original PDF hashes and existing records before writing.

```sh
export TB_DATA_DIR="$(mktemp -d)"
uv run --locked python - <<'PY'
import hashlib, os, pathlib, time
import httpx
from toronto_bids.sources.tpsb_review import _ARCHIVE, _meetings

folder = pathlib.Path(os.environ["TB_DATA_DIR"]) / "agencies/tpsb"
folder.mkdir(parents=True, exist_ok=True)
with httpx.Client(timeout=60, follow_redirects=True) as http:
    for name, digest in _meetings()["documents"].values():
        pdf = http.get(_ARCHIVE + name).raise_for_status().content
        if hashlib.sha256(pdf).hexdigest() != digest:
            raise ValueError(f"Changed Board package {name}")
        (folder / (digest + ".pdf")).write_bytes(pdf)
        time.sleep(1.5)
PY
uv run --locked tb import-reviewed tpsb
```

## Existing Board reports

A separate [backfill correction](../../scrapers/toronto_bids/sources/tpsb_review.py) retains the complete published disclosures and the cached extractions. [P42, February 24, 2016](https://tpsb.ca/wp-content/uploads/download-manager-files/aeminutes_feb24_public.pdf#page=198) ratifies the same KPMG retainer priced at $265,000 in [Appendix A](https://tpsb.ca/wp-content/uploads/download-manager-files/aeminutes_feb24_public.pdf#page=199). Keep the priced row when both are present.

Eleven aggregate totals for confidential purchases had been attributed to suppliers called “Various” and “Confidential/Covert”. The appendix tables appear in [2020](https://tpsb.ca/wp-content/uploads/download-manager-files/aapublic_minutes_june19.pdf#page=195), [2021](https://tpsb.ca/wp-content/uploads/download-manager-files/aepublic_minutes_may20.pdf#page=82), [2022](https://tpsb.ca/wp-content/uploads/download-manager-files/23public_minutes_may2.pdf#page=315), [2023](https://tpsb.ca/wp-content/uploads/2026/04/PUBLIC_MINUTES_MAY18-1.pdf#page=220), [2024](https://tpsb.ca/wp-content/uploads/download-manager-files/f4public_minutes_may31.pdf#page=198), [2025](https://tpsb.ca/wp-content/uploads/download-manager-files/37public_mibutes_-_june_12_2025.pdf#page=420) and [2026](https://tpsb.ca/wp-content/uploads/2026/10/Public-Minutes-July-23-2026_.pdf#page=336).

The Board approved one year of Paradigm’s A.I.M.S. support at $84,000 for [2022](https://tpsb.ca/wp-content/uploads/download-manager-files/ccpublic_minutes_july29.pdf#page=9) and again for [2025](https://tpsb.ca/wp-content/uploads/download-manager-files/2cpublic_minutes_nov12.pdf#page=10). Each motion gave the Chief discretion over two further years. The replay removes the extra $168,000 option award in the first report and excludes those options from the second report’s $252,000 figure. The yearly disclosures using the shorter name “Paradigm Business Systems North” lack a common contract identifier. They remain separate. [IDEMIA’s equipment and support](https://tpsb.ca/wp-content/uploads/download-manager-files/a3public_minutes_may21.pdf#page=94) also have distinct authorizations.

## Annual disclosures and contract extensions

The [review list](../../scrapers/toronto_bids/data/tpsb_disclosures.toml) checks the original report hashes, purchase positions, suppliers, amounts, dates and full Board package hashes. The [backfill](../../scrapers/toronto_bids/sources/tpsb_disclosures.py) keeps the annual disclosures and the extraction cache intact. A missing or changed source prevents the corresponding match. A Board minute number identifies a decision when the underlying solicitation number is absent.

### Co-operative procurement decisions

* The [2021 co-operative report, p. 294](https://tpsb.ca/wp-content/uploads/download-manager-files/23public_minutes_may2.pdf#page=294) includes Softchoice’s initial **$13,000,000** and subsequent **$8,760,000** under one $21,760,000 line. [P190/20, p. 14](https://tpsb.ca/wp-content/uploads/download-manager-files/bfpublic_minutes_nov24.pdf#page=14) approved three years of Microsoft licensing from April 2021. [P2021-0624-6.0, p. 9](https://tpsb.ca/wp-content/uploads/download-manager-files/b6public_minutes_june24.pdf#page=9) extends the agreement through March 2026. Both estimates exclude HST. Keep the two dated awards under `P190/20` and omit the combined row.
* The [2025 co-operative report, p. 324](https://tpsb.ca/wp-content/uploads/2026/10/Public-Minutes-July-23-2026_.pdf#page=324) cites [P2025-0304-10.0, pp. 10–11](https://tpsb.ca/wp-content/uploads/download-manager-files/b5public_minutes_march_4_2025.pdf#page=10). Ontario’s [mobile procurement, p. 127](https://tpsb.ca/wp-content/uploads/download-manager-files/b5public_minutes_march_4_2025.pdf#page=127) uses Rogers as the primary vendor and Bell for redundancy and services Rogers cannot provide. Keep the two one-year estimates, $5,500,000 and $2,700,000 excluding HST, under that decision. Later annual renewals depend on continued need, funding and performance. The disclosure ends July 31, 2034 while the motion says July 30.

### Printed procurement references

* Infor’s [2021 extension, pp. 6–7 and 50](https://tpsb.ca/wp-content/uploads/download-manager-files/84public_minutes_sep27.pdf#page=50) and [2024 extension, pp. 8–9 and 80–81](https://tpsb.ca/wp-content/uploads/download-manager-files/2cpublic_minutes_nov12.pdf#page=80) both print `9144-01-7589`. The latter explicitly cites the prior approval. The estimates for time and resource management support are $1,096,500 for 2022–24 and $1,265,200 for 2025–27, excluding taxes.
* The [2021 CopLogic report, p. 37](https://tpsb.ca/wp-content/uploads/download-manager-files/07public_minutes_nov23.pdf#page=37) and [2024 report, p. 76](https://tpsb.ca/wp-content/uploads/download-manager-files/2cpublic_minutes_nov12.pdf#page=76) identify the December 2009 system and its continuing LexisNexis support. The second prints `1109645-09`. The [2021 motion, p. 7](https://tpsb.ca/wp-content/uploads/download-manager-files/07public_minutes_nov23.pdf#page=7) and [2024 motion, p. 8](https://tpsb.ca/wp-content/uploads/download-manager-files/2cpublic_minutes_nov12.pdf#page=8) approve $32,900 and $38,850 for the first year, excluding taxes. The latter figure agrees with the funding section despite a $38,550 summary typo. The $103,800 and $122,550 totals include discretionary options.
* For eJust, [P201/18, pp. 4 and 39–41](https://tpsb.ca/wp-content/uploads/download-manager-files/43minutes_public_october25.pdf#page=41) gives `11266853-12` and approximately $697,843 annually including taxes for the first three years. [P2023-1019-5.0, pp. 9 and 130–132](https://tpsb.ca/wp-content/uploads/2026/04/MINUTES_PUBLIC_MEETING_OCTOBER_19.pdf#page=9) cites the earlier approval and sets the next two years at $1,451,058 excluding taxes. The [optional third year, p. 131](https://tpsb.ca/wp-content/uploads/2026/04/MINUTES_PUBLIC_MEETING_OCTOBER_19.pdf#page=131) matches the exact **$802,569** eJust purchase to Versaterm in [footnote 18, p. 335](https://tpsb.ca/wp-content/uploads/2026/10/Public-Minutes-July-23-2026_.pdf#page=335). Preserve the supplier as disclosed and leave the option exercise date unknown.
* [P114, p. 16](https://tpsb.ca/wp-content/uploads/download-manager-files/6dminutes_public_may30.pdf#page=16) approved a $160,000 one-year extension for Leo-Pisces on May 30, 2019, excluding taxes. [Page 395](https://tpsb.ca/wp-content/uploads/download-manager-files/6dminutes_public_may30.pdf#page=395) identifies the successful contractor and RFS `1161250-15B`.

### Purchases under prior approvals

The [2025 disclosure, p. 326](https://tpsb.ca/wp-content/uploads/2026/10/Public-Minutes-July-23-2026_.pdf#page=326) reports purchasing documents and spend. Of its 21 footnoted purchases, eight fall within the scope and period of independently verified authorizations. The review list retains their amounts. For Esri and Pinedale it records the terms of the cited agreements in place of the annual spend. Six other purchases match awards recorded elsewhere. The [agreement notes](tpsb-historical-extensions.md#2025-purchases-under-existing-authority) explain the checks on supplier identity and contract scope.

| 2025 supplier and purchase | Reported spend | Footnote and decision |
| --- | ---: | --- |
| D&R Electronics, vehicle lights and equipment | $286,154 | [4, p. 332](https://tpsb.ca/wp-content/uploads/2026/10/Public-Minutes-July-23-2026_.pdf#page=332) · [P2023-0302-11.0](https://tpsb.ca/wp-content/uploads/2026/04/PUBLIC_MINUTES_MARCH-02.pdf#page=10) |
| Esri Canada, geographic information system | $345,650 | [5, p. 332](https://tpsb.ca/wp-content/uploads/2026/10/Public-Minutes-July-23-2026_.pdf#page=332) · [P2023-0302-9.0](https://tpsb.ca/wp-content/uploads/2026/04/PUBLIC_MINUTES_MARCH-02.pdf#page=8) |
| Infor, time and resource management | $421,339 | [6, p. 333](https://tpsb.ca/wp-content/uploads/2026/10/Public-Minutes-July-23-2026_.pdf#page=333) · [P2024-1112-8.0](https://tpsb.ca/wp-content/uploads/download-manager-files/2cpublic_minutes_nov12.pdf#page=9) |
| Intergraph Canada, dispatch system | $1,347,597 | [7, p. 333](https://tpsb.ca/wp-content/uploads/2026/10/Public-Minutes-July-23-2026_.pdf#page=333) · [P2023-1219-3.0](https://tpsb.ca/wp-content/uploads/2026/04/PUBLIC_MINUTES_DECEMBER19.pdf#page=12) |
| LexisNexis, CopLogic | $36,646 | [8, p. 333](https://tpsb.ca/wp-content/uploads/2026/10/Public-Minutes-July-23-2026_.pdf#page=333) · [P2024-1112-7.0](https://tpsb.ca/wp-content/uploads/download-manager-files/2cpublic_minutes_nov12.pdf#page=8) |
| Oracle, PeopleSoft | $1,384,094 | [15, p. 334](https://tpsb.ca/wp-content/uploads/2026/10/Public-Minutes-July-23-2026_.pdf#page=334) · [P2024-1112-9.0](https://tpsb.ca/wp-content/uploads/download-manager-files/2cpublic_minutes_nov12.pdf#page=9) |
| Versaterm, Versadex | $1,054,855 | [17, p. 335](https://tpsb.ca/wp-content/uploads/2026/10/Public-Minutes-July-23-2026_.pdf#page=335) · [P2024-0624-7.0](https://tpsb.ca/wp-content/uploads/download-manager-files/91public_minutes_june24.pdf#page=7) |
| Pinedale Properties, office and parking | $521,760 | [21, p. 337](https://tpsb.ca/wp-content/uploads/2026/10/Public-Minutes-July-23-2026_.pdf#page=337) · [P2023-0622-7.0](https://tpsb.ca/wp-content/uploads/2026/04/PUBLIC_MINUTES_JUNE22.pdf#page=8) |

For [Versadex, p. 187](https://tpsb.ca/wp-content/uploads/download-manager-files/91public_minutes_june24.pdf#page=187) the two initial years carry estimates of $1,016,173 and $1,077,144 excluding taxes. The $4.45 million ceiling includes two discretionary years. After the eight matches and the separately identified eJust option, the other 12 footnoted observations lack a matching existing award covering the same period and scope, or concern separately authorized purchases. In particular, six ammunition purchases cite one decision, and two bridging contracts cite a different approval. Keep each supplier and amount separate.

The two A.I.M.S. extensions cite `1049674-05` on [p. 107](https://tpsb.ca/wp-content/uploads/download-manager-files/ccpublic_minutes_july29.pdf#page=107) and [p. 88](https://tpsb.ca/wp-content/uploads/download-manager-files/2cpublic_minutes_nov12.pdf#page=88). Their identical supplier and $84,000 amount would collide under one reference in the award table, so the distinct report references remain.

## Two uses of 2016-21

[Twenty-three verified notices](../../scrapers/toronto_bids/data/tpsb_links.toml) connect existing Board records to MERX. Two have gated legacy details. Matching the printed number alone would have assigned the HR award to the communications notice.

The 23 page extracts come from 20 meeting packages. A new link requires a matching SHA-256 for both the extracted text and its complete parent PDF. An old page can remain in the archive after the package changes. In that case the backfill leaves the notice unlinked. It also leaves a notice alone if another competition already uses it for the same buyer.

* The September [RFS for strategic communications](https://www.merx.com/public/supplier/interception/view-notice/879459090) closed September 26. [P266, pp. 114–116](https://tpsb.ca/wp-content/uploads/download-manager-files/51minutes_nov17_public_web.pdf#page=114) records 13 responses, two interviews and one named successful candidate, Sandra Buckler, operating as Mountain Pass Communications. Keep one unpriced response. The approved twelve-month cost was approximately $278,000 including taxes. The option-inclusive estimate is separate.
* The November [RFP for an organizational competency framework](https://www.merx.com/public/supplier/interception/view-notice/879460948) closed November 30. The [original award history, p. 248](https://tpsb.ca/wp-content/uploads/download-manager-files/61minutes_public_august24.pdf#page=248) identifies Korn Ferry Hay Group as the highest-scoring compliant proponent. It gives the contract cost of $200,500 plus taxes without publishing the submitted price. It dates issuance to November 8. MERX dates the posting to November 9.
* [P196, pp. 17–18](https://tpsb.ca/wp-content/uploads/download-manager-files/61minutes_public_august24.pdf#page=17) on August 24, 2017 and [P14, pp. 10–11](https://tpsb.ca/wp-content/uploads/download-manager-files/aeminutes_public_january24.pdf#page=10) on January 24, 2019 approved estimated additional costs of $330,864 and $126,000 including tax. The [2019 history, p. 136](https://tpsb.ca/wp-content/uploads/download-manager-files/aeminutes_public_january24.pdf#page=136) explicitly ties both to the original HR contract. The three approvals share the typed reference `RFP #2016-21`. Do not add the cumulative contract totals again.

## Replay totals

Two import orders on the December 18, 2026 public release, an upgrade of a previously reviewed copy and a rebuild with no prior Police Board or history rows gave identical procurement records. The Board backfill processed 156 reports. Both history imports were enabled.

| Police source | Solicitation rows | Bid observations | Awards or amendments |
| --- | ---: | ---: | ---: |
| `tpsb_board` | 1,052 | 60 | 1,093 |
| `tpsb_history` | 63 | 230 | 79 |
| MERX | 0 | 11 | 241 |
| **Total** | **1,115** | **301** | **1,413** |

The two optional imports cover 66 competitions, including three that share references with later Board decisions. MERX has a separate table of 689 listings. **80** have verified Board links, including the 23 linked through the extracted reports and 57 across the two historical reviews. The 23 links cover 29 awards and 30 bid observations in `tpsb_board`. The notice for 1254865-18 remains unlinked because the dates conflict. The [cargo pants discrepancy](tpsb-submissions.md#two-parts-of-the-cargo-pants-tender) remains open.

A second check used the [December 22 public release](https://github.com/CivicTechTO/toronto-bids-data/releases/tag/latest) generated at 11:11 UTC. It includes the [Exam Solution award](https://www.merx.com/torontopolice/solicitations/Exam-Solution/0000322978) to Terminalfour Solutions Ltd. for $152,650 on October 5, 2026. Both import orders and the rebuild preserved that award, bringing MERX to 242 awards and the Police total to **1,414**. Call, bid and link counts stayed the same.

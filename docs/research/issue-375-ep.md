# Exhibition Place supplier evidence

For [#375](https://github.com/CivicTechTO/toronto-bids/issues/375), the December 17, 2026 review found two historical results sheets on the [publisher's procurement page](https://www.explace.on.ca/about/procurement-opportunities/). The Bonfire listing archive contains 96 notices. Of these, 78 have a public-award indicator, 17 explicitly lack one and one has no observation. The flag alone gives no supplier name, award amount or submission count.

## Standalone tabulations

- The [EP102-2020 results](https://www.explace.on.ca/wp-content/uploads/2020/12/Results-for-EP-102-High-Voltage-Feeders-Replacement.pdf) name three bidders for high voltage feeders. [Addendum 6](https://www.explace.on.ca/wp-content/uploads/2020/12/Addendum-No-6-EP102-2020-high-voltage-feeders.pdf) confirms Wednesday, April 1 at 3 p.m. The results heading misstates the weekday. The [April 27 cancellation](https://www.explace.on.ca/wp-content/uploads/2020/12/Cancellation-Tender-102-2020-High-Voltage-Feeders.pdf) cites lack of funding. Keep the submissions, leave their tax basis unknown and record no award.
- The [EP101-2020 results](https://www.explace.on.ca/wp-content/uploads/2020/12/Results-for-EP-101-2020-Chiller-Replacement.pdf) list two bidders. An [April cancellation](https://www.explace.on.ca/wp-content/uploads/2020/12/Cancellation-Tender-EP101-2020-Chiller-Replacement-Enercare-Centre.pdf) preceded [Board concurrence on October 26](https://secure.toronto.ca/council/agenda-item.do?item=2020.EP14.4). Preserve the [October report's full table, p. 3](https://www.toronto.ca/legdocs/mmis/2020/ep/bgrd/backgroundfile-157467.pdf#page=3), including two non-compliant submissions. Vanguard is printed as $1,808,000 in that table and $1,808,100 on the results sheet. Both name Bird Mechanical at $1,611,868. Keep the contingency separate.

Run in `scrapers/` with `TB_DATA_DIR` set to an archive copy to import the cancelled competition. The importer checks each document against the [reviewed hashes](../../scrapers/toronto_bids/sources/ep_review.py).

```sh
uv run --locked python - <<'PY'
import hashlib, os, pathlib, time
import httpx
from toronto_bids.sources.ep_review import RESULT_FILES, RESULTS_ROOT

folder = pathlib.Path(os.environ["TB_DATA_DIR"]) / "agencies/ep"
folder.mkdir(parents=True, exist_ok=True)
for filename, digest in RESULT_FILES.items():
    path = folder / (digest + ".pdf")
    if not path.exists():
        pdf = httpx.get(RESULTS_ROOT + filename, timeout=60).raise_for_status().content
        if hashlib.sha256(pdf).hexdigest() != digest:
            raise ValueError(f"Changed results evidence in {filename}")
        path.write_bytes(pdf)
        time.sleep(2)
PY
uv run --locked tb import-reviewed ep
```

## Reviewed Board contexts

| Public record | Treatment |
| --- | --- |
| Beanfield walkway | The [April 2019 decision](https://secure.toronto.ca/council/agenda-item.do?item=2019.EP2.10) engaged NORR for $285,450. The [October amendment](https://secure.toronto.ca/council/agenda-item.do?item=2019.EP7.5) expressly extends that contract at an estimated additional cost of $161,150. Retain that qualification in the raw amount. The separately numbered EllisDon construction tender was issued September 16 after prequalification. |
| [Hall A retrofit](https://secure.toronto.ca/council/agenda-item.do?item=2021.EP18.8) | [Table 1](https://www.toronto.ca/legdocs/mmis/2021/ep/bgrd/backgroundfile-167548.pdf#page=3) distinguishes the $767,000 submission and $763,850 adjusted award approved April 14. Stephenson Engineering's $153,300 sole-source work remains separate under its report key. Its contract number and authorization date remain unknown. |
| [North Corridor retrofit](https://secure.toronto.ca/council/agenda-item.do?item=2021.EP20.2) | Use the [report heading](https://www.toronto.ca/legdocs/mmis/2021/ep/bgrd/backgroundfile-172085.pdf#page=1) for both the clipped title and the cached summary. The Board concurred October 29. Both [submitted prices](https://www.toronto.ca/legdocs/mmis/2021/ep/bgrd/backgroundfile-172085.pdf#page=3) exclude HST. The $35,000 additional consultant authorization names no supplier. |
| [Purchasing software](https://secure.toronto.ca/council/agenda-item.do?item=2023.EP2.5) | The [report](https://www.toronto.ca/legdocs/mmis/2023/ep/bgrd/backgroundfile-233915.pdf) confirms a Bonfire implementation and PairSoft statement of work. Keep distinct report keys and the one-time and recurring fee descriptions. No competition identifiers, single contract totals or exact signing dates are established. |
| [Show display services](https://secure.toronto.ca/council/agenda-item.do?item=2024.EP11.7) | The [report, p. 2](https://www.toronto.ca/legdocs/mmis/2024/ep/bgrd/backgroundfile-248282.pdf#page=2) names GES, the only qualifying proponent of three. The other two are unnamed. Do not turn their shared description into one supplier. |
| [Billboard licence](https://secure.toronto.ca/council/agenda-item.do?item=2025.EP18.12) | The negotiated Astral licence and earlier Clarity agreement generate revenue. Neither establishes a purchase or tender submission. Preserve the source report and exclude both from supplier spending and bids. |

## Competition identity and publication limits

The [reviewed links](../../scrapers/toronto_bids/data/ep_links.toml) connect **39 of 96 notices** to Board supplier evidence. Each match requires the original listing URL, listing number, full closing timestamp, both titles and the archived Board PDF digest. Thirty-six reports print the competition number. Of these, 35 agree on closing date. For [RFQ 2024-08, p. 3](https://www.toronto.ca/legdocs/mmis/2025/ep/bgrd/backgroundfile-252590.pdf#page=3), both the title and identifier match exactly and only the listing records the close. The [Princes’ Gates report](https://www.toronto.ca/legdocs/mmis/2027/ep/bgrd/backgroundfile-291419.pdf) documents delegated authorization for EP109-2026 even though its listing has no public-award flag. Page 1 gives both November 3 and 5, 2026, so the exact date remains unknown.

Three reports omit the competition number. For each closing day below, the archive contains just one Exhibition Place notice and one Board call, and both describe the same service. Keep the Board report URL as the competition key. A second listing with the same normalized reference blocks a new match.

| Archived notice | Close | Board evidence |
| --- | --- | --- |
| [RFP #2023-01](https://explace.bonfirehub.ca/opportunities/65245) | April 27, 2023 | [Security services, p. 2](https://www.toronto.ca/legdocs/mmis/2023/ep/bgrd/backgroundfile-236842.pdf#page=2) identifies the platform and lists all eight submissions. |
| [EXP 2025-09](https://explace.bonfirehub.ca/opportunities/96351) | August 25, 2025 | [Electrical, mechanical and exhibitor services, p. 1](https://www.toronto.ca/legdocs/mmis/2025/ep/bgrd/backgroundfile-258607.pdf#page=1) gives the deadline. [Page 3](https://www.toronto.ca/legdocs/mmis/2025/ep/bgrd/backgroundfile-258607.pdf#page=3) identifies ShowTech as successful. |
| [EXP2026-02](https://explace.bonfirehub.ca/opportunities/105236) | April 30, 2026 | [Strategic planning facilitator, p. 2](https://www.toronto.ca/legdocs/mmis/2026/ep/bgrd/backgroundfile-290544.pdf#page=2) identifies the April 13 RFP, five responses and the selection of Optimus. |

Before importing original cancellations, the other 57 notices include 40 with a public-award indicator, 16 without and one with no observation. Two have matching numbers but conflicting closing dates. [EP106-2023](https://www.toronto.ca/legdocs/mmis/2023/ep/bgrd/backgroundfile-238906.pdf#page=3) gives June 20 in the report and June 29 in the listing. [EP105-2026](https://www.toronto.ca/legdocs/mmis/2026/ep/bgrd/backgroundfile-287714.pdf#page=3) gives April 16 and April 20 respectively. Its earlier March 10 call had no compliant bid. Neither conflict is resolved by a dated addendum in the reviewed records. Shared titles or dates alone do not establish that a notice and a Board contract are the same purchase.

## Board decisions and repeated reports

The [review register](../../scrapers/toronto_bids/data/ep_decisions.toml) records the staff report number, hash, original observations and corresponding City item. Where the report gives an explicit delegated approval date, use it. Otherwise use the single-day Board decision or concurrence where established. Keep the PDF alongside the decision. A multi-day Council session alone leaves the exact day unknown.

* The [April 10, 2019 amended decision](https://secure.toronto.ca/council/agenda-item.do?item=2019.EP2.15) names GDI, Kleenway and Impact. The [original report](https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-131329.pdf#page=2) and [supplement](https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-131816.pdf#page=2) cover one March 5 call and four submissions. Eco Living failed the fair-wage requirement. The $770,487 annual recoverable labour expense covers all providers together. None has a separate award amount.
* The [locksmith](https://www.toronto.ca/legdocs/mmis/2021/ep/bgrd/backgroundfile-165301.pdf#page=2) and [fire protection](https://www.toronto.ca/legdocs/mmis/2021/ep/bgrd/backgroundfile-165305.pdf#page=2) reports both print EPRFQ 2021-36024. The Board approved [BG Distribution](https://secure.toronto.ca/council/agenda-item.do?item=2021.EP17.4) and [Troy Life & Fire Safety](https://secure.toronto.ca/council/agenda-item.do?item=2021.EP17.5) in separate decisions. Keep the March 16 and March 18 competitions under those two item numbers.
* Four updates repeat [Optimus SBR’s 2022–2026 planning contract](https://www.toronto.ca/legdocs/mmis/2021/ep/bgrd/backgroundfile-163454.pdf#page=3). Preserve the six proposals and $73,450 fixed fee once. [The 2027–2031 plan](https://www.toronto.ca/legdocs/mmis/2026/ep/bgrd/backgroundfile-290544.pdf#page=2) followed a separate 2026 RFP. Only Optimus is identified among five respondents. Updates about [Greek Gods relocation](https://secure.toronto.ca/council/agenda-item.do?item=2022.EP25.4), [the Indigenous Feature Wall](https://secure.toronto.ca/council/agenda-item.do?item=2024.EP9.4) and [lighting](https://secure.toronto.ca/council/agenda-item.do?item=2025.EP18.3) also repeat earlier awards. Suppressing those repetitions requires the primary report in the same replay.
* The [Ontario Line presentation](https://www.toronto.ca/legdocs/mmis/2023/ep/bgrd/backgroundfile-230443.pdf) describes $6 billion and $9 billion contracts awarded by Infrastructure Ontario and Metrolinx. The [Gardiner update](https://secure.toronto.ca/council/agenda-item.do?item=2025.EP16.18) concerns City construction. Exclude those other buyers’ contracts, repeated annual service tariffs and billboard rents. For competitive leases and sponsorships, retain published selections and proposals without booking incoming rent as supplier spending.
* The [ATM report, pp. 2–3](https://www.toronto.ca/legdocs/mmis/2020/ep/bgrd/backgroundfile-147853.pdf#page=3) and [soft drink report, p. 2](https://www.toronto.ca/legdocs/mmis/2020/ep/bgrd/backgroundfile-147849.pdf#page=2) explicitly identify six firms that declined to submit. Count them as `no_bid`. The [revised ShowTech report](https://www.toronto.ca/legdocs/mmis/2025/ep/bgrd/backgroundfile-258607.pdf) identifies three site visitors. Only [ShowTech’s selection](https://secure.toronto.ca/council/agenda-item.do?item=2025.EX27.12) establishes participation. The attached terms repeat that agreement.
* At the December 17 check, [2027.EP1.3](https://secure.toronto.ca/council/agenda-item.do?item=2027.EP1.3) was still awaiting consideration. Retain the three cable quotations. The $498,750 Anixter recommendation and the project budget alone cannot establish an award.

## Price evidence

Preserve the submitted column and its published tax basis. For example, [Vanguard submitted $449,000](https://www.toronto.ca/legdocs/mmis/2023/ep/bgrd/backgroundfile-238908.pdf#page=2) before negotiation to $422,000. [The engineering review](https://www.toronto.ca/legdocs/mmis/2021/ep/bgrd/backgroundfile-165307.pdf#page=2) lists one quotation and one no-bid. Its $115,000 annual projection supplies no bid price. [Council’s Noventa authority](https://secure.toronto.ca/council/agenda-item.do?item=2025.MM29.13) describes anticipated spending over 30 years. Qualified estimates stay in text. [The conservation proposal](https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-137219.pdf#page=4) quotes $16,500. [The Board report](https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-137218.pdf#page=2) confirms the consultant and completed work without specifying the final fee.

The [Carillon decision](https://secure.toronto.ca/council/agenda-item.do?item=2019.EP3.17) divides Colonial’s work between $383,000 and $464,030 subject to the following budget. [The later capital report](https://www.toronto.ca/legdocs/mmis/2021/ep/bgrd/backgroundfile-165419.pdf) records Phase II underway. Preserve malformed prices exactly, including Heritage’s `$1,275.000.00` and [Black & McDonald’s `$1,479,386,.57`](https://www.toronto.ca/legdocs/mmis/2025/ep/bgrd/backgroundfile-254543.pdf). Neither has a reliable numeric submission.

The [EP107-2021 rooftop tender, pp. 2–3](https://www.toronto.ca/legdocs/mmis/2021/ep/bgrd/backgroundfile-172088.pdf#page=3) discloses Cimco’s $548,768.00 base bid before HST. The asterisk marks a failure to meet tender price detail requirements. Preserve the price and the non-compliant status.

### Separate phases and options

For [EP106-2025](https://secure.toronto.ca/council/agenda-item.do?item=2025.EP16.20), the Board approved two phases for Triumph, with Phase 2 subject to budget approval. [The 2025 year-end report, p. 2](https://www.toronto.ca/legdocs/mmis/2026/ep/bgrd/backgroundfile-285757.pdf#page=2) confirms completion of both. The [two published tables, p. 3](https://www.toronto.ca/legdocs/mmis/2025/ep/bgrd/backgroundfile-254716.pdf#page=3) give six compliant bidders and twelve prices before HST. The bidder order changes between tables. Match by name and store the received price for each phase under its own `lot`. The two awards carry the same phase labels.

| Bidder | Phase 1 | Phase 2 |
| --- | ---: | ---: |
| Triumph Roofing & Sheet Metal | $7,957,038.00 | $6,629,123.00 |
| Flynn Canada | $8,408,420.00 | $7,548,455.00 |
| Atlas-Apex Roofing | $8,746,930.60 | $7,050,109.80 |
| Trio Roofing System | $9,354,500.00 | $6,984,500.00 |
| Bothwell-Accurate | $10,680,369.00 | $7,799,259.00 |
| Semple Gooder Roofing | $11,427,553.00 | $8,612,482.00 corrected to $8,612,582.00 |

Nine further tables disclose 39 separately priced items or groups of options, all before HST. Use `lot` to distinguish the base from each published additional column. Only create a price where the report supplies one. Preserve a single award covering several items when the Board approved a single contract amount.

| Submission table | Additional prices | Scope and qualifications |
| --- | ---: | --- |
| [Carillon, p. 3](https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-133690.pdf#page=3) | 4 | Strikers, console, keyboard and lightning protection. Colonial quoted $633,700 base and $213,330 additional. The Board divided the award into different amounts by funding phase. |
| [EP103-2023, p. 3](https://www.toronto.ca/legdocs/mmis/2023/ep/bgrd/backgroundfile-236829.pdf#page=3) | 4 | Reflective cap sheet and extended warranty. |
| [EP102-2023, p. 3](https://www.toronto.ca/legdocs/mmis/2023/ep/bgrd/backgroundfile-236830.pdf#page=3) | 4 | Green roof, walkway, flashing and ladders. |
| [EP106-2023, p. 3](https://www.toronto.ca/legdocs/mmis/2023/ep/bgrd/backgroundfile-238906.pdf#page=3) | 1 | Only CMS has a published additional price for Better Living Centre lighting. |
| [EP104-2024, pp. 2–3](https://www.toronto.ca/legdocs/mmis/2024/ep/bgrd/backgroundfile-244929.pdf#page=2) | 9 | Reflective cap sheet and extended warranty. |
| [EP106-2024, pp. 2–3](https://www.toronto.ca/legdocs/mmis/2024/ep/bgrd/backgroundfile-245978.pdf#page=2) | 3 | Better Living Centre, South Pathway and Coliseum lighting. |
| [EP101-2026, p. 3](https://www.toronto.ca/legdocs/mmis/2026/ep/bgrd/backgroundfile-285780.pdf#page=3) | 4 | Carpet, ceiling tiles, audio and projector mounting. Century’s $1,174,470.00 base plus $191,608.16 exceeds the printed $1,366,078.15 award by one cent. Keep all three amounts as published. |
| [EP104-2026, p. 3](https://www.toronto.ca/legdocs/mmis/2026/ep/bgrd/backgroundfile-285781.pdf#page=3) | 7 | Item 3.3, Vehicle Maintenance Garage metal siding. Two disqualified bidders have no published prices. |
| [EP107-2026, p. 3](https://www.toronto.ca/legdocs/mmis/2026/ep/bgrd/backgroundfile-287887.pdf#page=3) | 3 | Item A1. The adjustment marks apply only to the base prices of 360 Advanced Security and CMS. |

Do not add together a submitted price and its breakdown. The [snow clearing evaluation, pp. 2–3](https://www.toronto.ca/legdocs/mmis/2023/ep/bgrd/backgroundfile-241069.pdf#page=2) already includes equipment rental, estimated labour and a cash allowance in each six-month estimate.

## Earlier approvals and original tenders

The December 18 review added [a separate historical import](../../scrapers/toronto_bids/sources/ep_history.py). It verifies the bytes of 99 Board PDFs in `$TB_DATA_DIR/agencies/ep/<sha256>.pdf`. `ep_history.REPORTS` lists the addresses and digests. With the 96 archived notices present, `uv run --locked tb import-reviewed ep-history` adds **65 solicitation records, 300 bid observations and 51 awards** under `ep_history`. The [original schedules and minutes](ep-original-schedules.md) supply 123 of the observations and correct dates in the later histories. The [earlier tenders and service contracts](ep-capital-tenders.md) add 176 observations, including an explicit no-bid for one option year. The remaining observation is the Bandshell expression of interest. The 71 supplemental documents are registered outside the active Board extraction corpus. Already reviewed histories retain their report URL and physical page keys. A later procurement never supplies the earlier term’s price or roster.

### Earlier service appointments

Physical page 2 of each report identifies an earlier approval. The 19 service histories name 20 recipients. Short names such as CEE, Superior and Battista follow the earlier decision text. The dates below use the original votes where available. The [review notes](ep-original-schedules.md#dates-and-partial-outcomes) list the conflicting dates from the later histories.

| Board approval | Earlier scope and recipient | Supporting report |
| --- | --- | --- |
| October 25, 2013 | Elevator and escalator services, CEE | [133687](https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-133687.pdf#page=2) |
| April 24, 2015 | Partitions, Corflex Partitions Inc. · Building automation, Johnson Controls · Housekeeping, Kleenway (primary) and Impact Cleaning Services (supporting) | [124442](https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-124442.pdf#page=2), [131378](https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-131378.pdf#page=2) and [131329](https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-131329.pdf#page=2) |
| September 4, 2015 | HVAC, Superior · CCTV, AC Technical Systems Ltd. · Thermal insulation, Furcon · Pest control, Steritech | [131379](https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-131379.pdf#page=2), [133755](https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-133755.pdf#page=2), [133688](https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-133688.pdf#page=2) and [133689](https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-133689.pdf#page=2) |
| October 23, 2015 | Hardware and building products, Rona Inc. | [137211](https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-137211.pdf#page=2) |
| December 4, 2015 | Janitorial products, Mister Chemical · Uniforms, Five Star | [137212](https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-137212.pdf#page=2) and [137213](https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-137213.pdf#page=2) |
| February 12, 2016 | Sheet metal services, De Courcy Steel Ltd. | [147855](https://www.toronto.ca/legdocs/mmis/2020/ep/bgrd/backgroundfile-147855.pdf#page=2) |
| March 24, 2016 | HVAC filters, Dafco Filtration Group · Communications, Mobile Business Communications Ltd. | [147856](https://www.toronto.ca/legdocs/mmis/2020/ep/bgrd/backgroundfile-147856.pdf#page=2) and [124443](https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-124443.pdf#page=2) |
| May 18, 2017 | Engineering safety reviews, 2122654 Ontario Inc. | [165307](https://www.toronto.ca/legdocs/mmis/2021/ep/bgrd/backgroundfile-165307.pdf#page=2) |
| July 27, 2017 | Locksmith supplies, Hardware Agencies · Fire protection, Troy Life and Fire Safety Ltd | [165301](https://www.toronto.ca/legdocs/mmis/2021/ep/bgrd/backgroundfile-165301.pdf#page=2) and [165305](https://www.toronto.ca/legdocs/mmis/2021/ep/bgrd/backgroundfile-165305.pdf#page=2) |
| November 2018, day disputed | Asphalt patch repairs, Battista | [252590](https://www.toronto.ca/legdocs/mmis/2025/ep/bgrd/backgroundfile-252590.pdf#page=2) |
| November 15, 2018 | Snow removal, R. Galati Contracting Ltd. | [241069](https://www.toronto.ca/legdocs/mmis/2023/ep/bgrd/backgroundfile-241069.pdf#page=2) |

The three 2017 histories name the recipients and dates. The surrounding service descriptions and references to the original reports supply the scopes. The locksmith and snow reports explicitly cite 2017.EP5.18 and 2018.EP15.19. A record under either earlier item requires review before importing these selections.

### Consultant engagements and restaurant lease

* The Board engaged [fsSTRATEGY on May 25, 2012](https://www.toronto.ca/legdocs/mmis/2022/ep/bgrd/backgroundfile-223087.pdf#page=3) to help issue the food and beverage RFP. The resulting food service agreement belongs to a different provider.
* The [later parking study history](https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-133691.pdf#page=2) names WSP Canada Inc. The Board approved the engagement on [April 24, 2015](https://www.explace.on.ca/files/file/58c6b6eccd022/1-Minutes-April-24-15.pdf#page=3). Page 3 of the later history confirms that MLSE funded it. [WSP’s traffic plan for TFC matches](https://www.toronto.ca/legdocs/mmis/2021/ep/bgrd/backgroundfile-167525.pdf#page=3) concerns a separate assignment with no stated approval date.
* [NORR Limited’s January 30, 2018 approval](https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-131392.pdf#page=2) covers the [site plan application](https://secure.toronto.ca/council/agenda-item.do?item=2018.EP8.3) at a ceiling of $186,515. The 2019 construction services and amendment remain together under their existing key.
* [Odgers Berndston](https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-133728.pdf#page=1) assisted with CEO recruitment. [HLT Advisory Inc, pp. 2 and 7](https://www.toronto.ca/legdocs/mmis/2024/ep/bgrd/backgroundfile-248231.pdf#page=2) studied the economic impact of 2023 events. Both reports establish retention without the fee or approval day. The HLT report supplies no identifier or deadline connecting it to EXP 2023-16.
* For the 2002 Bandshell Park expression of interest, [the lease report, pp. 1 and 3](https://www.toronto.ca/legdocs/mmis/2025/ep/bgrd/backgroundfile-259485.pdf#page=3) identifies 1475530 Ontario Inc. as the only restaurant proponent and selected tenant. The Board approved the amended report on April 25, 2003. Council approved during June 24–26, 2003. The lease was executed February 1, 2005. Keep one unpriced proposal and one selection dated to the Board approval. The tenant’s own improvements, rent and proposed 2025 agreement add no procurement amounts.

### Cancelled first rounds

[Security Office renovations, p. 2](https://www.toronto.ca/legdocs/mmis/2024/ep/bgrd/backgroundfile-249268.pdf#page=2) and [parking lot CP853, p. 3](https://www.toronto.ca/legdocs/mmis/2026/ep/bgrd/backgroundfile-287714.pdf#page=3) each document an original tender that received no compliant bid. The archived notices identify them as cancelled. Neither report gives the original submission count. No bid, no-bid or award line is added to either first round.

| Original notice | Issue and close | Reissue |
| --- | --- | --- |
| EP109-2024 | July 25 and August 14, 2024 | EP110-2024 |
| EP103-2026 | February 12 and March 10, 2026 | EP105-2026 |

Each original requires its reviewed notice URL, title, reference, exact closing timestamp and cancellation metadata. A second notice with that number or same closing day blocks the link. With no matching notice in a fresh archive the importer omits that first round. These two links bring coverage to **41 of 96 notices**. The remaining 55 include 40 with a public-award indicator, 14 without and one unobserved.

## Beanfield walkway qualification

For [#302](https://github.com/CivicTechTO/toronto-bids/issues/302), the [walkway report, page 6](https://www.toronto.ca/legdocs/mmis/2019/ep/bgrd/backgroundfile-139154.pdf#page=6) separates the August 21, 2019 prequalification from the September 16 tender. Seven firms downloaded the documents. Two applied. Only EllisDon Civil Limited qualified. Its October 15 tender was **$4,365,534 excluding HST**. The [October 24 decision](https://secure.toronto.ca/council/agenda-item.do?item=2019.EP7.5) also amended NORR's separate consulting agreement.

The unpriced observation uses the `Prequalification` lot and `Prequalification passed` stage. The tender retains its original price and key. These two observations represent one named participant. The report leaves the other applicant unnamed, so the application count still needs review.

## Replay

On an archive copy, run `uv run --locked tb extract --corpus ep --limit 0 --backfill` from `scrapers/`. Two replays of 242 cached documents on a December 22 release copy produced **102 Board solicitations, 304 bid observations including nine explicit no-bids, and 107 award records**. Of the 223 priced observations, 221 have numeric values. The 45 additional phase or option prices all belong to existing bidders. Count distinct bidder names within each competition and exclude `no_bid` when measuring participation. The standalone import adds one cancelled solicitation and three bids under `ep_results`.

The cleanup retires 32 empty meeting references and ten legacy aliases or placeholders, including three contract numbers whose purchases already have a more specific active key. Legacy rows must match their original titles and have no dates, portal links, bids or awards. Thirty-three truncated titles now use the corresponding project descriptions. No Board solicitation in the reviewed copies lacks both bids and awards. Source documents and cached extractions remain intact.

The earlier December 18 rehearsal predates the walkway qualification. The Board replay and both reviewed imports ran in opposite orders on two release copies, then ran again. Both orders and an upgrade of the [original schedules](ep-original-schedules.md) produced **168 solicitation records, 606 bid observations and 158 awards**. The [chiller correction](ep-city-tender-169.md) also ran in both orders and affected only the derived City link and title. The second reviewed imports added nothing. The 96 archived notices and cached extractions stayed unchanged.

The [City consulting registers](ep-consulting.md) add 74 orders with named consultants, taking the combined totals to **242 solicitations, 606 bid observations and 232 awards**. Run `uv run --locked tb import-reviewed ep-consulting` after staging the five workbooks. The order records keep payments and contract dates separate from award amounts and dates.

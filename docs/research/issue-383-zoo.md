# Toronto Zoo historical contracts and price schedules

[Issue #383](https://github.com/CivicTechTO/toronto-bids/issues/383) asks how to resolve historical supplier identities without counting the same decision twice. The December 18, 2026 offline rehearsal produced **110 procurement and order references, 173 bid observations and 108 award records**. The 127 archived portal notices include 19 linked to Board calls and two linked to separate [consulting orders](zoo-consulting.md). The [Board review](zoo-decisions.md) explains the portal matches, amended commitments and calls with no named suppliers.

One submission can have several published prices. The 173 observations represent 134 distinct pairs of procurement reference and printed bidder name, including six explicit no-bids. Of the 173 rows, 147 have numeric prices. Fourteen separate schedules identify 72 respondents across 101 observations. The [reviewed tables](../../scrapers/toronto_bids/data/zoo_review.toml) bind each change to the report URL and SHA-256.

## Historical identity audit

The [identity fixture](../../scrapers/tests/fixtures/agencies/zoo_ep_identity_holds_2026-10-30.json) marks 31 Zoo contract positions in nine PDFs. This includes the two confirmations discussed separately from the 29 unresolved contexts in [#282](https://github.com/CivicTechTO/toronto-bids/issues/282). The positions below are the fixture’s zero-based indexes. PDF pages are one-based. Multiple agenda copies can describe one purchase.

| Report and positions | Outcome |
| --- | --- |
| [76755](https://www.toronto.ca/legdocs/mmis/2015/zb/bgrd/backgroundfile-76755.pdf), 1–3 | Index 1 describes the Compass agreement on page 3. [2014.ZB36.3](https://secure.toronto.ca/council/agenda-item.do?item=2014.ZB36.3) identifies RFP #40 (2014-10). The $3 million came from Compass. Indexes 2 and 3 on pages 1–2 describe two governance studies. The purchase orders below identify the three engagements. |
| [83357](https://www.toronto.ca/legdocs/mmis/2015/zb/bgrd/backgroundfile-83357.pdf), 0, 2, 3 | Pages 1, 23 and 29 describe KPMG, PwC and Ernst & Young work for a City shared-services initiative. Inclusion in a Zoo agenda supplies no Zoo contract. |
| [83331](https://www.toronto.ca/legdocs/mmis/2015/zb/bgrd/backgroundfile-83331.pdf), 0–2 and [90659](https://www.toronto.ca/legdocs/mmis/2016/zb/bgrd/backgroundfile-90659.pdf), 0–1 | The [June 19, 2015 approval](https://secure.toronto.ca/council/agenda-item.do?item=2015.ZB4.4) already covers MMM Group’s master plan. The [archived RFP 01 (2015-03)](zoo-calls.md) identifies the CCI Group building audit on pages 3 and 1 respectively. Both describe one selection. The $460,000 hoofstock entry on page 6 of 83331 lacks a named contractor. |
| [103389](https://www.toronto.ca/legdocs/mmis/2017/zb/bgrd/backgroundfile-103389.pdf), [124311](https://www.toronto.ca/legdocs/mmis/2019/zb/bgrd/backgroundfile-124311.pdf) and [126677](https://www.toronto.ca/legdocs/mmis/2019/zb/bgrd/backgroundfile-126677.pdf), 0–1 in each | Page 1 in each report gives annual spending limits for Grey and Zenith. The 2019 items repeat the same authorizations. No fresh competition or call-specific award is identified. |
| [124291](https://www.toronto.ca/legdocs/mmis/2019/zb/bgrd/backgroundfile-124291.pdf), 0–9 and [126705](https://www.toronto.ca/legdocs/mmis/2019/zb/bgrd/backgroundfile-126705.pdf), 0, 5, 8, 11 | Existing decisions cover [Zeidler](https://secure.toronto.ca/council/agenda-item.do?item=2018.ZB24.17), [Precise ParkLink](https://secure.toronto.ca/council/agenda-item.do?item=2018.ZB24.10) and [Tri-Unite](https://secure.toronto.ca/council/agenda-item.do?item=2018.ZB24.4). Page 6 names DASD without an independent originating reference for the amphibian exhibit. The generator design, building software, site study and washroom entries lack named submissions. [Later consulting orders](zoo-consulting.md#case-findings) identify WSP for the site services study and Julius Horvath for washroom design. Their originating RFPs remain unconfirmed. The original [wayfinding](https://secure.toronto.ca/council/agenda-item.do?item=2019.ZB2.5) and [Zoomobile](https://secure.toronto.ca/council/agenda-item.do?item=2019.ZB2.4) packages supply those bids. |

The [Zoo’s original competitions](zoo-calls.md) identify eight additional calls without named submissions. These include the two unsuccessful 2018 site services rounds, separate from the 2019 order. Run `uv run --locked tb import-reviewed zoo-calls` with the verified files.

## Earlier RFP selections

Two reports explicitly identify an earlier selection. Both lack a call number, price, award date and list of bidders. Each report supplies one unpriced award. The [archived calls](zoo-calls.md) replace the two fallback references with RFP 63 (2014-12) and RFP 04 (2021-02) when verified. The Board replay checks the archived report URL and digest even when there is no model extraction. A matching extraction later contributes the same record once. A conflicting supplier, price or bid list stops the rebuild for review.

* [Fundraising board recruitment, p. 1](https://www.toronto.ca/legdocs/mmis/2016/zb/bgrd/backgroundfile-93485.pdf) says the Zoo contracted Boyden Ltd. after an RFP. July 15, 2014 authorized the search and December 3, 2015 was a progress update. The [2017 CEO search, p. 2](https://www.toronto.ca/legdocs/mmis/2017/zb/bgrd/backgroundfile-109378.pdf#page=2) was a separate engagement.
* [Strategic communications, pp. 15–16](https://www.toronto.ca/legdocs/mmis/2022/zb/bgrd/backgroundfile-199184.pdf#page=15) names Brizicam as the official livecam service provider selected through an RFP. Zoolife is the platform. The [2020 pilot, p. 12](https://www.toronto.ca/legdocs/mmis/2021/zb/bgrd/backgroundfile-164264.pdf#page=12) predates that competition.

## Consulting orders

The [Zoo governance summary, pp. 1–2](https://www.toronto.ca/legdocs/mmis/2015/zb/bgrd/backgroundfile-76755.pdf) names Mansfield Communications and Schultz & Williams in the first review and MNP in the second. The [2012 presentation](https://secure.toronto.ca/council/agenda-item.do?item=2012.ZB15.1) and [MNP’s August 2013 report](https://www.toronto.ca/legdocs/mmis/2013/ex/bgrd/backgroundfile-61652.pdf) confirm the two scopes. Each row below preserves one published group of order numbers. These records give annual expenditure, balances and a combined contract or order date. Leave award amounts and effective award dates empty.

| Published order numbers | Independent evidence |
| --- | --- |
| `PO0041449 PO0040952` | [2012 operating register, p. 15](https://www.toronto.ca/legdocs/mmis/2013/gm/bgrd/backgroundfile-58478.pdf#page=15) lists Mansfield Communications for strategic advice in the Zoo governance study. Page 21 concerns a separate communications assignment. |
| `PO0043620` | [Page 15](https://www.toronto.ca/legdocs/mmis/2013/gm/bgrd/backgroundfile-58478.pdf#page=15) identifies Schultz & Williams for the governance review and projections. The [2013 completion entry, p. 16](https://www.toronto.ca/legdocs/mmis/2014/gm/bgrd/backgroundfile-68725.pdf#page=16) repeats that PO. |
| `PO0043345 PO0044164 PO0048324` | [2013 operating register, p. 16](https://www.toronto.ca/legdocs/mmis/2014/gm/bgrd/backgroundfile-68725.pdf#page=16) prints Meyers Norris Penny on one line for the proposed new governance model. The City register’s January 2012 date predates the second phase described by the Zoo. |
| `0063706` | The [2016 capital register, p. 13](https://www.toronto.ca/legdocs/mmis/2017/gm/bgrd/backgroundfile-103890.pdf#page=13) identifies Balind Architect Inc. for the outdoor orangutan exhibit. The [2018 replacement report, p. 1](https://www.toronto.ca/legdocs/mmis/2018/zb/bgrd/backgroundfile-122143.pdf) confirms the original design award in 2016 and explains why Zeidler later took over. |

Page 13 of the [capital register](https://www.toronto.ca/legdocs/mmis/2017/gm/bgrd/backgroundfile-103890.pdf#page=13) also confirms MMM Group’s master plan under order `0057290`, dated June 24, 2015. Retain the [June 19 Board approval](https://secure.toronto.ca/council/agenda-item.do?item=2015.ZB4.4) as the sole award for RFP 02 (2015-03).

Two other reports clarify design work. The [shared facility report, p. 3](https://www.toronto.ca/legdocs/mmis/2017/zb/bgrd/backgroundfile-101530.pdf#page=3) prints Diamond Schmidt Architects Inc. Its [attached study, p. 11](https://www.toronto.ca/legdocs/mmis/2017/zb/bgrd/backgroundfile-101531.pdf#page=11) spells Schmitt and supplies RFP 07 (2015-01). Keep the staff report’s supplier spelling. April 2015 dates the work. A [2022 report, p. 2](https://www.toronto.ca/legdocs/mmis/2022/zb/bgrd/backgroundfile-198938.pdf#page=2) confirms a September 2020 design contract with a consortium led by Mandaworks. The [completed plan, p. 16](https://www.toronto.ca/legdocs/mmis/2022/zb/bgrd/backgroundfile-221856.pdf#page=16) credits the team. Record the lead once, separately from MMM Group’s 2015 contract.

## Beverage supply

[Page 1 of the 2010 report](https://www.toronto.ca/legdocs/mmis/2010/zb/bgrd/backgroundfile-33285.pdf) identifies the two submissions to RFP #117 (2010-07) from Coca-Cola Bottling Company and The Pepsi Bottling Group. The Board [approved Coca-Cola’s original five-year term on August 24, 2010](https://secure.toronto.ca/council/agenda-item.do?item=2010.ZB7.19) and [renewed it September 10, 2015](https://secure.toronto.ca/council/agenda-item.do?item=2015.ZB5.12). Both decisions stay unpriced. The [renewal report](https://www.toronto.ca/legdocs/mmis/2015/zb/bgrd/backgroundfile-83363.pdf) describes sponsorship, incentives and income to the Zoo. The renewal adds no bidders.

## Wildlife Health Centre

The [tender report, p. 2](https://www.toronto.ca/legdocs/mmis/2014/zb/bgrd/backgroundfile-73813.pdf#page=2) dates RFT #47 (2014-09) to September 30 through November 6, 2014. Of seven prequalified general contractors, six submitted. [Page 4](https://www.toronto.ca/legdocs/mmis/2014/zb/bgrd/backgroundfile-73813.pdf#page=4) prints full and reduced scope alternatives including applicable taxes, plus an explicit no-bid for Bird Construction Group. Keep both alternatives per submitting firm. The intermediate scope reductions are deductions.

Page 2 also identifies a 2010 design consortium of Diamond & Schmitt Architects and Design Level of Cincinnati. It gives no lead firm, call number, price or precise award date. Keep that work separate from both the construction tender and the 2015 shared facility study. The consortium description supplies no basis for separate awards to its members.

The [November 27 Board vote](https://secure.toronto.ca/council/agenda-item.do?item=2014.ZB36.2) recommended Gillam Group Inc. at $16,124,944 plus allowances and contingency, conditional on Council funding. The [December 4 report, pp. 2–3](https://www.toronto.ca/legdocs/mmis/2015/cc/bgrd/backgroundfile-73960.pdf#page=2) confirms the selection. On [December 11, 2014](https://secure.toronto.ca/council/agenda-item.do?item=2015.CC2.2), Council approved the capital budget increase to $18.035 million. The [Zoo update, p. 4](https://www.toronto.ca/legdocs/mmis/2015/zb/bgrd/backgroundfile-81245.pdf#page=4) dates the award to December while page 5 says November. Retain one confirmed Gillam award with its date and value unspecified. The [May agenda copy](https://www.toronto.ca/legdocs/mmis/2015/zb/bgrd/backgroundfile-80353.pdf) has identical bytes. The historical schedule alone supplies only the submissions.

## Submitted prices and phased commitments

The bid table uses `lot` for the named scope, `price_header` for the printed column and `result_stage` to distinguish alternatives from components. The importer checks each set of components against the published total. The total remains in the extraction cache. Adding the total to its own components would count the work twice.

| Source | Recorded scope |
| --- | --- |
| [Wayfinding, p. 3](https://www.toronto.ca/legdocs/mmis/2019/zb/bgrd/backgroundfile-126679.pdf#page=3) | Four firms each quote full and partial alternatives. The [Board chose the partial scope](https://secure.toronto.ca/council/agenda-item.do?item=2019.ZB2.5) at $491,997. Two firms explicitly did not submit. The printed columns exclude taxes while the approval includes them, so leave the normalized tax basis blank. |
| [Member and Guest Services roof](https://www.toronto.ca/legdocs/mmis/2023/zb/bgrd/backgroundfile-239178.pdf) | Six base prices and six sets of recommended extras. Provincial’s two prices total $1,161,450. Keep the [separate Board commitment](https://secure.toronto.ca/council/agenda-item.do?item=2023.ZB5.3) of $1,119,950. The table does not establish that every recommended extra was approved. |
| [Washroom renovation](https://www.toronto.ca/legdocs/mmis/2023/zb/bgrd/backgroundfile-240009.pdf) | Five prices for Simba and five for Canadian Domain Zoomobile Station. Three non-compliant firms have one unpriced entry each. The [award](https://secure.toronto.ca/council/agenda-item.do?item=2023.ZB6.7) matches Norfield’s two components totaling $642,773.05. |
| [Shop modifications](https://www.toronto.ca/legdocs/mmis/2024/zb/bgrd/backgroundfile-249991.pdf) | Nine firms quote welding, paint and exhibit design separately. All 27 components balance, including West Metro’s printed total `$1,571,600.0`. The [November 18, 2024 decision](https://secure.toronto.ca/council/agenda-item.do?item=2024.ZB13.3) approves one $1,241,678.75 award. |

The [wayfinding narrative, p. 2](https://www.toronto.ca/legdocs/mmis/2019/zb/bgrd/backgroundfile-126679.pdf#page=2) names Pacific Sign Group Inc. where the printed schedule on page 3 lists Knight Signs. The [earlier copy](https://www.toronto.ca/legdocs/mmis/2019/zb/bgrd/backgroundfile-124312.pdf#page=2) repeats the discrepancy. Keep Knight Signs with its printed prices. Neither report establishes an alias or a fifth submission.

The [2021 roof report, pp. 1–3](https://www.toronto.ca/legdocs/mmis/2021/zb/bgrd/backgroundfile-165225.pdf) discloses five bulk submissions and three awards to Provincial Roofing. Canopy Classroom received $94,699.65 late in 2020, with no specific month, and Education received $356,622.35 in March 2021. The [April 13, 2021 decision](https://secure.toronto.ca/council/agenda-item.do?item=2021.ZB15.4) approved Giraffe House for $313,558.05. The interim subtotal of $451,322 and combined $764,880.05 are checks on those amounts. Neither creates an extra commitment.

## Additional consulting orders

The [consulting register review](zoo-consulting.md) adds 45 distinct supplier records without bid prices, award values or inferred decision dates. The accompanying command is `uv run --locked tb import-reviewed zoo-consulting` after [preparing the verified files](zoo-consulting.md#reproduce-the-review). The Zoo's indoor orangutan design contract and executive coaching order identify two additional archived notices.

## Offline replay

From `scrapers/`, set `TB_DATA_DIR` to an archive **copy** with the Zoo buyer, Board reports and cached extractions. Place the five [reviewed PDFs](../../scrapers/toronto_bids/sources/zoo_history.py) in `agencies/zoo/` within that copy, each named by its SHA-256 plus `.pdf`. If preparing the files online, this optional step downloads only those public City PDFs.

```sh
uv run --locked python - <<'PY'
import hashlib, os, pathlib, time
import httpx
from toronto_bids.sources.zoo_history import reviewed_files

folder = pathlib.Path(os.environ["TB_DATA_DIR"]) / "agencies/zoo"
folder.mkdir(parents=True, exist_ok=True)
for url, digest in reviewed_files().items():
    path = folder / (digest + ".pdf")
    if not path.exists():
        content = httpx.get(url, timeout=60).raise_for_status().content
        if hashlib.sha256(content).hexdigest() != digest:
            raise ValueError(f"Changed public PDF at {url}")
        path.write_bytes(content)
        time.sleep(2)
PY
```

Both commands below run locally. The first validates the five PDFs and checks consulting references against the specific Board report hashes. The second reconciles the ordinary Zoo Board records without requesting new extractions.

```sh
uv run --locked tb import-reviewed zoo
uv run --locked tb extract --corpus zoo --limit 0 --backfill
```

On a fresh copy, the historical import contributed 15 bid observations and five awards. Four of those awards require the corresponding Board material. The Board replay processed 192 cached reports and the two [earlier RFP selections](#earlier-rfp-selections), producing 158 observations and 57 awards. The five additional historical PDFs remain separate from those 194 Board documents.

Reversing the two commands, repeating either one and upgrading the December 18 public release produced the same stored facts. Replays preserved row identifiers and first-seen dates. Each of the 97 reviewed Board PDFs was held pending replacement in turn. The existing solicitations, bids and awards survived every check. No test changed the extraction cache or another buyer’s procurement records.

# Three City competitions identified through archived notices

For [issue #164](issue-164-bid-coverage.md), three municipal call numbers can now be matched to twelve existing panel bids. On the December 17, 2026 release the three panel records have URLs but no local PDF digests. The [reviewed sources](../../scrapers/toronto_bids/data/archived_calls.toml) pin ten independent files. The [import](../../scrapers/toronto_bids/linking/archived_calls.py) changes only the three Council references in `solicitation_link`. It leaves each submitted price, award amount, date and printed identifier in place.

| City identifier | Panel record | Bids | Match |
| --- | --- | ---: | --- |
| `9119197187` | [2019.BA51.1](https://secure.toronto.ca/council/agenda-item.do?item=2019.BA51.1) | 5 | One two-part RFP, two listings of the same call and amount |
| `9117197144` | [2019.BA55.3](https://secure.toronto.ca/council/agenda-item.do?item=2019.BA55.3) | 3 | The original call names Ariba Doc `1798262893` |
| `0106200151` | [2020.BA106.2](https://secure.toronto.ca/council/agenda-item.do?item=2020.BA106.2) | 4 | The published glove award agrees with the total including options for Doc `2537260626` |

## Union Station and City Hall

The [July 22 listing](https://web.archive.org/web/20190825010451id_/https://wx.toronto.ca/inter/pmmd/calls.nsf/professional?OpenView) labels 9119-19-7187 as a notice of intended procurement. The [addenda index](https://web.archive.org/web/20190825014825id_/https://wx.toronto.ca/inter/pmmd/calls.nsf/Addenda?OpenView) records a revision on August 9. The [panel report, pp. 2–3](https://www.toronto.ca/legdocs/mmis/2019/ba/bgrd/backgroundfile-139048.pdf#page=2) gives August 26 as the issue date for the actual RFP. Both records give September 16 as the closing date. The panel records five submissions, including Michael Thomas Group, which did not reach cost evaluation. The same report describes both parts of the project.

Two rows in the [August award list](https://web.archive.org/web/20200812040946id_/https://wx.toronto.ca/inter/pmmd/callawards.nsf/posted+awards?OpenView&ExpandView) and the [December list](https://web.archive.org/web/20201206015126id_/https://wx.toronto.ca/inter/pmmd/callawards.nsf/postedawards?OpenView&Start=1&ExpandView) record 9119-19-7187, Facilities Operations, Century Group Inc., $17,201,652.63 and March 12, 2020. One title adds the East Wing of Union Station. The [later City report, pp. 2–3](https://www.toronto.ca/legdocs/mmis/2020/gl/bgrd/backgroundfile-158541.pdf#page=2) confirms the October 23, 2019 panel decision for Century under the same number and both locations. The link identifies the competition once. There is no new award. The panel authorization of $17,541,700 and the posted award differ.

## Toronto Water pipe assessment

The [June 10 notice](https://web.archive.org/web/20190615043732id_/https://wx.toronto.ca/inter/pmmd/calls.nsf/51cd9fe98e5ad4ec8525729e00504f29/4ed9eff6f04f24ab8525841500701059?OpenDocument) names both 9117-19-7144 and Ariba Doc 1798262893 for the corrugated metal pipe project. The City’s December award list gives the same call, division and project, with CH2M HILL Canada Limited, $9,964,217.42 and April 22, 2020. The notice and award record URLs also share the suffix `8525841500701059`.

The [panel receipt, p. 2](https://www.toronto.ca/legdocs/mmis/2019/ba/bgrd/backgroundfile-140008.pdf#page=2) ties the three proponents to Doc 1798262893, contract 19ECS-LU-06TT. It includes exp Services, which missed the technical threshold. The June notice gives July 8 as the closing date. OData gives August 2. The panel reports seven addenda and an August 9 closing. The November 20 authorization of $14,708,385 exceeds the posted award. The dated amendments and final scope would help reconcile these differences. The identifier on the original notice establishes which submissions belong to the competition.

## Gloves for City stores

The [September 2021 award list](https://web.archive.org/web/20210919010614id_/https://wx.toronto.ca/inter/pmmd/callawards.nsf/postedawards?OpenView) names 0106-20-0151, the supply and delivery of various gloves, Purchasing & Materials Management, the full legal supplier name for Staples, $3,964,447 and October 14, 2020. The panel’s [four-row table, p. 3](https://www.toronto.ca/legdocs/mmis/2020/ba/bgrd/backgroundfile-157365.pdf#page=3) gives the same August 25 issue and September 30 closing dates as the City record. The heading and title give Doc 2537260626. The shorter number in the footer and body is inconsistent with both. The [contract totals, p. 2](https://www.toronto.ca/legdocs/mmis/2020/ba/bgrd/backgroundfile-157365.pdf#page=2) distinguish the initial award from the potential five-year amount of $3,964,447 before tax. The existing four HST-inclusive bid prices remain separate from that potential award.

## Reproduction

Run from `scrapers/` with the copied database selected as in the [coverage audit](issue-164-bid-coverage.md#rehearse-on-a-release-copy). An Internet Archive replay must supply the original HTML bytes. A capture page, redirected notice or changed PDF will fail verification.

```sh
uv run python -m toronto_bids.sources.city_documents "$TB_DATA_DIR"
uv run tb import-reviewed archived-calls
uv run pytest -q tests/test_archived_calls.py
```

The review checks the full panel table, Council title, OData identifiers, issue and closing dates, division and award. A conflict stops all three writes. The export rechecks the stored records, including any new hash for a staff report. An independent solicitation under the printed panel number takes priority if it appears later. After the fuel and Highland Creek imports, this step takes the rehearsal from 425 to 428 covered calls. All 12 bids keep their original Council reference.

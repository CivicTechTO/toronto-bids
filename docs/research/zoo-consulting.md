# Toronto Zoo consulting orders

The [#383 review](issue-383-zoo.md) found **45 additional Toronto Zoo orders or published groups of orders** in the City's [consulting expenditure registers](https://open.toronto.ca/dataset/consulting-services-expenditures/). The [reviewed data](../../scrapers/toronto_bids/data/zoo_consulting.toml) preserve the supplier, printed contract or order number, work description, worksheet row and applicable PDF page.

These purchases add 45 headings and 45 supplier records under `zoo_consulting`. The expenditure column describes annual spending. The date applies to a contract or order. Neither establishes an approved contract price or an award date. No order supplies a bid observation. Several lines can describe one purchase across years, and several orders can occupy one cell.

## Case findings

* [The 2019 capital update, p. 5](https://www.toronto.ca/legdocs/mmis/2019/zb/bgrd/backgroundfile-126705.pdf#page=5) describes two unsuccessful site services RFPs. The [2019 expenditure schedule, p. 22](https://www.toronto.ca/legdocs/mmis/2020/gl/bgrd/backgroundfile-157704.pdf#page=22) records a later site services study under `PO0079301`, WSP Canada Group Ltd. The workbook's 2019 row 437 says WSP Canada Inc. The import keeps the supplier and number printed in the PDF. Neither earlier competition gains an inferred bidder.
* [Page 7 of the update](https://www.toronto.ca/legdocs/mmis/2019/zb/bgrd/backgroundfile-126705.pdf#page=7) describes an RFP for a public washroom review in the process of award. The 2023 sheet at row 538 and the 2024 sheet at row 311 identify washroom design order `PO0076278`, dated February 12, 2019. The earlier sheet prints Julius Horvath Architech Inc, the later one Julius Horvath Architect Inc. Keep a single order under the later spelling. Neither sheet identifies the originating RFP or proves that the [later construction work](https://www.toronto.ca/legdocs/mmis/2023/zb/bgrd/backgroundfile-240009.pdf) covered the same facilities.
* The [2019 operating schedule, p. 22](https://www.toronto.ca/legdocs/mmis/2020/gl/bgrd/backgroundfile-157703.pdf#page=22) identifies Zoo Advisors LLC's five-year strategic plan under `PO0077324`. [The strategic plan update](https://www.toronto.ca/legdocs/mmis/2020/zb/bgrd/backgroundfile-145416.pdf) independently names Zoo Advisors. The [2020 operating schedule, p. 28](https://www.toronto.ca/legdocs/mmis/2021/gl/bgrd/backgroundfile-168310.pdf#page=28) identifies WSP Canada's technology plan under `PO0084394`. The [master plan, p. 18](https://www.toronto.ca/legdocs/mmis/2022/zb/bgrd/backgroundfile-221853.pdf#page=18) confirms that WSP worked in parallel. Both orders require the corresponding archived Board report. Mandaworks' master plan is already represented.
* The [2018 capital schedule, p. 12](https://www.toronto.ca/legdocs/mmis/2019/gl/bgrd/backgroundfile-134388.pdf#page=12) groups three IRC Building Sciences Group Inc. roof consulting orders. Repeated references to individual numbers do not establish another selection. [The 2018 operating schedule, p. 11](https://www.toronto.ca/legdocs/mmis/2019/gl/bgrd/backgroundfile-134387.pdf#page=11) describes a Stephenson bridge review for banner attachment. Its scope differs from the 2025 bridge condition assessment.
* The [2020 capital schedule, p. 32](https://www.toronto.ca/legdocs/mmis/2021/gl/bgrd/backgroundfile-168311.pdf#page=32) gives TSS Building Science's roof design and tendering assignment. [The subsequent roofing contract](https://www.toronto.ca/legdocs/mmis/2021/zb/bgrd/backgroundfile-165225.pdf) went to Provincial. The register also identifies Moon-Matz for life support design and H.H. Angus for door technology advice.

## Notice matches

The 2025 workbook identifies three RFPs explicitly. Two match archived notices by number, scope and chronology. The [importer](../../scrapers/toronto_bids/sources/zoo_consulting.py) verifies the full notice URL, raw reference and title, both timestamps, published status and buyer. A new conflicting posting blocks the import. A verified notice can be attached after importing the order. An existing link cannot silently move or disappear.

| Worksheet row | Order and supplier | Finding |
| --- | --- | --- |
| 276 | `PO117284` · Coolearth Architecture Inc | [RFP-38, orangutan indoor habitat](https://torontozoo.bidsandtenders.ca/Module/Tenders/en/Tender/Detail/1a1fa5bd-a0fa-4439-b344-49b601da9ba8) closed October 14, 2025. The order is dated November 14. [The 2023 red panda call](https://torontozoo.bidsandtenders.ca/Module/Tenders/en/Tender/Detail/a473020d-b414-40af-b2ca-6da39c321764) uses the same number and [the same consultant](https://www.toronto.ca/legdocs/mmis/2025/zb/bgrd/backgroundfile-257571.pdf#page=2). The two projects retain separate references. |
| 282 | `PO113599` · TSS Building Science Inc | RFP-19 concerns consulting for gorilla habitat viewing window replacement. Other uses of RFP 19 concern a donor system and uniforms. The [RFT-29 construction notice](https://torontozoo.bidsandtenders.ca/Module/Tenders/en/Tender/Detail/a4f10dfd-0f65-426b-9e79-7ac6a3f0e7aa) concerns the physical work. Leave the order unlinked. |
| 608 | `PO113017` · Mimeri Investments Ltd (Radiant) | [RFP 26, executive leadership coaching](https://torontozoo.bidsandtenders.ca/Module/Tenders/en/Tender/Detail/5dfec89e-d9b8-450d-b53c-04f793b454ef) closed November 29, 2024. The order is dated March 5, 2025. The register's description includes both the number and the coaching scope. |

## Review coverage and limits

The five workbooks span 2012–2025. One of the 190 rows mentioning Toronto Zoo belongs to the City Manager's Office. Of the 189 Zoo rows, 45 were selected, 14 repeat the same orders, two are individual members of the IRC group and 24 concern prior decisions. The remaining 104 stay outside this import. These are worksheet rows, including repeated years, amendments, fees and expenses. They do not represent 104 missing awards.

* Zeidler orders `PO0075469` and `PO0078537` corroborate the earlier outdoor orangutan and front entrance contracts. Additional permits, drawing revisions, tests and change orders remain outside the count.
* The Zoo Advisors order ending 65460 is described as an organizational review in 2017 and CEO recruitment in 2018. Order 82210 describes accessible pathways in earlier years and Parking Lot Area 4 in 2025. Repeated HR, marketing, fundraising and wellbeing work often lacks a distinct service term. Retain these issues for source review.
* The [2015 capital register, p. 15](https://www.toronto.ca/legdocs/mmis/2016/gm/bgrd/backgroundfile-93418.pdf#page=15) corroborates MMM's master plan. The reviewed registers did not establish a separate order for CCI's building audit, DASD's amphibian exhibit, or an originating call for Grey and Zenith. No firm was inferred for the earlier hoofstock work.

## Reproduce the review

From `scrapers/`, set `TB_DATA_DIR` to a copy of the archive. The following optional preparation fetches just the five workbooks and six PDFs when absent. Store the five workbooks as `agencies/consulting/<sha256>.xlsx` and the six PDFs as `agencies/zoo/<sha256>.pdf`. The [workbook checks](../../scrapers/toronto_bids/sources/consulting_registers.py) also accept an existing workbook in the Zoo folder when the shared copy is absent. A conflicting shared copy stops the import.

```sh
uv run --locked python - <<'PY'
import hashlib, os, time
import httpx
from toronto_bids.sources.zoo_consulting import documents

for url, path, digest in documents(os.environ["TB_DATA_DIR"]):
    if path.exists():
        continue
    response = httpx.get(url, timeout=60)
    response.raise_for_status()
    if hashlib.sha256(response.content).hexdigest() != digest:
        raise ValueError(f"Changed register at {url}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(response.content)
    time.sleep(3)
PY
uv run --locked tb import-reviewed zoo-consulting
```

The local command rechecks every file. New workbook receipts use `city_consulting` so other buyers can cite the same URL and digest. The six PDF receipts retain `zoo_consulting`. Older verified workbook receipts keep their original kind. Both kinds stay outside the Zoo downloader and extraction jobs. All 45 orders require the registers, and two additionally require the respective Board reports. The 43 others remain available on a database without the Board archive.

The [regression tests](../../scrapers/tests/test_zoo_consulting.py) cover changed proof, grouped orders, City and Zoo conflicts, duplicate notices, rollback and repeat imports. On isolated copies of the December 18 release, running before and after the [original Zoo replay](issue-383-zoo.md#offline-replay) gave the same 101 headings, 173 bid observations and 107 awards. A separate CLI run starting with no Zoo procurement rows reproduced those facts. All 45 new awards received supplier IDs.

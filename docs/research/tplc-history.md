# Toronto Port Lands Company procurement evidence

## Five competitive purchases in the 2011 accounts

The City published [Toronto Port Lands Company’s report on 2011 consulting fees, p. 1](https://www.toronto.ca/legdocs/mmis/2013/cc/bgrd/backgroundfile-59488.pdf#page=1) on June 12, 2013 as a redacted attachment to EX32.5. Toronto Port Lands Company (TPLC) describes its purchases, distinguishes competitive selection from roster work and sole sourcing, and reports expenses incurred in the 2011 fiscal year. [Appendix B, pp. 5–6](https://www.toronto.ca/legdocs/mmis/2013/cc/bgrd/backgroundfile-59488.pdf#page=5) explains the methods.

In the environmental schedule, five rows explicitly identify selection by competitive bid. Together they cover ten invoices. The [import](../../scrapers/toronto_bids/sources/tplc_history.py) records one heading and one unpriced supplier award per distinct scope on the [shared CreateTO profile](createto-tpasc.md#createto). The headings include TPLC’s name. No bid register, opening date, closing date, original contract price or award date is given.

| Appendix B position | Supplier | Scope | Invoices | 2011 expense |
| --- | --- | --- | ---: | ---: |
| [p. 7, row 1](https://www.toronto.ca/legdocs/mmis/2013/cc/bgrd/backgroundfile-59488.pdf#page=7) | Vertex Environmental Inc. | Groundwater treatment at 51 Commissioners | 4 | $68,460.66 |
| p. 7, row 7 | Golder Associates | One area-wide environmental assignment covering four sites on Unwin and Commissioners | 2 | $32,385.22 |
| p. 7, row 9 | AMEC Earth & Environmental | Annual asbestos survey across the Port Lands | 1 | $15,225.00 |
| [p. 8, row 2](https://www.toronto.ca/legdocs/mmis/2013/cc/bgrd/backgroundfile-59488.pdf#page=8) | Conestoga-Rovers Associates | Inspections for property use compliance at 275 Unwin | 2 | $12,700.00 |
| p. 8, row 4 | Furcon Environmental | Asbestos abatement in the Port Lands | 1 | $3,850.00 |

The columns above show reported expenses excluding GST. The source groups expenses by supplier and purpose. It does not establish how many original calls or lots covered them. To locate each observation, `native_ref` contains the report URL followed by the page and the data row within that page, counting redacted positions. For example, `#page=7&row=7` identifies Golder. The field serves as an evidence reference until a publisher supplies the call number. `report_url` opens the page. The five scopes remain separate from the gated [2015 environmental qualifications](https://www.merx.com/public/supplier/interception/view-notice/879609928) under review in [#374](https://github.com/CivicTechTO/toronto-bids/issues/374).

## Decisions still needed

- The [2010–11 Vertex audit at 51 Commissioners, p. 12](https://www.toronto.ca/legdocs/mmis/2013/cc/bgrd/backgroundfile-59488.pdf#page=12) shares the site and a supplier name with the groundwater project. A contract identifier would establish whether it represents a separate selection.
- The [employment strategy study, p. 14](https://www.toronto.ca/legdocs/mmis/2013/cc/bgrd/backgroundfile-59488.pdf#page=14) names Metropolitan Knowledge International and describes cost sharing with the City. Confirm the issuing entity before attributing the contract. The [audit on p. 9](https://www.toronto.ca/legdocs/mmis/2013/cc/bgrd/backgroundfile-59488.pdf#page=9) expressly identifies a City RFP.
- Keep redactions, internal chargebacks and subcontract work out of the supplier results. For roster assignments and informal quotes, request the specific order or decision and its link to the supplier competition. For all five purchases request the original reference, submission register, award date, value and any lot identifiers.

## Replay

From `scrapers/`, set `TB_DATA_DIR` to a working copy of the database. The command below downloads the public report only if absent. The importer checks the SHA-256 digest, any existing document record, and conflicts on the shared profile before writing.

```sh
mkdir -p "$TB_DATA_DIR/agencies/createto"
file="$TB_DATA_DIR/agencies/createto/tplc-2011.pdf"
test -f "$file" || curl --fail --show-error --location \
  https://www.toronto.ca/legdocs/mmis/2013/cc/bgrd/backgroundfile-59488.pdf --output "$file"
uv run --locked tb import-reviewed tplc-history
```

We tested all six orders of the TPLC, [2020 competition](createto-history.md) and [other CreateTO imports](createto-tpasc.md#results-outside-merx) on independent copies of the December 18, 2026 release. The TPLC import added five headings and five award observations each time. Supplier links populated for all five. Repeating the import changed no rows. All 122 MERX listings and 224 MERX award observations stayed intact.

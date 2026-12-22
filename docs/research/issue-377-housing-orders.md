# Housing contracts in City consulting registers

The [Housing review](issue-377-housing.md) found 42 additional contract or order numbers, with one consultant per number. The [reviewed register](../../scrapers/toronto_bids/data/tchc_consulting.toml) gives the year, worksheet row, number, printed consultant, work and source for each. TCHC and TSHC share one portal profile. Use `source='tchc_consulting'` for the 34 Community Housing orders and `source='tshc_consulting'` for the eight Seniors Housing orders.

The year identifies a worksheet. Column E identifies the reporting corporation, G gives the contract or order number, H the payee and I the assignment. Each order receives one heading and one supplier record under the printed number. F reports a contract date and J reports expenditure for the year. Neither establishes an award date or an authorized dollar amount. All 42 awards have both fields blank. These rows establish no additional bids or competitive procedures.

| City consulting register | Examples of retained evidence |
| --- | --- |
| [2017–2021](https://ckan0.cf.opendata.inter.prod-toronto.ca/dataset/91cf5765-3d3f-4d55-9eea-acb1d4222928/resource/8e5bde15-436d-45d7-b9a9-ad28992b12f2/download/2017-2021-consulting-database-xlsx.xlsx) | 2019 rows 112 and 118 identify NAVEX Global and KPMG LLP for fraud reporting and internal audit advice. The repeat disclosures in 2020 rows 133 and 130 add no new engagements. The Cothrom review and Dimensional Strategies dashboard in 2020 rows 126–127 recur in 2021 rows 152 and 151. |
| [2022–2023](https://ckan0.cf.opendata.inter.prod-toronto.ca/dataset/91cf5765-3d3f-4d55-9eea-acb1d4222928/resource/e5aedced-8db9-429c-9cb4-c01cf1393160/download/2022-2023-consulting-database-xlsx.xlsx) | The 2022 assessment at 110 Mornelle Court, capital asset inventory review and planning application are rows 469, 473 and 493. The 2023 register identifies a different financial strategy engagement with Ernst & Young LLP in row 193. Row 501 first identifies WSP's district energy work. |
| [2024](https://ckan0.cf.opendata.inter.prod-toronto.ca/dataset/91cf5765-3d3f-4d55-9eea-acb1d4222928/resource/8f0725a9-8010-464a-925e-0208b5151a8d/download/2024-consulting-database-xlsx.xlsx) | Rows 479–480 name two distinct consultants and assignments for asset retirement obligations. PINCHIN LTD prepares an audit and costing report, while SAFETECH ENVIRONMENTAL LIMITED covers 17 buildings. The latter differs from the Swansea Mews emergency response. Row 489 and 2025 row 468 repeat the same HR system RFP development engagement. |
| [2025](https://ckan0.cf.opendata.inter.prod-toronto.ca/dataset/91cf5765-3d3f-4d55-9eea-acb1d4222928/resource/52eea9e1-444c-490a-b5a6-28007d47373c/download/2025-consulting-database-xlsx.xlsx) | Rows 212, 219 and 220 distinguish The Planning Partnership's work for Flemingdon, O’Connor and Adanac Drive. Each has its own order. Row 477 expressly states that Deloitte LLP received the finance assignment through RFQ 250135. Keep the six digits and order 316690. |

## Cross-checks against notices and Board reports

- TCHC's 2025 row 463 names [RFP 23234](https://torontohousing.bonfirehub.ca/opportunities/72278) and the procurement transformation report produced by Ernst & Young. Record the extension for implementation under 304754 and link the exact archived notice. The original report is a deliverable. It supplies no separate price or decision date. Row 491 in 2024 says “procurement transportation” under order 283172. That entry stays open.
- WSP's district energy work at Regent Park phases 4 and 5 recurs in 2024 row 235 and 2025 rows 193 and 207. Keep 802369 once. Its suffix `-4` identifies related work. [RFP 22335](https://torontohousing.bonfirehub.ca/opportunities/60583) names this project, but the register provides no explicit competition number. WSP's civil engineering RFP 24157 has a different scope. In 2025 row 478, FVB Energy assists with management of Regent Park Energy Inc. under a separate two-year agreement.
- Forum Research Inc. was engaged for the TCHC workplace diversity survey under 295629 in 2024 row 493 and 2025 row 471. The title matches [RFP 24112](https://torontohousing.bonfirehub.ca/opportunities/82821), with no explicit call number in the registers. The earlier [TCHC tenant survey](https://torontohousing.bonfirehub.ca/opportunities/31336) and [TSHC senior tenant survey](https://torontohousing.bonfirehub.ca/opportunities/69181) cover different populations. Keep the workplace order separate. Leave the possible notice links for 295629 and 802369 open.
- [TSHC's October 2024 report, p. 26](https://www.torontoseniorshousing.ca/wp-content/uploads/2024/10/TSHC-Public-Board-of-Directors-Meeting-Package-October-24-2024.pdf#page=26) confirms a third-quarter award to MNP LLP for the enterprise risk framework and assessment. Order 287914 appears in 2024 row 467 and 2025 row 434. [December 2025, pp. 96 and 100](https://www.torontoseniorshousing.ca/wp-content/uploads/2025/12/TSHC-Public-Board-Material-Package-December-11-2025-v2-1.pdf#page=96) confirms MNP's separate work on business continuity. The 2025 register, row 446, identifies extension 308581 under RFS 24-002. Count only that extension. TCHC row 470 covers cost allocation advice already identified by the Procurement Award Committee.
- Exclude grouped or generic entries without an attributable order, repeated tenant engagement or survey work already supported by TSHC Board records, and similar service descriptions where the term remains uncertain. TSHC rows 148–149 and 155 on the 2023 worksheet are examples of work already documented in Board materials. Do not infer a supplier for a notice from date proximity.

## Repeat the review

Run from `scrapers/` on a private copy with `TB_DATA_DIR` set. Stage the source files by hash with the following code. The four workbooks are shared with the Zoo import, which may already have verified them in its older folder. Each import can run independently. The two Board packages remain in the TSHC archive.

```sh
uv run --locked python - <<'PY'
import hashlib, os, time
import httpx
from toronto_bids.sources.tchc_consulting import documents

for url, path, digest in documents(os.environ["TB_DATA_DIR"]):
    if path.exists():
        continue
    body = httpx.get(url, follow_redirects=True, timeout=90).raise_for_status().content
    if hashlib.sha256(body).hexdigest() != digest:
        raise ValueError(f"Changed document at {url}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    time.sleep(2)
PY
uv run --locked tb import-reviewed housing-consulting
```

Every import verifies local bytes. Existing matching workbook receipts keep their identifiers, paths and kinds. New receipts use `city_consulting` for workbooks and `tshc_board` for the two Board packages. Neither goes to model extraction. An incomplete archive can acquire the 23234 notice link later. Conflicting identities, changed evidence or loss of an existing link stop the import.

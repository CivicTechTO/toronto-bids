# Cached submission count audit, December 18, 2026

The [December 22 review](extraction-count-audit-2026-12-22.md) adds 52 decisions. The figures below use the earlier register.

The [December 18 release](https://github.com/CivicTechTO/toronto-bids-data/releases/tag/latest) has **2,176 warnings, with 1,095 still open**. The [previous audit](extraction-count-audit-2026-12-17.md) is frozen. Its 1,074 resolved URL warnings still match. The latest 29 cached responses add eight warnings, all from Toronto Public Library. Seven have a [documented count decision](research/runtime-count-reviews-2026-12-18.json). The eighth includes an anonymous disqualification.

| Measure | December 17 | December 18 |
| --- | ---: | ---: |
| Cached responses at `v1-b63aa8c835ae` | 5,083 | 5,112 |
| Responses matching a background PDF digest | 4,855 | 4,884 |
| Document URLs including aliases | 4,916 | 4,945 |
| URLs with warnings | 636 | 644 |
| Warnings | 2,168 | 2,176 |
| Distinct keys | 2,151 | 2,159 |
| Resolved warnings | 1,074 | 1,081 |
| Unresolved warnings | 1,094 | 1,095 |
| Distinct unresolved keys | 1,079 | 1,080 |
| Malformed responses or unused review keys | 0 | 0 |

Of the 1,095 open warnings, 778 have empty bid lists and 317 have partial lists. Fifteen keys recur under a second URL. Another 228 cache records have no matching background PDF digest. This audit cannot detect omissions where no count is declared. Count decisions do not establish prices, award dates, complete participation or qualification of an extraction model. A later correction in a derived table leaves the original warning in the cache.

## Library reports

The seven decisions account for 45 declared submissions and eight named positions in the cache. Each binds the exact URL, PDF, full text, prompt, response, contract position, discrepancy, names and physical pages. The source excerpts distinguish the stage and competition.

| Report | Submitted | Named | Published evidence |
| --- | ---: | ---: | --- |
| [Richview, pp. 1, 3–4](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/09-33.pdf#page=4) | 8 | 1 | Twenty-five applications preceded eight tenders. Seven tenders complied. Only TRP is named at tender. |
| [North York Central elevators, pp. 2–3](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/10-70.pdf#page=3) | 2 | 1 | Vertical Motion submitted at qualification. Seven firms received the tender and Cantech is the only named tenderer. |
| [North York Central granite, pp. 1, 3–4](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/11-65.pdf#page=4) | 7 | 1 | Eleven applications preceded the tender. One tender arrived late. Maxim is the only named tenderer. |
| [HVAC, pp. 1–2](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/12-36.pdf#page=2) | 4 | 1 | The evaluation team interviewed all four. Only Dunlis is named. |
| [Janitorial, pp. 2–3](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/14-32.pdf#page=2) | 7 | 1 | Two incomplete submissions. Only Topnotch is named. |
| [North York Central architect, pp. 1–3](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/14-53.pdf#page=3) | 13 | 1 | The RFP led to five shortlisted proponents. Two spellings identify the same recommended architect. |
| [RFID, p. 2](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/15-24.pdf#page=2) | 4 | 2 | Each firm submitted for both types of tag. The two named winners are SirsiDynix/Bibliotecha and RFID Canada. |

[Grounds and snow removal, p. 3](https://cdn-web-main.bibliocms.com/wp-content/uploads/sites/164/2025/05/15-26.pdf#page=3) reports three proposals and one incomplete proposal. The cache names Jimricks and uses `Not stated in document` as a second supplier. A placeholder cannot establish the second bidder's identity, so this warning stays open.

## Reproduce without provider calls

Use the December 18 SQLite release with SHA-256 `11a81053b354153d19c84fffff9a82f7c7038917192314f164ac9c5d80b0db41`. Set `TB_DATA_DIR` to its directory and run from the qualification branch root.

```sh
uv run --locked --project scrapers tb extraction-counts \
  --reviews docs/research/runtime-count-reviews-2026-12-17.json \
  --reviews docs/research/runtime-count-reviews-2026-12-18.json \
  --out count-discrepancies.json
```

The command exits 1 because review is incomplete. The output SHA-256 is `89dd15c8e586b82b59f9411be0f224295f09b811378839a12fe4a885918c10a3`. The supplement SHA-256 is `2586ad75db7aeb392f274fc71dba4cbce3db75eb40da871ac0ca8322e950e370`. Repeated review files must have disjoint keys. The command rejects duplicate keys within one file and across files before writing a report.

For each review, save the referenced PDF as `<sha256>.pdf`. For Police Board excerpts use the full public minutes PDF with its own digest. Check both sets independently.

```sh
uv run --locked --project scrapers python docs/research/verify-count-pages.py /path/to/count-evidence
uv run --locked --project scrapers python docs/research/verify-count-pages.py /path/to/count-evidence --date 2026-12-18
uv run --locked --project scrapers python docs/research/verify-count-pages.py /path/to/count-evidence --legacy
```

The December 17 check covers 5,334 passages on 263 PDFs containing 6,624 pages. The supplement verifies 26 passages on seven additional PDFs containing 27 pages. All checks use physical page numbers including blank pages.

The [separate coordinates](research/legacy-count-pages-2026-12-17.json) for the five earlier reviews leave the December 17 decisions untouched. The legacy check matches 16 earlier quotations and five fuller count statements across 18 pages of three PDFs. The [2012 composite](https://www.toronto.ca/legdocs/mmis/2012/bd/bgrd/backgroundfile-52208.pdf#page=4) gives the individual recommendations and counts on pages 4–5, 6–7 and 9. The [Zoo](https://www.toronto.ca/legdocs/mmis/2025/zb/bgrd/backgroundfile-260182.pdf#page=1) confirms four bids on pages 1–2. [TRCA, p. 3](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=18300#page=3) separates six prequalification submissions from three tenders. Only the TRCA count is unresolved among those five.

## Review the open counts

The [hold register](research/runtime-count-holds-2026-12-18.json) records a reason and page references for **all 1,080 distinct unresolved keys**. The two TRCA URLs for documents 16645 and 16696 repeat 15 keys. One row per key gives 763 empty bid lists and 317 partial lists. The difference between an aggregate declaration and the number of bid rows cannot tell us how many suppliers are missing. Some sources count multiple lots, potential participants, disqualifications or another stage.

| Source | Distinct keys | Empty lists | Partial lists |
| --- | ---: | ---: | ---: |
| Toronto Community Housing | 372 | 288 | 84 |
| Bid Committee | 331 | 229 | 102 |
| TRCA | 194 | 116 | 78 |
| Bid Award Panel | 56 | 42 | 14 |
| Police | 25 | 22 | 3 |
| City award summaries | 4 | 1 | 3 |
| Other City and agency reports | 98 | 65 | 33 |
| **Total** | **1,080** | **763** | **317** |

For example, [Bessarion, pp. 6–7](https://www.toronto.ca/legdocs/mmis/2018/gm/bgrd/backgroundfile-114097.pdf#page=6) distinguishes seven prequalification responses, three qualified contractors and two tenders. [2013.BD129.6](https://www.toronto.ca/legdocs/mmis/2013/bd/bgrd/backgroundfile-59545.pdf#page=3) names two companies in a scan with no archived transcript. Both warnings stay open. The register supplies no count decisions to `extraction-counts`.

Run the [offline verifier](research/verify-count-holds.py) against a private copy of the unchanged public release. It checks the database, regenerates the report, matches every URL and alias, and verifies the contract positions and excerpt digests. The CSV and JSON output paths must be new. The verifier does not contact a provider, change the database or change a score.

```sh
uv run --locked --offline --project scrapers python docs/research/verify-count-holds.py \
  "$TB_DATA_DIR/bids.sqlite" --csv open-counts.csv --sources originals.json
```

The CSV lists the cached reference, title, quantities, review reason, source details and page links. Positions and pages start at one. Formula prefixes are escaped for spreadsheets. The register uses zero-based contract positions within the ordered response. The arrays under `source`, `context` and `supporting` point to one-based entries in the corresponding URL's `passages` array. Each entry stores the physical page, zero-based character offset, character count and SHA-256 of the UTF-8 text. Split archived text at form feeds, then collapse whitespace within each page before counting characters. Police fragments start at the page in the URL and identify the full minutes PDF by its own digest.

The joint inventory lists 657 distinct original PDFs for the decisions and holds, including supporting reports. To check original pages, stage the files listed in `originals.json` as `<sha256>.pdf`. Add the following check with Poppler available.

```sh
uv run --locked --offline --project scrapers python docs/research/verify-count-holds.py \
  "$TB_DATA_DIR/bids.sqlite" --pdf-dir /path/to/hold-evidence
```

The 4,502 text references use 2,856 distinct passages. Each matched the cited page under layout or reading-order extraction. The verifier also compares the 23 distinct pages cited as images by 49 reviews, including all four pages of the scan above. It hashes the exact PNG bytes from `pdftoppm` at 110 dpi. We used Poppler 26.01.0. Different rendering environments can change those bytes. These checks covered 466 original PDFs containing 13,176 pages. Matching a citation establishes where to inspect the claim. Human review still determines what the source supports.

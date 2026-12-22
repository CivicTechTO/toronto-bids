# Two CreateTO competitions in 2020

The [reviewed import](../../scrapers/toronto_bids/sources/createto_history.py) adds **two solicitations, two unpriced proposals and one unpriced award** to the shared CreateTO profile for [#374](https://github.com/CivicTechTO/toronto-bids/issues/374). The City issued the modular housing purchase orders. Only the Leslie Slip design competition adds an agency award.

## Leslie Slip Lookout Park

[CreateTO’s presentation to Waterfront Toronto, slide 2](https://www.waterfrontoronto.ca/sites/default/files/documents/jan-27-2021-wdrp-1-leslie-street-lookout---issues-identification.pdf#page=2) identifies a fall 2020 competition at 12 Leslie Street. The jury selected **Claude Cormier + Associés with gh3 and ARUP**. Record one team submission. The [design brief, p. 5](https://a-us.storyblok.com/f/1017201/x/cc2c67c646/leslie-lookout-park-indigenous-design-brief.pdf#page=5) names only Claude Cormier + Associés as the contract recipient. [CreateTO and the City announced the result](https://createto.ca/news/createto-and-the-city-of-toronto-announce-claude-cormier-associ-s-to-design-and-construct-leslie-slip-lookout-park) on January 27, 2021. The exact award date, fee, posting and closing dates remain unknown. The presentation page serves as the reference until a publisher identifies the call number.

[CreateTO identifies itself as funder and developer](https://createto.ca/news/leslie-lookout-park-opens-a-new-urban-beach-in-the-port-lands). The [City’s land transfer approval, p. 1](https://www.toronto.ca/wp-content/uploads/2024/09/91c7-2024-22512-Leslie-St.pdf#page=1) identifies Toronto Port Lands Company (TPLC) as the landowner and describes a 2023 oversight agreement. The design award stays on the shared profile. The signing entity still needs confirmation.

Keep three MERX procurements separate. The [April landscape architecture qualification](https://www.merx.com/buildtorontotplc/solicitations/Landscape-Architecture-Services/0000174061) has no public result tab. The later contracts for [dock wall and remediation work](https://www.merx.com/public/solicitations/1787757618/abstract/award) and [landscape construction](https://www.merx.com/public/solicitations/2285674829/abstract/award) name The Cannington Group Inc. and UCC Group Inc. respectively. The [landscape construction notice](https://www.merx.com/buildtorontotplc/solicitations/12-Leslie-Street-Port-Lands-Leslie-Lookout-Park-Landscape-Construction-Se/0000231553) names TPLC.

## Modular Housing Initiative, Phase Two

[CreateTO’s September report, p. 3](https://www.toronto.ca/legdocs/mmis/2020/ra/bgrd/backgroundfile-157031.pdf#page=3) describes plans to shortlist manufacturers through [RFSQ#2020-025](https://www.merx.com/buildtorontotplc/solicitations/Prefabricated-Modular-Housing-Manufacturer-Services/0000181561), open August 14 to September 25. The shortlist remains unknown.

The [City’s Phase Two account](https://www.toronto.ca/community-people/housing-shelter/building-affordable-homes/housing-initiatives/modular-housing-initiative/#accordion-background-resources) identifies **NRB Modular Solutions** as the successful proponent in the subsequent RFP, open November 10 to December 4, 2020. The [Auditor General’s chronology, PDF pp. 55–56](https://www.toronto.ca/legdocs/mmis/2023/au/bgrd/backgroundfile-237804.pdf#page=55) records scoring and selection on December 16. [City staff, p. 6](https://www.toronto.ca/legdocs/mmis/2024/ph/bgrd/backgroundfile-246284.pdf#page=6) identify CreateTO as the issuer of **RFP #2020-053** and NRB Inc. as the recipient of two City orders. Record one proposal under the published proponent name.

[City Council authorized the contracts and amendments in June 2024](https://secure.toronto.ca/council/agenda-item.do?item=2024.PH13.5). The City released the [purchase order pricing, p. 1](https://www.toronto.ca/legdocs/mmis/2024/ph/bgrd/backgroundfile-246285.pdf#page=1) and [contract history, pp. 1 and 5–6](https://www.toronto.ca/legdocs/mmis/2024/cc/bgrd/backgroundfile-246986.pdf#page=5) on February 21, 2025. All amounts below are net of all taxes. The revised ceilings include the amendments.

| City site | City order | PO award date | Original contract | Amendment ceiling | Revised ceiling |
| --- | --- | --- | ---: | ---: | ---: |
| 175 Cummer Avenue | 6052027 | March 4, 2021 | $14,610,560 | $21,636,557 | $36,247,117 |
| 39 Dundalk Drive | 6052881 | December 14, 2021 | $20,598,943 | $1,730,199 | $22,329,142 |

The audit dates the Dundalk signing to October 4, 2021. The later staff report dates the PO award to December 14 and the supplement describes a December execution. Preserve that discrepancy. Neither site’s contract value establishes the submitted proposal price.

[The audit, PDF p. 23](https://www.toronto.ca/legdocs/mmis/2023/au/bgrd/backgroundfile-237804.pdf#page=23) explains that bidders priced a hypothetical flat, rectangular site. For a third Phase Two location, 540 Cedarvale Avenue, the auditor compares an original quote of about $205,000 per unit with roughly $262,000 per unit after site assessment. These rounded figures leave the exact submitted price and total unknown. [PDF p. 18](https://www.toronto.ca/legdocs/mmis/2023/au/bgrd/backgroundfile-237804.pdf#page=18) confirms that the auditors saw approved average scores. Individual evaluators’ scores were unavailable.

The December 18, 2026 [public release](https://github.com/CivicTechTO/toronto-bids-data/releases/tag/latest) also records four City emergency contracts with NRB in `noncompetitive`. Workspace `1447141` matches the Cummer value but carries an April 21, 2021 date. Workspace `2020-053` carries an August 16, 2021 date and $16,984,772.25. Both cite PH19.11a and MM25.32. Neither record supplies a PO number or site. Keep these City observations intact and avoid joining the two numbering systems by appearance.

## Replay and outstanding results

From `scrapers/`, set `TB_DATA_DIR` to a working copy containing `bids.sqlite`. This downloads missing evidence and verifies the five SHA-256 digests in the importer. If the live City page changes, use the reviewed capture or check the new source before updating its digest.

```sh
uv run --locked python - <<'PY'
import hashlib, os
from pathlib import Path
import httpx
from toronto_bids.sources.createto_history import REPORTS

folder = Path(os.environ["TB_DATA_DIR"]) / "agencies/createto"
folder.mkdir(parents=True, exist_ok=True)
with httpx.Client(timeout=60, follow_redirects=True) as client:
    for name, (url, digest) in REPORTS.items():
        path = folder / name
        body = path.read_bytes() if path.exists() else client.get(url).raise_for_status().content
        if hashlib.sha256(body).hexdigest() != digest:
            raise ValueError(f"Changed source at {url}")
        if not path.exists():
            path.write_bytes(body)
PY
uv run --locked tb import-reviewed createto-history
```

On copies of the December 18 release, this import and the [other reviewed CreateTO competitions](createto-tpasc.md#results-outside-merx) ran in either order. Together they produced five agency solicitations, 28 bid observations and two awards beyond the 224 MERX observations. All 122 MERX listings and four City NRB workspaces remained unchanged. Repeating the imports added zero rows.

A publisher export could identify the park competition number, legal contracting party, remaining teams, contract fee and decision date. For the housing procurement, request the qualification results and scored RFP submissions separately, including any prices and price basis. The City’s PO records would help reconcile sites with the emergency workspace numbers.

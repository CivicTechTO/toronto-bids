# Bonfire portal fixtures

Anonymous HTTP responses captured under maintainer permission. The HTML fixtures replace the public portal's Google Maps API key with an empty string. No cookies or request headers are stored. Raw responses include `PrivateProjectID` fields, which normalization ignores (only public `ProjectID` URLs are used).

## Toronto Public Library (#110, 2026-10-22)

- `library-portal.html`: `https://torontopubliclibrary.bonfirehub.ca/portal/?tab=openOpportunities`
- `library-open.json`: `https://torontopubliclibrary.bonfirehub.ca/PublicPortal/getOpenPublicOpportunitiesSectionData`
- `library-past.json`: `https://torontopubliclibrary.bonfirehub.ca/PublicPortal/getPastPublicOpportunitiesSectionData`

Linked from `https://tpl.ca/about-the-library/business-with-the-library/`. Status constants verified against `https://assets.bonfirehub.com/100685/js/bonfire/bonfireConstants.js`; `BFUtil.createMomentFromUtcDateString` confirms UTC date handling. Contains 1 Open and 411 Past records (all `IsPublicAward = false`), including repeated printed references on distinct project pages.

## Shared TCHC / TSHC portal (#107, 2026-10-23 16:29 UTC)

Captured from `https://torontohousing.bonfirehub.ca`:

- `housing-portal.html` (`122a138e58627213d05dd6423080eb054ec26e2a35529faf2d233ce75cfad85b`)
- `housing-open.json` (`7f9f730c6b6b3932e917aad8d06daefdb968bc023178f1363b3fa700c672c518`)
- `housing-past.json` (`4661f9171af71523de4dfa259d310e6bdb06ec122e9c584c195852e253d55b94`)

Contains 16 Open and 945 Past postings (normalizing to 16 Open, 629 Awarded, 226 Closed, 90 Cancelled; earliest close date 2019-05-21). Department labels distinguish Toronto Community Housing, Toronto Seniors Housing, and TCHC/TSHC.

## Waterfront, Exhibition Place, and TAF (#134, 2026-10-24)

| Fixture | Source URL | SHA-256 |
|---|---|---|
| `waterfront-portal.html` | `https://waterfrontoronto.bonfirehub.ca/portal/?tab=openOpportunities` | `e0ef119deedf6d735e22c3f7181ff76ca01603bf4405d240f5fb95c835f2cb3d` |
| `waterfront-open.json` | `https://waterfrontoronto.bonfirehub.ca/PublicPortal/getOpenPublicOpportunitiesSectionData` | `5f4a2720c4084b253e05f401b5e4725e27899b9bb774e084b668d39a6dd15e43` |
| `waterfront-past.json` | `https://waterfrontoronto.bonfirehub.ca/PublicPortal/getPastPublicOpportunitiesSectionData` | `bfdb8ed8ec39c458d4d6dd2ec0ec8b6c25c9b067698073795004770dff21e9f2` |
| `exhibition-portal.html` | `https://explace.bonfirehub.ca/portal/?tab=openOpportunities` | `593d8e5469e50337c1d7ee9da5d418b1825c74bef7954de52144963311db2831` |
| `exhibition-open.json` | `https://explace.bonfirehub.ca/PublicPortal/getOpenPublicOpportunitiesSectionData` | `faae77147156dbe5a9d9e555fd1d4134b780bcfebadb47a18d70cdee62ae397e` |
| `exhibition-past.json` | `https://explace.bonfirehub.ca/PublicPortal/getPastPublicOpportunitiesSectionData` | `299bf20a650de50733ca42ce3aafbbe97799c23acd90f134b96bbf480c5f33cf` |
| `taf-portal.html` | `https://taf.bonfirehub.ca/portal/?tab=openOpportunities` | `6c4ab342156df27d3a5edc32e1108b6b4ddeeab9fefdb363727eba8769a56b93` |
| `taf-open.json` | `https://taf.bonfirehub.ca/PublicPortal/getOpenPublicOpportunitiesSectionData` | `15633c14378754a41193e203d6ad19a187354f52b3e2c0df051ae5a803dfc12a` |
| `taf-past.json` | `https://taf.bonfirehub.ca/PublicPortal/getPastPublicOpportunitiesSectionData` | `31797d30981e9f3f99d703da38e090b517062f4c487edbe67af0b162495c36b8` |

- **Waterfront** (listed under its legal name, Toronto Waterfront Revitalization Corporation): 78 postings (1 Open, 77 Closed).
- **Exhibition Place**: 94 postings (1 Open, 77 Awarded, 12 Cancelled, 4 Closed), including two distinct pages labelled `EPRFP2025-7745`.
- **TAF**: 0 Open (empty collection) and 16 Past postings (8 Awarded, 6 Closed, 2 Cancelled).

## Toronto Transit Commission (#313, 2026-11-22)

| Fixture | Source URL | SHA-256 |
|---|---|---|
| `ttc-portal.html` | `https://ttc.bonfirehub.ca/portal/?tab=openOpportunities` | `4c3fdf4c446c84b618b6bfb2c089045d3e5a3ce9ed3a9c35103df0912247e16f` |
| `ttc-open.json` | `https://ttc.bonfirehub.ca/PublicPortal/getOpenPublicOpportunitiesSectionData` | `8dee7b326652718606e2fb63a7e45f2542be7c4b6b99f191565477b4f486684a` |

- **TTC** disables Past Public Opportunities on Bonfire (`getPastPublicOpportunitiesSectionData` returns HTTP 307 to `/portal` and the landing page omits `pastOpportunitiesTabPane`), so TTC is configured `open_only: True`. Contains 14 Open postings.

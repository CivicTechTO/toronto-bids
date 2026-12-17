# Cached submission count audit, December 17, 2026

The 11:27 UTC public SQLite release produced **2,168 warnings, 2,164 unresolved**. A warning means the cached response declares more submissions than it lists in `bids`. The count alone cannot establish missing bidders, prices, or model failures. This check uses no provider calls and changes no extracted facts.

| Measure | Count |
| --- | ---: |
| Cached responses for `v1-b63aa8c835ae` | 5,083 |
| Responses linked to a public background document hash | 4,855 |
| Matched document URLs including aliases | 4,916 |
| URLs with warnings | 636 |
| Distinct review keys after allowing for identical documents at multiple URLs | 2,151 |
| Distinct unresolved review keys | 2,147 |
| Malformed responses or unused review keys | 0 |

The audit excludes 228 cache entries without a matching `background_pdf` hash. A response with no declaration can also omit bids without triggering this check.

## Contract identity

In [TRCA document 5571](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=5571), ten contracts share the reference `unknown`, two declared submissions and zero extracted bids. Their subjects range from toner to fencing. One historical review key could clear all ten. Across the release this affected 176 warnings at 24 URLs.

Only repeated flags in the same response now include the zero-based `contract_index` from the complete, ordered `contracts` array. Each key also binds the document hash, prompt version, response hash and exact discrepancy. An ambiguous old key stays unused until each contract is reviewed separately. The remaining 1,992 warnings keep their original keys. No key repeats within a URL. Seventeen warnings repeat across URLs for identical documents.

## Direct checks

The [2012 composite report](https://www.toronto.ca/legdocs/mmis/2012/bd/bgrd/backgroundfile-52208.pdf) names Guillevin for 6302-12-0219 (six bids), Accrue for 3917-12-7226 (two) and Steelcore for 192-2012 (eleven). The [Zoo report](https://www.toronto.ca/legdocs/mmis/2025/zb/bgrd/backgroundfile-260182.pdf) names Imperial Fence for RFT-42 (four). Each cached response includes its named participant. These four [existing reviews](ground-truth/extraction-qualification/runtime-count-reviews.json) still resolve only the count gaps. The contract award amounts cannot substantiate individual bid prices.

The [TRCA 10040951 report](https://pub-trca.escribemeetings.com/filestream.ashx?DocumentId=18300) distinguishes six prequalification submissions from three tenders. All three tenderers appear in the cache, but the declared count uses the earlier stage. This remains unresolved.

The largest gap, [Doc2525386941, table 2](https://www.toronto.ca/legdocs/mmis/2021/ba/bgrd/backgroundfile-164459.pdf#page=9), reports 138 bids from 25 proponents. Counting the supplier rows on pages 9–13 gives 138 entries in 17 categories and 26 distinct printed names after removing the two status markers. The cache lists 25 of those names and omits [ALTAPLANNING + DESIGN in C3](https://www.toronto.ca/legdocs/mmis/2021/ba/bgrd/backgroundfile-164459.pdf#page=11). The printed names alone cannot establish distinct legal entities. Keep the warning open for category-level review.

One flagged [City report, p. 3](https://www.toronto.ca/legdocs/mmis/2013/bd/bgrd/backgroundfile-59545.pdf#page=3) lacks text in the release. The [image review for 2013.BD129.6](research/city-image-pdf-review-2026-11-06.json) matches both the PDF and cached response hashes. It identifies Goodbye Graffiti and Sparkleen Mobile Wash among six submissions, with no individual prices. The text-based audit leaves that warning open.

## Reproduce

From the repository root, point `TB_DATA_DIR` at the directory containing the unmodified release. The CLI opens `bids.sqlite` read-only. Exit status 1 is expected because unresolved warnings remain. The complete JSON contains each review key, URL and finding.

```sh
export TB_DATA_DIR=/path/to/2026-12-17-release
sha256sum "$TB_DATA_DIR/bids.sqlite"
uv run --locked --project scrapers tb extraction-counts \
  --reviews docs/ground-truth/extraction-qualification/runtime-count-reviews.json \
  --out /tmp/count-report.json
sha256sum /tmp/count-report.json
```

| File | SHA-256 |
| --- | --- |
| `bids.sqlite` | `a4b24366833aa6b2bd28cdbb7b567e1a44b30984a89a15338cccb91b69259d73` |
| `count-report.json` | `6510fb832f6ace2bd4d42f5f9ab746d16d1e46aca99bbc0ecbdca996e3c8d896` |

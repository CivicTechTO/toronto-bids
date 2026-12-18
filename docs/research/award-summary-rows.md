# City award summary rows

## Published prices without names

[Issue #394](https://github.com/CivicTechTO/toronto-bids/issues/394) concerned a completed batch whose response had a price but no supplier name. The December 18, 2026 [public release](https://github.com/CivicTechTO/toronto-bids-data/releases/tag/latest) contains all eight bids for `5713434353`. Seven names have supplier identities. The sixth row shows $73,571,824.34 excluding HST and a blank name. PDF SHA-256 is `a1b126c1d5b0b10ce9c89ae6b4b3b4f796dfccc0120f71790072361714ad45ed`.

### Collector verification on December 18

The delivered SQLite file has SHA-256 `11a81053b354153d19c84fffff9a82f7c7038917192314f164ac9c5d80b0db41`. Its most recent recorded batch collection is the December 17 failure. The corresponding working queue marks the document applied. All 102 batch submissions had ended, with zero failed or queued requests.

On isolated copies, both `tb extraction-batches collect` and `tb extraction-batches refresh` exited 0 with no errors and no documents awaiting publication. A second test simulated restoring an older archive before acknowledgement. It removed only this cached response and the eight derived bids from the copy and set the copied document to cached. Refresh rebuilt the same response from the completed job and exported all eight bids, with exactly one document in the handoff. The request count and total charged were unchanged. HTTP calls and new submissions were disabled throughout. No live job, publication or acknowledgement was needed.

### Opening the December 18 release

The release contains 17 groups of agency awards and 104 groups of agency bids that need the lot column to distinguish their rows. Opening a disposable copy with `b94e456` tried to drop the newer columns during initialization and failed when rebuilding the award index. The [schema](../../scrapers/toronto_bids/store/schema.sql) now accepts those keys, the staff report paired with each decision and the additional portal metadata. An older archive is upgraded before the lot indexes are created.

The rehearsal checked all 10,405 agency bids, 7,794 awards, 5,726 notices and 4,470 headings against the release before and after startup and export. The source fields, lot distinctions and 681 staff report links survived. Supplier IDs and last-seen timestamps were excluded from this comparison because they can be rebuilt.

### Restoring the archive between collection and publication

The batch queue and the extraction cache live in separate databases. If an older archive is restored before acknowledgement, a ready document can have a matching PDF and no cached extraction. The collector now reconstructs a missing result from the original ordered jobs when the manifest and current extractor version still match. Existing results, including explicit empty results, survive. The operation submits no replacement request. Applied, stale and superseded documents are excluded.

The [batch tests](../../scrapers/tests/test_batch_extraction.py) exercise the missing entry, multi-part results, failed export, lost jobs and mismatched manifests. A missing, null or malformed result stays out of the publication handoff. A damaged manifest cannot be acknowledged, even when the digest happens to point to another valid cache entry. A valid result for a different document can still proceed.

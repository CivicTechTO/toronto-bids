# Glossary

Core terms used across the Toronto Bids scraper and dataset.

- **Solicitation**: A competitive procurement opportunity (RFT, RFP, RFQ, etc.).
- **Spine**: The City's OData solicitation feed (`feis_solicitation_published`), which is the authoritative record for competitive City procurements.
- **Award line**: One row in the `award` table. A single solicitation can have multiple award lines for the same supplier (for example, standing-offer call-ups).
- **Non-competitive contract**: A sole-source City award keyed by `workspace_number` (separate from competitive `document_number`).
- **Keyspace**: A distinct identifier system across sources: 10-digit City `document_number`, non-competitive `workspace_number`, agency `(buyer_id, native_ref)`, and portal `(buyer_id, portal_url)`.
- **Portal listing**: A row in `portal_listing` captured from bids&tenders, Bonfire, or MERX, keyed by `(buyer_id, portal_url)` because printed reference labels can be missing or reused.
- **Linking pass**: A post-sync step connecting records across tables (clearing placeholder titles, bridging Ariba postings, parsing/labelling amounts, and building the canonical `supplier` table).
- **Placeholder title**: A solicitation title where the City published the document number itself (such as `Doc-3524228095`) instead of a real description. Stored as `NULL` so real titles can backfill.

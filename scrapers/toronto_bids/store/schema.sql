-- Core City of Toronto competitive solicitations (keyed by 10-digit document_number).
CREATE TABLE IF NOT EXISTS solicitation (
    document_number      TEXT PRIMARY KEY,
    status               TEXT,
    rfx_type             TEXT,
    noip_type            TEXT,
    form_type            TEXT,
    title                TEXT,
    description          TEXT,
    issue_date           TEXT,
    submission_deadline  TEXT,
    category             TEXT,
    division             TEXT,
    buyer_name           TEXT,
    buyer_email          TEXT,
    buyer_phone          TEXT,
    wards                TEXT,
    ariba_posting_link   TEXT,
    odata_id             TEXT,
    source               TEXT,
    -- Provenance for recovered titles; NULL means the City's own feed.
    title_source         TEXT,
    first_seen           TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen            TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Dual-provenance: source is part of the unique key (filter source='odata' to deduplicate).
CREATE TABLE IF NOT EXISTS award (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    document_number       TEXT NOT NULL,
    supplier_name_raw     TEXT,
    supplier_id           INTEGER,
    -- Verbatim published string; aggregate on award_amount_numeric (NULL if not a single CAD amount).
    award_amount          TEXT,
    award_amount_numeric  REAL,
    award_amount_labelled REAL,
    award_amount_verdict  TEXT,
    award_date            TEXT,
    source                TEXT,
    first_seen            TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen             TEXT NOT NULL DEFAULT (datetime('now'))
);

-- One row per award line; db._CONFLICT_TARGETS["award"] must match this expression exactly.
CREATE UNIQUE INDEX IF NOT EXISTS award_line_key ON award (
    document_number, supplier_name_raw,
    COALESCE(award_amount, ''), COALESCE(award_date, ''), source
);

CREATE INDEX IF NOT EXISTS idx_award_docnum ON award (document_number);

-- Sole-source (non-competitive) City contracts.
CREATE TABLE IF NOT EXISTS noncompetitive (
    workspace_number         TEXT PRIMARY KEY,
    supplier_name_raw        TEXT,
    supplier_id              INTEGER,
    reason                   TEXT,
    contract_amount          TEXT,
    contract_amount_numeric  REAL,
    contract_amount_labelled REAL,
    contract_amount_verdict  TEXT,
    contract_date            TEXT,
    recipients               TEXT,
    division                 TEXT,
    council_authority_link   TEXT,
    odata_id                 TEXT,
    source                   TEXT,
    first_seen               TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen                TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Pipeline run history.
CREATE TABLE IF NOT EXISTS sync_run (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    source         TEXT NOT NULL,
    started_at     TEXT NOT NULL,
    finished_at    TEXT,
    status         TEXT NOT NULL,
    rows_fetched   INTEGER DEFAULT 0,
    rows_upserted  INTEGER DEFAULT 0,
    error          TEXT
);

-- Open SAP Ariba Discovery postings (archived before close); document_number is best-effort.
CREATE TABLE IF NOT EXISTS ariba_posting (
    rfx_id              TEXT PRIMARY KEY,
    document_number     TEXT,
    title               TEXT,
    posting_type        TEXT,
    status              TEXT,
    customer_name       TEXT,
    posted_date         TEXT,
    close_date          TEXT,
    categories          TEXT,
    amount_min          TEXT,
    amount_max          TEXT,
    currency            TEXT,
    public_posting_url  TEXT,
    sourcing_url        TEXT,
    external_rfx_id     TEXT,
    raw_json            TEXT,
    source              TEXT,
    first_seen          TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen           TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_ariba_posting_docnum ON ariba_posting (document_number);

-- Index of files inside downloaded Ariba attachment zip bundles (bytes stay on disk).
CREATE TABLE IF NOT EXISTS ariba_attachment (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    document_number TEXT NOT NULL,
    filename        TEXT NOT NULL,
    path            TEXT,
    file_size       INTEGER,
    crc32           TEXT,
    zip_name        TEXT,
    zip_sha256      TEXT,
    first_seen      TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen       TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (document_number, path)
);

CREATE INDEX IF NOT EXISTS idx_ariba_attachment_document ON ariba_attachment (document_number);

-- City suspended and disqualified suppliers registry.
CREATE TABLE IF NOT EXISTS suspended_firm (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    supplier_name_raw  TEXT NOT NULL,
    status             TEXT,
    start_date         TEXT,
    end_date           TEXT,
    suspension_type    TEXT,
    council_authority  TEXT,
    supplier_id        INTEGER,
    source             TEXT,
    first_seen         TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen          TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (supplier_name_raw, council_authority)
);

-- Canonical supplier dimension; supplier_id FKs on fact tables are backfilled by build_supplier_dimension.
CREATE TABLE IF NOT EXISTS supplier (
    supplier_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    supplier_key  TEXT NOT NULL UNIQUE,
    display_name  TEXT,
    variants      TEXT,
    first_seen    TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen     TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Forward-looking capital project pipeline (keyed on name).
CREATE TABLE IF NOT EXISTS capital_project (
    name                     TEXT PRIMARY KEY,
    contract_number          TEXT,
    type_of_work             TEXT,
    scope                    TEXT,
    delivery_division        TEXT,
    owner_division           TEXT,
    target_sourcing_year     TEXT,
    target_award_year        TEXT,
    sourcing_type            TEXT,
    estimated_range          TEXT,
    estimated_term_months    TEXT,
    source                   TEXT,
    first_seen               TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen                TEXT NOT NULL DEFAULT (datetime('now'))
);

-- City Council / committee items (suspended firm authorities, committee awards).
CREATE TABLE IF NOT EXISTS council_item (
    reference      TEXT PRIMARY KEY,
    title          TEXT,
    decision_text  TEXT,
    first_seen     TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen      TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Downloaded PDFs (council staff reports, Award Summary Forms, agency board reports).
CREATE TABLE IF NOT EXISTS background_pdf (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    url             TEXT NOT NULL UNIQUE,
    reference       TEXT,       -- council item; NULL for kind='award_summary'
    document_number TEXT,       -- set for kind='award_summary'
    kind            TEXT,       -- 'bgrd' | 'comm' | 'other' | 'award_summary' | 'agency_board'
    local_path      TEXT,
    sha256          TEXT,
    text            TEXT,
    http_status     INTEGER,    -- permanent error status (404/410) when unavailable; NULL otherwise
    first_seen      TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen       TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_background_pdf_reference ON background_pdf (reference);

-- Winning and losing bids on City solicitations.
CREATE TABLE IF NOT EXISTS bid (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    reference          TEXT,
    document_number    TEXT,
    bidder_name_raw    TEXT NOT NULL,
    supplier_id        INTEGER,
    bid_price          TEXT,
    bid_price_numeric  REAL,
    hst_basis          TEXT,    -- 'including' | 'excluding' | NULL
    price_header       TEXT,
    status             TEXT,
    source             TEXT,
    first_seen         TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen          TEXT NOT NULL DEFAULT (datetime('now'))
);

-- db._CONFLICT_TARGETS["bid"] must match this expression exactly.
CREATE UNIQUE INDEX IF NOT EXISTS bid_key ON bid (
    COALESCE(reference, ''), COALESCE(document_number, ''), bidder_name_raw,
    COALESCE(bid_price, ''), source
);

-- Explicit council item <-> City document_number links.
CREATE TABLE IF NOT EXISTS solicitation_link (
    reference        TEXT PRIMARY KEY,
    document_number  TEXT NOT NULL,
    method           TEXT NOT NULL
);

-- Non-City procuring agencies and corporations.
CREATE TABLE IF NOT EXISTS buyer (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    slug           TEXT NOT NULL UNIQUE,
    name           TEXT,
    kind           TEXT,             -- 'agency' | 'corporation'
    partnered      INTEGER,          -- 1 = not wholly City-owned
    funding_share  REAL,             -- Toronto's funding share where partnered (TRCA: 0.626)
    platform       TEXT,
    notes          TEXT,
    first_seen     TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen      TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Public portal listings (bids&tenders, Bonfire, MERX), keyed by (buyer_id, portal_url)
-- because printed native_ref labels can be missing or reused across unrelated postings.
CREATE TABLE IF NOT EXISTS portal_listing (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    buyer_id     INTEGER NOT NULL REFERENCES buyer(id),
    portal_url   TEXT NOT NULL,
    native_ref   TEXT,
    title        TEXT,
    status       TEXT,
    posted_date  TEXT,
    closing_date TEXT,
    source       TEXT,
    buyer_label  TEXT,
    result_notice TEXT,
    bid_results_publication_date TEXT,
    award_publication_date TEXT,
    first_seen   TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen    TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (buyer_id, portal_url)
);

-- Supporting files are tied to the exact opportunity, including reused printed references.
CREATE TABLE IF NOT EXISTS bonfire_document (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    buyer_id INTEGER NOT NULL,
    portal_url TEXT NOT NULL,
    source_url TEXT NOT NULL,
    filename TEXT NOT NULL,
    kind TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
    archive_path TEXT NOT NULL,
    first_seen TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (buyer_id, portal_url) REFERENCES portal_listing(buyer_id, portal_url),
    UNIQUE (buyer_id, portal_url, source_url, filename, sha256)
);

-- Agency board-report solicitations, keyed on (buyer_id, native_ref).
CREATE TABLE IF NOT EXISTS agency_solicitation (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    buyer_id     INTEGER NOT NULL,
    native_ref   TEXT NOT NULL,
    title        TEXT,
    status       TEXT,
    posted_date  TEXT,
    closing_date TEXT,
    portal_url   TEXT,
    source       TEXT,
    first_seen   TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen    TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (buyer_id, native_ref)
);

CREATE TABLE IF NOT EXISTS agency_award (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    buyer_id             INTEGER NOT NULL,
    native_ref           TEXT NOT NULL,
    supplier_name_raw    TEXT,
    supplier_id          INTEGER,
    award_amount         TEXT,
    award_amount_numeric REAL,
    value_confidential   INTEGER DEFAULT 0,
    award_date           TEXT,
    publication_date     TEXT,
    report_url           TEXT,
    staff_report_url     TEXT,
    lot                  TEXT,
    source               TEXT,
    first_seen           TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen            TEXT NOT NULL DEFAULT (datetime('now'))
);

-- db._CONFLICT_TARGETS["agency_award"] must match this expression exactly.
CREATE UNIQUE INDEX IF NOT EXISTS agency_award_line_key ON agency_award (
    buyer_id, native_ref, COALESCE(supplier_name_raw, ''), COALESCE(award_amount, ''), source, COALESCE(lot, '')
);

CREATE TABLE IF NOT EXISTS agency_bid (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    buyer_id          INTEGER NOT NULL,
    native_ref        TEXT NOT NULL,
    bidder_name_raw   TEXT NOT NULL,
    supplier_id       INTEGER,
    bid_price         TEXT,
    bid_price_numeric REAL,
    hst_basis         TEXT,
    price_header      TEXT,
    status            TEXT,
    result_stage      TEXT,
    lot               TEXT,
    report_url        TEXT,
    source            TEXT,
    first_seen        TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen         TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE UNIQUE INDEX IF NOT EXISTS agency_bid_line_key ON agency_bid (
    buyer_id, native_ref, bidder_name_raw, source, COALESCE(lot, '')
);

CREATE INDEX IF NOT EXISTS idx_agency_award_buyer ON agency_award (buyer_id, native_ref);
CREATE INDEX IF NOT EXISTS idx_agency_bid_buyer ON agency_bid (buyer_id, native_ref);

-- Internal-only tables (excluded from public exports).

-- LLM extraction cache keyed on (sha256, extractor_version).
CREATE TABLE IF NOT EXISTS extraction_cache (
    sha256            TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    result_json       TEXT,
    extracted_at      TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (sha256, extractor_version)
);

-- Maps MERX notice_id to its first observed public URL so incremental runs stay stable.
CREATE TABLE IF NOT EXISTS merx_notice (
    buyer_id   INTEGER NOT NULL REFERENCES buyer(id),
    notice_id  TEXT NOT NULL,
    portal_url TEXT NOT NULL,
    PRIMARY KEY (buyer_id, notice_id),
    UNIQUE (buyer_id, portal_url)
);

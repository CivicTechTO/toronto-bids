import sqlite3
from contextlib import closing
from dataclasses import fields
from importlib import resources

from toronto_bids.amount import parse_agency_amount
from toronto_bids.models import (
    AgencyAward,
    AgencyBid,
    AgencySolicitation,
    PortalListing,
    AribaAttachment,
    AribaPosting,
    Award,
    BackgroundPdf,
    Bid,
    Buyer,
    CapitalProject,
    CouncilItem,
    NonCompetitive,
    Solicitation,
    Supplier,
    SuspendedFirm,
)

# Model -> (table, key_cols). DB-side columns (id, first_seen, last_seen, supplier_id, title_source)
# are omitted from models so upsert_row never overwrites them.
_TABLES = {
    Solicitation: ("solicitation", ["document_number"]),
    NonCompetitive: ("noncompetitive", ["workspace_number"]),
    Award: (
        "award",
        [
            "document_number",
            "supplier_name_raw",
            "award_amount",
            "award_date",
            "source",
        ],
    ),
    AribaPosting: ("ariba_posting", ["rfx_id"]),
    AribaAttachment: ("ariba_attachment", ["document_number", "path"]),
    SuspendedFirm: ("suspended_firm", ["supplier_name_raw", "council_authority"]),
    Supplier: ("supplier", ["supplier_key"]),
    CouncilItem: ("council_item", ["reference"]),
    BackgroundPdf: ("background_pdf", ["url"]),
    CapitalProject: ("capital_project", ["name"]),
    Bid: (
        "bid",
        ["reference", "document_number", "bidder_name_raw", "bid_price", "source"],
    ),
    Buyer: ("buyer", ["slug"]),
    PortalListing: ("portal_listing", ["buyer_id", "portal_url"]),
    AgencySolicitation: ("agency_solicitation", ["buyer_id", "native_ref"]),
    AgencyAward: (
        "agency_award",
        ["buyer_id", "native_ref", "supplier_name_raw", "award_amount", "source", "lot"],
    ),
    AgencyBid: ("agency_bid", ["buyer_id", "native_ref", "bidder_name_raw", "source", "lot"]),
}

# Expression-index conflict targets; must match the COALESCE unique indexes in schema.sql.
_CONFLICT_TARGETS = {
    "award": "document_number, supplier_name_raw, "
    "COALESCE(award_amount, ''), COALESCE(award_date, ''), source",
    "bid": "COALESCE(reference, ''), COALESCE(document_number, ''), bidder_name_raw, "
    "COALESCE(bid_price, ''), source",
    "agency_award": "buyer_id, native_ref, COALESCE(supplier_name_raw, ''), "
    "COALESCE(award_amount, ''), source, COALESCE(lot, '')",
    "agency_bid": "buyer_id, native_ref, bidder_name_raw, source, COALESCE(lot, '')",
}

# Permanent HTTP status codes recorded on background_pdf.http_status so dead PDFs
# are logged as warnings rather than retried indefinitely or treated as nightly failures.
PERMANENT_HTTP_STATUSES = frozenset({404, 410})
# A dead URL with no bytes will never acquire an extraction. Keep pending
# replacements protected, including transient failures with no digest yet.
RETRYABLE_PDF = (
    "(sha256 IS NOT NULL OR http_status IS NULL OR http_status NOT IN "
    f"({','.join(map(str, sorted(PERMANENT_HTTP_STATUSES)))}))"
)


# Published table set shared by export and counts().
EXPORT_TABLES = [
    "solicitation",
    "award",
    "noncompetitive",
    "ariba_posting",
    "ariba_attachment",
    "suspended_firm",
    "supplier",
    "capital_project",
    "council_item",
    "background_pdf",
    "bid",
    "solicitation_link",
    "buyer",
    "portal_listing",
    "bonfire_document",
    "agency_solicitation",
    "agency_award",
    "agency_bid",
    "sync_run",
]

# Obsolete tables removed during schema simplification; dropped idempotently on init_db().
_RETIRED_TABLES = (
    "bid_response_price",
    "bid_response",
    "bid_scope",
    "city_scoped_bid_evidence",
    "city_crosswalk_evidence",
    "city_bid_evidence",
    "city_bulk_bid_evidence",
    "city_native_bid_evidence",
    "city_document_alias_evidence",
    "agency_derivation",
    "agency_coverage",
    "pdf_text",
    "procurement_document",
    "procurement_council_item",
    "procurement_key",
    "procurement",
    "published_award",
    "award_publication",
    "publication_extraction",
    "merx_capture",
    "composite_award",
)


def connect(path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn) -> None:
    schema = resources.files("toronto_bids.store").joinpath("schema.sql").read_text()
    _retire_legacy_schema(conn, schema)
    conn.executescript(schema)
    _add_missing_columns(conn, schema)
    _rebuild_award_for_line_key(conn, schema)
    _upgrade_bid_table(conn, schema)
    _rebuild_ariba_attachment_for_path(conn, schema)
    _backfill_agency_amounts(conn)
    conn.commit()


def _backfill_agency_amounts(conn) -> None:
    """Reviewed imports compare entire rows, including derived numbers. Preserve first/last seen."""
    for table, column in (("agency_award", "award_amount"), ("agency_bid", "bid_price")):
        updates = []
        for row_id, raw in conn.execute(
            f"SELECT id, {column} FROM {table} WHERE {column}_numeric IS NULL AND {column} IS NOT NULL"
        ):
            value = parse_agency_amount(raw, bid=table == "agency_bid")
            if value is not None:
                updates.append((value, row_id, raw))
        if updates:
            conn.executemany(
                f"UPDATE {table} SET {column}_numeric=? WHERE id=? AND {column}=? AND {column}_numeric IS NULL",
                updates,
            )


def _has_pre_lot_key(conn, table):
    """A prior ADD COLUMN can leave the old UNIQUE constraint or expression index in force."""
    indexes = conn.execute('SELECT name FROM pragma_index_list(?) WHERE "unique"', (table,))
    for (name,) in indexes:
        cols = tuple(r[0] for r in conn.execute("SELECT name FROM pragma_index_info(?) ORDER BY seqno", (name,)))
        if table == "agency_bid" and cols == ("buyer_id", "native_ref", "bidder_name_raw", "source"):
            return True
        # SQLite reports a NULL column name for each COALESCE expression.
        if name == "agency_award_line_key" and cols == ("buyer_id", "native_ref", None, None, "source"):
            return True
    return False


def _retire_legacy_schema(conn, schema: str) -> None:
    """Drop retired tables and rebuild any kept table that still holds retired columns or FKs.

    Rebuilding strips dangling `REFERENCES procurement(id)` foreign keys and obsolete columns
    (e.g. `procurement_id`, `publisher_identity_json`, `award_review_context_json`) while
    preserving every kept column, row id, `first_seen`/`last_seen`, and `sqlite_sequence`.
    """
    existing = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    if not existing:
        return

    retired_set = set(_RETIRED_TABLES)
    to_drop = [t for t in _RETIRED_TABLES if t in existing]
    # Only the old key-only stub is obsolete. The November document archive already
    # has the full schema and must survive both migration and subsequent opens.
    if "bonfire_document" in existing:
        fields = {r[1] for r in conn.execute("PRAGMA table_info(bonfire_document)")}
        if fields == {"id", "buyer_id", "portal_url"}:
            to_drop.append("bonfire_document")

    with closing(sqlite3.connect(":memory:")) as canonical:
        canonical.executescript(schema)
        canonical_tables = [
            r[0]
            for r in canonical.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        to_rebuild = []
        for table in canonical_tables:
            if table not in existing:
                continue
            want_cols = {r[1] for r in canonical.execute(f"PRAGMA table_info({table})")}
            have_cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            retired_fk = any(
                fk[2] in retired_set
                for fk in conn.execute(f"PRAGMA foreign_key_list({table})")
            )
            old_lot_key = table in ("agency_bid", "agency_award") and (
                "lot" not in have_cols or _has_pre_lot_key(conn, table)
            )
            if (have_cols - want_cols) or retired_fk or old_lot_key:
                to_rebuild.append(table)

        if not to_drop and not to_rebuild:
            return

        foreign_keys = conn.execute("PRAGMA foreign_keys").fetchone()[0]
        conn.execute("PRAGMA foreign_keys = OFF")
        try:
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                for table in to_drop:
                    conn.execute(f"DROP TABLE IF EXISTS {table}")
                for table in to_rebuild:
                    _replace_table(conn, canonical, table)
                violations = conn.execute("PRAGMA foreign_key_check").fetchall()
                if violations:
                    raise sqlite3.IntegrityError(
                        f"Foreign key violations after retiring legacy schema: {violations[:5]}"
                    )
        finally:
            conn.execute(f"PRAGMA foreign_keys = {foreign_keys}")


def _upgrade_bid_table(conn, schema: str) -> None:
    legacy_bid = any(
        col["name"] == "reference" and col["notnull"]
        for col in conn.execute("PRAGMA table_info(bid)")
    )
    if not legacy_bid:
        return

    with closing(sqlite3.connect(":memory:")) as canonical:
        canonical.executescript(schema)
        foreign_keys = conn.execute("PRAGMA foreign_keys").fetchone()[0]
        conn.execute("PRAGMA foreign_keys = OFF")
        try:
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                _replace_table(conn, canonical, "bid")
        finally:
            conn.execute(f"PRAGMA foreign_keys = {foreign_keys}")


def _replace_table(conn, canonical, table: str) -> None:
    # Build into a temporary name so SQLite never rewrites external FKs during rename.
    replacement = f"_new_{table}"
    ddl = canonical.execute(
        "SELECT sql FROM sqlite_schema WHERE type = 'table' AND name = ?", (table,)
    ).fetchone()[0]
    conn.execute(ddl.replace(f"CREATE TABLE {table} (", f"CREATE TABLE {replacement} (", 1))
    want_cols = [row[1] for row in canonical.execute(f"PRAGMA table_info({table})")]
    have_cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    shared = ", ".join(c for c in want_cols if c in have_cols)
    has_seq = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sqlite_sequence'"
    ).fetchone()
    sequence = (
        conn.execute("SELECT seq FROM sqlite_sequence WHERE name = ?", (table,)).fetchone()
        if has_seq
        else None
    )
    conn.execute(f"INSERT INTO {replacement} ({shared}) SELECT {shared} FROM {table}")
    conn.execute(f"DROP TABLE {table}")
    conn.execute(f"ALTER TABLE {replacement} RENAME TO {table}")
    if sequence is not None:
        updated = conn.execute(
            "UPDATE sqlite_sequence SET seq = MAX(seq, ?) WHERE name = ?",
            (sequence[0], table),
        ).rowcount
        if updated == 0:
            conn.execute(
                "INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)",
                (table, sequence[0]),
            )
    for (sql,) in canonical.execute(
        "SELECT sql FROM sqlite_schema WHERE type = 'index' AND tbl_name = ? AND sql IS NOT NULL",
        (table,),
    ):
        conn.execute(sql)


def _rebuild_award_for_line_key(conn, schema: str) -> bool:
    """Rebuild legacy award table to drop table-level UNIQUE in favor of award_line_key, preserving first_seen. Idempotent."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='award'"
    ).fetchone()
    if row is None or "UNIQUE" not in (row["sql"] or "").upper():
        return False

    cols = [r[1] for r in conn.execute("PRAGMA table_info(award)")]
    quoted = ", ".join(cols)
    conn.executescript("PRAGMA foreign_keys = OFF;")
    try:
        conn.execute("ALTER TABLE award RENAME TO _award_pre73")
        # Drop renamed index first so schema.sql recreates award_line_key on the new table.
        conn.execute("DROP INDEX IF EXISTS award_line_key")
        conn.executescript(schema)
        conn.execute(f"INSERT INTO award ({quoted}) SELECT {quoted} FROM _award_pre73")
        conn.execute("DROP TABLE _award_pre73")
        conn.commit()
    finally:
        conn.executescript("PRAGMA foreign_keys = ON;")
    return True


def _rebuild_ariba_attachment_for_path(conn, schema: str) -> bool:
    """Rebuild legacy ariba_attachment table to key on (document_number, path) instead of filename, preserving first_seen. Idempotent."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='ariba_attachment'"
    ).fetchone()
    if row is None or "document_number, filename)" not in (row["sql"] or ""):
        return False

    cols = [r[1] for r in conn.execute("PRAGMA table_info(ariba_attachment)")]
    quoted = ", ".join(cols)
    conn.executescript("PRAGMA foreign_keys = OFF;")
    try:
        conn.execute("ALTER TABLE ariba_attachment RENAME TO _ariba_attachment_pre123")
        conn.executescript(schema)
        conn.execute(
            f"INSERT INTO ariba_attachment ({quoted}) "
            f"SELECT {quoted} FROM _ariba_attachment_pre123"
        )
        conn.execute("DROP TABLE _ariba_attachment_pre123")
    finally:
        conn.executescript("PRAGMA foreign_keys = ON;")
    return True


def _add_missing_columns(conn, schema: str) -> None:
    """Additively apply nullable or defaulted columns from schema.sql missing in an older DB."""
    ref = sqlite3.connect(":memory:")
    try:
        ref.executescript(schema)
        ref_tables = [
            r[0]
            for r in ref.execute("SELECT name FROM sqlite_master WHERE type='table'")
        ]
        for table in ref_tables:
            actual = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            if not actual:
                continue
            for _cid, name, coltype, notnull, default, _pk in ref.execute(
                f"PRAGMA table_info({table})"
            ):
                if name in actual:
                    continue
                if notnull and default is None:
                    continue  # ADD COLUMN requires a default for NOT NULL
                decl = f"{name} {coltype}".strip()
                if notnull:
                    decl += " NOT NULL"
                if default is not None:
                    decl += f" DEFAULT {default}"
                try:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {decl}")
                except sqlite3.OperationalError:
                    # Skip columns ADD COLUMN cannot retrofit (non-constant defaults, UNIQUE, PRIMARY KEY).
                    continue
    finally:
        ref.close()


def _merged_column(table, column, overwrite):
    first, second = ("excluded", table) if overwrite else (table, "excluded")
    if table == "agency_bid" and column == "bid_price_numeric":
        # A non-numeric price such as “No Bid” must also clear the corresponding number.
        return (f"CASE WHEN {first}.bid_price IS NOT NULL THEN {first}.bid_price_numeric "
                f"ELSE {second}.bid_price_numeric END")
    if table == "agency_award" and column in ("award_date", "report_url", "staff_report_url", "value_confidential"):
        # A reviewed staff/decision pair is a single attribution, including any
        # unknown approval date. An ordinary recap cannot fill its blanks.
        return (f"CASE WHEN {first}.staff_report_url IS NOT NULL THEN {first}.{column} "
                f"WHEN {second}.staff_report_url IS NOT NULL THEN {second}.{column} "
                f"ELSE COALESCE({first}.{column}, {second}.{column}) END")
    return f"COALESCE({first}.{column}, {second}.{column})"


def _upsert_keyed(conn, table, cols, values, key_cols, overwrite: bool) -> None:
    placeholders = ", ".join("?" for _ in cols)
    non_key = [c for c in cols if c not in key_cols]
    sets = {column: _merged_column(table, column, overwrite) for column in non_key}
    if table == "solicitation" and not overwrite:
        ckan_award = """
            solicitation.source = 'ckan_open' AND solicitation.status = 'Open'
            AND excluded.source = 'ckan_awarded' AND excluded.status = 'Awarded'
        """
        for column in ("status", "source"):
            sets[column] = f"CASE WHEN {ckan_award} THEN excluded.{column} ELSE {sets[column]} END"
    if table == "noncompetitive":
        # The derived fields belong to the raw amount that wins the upsert.
        use_incoming = "excluded.contract_amount IS NOT NULL"
        if not overwrite:
            use_incoming += " AND noncompetitive.contract_amount IS NULL"
        sets["contract_amount_numeric"] = (
            f"CASE WHEN {use_incoming} THEN excluded.contract_amount_numeric "
            "ELSE noncompetitive.contract_amount_numeric END"
        )
        changed = f"{sets['contract_amount']} IS NOT noncompetitive.contract_amount"
        for column in ("contract_amount_labelled", "contract_amount_verdict"):
            sets[column] = f"CASE WHEN {changed} THEN NULL ELSE noncompetitive.{column} END"
    if table == "ariba_posting" and overwrite:
        # Search estimates are converted, so replace the entire range only when its source wins.
        use_incoming_range = """
            excluded.currency IS NOT NULL
            OR (CASE WHEN json_valid(excluded.raw_json)
                     THEN json_extract(excluded.raw_json, '$.upperLimit_amount') END) IS NOT NULL
            OR (ariba_posting.currency IS NULL
                AND (ariba_posting.raw_json IS NULL
                     OR (ariba_posting.amount_min IS NULL AND ariba_posting.amount_max IS NULL))
                AND (excluded.amount_min IS NOT NULL OR excluded.amount_max IS NOT NULL))
        """
        for column in ("amount_min", "amount_max", "currency"):
            sets[column] = f"CASE WHEN {use_incoming_range} THEN excluded.{column} ELSE ariba_posting.{column} END"
    assignments = ", ".join(f"{column} = {expr}" for column, expr in sets.items())
    conflict = _CONFLICT_TARGETS.get(table) or ", ".join(key_cols)
    sql = (
        f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders}) "
        f"ON CONFLICT ({conflict}) DO UPDATE SET {assignments}, last_seen = datetime('now')"
    )
    conn.execute(sql, values)


def check_distinct_keys(table, rows) -> None:
    """Require one reviewed row per upsert key, including nullable text normalized by the unique indexes."""
    seen = set()
    for row in rows:
        name, columns = _TABLES[type(row)]
        if name != table:
            raise ValueError(f"Expected a {table} record, got {name}")
        values = (getattr(row, column) for column in columns)
        key = tuple("" if value is None else value for value in values)
        if key in seen:
            raise ValueError(f"Duplicate reviewed key in {table}: {key!r}")
        seen.add(key)


def upsert_row(conn, row, *, overwrite: bool) -> None:
    table, key_cols, cols, values = _row_values(row)
    _upsert_keyed(conn, table, cols, values, key_cols, overwrite)


def _row_values(row):
    """Return (table, key_cols, cols, values) for a model row."""
    try:
        table, key_cols = _TABLES[type(row)]
    except KeyError:
        raise TypeError(f"Cannot upsert row of type {type(row).__name__}") from None
    cols = [f.name for f in fields(row)]
    values = [getattr(row, c) for c in cols]
    if table == "suspended_firm":
        # Coerce NULL council_authority to '' so UNIQUE(supplier_name_raw, council_authority) stays idempotent.
        ca_idx = cols.index("council_authority")
        values[ca_idx] = values[ca_idx] or ""
    return table, key_cols, cols, values


_TOUCHED = "temp._rebuild_touched"


def _rebuild_upsert(conn, row) -> None:
    """Upsert one row for rebuild_rows and record its id in _TOUCHED.

    First touch replaces non-key columns verbatim (including NULL); later touches in the same
    run merge like an overwrite upsert. Preserves id and first_seen.
    """
    table, key_cols, cols, values = _row_values(row)
    non_key = [c for c in cols if c not in key_cols]
    seen = f"{table}.id IN (SELECT id FROM {_TOUCHED})"
    sets = ", ".join(
        f"{c} = CASE WHEN {seen} THEN {_merged_column(table, c, True)} "
        f"ELSE excluded.{c} END"
        for c in non_key
    )
    conflict = _CONFLICT_TARGETS.get(table) or ", ".join(key_cols)
    result = conn.execute(
        f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)}) "
        f"ON CONFLICT ({conflict}) DO UPDATE SET {sets}, last_seen = datetime('now') "
        f"WHERE NOT EXISTS (SELECT 1 FROM {_TOUCHED} WHERE id={table}.id AND protected) "
        f"RETURNING id",
        values,
    ).fetchone()
    if result is not None:
        conn.execute(f"INSERT OR IGNORE INTO {_TOUCHED} (id) VALUES (?)", (result[0],))


def rebuild_rows(conn, rows, *, scope: str, params=()) -> int:
    """Replace rows matching scope via mark-and-sweep, preserving id and first_seen for retained keys.

    rows must be non-empty and of one model type. Does not commit.
    """
    tables = {_row_values(r)[0] for r in rows}
    if len(tables) != 1:
        raise ValueError(f"rebuild_rows needs rows of exactly one table, got {tables}")
    (table,) = tables
    conn.execute(f"CREATE TEMP TABLE IF NOT EXISTS {_TOUCHED} "
                 "(id INTEGER PRIMARY KEY, protected INTEGER NOT NULL DEFAULT 0)")
    conn.execute(f"DELETE FROM {_TOUCHED}")
    try:
        # A pending source may share a unique key with a second report. Protect
        # out-of-scope facts at update time too, using the scope before any writes.
        conn.execute(
            f"INSERT INTO {_TOUCHED} (id, protected) SELECT id, 1 FROM {table} WHERE ({scope}) IS NOT TRUE",
            tuple(params),
        )
        for r in rows:
            _rebuild_upsert(conn, r)
        return conn.execute(
            f"DELETE FROM {table} WHERE ({scope}) "
            f"AND id NOT IN (SELECT id FROM {_TOUCHED})",
            tuple(params),
        ).rowcount
    finally:
        conn.execute(f"DELETE FROM {_TOUCHED}")


def counts(conn) -> dict:
    return {
        t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        for t in EXPORT_TABLES
    }


def last_runs(conn) -> list:
    """Return the most recent sync_run row per source."""
    return conn.execute(
        "SELECT source, status, started_at, rows_upserted, error FROM sync_run "
        "WHERE id IN (SELECT MAX(id) FROM sync_run GROUP BY source) ORDER BY source"
    ).fetchall()


def start_sync_run(conn, source: str) -> int:
    cur = conn.execute(
        "INSERT INTO sync_run (source, started_at, status) VALUES (?, datetime('now'), 'running')",
        (source,),
    )
    conn.commit()
    return cur.lastrowid


def finish_sync_run(
    conn, run_id, *, status, rows_fetched=0, rows_upserted=0, error=None
) -> None:
    conn.execute(
        "UPDATE sync_run SET finished_at = datetime('now'), status = ?, "
        "rows_fetched = ?, rows_upserted = ?, error = ? WHERE id = ?",
        (status, rows_fetched, rows_upserted, error, run_id),
    )
    conn.commit()


def sync_runs_since(conn, after_id: int) -> list[dict]:
    """Return sync_run rows with id > after_id, ordered by id."""
    cur = conn.execute(
        "SELECT source, status, rows_fetched, rows_upserted, error "
        "FROM sync_run WHERE id > ? ORDER BY id",
        (after_id,),
    )
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def is_extracted(conn, sha256: str, extractor_version: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM extraction_cache WHERE sha256=? AND extractor_version=?",
        (sha256, extractor_version),
    ).fetchone()
    return row is not None


def mark_extracted(
    conn, sha256: str, extractor_version: str, result_json: str | None = None
) -> None:
    conn.execute(
        "INSERT INTO extraction_cache (sha256, extractor_version, result_json) "
        "VALUES (?, ?, ?) ON CONFLICT(sha256, extractor_version) DO UPDATE "
        "SET result_json=excluded.result_json, extracted_at=datetime('now')",
        (sha256, extractor_version, result_json),
    )
    conn.commit()


def get_extraction(conn, sha256: str, extractor_version: str) -> str | None:
    row = conn.execute(
        "SELECT result_json FROM extraction_cache "
        "WHERE sha256=? AND extractor_version=?",
        (sha256, extractor_version),
    ).fetchone()
    return row["result_json"] if row else None

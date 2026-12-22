import sqlite3

import pytest

from toronto_bids.models import (
    AgencyAward,
    AgencyBid,
    AribaPosting,
    Award,
    BackgroundPdf,
    Bid,
    CouncilItem,
    NonCompetitive,
    Solicitation,
    Supplier,
    SuspendedFirm,
)
from toronto_bids.store import db


def test_init_creates_tables(conn):
    names = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert {
        "solicitation",
        "award",
        "noncompetitive",
        "ariba_posting",
        "sync_run",
    } <= names


def test_counts_covers_all_export_tables(conn):
    assert set(db.counts(conn)) == set(db.EXPORT_TABLES)


@pytest.mark.parametrize(
    ("row", "table"),
    [
        (Solicitation(document_number="3303123110", status="Awarded", source="odata"), "solicitation"),
        (Award("3303123110", supplier_name_raw="Computer Media Group", award_amount="26773.58", source="odata"), "award"),
        (NonCompetitive("8614", supplier_name_raw="Accuworx Inc", reason="Emergency", source="odata"), "noncompetitive"),
        (AribaPosting(rfx_id="1110015885", document_number="5672751291", title="RFT Watermain", raw_json="{}", source="ariba_discovery"), "ariba_posting"),
        (SuspendedFirm(supplier_name_raw="Duron Ontario Ltd.", status="Suspended", start_date="March 27, 2025", council_authority="2025.GG19.17", source="suspended_firms"), "suspended_firm"),
        (Supplier(supplier_key="compugen inc", display_name="Compugen Inc.", variants='["Compugen Inc."]'), "supplier"),
        (CouncilItem(reference="2025.GG26.3", title="Suspension of X", decision_text="Adopted."), "council_item"),
        (BackgroundPdf(url="https://www.toronto.ca/legdocs/mmis/2025/gg/bgrd/backgroundfile-260581.pdf", reference="2025.GG26.3", kind="bgrd", sha256="abc", text="REPORT FOR ACTION"), "background_pdf"),
    ],
)
def test_upsert_row_is_idempotent(conn, row, table):
    db.upsert_row(conn, row, overwrite=True)
    db.upsert_row(conn, row, overwrite=True)
    assert db.counts(conn)[table] == 1


def test_upsert_row_rejects_unknown_model_type(conn):
    with pytest.raises(TypeError):
        db.upsert_row(conn, object(), overwrite=True)


def test_overwrite_true_lets_new_nonnull_win(conn):
    db.upsert_row(
        conn, Solicitation("3303123110", title=None, source="ckan"), overwrite=False
    )
    db.upsert_row(
        conn,
        Solicitation("3303123110", title="Toner Cartridges", source="odata"),
        overwrite=True,
    )
    row = conn.execute(
        "SELECT title FROM solicitation WHERE document_number='3303123110'"
    ).fetchone()
    assert row["title"] == "Toner Cartridges"


def test_overwrite_false_only_fills_nulls(conn):
    db.upsert_row(
        conn,
        Solicitation("3303123110", division="Purchasing", source="odata"),
        overwrite=True,
    )
    db.upsert_row(
        conn,
        Solicitation("3303123110", division="SOMETHING ELSE", source="ckan"),
        overwrite=False,
    )
    row = conn.execute(
        "SELECT division FROM solicitation WHERE document_number='3303123110'"
    ).fetchone()
    assert row["division"] == "Purchasing"


def test_overwrite_false_backfills_a_null(conn):
    db.upsert_row(
        conn, Solicitation("3303123110", division=None, source="odata"), overwrite=True
    )
    db.upsert_row(
        conn,
        Solicitation("3303123110", division="Toronto Water", source="ckan"),
        overwrite=False,
    )
    row = conn.execute(
        "SELECT division FROM solicitation WHERE document_number='3303123110'"
    ).fetchone()
    assert row["division"] == "Toronto Water"


def test_sync_run_lifecycle(conn):
    run_id = db.start_sync_run(conn, "odata")
    db.finish_sync_run(conn, run_id, status="ok", rows_fetched=10, rows_upserted=10)
    row = conn.execute(
        "SELECT status, rows_fetched FROM sync_run WHERE id=?", (run_id,)
    ).fetchone()
    assert row["status"] == "ok" and row["rows_fetched"] == 10


def test_ariba_posting_later_500_does_not_wipe_snapshot(conn):
    db.upsert_row(
        conn,
        AribaPosting(
            rfx_id="1110015885",
            document_number="5672751291",
            raw_json='{"x":1}',
            source="ariba_discovery",
        ),
        overwrite=True,
    )
    db.upsert_row(
        conn,
        AribaPosting(
            rfx_id="1110015885",
            document_number=None,
            raw_json=None,
            source="ariba_discovery",
        ),
        overwrite=True,
    )
    row = conn.execute(
        "SELECT document_number, raw_json FROM ariba_posting WHERE rfx_id='1110015885'"
    ).fetchone()
    assert row["document_number"] == "5672751291"
    assert row["raw_json"] == '{"x":1}'


def test_upsert_suspended_firm_distinct_authority_is_new_row(conn):
    db.upsert_row(
        conn,
        SuspendedFirm(
            supplier_name_raw="Acme", council_authority="A1", source="suspended_firms"
        ),
        overwrite=True,
    )
    db.upsert_row(
        conn,
        SuspendedFirm(
            supplier_name_raw="Acme", council_authority="A2", source="suspended_firms"
        ),
        overwrite=True,
    )
    assert db.counts(conn)["suspended_firm"] == 2


def test_suspended_firm_overwrite_updates_status(conn):
    db.upsert_row(
        conn,
        SuspendedFirm(
            supplier_name_raw="Duron Ontario Ltd.",
            status="Suspended",
            council_authority="2025.GG19.17",
            source="suspended_firms",
        ),
        overwrite=True,
    )
    db.upsert_row(
        conn,
        SuspendedFirm(
            supplier_name_raw="Duron Ontario Ltd.",
            status="Reinstated",
            council_authority="2025.GG19.17",
            source="suspended_firms",
        ),
        overwrite=True,
    )
    row = conn.execute(
        "SELECT status FROM suspended_firm WHERE supplier_name_raw='Duron Ontario Ltd.'"
    ).fetchone()
    assert row["status"] == "Reinstated"


def test_suspended_firm_null_authority_is_idempotent(conn):
    firm = SuspendedFirm(
        supplier_name_raw="No Authority Co",
        council_authority=None,
        source="suspended_firms",
    )
    db.upsert_row(conn, firm, overwrite=True)
    db.upsert_row(conn, firm, overwrite=True)
    assert db.counts(conn)["suspended_firm"] == 1
    row = conn.execute(
        "SELECT council_authority FROM suspended_firm WHERE supplier_name_raw='No Authority Co'"
    ).fetchone()
    assert row["council_authority"] == ""


def test_upsert_supplier_updates_variants(conn):
    db.upsert_row(
        conn,
        Supplier(
            supplier_key="compugen inc",
            display_name="Compugen Inc",
            variants='["Compugen Inc"]',
        ),
        overwrite=True,
    )
    db.upsert_row(
        conn,
        Supplier(
            supplier_key="compugen inc",
            display_name="Compugen Inc.",
            variants='["Compugen Inc", "Compugen Inc."]',
        ),
        overwrite=True,
    )
    row = conn.execute(
        "SELECT variants FROM supplier WHERE supplier_key='compugen inc'"
    ).fetchone()
    assert row["variants"] == '["Compugen Inc", "Compugen Inc."]'


def test_init_db_adds_missing_column_to_pre_p5a_table():
    c = db.connect(":memory:")
    c.execute(
        "CREATE TABLE suspended_firm ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " supplier_name_raw TEXT NOT NULL,"
        " council_authority TEXT,"
        " source TEXT,"
        " UNIQUE (supplier_name_raw, council_authority))"
    )
    c.commit()

    db.init_db(c)

    cols = {r[1] for r in c.execute("PRAGMA table_info(suspended_firm)")}
    assert "supplier_id" in cols
    c.execute(
        "INSERT INTO suspended_firm (supplier_name_raw, council_authority, source)"
        " VALUES ('Acme', 'A1', 'x')"
    )
    c.execute(
        "UPDATE suspended_firm SET supplier_id = 7 WHERE supplier_name_raw = 'Acme'"
    )
    row = c.execute(
        "SELECT supplier_id FROM suspended_firm WHERE supplier_name_raw = 'Acme'"
    ).fetchone()
    assert row["supplier_id"] == 7
    c.close()


def test_init_db_adds_http_status_column_to_existing_background_pdf():
    c = db.connect(":memory:")
    c.execute(
        "CREATE TABLE background_pdf ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " url TEXT NOT NULL UNIQUE,"
        " reference TEXT,"
        " document_number TEXT,"
        " kind TEXT,"
        " local_path TEXT,"
        " sha256 TEXT,"
        " text TEXT,"
        " first_seen TEXT NOT NULL DEFAULT (datetime('now')),"
        " last_seen TEXT NOT NULL DEFAULT (datetime('now')))"
    )
    c.execute(
        "INSERT INTO background_pdf (url, kind) VALUES ('https://example.com/a.pdf', 'agency_board')"
    )
    c.commit()

    db.init_db(c)

    cols = {r[1] for r in c.execute("PRAGMA table_info(background_pdf)")}
    assert "http_status" in cols
    row = c.execute(
        "SELECT url, http_status FROM background_pdf WHERE url='https://example.com/a.pdf'"
    ).fetchone()
    assert tuple(row) == ("https://example.com/a.pdf", None)
    c.close()


def test_sync_runs_since_returns_only_newer_rows(conn):
    r1 = db.start_sync_run(conn, "odata_solicitations")
    db.finish_sync_run(conn, r1, status="ok", rows_fetched=7446, rows_upserted=12)
    cutoff = r1
    r2 = db.start_sync_run(conn, "ariba_discovery")
    db.finish_sync_run(conn, r2, status="ok", rows_fetched=1670, rows_upserted=0)
    r3 = db.start_sync_run(conn, "ckan_awarded")
    db.finish_sync_run(
        conn, r3, status="failed", rows_fetched=0, rows_upserted=0, error="boom"
    )

    rows = db.sync_runs_since(conn, cutoff)
    assert [r["source"] for r in rows] == ["ariba_discovery", "ckan_awarded"]
    assert rows[0]["rows_fetched"] == 1670 and rows[0]["rows_upserted"] == 0
    assert rows[1]["status"] == "failed" and rows[1]["error"] == "boom"


def test_solicitation_link_table_exists_and_is_counted(conn):
    conn.execute(
        "INSERT INTO solicitation_link (reference, document_number, method) "
        "VALUES ('2016.BD106.3', '5672751291', 'council_pre_ariba')"
    )
    conn.commit()
    assert db.counts(conn)["solicitation_link"] == 1


# --- rebuild_rows ---


def test_rebuild_rows_scoped_delete_preserves_identity_and_coalesces_repeats(conn):
    db.upsert_row(
        conn,
        Bid(reference="2020.BA1.1", document_number="1001", bidder_name_raw="Acme",
            bid_price="100", hst_basis="excluding", price_header="Old Header",
            status="Awarded", source="bid_award_panel"),
        overwrite=True,
    )
    db.upsert_row(
        conn,
        Bid(reference="2020.BA1.1", document_number="1002", bidder_name_raw="To Delete",
            bid_price="200", source="bid_award_panel"),
        overwrite=True,
    )
    db.upsert_row(
        conn,
        Bid(reference="2020.BA2.2", document_number="2001", bidder_name_raw="Out Of Scope",
            bid_price="300", source="other_source"),
        overwrite=True,
    )
    conn.execute("UPDATE bid SET first_seen = '2020-01-01 00:00:00' WHERE bidder_name_raw = 'Acme'")
    conn.commit()
    old_id = conn.execute("SELECT id FROM bid WHERE bidder_name_raw = 'Acme'").fetchone()[0]

    deleted = db.rebuild_rows(
        conn,
        [
            Bid(reference="2020.BA1.1", document_number="1001", bidder_name_raw="Acme",
                bid_price="100", hst_basis=None, price_header="New Header",
                status=None, source="bid_award_panel"),
            Bid(reference="2020.BA1.1", document_number="1001", bidder_name_raw="Acme",
                bid_price="100", hst_basis=None, price_header=None,
                status="Compliant", source="bid_award_panel"),
        ],
        scope="source = ?",
        params=("bid_award_panel",),
    )
    conn.commit()

    assert deleted == 1
    kept = conn.execute(
        "SELECT id, first_seen, hst_basis, price_header, status FROM bid WHERE bidder_name_raw = 'Acme'"
    ).fetchone()
    assert kept["id"] == old_id
    assert kept["first_seen"] == "2020-01-01 00:00:00"
    assert kept["hst_basis"] is None
    assert kept["price_header"] == "New Header"
    assert kept["status"] == "Compliant"
    assert conn.execute("SELECT 1 FROM bid WHERE bidder_name_raw = 'To Delete'").fetchone() is None
    assert conn.execute("SELECT 1 FROM bid WHERE bidder_name_raw = 'Out Of Scope'").fetchone() is not None


def test_rebuild_rows_rejects_empty_or_mixed_rows(conn):
    with pytest.raises(ValueError):
        db.rebuild_rows(conn, [], scope="1=1")
    with pytest.raises(ValueError):
        db.rebuild_rows(
            conn,
            [Bid("Acme", source="s"), Award("1001", source="s")],
            scope="1=1",
        )


# --- award line key & migration ---


def _award_amounts(conn, doc):
    return sorted(
        r[0] for r in conn.execute("SELECT award_amount FROM award WHERE document_number=?", (doc,))
    )


def test_multiple_award_lines_for_one_supplier_all_survive(conn):
    for amt, date in [("9975.00", "2020-01-01"), ("20564.90", "2020-02-01"), ("170000.00", "2020-03-01")]:
        db.upsert_row(
            conn,
            Award("3601120065", supplier_name_raw="Weston Forest Corporation",
                  award_amount=amt, award_date=date, source="odata"),
            overwrite=True,
        )
    conn.commit()
    assert _award_amounts(conn, "3601120065") == ["170000.00", "20564.90", "9975.00"]


def test_award_re_running_same_lines_does_not_duplicate(conn):
    for _ in range(2):
        for amt, date in [("100.00", "2020-01-01"), ("200.00", "2020-02-01")]:
            db.upsert_row(
                conn,
                Award("3601120065", supplier_name_raw="Acme Ltd",
                      award_amount=amt, award_date=date, source="odata"),
                overwrite=True,
            )
        conn.commit()
    assert len(_award_amounts(conn, "3601120065")) == 2


def test_award_null_amount_does_not_duplicate_on_every_sync(conn):
    for _ in range(3):
        db.upsert_row(
            conn,
            Award("3601120065", supplier_name_raw="Acme Ltd",
                  award_amount=None, award_date=None, source="odata"),
            overwrite=True,
        )
        conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM award").fetchone()[0] == 1
    assert conn.execute("SELECT award_amount FROM award").fetchone()[0] is None


def test_award_same_line_from_both_feeds_stays_two_rows(conn):
    for src in ("odata", "ckan_awarded"):
        db.upsert_row(
            conn,
            Award("3601120065", supplier_name_raw="Acme Ltd",
                  award_amount="100.00", award_date="2020-01-01", source=src),
            overwrite=True,
        )
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM award").fetchone()[0] == 2


def test_award_upsert_updates_matching_line_and_keeps_first_seen(conn):
    row = Award("3601120065", supplier_name_raw="Acme Ltd",
                award_amount="100.00", award_date="2020-01-01", source="odata")
    db.upsert_row(conn, row, overwrite=True)
    conn.commit()
    first = conn.execute("SELECT first_seen FROM award").fetchone()[0]
    db.upsert_row(conn, row, overwrite=True)
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM award").fetchone()[0] == 1
    assert conn.execute("SELECT first_seen FROM award").fetchone()[0] == first


def _pre73_db(tmp_path):
    path = tmp_path / "old.sqlite"
    old = sqlite3.connect(path)
    old.executescript("""
        CREATE TABLE award (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_number TEXT NOT NULL, supplier_name_raw TEXT, supplier_id INTEGER,
            award_amount TEXT, award_date TEXT, source TEXT,
            first_seen TEXT NOT NULL DEFAULT (datetime('now')),
            last_seen  TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE (document_number, supplier_name_raw, source)
        );
        INSERT INTO award (document_number, supplier_name_raw, award_amount, award_date,
                           source, first_seen)
        VALUES ('3601120065', 'Weston Forest Corporation', '9975.00', '2020-01-01',
                'odata', '2020-06-01 00:00:00');
    """)
    old.commit()
    old.close()
    return path


def test_award_line_key_migration_drops_old_unique_and_keeps_first_seen(tmp_path):
    path = _pre73_db(tmp_path)
    conn = db.connect(path)
    db.init_db(conn)

    assert conn.execute("SELECT first_seen FROM award").fetchone()[0] == "2020-06-01 00:00:00"
    for amt, date in [("20564.90", "2020-02-01"), ("170000.00", "2020-03-01")]:
        db.upsert_row(
            conn,
            Award("3601120065", supplier_name_raw="Weston Forest Corporation",
                  award_amount=amt, award_date=date, source="odata"),
            overwrite=True,
        )
    conn.commit()
    assert len(_award_amounts(conn, "3601120065")) == 3
    assert "_award_pre73" not in {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    conn.close()


def test_award_line_key_migration_is_idempotent(tmp_path):
    path = _pre73_db(tmp_path)
    conn = db.connect(path)
    schema = db.resources.files("toronto_bids.store").joinpath("schema.sql").read_text()
    assert db._rebuild_award_for_line_key(conn, schema)
    assert not db._rebuild_award_for_line_key(conn, schema)
    assert conn.execute("SELECT COUNT(*) FROM award").fetchone()[0] == 1
    conn.close()


def test_bid_upgrade_preserves_rows(tmp_path):
    path = tmp_path / "legacy.sqlite"
    schema = db.resources.files("toronto_bids.store").joinpath("schema.sql").read_text()
    schema = schema.replace("reference          TEXT,", "reference          TEXT NOT NULL,", 1)

    old = sqlite3.connect(path)
    old.executescript(schema)
    old.executescript("""
        INSERT INTO bid(id, reference, bidder_name_raw, first_seen)
        VALUES (42, '2020.BA5.3', 'Held Supplier', '2020-07-01');
    """)
    old.execute("UPDATE sqlite_sequence SET seq=100 WHERE name = 'bid'")
    old.commit()
    old.close()

    conn = db.connect(path)
    try:
        db.init_db(conn)
        db.upsert_row(conn, Bid(bidder_name_raw="Later Supplier", source="award_summary"), overwrite=True)
        conn.commit()
        db.init_db(conn)

        assert tuple(conn.execute("SELECT id, reference, first_seen FROM bid WHERE id=42").fetchone()) == (
            42, "2020.BA5.3", "2020-07-01",
        )
        assert conn.execute("SELECT id FROM bid WHERE reference IS NULL").fetchone()[0] == 101
    finally:
        conn.close()


def test_init_db_drops_retired_tables_and_strips_procurement_fks(tmp_path):
    path = tmp_path / "prod.sqlite"
    old = sqlite3.connect(path)
    old.executescript("""
        PRAGMA foreign_keys = ON;
        CREATE TABLE procurement (id INTEGER PRIMARY KEY AUTOINCREMENT, merged_into INTEGER REFERENCES procurement(id));
        CREATE TABLE buyer (id INTEGER PRIMARY KEY AUTOINCREMENT, slug TEXT NOT NULL UNIQUE, name TEXT);
        CREATE TABLE solicitation (
            document_number TEXT PRIMARY KEY,
            title TEXT,
            source TEXT,
            title_source TEXT,
            publisher_identity_json TEXT,
            publisher_award_identity_json TEXT,
            procurement_id INTEGER REFERENCES procurement(id),
            first_seen TEXT NOT NULL DEFAULT '2024-01-01 00:00:00',
            last_seen TEXT NOT NULL DEFAULT '2024-01-01 00:00:00'
        );
        CREATE TABLE award (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_number TEXT NOT NULL,
            supplier_name_raw TEXT,
            supplier_id INTEGER,
            award_amount TEXT,
            award_amount_numeric REAL,
            award_amount_labelled REAL,
            award_amount_verdict TEXT,
            award_date TEXT,
            source TEXT,
            procurement_id INTEGER REFERENCES procurement(id),
            first_seen TEXT NOT NULL DEFAULT '2024-01-01 00:00:00',
            last_seen TEXT NOT NULL DEFAULT '2024-01-01 00:00:00'
        );
        CREATE TABLE portal_listing (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            buyer_id INTEGER NOT NULL REFERENCES buyer(id),
            portal_url TEXT NOT NULL,
            native_ref TEXT,
            title TEXT,
            status TEXT,
            posted_date TEXT,
            closing_date TEXT,
            source TEXT,
            procurement_id INTEGER REFERENCES procurement(id),
            first_seen TEXT NOT NULL DEFAULT '2024-01-01 00:00:00',
            last_seen TEXT NOT NULL DEFAULT '2024-01-01 00:00:00',
            UNIQUE (buyer_id, portal_url)
        );
        CREATE TABLE bonfire_document (
            id INTEGER PRIMARY KEY,
            buyer_id INTEGER,
            portal_url TEXT,
            FOREIGN KEY (buyer_id, portal_url) REFERENCES portal_listing(buyer_id, portal_url)
        );
        CREATE TABLE background_pdf (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT NOT NULL UNIQUE,
            reference TEXT,
            document_number TEXT,
            kind TEXT,
            local_path TEXT,
            sha256 TEXT,
            text TEXT,
            award_review_context_json TEXT,
            procurement_id INTEGER REFERENCES procurement(id),
            first_seen TEXT NOT NULL DEFAULT '2024-01-01 00:00:00',
            last_seen TEXT NOT NULL DEFAULT '2024-01-01 00:00:00'
        );
        CREATE TABLE city_bid_evidence (proof_sha256 TEXT PRIMARY KEY);
        CREATE TABLE agency_derivation (id INTEGER PRIMARY KEY);
        CREATE TABLE published_award (source_key TEXT PRIMARY KEY);

        INSERT INTO procurement (id) VALUES (1);
        INSERT INTO buyer (id, slug, name) VALUES (1, 'trca', 'TRCA');
        INSERT INTO solicitation (document_number, title, source, title_source, publisher_identity_json, procurement_id, first_seen)
        VALUES ('5672751291', 'Real Project', 'odata', 'bid_award_panel', '{}', 1, '2023-05-01 00:00:00');
        INSERT INTO award (id, document_number, supplier_name_raw, award_amount, source, procurement_id, first_seen)
        VALUES (77, '5672751291', 'Acme Inc.', '$100.00', 'odata', 1, '2023-05-02 00:00:00');
        INSERT INTO portal_listing (id, buyer_id, portal_url, title, source, procurement_id, first_seen)
        VALUES (12, 1, 'https://trca.bidsandtenders.ca/1', 'Bridge', 'bids_tenders', 1, '2023-05-03 00:00:00');
        INSERT INTO bonfire_document VALUES (1, 1, 'https://trca.bidsandtenders.ca/1');
        INSERT INTO background_pdf (id, url, kind, award_review_context_json, procurement_id, first_seen)
        VALUES (5, 'https://example.com/a.pdf', 'agency_board', '{}', 1, '2023-05-04 00:00:00');
        UPDATE sqlite_sequence SET seq = 200 WHERE name = 'award';
    """)
    old.commit()
    old.close()

    conn = db.connect(path)
    try:
        db.init_db(conn)
        # Re-running init_db must be a clean no-op.
        db.init_db(conn)

        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert not ({"procurement", "city_bid_evidence", "agency_derivation", "published_award"} & tables)
        assert "sha256" in {r[1] for r in conn.execute("PRAGMA table_info(bonfire_document)")}
        assert not conn.execute("SELECT * FROM bonfire_document").fetchall()
        assert "procurement_id" not in {r[1] for r in conn.execute("PRAGMA table_info(solicitation)")}
        assert "publisher_identity_json" not in {r[1] for r in conn.execute("PRAGMA table_info(solicitation)")}
        assert "award_review_context_json" not in {r[1] for r in conn.execute("PRAGMA table_info(background_pdf)")}
        assert conn.execute("PRAGMA foreign_key_list(solicitation)").fetchall() == []
        assert conn.execute("PRAGMA foreign_key_list(award)").fetchall() == []
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

        # Existing data, timestamps, and autoincrement sequences survived.
        sol = conn.execute("SELECT title, title_source, first_seen FROM solicitation WHERE document_number='5672751291'").fetchone()
        assert tuple(sol) == ("Real Project", "bid_award_panel", "2023-05-01 00:00:00")
        aw = conn.execute("SELECT id, supplier_name_raw, first_seen FROM award WHERE id=77").fetchone()
        assert tuple(aw) == (77, "Acme Inc.", "2023-05-02 00:00:00")

        # Subsequent writes succeed with PRAGMA foreign_keys = ON (no dangling procurement FK).
        db.upsert_row(conn, Solicitation("5672751291", title="Real Project", status="Awarded", source="odata"), overwrite=True)
        db.upsert_row(conn, Award("5672751291", supplier_name_raw="New Vendor", award_amount="$50.00", source="odata"), overwrite=True)
        conn.commit()
        new_id = conn.execute("SELECT id FROM award WHERE supplier_name_raw='New Vendor'").fetchone()[0]
        assert new_id == 201
    finally:
        conn.close()


# --- extraction cache ---


def test_extraction_cache_tracks_presence_by_version_idempotently(conn):
    assert not db.is_extracted(conn, "abc123", "v1")
    db.mark_extracted(conn, "abc123", "v1")
    assert db.is_extracted(conn, "abc123", "v1")
    assert not db.is_extracted(conn, "abc123", "v2")
    db.mark_extracted(conn, "abc123", "v1")
    assert conn.execute("SELECT COUNT(*) FROM extraction_cache").fetchone()[0] == 1


def test_extraction_cache_stores_and_updates_result_json(conn):
    assert db.get_extraction(conn, "abc123", "v1") is None
    db.mark_extracted(conn, "abc123", "v1", result_json='{"contracts": []}')
    assert db.get_extraction(conn, "abc123", "v1") == '{"contracts": []}'
    db.mark_extracted(conn, "abc123", "v1", result_json='{"contracts": [{"ref": "X"}]}')
    assert db.get_extraction(conn, "abc123", "v1") == '{"contracts": [{"ref": "X"}]}'
    assert conn.execute("SELECT COUNT(*) FROM extraction_cache").fetchone()[0] == 1


def test_reopen_public_agency_lots_and_staff_links(tmp_path):
    """The December 18 release has repeated awards distinguished only by lot."""
    conn = db.connect(tmp_path / "release.sqlite")
    conn.executescript("""
        CREATE TABLE agency_award (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            buyer_id INTEGER, native_ref TEXT, supplier_name_raw TEXT,
            award_amount TEXT, source TEXT, lot TEXT, staff_report_url TEXT,
            first_seen TEXT, last_seen TEXT
        );
        CREATE UNIQUE INDEX agency_award_line_key ON agency_award (
            buyer_id,native_ref,COALESCE(supplier_name_raw,''),COALESCE(award_amount,''),source,COALESCE(lot,'')
        );
        INSERT INTO agency_award VALUES
            (71, 2, '10021054', 'Firm', NULL, 'trca_board', 'Original', 'staff', 'day1', 'day2'),
            (72, 2, '10021054', 'Firm', NULL, 'trca_board', 'Extension', 'staff', 'day1', 'day2');
    """)
    query = "SELECT id,lot,staff_report_url,first_seen,last_seen FROM agency_award ORDER BY id"
    expected = list(map(tuple, conn.execute(query)))
    for _ in range(2):
        db.init_db(conn)
        assert list(map(tuple, conn.execute(query))) == expected
        assert conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    conn.close()


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize("date", [None, "2019-10-24"])
def test_repeated_award_keeps_the_reviewed_decision_and_date_together(conn, reverse, date):
    rows = [
        AgencyAward(1, "A", "Firm", "$1", award_date=date, report_url="vote", staff_report_url="staff", source="ep_board"),
        AgencyAward(1, "A", "Firm", "$1", award_date="2021-01-01", report_url="recap", source="ep_board"),
    ]
    db.rebuild_rows(conn, rows[::-1] if reverse else rows, scope="1=1")
    assert tuple(conn.execute("SELECT award_date,report_url,staff_report_url FROM agency_award").fetchone()) == (
        date, "vote", "staff")
    db.rebuild_rows(conn, rows[1:], scope="1=1")
    assert tuple(conn.execute("SELECT award_date,report_url,staff_report_url FROM agency_award").fetchone()) == (
        "2021-01-01", "recap", None)


def test_numeric_price_always_matches_the_selected_raw_bid(conn):
    priced = AgencyBid(1, "A", "Firm", "$123", source="trca_board")
    declined = AgencyBid(1, "A", "Firm", "No Bid", status="no_bid", source="trca_board")
    db.rebuild_rows(conn, [priced, declined], scope="1=1")
    assert tuple(conn.execute("SELECT bid_price,bid_price_numeric FROM agency_bid").fetchone()) == ("No Bid", None)
    db.upsert_row(conn, priced, overwrite=False)
    assert tuple(conn.execute("SELECT bid_price,bid_price_numeric FROM agency_bid").fetchone()) == ("No Bid", None)
    db.upsert_row(conn, priced, overwrite=True)
    db.upsert_row(conn, declined, overwrite=True)
    assert tuple(conn.execute("SELECT bid_price,bid_price_numeric FROM agency_bid").fetchone()) == ("No Bid", None)


@pytest.mark.parametrize("lot_added", [None, "agency_bid", "agency_award"])
def test_lot_migration_preserves_existing_ids_and_key_for_unspecified_lots(tmp_path, lot_added):
    conn = db.connect(tmp_path / "prior.sqlite")
    conn.executescript("""
        CREATE TABLE agency_bid (
            id INTEGER PRIMARY KEY AUTOINCREMENT, buyer_id INTEGER, native_ref TEXT, bidder_name_raw TEXT,
            source TEXT, first_seen TEXT, UNIQUE(buyer_id,native_ref,bidder_name_raw,source)
        );
        CREATE TABLE agency_award (
            id INTEGER PRIMARY KEY AUTOINCREMENT, buyer_id INTEGER, native_ref TEXT, supplier_name_raw TEXT,
            award_amount TEXT, source TEXT, first_seen TEXT
        );
        CREATE UNIQUE INDEX agency_award_line_key ON agency_award (
            buyer_id, native_ref, COALESCE(supplier_name_raw,''), COALESCE(award_amount,''), source
        );
        INSERT INTO agency_bid VALUES (41, 1, 'A', 'Firm', 'board', '2019-01-01');
        INSERT INTO agency_award VALUES (42, 1, 'A', 'Firm', '$5', 'board', '2019-01-01');
        UPDATE sqlite_sequence SET seq=100;
    """)
    if lot_added:
        conn.execute(f"ALTER TABLE {lot_added} ADD COLUMN lot TEXT")
        conn.execute(f"ALTER TABLE {lot_added} ADD COLUMN last_seen TEXT DEFAULT '2019-01-01'")
    for _ in range(2):
        db.init_db(conn)
        for lot in (None, "A", "B"):
            db.upsert_row(conn, AgencyBid(1, "A", "Firm", "$5", source="board", lot=lot), overwrite=True)
            db.upsert_row(conn, AgencyAward(1, "A", "Firm", "$5", source="board", lot=lot), overwrite=True)
        conn.commit()
        for table, old_id in (("agency_bid", 41), ("agency_award", 42)):
            rows = conn.execute(f"SELECT lot,id,first_seen FROM {table} ORDER BY lot").fetchall()
            assert [r["lot"] for r in rows] == [None, "A", "B"]
            assert tuple(rows[0]) == (None, old_id, "2019-01-01")
            assert min(r["id"] for r in rows[1:]) > 100
        assert not list(conn.execute("PRAGMA foreign_key_check"))
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    conn.close()


@pytest.mark.parametrize("model,table,party", [
    (AgencyBid, "agency_bid", "bidder_name_raw"),
    (AgencyAward, "agency_award", "supplier_name_raw"),
])
@pytest.mark.parametrize("empty,missing", [("", None), (None, "")])
def test_rekeying_an_unspecified_lot_uses_the_database_key(conn, model, table, party, empty, missing):
    from toronto_bids.linking.agency_reference import normalize_stored_references

    canonical = model(1, "10043380", "Firm", "$5", source="s", lot=empty)
    alias = model(1, "10043380-A", "Firm", "$5", source="s", lot=missing, report_url="report")
    for row in (canonical, alias):
        db.upsert_row(conn, row, overwrite=False)
    before = conn.execute(f"SELECT id FROM {table} WHERE native_ref='10043380'").fetchone()[0]
    assert normalize_stored_references(conn, "trca", 1, "s") == {"normalized": 1, "merged": 1}
    assert [tuple(r) for r in conn.execute(f"SELECT id,native_ref,{party},lot,report_url FROM {table}")] == [
        (before, "10043380", "Firm", empty, "report"),
    ]
    assert normalize_stored_references(conn, "trca", 1, "s") == {"normalized": 0, "merged": 0}


@pytest.mark.parametrize("field", ["supplier_name_raw", "award_amount"])
def test_rekeying_award_matches_null_and_blank_key_fields(conn, field):
    from toronto_bids.linking.agency_reference import normalize_stored_references

    for ref, value in (("10043380", None), ("10043380-A", "")):
        line = {"supplier_name_raw": "Firm", "award_amount": "$5", field: value}
        db.upsert_row(conn, AgencyAward(1, ref, **line, source="s", lot="North"), overwrite=False)
    assert normalize_stored_references(conn, "trca", 1, "s") == {"normalized": 1, "merged": 1}
    assert [tuple(r) for r in conn.execute(f"SELECT native_ref,lot,{field} FROM agency_award")] == [
        ("10043380", "North", None),
    ]


def test_rekeying_a_call_keeps_other_lots_and_preserves_the_matching_review(conn):
    from toronto_bids.linking.agency_reference import normalize_stored_references

    for ref, lot in (("10043380", "A"), ("10043380-A", "A"), ("10043380-B", "B")):
        raw = ref == "10043380"
        db.upsert_row(conn, AgencyBid(1, ref, "Firm", "No Bid" if raw else "$5", source="s", lot=lot),
                      overwrite=False)
        db.upsert_row(conn, AgencyAward(1, ref, "Firm", "$5", source="s", lot=lot,
                                       report_url="recap" if raw else "vote", staff_report_url=None if raw else "staff",
                                       award_date="2025-01-01" if raw else None), overwrite=False)
    normalize_stored_references(conn, "trca", 1, "s")
    assert list(map(tuple, conn.execute(
        "SELECT native_ref,lot,bid_price_numeric FROM agency_bid ORDER BY lot"
    ))) == [("10043380", "A", None), ("10043380", "B", 5)]
    assert list(map(tuple, conn.execute(
        "SELECT native_ref,lot,report_url,staff_report_url,award_date FROM agency_award ORDER BY lot"
    ))) == [("10043380", lot, "vote", "staff", None) for lot in ("A", "B")]

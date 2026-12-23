"""Reviewed rows from the City's submission tables, including repeated reports."""

import hashlib

import pytest

from toronto_bids import cli
from toronto_bids.linking.council import council_document_links
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import BackgroundPdf, Bid, CouncilItem, Solicitation
from toronto_bids.sources import city_bid_tables
from toronto_bids.store import db


@pytest.fixture
def staged(conn, tmp_path, monkeypatch):
    tables = city_bid_tables.tables()
    folder = tmp_path / "documents/council"
    folder.mkdir(parents=True)
    for table in tables:
        ref, doc = table["reference"], table["document"]
        db.upsert_row(conn, CouncilItem(ref, table["title"]), overwrite=False)
        if "odata" in table:
            oid, kind, issued, closed = table["odata"]
            db.upsert_row(conn, Solicitation(doc, source="odata", status="Awarded", rfx_type=kind,
                                            odata_id=oid, issue_date=issued, submission_deadline=closed),
                          overwrite=False)
        for file in table["files"]:
            url = file[0]
            body = b"%PDF-fixture " + url.encode()
            file[1] = hashlib.sha256(body).hexdigest()
            (folder / url.rsplit("/", 1)[1]).write_bytes(body)
            db.upsert_row(conn, BackgroundPdf(url, reference=ref, kind="bgrd"), overwrite=False)
        if table.get("crosswalk"):
            conn.execute("INSERT INTO solicitation_link VALUES (?,?,'city_call_crosswalk')", (ref, doc))
        for name, *values in table["original"]:
            db.upsert_row(conn, Bid(name, ref, doc if table.get("direct") else None,
                                    *(value or None for value in values), source="bid_award_panel"),
                          overwrite=False)
    monkeypatch.setattr(city_bid_tables, "tables", lambda: tables)
    build_supplier_dimension(conn)
    return tmp_path


def test_record_only_the_named_proponents_once_and_keep_council_links(conn, staged):
    assert cli._reviewed_collections()["city-bid-tables"] == (None, city_bid_tables.import_review)
    conn.execute("PRAGMA reverse_unordered_selects=ON")
    before = council_document_links(conn)
    assert "2015.BD3.2" not in before
    assert before["2021.BA155.4"] == before["2021.BA158.1"] == "2991705089"
    city_bid_tables.import_review(conn, staged)
    assert council_document_links(conn) == {
        **before, "2015.BD3.2": "2104143019", "2020.BA77.1": "2056216916",
        "2021.BA124.4": "2525386941", "2022.BA197.1": "3279961432",
    }
    assert {row[0] for row in conn.execute("SELECT bidder_name_raw FROM bid WHERE reference='2015.BD3.2'")} == {
        "Telus Communications Company", "PageNet Canada", "Bell Mobility Inc.", "Rogers Communications Partnership",
    }
    assert list(map(tuple, conn.execute("""
        SELECT reference, count(*) FROM bid WHERE document_number='2991705089' GROUP BY reference
    """))) == [("2021.BA158.1", 13)]
    assert conn.execute("SELECT count(*) FROM council_item").fetchone()[0] == 22
    assert conn.execute("SELECT count(*) FROM background_pdf").fetchone()[0] == 26
    changes = conn.total_changes
    assert not any(city_bid_tables.import_review(conn, staged).values())
    assert changes == conn.total_changes


def test_district_prices_survive_repeated_rows_and_a_later_name_change(conn, staged):
    city_bid_tables.import_review(conn, staged)
    assert tuple(conn.execute("""
        SELECT count(*), count(DISTINCT bidder_name_raw), count(bid_price_numeric),
               count(document_number) FROM bid WHERE reference='2018.BA64.1' AND hst_basis='including'
    """).fetchone()) == (13, 9, 13, 0)
    assert list(map(tuple, conn.execute("""
        SELECT bid_price, price_header FROM bid WHERE reference='2018.BA64.1'
        AND bidder_name_raw='Maaco Collision Repair' ORDER BY bid_price
    """))) == [
        ("$178,924.88", "Evaluated Bid Price (including H.S.T.), Light & Medium Vehicle Repairs, "
                        "District 2, District 3, includes 1% Net 15"),
        ("$234,971.748", "Evaluated Bid Price (including H.S.T.), Heavy Duty Vehicle Repairs, "
                         "District 3 primary, includes 1% Net 15"),
        ("$241,907.68", "Evaluated Bid Price (including H.S.T.), Heavy Duty Vehicle Repairs, "
                        "District 2 secondary, includes 1% Net 15"),
    ]
    assert tuple(conn.execute("""
        SELECT bidder_name_raw FROM bid WHERE reference='2018.BA64.1' AND bid_price='$134,272.25'
    """).fetchone()) == ("A&M Auto Collision and Services",)
    assert not conn.execute("SELECT 1 FROM bid WHERE reference='2019.BA4.9'").fetchone()


def test_revised_reports_keep_the_printed_names_and_add_only_the_new_proponent(conn, staged):
    city_bid_tables.import_review(conn, staged)
    assert list(map(tuple, conn.execute("""
        SELECT reference, count(*), count(bid_price), count(document_number), count(status)
        FROM bid WHERE reference IN ('2019.BA54.2', '2020.BA62.2', '2020.BA75.8', '2019.BA57.1', '2019.BA60.5')
        GROUP BY reference ORDER BY reference
    """))) == [('2019.BA54.2', 88, 0, 0, 0), ('2019.BA60.5', 29, 0, 0, 0), ('2020.BA62.2', 1, 0, 0, 0)]
    assert conn.execute("SELECT bidder_name_raw FROM bid WHERE reference='2020.BA62.2'").fetchone()[0] == (
        "Hammer Heads Program"
    )
    assert {r[0] for r in conn.execute("""
        SELECT bidder_name_raw FROM bid WHERE reference='2019.BA60.5'
        AND (bidder_name_raw LIKE 'Skillsoft%' OR bidder_name_raw LIKE 'The % on Governance')
    """)} == {"Skillsoft", "Skillsoft Corporation", "The Institute on Governance", "The Insistute on Governance"}


def test_ariba_scope_and_thresholds_do_not_imply_prices_or_an_odata_match(conn, staged):
    db.upsert_row(conn, Solicitation("6302190229", source="odata", status="Cancelled",
                                    issue_date="2019-10-07", submission_deadline="2019-11-04"), overwrite=False)
    city_bid_tables.import_review(conn, staged)
    assert list(map(tuple, conn.execute("""
        SELECT reference, document_number, count(*), count(bid_price), count(status)
        FROM bid WHERE reference IN ('2020.BA77.1', '2021.BA124.4', '2022.BA197.1')
        GROUP BY reference, document_number ORDER BY reference
    """))) == [
        ("2020.BA77.1", "2056216916", 4, 0, 0),
        ("2021.BA124.4", "2525386941", 26, 0, 0),
        ("2022.BA197.1", "3279961432", 26, 0, 0),
    ]
    assert {r[0] for r in conn.execute("""
        SELECT bidder_name_raw FROM bid WHERE reference='2020.BA77.1' AND price_header LIKE '%75%'
    """)} == {"Canadian Bearings Ltd.", "Guillevin International", "Wurth Canada Ltd"}
    assert not conn.execute("SELECT 1 FROM solicitation_link WHERE document_number='6302190229'").fetchone()
    assert {r[0] for r in conn.execute("""
        SELECT bidder_name_raw FROM bid WHERE reference='2021.BA124.4'
    """)} >= {"WOOD", "AMEC FOSTER WHEELER ENVIRONMENT & INFRASTRUCTURE", "ALTAPLANNING + DESIGN"}


def test_preserve_keys_and_recover_group_prices_categories_and_explicit_no_bids(conn, staged):
    retained = """
        SELECT id,first_seen,reference,bidder_name_raw,bid_price,bid_price_numeric,supplier_id
        FROM bid WHERE (reference='2019.BA40.11' AND bidder_name_raw IN ('CBRE','ACML'))
        OR reference='2021.BA158.1' OR (reference='2019.BA4.8' AND bid_price='$104,527') ORDER BY id
    """
    original = conn.execute(retained).fetchall()
    assert len(original) == 18
    assert city_bid_tables.import_review(conn, staged) == {
        "removed_bids": 101, "revised_bids": 28, "bid": 259, "solicitation_link": 2,
    }
    build_supplier_dimension(conn)
    assert conn.execute(retained).fetchall() == original
    assert tuple(conn.execute("SELECT count(*), count(bid_price_numeric) FROM bid").fetchone()) == (305, 63)
    assert tuple(conn.execute("""
        SELECT count(*), count(DISTINCT supplier_id), count(bid_price) FROM bid WHERE reference='2020.BA105.1'
    """).fetchone()) == (41, 39, 0)
    assert list(map(tuple, conn.execute("""
        SELECT bidder_name_raw, price_header FROM bid WHERE bidder_name_raw LIKE 'InnoAgile%' ORDER BY price_header
    """))) == [("InnoAgile***", "Category A - Standard"), ("InnoAgile*", "Category B - SAP")]
    assert tuple(conn.execute("""
        SELECT count(*), sum(bid_price_numeric) FROM bid WHERE reference='2019.BA40.10' AND hst_basis='excluding'
    """).fetchone()) == (5, 909775)
    assert tuple(conn.execute("""
        SELECT count(*), count(bid_price_numeric), count(DISTINCT supplier_id) FROM bid
        WHERE reference='2017.BA16.6'
    """).fetchone()) == (5, 0, 5)
    assert tuple(conn.execute("""
        SELECT count(*),count(DISTINCT supplier_id) FROM bid WHERE reference='2019.BA4.8' AND hst_basis='excluding'
    """).fetchone()) == (22, 9)
    assert list(map(tuple, conn.execute("""
        SELECT bidder_name_raw, bid_price, price_header FROM bid WHERE status='non_compliant' ORDER BY bid_price
    """))) == [
        ("Automated Logic Corp.", "$175,925", "Price net of H.S.T., Group 2 – Automated Logic"),
        ("Johnson Controls", "$180,308", "Price net of H.S.T., Group 8 – Metasys"),
        ("Eurasia Auto Centre", "$215,657.67", "Evaluated Bid Price (including H.S.T.), "
                                              "Light & Medium Vehicle Repairs, District 1, * mandatory requirements"),
        ("Ainsworth Inc.", "$36,843", "Price net of H.S.T., Group 5 – Honeywell"),
        ("Eagle Autowerks", "Non-compliant", "Bid Price (excluding HST)*"),
    ]
    assert list(map(tuple, conn.execute("""
        SELECT bidder_name_raw, bid_price, price_header FROM bid
        WHERE status='no_bid' AND bid_price_numeric IS NULL ORDER BY bidder_name_raw
    """))) == [
        ("Cubex Limited", "No Bid", "Bid Price (excluding H.S.T.) *, Lots 1 and 3, excludes miscellaneous cost"),
        ("Hogan Chevrolet Buick GMC Limited", "No bid", "Bid Price (excluding HST)*, Lot 2: Etobicoke York District"),
        ("Humberview Chevrolet Buick GMC", "No Bid", "Bid Price (excluding HST)*, Lot 4: Scarborough District"),
        ("Toromont Material Handling", "No Bid", "Bid Price (excluding H.S.T.) *, Lot 2, excludes miscellaneous cost"),
    ]
    assert list(map(tuple, conn.execute("""
        SELECT bidder_name_raw, bid_price, hst_basis, price_header FROM bid WHERE reference='2019.BA40.11'
        ORDER BY price_header, bidder_name_raw
    """))) == [
        ("ACML", "$748,423.69", "including", "Evaluated Bid Price (including HST), Lot 1"),
        ("CBRE", "$593,250.00", "including", "Evaluated Bid Price (including HST), Lot 1"),
        ("ACML", "$602,144.81", "including", "Evaluated Bid Price (including HST), Lot 2"),
        ("CBRE", "$480,250.00", "including", "Evaluated Bid Price (including HST), Lot 2"),
    ]


@pytest.mark.parametrize("repeat", [False, True])
@pytest.mark.parametrize("change", [
    "UPDATE solicitation SET odata_id='different' WHERE document_number='3694847548'",
    "UPDATE solicitation SET status='Open' WHERE document_number='2991705089'",
    "UPDATE solicitation SET submission_deadline='2021-07-02' WHERE document_number='2991705089'",
    "UPDATE solicitation SET source='other' WHERE document_number='2104143019'",
    "UPDATE solicitation SET rfx_type='RFP' WHERE document_number='2104143019'",
    "UPDATE solicitation SET issue_date='2018-09-18' WHERE document_number='4305185085'",
    "INSERT INTO solicitation(document_number,source) VALUES ('2102349866','odata')",
    "UPDATE council_item SET title='new' WHERE reference='2021.BA155.4'",
    "UPDATE council_item SET decision_text='Adopted' WHERE reference='2021.BA155.4'",
    "UPDATE council_item SET decision_text='Withdrawn' WHERE reference='2021.BA158.1'",
    "DELETE FROM background_pdf WHERE url LIKE '%234866.pdf'",
    "DELETE FROM background_pdf WHERE reference='2019.BA4.9'",
    "UPDATE background_pdf SET sha256='different' WHERE reference='2020.BA75.8'",
    "INSERT INTO bid (reference, bidder_name_raw, source) VALUES ('2019.BA57.1','Skillsoft','other')",
    "INSERT INTO solicitation_link VALUES ('2020.BA77.1','6302190229','other')",
    "INSERT INTO solicitation(document_number,source) VALUES ('3279961432','odata')",
    "UPDATE background_pdf SET http_status=404 WHERE reference='2021.BA155.4'",
    "UPDATE background_pdf SET sha256='new' WHERE reference='2023.BA18.6'",
    "UPDATE background_pdf SET kind='other' WHERE reference='2023.BA27.5'",
    "UPDATE background_pdf SET document_number='2991705089' WHERE reference='2017.BA16.6'",
    "UPDATE solicitation_link SET method='other' WHERE reference='2019.BA40.10'",
    "INSERT INTO solicitation_link VALUES ('2025.BA1.1','2991705089','other')",
    "INSERT INTO solicitation_link VALUES ('2020.BA105.1','1234567890','other')",
    "UPDATE bid SET source='other' WHERE reference='2023.BA27.5'",
    "DELETE FROM bid WHERE reference='2021.BA158.1' AND bidder_name_raw='Star Security Incorporated'",
    "UPDATE bid SET reference='2021.BA159.1' WHERE reference='2021.BA158.1'",
    "UPDATE bid SET document_number=NULL WHERE reference='2021.BA158.1'",
    "UPDATE bid SET hst_basis='including' WHERE reference='2023.BA27.5'",
    "UPDATE bid SET price_header='new' WHERE reference='2023.BA27.5'",
    "UPDATE bid SET status='no_bid' WHERE bid_price='$474,284'",
    "UPDATE bid SET bid_price_numeric=1 WHERE bid_price='$474,284'",
    "UPDATE bid SET bid_price='$1' WHERE bid_price='$474,284'",
    "UPDATE bid SET bidder_name_raw='Other' WHERE bid_price='$474,284'",
    "INSERT INTO bid (reference, document_number, bidder_name_raw, source) "
    "VALUES ('2025.BA1.1','3694847548','Extra','other')",
    "corrupt file",
])
def test_conflicts_in_any_competition_stop_the_review_before_writes(conn, staged, repeat, change):
    if repeat:
        city_bid_tables.import_review(conn, staged)
    if change == "corrupt file":
        (staged / "documents/council/backgroundfile-236520.pdf").write_bytes(b"changed")
    else:
        assert conn.execute(change).rowcount
    before = conn.total_changes
    with pytest.raises(ValueError):
        city_bid_tables.import_review(conn, staged)
    assert conn.total_changes == before


@pytest.mark.parametrize("change", [
    "DELETE FROM bid WHERE reference='2021.BA155.4'",
    "DELETE FROM bid WHERE reference='2021.BA155.4' AND bidder_name_raw='Total'",
    "INSERT INTO solicitation_link VALUES ('2021.BA155.4','2991705089','city_bid_table_review')",
])
def test_do_not_guess_a_partially_repaired_security_call(conn, staged, change):
    conn.execute(change)
    before = conn.total_changes
    with pytest.raises(ValueError, match="BA155"):
        city_bid_tables.import_review(conn, staged)
    assert conn.total_changes == before


def test_city_documents_verifies_only_the_files_for_this_review(staged, monkeypatch, capsys):
    import sys

    from toronto_bids.sources import city_documents

    monkeypatch.setattr(sys, "argv", ["city_documents", str(staged), "--bid-tables"])
    city_documents.main()
    assert capsys.readouterr().out == "Verified 26 City review files (0 downloaded).\n"
    (staged / "documents/council/backgroundfile-171239.pdf").write_bytes(b"other")
    with pytest.raises(ValueError, match="171239"):
        city_documents.main()

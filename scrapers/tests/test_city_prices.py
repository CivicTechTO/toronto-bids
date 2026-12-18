"""Prices belong to the vendors actually listed under each reviewed call."""

import hashlib

import pytest

from toronto_bids import cli
from toronto_bids.models import BackgroundPdf, Bid, Solicitation
from toronto_bids.sources import city_prices
from toronto_bids.store import db


def test_reviewed_collection_uses_the_city_database():
    assert cli._reviewed_collections()["city-bid-prices"] == (None, city_prices.import_prices)


@pytest.fixture
def staged(conn, tmp_path, monkeypatch):
    return stage_reports(conn, tmp_path, monkeypatch, ("2401515363", "2492019000"))


def stage_reports(conn, tmp_path, monkeypatch, documents):
    docs = tmp_path / "documents/city_bulk"
    docs.mkdir(parents=True)
    reports = []
    for number in documents:
        review = next(r for r in city_prices.reports() if r["document"] == number).copy()
        # The real table rows stay fixed. Only the source files are simulated.
        contents = f"%PDF-fixture for {number}".encode()
        digest = review["sha256"] = hashlib.sha256(contents).hexdigest()
        (docs / f"{digest}.pdf").write_bytes(contents)
        reports.append(review)
        for row in (
            Solicitation(number, source="odata", odata_id=review["odata_id"]),
            BackgroundPdf(review["url"], document_number=number, kind="city_bulk", sha256=digest),
        ):
            db.upsert_row(conn, row, overwrite=False)
        names = [r[0] for r in review["rows"]] + review.get("held", [])
        for name in reversed(names):
            db.upsert_row(conn, Bid(name, document_number=number, source="city_bulk"), overwrite=False)
    monkeypatch.setattr(city_prices, "reports", lambda: reports)
    conn.commit()
    return tmp_path


def test_replay_preserves_identity_and_other_sources(conn, staged):
    for doc, source in (("1620200000", "city_bulk"), ("2401515363", "committee_award")):
        db.upsert_row(conn, Bid("Sanscon Construction Ltd.", document_number=doc, source=source), overwrite=False)
    conn.execute("PRAGMA reverse_unordered_selects=ON")
    identity = "SELECT id,first_seen,document_number,bidder_name_raw,supplier_id,source FROM bid ORDER BY id"
    before = list(conn.execute(identity))
    assert city_prices.import_prices(conn, staged) == {"revised_bids": 8}
    assert list(conn.execute(identity)) == before
    assert [tuple(row) for row in conn.execute(
        "SELECT document_number,source,bid_price,bid_price_numeric,hst_basis,status FROM bid "
        "WHERE bidder_name_raw LIKE 'Sanscon%' ORDER BY document_number,source"
    )] == [
        ("1620200000", "city_bulk", None, None, None, None),
        ("2401515363", "city_bulk", "$24,583,124", 24583124, "including", "compliant"),
        ("2401515363", "committee_award", None, None, None, None),
    ]
    assert tuple(conn.execute(
        "SELECT status,bid_price,bid_price_numeric,hst_basis FROM bid WHERE bidder_name_raw='Clean Water Works Inc.'"
    ).fetchone()) == ("non_compliant", None, None, None)
    assert not conn.execute("SELECT 1 FROM award").fetchall()
    assert not conn.execute("SELECT 1 FROM solicitation_link").fetchall()
    before = conn.total_changes
    assert city_prices.import_prices(conn, staged) == {"revised_bids": 0}
    assert conn.total_changes == before


@pytest.mark.parametrize("change", [
    "UPDATE solicitation SET odata_id='other'",
    "UPDATE background_pdf SET http_status=404",
    "UPDATE background_pdf SET sha256='replacement'",
    "UPDATE background_pdf SET kind='bgrd'",
    "UPDATE background_pdf SET url=url || '?other'",
    "UPDATE bid SET reference='new'",
    "UPDATE bid SET source='other'",
    "UPDATE bid SET status='disqualified'",
    "UPDATE bid SET price_header='different'",
    "UPDATE bid SET bid_price_numeric=2.15",
    "UPDATE bid SET bid_price='$1'",
    "UPDATE bid SET hst_basis='excluding'",
    "DELETE FROM bid",
])
def test_changed_final_report_blocks_all_updates(conn, staged, change):
    conn.execute(change + " WHERE document_number='2492019000'")
    before = conn.total_changes
    with pytest.raises(ValueError, match="2492019000"):
        city_prices.import_prices(conn, staged)
    assert conn.total_changes == before


def test_new_firm_or_extra_price_requires_review(conn, staged):
    db.upsert_row(conn, Bid("Capital Sewer Services Inc.", document_number="2492019000",
                            bid_price="$1", source="city_bulk"), overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError, match="2492019000"):
        city_prices.import_prices(conn, staged)
    assert conn.total_changes == before


def test_pdf_is_verified_on_every_run(conn, staged, monkeypatch):
    city_prices.import_prices(conn, staged)
    monkeypatch.setattr(hashlib, "file_digest", lambda f, algorithm: hashlib.sha256(b"different"))
    with pytest.raises(ValueError, match="hash mismatch"):
        city_prices.import_prices(conn, staged)


def test_tables_keep_the_printed_columns_and_disputed_totals():
    reports = city_prices.reports()
    by_document = {r["document"]: r for r in reports}
    assert len(by_document) == len(reports) == 33
    assert len({r["sha256"] for r in reports}) == len(reports)
    for report in reports:
        assert report["page"] >= 1 and report["header"]
        assert report["basis"] in ("including", "excluding")
        assert len(report["rows"]) == len({name for name, *_ in report["rows"]})
        for name, price, status in report["rows"]:
            assert name and status in ("compliant", "non_compliant", "not_stated")
            assert price or status == "non_compliant"
    assert by_document["4098225992"]["rows"][0] == [
        "Avery Weigh-Tronix operating as ITW", "$0**", "non_compliant",
    ]
    assert by_document["1202190133"]["rows"][-1] == [
        "GERRIE ELECTRIC WHOLESALE LIMITED", "$4,371,589.91", "not_stated",
    ]
    assert by_document["4230041922"]["rows"][1] == [
        "Sodrox Chemicals Ltd.", "$10,846,500.00 CAD", "non_compliant",
    ]
    assert by_document["3846791801"]["rows"][0][1:] == ["$24,274,046.53**", "non_compliant"]
    # Every supplier has separate district prices in this table.
    assert "6033190109" not in by_document
    assert by_document["4495674420"]["held"] == ["Four Seasons Site Development Ltd."]
    assert by_document["4747531748"]["held"] == ["Walker Environmental Group Inc."]


@pytest.fixture
def roads(conn, tmp_path, monkeypatch):
    report = next(r for r in city_prices.reports() if r["document"] == "2155284733")
    body = b"%PDF-road-tables"
    digest = report["sha256"] = hashlib.sha256(body).hexdigest()
    path = tmp_path / "documents/city_bulk" / f"{digest}.pdf"
    path.parent.mkdir(parents=True)
    path.write_bytes(body)
    db.upsert_row(conn, BackgroundPdf(report["url"], document_number=report["document"],
                                      kind="city_bulk", sha256=digest), overwrite=False)
    second, = report["tables"]
    assert (second["document"], second["page"]) == ("2155392775", 5)
    for table in (report, second):
        doc = table["document"]
        db.upsert_row(conn, Solicitation(doc, source="odata", odata_id=table["odata_id"]), overwrite=False)
        for name, *_ in table["rows"]:
            db.upsert_row(conn, Bid(name, document_number=doc, source="city_bulk"), overwrite=False)
    monkeypatch.setattr(city_prices, "reports", lambda: [report])
    return tmp_path


def test_a_second_tender_printed_in_the_same_report_has_its_own_prices(conn, roads):
    before = list(conn.execute("SELECT id,document_number,bidder_name_raw,first_seen FROM bid ORDER BY id"))
    assert city_prices.import_prices(conn, roads) == {"revised_bids": 10}
    assert list(map(tuple, conn.execute("""
        SELECT document_number,bidder_name_raw,bid_price_numeric FROM bid
        WHERE document_number='2155392775' ORDER BY bid_price_numeric
    """))) == [
        ("2155392775", "D. Crupi & Sons Limited", 34365426),
        ("2155392775", "Sanscon Construction Ltd.", 37179485),
        ("2155392775", "A & F Di Carlo Construction Inc.", 37817776),
        ("2155392775", "Brennan Paving & Construction Ltd.", 39861981),
        ("2155392775", "Coco Paving Inc.", 41983467),
    ]
    assert list(map(tuple, conn.execute("""
        SELECT document_number,bid_price FROM bid WHERE bidder_name_raw='Sanscon Construction Ltd.'
        ORDER BY document_number
    """))) == [("2155284733", "$34,973,512"), ("2155392775", "$37,179,485")]
    assert conn.execute("""
        SELECT count(*) FROM bid WHERE hst_basis='including' AND status='compliant'
    """).fetchone()[0] == 10
    assert list(conn.execute("SELECT id,document_number,bidder_name_raw,first_seen FROM bid ORDER BY id")) == before
    assert city_prices.import_prices(conn, roads) == {"revised_bids": 0}
    assert conn.execute("SELECT count(*) FROM background_pdf").fetchone()[0] == 1


@pytest.mark.parametrize("change", [
    "DELETE FROM solicitation",
    "UPDATE solicitation SET odata_id='other'",
    "UPDATE solicitation SET source='other'",
    "UPDATE bid SET bidder_name_raw=bidder_name_raw || ' other'",
    "UPDATE bid SET bid_price='$31,793,940'",
    "DELETE FROM bid",
])
def test_either_road_tender_can_block_the_other_table(conn, roads, change):
    conn.execute(change + " WHERE document_number='2155392775'")
    before = conn.total_changes
    with pytest.raises(ValueError, match="2155392775"):
        city_prices.import_prices(conn, roads)
    assert conn.total_changes == before


def test_second_table_cannot_replace_an_independently_recorded_city_source(conn, roads):
    db.upsert_row(conn, BackgroundPdf("https://example.org/another.pdf", document_number="2155392775",
                                      kind="city_bulk", sha256="other"), overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError, match="2155392775"):
        city_prices.import_prices(conn, roads)
    assert conn.total_changes == before


@pytest.fixture
def mixed(conn, tmp_path, monkeypatch):
    return stage_reports(conn, tmp_path, monkeypatch, ("4495674420", "4747531748"))


def test_same_name_with_two_prices_is_held_and_other_prices_retain_scope(conn, mixed):
    assert city_prices.import_prices(conn, mixed) == {"revised_bids": 5}
    yard = "Bid Price Excluding HST, Annual 40,000 Tonnes of Yard Waste Material with or without Haulage"
    solids = "Bid Price Excluding HST, Annual 25,000 Tonnes of Digester Solids Material with or without Haulage Services"
    roads = "Bid Price Excluding HST and Contingency"
    assert list(map(tuple, conn.execute("""
        SELECT bidder_name_raw,bid_price,bid_price_numeric,price_header,hst_basis,status FROM bid ORDER BY bidder_name_raw
    """))) == [
        ("Biogenie Canada Inc.", "$2,140,000.00", 2140000, yard, "excluding", "not_stated"),
        ("D. Crupi & Sons Limited", "$22,474,531.75*", 22474531.75, roads, "excluding", "compliant"),
        ("Four Seasons Site Development Ltd.", None, None, None, None, None),
        ("GFL Environmental Inc.", "$2,810,000.00", 2810000, solids, "excluding", "not_stated"),
        ("Miller Waste System Inc.", "$1,915,520.00 *", 1915520, yard, "excluding", "not_stated"),
        ("Viola Management Inc.", "$24,147,175.57", 24147175.57, roads, "excluding", "compliant"),
        ("Walker Environmental Group Inc.", None, None, None, None, None),
    ]
    assert city_prices.import_prices(conn, mixed) == {"revised_bids": 0}


@pytest.mark.parametrize("change", [
    "DELETE FROM bid",
    "UPDATE bid SET bid_price='$2,557,500.00 **'",
    "UPDATE bid SET bidder_name_raw='Walker Environmental'",
])
def test_dual_offer_must_still_match_the_archived_record(conn, mixed, change):
    conn.execute(change + " WHERE bidder_name_raw='Walker Environmental Group Inc.'")
    before = conn.total_changes
    with pytest.raises(ValueError, match="4747531748"):
        city_prices.import_prices(conn, mixed)
    assert conn.total_changes == before


def test_an_incomplete_set_of_scope_headers_blocks_the_whole_import(conn, mixed):
    city_prices.reports()[1]["columns"].pop("GFL Environmental Inc.")
    before = conn.total_changes
    with pytest.raises(ValueError, match="4747531748"):
        city_prices.import_prices(conn, mixed)
    assert conn.total_changes == before


def test_only_the_opened_cost_envelope_has_a_published_bid(conn, tmp_path, monkeypatch):
    staged = stage_reports(conn, tmp_path, monkeypatch, ["4241423110"])
    assert city_prices.import_prices(conn, staged) == {"revised_bids": 1}
    assert list(map(tuple, conn.execute("""
        SELECT bidder_name_raw,bid_price,bid_price_numeric,hst_basis,status,price_header
        FROM bid ORDER BY bidder_name_raw
    """))) == [
        ("Capital Sewer Services Inc.", None, None, None, None, None),
        ("M. E. Andrews and Associates Limited", "$31,068,041", 31068041, "excluding", "compliant",
         "Bid for the first two-year period, net of all applicable taxes and charges"),
    ]
    assert city_prices.import_prices(conn, staged) == {"revised_bids": 0}
    conn.execute("UPDATE bid SET bid_price='$80,522,567' WHERE bid_price IS NOT NULL")
    with pytest.raises(ValueError, match="4241423110"):
        city_prices.import_prices(conn, staged)

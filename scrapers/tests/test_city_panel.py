"""Remove reviewed non-supplier rows without changing genuine panel submissions."""

import hashlib

import pytest

from toronto_bids import cli
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.linking.council import council_document_links
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.models import BackgroundPdf, Bid, CouncilItem, Solicitation
from toronto_bids.sources import city_panel
from toronto_bids.store import db


@pytest.fixture
def staged(conn, tmp_path, monkeypatch):
    calls = city_panel.calls()
    directory = tmp_path / "documents/council"
    directory.mkdir(parents=True)
    for call in calls:
        ref, doc = call["reference"], call["document"]
        for row in (
            Solicitation(doc, status="Awarded", source="odata", rfx_type="RFQ", odata_id=call["odata_id"],
                         issue_date=call["issued"], submission_deadline=call["closed"]),
            CouncilItem(ref, call["title"]),
        ):
            db.upsert_row(conn, row, overwrite=False)
        for evidence in call["files"]:
            url = evidence[0]
            page = b"%PDF-fixture " + url.encode()
            evidence[1] = hashlib.sha256(page).hexdigest()
            (directory / url.rsplit("/", 1)[1]).write_bytes(page)
            db.upsert_row(conn, BackgroundPdf(url, reference=ref, kind="bgrd"), overwrite=False)
        labels = [(name, None) for name in call["remove"]]
        for name, price, *_ in call["bids"] + labels:
            db.upsert_row(conn, Bid(name, ref, doc, price, price_header=call["header"], hst_basis=call.get("basis"),
                                    source="bid_award_panel"), overwrite=False)
    monkeypatch.setattr(city_panel, "calls", lambda: calls)
    build_supplier_dimension(conn)
    return tmp_path


def test_preserve_supplier_ids_and_prices_when_the_labels_are_removed(conn, staged):
    assert cli._reviewed_collections()["city-panel-review"] == (None, city_panel.import_review)
    conn.execute("PRAGMA reverse_unordered_selects=ON")
    identity = """SELECT id,first_seen,reference,document_number,bidder_name_raw,supplier_id,
                         bid_price,bid_price_numeric,hst_basis,source FROM bid WHERE bid_price IS NOT NULL ORDER BY id"""
    before = list(conn.execute(identity))
    original_links = council_document_links(conn)
    assert len(before) == 10
    assert city_panel.import_review(conn, staged) == {"removed_bids": 3, "revised_bids": 8}
    build_supplier_dimension(conn)
    for corpus in ("committee", "award_summary"):
        backfill_from_extraction(conn, corpus)
    assert list(conn.execute(identity)) == before
    assert conn.execute("SELECT count(*) FROM bid").fetchone()[0] == 10
    assert conn.execute("SELECT count(*) FROM supplier").fetchone()[0] == 7
    assert list(map(tuple, conn.execute("""
        SELECT bidder_name_raw, bid_price, status FROM bid WHERE status IS NOT NULL ORDER BY bidder_name_raw
    """))) == [
        ("NexGen Municipal Inc", "$ 2,116,384.28*", "non_compliant"),
        ("SHAW INDUSTRIES INC.", "NA", "non_compliant"),
    ]
    assert list(map(tuple, conn.execute("""
        SELECT bid_price, price_header FROM bid
        WHERE bidder_name_raw IN ('ARTHUR L WEAVER FLOORING LTD.', 'SHAW INDUSTRIES INC.') ORDER BY bid_price
    """))) == [
        ("$1,069,585.33", "*Bid Amount, Category A, first-year annual quantity"),
        ("$1,079,838.00", "*Bid Amount, Category B, first-year annual quantity"),
        ("NA", "*Bid Amount, Categories A and B, first-year annual quantity"),
    ]
    assert council_document_links(conn) == original_links
    changed = conn.total_changes
    assert city_panel.import_review(conn, staged) == {"removed_bids": 0, "revised_bids": 0}
    assert conn.total_changes == changed


@pytest.mark.parametrize("issue", [
    "UPDATE solicitation SET odata_id='other'",
    "UPDATE solicitation SET issue_date='2023-01-09'",
    "UPDATE solicitation SET submission_deadline='2025-02-13'",
    "UPDATE solicitation SET source='other'",
    "UPDATE council_item SET title='Other'",
    "UPDATE background_pdf SET kind='other'",
    "UPDATE background_pdf SET sha256='other'",
    "UPDATE background_pdf SET http_status=404",
    "UPDATE background_pdf SET document_number='1234'",
    "DELETE FROM background_pdf",
    "DELETE FROM bid WHERE bidder_name_raw='FLOOR MASTER INC.'",
    "DELETE FROM bid WHERE bidder_name_raw='Category B'",
    "UPDATE bid SET bid_price='$1' WHERE bidder_name_raw='Category A'",
    "UPDATE bid SET bid_price_numeric=1 WHERE bidder_name_raw='SHAW INDUSTRIES INC.'",
    "UPDATE bid SET bidder_name_raw='OTHER' WHERE bidder_name_raw='SHAW INDUSTRIES INC.'",
    "UPDATE bid SET hst_basis='including' WHERE bidder_name_raw='SHAW INDUSTRIES INC.'",
    "UPDATE bid SET status='compliant' WHERE bidder_name_raw='SHAW INDUSTRIES INC.'",
    "UPDATE bid SET reference='2024.BA89.2'",
    "UPDATE bid SET document_number='other'",
    "UPDATE bid SET source='other'",
    "UPDATE bid SET price_header='other'",
])
def test_changed_source_or_roster_prevents_all_edits(conn, staged, issue):
    key = "document_number='4239852944'" if issue.startswith("UPDATE solicitation") else "reference='2024.BA89.1'"
    conn.execute(issue + (" AND " if " WHERE " in issue else " WHERE ") + key)
    before = conn.total_changes
    with pytest.raises(ValueError, match="2024.BA89.1"):
        city_panel.import_review(conn, staged)
    assert conn.total_changes == before


@pytest.mark.parametrize("collision", ["different panel", "additional bid", "link", "corrupt PDF"])
def test_evidence_and_identity_checked_even_on_repeat(conn, staged, collision):
    city_panel.import_review(conn, staged)
    if collision == "corrupt PDF":
        (staged / "documents/council/backgroundfile-174002.pdf").write_bytes(b"changed")
    elif collision == "link":
        conn.execute("INSERT INTO solicitation_link VALUES ('2021.BA167.5','4239852944','other')")
    else:
        ref = "2021.BA167.6" if collision == "different panel" else "2021.BA167.5"
        db.upsert_row(conn, Bid("NexGen Municipal Inc", ref, "3130864459", "$1", source="bid_award_panel"),
                      overwrite=False)
    before = conn.total_changes
    with pytest.raises(ValueError):
        city_panel.import_review(conn, staged)
    assert conn.total_changes == before


def test_previously_reviewed_call_can_coexist_with_original_call(conn, staged, monkeypatch):
    original = city_panel.calls()
    monkeypatch.setattr(city_panel, "calls", lambda: original[:1])
    assert city_panel.import_review(conn, staged) == {"removed_bids": 1, "revised_bids": 1}
    monkeypatch.setattr(city_panel, "calls", lambda: original)
    assert city_panel.import_review(conn, staged) == {"removed_bids": 2, "revised_bids": 7}
    assert conn.execute("SELECT count(*) FROM bid").fetchone()[0] == 10

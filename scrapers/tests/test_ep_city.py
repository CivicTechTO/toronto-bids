"""Keep the panel's sewer bids on the council item when the City row mixes two tenders."""

import hashlib

import pytest

from toronto_bids.cli import _reviewed_collections
from toronto_bids.export.document import build_export_document
from toronto_bids.linking import ep_city
from toronto_bids.models import Award, BackgroundPdf, Bid
from toronto_bids.store import db


DOC = "1692016000"
REF = "2016.BD92.4"
TITLE = ("Award of Tender Call No. 69-2016 to Clean Water Works Inc. for the Full Length Trenchless "
         "Rehabilitation of Existing Gravity Sewers")


@pytest.fixture
def reviewed(conn, tmp_path, monkeypatch):
    conn.execute("""
        INSERT INTO solicitation(document_number,source,odata_id,rfx_type,division,issue_date,
                                 submission_deadline,title,title_source)
        VALUES (?, 'odata','0203d822-c1eb-4dc5-acd8-96ad4715fbb9','RFT','Exhibition Place','2016-07-21',
                '2016-08-22',?,'council_pre_ariba')
    """, (DOC, TITLE))
    for source in ("odata", "ckan_awarded"):
        db.upsert_row(conn, Award(DOC, "Clean Water Works Inc.", "7230965.00", "2016-07-20", source), overwrite=False)
    conn.execute("INSERT INTO council_item (reference,title) VALUES (?,?)", (REF, TITLE))
    db.upsert_row(conn, BackgroundPdf(ep_city.SEWER, kind="bgrd", reference=REF), overwrite=False)
    conn.execute("INSERT INTO solicitation_link VALUES (?, ?, 'council_pre_ariba')", (REF, DOC))
    for name, price in [
        ("Clean Water Works Inc.", "$   8,170,990.45"),
        ("Capital Sewer Services Inc.", "$   9,300,458.22"),
        ("Insituform Technologies Limited", "$ 10,876,742.68"),
    ]:
        db.upsert_row(conn, Bid(name, reference=REF, bid_price=price, hst_basis="including",
                                price_header="Bid Price (Incl. HST)", source="bid_award_panel"), overwrite=False)
    conn.commit()
    reports = {}
    for url, path, digest in ep_city.documents(tmp_path):
        path.parent.mkdir(parents=True, exist_ok=True)
        contents = ("%PDF-1.5\n" + url).encode()
        test_digest = hashlib.sha256(contents).hexdigest()
        reports[url] = test_digest
        path.with_name(path.name.replace(digest, test_digest)).write_bytes(contents)
    assert len(reports) == 3
    monkeypatch.setattr(ep_city, "REPORTS", reports)
    return conn, tmp_path


def _snapshot(conn):
    return {name: list(map(tuple, conn.execute(f"SELECT * FROM {name} ORDER BY rowid"))) for name in (
        "solicitation", "solicitation_link", "council_item", "award", "bid", "background_pdf",
    )}


def test_only_the_recovered_title_and_link_change(reviewed):
    conn, directory = reviewed
    slug, resolve = _reviewed_collections()["ep-tender-169"]
    assert slug is None
    before = _snapshot(conn)
    original = build_export_document(conn, "2026-12-18")["solicitations"][0]
    assert len(original["bids"]) == 3 and original["title"] == TITLE
    with conn:
        assert resolve(conn, directory) == {"removed_links": 1, "cleared_titles": 1}
    after = _snapshot(conn)
    for table in ("award", "bid", "background_pdf", "council_item"):
        assert after[table] == before[table]
    assert not after["solicitation_link"]
    document = build_export_document(conn, "2026-12-18")
    call, = document["solicitations"]
    item, = document["council_items"]
    assert not call["bids"] and not call["documents"] and call["awards"] == original["awards"]
    assert call["division"] == "Exhibition Place" and call["title"] is call["title_source"] is None
    assert item["title"] == TITLE and len(item["bids"]) == 3
    assert item["background_pdfs"][0]["url"] == ep_city.SEWER
    assert not document["unlinked_bids"]
    assert resolve(conn, directory) == {"removed_links": 0, "cleared_titles": 0}
    assert _snapshot(conn) == after


@pytest.mark.parametrize("change", [
    "UPDATE solicitation SET issue_date='2016-04-25'",
    "UPDATE solicitation SET title='A new authoritative title'",
    "UPDATE solicitation SET title_source=NULL",
    "UPDATE solicitation SET odata_id='new'",
    "UPDATE solicitation_link SET method='confirmed'",
    "UPDATE solicitation_link SET document_number='another'",
    "UPDATE council_item SET title='Different panel item'",
    "DELETE FROM award WHERE source='odata'",
    "UPDATE award SET award_amount='17.00'",
    "UPDATE bid SET document_number='another'",
    "UPDATE bid SET bidder_name_raw='other'",
    "UPDATE background_pdf SET sha256='replaced'",
    "UPDATE background_pdf SET url='https://example.org/new.pdf'",
])
def test_changed_city_evidence_does_not_clear_anything(reviewed, change):
    conn, directory = reviewed
    conn.execute(change)
    before = _snapshot(conn)
    with pytest.raises(ValueError, match="169-2016"):
        ep_city.isolate(conn, directory)
    assert _snapshot(conn) == before


@pytest.mark.parametrize("index", range(3))
def test_each_source_must_match_before_any_edit(reviewed, index, monkeypatch):
    conn, directory = reviewed
    before = _snapshot(conn)
    originals = list(ep_city.documents(directory))
    url, file, _ = originals[index]
    originals[index] = (url, file, "0" * 64)
    monkeypatch.setattr(ep_city, "documents", lambda _: originals)
    with pytest.raises(ValueError, match="hash mismatch"):
        ep_city.isolate(conn, directory)
    assert _snapshot(conn) == before

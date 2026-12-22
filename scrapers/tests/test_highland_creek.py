"""The six bids received for Highland Creek, tender 213-2019."""

import hashlib

import pytest

from toronto_bids.export.document import build_export_document
from toronto_bids.models import Award, BackgroundPdf, CouncilItem, Solicitation
from toronto_bids.sources import highland_creek as creek
from toronto_bids.store import db


@pytest.fixture
def staged(conn, tmp_path, monkeypatch):
    path = tmp_path / "documents/council/backgroundfile-147737.pdf"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"%PDF-test")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setattr(creek, "SHA256", digest)
    rows = [
        Solicitation(
            "2132019000", odata_id="6c3124fe-fd9e-4755-8755-ab32da030f2a", rfx_type="RFT",
            issue_date="2019-07-31", submission_deadline="2019-10-17", source="odata",
        ),
        Award("2132019000", "Clearway Construction Inc.", "14494400", "2020-06-10", "odata"),
        CouncilItem("2020.BA84.6"),
        BackgroundPdf(creek.REPORT, reference="2020.BA84.6", kind="bgrd", sha256=digest),
    ]
    for row in rows:
        db.upsert_row(conn, row, overwrite=True)
    conn.commit()
    return tmp_path


def test_receipt_includes_noncompliant_and_corrected_bids_once(conn, staged):
    assert creek.import_highland_creek(conn, staged) == {"bid": 6, "solicitation_link": 1}
    before = conn.total_changes
    assert creek.import_highland_creek(conn, staged) == {"bid": 0, "solicitation_link": 0}
    assert conn.total_changes == before
    sol, = build_export_document(conn)["solicitations"]
    assert [d["url"] for d in sol["documents"]] == [creek.REPORT]
    assert [a["award_amount_numeric"] for a in sol["awards"]] == [14494400]
    bids = sorted(sol["bids"], key=lambda b: b["bid_price_numeric"])
    assert len(bids) == 6
    assert all(b["reference"] == "2020.BA84.6" and b["hst_basis"] == "including" for b in bids)
    assert [b["bid_price_numeric"] for b in bids] == [
        11856897.90, 14363882, 14984245.32, 15232400, 15262910, 22294900,
    ]
    assert bids[0]["bid_price"] == "$11,856,897.90**"
    assert bids[0]["status"] == "non_compliant"
    assert bids[1]["bidder_name_raw"] == "Clearway Construction Inc."
    assert bids[1]["bid_price"] == "$14,363,882.00*"
    assert bids[-1]["bid_price"] == "$22,294,900.00*"


@pytest.mark.parametrize("change", [
    "UPDATE solicitation SET issue_date='2019-07-30'",
    "UPDATE award SET award_amount_numeric=0",
    "UPDATE background_pdf SET sha256='changed'",
    "UPDATE background_pdf SET http_status=404",
    "INSERT INTO background_pdf (reference, kind, url, document_number) "
    "VALUES ('2020.BA84.6', 'bgrd', 'other', '123')",
    "INSERT INTO solicitation_link VALUES ('2020.BA84.6', '123', 'other')",
    "INSERT INTO bid (reference, bidder_name_raw) VALUES ('2020.BA84.6', 'Other')",
    "INSERT INTO bid (document_number, bidder_name_raw) VALUES ('2132019000', 'Other')",
])
def test_conflicting_highland_creek_records_block_all_writes(conn, staged, change):
    conn.execute(change)
    before = conn.total_changes
    with pytest.raises(ValueError):
        creek.import_highland_creek(conn, staged)
    assert conn.total_changes == before


def test_highland_creek_checks_local_pdf_bytes(conn, staged):
    (staged / "documents/council/backgroundfile-147737.pdf").write_bytes(b"%PDF-updated")
    with pytest.raises(ValueError, match="hash"):
        creek.import_highland_creek(conn, staged)

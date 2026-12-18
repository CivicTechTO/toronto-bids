"""Historical notices identify the competition even when the award and proposal amounts differ."""

import hashlib

import pytest

from toronto_bids import cli
from toronto_bids.export.document import build_export_document
from toronto_bids.linking import archived_calls
from toronto_bids.linking.council import council_document_links
from toronto_bids.models import Award, BackgroundPdf, Bid, CouncilItem, Solicitation
from toronto_bids.store import db


@pytest.fixture
def evidence(conn, tmp_path, monkeypatch):
    data = archived_calls.manifest()
    folder = tmp_path / "documents/archived_calls"
    folder.mkdir(parents=True)
    for name, evidence in data["files"].items():
        body = evidence["url"].encode()
        evidence["sha256"] = hashlib.sha256(body).hexdigest()
        (folder / name).write_bytes(body)
    for ref, item in data["calls"].items():
        doc = item["document_number"]
        report = data["files"][item["report"]]
        for row in (
            Solicitation(
                doc, status="Awarded", rfx_type=item["rfx_type"], division=item["division"],
                issue_date=item["issue_date"], submission_deadline=item["submission_deadline"],
                odata_id=item["odata_id"], source="odata",
            ),
            Award(doc, item["supplier_name_raw"], item["award_amount"], item["award_date"], "odata"),
            CouncilItem(ref, item["title"]),
            BackgroundPdf(report["url"], reference=ref, kind="bgrd"),
        ):
            db.upsert_row(conn, row, overwrite=False)
        for name, *price in item["bids"]:
            db.upsert_row(conn, Bid(
                name, ref, item.get("panel_number"), price[0] if price else None,
                price_header=item.get("price_header"), source="bid_award_panel",
            ), overwrite=False)
    conn.commit()
    monkeypatch.setattr(archived_calls, "manifest", lambda: data)
    return tmp_path


def test_only_links_change_and_panel_numbers_survive_export(conn, evidence):
    assert cli._reviewed_collections()["archived-calls"] == (None, archived_calls.import_links)
    assert council_document_links(conn) == {"2019.BA55.3": "1798262893", "2020.BA106.2": "2537260626"}
    before = conn.total_changes
    assert archived_calls.import_links(conn, evidence) == {"solicitation_link": 3}
    assert archived_calls.import_links(conn, evidence) == {"solicitation_link": 0}
    assert conn.total_changes == before + 3
    assert council_document_links(conn) == {
        "2019.BA51.1": "9119197187", "2019.BA55.3": "9117197144", "2020.BA106.2": "0106200151",
    }
    document = build_export_document(conn)
    calls = {s["document_number"]: s for s in document["solicitations"]}
    assert [len(calls[doc]["bids"]) for doc in ("9119197187", "9117197144", "0106200151")] == [5, 3, 4]
    assert all(len(call["documents"]) == 1 for call in calls.values())
    assert all(not item["bids"] for item in document["council_items"])
    assert not document["unlinked_bids"]
    assert {b["document_number"] for b in calls["9117197144"]["bids"]} == {"1798262893"}
    assert {b["document_number"] for b in calls["0106200151"]["bids"]} == {"2537260626"}
    assert calls["0106200151"]["awards"][0]["award_amount_numeric"] == 3964447
    assert calls["9117197144"]["awards"][0]["award_amount_numeric"] == 9964217.42
    assert not any(b["bid_price"] for b in calls["9117197144"]["bids"])


@pytest.mark.parametrize("change", [
    "UPDATE solicitation SET odata_id='another'",
    "UPDATE solicitation SET submission_deadline='2019-08-09'",
    "UPDATE award SET award_amount_numeric=14708385",
    "UPDATE award SET supplier_name_raw='Another supplier'",
    "UPDATE council_item SET title='Similar work'",
    "UPDATE background_pdf SET sha256='changed'",
    "UPDATE background_pdf SET http_status=404",
    "INSERT INTO background_pdf (url,reference,kind) VALUES ('other','2020.BA106.2','bgrd')",
    "UPDATE bid SET bid_price='$1' WHERE reference='2020.BA106.2'",
    "DELETE FROM bid WHERE bidder_name_raw='Tenaquip'",
    "UPDATE bid SET document_number='253260626' WHERE reference='2020.BA106.2'",
    "INSERT INTO solicitation (document_number) VALUES ('2537260626')",
    "INSERT INTO bid (bidder_name_raw,document_number) VALUES ('another','0106200151')",
    "INSERT INTO solicitation_link VALUES ('2020.BA106.2','other','other')",
    "INSERT INTO solicitation_link VALUES ('2020.BA999.1','0106200151','other')",
])
def test_conflicting_evidence_aborts_the_whole_group(conn, evidence, change):
    conn.execute(change)
    before = conn.total_changes
    with pytest.raises(ValueError, match="Conflicting"):
        archived_calls.import_links(conn, evidence)
    assert conn.total_changes == before


@pytest.mark.parametrize("name", ["9117-19-7144.html", "158541.pdf", "157365.pdf", "posted-20210919010614.html"])
def test_changed_archived_bytes_cannot_create_a_link(conn, evidence, name):
    (evidence / "documents/archived_calls" / name).write_bytes(b"changed")
    before = conn.total_changes
    with pytest.raises(ValueError, match="hash"):
        archived_calls.import_links(conn, evidence)
    assert conn.total_changes == before


def test_export_rechecks_the_current_database_even_after_success(conn, evidence):
    archived_calls.import_links(conn, evidence)
    conn.execute("UPDATE background_pdf SET sha256='replacement' WHERE reference='2019.BA51.1'")
    conn.execute("UPDATE bid SET bidder_name_raw='Other' WHERE bidder_name_raw='Tenaquip'")
    assert council_document_links(conn) == {"2019.BA55.3": "9117197144", "2020.BA106.2": "2537260626"}
    conn.execute("INSERT INTO solicitation (document_number) VALUES ('1798262893')")
    assert council_document_links(conn)["2019.BA55.3"] == "1798262893"
    assert all(not call["bids"] for call in build_export_document(conn)["solicitations"])

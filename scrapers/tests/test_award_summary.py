"""#114: Award Summary Form infrastructure tests.

Parser tests were removed in #205 (LLM extraction replaces per-source parsers).
These test the download/indexing infrastructure that remains.
"""

import json
from urllib.parse import parse_qs, urlsplit

import pytest

from toronto_bids.extract import EXTRACTOR_VERSION, UNNAMED_BIDDER
from toronto_bids.extraction import backfill_from_extraction
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.sources.award_summary import award_summary_files, fetch_awarded_records, review_unnamed_bids
from toronto_bids.store import db


def test_repeated_invitation_ordinals_across_lots_do_not_collapse_into_one_bid():
    contracts = [{"bids": [{"supplier_name": f"Unnamed invited supplier {n}", "amount_raw": "$50"}]}
                 for n in (1, 2)]
    review_unnamed_bids({"document_number": "other"}, contracts)
    assert [c["bids"][0]["supplier_name"] for c in contracts] == [
        "Unnamed invited supplier 1", "Unnamed invited supplier 2",
    ]


def test_priced_row_description_is_a_placeholder_but_separate_ordinals_are_preserved():
    row = {
        "document_number": "5802358727",
        "url": "https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/hu9OosqEOlRClP0ZtmBteA",
        "sha256": "d900c69d02dc26ef01e57469373a34751353bdafa9bd7f847e8db3cf721f4e07",
    }
    label = "Unknown (row 6 supplier name not shown)"
    bid = {"supplier_name": label, "amount_raw": "$5,179,037.27"}
    bids = [{"supplier_name": f"Bidder {i}"} for i in range(7)]
    bids[5] = bid
    contracts = [{"declared_submissions": 7, "bids": bids}]
    review_unnamed_bids(dict(row, sha256="changed"), contracts)
    assert bid["supplier_name"] == label
    bids[0]["supplier_name"] = "Unnamed invited supplier 1"
    review_unnamed_bids(row, contracts)
    assert bids[0]["supplier_name"] == "Unnamed invited supplier 1"
    assert bid == {"supplier_name": UNNAMED_BIDDER, "amount_raw": "$5,179,037.27"}


@pytest.mark.parametrize("doc,upload,sha,prices,names,expected,status", [
    ("5634455529", "L_-F9nonWcH2w_3zQBSXcg", "57432f6c2cb4062e0e5e0d00263a3fbc6ed387896b76c03f8cb238ee346f77f6",
     ["$3,899,759.50", "$4,657,588.25", "$4,955,837.13", "$4,170,201.92", "$3,300,168.00"],
     ["7850891 Canada Inc.o/a Egnatia Paving", "Joe Pace and Sons Contracting Inc.",
      "Civicon Corporation", "Kingsgate Restoration Inc.", "Martinway Contracting Ltd."],
     5283340, "non_compliant"),
    ("5796093805", "dIk6BF9K-5zcw2DF-SM9UQ", "140046694e618799b480ae35a0cd6b538055f1aa06da335e5ac6b0f9018318b6",
     ["$941,500.00", "$1,022,000.00", "$1,283,625.00", "$1,557,500.00", "$1,575,000.00"],
     ["ACHIEVA HEALTH", "Novo Healthnet Limited",
      "LIFEMARK HEALTH CORP.", "Augury Healthcare Inc.", "EMPOWER PEOPLE TALENT INC."],
     1618575, "not_stated"),
])
def test_reviewed_blank_supplier_cells_survive_replay_without_inventing_a_supplier(
    conn, doc, upload, sha, prices, names, expected, status,
):
    url = "https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/" + upload
    bids = [{"supplier_name": name, "amount_raw": price} for name, price in zip(names, prices)]
    result = {"contracts": [{"declared_submissions": 6, "bids": bids}]}
    raw = json.dumps(result)
    conn.execute("INSERT INTO background_pdf(url,kind,document_number,sha256) VALUES (?,'award_summary',?,?)",
                 (url, doc, sha))
    db.mark_extracted(conn, sha, EXTRACTOR_VERSION, raw)
    for _ in range(2):
        backfill_from_extraction(conn, "award_summary")
        build_supplier_dimension(conn)
        assert conn.execute("SELECT count(*) FROM bid").fetchone()[0] == 6
        row = conn.execute("SELECT bid_price_numeric, hst_basis, status, supplier_id FROM bid WHERE bidder_name_raw=?",
                           (UNNAMED_BIDDER,)).fetchone()
        assert tuple(row) == (expected, "excluding", status, None)
        assert db.get_extraction(conn, sha, EXTRACTOR_VERSION) == raw

    # Neither an unrelated gap nor a later complete extraction takes the correction.
    bids[-1]["supplier_name"] = "Newly identified"
    db.mark_extracted(conn, sha, EXTRACTOR_VERSION, json.dumps(result))
    assert backfill_from_extraction(conn, "award_summary")["bids_written"] == 5
    bids[-1]["supplier_name"] = names[-1]
    bids[-1]["amount_raw"] = "$1"
    db.mark_extracted(conn, sha, EXTRACTOR_VERSION, json.dumps(result))
    assert backfill_from_extraction(conn, "award_summary")["bids_written"] == 5
    bids[-1]["amount_raw"] = prices[-1]
    bids.append({"supplier_name": "Newly identified"})
    db.mark_extracted(conn, sha, EXTRACTOR_VERSION, json.dumps(result))
    assert backfill_from_extraction(conn, "award_summary")["bids_written"] == 6
    assert not conn.execute("SELECT 1 FROM bid WHERE bidder_name_raw=?", (UNNAMED_BIDDER,)).fetchone()


def test_finds_the_award_summary_form_on_a_record():
    rec = {
        "uploadedFilesStaff": [
            {
                "bin_id": "kSj1PnNq2nX0FApSenhvCA",
                "name": "Doc5616191850 Award Summary Form.pdf",
            }
        ]
    }
    assert award_summary_files(rec) == [
        (
            "https://secure.toronto.ca/c3api_upload/retrieve/pmmd_solicitations/kSj1PnNq2nX0FApSenhvCA",
            "Doc5616191850 Award Summary Form.pdf",
        )
    ]


def test_an_award_under_500k_carries_no_form():
    """The form only exists over $500,000 — the panel had no such floor, so the bid record
    thins permanently for small awards. An empty list is the normal case, not an error."""
    assert award_summary_files({"uploadedFilesStaff": []}) == []
    assert award_summary_files({}) == []


def test_other_attachments_are_not_mistaken_for_the_form():
    rec = {"uploadedFilesStaff": [{"bin_id": "x", "name": "Doc123 Addendum 1.pdf"}]}
    assert award_summary_files(rec) == []


@pytest.mark.parametrize("total, server_cap", [(600, 100), (600, 500), (0, 500)])
def test_fetch_awarded_records_paginates_and_stops_at_odata_count(total, server_cap):
    records = [{"id": index} for index in range(total)]
    offsets = []

    class FakeHttp:
        def get_json(self, url):
            query = parse_qs(urlsplit(url).query)
            assert query["$count"] == ["true"]
            offset = int(query["$skip"][0])
            offsets.append(offset)
            limit = min(int(query["$top"][0]), server_cap)
            return {"value": records[offset:offset + limit], "@odata.count": total}

    assert fetch_awarded_records(FakeHttp()) == records
    assert offsets == (list(range(0, total, server_cap)) or [0])


def test_fetch_awarded_records_rejects_empty_page_before_advertised_total():
    class FakeHttp:
        def get_json(self, url):
            query = parse_qs(urlsplit(url).query)
            if query["$skip"] == ["0"]:
                return {"value": [{"id": 1}], "@odata.count": 3}
            return {"value": []}

    with pytest.raises(RuntimeError, match="empty page.*1 of 3"):
        fetch_awarded_records(FakeHttp())


def test_download_award_summaries_skips_held_stores_normalized_and_isolates_failures(
    conn, tmp_path, monkeypatch
):
    from toronto_bids.models import BackgroundPdf
    from toronto_bids.sources import award_summary as mod
    from toronto_bids.sources import council
    from toronto_bids.store import db

    held_url = mod._UPLOAD + "held123"
    db.upsert_row(
        conn,
        BackgroundPdf(url=held_url, kind="award_summary", sha256="existing_sha"),
        overwrite=True,
    )
    conn.commit()

    records = [
        {
            "Solicitation_Document_Number": "Doc5616191849",
            "uploadedFilesStaff": [{"bin_id": "held123", "name": "Award Summary Form.pdf"}],
        },
        {
            "Solicitation_Document_Number": "Doc5616191851",
            "uploadedFilesStaff": [{"bin_id": "bad456", "name": "Award Summary Form.pdf"}],
        },
        {
            "Solicitation_Document_Number": "Doc5616191850",
            "uploadedFilesStaff": [{"bin_id": "good789", "name": "Award Summary Form.pdf"}],
        },
    ]

    class FakeHttp:
        def get_json(self, _url):
            return {"value": records, "@odata.count": len(records)}

    downloaded = []

    def fake_download(_http, url, dest_dir, *, layout=False):
        downloaded.append((url, dest_dir, layout))
        if url.endswith("bad456"):
            raise RuntimeError("network timeout")
        return {
            "local_path": str(tmp_path / "good789.pdf"),
            "sha256": "good_sha256",
            "text": "Extracted award summary text",
        }

    monkeypatch.setattr(council, "download_pdf", fake_download)
    logs = []
    stored = mod.download_award_summaries(conn, FakeHttp(), dest_dir=tmp_path, log=logs.append)

    assert stored == 1
    assert [u for u, _, _ in downloaded] == [mod._UPLOAD + "bad456", mod._UPLOAD + "good789"]
    assert all(layout is True and d == tmp_path for _, d, layout in downloaded)
    assert any("skipped bad456" in m for m in logs)

    rows = {r["url"]: dict(r) for r in conn.execute("SELECT * FROM background_pdf")}
    assert set(rows) == {held_url, mod._UPLOAD + "good789"}
    good = rows[mod._UPLOAD + "good789"]
    assert good["kind"] == "award_summary"
    assert good["document_number"] == "5616191850"
    assert good["sha256"] == "good_sha256"
    assert good["text"] == "Extracted award summary text"


def test_store_award_summary_bids_returns_bids_written(conn, monkeypatch):
    from toronto_bids import extraction
    from toronto_bids.sources.award_summary import store_award_summary_bids

    seen = {}

    def fake_extract(c, corpus, *, log, failures):
        seen.update(conn=c, corpus=corpus, log=log, failures=failures)
        return {"bids_written": 7}

    monkeypatch.setattr(extraction, "extract_and_backfill", fake_extract)
    failures = []
    assert store_award_summary_bids(conn, failures=failures) == 7
    assert seen["conn"] is conn
    assert seen["corpus"] == "award_summary"
    assert seen["failures"] is failures


def _blank_valid_pdf() -> bytes:
    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>\nendobj\n",
    ]
    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode())
    buf.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode()
    )
    return bytes(buf)


def test_download_award_summaries_rejects_html_recaptures_invalid_and_keeps_scanned_pdf(
    conn, tmp_path
):
    import hashlib
    import shutil
    from pathlib import Path

    import pytest
    from toronto_bids.models import BackgroundPdf
    from toronto_bids.sources import award_summary as mod
    from toronto_bids.store import db

    if shutil.which("pdftotext") is None:
        pytest.skip("needs pdftotext")

    valid_pdf = (Path(__file__).parent / "fixtures" / "tiny.pdf").read_bytes()
    scanned_pdf = _blank_valid_pdf()
    html_page = b"<html><body>Scheduled maintenance</body></html>"

    # 1) Valid scanned PDF (text=None) already on disk must NOT be re-downloaded.
    scanned_path = tmp_path / "scanned001"
    scanned_path.write_bytes(scanned_pdf)
    db.upsert_row(
        conn,
        BackgroundPdf(
            url=mod._UPLOAD + "scanned001",
            kind="award_summary",
            document_number="1000000001",
            local_path=str(scanned_path),
            sha256=hashlib.sha256(scanned_pdf).hexdigest(),
            text=None,
        ),
        overwrite=True,
    )

    # 2) Existing invalid cached form (maintenance HTML saved previously) must be recaptured.
    stale_html_path = tmp_path / "stalehtml"
    stale_html_path.write_bytes(html_page)
    db.upsert_row(
        conn,
        BackgroundPdf(
            url=mod._UPLOAD + "stalehtml",
            kind="award_summary",
            document_number="1000000002",
            local_path=str(stale_html_path),
            sha256=hashlib.sha256(html_page).hexdigest(),
            text=None,
        ),
        overwrite=True,
    )
    conn.commit()

    records = [
        {
            "Solicitation_Document_Number": "Doc1000000001",
            "uploadedFilesStaff": [{"bin_id": "scanned001", "name": "Award Summary Form.pdf"}],
        },
        {
            "Solicitation_Document_Number": "Doc1000000002",
            "uploadedFilesStaff": [{"bin_id": "stalehtml", "name": "Award Summary Form.pdf"}],
        },
        {
            "Solicitation_Document_Number": "Doc1000000003",
            "uploadedFilesStaff": [{"bin_id": "maintpage", "name": "Award Summary Form.pdf"}],
        },
        {
            "Solicitation_Document_Number": "Doc1000000004",
            "uploadedFilesStaff": [{"bin_id": "freshgood", "name": "Award Summary Form.pdf"}],
        },
    ]

    responses = {
        "stalehtml": valid_pdf,
        "maintpage": html_page,
        "freshgood": valid_pdf,
    }
    fetched = []

    class FakeHttp:
        def get_json(self, _url):
            return {"value": records, "@odata.count": len(records)}

        def get_bytes(self, url):
            bid = url.rsplit("/", 1)[-1]
            fetched.append(bid)
            return responses[bid]

    failures = []
    stored = mod.download_award_summaries(conn, FakeHttp(), dest_dir=tmp_path, failures=failures)
    assert stored == 2
    assert fetched == ["stalehtml", "maintpage", "freshgood"]
    assert len(failures) == 1 and failures[0][0] == "award_summary_download:maintpage"

    rows = {r["url"]: dict(r) for r in conn.execute("SELECT * FROM background_pdf")}
    assert mod._UPLOAD + "maintpage" not in rows
    assert rows[mod._UPLOAD + "stalehtml"]["sha256"] == hashlib.sha256(valid_pdf).hexdigest()
    assert "HELLO PDF" in rows[mod._UPLOAD + "stalehtml"]["text"]
    assert rows[mod._UPLOAD + "freshgood"]["sha256"] == hashlib.sha256(valid_pdf).hexdigest()

    # On retry, once the maintenance page clears, maintpage is downloaded and stored.
    responses["maintpage"] = valid_pdf
    fetched.clear()
    retry_failures = []
    stored_retry = mod.download_award_summaries(
        conn, FakeHttp(), dest_dir=tmp_path, failures=retry_failures
    )
    assert stored_retry == 1
    assert fetched == ["maintpage"]
    assert retry_failures == []
    row = conn.execute(
        "SELECT sha256, text FROM background_pdf WHERE url=?", (mod._UPLOAD + "maintpage",)
    ).fetchone()
    assert row["sha256"] == hashlib.sha256(valid_pdf).hexdigest() and "HELLO PDF" in row["text"]


def test_enrich_awards_standalone_exits_nonzero_on_rejected_download(
    conn, tmp_path, monkeypatch, capsys
):
    import shutil
    from pathlib import Path

    import pytest
    from toronto_bids import cli, config
    from toronto_bids.sources import award_summary as mod

    if shutil.which("pdftotext") is None:
        pytest.skip("needs pdftotext")

    valid_pdf = (Path(__file__).parent / "fixtures" / "tiny.pdf").read_bytes()
    records = [
        {
            "Solicitation_Document_Number": "Doc1000000010",
            "uploadedFilesStaff": [{"bin_id": "badhtml", "name": "Award Summary Form.pdf"}],
        },
        {
            "Solicitation_Document_Number": "Doc1000000011",
            "uploadedFilesStaff": [{"bin_id": "goodpdf", "name": "Award Summary Form.pdf"}],
        },
    ]

    class FakeHttp:
        def get_json(self, _url):
            return {"value": records, "@odata.count": len(records)}

        def get_bytes(self, url):
            return b"<html>maintenance</html>" if url.endswith("badhtml") else valid_pdf

        def close(self):
            pass

    class KeepOpen:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def close(self):
            pass

    monkeypatch.setattr(config, "AWARD_SUMMARY_DIR", tmp_path)
    monkeypatch.setattr(cli, "_open_db", lambda: KeepOpen(conn))
    monkeypatch.setattr(cli, "HttpClient", FakeHttp)
    monkeypatch.setattr(mod, "store_award_summary_bids", lambda *a, **k: 0)

    rc = cli.main(["enrich-awards", "--download"])
    assert rc == 1
    err = capsys.readouterr().err
    assert "award_summary_download:badhtml" in err
    # Valid sibling form was still archived.
    urls = {r[0] for r in conn.execute("SELECT url FROM background_pdf")}
    assert urls == {mod._UPLOAD + "goodpdf"}


@pytest.mark.parametrize("status", [404, 410])
def test_download_award_summaries_records_permanent_404_and_410_without_failing(
    conn, tmp_path, status
):
    import shutil
    from pathlib import Path
    import httpx
    from toronto_bids.sources import award_summary as mod

    if shutil.which("pdftotext") is None:
        pytest.skip("needs pdftotext")

    valid_pdf = (Path(__file__).parent / "fixtures" / "tiny.pdf").read_bytes()
    records = [
        {
            "Solicitation_Document_Number": "Doc1000000020",
            "uploadedFilesStaff": [{"bin_id": "deadform", "name": "Award Summary Form.pdf"}],
        },
        {
            "Solicitation_Document_Number": "Doc1000000021",
            "uploadedFilesStaff": [{"bin_id": "liveform", "name": "Award Summary Form.pdf"}],
        },
    ]
    fetched = []

    class FakeHttp:
        def get_json(self, _url):
            return {"value": records, "@odata.count": len(records)}

        def get_bytes(self, url):
            fetched.append(url)
            if url.endswith("deadform"):
                req = httpx.Request("GET", url)
                raise httpx.HTTPStatusError(
                    str(status), request=req, response=httpx.Response(status, request=req)
                )
            return valid_pdf

    failures, logs = [], []
    stored = mod.download_award_summaries(
        conn, FakeHttp(), dest_dir=tmp_path, log=logs.append, failures=failures
    )
    assert stored == 1
    assert failures == []
    assert any(f"HTTP {status}" in line and "deadform" in line for line in logs)
    row = conn.execute(
        "SELECT sha256, http_status, document_number FROM background_pdf WHERE url=?",
        (mod._UPLOAD + "deadform",),
    ).fetchone()
    assert tuple(row) == (None, status, "1000000020")

    # Second run does not retry the permanently absent award summary form.
    fetched.clear()
    failures2 = []
    assert mod.download_award_summaries(
        conn, FakeHttp(), dest_dir=tmp_path, failures=failures2
    ) == 0
    assert failures2 == []
    assert fetched == []

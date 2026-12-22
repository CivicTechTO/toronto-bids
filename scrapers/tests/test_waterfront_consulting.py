"""Read-only Waterfront expenditure review. The monthly ledger remains authoritative."""

import csv
import hashlib
import io
from pathlib import Path
from zipfile import ZipFile

import pytest

from toronto_bids.buyers import seed_buyers
from toronto_bids.linking import waterfront_consulting as review
from toronto_bids.models import AgencyAward, AgencySolicitation
from toronto_bids.sources import waterfront
from toronto_bids.store import db


def _write(folder, content, suffix):
    folder.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(content).hexdigest()
    (folder / (digest + suffix)).write_bytes(content)
    return digest


def _xlsx():
    output = io.BytesIO()
    with ZipFile(output, "w") as book:
        book.writestr("xl/sharedStrings.xml",
                      '<sst><si><r><t>Toronto Waterfront </t></r><r><t>Revitalization Corporation</t></r></si>'
                      '<si><t>Waterfront Secretariat</t></si></sst>')
        book.writestr("xl/workbook.xml",
                      '<workbook xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                      '<sheets><sheet name="2019 Consult Exp" r:id="r1"/></sheets></workbook>')
        book.writestr("xl/_rels/workbook.xml.rels",
                      '<Relationships><Relationship Id="r1" Target="worksheets/sheet2.xml"/></Relationships>')
        lines = []
        for i, (issuer, ref) in enumerate([(0, "2352"), (1, "2352"), (0, "1234"), (0, "1234.R01, 1235")], 40):
            lines.append(f'<row r="{i}"><c r="E{i}" t="s"><v>{issuer}</v></c>'
                         f'<c r="F{i}"><v>43773</v></c><c r="G{i}" t="inlineStr"><is><t>{ref}</t></is></c>'
                         f'<c r="H{i}" t="inlineStr"><is><t>Example consultant</t></is></c>'
                         f'<c r="I{i}" t="inlineStr"><is><t>Fundraising advice</t></is></c>'
                         f'<c r="J{i}"><v>54321</v></c></row>')
        book.writestr("xl/worksheets/sheet2.xml", "<worksheet><sheetData>" + "".join(lines) + "</sheetData></worksheet>")
    return output.getvalue()


@pytest.fixture
def staged(conn, tmp_path, monkeypatch):
    buyer = seed_buyers(conn)["waterfront-toronto"]
    html = (Path(__file__).parent / "fixtures/waterfront/awards.html").read_bytes()
    sha = _write(tmp_path / "waterfront", html, ".html")
    book = _write(tmp_path / "agencies/consulting", _xlsx(), ".xlsx")
    blocks = waterfront.parse_publication(html)
    month = blocks[0]["publication_month"]
    ref = month + "#1"
    db.upsert_row(conn, AgencySolicitation(buyer, ref, "Fundraising advice", source="waterfront"), overwrite=False)
    db.upsert_row(conn, AgencyAward(buyer, ref, "Example consultant", award_date=month, publication_date=month,
                                   report_url=waterfront.URL, source="waterfront"), overwrite=False)
    entries = review.ledger_rows(conn)
    monkeypatch.setattr(review, "DATA", {
        "ledger_sha256": sha, "ledger_rows_sha256": review.digest_rows(entries), "blocks": len(blocks),
        "workbooks": {"test": ["https://example.com/expenditures.xlsx", book]},
        "counts": {"2019": 3}, "secretariat": 1, "distinct_cells": 3,
        "comparisons": {"2352": [ref, "Similar scope"]}, "holds": {}, "conflicts": [],
    })
    return tmp_path


def test_separate_records_and_ignore_other_buyers_and_payments(conn, staged):
    conn.execute("PRAGMA query_only=ON")
    seen = conn.total_changes
    out = io.StringIO()
    totals = review.export(conn, staged, out)
    assert totals == {"workbook_rows": 3, "distinct_cells": 3, "secretariat_excluded": 1, "ledger_awards": 1,
                      "candidate_rows": 1}
    assert conn.total_changes == seen
    assert "54321" not in out.getvalue() and "Waterfront Secretariat" not in out.getvalue()
    observations = list(csv.DictReader(io.StringIO(out.getvalue())))
    assert [r["sheet_row"] for r in observations] == ["40", "42", "43"]
    first, other, grouped = observations
    assert first["workbook_date"] == "2019-11-04"
    assert first["sheet"] == "2019 Consult Exp"
    assert first["consultant"] == first["ledger_recipient"] == "Example consultant"
    assert first["candidate_reference"].endswith("#1")
    assert first["ledger_url"] == waterfront.URL
    assert first["ledger_sha256"] == review.DATA["ledger_sha256"]
    assert not {"award_date", "award_amount", "bid_price"} & first.keys()
    assert not other["candidate_reference"] and not other["ledger_recipient"]
    assert grouped["contract_cell"] == "1234.R01, 1235"
    assert grouped["review"] == "Grouped references"


@pytest.mark.parametrize("issue", [
    "UPDATE agency_award SET supplier_name_raw='Changed'",
    "UPDATE agency_award SET award_amount='$1'",
    "UPDATE agency_award SET award_amount_numeric=1",
    "UPDATE agency_solicitation SET title='Different title'",
    "UPDATE agency_solicitation SET source='other'",
    "DELETE FROM agency_award",
])
def test_ledger_changes_prevent_any_crosswalk(conn, staged, issue):
    conn.execute(issue)
    out = io.StringIO()
    with pytest.raises(ValueError):
        review.export(conn, staged, out)
    assert not out.getvalue()


@pytest.mark.parametrize("extension", [".xlsx", ".html"])
@pytest.mark.parametrize("missing", [False, True])
def test_require_original_sources(conn, staged, extension, missing):
    target, = staged.rglob("*" + extension)
    if missing:
        target.unlink()
    else:
        target.write_bytes(b"different")
    with pytest.raises(FileNotFoundError if missing else ValueError):
        review.export(conn, staged, io.StringIO())


@pytest.mark.parametrize("issue", ["wrong row count", "absent order", "absent reference"])
def test_no_partial_export_for_reviewed_row_drift(conn, staged, issue):
    if issue == "wrong row count":
        review.DATA["counts"]["2019"] = 2
    elif issue == "absent order":
        review.DATA["holds"]["9999"] = "Not in the workbook"
    else:
        review.DATA["comparisons"]["2352"][0] = "2017-01#9999"
    out = io.StringIO()
    with pytest.raises(ValueError):
        review.export(conn, staged, out)
    assert not out.getvalue()


def test_preserve_conflicting_payees_and_unresolved_suffixes():
    register = review.DATA
    assert "2640.R03" in register["conflicts"]
    assert review._comparison("2640.R03", {})["review"] == "Conflicting payees"
    assert review._comparison("2640.R01-R07", {})["review"] == "Grouped references"
    assert review._comparison("2642.R01", {})["review"] == "Unresolved suffix"
    assert len(register["comparisons"]) == 22
    assert len(register["workbooks"]) == 5
    assert sum(register["counts"].values()) == 190

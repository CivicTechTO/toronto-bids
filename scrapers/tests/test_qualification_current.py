"""Offline reconstruction of the December follow-up, with no provider or production store."""

import json
from pathlib import Path
import runpy
import sqlite3

import pytest

from toronto_bids.qualification import CURRENT_CORPORA, digest, load_cohort, qualification_report

script = Path(__file__).resolve().parents[2] / "docs/research/prepare-current-qualification.py"
replay = runpy.run_path(str(script))


def setup_sample():
    review = json.loads(replay["REVIEW"].read_text())
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE background_pdf(kind, url, sha256, text)")
    db.execute("CREATE TABLE extraction_cache(sha256, extractor_version, result_json)")
    for doc in review["documents"]:
        # Exercise the archive contract with synthetic text, independently of the public release.
        text = "\n".join([doc["id"]] + [quote for key in ("relations", "source_counts", "reference_aliases",
                                                        "supplier_aliases")
                                       for label in doc.get(key, []) for quote in label["evidence"]])
        doc["text_sha256"] = digest(text.encode())
        key = doc["text_sha256"] if doc["corpus"] == "tpsb" else doc["document_sha256"]
        db.execute("INSERT INTO background_pdf VALUES ('agency_board', ?, ?, ?)", (doc["source_url"], key, text))
    return review, db


def test_current_replay_distinguishes_cache_misses_from_negative_inputs(tmp_path):
    review, db = setup_sample()
    cohort = replay["stage_inputs"](tmp_path, db, review)
    docs = load_cohort(cohort)["documents"]
    assert len(docs) == len({d["text_sha256"] for d in docs}) == 23
    assert {d["corpus"] for d in docs} == CURRENT_CORPORA
    assert sum(len(d["relations"]) for d in docs) == 108
    assert [d["id"] for d in docs if not d.get("scope_complete", True)] == ["trca-D04"]
    assert sum(r["status"] == "disqualified" for d in docs for r in d["relations"]) == 2
    police = [d for d in docs if d["corpus"] == "tpsb"]
    assert len(police) == 2 and len({d["document_sha256"] for d in police}) == 1
    negative = next(d for d in docs if d["id"] == "ttc-pilot-update")
    for sha in (negative["document_sha256"], police[0]["document_sha256"]):
        db.execute("INSERT INTO extraction_cache VALUES (?, ?, ?)", (sha, replay["CACHE_VERSION"], '{"contracts":[]}'))
    path = replay["cache_diagnostics"](tmp_path, db, review["documents"])
    report = qualification_report(cohort, [path])
    assert report["corpora"]["tpsb"]["states"] == {"missing": 2}
    assert report["corpora"]["ttc_tmmis"]["states"] == {"success": 1, "missing": 1}
    assert report["usage"]["attempts_without_charge"] == 1
    assert not any(c["qualified"] for c in report["corpora"].values())
    with pytest.raises(FileExistsError):
        replay["cache_diagnostics"](tmp_path, db, review["documents"])


@pytest.mark.parametrize("change", ["text", "url", "kind", "sha256"])
def test_current_replay_rejects_changed_sources_before_scoring(tmp_path, change):
    review, db = setup_sample()
    db.execute(f"UPDATE background_pdf SET {change}='other'")
    with pytest.raises(ValueError, match="changed input"):
        replay["stage_inputs"](tmp_path, db, review)
    assert not (tmp_path / "cohort.json").exists()


def test_current_replay_does_not_borrow_an_approval_from_another_minute():
    verify = runpy.run_path(str(script.with_name("verify-qualification-sources.py")))
    pages = [("The Board approved",), ("Motion deferred",), ("The Board approved",)]
    assert verify["matches"]("The Board approved", pages, [2]) == []
    assert verify["matches"]("The Board approved", pages, [2, 3]) == [3]

"""Rebuild and score the December 22 qualification sample offline (#302)."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import runpy
import shutil
import sqlite3

from toronto_bids.qualification import CURRENT_CORPORA, digest, load_cohort, qualification_report
from toronto_bids.qualification_candidate import summarize_candidate_campaign

HERE = Path(__file__).resolve().parent
FOLLOWUPS = HERE.parent / "ground-truth/extraction-qualification/followups"
PREVIOUS = FOLLOWUPS / "2026-11-22"
REVIEW = FOLLOWUPS / "2026-12-22/review.json"
CACHE_VERSION = "v1-b63aa8c835ae"


def write(path, obj):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(obj, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    return path


def regression_inputs(review):
    prior = PREVIOUS / "cohort.json"
    if digest(prior.read_bytes()) != review["previous_sha256"]:
        raise ValueError("The November cohort changed")
    previous = load_cohort(prior)
    old = {d["id"]: d for d in previous["documents"]}
    documents = [old[name] for name in review["regression"]]
    seen = {d["text_sha256"] for d in old.values()}
    for doc in review["documents"]:
        if doc["text_sha256"] in seen:
            raise ValueError(f"Repeated input for {doc['id']}")
        seen.add(doc["text_sha256"])
    return documents, previous["thresholds"]["ep"]


def stage_inputs(root, db, review):
    """Only the source text comes from SQLite. Never follow a database file path."""
    documents, threshold = regression_inputs(review)
    (root / "sources").mkdir()
    for doc in documents:
        # Preserve scope_complete=False on the partial TRCA input.
        doc["evaluation_partition"] = "regression"
        shutil.copyfile(PREVIOUS / doc["text_path"], root / doc["text_path"])
        if doc.get("publication_path"):
            shutil.copyfile(PREVIOUS / doc["publication_path"], root / "awards.html")
            doc["publication_path"] = "awards.html"
    for doc in review["documents"]:
        # The Police collector indexes excerpts by text digest, not the minutes PDF.
        key = cache_key(doc)
        row = db.execute(
            "SELECT text FROM background_pdf WHERE kind='agency_board' AND url=? AND sha256=?",
            (doc["source_url"], key),
        ).fetchone()
        if not row or not row[0] or digest(row[0].encode()) != doc["text_sha256"]:
            raise ValueError(f"Missing or changed input for {doc['id']}")
        with (root / doc["text_path"]).open("xb") as stream:
            stream.write(row[0].encode())
        documents.append(doc)
    if {d["corpus"] for d in documents} != CURRENT_CORPORA:
        raise ValueError("Review does not cover every current corpus")
    thresholds = dict.fromkeys(sorted(CURRENT_CORPORA), threshold)
    return write(root / "cohort.json", dict(version=2, thresholds=thresholds, documents=documents))


def cache_key(doc):
    return doc["text_sha256"] if doc["corpus"] == "tpsb" else doc["document_sha256"]


def cache_diagnostics(root, db, documents):
    """A historical extraction has no proven model, response ID, execution mode or usage."""
    attempts = {}
    for doc in documents:
        row = db.execute("SELECT result_json FROM extraction_cache WHERE sha256=? AND extractor_version=?",
                         (cache_key(doc), CACHE_VERSION)).fetchone()
        if row and row[0]:
            attempts[doc["id"]] = dict(state="success", extraction=json.loads(row[0]),
                                       provenance={"prompt_version": CACHE_VERSION,
                                                   "cache_record_sha256": digest(row[0].encode())})
    return write(root / "cache.json", dict(id="cache-" + CACHE_VERSION,
                 selected_documents=[doc["id"] for doc in documents], attempts=attempts))


def historical_runs(root, selected):
    """Validate all original trials before selecting the unchanged inputs for this replay."""
    summarize_candidate_campaign(PREVIOUS)
    manifest = json.loads((PREVIOUS / "campaign.manifest").read_text())
    for name in manifest["run_paths"]:
        path = PREVIOUS / name
        run = json.loads(path.read_text())
        yield write(root / path.name, dict(id=run["id"], original_sha256=digest(path.read_bytes()),
                    selected_documents=selected, attempts={k: run["attempts"][k] for k in selected}))


def build(database, pdfs, root):
    review = json.loads(REVIEW.read_text())
    root.mkdir()
    uri = database.resolve().as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        cohort = stage_inputs(root, db, review)
        docs = load_cohort(cohort)["documents"]
        verify = runpy.run_path(str(HERE / "verify-qualification-sources.py"))["verify"]
        evidence = verify({str(cohort.resolve()): docs}, pdfs)
        write(root / "evidence.json", evidence)
        cache = cache_diagnostics(root, db, review["documents"])

    paths = list(historical_runs(root, review["regression"]))
    report = qualification_report(cohort, [*paths, cache])
    write(root / "report.json", report)
    return dict(cohort_sha256=report["cohort_sha256"], evidence=evidence["totals"], usage=report["usage"],
                qualified=report["qualified"], corpora={
                    name: {key: c[key] for key in ("selected", "selected_reviewed_relationships", "states",
                                                   "metrics", "unresolved_adjudications", "qualified")}
                    for name, c in report["corpora"].items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", nargs="?", type=Path, help="Standalone SQLite release, December 1 or 22")
    parser.add_argument("pdfs", nargs="?", type=Path, help="Original PDFs named <sha256>.pdf")
    parser.add_argument("output", nargs="?", type=Path, help="New directory for source texts and scores")
    args = parser.parse_args()
    if args.database is None:
        review = json.loads(REVIEW.read_text())
        prior, _ = regression_inputs(review)
        inventory = runpy.run_path(str(HERE / "verify-qualification-sources.py"))["inventory"]
        result = inventory({"current": prior + review["documents"]})
    elif args.output is None:
        parser.error("Supply all three paths, or omit all three to list the required PDFs.")
    else:
        result = build(args.database, args.pdfs, args.output)
    print(json.dumps(result, ensure_ascii=False, indent=2))

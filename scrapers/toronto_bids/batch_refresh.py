"""Apply collected batch extractions, rebuild suppliers, and stage export for publication."""

import json
import os
from pathlib import Path
import tempfile

from toronto_bids.batch_extraction import configured_batching
from toronto_bids.extract import EXTRACTOR_VERSION, validate_extraction
from toronto_bids.extraction import CORPORA, backfill_from_extraction
from toronto_bids.linking.supplier import build_supplier_dimension
from toronto_bids.store.db import get_extraction


def refresh(queue, archive, *, export, manifest_path, log=print):
    result = queue.collect(archive)
    if result["queue"]["jobs"].get("queued", 0) and configured_batching():
        try:
            result["submission"] = queue.submit()
            if result["submission"].get("budget_blocked"):
                result["errors"].append(result["submission"]["budget_blocked"])
        except Exception as exc:
            result["errors"].append(f"batch submission: {exc}")
        result["queue"] = queue.status()

    # A matching background PDF alone cannot establish a successful handoff.
    documents = []
    for doc in queue.ready_documents(archive=archive, errors=result['errors']):
        raw = get_extraction(archive, doc["sha256"], EXTRACTOR_VERSION)
        if raw is None:
            result["errors"].append(f"apply:{doc['id']}: no cached result in this archive")
            continue
        try:
            validate_extraction(json.loads(raw), from_cache=True)
        except (TypeError, ValueError) as exc:
            result["errors"].append(f"apply:{doc['id']}: invalid cached result: {exc}")
            continue
        documents.append(doc)
    result["ready_documents"] = []
    result["ignored_documents"] = []
    if not documents:
        return result

    pdf_shas = {d["sha256"] for d in documents if d["source"] == "pdf"}
    applied, failed, recognized, deferred = set(), set(), set(), set()
    for corpus, where in CORPORA.items():
        matches = pdf_shas & {
            r[0] for r in archive.execute(f"SELECT sha256 FROM background_pdf WHERE {where}")
        }
        if not matches:
            continue
        recognized.update(matches)
        try:
            replay = backfill_from_extraction(archive, corpus, log=log)
            # A related PDF can still be pending. Keep this document cached
            # for replay, even if another corpus shares the digest.
            deferred.update(replay["deferred_sha256"])
            applied.update(matches)
        except Exception as exc:
            failed.update(matches)
            result["errors"].append(f"apply:{corpus}: {exc}")

    waterfront = {d["sha256"] for d in documents if d["source"] == "waterfront"}
    if waterfront:
        try:
            from toronto_bids.sources.waterfront import replay_cached_awards

            replay = replay_cached_awards(archive, only_extractions=waterfront, log=log)
            applied.update(replay["processed"])
            recognized.update(replay["processed"])
            replay_failed = set(replay.get("failed", ()))
            failed.update(replay_failed)
            recognized.update(replay_failed)
            result["errors"].extend(f"{name}: {error}" for name, error in replay["failures"])
        except Exception as exc:
            failed.update(waterfront)
            result["errors"].append(f"apply:waterfront: {exc}")

    publishable = applied - failed - deferred
    ready = [d["id"] for d in documents if d["sha256"] in publishable]
    ignored = [d["id"] for d in documents if d["sha256"] not in recognized | failed]
    if ignored:
        queue.acknowledge(ignored, status="superseded")
        result["ignored_documents"] = ignored

    if ready:
        build_supplier_dimension(archive)
        archive.commit()
        export_rc = export()
        if export_rc not in (None, 0):
            raise ValueError("Batch refresh export failed")
        path = Path(manifest_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as f:
            temporary = Path(f.name)
            try:
                json.dump({"documents": ready}, f)
                f.close()
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
        result["ready_documents"] = ready
    return result

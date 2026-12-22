"""Issuer-hosted PDFs associated with reviewed, exact Bonfire listings."""

from importlib import resources
import json
from pathlib import Path

from toronto_bids.sources.bonfire import archive_document
from toronto_bids.sources.reviewed import verify_pdf

FILES = json.loads(resources.files("toronto_bids").joinpath("data/bonfire_publishers.json").read_text())


def import_files(conn, data_dir):
    root = Path(data_dir) / "agencies/bonfire/publisher"
    sources = []
    for entry in FILES:
        digest = entry["sha256"]
        path = root / digest / entry["source_url"].rsplit("/", 1)[1]
        verify_pdf(path, digest)
        listing = conn.execute(
            """SELECT b.slug, p.native_ref FROM portal_listing p JOIN buyer b ON b.id=p.buyer_id
               WHERE p.source='bonfire' AND p.portal_url=?""", (entry["opportunity"],)
        ).fetchone()
        if not listing or tuple(listing) != (entry["buyer"], entry["reference"]):
            raise ValueError(f"Missing or conflicting Bonfire listing for {entry['reference']}")
        sources.append((entry, path))
    before = conn.total_changes
    for entry, path in sources:
        receipt = archive_document(conn, data_dir, entry["opportunity"], entry["source_url"], entry["kind"], path)
        if receipt["sha256"] != entry["sha256"]:
            raise ValueError(f"Source changed during archive of {path.name}")
    return {"bonfire_document": conn.total_changes - before}

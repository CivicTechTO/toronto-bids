"""Verified City consulting workbooks shared by independently replayable buyers."""

import hashlib
from pathlib import Path

from toronto_bids.models import BackgroundPdf


def workbook(data_dir, digest):
    """Prefer the common archive, including when its bytes need fresh review."""
    root = Path(data_dir) / "agencies"
    path = root / "consulting" / f"{digest}.xlsx"
    legacy = root / "zoo" / path.name
    return legacy if not path.exists() and legacy.exists() else path


def receipt(conn, url, path, digest):
    """Verify the local workbook on every run. Leave an exact prior receipt intact."""
    if not url.endswith(".xlsx") or path.suffix != ".xlsx":
        raise ValueError(f"Expected a City consulting workbook at {url}")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError(f"City consulting register hash mismatch at {path}")
    held = conn.execute("""
        SELECT kind, sha256, http_status, reference, document_number, text
        FROM background_pdf WHERE url=?
    """, (url,)).fetchone()
    if not held:
        return BackgroundPdf(url, kind="city_consulting", sha256=digest, local_path=str(path))
    if held[0] not in ("city_consulting", "zoo_consulting") or tuple(held[1:]) != (digest, None, None, None, None):
        raise ValueError(f"Conflicting City consulting register at {url}")
    return None

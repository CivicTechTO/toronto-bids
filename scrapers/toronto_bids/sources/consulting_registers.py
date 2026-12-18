"""Locate verified City consulting workbooks in a local archive."""

from pathlib import Path


def workbook(data_dir, digest):
    """Prefer the common archive, including when its bytes need fresh review."""
    root = Path(data_dir) / "agencies"
    path = root / "consulting" / f"{digest}.xlsx"
    legacy = root / "zoo" / path.name
    return legacy if not path.exists() and legacy.exists() else path

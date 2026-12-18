"""The qualification source check must stay scoped to the right page and publication block."""
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / 'docs/research/verify-qualification-sources.py'
spec = importlib.util.spec_from_file_location('verify_qualification_sources', SCRIPT)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def test_inventory_counts_negative_inputs_once_and_preserves_full_supplement():
    sources = audit.inventory(audit.cohorts())
    assert len(sources) == 26
    assert all(len(key) == 64 and value.startswith('https://') for key, value in sources.items())
    assert 'd0dfeab3bbc5a064eeefd495235227cacd344ad4371132c6bec3009770700e01' in sources
    assert any('230165.pdf' in s for s in sources.values())
    assert any('230442.pdf' in s for s in sources.values())


def test_unchanged_name_is_not_enough_when_the_pdf_bytes_changed():
    with pytest.raises(ValueError, match='digest'):
        audit.pdf_text(SCRIPT, 'a' * 64)


def test_duplicate_page_matches_are_disclosed_and_text_cannot_span_pages():
    pages = [('A Company', 'A Ltd'), ('Company $88', 'Ltd $88')]
    assert audit.matches('Company', pages) == [1, 2]
    assert audit.matches('Ltd $88', pages) == [2]
    assert audit.matches('A Company $88', pages) == []


def test_waterfront_requires_same_month_and_block_and_exact_supplement_page():
    doc = {'publication_month': '2023-03', 'additional_evidence': [
        {'original_document_sha256': 'book', 'page': 2}
    ]}
    rows = [{'publication_month': '2023-03', 'source_key': audit.DEWATERING, 'raw_text': 'Dewatering $313,750'},
            {'publication_month': '2023-03', 'source_key': 'two', 'raw_text': 'Separate $10,000'}]
    books = {'book': [('Other firm WJ Groundwater',), ('WJ Groundwater',)]}
    assert audit.locate_publication(doc, audit.DEWATERING, '$313,750', rows, books) == {'block': audit.DEWATERING}
    assert audit.locate_publication(doc, audit.DEWATERING, 'WJ Groundwater', rows, books) == {
        'supplement': 'book', 'pages': [2],
    }
    for quote in ('Other firm WJ Groundwater', '$10,000'):
        with pytest.raises(ValueError):
            audit.locate_publication(doc, audit.DEWATERING, quote, rows, books)
    with pytest.raises(ValueError):
        audit.locate_publication(doc, 'two', 'WJ Groundwater', rows, books)
    for wrong in ([], rows * 2, [dict(rows[0], publication_month='2023-02')]):
        with pytest.raises(ValueError):
            audit.locate_publication(doc, audit.DEWATERING, '$313,750', wrong, books)

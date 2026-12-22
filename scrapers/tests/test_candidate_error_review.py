"""Recheck the November 22 campaign's strict misses in the December review."""
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / 'docs/research/review-candidate-errors.py'
spec = importlib.util.spec_from_file_location('review_candidate_errors', SCRIPT)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def test_every_strict_miss_has_a_source_and_a_unique_occurrence():
    report = audit.review()
    assert report['reasons'] == {
        'reference': 25, 'punctuation': 4, 'currency': 8, 'tax_suffix': 1,
        'threshold': 8, 'specifications': 14, 'tax_basis': 9, 'contingency': 2, 'quote': 1,
    }
    rows = report['occurrences']
    assert len(rows) == 72
    assert sum(r['category'] == 'false_joins' for r in rows) == 29
    assert len({(r['run'], r['document'], r['position']) for r in rows}) == 72
    assert all(r['evidence'] and r['response_sha256'] for r in rows)
    assert len({r['response_id'] for r in rows}) == 26
    # Two identical electrical/mechanical bids. No way to assign a lot to either observation.
    black_creek = [r for r in rows if r['observed']['supplier'] == 'black creek mechanical ltd.'
                   and r['observed']['role'] == 'bid']
    assert len(black_creek) == 2
    assert len(black_creek[0]['possible_labels']) == 2
    assert black_creek[0]['possible_labels'] == black_creek[1]['possible_labels']
    ainsworth = [r for r in rows if r['observed']['supplier'] == 'ainsworth inc.'
                 and r['observed']['role'] == 'bid']
    assert {r['expected']['status'] for r in ainsworth} == {'disqualified', 'compliant'}
    assert all(r['observed']['status'] == r['expected']['status'] for r in ainsworth)
    quote, = [r for r in rows if r['reason'] == 'quote']
    assert quote['raw']['amount_raw'] == quote['expected']['amount'] == '$8,190,439.34'
    assert quote['observed']['amount'] is None
    assert 'Kemira' not in quote['raw']['amount_evidence']


def test_a_new_reason_or_reference_needs_a_new_review():
    before = ('ainsworth inc.', 'No. 10032967', 'single_stage', 'bid', None, None, 'compliant')
    expected = (before[0], '10032967', *before[2:])
    assert audit.reason('trca-D04', before, expected) == 'reference'
    assert audit.reason('trca-D04', before, (*expected[:-1], 'disqualified')) is None
    assert audit.reason('trca-D04', before, (before[0], '10032968', *before[2:])) is None
    assert audit.reason('other-document', before, expected) is None
    with pytest.raises(ValueError, match='not reviewed'):
        audit.pair('trca-D04', before, {(*expected[:-1], 'disqualified'): 1})

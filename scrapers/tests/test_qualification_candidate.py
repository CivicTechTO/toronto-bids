"""Offline tests for the separately versioned candidate and evidence-backed validation (#302)."""

import copy
import importlib.util
import json
from pathlib import Path

import pytest

from toronto_bids.claude import EXTRACTION_SCHEMA
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.qualification import digest, identity, load_cohort
from toronto_bids.qualification_candidate import (
    CANDIDATE_SCHEMA,
    candidate_request,
    prepare_candidate_campaign,
    summarize_candidate_campaign,
    validate_candidate_extraction,
)


REPO = Path(__file__).resolve().parents[2]
QUAL_ROOT = REPO / 'docs/ground-truth/extraction-qualification'
CAMPAIGN_22 = QUAL_ROOT / 'followups/2026-11-22'


def _load_summarize_22():
    spec = importlib.util.spec_from_file_location('summarize_2026_11_22', CAMPAIGN_22 / 'summarize.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_candidate_schema_and_request_isolated_from_production():
    assert CANDIDATE_SCHEMA != EXTRACTION_SCHEMA
    bid_props = CANDIDATE_SCHEMA['properties']['contracts']['items']['properties']['bids']['items']['properties']
    assert 'amount_evidence' in bid_props
    prod_bid_props = EXTRACTION_SCHEMA['properties']['contracts']['items']['properties']['bids']['items']['properties']
    assert 'amount_evidence' not in prod_bid_props

    req = candidate_request('Sample text')
    assert req['output_config']['format']['schema'] == CANDIDATE_SCHEMA
    assert req['model'] == 'claude-sonnet-5-5'
    assert req['output_config']['effort'] == 'high'
    prefix = req['messages'][0]['content'][0]['text']
    assert 'amount_evidence' in prefix
    assert 'strictly local' in prefix
    assert EXTRACTOR_VERSION.startswith('v1-')


def test_validate_submitted_price_evidence_rules():
    source = (
        '1. Acme Corp. $125,000.00 (plus HST)\n'
        'Authorize agreement with Imperial Fence, Inc. for up to $1,639,615.00 (excluding HST), '
        'the lowest bid among all four received.'
    )
    raw = {
        'contracts': [{
            'reference': 'RFT-1',
            'stage': 'single_stage',
            'prequalified': [],
            'invited_to_tender': [],
            'bids': [
                # Grounded bid price -> kept
                {
                    'supplier_name': 'Acme Corp.',
                    'amount_raw': '$125,000.00',
                    'amount_basis': 'plus_HST',
                    'status': 'compliant',
                    'rank': 1,
                    'amount_evidence': '1. Acme Corp. $125,000.00 (plus HST)',
                },
                # Missing evidence -> nulled
                {
                    'supplier_name': 'Missing Evidence Co.',
                    'amount_raw': '$125,000.00',
                    'amount_basis': 'plus_HST',
                    'status': 'not_stated',
                    'rank': None,
                    'amount_evidence': None,
                },
                # Non-verbatim evidence -> nulled
                {
                    'supplier_name': 'Fabricated Quote Co.',
                    'amount_raw': '$999,999.00',
                    'amount_basis': 'plus_HST',
                    'status': 'not_stated',
                    'rank': None,
                    'amount_evidence': 'Fabricated Quote Co. bid $999,999.00',
                },
                # Real Zoo fence failure pattern: award ceiling copied into bid price -> nulled
                {
                    'supplier_name': 'Imperial Fence, Inc.',
                    'amount_raw': '$1,639,615.00',
                    'amount_basis': 'plus_HST',
                    'status': 'compliant',
                    'rank': 1,
                    'amount_evidence': 'for up to $1,639,615.00 (excluding HST), the lowest bid among all four received.',
                },
            ],
            'awards': [{
                'supplier_name': 'Imperial Fence, Inc.',
                'amount_raw': '$1,639,615.00',
                'amount_basis': 'plus_HST',
                'contingency_raw': None,
                'value_confidential': False,
            }],
        }]
    }
    raw_copy = copy.deepcopy(raw)
    validated, interventions = validate_candidate_extraction(raw, source)
    assert raw == raw_copy  # never mutates input

    bids = {b['supplier_name']: b for b in validated['contracts'][0]['bids']}
    assert bids['Acme Corp.']['amount_raw'] == '$125,000.00'
    assert bids['Acme Corp.']['amount_basis'] == 'plus_HST'
    for nulled in ('Missing Evidence Co.', 'Fabricated Quote Co.', 'Imperial Fence, Inc.'):
        assert bids[nulled]['amount_raw'] is None
        assert bids[nulled]['amount_basis'] is None
        assert bids[nulled]['amount_evidence'] == ''
    assert len(interventions) == 3
    assert all(i['rule'] == 'submitted_price_evidence' for i in interventions)


def test_validate_prequalified_only_membership_and_empty_stub():
    # Reproduces both TRCA D01 batch-repeat-2 overlap and Gardiner empty unnumbered stub.
    raw = {
        'contracts': [
            {
                'reference': 'RFT No. 10040951',
                'stage': 'prequalification_then_tender',
                'prequalified': [
                    'Buildscapes Construction Ltd.',
                    '560789 Ontario Limited o/a R&M Construction',
                    '2220742 Ontario Ltd o/a Bronte Construction',
                ],
                'invited_to_tender': [
                    '2220742 Ontario Ltd o/a Bronte Construction',
                    '560789 Ontario Limited o/a R&M Construction',
                    'Dynex Construction Inc.',
                ],
                'bids': [
                    {
                        'supplier_name': 'Dynex Construction Inc.',
                        'amount_raw': None,
                        'amount_basis': None,
                        'status': 'compliant',
                        'rank': 1,
                        'amount_evidence': None,
                    }
                ],
                'awards': [],
            },
            {
                'reference': None,
                'title': 'Gardiner Expressway Design-Build (ongoing)',
                'stage': 'single_stage',
                'declared_submissions': None,
                'prequalified': [],
                'invited_to_tender': [],
                'bids': [],
                'awards': [],
            },
        ]
    }
    validated, interventions = validate_candidate_extraction(raw, 'source text')
    assert len(validated['contracts']) == 1
    assert validated['contracts'][0]['prequalified'] == ['Buildscapes Construction Ltd.']
    rules = [i['rule'] for i in interventions]
    assert rules.count('prequalified_only_membership') == 2
    assert rules.count('ongoing_procurement_empty_stub') == 1


def test_summarize_compares_prompt_only_vs_evidence_validated(tmp_path):
    # Copy minimal two-document cohort (1 held_out_new_corpora + 1 regression) into tmp_path
    src_dir = tmp_path / 'sources'
    src_dir.mkdir()
    zoo_text = (CAMPAIGN_22 / 'sources/zoo-fence.txt').read_text()
    gardiner_text = (CAMPAIGN_22 / 'sources/held-ep-status.txt').read_text()
    (src_dir / 'zoo-fence.txt').write_text(zoo_text)
    (src_dir / 'held-ep-status.txt').write_text(gardiner_text)

    base_cohort = json.loads((CAMPAIGN_22 / 'cohort.json').read_text())
    by_id = {d['id']: d for d in base_cohort['documents']}
    zoo_doc = copy.deepcopy(by_id['zoo-fence'])
    zoo_doc['evaluation_partition'] = 'held_out_new_corpora'
    zoo_doc['supplier_aliases'] = [{
        'alias': 'Imperial Fence, Inc.',
        'canonical': 'Imperial Fence Inc.',
        'evidence': ['Imperial Fence, Inc. (of Scotland, Ontario)', 'Imperial Fence Inc.'],
    }]
    gardiner_doc = copy.deepcopy(by_id['held-ep-status'])
    gardiner_doc['evaluation_partition'] = 'regression'

    cohort_path = tmp_path / 'cohort.json'
    cohort_path.write_text(json.dumps({
        'version': 1,
        'thresholds': base_cohort['thresholds'],
        'documents': [zoo_doc, gardiner_doc],
    }, indent=2))

    manifest = prepare_candidate_campaign(cohort_path, tmp_path, campaign_id='test-cand')
    # Populate sync-1 with raw responses exhibiting both Zoo fence price copy and Gardiner stub
    sync1_path = tmp_path / manifest['run_paths'][0]
    trial = json.loads(sync1_path.read_text())

    zoo_ext = {
        'contracts': [{
            'reference': 'RFT-42',
            'solicitation_type': 'RFT',
            'title': 'Perimeter Fence',
            'buyer': 'Toronto Zoo',
            'posted_date': None,
            'closed_date': None,
            'documents_taken': None,
            'declared_submissions': 4,
            'declared_compliant': None,
            'stage': 'single_stage',
            'prequalified': [],
            'invited_to_tender': [],
            'bids': [{
                'supplier_name': 'Imperial Fence Inc.',
                'amount_raw': '$1,639,615.00',
                'amount_basis': 'plus_HST',
                'status': 'compliant',
                'rank': 1,
                'amount_evidence': 'for up to $1,639,615.00 (excluding HST), the lowest bid among all four received',
            }],
            'awards': [{
                'supplier_name': 'Imperial Fence, Inc.',
                'amount_raw': '$1,639,615.00',
                'amount_basis': 'plus_HST',
                'contingency_raw': None,
                'value_confidential': False,
            }],
            'funding_source': None,
            'decision_date': None,
            'decision_body': 'Board of Management of the Toronto Zoo',
        }]
    }
    gardiner_ext = {
        'contracts': [{
            'reference': None,
            'solicitation_type': 'unknown',
            'title': 'Gardiner Design-Build',
            'buyer': 'City of Toronto',
            'posted_date': None,
            'closed_date': None,
            'documents_taken': None,
            'declared_submissions': None,
            'declared_compliant': None,
            'stage': 'single_stage',
            'prequalified': [],
            'invited_to_tender': [],
            'bids': [],
            'awards': [],
            'funding_source': None,
            'decision_date': None,
            'decision_body': None,
        }]
    }

    for doc_id, ext, resp_id in [('zoo-fence', zoo_ext, 'msg_1'), ('held-ep-status', gardiner_ext, 'msg_2')]:
        attempt = trial['attempts'][doc_id]
        raw_resp = {
            'id': resp_id,
            'model': 'claude-sonnet-5-5',
            'stop_reason': 'end_turn',
            'usage': {'input_tokens': 100, 'output_tokens': 50},
            'content': [{'type': 'text', 'text': json.dumps(ext)}],
        }
        attempt.update(
            state='success', dispatch='received', reason=None,
            extraction=ext, raw_response=raw_resp,
            usage=raw_resp['usage'], charged_microdollars=700,
        )
        attempt['provenance'].update(response_id=resp_id, response_sha256=identity(ext))

    sync1_path.write_text(json.dumps(trial, indent=2))
    summary = summarize_candidate_campaign(tmp_path)

    # Prompt-only fails both Zoo fence (1/2) and Gardiner (0/1 exact_documents);
    # evidence-backed validation fixes both to 2/2 exact_relations and 2/2 exact_documents.
    assert summary['prompt_only']['total']['exact_relations']['correct'] == 1
    assert summary['prompt_only']['total']['exact_documents'] == 0
    assert summary['evidence_validated']['total']['exact_relations']['correct'] == 2
    assert summary['evidence_validated']['total']['exact_documents'] == 2
    assert len(summary['validation_interventions']) == 2
    assert summary['production_qualified'] is False

    # Changing the extraction without a matching raw response must not be
    # mistaken for a validator improvement.
    tampered = copy.deepcopy(trial)
    tampered['attempts']['zoo-fence']['extraction']['contracts'][0]['bids'][0]['amount_raw'] = None
    sync1_path.write_text(json.dumps(tampered))
    with pytest.raises(ValueError, match='provenance'):
        summarize_candidate_campaign(tmp_path)

    # A response replayed under a second identity cannot count as
    # independent evidence. Mode totals also come from verified records.
    duplicate = copy.deepcopy(trial)
    second = duplicate['attempts']['held-ep-status']
    second['provenance']['response_id'] = second['raw_response']['id'] = 'msg_1'
    sync1_path.write_text(json.dumps(duplicate))
    with pytest.raises(ValueError, match='response ID'):
        summarize_candidate_campaign(tmp_path)
    for field, wrong in [('mode', 'batch'), ('repeat', 2), ('campaign', 'different')]:
        sync1_path.write_text(json.dumps({**trial, field: wrong}))
        with pytest.raises(ValueError, match='candidate plan'):
            summarize_candidate_campaign(tmp_path)
    changed = copy.deepcopy(trial)
    profile = changed['attempts']['zoo-fence']['provenance']
    profile['request']['max_tokens'] += 1
    profile['request_sha256'] = identity(profile['request'])
    sync1_path.write_text(json.dumps(changed))
    with pytest.raises(ValueError, match='request identity'):
        summarize_candidate_campaign(tmp_path)
    sync1_path.write_text(json.dumps(trial))
    frozen = tmp_path / 'campaign.manifest'
    switched = copy.deepcopy(manifest)
    switched['partitions'] = dict(zip(manifest['partitions'], reversed(list(manifest['partitions'].values()))))
    frozen.write_text(json.dumps(switched))
    with pytest.raises(ValueError, match='partition'):
        summarize_candidate_campaign(tmp_path)
    frozen.write_text(json.dumps(manifest))

    # Preserve selected documents in coverage when their response or source
    # text disappears. Pending attempts remain distinct from missing ones.
    del trial['attempts']['held-ep-status']
    sync1_path.write_text(json.dumps(trial))
    (src_dir / 'zoo-fence.txt').unlink()
    summary = summarize_candidate_campaign(tmp_path)
    for view in ('prompt_only', 'evidence_validated'):
        total = summary[view]['total']
        assert total['requests'] == manifest['planned_requests']
        assert total['states']['missing'] == 5
        assert total['states']['pending'] == 3
        assert total['exact_relations']['planned_expected'] == 8


def test_2026_11_22_campaign_reproducible_and_disjoint():
    cohort = load_cohort(CAMPAIGN_22 / 'cohort.json')
    held_out = [d for d in cohort['documents'] if d['evaluation_partition'] == 'held_out_new_corpora']
    assert {d['corpus'] for d in held_out} == {
        'award_summary', 'ba_report', 'bd_report', 'committee', 'composite', 'ttc', 'waterfront'
    }
    assert len(cohort['documents']) == 18

    prior_hashes = set()
    for p in (
        QUAL_ROOT / 'cohort.json',
        QUAL_ROOT / 'cohort-comparison-2026-11-13.json',
        QUAL_ROOT / 'followups/2026-11-15/cohort.json',
    ):
        prior_hashes.update(d['text_sha256'] for d in load_cohort(p)['documents'])
    assert not ({d['text_sha256'] for d in held_out} & prior_hashes)

    mod = _load_summarize_22()
    reproduced = mod.summarize()
    committed = json.loads((CAMPAIGN_22 / 'summary.json').read_text())
    assert reproduced == committed
    assert committed['prompt_only']['total']['requests'] == 72
    assert committed['prompt_only']['total']['states'] == {'success': 72}
    assert committed['unique_response_ids'] == 72
    assert committed['prompt_only']['total']['charged_microdollars'] == 985214
    assert committed['prompt_only']['total']['exact_relations']['correct'] == 377
    assert committed['evidence_validated']['total']['exact_relations']['correct'] == 354
    assert committed['production_qualified'] is False


def test_bid_row_can_follow_a_nonadjacent_table_header():
    source = (
        'Bids received\nTenderer                 Bid Price   Recommended Contract\n'
        'Acme Ltd.                $125,000.00 $100,000.00\n'
        'Second Firm Ltd.         $135,000.00*\n'
    )
    bids = [
        {'supplier_name': 'Acme Ltd.', 'amount_raw': '$125,000.00',
         'amount_evidence': 'Bids received Acme Ltd. $125,000.00 $100,000.00'},
        {'supplier_name': 'Second Firm Ltd.', 'amount_raw': '$135,000.00',
         'amount_evidence': 'Bids received Second Firm Ltd. $135,000.00*'},
    ]
    raw = {'contracts': [{'bids': bids}]}
    projected, interventions = validate_candidate_extraction(raw, source)
    assert projected == raw
    assert interventions == []


def test_explicit_submission_sentence_supports_a_price_without_a_table():
    sentence = 'Acme Ltd. submitted a bid of $123,456.00 excluding HST.'
    bid = {'supplier_name': 'Acme Ltd.', 'amount_raw': '$123,456.00', 'amount_evidence': sentence}
    raw = {'contracts': [{'bids': [bid]}]}
    assert validate_candidate_extraction(raw, sentence) == (raw, [])


def test_pdf_columns_can_split_the_supplier_or_currency_around_a_price():
    source = (
        'Proponent         Fee (Plus HST)\n'
        '12345 Ontario Ltd. o/a\n'
        '                  $1,250.00\n'
        'Acme Construction\n'
        '*Another Tool and $2,000.00\nMachine\n'
        '3. Example Ltd.   $             2,200.00\n'
    )
    bids = [
        {'supplier_name': '12345 Ontario Ltd. o/a Acme Construction', 'amount_raw': '$1,250.00',
         'amount_evidence': '12345 Ontario Ltd. o/a\n $1,250.00'},
        {'supplier_name': 'Another Tool and Machine', 'amount_raw': '$2,000.00',
         'amount_evidence': '*Another Tool and $2,000.00'},
        {'supplier_name': 'Example Ltd.', 'amount_raw': '2,200.00',
         'amount_evidence': '3. Example Ltd. $ 2,200.00'},
    ]
    raw = {'contracts': [{'bids': bids}]}
    assert validate_candidate_extraction(raw, source) == (raw, [])


@pytest.mark.parametrize('source, amount, quote', [
    ('Bid Price\nAcme Ltd. $120.00', '$120.00', 'Bid Price'),
    ('Bid Price\nAcme Ltd. $120.00', '$120.00', 'Other Ltd. $120.00'),
    ('Bid Price\nAcme Ltd. $120.00', '$120.00', 'Other Acme Ltd. $120.00'),
    ('Bid Price\nAcme Ltd. $120.00', '$120.00', '9. Acme Ltd. $120.00'),
    ('Bid Price\nAcme Ltd. $120.00', '$120.00', 'Acme Ltd. $120.00 including HST'),
    ('Bid Price\nAcme Ltd. $120.00*', '$120.00', 'Acme Ltd. $120.00* (*Invented)'),
    ('Bid Price\nAcme Ltd. $120 million', '$120', 'Acme Ltd. $120'),
    ('Bid Price\nAcme Ltd. $120 000.00', '$120', 'Acme Ltd. $120'),
    ('Bid Price\nAcme Ltd. $120 USD', '$120', 'Acme Ltd. $120 USD'),
    ('Bid Price\nAcme Ltd. $120 per tonne', '$120', 'Acme Ltd. $120'),
    ('Bid Price\nAcme Ltd. $120 / MT', '$120', 'Acme Ltd. $120 / MT'),
    ('Bid Price\nAcme Ltd. $1200,000', '$1200,000', 'Acme Ltd. $1200,000'),
    ('Acme Ltd. submitted a tender for $120 million.', '$120', 'Acme Ltd. submitted a tender for $120'),
    ('Bid Price\nAcme Ltd. 120.00', '$120.00', 'Acme Ltd. $120.00'),
    ('Bid Price\nOther Ltd. $120.00', '$120.00', 'Acme Ltd. $120.00'),
    ('Bid Price\nAcme Ltd. $120.00', '$120', 'Acme Ltd. $120'),
    ('Bid Price\nAcme Ltd. $120.00', '$12', 'Acme Ltd. $12'),
    ('Bid Price\nAcme Ltd. $120.00\nOther Ltd. $100.00', '$100.00', 'Acme Ltd. $100.00'),
    ('Bid Price   Award Value\nAcme Ltd. $120.00 $100.00', '$100.00', 'Acme Ltd. $120.00 $100.00'),
    ('Award Value   Bid Price\nAcme Ltd. $120.00 $100.00', '$120.00', 'Acme Ltd. $120.00 $100.00'),
    ('Recommended Supplier     Award Value\nAcme Ltd. $120.00', '$120.00', 'Acme Ltd. $120.00'),
    ('Awarded Value\n1. Acme Ltd. $120.00', '$120.00', '1. Acme Ltd. $120.00'),
    ('Recommended Amount\n1. Acme Ltd. $120.00', '$120.00', '1. Acme Ltd. $120.00'),
    ('Bid Price\nContractor Awards\n1. Acme Ltd. $120.00', '$120.00', '1. Acme Ltd. $120.00'),
    ('Selected Supplier\n1. Acme Ltd. $120.00', '$120.00', '1. Acme Ltd. $120.00'),
    ('Acme Ltd. submitted a bid of $120.00 and was awarded $900.00', '$900.00',
     'Acme Ltd. submitted a bid of $120.00 and was awarded $900.00'),
    ('Bid Price\nAcme Ltd.\n\n$120.00', '$120.00', 'Acme Ltd. $120.00'),
    ('Bid Price\nAcme Ltd. $120.00', '', 'Acme Ltd. $120.00'),
])
def test_price_requires_matching_bidder_price_column_and_quote(source, amount, quote):
    raw = {'contracts': [{'bids': [{'supplier_name': 'Acme Ltd.', 'amount_raw': amount,
                                    'amount_evidence': quote, 'amount_basis': 'plus_HST'}]}]}
    projected, interventions = validate_candidate_extraction(raw, source)
    assert len(interventions) == 1
    assert interventions[0]['rule'] == 'submitted_price_evidence'
    assert interventions[0]['original_amount'] == amount
    assert projected['contracts'][0]['bids'][0] == {
        'supplier_name': 'Acme Ltd.', 'amount_raw': None, 'amount_evidence': '', 'amount_basis': None,
    }


def test_supplier_repeated_across_contracts_cannot_borrow_the_other_bid():
    source = ('Contract #10001001\nProponent Fee (Plus HST)\nAcme Ltd. $200.00\n'
              'Contract #10001002\nProponent Fee (Plus HST)\nAcme Ltd. $300.00\n')
    bid = {'supplier_name': 'Acme Ltd.', 'amount_raw': '$300.00', 'amount_evidence': 'Acme Ltd. $300.00'}
    raw = {'contracts': [{'reference': ref, 'bids': [dict(bid)]}
                         for ref in ('RFQ No. 10001001', 'RFQ No. 10001002')]}
    projected, interventions = validate_candidate_extraction(raw, source)
    assert [i['contract'] for i in interventions] == ['RFQ No. 10001001']
    assert projected['contracts'][1] == raw['contracts'][1]


@pytest.mark.parametrize('ref, first, second', [
    ('RFQ 123', 'RFQ 123', 'RFQ 456'),
    ('RFQ No. 123', 'RFQ No. 123', 'RFQ 456'),
    ('RFQ 123', 'Contract #123', 'RFQ 456'),
    ('123', 'RFQ 123', '2. RFQ 456'),
    ('RFP A123-PP', 'RFP A123-PP', 'RFP A123'),
    ('RFT 123', 'RFT 123', 'RFT 456'),
    ('Tender 123', 'Tender 123', 'Tender 456'),
    ('Contract 123', 'Contract 123', 'Contract 456'),
    ('RFQ 123', 'RFQ 123', 'RFP 123'),
    ('RFQ 123', 'RFQ 123', 'RFQ 123 and RFQ 456'),
    ('RFQ 123', 'RFQ 123', 'Bid Price for RFQ 456'),
])
def test_bare_headings_prevent_price_transfer_from_an_omitted_call(ref, first, second):
    source = (f'{first}\nBid Price\nAcme Ltd. $100\n'
              f'{second}\nSee appendix 123 for drawings.\nBid Price\nAcme Ltd. $250')
    bids = [{'supplier_name': 'Acme Ltd.', 'amount_raw': price, 'amount_evidence': 'Acme Ltd. ' + price}
            for price in ('$100', '$250')]
    raw = {'contracts': [{'reference': ref, 'bids': bids}]}
    projected, interventions = validate_candidate_extraction(raw, source)
    assert [b['amount_raw'] for b in projected['contracts'][0]['bids']] == ['$100', None]
    assert [i['original_amount'] for i in interventions] == ['$250']


@pytest.mark.parametrize('reference', ['123', 'Contract #123'])
def test_number_alone_cannot_choose_between_two_call_types(reference):
    source = 'RFQ 123\nBid Price\nAcme Ltd. $100\nRFP 123\nContract #123\nBid Price\nAcme Ltd. $250'
    bid = {'supplier_name': 'Acme Ltd.', 'amount_raw': '$250', 'amount_evidence': 'Acme Ltd. $250'}
    raw = {'contracts': [{'reference': reference, 'bids': [bid]}]}
    projected, _ = validate_candidate_extraction(raw, source)
    assert projected['contracts'][0]['bids'][0]['amount_raw'] is None


def test_numbers_in_prose_and_bid_prices_do_not_start_new_contracts():
    source = ('We extended the contract 3 times.\nBid Price\n'
              'Other Ltd. $123\nAcme Ltd. $250')
    bid = {'supplier_name': 'Acme Ltd.', 'amount_raw': '$250', 'amount_evidence': 'Acme Ltd. $250'}
    raw = {'contracts': [{'reference': '123', 'bids': [bid]}]}
    assert validate_candidate_extraction(raw, source) == (raw, [])
    assert validate_candidate_extraction(raw, 'RFQ 123\n' + source) == (raw, [])


def test_omitted_contract_cannot_lend_its_price_table_to_another_contract():
    # Both calls name all four suppliers. Simulate an omitted contract without
    # modifying any of the frozen source, label or response files.
    source = (CAMPAIGN_22 / 'sources/trca-D02.txt').read_text()
    run = json.loads(next((CAMPAIGN_22 / 'runs').glob('*.json')).read_text())
    first, second = run['attempts']['trca-D02']['extraction']['contracts']
    for kept, omitted in ((first, second), (second, first)):
        raw = {'contracts': [dict(kept, bids=kept['bids'] + omitted['bids'])]}
        projected, rejected = validate_candidate_extraction(raw, source)
        kept_bids = projected['contracts'][0]['bids']
        assert kept_bids[:4] == kept['bids']
        assert [b['amount_raw'] for b in kept_bids[4:]] == [None] * 4
        assert len(rejected) == 4


def test_plain_string_schema_and_new_prompt_leave_frozen_prompt_identity_intact():
    manifest = json.loads((CAMPAIGN_22 / 'campaign.manifest').read_text())
    request = candidate_request('test')
    prefix = request['messages'][0]['content'][0]['text']
    assert manifest['prompt_version'] != 'eval-' + digest(prefix.encode())[:12]
    assert manifest['schema_sha256'] == identity(CANDIDATE_SCHEMA)
    assert manifest['base_prompt_version'] == EXTRACTOR_VERSION
    bid = CANDIDATE_SCHEMA['properties']['contracts']['items']['properties']['bids']['items']
    assert bid['properties']['amount_evidence'] == {'type': 'string'}
    assert 'lowest bidder meeting specifications' in prefix
    assert 'technical threshold' in prefix
    assert 'contingency_raw' in prefix


def test_revalidate_frozen_responses_without_rewriting_the_experiment():
    from toronto_bids.qualification_candidate import BID_ROW

    old = json.loads((CAMPAIGN_22 / 'summary.json').read_text())
    replay = summarize_candidate_campaign(CAMPAIGN_22, price_rule=BID_ROW)
    assert replay['price_rule'] == BID_ROW
    assert replay['prompt_only']['total'] == old['prompt_only']['total']
    assert replay['prompt_version'] == old['prompt_version']
    assert replay['unique_response_ids'] == 72
    assert replay['submitted_prices'] == 124
    assert replay['evidence_validated']['total']['exact_relations']['correct'] == 376
    assert replay['evidence_validated']['by_corpus']['ep']['exact_relations']['correct'] == 24
    assert replay['evidence_validated']['by_corpus']['award_summary']['exact_relations']['correct'] == 11
    assert replay['production_qualified'] is False
    assert sum(len(row['count_discrepancies']) for row in replay['count_reviews']) == 20
    assert [row['document'] for row in replay['count_reviews'] if row['count_declaration_errors']] == ['trca-D01']
    assert set(replay['unresolved_adjudications']) == {'committee', 'trca', 'zoo'}
    gap, = replay['validation_interventions']
    assert (gap['document'], gap['mode'], gap['repeat']) == ('award-summary', 'batch', 1)
    issue, = gap['interventions']
    assert issue['original_evidence'].strip().endswith('Bid Price (Excl. HST)')


def _candidate_count_decisions():
    from toronto_bids.qualification import load_count_reviews

    return load_count_reviews([REPO / 'docs/research/candidate-count-reviews-2026-12-18.json'])


def test_post_trial_count_evidence_does_not_change_frozen_scores():
    from toronto_bids.qualification_candidate import BID_ROW

    original = summarize_candidate_campaign(CAMPAIGN_22, price_rule=BID_ROW)
    decisions = _candidate_count_decisions()
    reviewed = summarize_candidate_campaign(CAMPAIGN_22, price_rule=BID_ROW, count_reviews=decisions)
    for field in ('prompt_only', 'evidence_validated', 'unresolved_adjudications',
                  'validation_interventions', 'cohort_sha256', 'production_qualified'):
        assert reviewed[field] == original[field]
    assert reviewed['production_qualified'] is False
    assert reviewed['count_review_summary'] == {
        'warnings': 20, 'distinct_keys': 19, 'resolved': 20, 'unresolved': 0,
        'declaration_errors': 1, 'unused_review_keys': [],
    }
    # Two distinct trials returned identical content for the same 2009 report.
    shared = [f for row in reviewed['count_reviews'] if row['document'] == 'held-composite'
              for f in row['count_discrepancies']]
    assert len(shared) == 4 and len({f['review_key'] for f in shared}) == 3
    assert all(f['resolved'] and f['review']['named_bidder'] == 'Sanscon Construction Ltd.' for f in shared)
    assert [row['document'] for row in reviewed['count_reviews'] if row['count_declaration_errors']] == ['trca-D01']
    assert all(not f['resolved'] for row in original['count_reviews'] for f in row['count_discrepancies'])
    assert _candidate_count_decisions() == decisions


def test_partial_and_changed_count_decisions_remain_reviewable():
    decisions = _candidate_count_decisions()
    keys = [k for k, d in decisions.items() if d['document'] == 'composite']
    for key, (field, changed) in zip(keys, [
        ('response_sha256', 'a' * 64), ('prompt_version', 'different'), ('text_sha256', 'b' * 64),
        ('document_sha256', 'c' * 64), ('contract_index', 9), ('flag', {}), ('named_bidder', 'Other'),
        ('evidence_pages', [1]), ('evidence', ['unpublished phrase']),
    ]):
        decisions[key][field] = changed
    del decisions[keys[9]]
    decisions['d' * 64] = decisions[keys[0]]
    replay = summarize_candidate_campaign(CAMPAIGN_22, count_reviews=decisions)
    totals = replay['count_review_summary']
    assert totals['resolved'] == 10
    assert totals['unresolved'] == 10
    assert totals['unused_review_keys'] == ['d' * 64]
    assert replay['production_qualified'] is False


@pytest.mark.parametrize('change', ['document', 'url', 'evidence_pages', 'response_sha256'])
def test_post_trial_decisions_require_an_identified_report_and_full_binding(change):
    decisions = _candidate_count_decisions()
    decision = next(iter(decisions.values()))
    if change in ('document', 'url'):
        decision[change] = 'another-report'
    else:
        decision.pop(change)
    with pytest.raises(ValueError, match='candidate count review'):
        summarize_candidate_campaign(CAMPAIGN_22, count_reviews=decisions)

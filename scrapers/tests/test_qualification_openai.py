"""Offline checks of the public trial and reporting interfaces for OpenAI."""

import json
import sqlite3

import httpx
import pytest

from toronto_bids.llm_budget import UsageBudget
from toronto_bids.qualification import digest, identity, qualification_report
from toronto_bids.qualification_candidate import (
    CANDIDATE_SCHEMA, prepare_candidate_campaign, summarize_candidate_campaign,
)
from toronto_bids.qualification_trials import collect_batch, run_sync, submit_batch


@pytest.fixture
def campaign(tmp_path):
    documents = []
    for name, partition in [('a', 'regression'), ('b', 'held_out_new_corpora')]:
        text = 'Public negative control ' + name
        (tmp_path / (name + '.txt')).write_text(text)
        documents.append(dict(
            id=name, corpus='ep', evaluation_partition=partition, difficult=True,
            text_path=name + '.txt', text_sha256=digest(text.encode()),
            document_sha256=digest(name.encode()), review_status='reviewed',
            contracts=[], relations=[], review_notes='Negative control.',
        ))
    cohort = tmp_path / 'cohort.json'
    cohort.write_text(json.dumps(dict(version=1, documents=documents, thresholds={
        'ep': dict(precision=1.0, recall=1.0, modes=['sync', 'batch'], difficult_repeats=2),
    })))
    manifest = prepare_candidate_campaign(cohort, tmp_path, provider='openai', campaign_id='offline')
    paths = [tmp_path / p for p in manifest['run_paths']]
    return paths, UsageBudget(tmp_path / 'ledger.sqlite', '6')


def ledger(budget):
    with sqlite3.connect(budget.path) as db:
        return db.execute('SELECT model,status,charged_microdollars FROM request ORDER BY id').fetchall()


def response(key='1'):
    return {
        'id': 'resp_' + key, 'model': 'gpt-6-luna', 'service_tier': 'default', 'status': 'completed',
        'usage': {'input_tokens': 51, 'input_tokens_details': {'cached_tokens': 0, 'cache_write_tokens': 0},
                  'output_tokens': 10, 'output_tokens_details': {'reasoning_tokens': 7}, 'total_tokens': 61},
        'output': [{'type': 'reasoning', 'summary': []},
                   {'type': 'message', 'role': 'assistant', 'status': 'completed',
                    'content': [{'type': 'output_text', 'text': '{"contracts": []}'}]}],
    }


def test_prepare_and_score_independent_openai_repeats(campaign, tmp_path):
    paths, budget = campaign
    assert len(paths) == 4 and not budget.path.exists()
    data = [json.loads(p.read_text()) for p in paths]
    assert [t['mode'] for t in data] == ['sync', 'sync', 'batch', 'batch']
    requests = [t['attempts']['a']['provenance'] for t in data]
    assert all(p['provider'] == 'openai' for p in requests)
    assert len({p['request_sha256'] for p in requests}) == 1
    p = requests[0]
    body = p['request']
    assert body['model'] == 'gpt-6-luna' and body['reasoning'] == {'effort': 'high'}
    assert body['service_tier'] == 'default' and body['store'] is False
    assert body['max_output_tokens'] == 32768 and body['truncation'] == 'disabled'
    assert body['prompt_cache_options'] == {'mode': 'explicit'}
    assert body['input'] == p['experimental_prompt']['prefix'] + 'Public negative control a'
    assert body['text']['format']['strict'] is True
    assert body['text']['format']['schema'] == CANDIDATE_SCHEMA
    assert p['schema_sha256'] == identity(CANDIDATE_SCHEMA)
    assert p['request_sha256'] == identity(body)
    summary = summarize_candidate_campaign(tmp_path)
    assert summary['prompt_only']['total']['states'] == {'pending': 8}
    assert not summary['production_qualified']


def test_pilot_stops_after_one_and_replay_accounts_for_it_once(campaign, tmp_path):
    paths, budget = campaign
    sent = []

    def handler(request):
        assert str(request.url) == 'https://api.openai.com/v1/responses'
        assert request.headers['Authorization'] == 'Bearer example'
        assert 'x-api-key' not in request.headers
        assert ledger(budget)[-1] == ('gpt-6-luna', 'reserved', 208976)
        a = json.loads(paths[0].read_text())['attempts']['ab'[len(sent)]]
        assert a['dispatch'] == 'uncertain' and a['reservation'] == len(sent) + 1
        assert json.loads(request.content) == a['provenance']['request']
        sent.append(request)
        return httpx.Response(200, json=response(str(len(sent))))

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        options = dict(budget=budget, api_key='example', http=http)
        run_sync(paths[0], limit=1, **options)
        assert len(sent) == 1
        assert ledger(budget) == [('gpt-6-luna', 'reported', 11)]
        summary = summarize_candidate_campaign(tmp_path)
        assert summary['prompt_only']['total']['states'] == {'success': 1, 'pending': 7}
        assert summary['unique_response_ids'] == 1
        run_sync(paths[0], **options)
        run_sync(paths[0], **options)
        assert len(sent) == 2
    assert 'Bearer example' not in paths[0].read_text()
    report = qualification_report(tmp_path / 'cohort.json', paths)
    assert report['usage']['known_charged_microdollars'] == 22
    assert not report['qualified']


@pytest.mark.parametrize('field', ['mode', 'provider', 'input', 'store', 'tools', 'max_output_tokens', 'schema'])
def test_changed_openai_body_refused_even_with_replaced_digest(campaign, field):
    paths, budget = campaign
    run = json.loads(paths[0].read_text())
    p = run['attempts']['a']['provenance']
    if field in ('mode', 'provider'):
        p[field] = {'mode': 'batch', 'provider': 'anthropic'}[field]
    elif field == 'schema':
        p['request']['text']['format']['schema'] = {}
        p['schema_sha256'] = identity({})
    else:
        p['request'][field] = {'input': 'changed', 'store': True, 'tools': [{}],
                               'max_output_tokens': 40000}[field]
    p['request_sha256'] = identity(p['request'])
    paths[0].write_text(json.dumps(run))
    with httpx.Client(transport=httpx.MockTransport(lambda r: pytest.fail('dispatched'))) as http:
        with pytest.raises(ValueError, match='changed'):
            run_sync(paths[0], budget=budget, api_key='example', http=http)
    assert not budget.path.exists()


def test_campaign_limit_includes_uncertain_reservations_and_survives_restart(campaign, tmp_path):
    from toronto_bids.qualification_trials import CampaignBudget
    from toronto_bids.llm_budget import BudgetExceeded

    paths, shared = campaign
    shared.reserve("historic-model", 2_000_000)
    budget = CampaignBudget(shared.path, "6", "offline", "0.21")
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503))) as http:
        with pytest.raises(httpx.HTTPStatusError):
            run_sync(paths[0], limit=1, budget=budget, api_key='test', http=http)
        restarted = CampaignBudget(shared.path, "6", "offline", "0.21")
        with pytest.raises(BudgetExceeded):
            run_sync(paths[0], budget=restarted, api_key='test', http=http)
        with pytest.raises(ValueError, match='campaign'):
            restarted.settle(1, 0, 'rejected')
    assert ledger(budget) == [('historic-model', 'reserved', 2_000_000),
                              ('gpt-6-luna', 'reserved', 208976)]


@pytest.mark.parametrize('problem,billed', [
    ('incomplete', True), ('refusal', True), ('malformed', True), ('tool', True),
    ('unknown_id', True), ('invalid_details', False), ('pending', False),
    ('unknown_model', False), ('tier', False), ('bad_usage', False), ('cache_write', False),
])
def test_incomplete_work_keeps_the_response_and_known_usage(campaign, problem, billed):
    paths, budget = campaign
    raw = response()
    if problem == 'incomplete':
        raw['status'] = 'incomplete'
    elif problem == 'refusal':
        raw['output'][1]['content'] = [{'type': 'refusal', 'refusal': 'refused'}]
    elif problem == 'malformed':
        raw['output'][1]['content'][0]['text'] = 'not json'
    elif problem == 'tool':
        raw['output'].append({'type': 'function_call'})
    elif problem == 'unknown_id':
        raw['id'] = ' '
    elif problem == 'invalid_details':
        raw['usage']['output_tokens_details'] = []
    elif problem == 'pending':
        raw['status'] = 'in_progress'
    elif problem == 'unknown_model':
        raw['model'] = 'unknown'
    elif problem == 'tier':
        raw['service_tier'] = 'priority'
    elif problem == 'bad_usage':
        raw['usage']['input_tokens'] = True
    else:
        raw['usage']['input_tokens_details']['cache_write_tokens'] = 1
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=raw))) as http:
        result = run_sync(paths[0], limit=1, budget=budget, api_key='test', http=http)
    a = result['attempts']['a']
    assert a['state'] == 'failed' and 'extraction' not in a
    assert a['raw_response'] == raw and result['attempts']['b']['dispatch'] == 'prepared'
    assert ledger(budget)[0][1:] == (('reported', 11) if billed else ('reserved', 208976))


def batch_server(path, *, issue=None):
    captured = []
    sent = []
    receipt = dict(id='batch_test', endpoint='/v1/responses', input_file_id='file-source')

    def handler(request):
        assert request.url.host == 'api.openai.com'
        assert request.headers['authorization'] == 'Bearer test'
        captured.append(request.url.path)
        if request.url.path == '/v1/files':
            assert request.method == 'POST'
            assert 'multipart/form-data' in request.headers['Content-Type']
            assert b'name="purpose"\r\n\r\nbatch' in request.content
            assert b'.jsonl"' in request.content
            for line in request.content.splitlines():
                if line.startswith(b'{'):
                    sent.append(json.loads(line))
            assert len(sent) == 2
            for row, a in zip(sent, json.loads(path.read_text())['attempts'].values()):
                assert row == {'url': '/v1/responses', 'method': 'POST',
                               'body': a['provenance']['request'], 'custom_id': a['custom_id']}
            return httpx.Response(200, json={'id': 'file-source', 'purpose': 'batch'})
        if request.url.path == '/v1/batches':
            assert request.method == 'POST'
            assert json.loads(path.read_text())['submission']['input_file_id'] == 'file-source'
            body = json.loads(request.content)
            assert body['input_file_id'] == 'file-source' and body['endpoint'] == '/v1/responses'
            assert body['completion_window'] == '24h'
            assert 3600 <= body['output_expires_after']['seconds'] <= 2_592_000
            if issue == 'lost':
                raise httpx.ReadTimeout('lost creation receipt')
            return httpx.Response(200, json=dict(receipt, status='validating'))
        assert request.method == 'GET'
        if request.url.path == '/v1/batches/batch_test':
            result = dict(receipt, status='completed', output_file_id='file-output', error_file_id=None)
            if issue == 'file':
                result['output_file_id'] = 'file-../../other'
            if issue in ('invalid_input', 'unclear_input'):
                result.update(status='failed', output_file_id=None, in_progress_at=None,
                              request_counts={'completed': 0, 'failed': 0, 'total': 0},
                              errors={'data': [{'code': 'invalid_request'}]})
                if issue == 'unclear_input':
                    del result['in_progress_at']
            if issue == 'source':
                result['input_file_id'] = 'file-wrong'
            if issue in ('expired', 'unknown'):
                result.update(status='expired', error_file_id='file-errors')
            return httpx.Response(200, json=result)
        if request.url.path == '/v1/files/file-errors/content':
            return httpx.Response(200, text=json.dumps({'custom_id': sent[0]['custom_id'], 'response': None,
                'error': {'code': 'batch_expired' if issue == 'expired' else 'server_error'}}))
        assert request.url.path == '/v1/files/file-output/content'
        records = [{'custom_id': r['custom_id'], 'error': None, 'id': 'batch_req_' + str(i),
                    'response': {'status_code': 200, 'request_id': 'req_' + str(i),
                                 'body': response(path.stem + str(i))}} for i, r in enumerate(sent)]
        if issue in ('missing', 'expired', 'unknown'):
            records.pop(0)
        elif issue == 'duplicate':
            records[0] = records[1]
        elif issue == 'foreign':
            records[0]['custom_id'] = 'foreign'
        return httpx.Response(200, text='\n'.join(json.dumps(row) for row in reversed(records)))
    return captured, httpx.Client(transport=httpx.MockTransport(handler))


def test_batch_joins_by_custom_id_across_both_modes_and_repeats(campaign, tmp_path):
    paths, budget = campaign
    for path in paths[2:]:
        captured, client = batch_server(path)
        with client:
            options = dict(budget=budget, api_key='test', http=client)
            submit_batch(path, **options)
            assert ledger(budget)[-1] == ('gpt-6-luna', 'reserved', 104488)
            with pytest.raises(ValueError, match='already'):
                submit_batch(path, **options)
            result = collect_batch(path, **options)
            assert result['submission']['state'] == 'ended'
            for i, a in enumerate(result['attempts'].values()):
                assert a['provenance']['response_id'] == 'resp_' + path.stem + str(i)
                assert a['charged_microdollars'] == 6
            collect_batch(path, **options)
            assert len(captured) == 4
    sync = iter('abcd')
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=response(next(sync))))) as http:
        for path in paths[:2]:
            run_sync(path, budget=budget, http=http, api_key='test')
    summary = summarize_candidate_campaign(tmp_path)
    assert summary['unique_response_ids'] == 8
    assert summary['prompt_only']['total']['charged_microdollars'] == 68
    assert summary['prompt_only']['total']['states'] == {'success': 8}


@pytest.mark.parametrize('issue', ['source', 'file', 'foreign', 'duplicate', 'missing', 'lost'])
def test_ambiguous_batches_preserve_reservations_and_are_never_resent(campaign, issue):
    paths, budget = campaign
    path = paths[2]
    captured, client = batch_server(path, issue=issue)
    with client:
        options = dict(budget=budget, api_key='test', http=client)
        with pytest.raises((ValueError, httpx.ReadTimeout)):
            submit_batch(path, **options)
            collect_batch(path, **options)
        with pytest.raises(ValueError, match='already'):
            submit_batch(path, **options)
    assert captured.count('/v1/files') == captured.count('/v1/batches') == 1
    assert ledger(budget) == [('gpt-6-luna', 'reserved', 104488)] * 2


@pytest.mark.parametrize('issue', ['expired', 'unknown'])
def test_partial_batch_reconciles_successes_and_error_files(campaign, issue):
    paths, budget = campaign
    path = paths[2]
    captured, client = batch_server(path, issue=issue)
    with client:
        options = dict(budget=budget, api_key='test', http=client)
        submit_batch(path, **options)
        result = collect_batch(path, **options)
    assert '/v1/files/file-errors/content' in captured
    assert result['attempts']['a']['state'] == 'failed' and result['attempts']['b']['state'] == 'success'
    assert ledger(budget)[0][1:] == (('rejected', 0) if issue == 'expired' else ('reserved', 104488))
    assert ledger(budget)[1][1:] == ('reported', 6)


def test_cli_prepares_offline_and_requires_a_campaign_cap_for_dispatch(tmp_path, campaign, capsys, monkeypatch):
    from toronto_bids.qualification_trials import main

    monkeypatch.delenv('OPENAI_API_KEY', raising=False)
    paths, budget = campaign
    assert main(['prepare', '--cohort', str(tmp_path / 'cohort.json'), '--out-dir', str(tmp_path / 'demo'),
                 '--campaign', 'demo', '--provider', 'openai']) == 0
    trials = json.loads(capsys.readouterr().out)['trials']
    assert len(trials) == 4
    demo = json.loads((tmp_path / 'demo' / 'demo-sync-1.json').read_text())
    assert demo['provider'] == 'openai'
    assert demo['attempts'] == json.loads(paths[0].read_text())['attempts']
    budget.path.touch()
    with pytest.raises(SystemExit):
        main(['sync', trials[0], '--ledger', str(budget.path), '--limit', '1'])
    assert '--campaign-usd' in capsys.readouterr().err
    assert budget.path.stat().st_size == 0
    with pytest.raises(ValueError, match='OPENAI_API_KEY'):
        main(['sync', trials[0], '--ledger', str(budget.path), '--limit', '1', '--campaign-usd', '6'])
    assert budget.path.stat().st_size == 0


def test_failed_upload_releases_reservations_without_reposting_the_trial(campaign):
    paths, budget = campaign
    calls = []

    def handler(request):
        assert request.url.path == '/v1/files'
        calls.append(request)
        raise httpx.ReadTimeout('lost file, no batch POST')

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(httpx.ReadTimeout):
            submit_batch(paths[2], http=http, api_key='test', budget=budget)
        with pytest.raises(ValueError, match='already'):
            submit_batch(paths[2], http=http, api_key='test', budget=budget)
    assert len(calls) == 1
    assert ledger(budget) == [('gpt-6-luna', 'rejected', 0)] * 2
    assert json.loads(paths[2].read_text())['submission']['state'] == 'not_submitted'


@pytest.mark.parametrize('mutation', ['campaign', 'membership', 'swapped', 'identity', 'repeat', 'cohort'])
def test_frozen_trial_membership_is_checked_before_charging(campaign, mutation):
    paths, budget = campaign
    trial = json.loads(paths[0].read_text())
    if mutation == 'campaign':
        trial['campaign'] = 'new-budget'
    elif mutation == 'membership':
        trial['attempts'].pop('b')
        trial['selected_documents'].pop()
    elif mutation == 'swapped':
        a = trial['attempts']
        a['a'], a['b'] = a['b'], a['a']
    elif mutation == 'identity':
        trial['attempts']['a']['provenance']['document_sha256'] = '0' * 64
    elif mutation == 'repeat':
        trial['repeat'] = 2
    else:
        trial['cohort_sha256'] = '0' * 64
    paths[0].write_text(json.dumps(trial))
    with httpx.Client(transport=httpx.MockTransport(lambda r: pytest.fail('call'))) as http:
        with pytest.raises(ValueError, match='changed'):
            run_sync(paths[0], http=http, api_key='test', budget=budget)
    assert not budget.path.exists()


def test_public_replay_verifies_inputs_and_outputs_without_disclosing_private_metadata(campaign, tmp_path):
    from toronto_bids.qualification_receipts import public_receipts, replay

    paths, budget = campaign
    with pytest.raises(ValueError, match='incomplete'):
        public_receipts(tmp_path)
    ids = iter(['first', 'second', 'third', 'fourth'])

    def sync(request):
        raw = dict(response(next(ids)), metadata={'private': 'private-project-marker'})
        raw['output'][0]['encrypted_content'] = 'private-reasoning-marker'
        raw['usage']['debug'] = 'private-account-marker'
        raw['usage']['input_tokens_details']['unknown'] = 'private-detail-marker'
        raw['usage']['output_tokens_details'] = dict(reasoning_tokens=2, account='private-client-marker')
        return httpx.Response(200, json=raw)

    with httpx.Client(transport=httpx.MockTransport(sync)) as http:
        for path in paths[:2]:
            run_sync(path, budget=budget, api_key='test', http=http)
    for path in paths[2:]:
        _, client = batch_server(path)
        with client:
            options = dict(budget=budget, api_key='test', http=client)
            submit_batch(path, **options)
            collect_batch(path, **options)
    public = public_receipts(tmp_path)
    before = json.dumps(public)
    assert not any(s in before for s in ('private-', 'resp_first', 'batch_test', 'file-source', 'Public negative'))
    summary, report = replay(tmp_path / 'cohort.json', public)
    assert summary['unique_response_ids'] == 8
    assert summary['prompt_only']['total']['charged_microdollars'] == 68
    assert not summary['production_qualified']
    assert all(d['covered'] for d in report['corpora']['ep']['comparisons'])
    assert json.dumps(public) == before
    for field, value in [('request_sha256', '0' * 64), ('document', 'b'), ('mode', 'batch'),
                         ('charged_microdollars', 0), ('text', '{"contracts":[{}]}')]:
        changed = json.loads(before)
        changed['responses'][0][field] = value
        with pytest.raises(ValueError):
            replay(tmp_path / 'cohort.json', changed)
    # Replaying one response as an independent repeat cannot supply coverage.
    changed = json.loads(before)
    changed['responses'][1]['response_id_sha256'] = changed['responses'][0]['response_id_sha256']
    with pytest.raises(ValueError):
        replay(tmp_path / 'cohort.json', changed)
    # The file, submission and input identities must agree before redaction.
    path = paths[2]
    saved = path.read_text()
    for change in ('origin', 'member', 'receipt', 'answer', 'provenance', 'model_status', 'file'):
        trial = json.loads(saved)
        sub = trial['submission']
        if change == 'origin':
            sub['last_status']['input_file_id'] = 'file-different'
        elif change == 'member':
            sub['id'] = 'other'
        elif change == 'receipt':
            sub['receipt']['endpoint'] = '/v1/other'
        elif change == 'provenance':
            trial['provider'] = 'unidentified'
        elif change == 'model_status':
            sub['last_status']['status'] = 'in_progress'
        elif change == 'file':
            sub['files']['file-orphan'] = ''
        else:
            key = sub['last_status']['output_file_id']
            lines = [json.loads(line) for line in sub['files'][key].splitlines()]
            lines[0]['response']['status_code'] = 500
            sub['files'][key] = '\n'.join(json.dumps(line) for line in lines)
        path.write_text(json.dumps(trial))
        with pytest.raises(ValueError):
            public_receipts(tmp_path)
    path.write_text(saved)
    assert public_receipts(tmp_path) == public
    assert len(ledger(budget)) == 8


@pytest.mark.parametrize("issue", ["invalid_input", "unclear_input"])
def test_confirmed_pre_execution_rejection_only(campaign, issue):
    paths, budget = campaign
    path = paths[2]
    _, client = batch_server(path, issue=issue)
    with client:
        options = dict(budget=budget, api_key='test', http=client)
        submit_batch(path, **options)
        if issue == 'invalid_input':
            trial = collect_batch(path, **options)
            assert trial['submission']['state'] == 'ended'
            assert all(a['state'] == 'failed' and a['dispatch'] == 'rejected'
                       and a['charged_microdollars'] == 0 for a in trial['attempts'].values())
            assert collect_batch(path, **options) == trial
            assert [row[1:] for row in ledger(budget)] == [('rejected', 0)] * 2
        else:
            with pytest.raises(ValueError):
                collect_batch(path, **options)
            assert [row[1:] for row in ledger(budget)] == [('reserved', 104488)] * 2
        with pytest.raises(ValueError, match='never resend'):
            submit_batch(path, **options)


def test_timeout_status_never_releases_or_resends_a_synchronous_attempt(campaign):
    paths, budget = campaign
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(408))) as http:
        with pytest.raises(httpx.HTTPStatusError):
            run_sync(paths[0], limit=1, budget=budget, api_key='test', http=http)
    trial = json.loads(paths[0].read_text())
    assert trial['attempts']['a']['dispatch'] == 'uncertain'
    assert trial['attempts']['b']['dispatch'] == 'prepared'
    assert [row[1:] for row in ledger(budget)] == [('reserved', 208976)]


def test_dispatch_cannot_be_reset_after_a_synchronous_reservation(campaign):
    paths, budget = campaign
    path = paths[0]
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=response()))) as http:
        trial = run_sync(path, limit=1, budget=budget, api_key='test', http=http)
        trial['attempts']['a']['dispatch'] = 'prepared'
        path.write_text(json.dumps(trial))
        with pytest.raises(ValueError, match='[Rr]eservation'):
            run_sync(path, limit=1, budget=budget, api_key='test', http=http)
    assert len(ledger(budget)) == 1

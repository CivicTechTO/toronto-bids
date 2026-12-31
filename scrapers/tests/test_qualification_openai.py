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
from toronto_bids.qualification_trials import CampaignBudget, collect_batch, run_sync, submit_batch


@pytest.fixture
def campaign(tmp_path):
    return _prepare(tmp_path)


def _prepare(tmp_path, *, counts=False):
    documents = []
    for name, partition in [('a', 'regression'), ('b', 'held_out_new_corpora')]:
        text = ('One reply in ' if counts else 'Public negative control ') + name
        (tmp_path / (name + '.txt')).write_text(text)
        documents.append(dict(
            id=name, corpus='ep', evaluation_partition=partition, difficult=True,
            text_path=name + '.txt', text_sha256=digest(text.encode()),
            document_sha256=digest(name.encode()), review_status='reviewed',
            contracts=[], relations=[], review_notes='Negative control.',
        ))
        if counts:
            documents[-1].update(contracts=[None], source_counts=[
                dict(reference=None, submissions=1, evidence=['One reply']),
            ])
    # Supplemental evidence belongs to the label review, outside the model input.
    (tmp_path / 'minutes.txt').write_text('Committee vote')
    (tmp_path / 'minutes.pdf').write_bytes(b'held minutes')
    documents[0]['additional_evidence'] = [dict(
        text_path='minutes.txt', text_sha256=digest(b'Committee vote'),
        pdf_path='minutes.pdf', held_pdf_sha256=digest(b'held minutes'),
    )]
    cohort = tmp_path / 'cohort.json'
    cohort.write_text(json.dumps(dict(version=1, documents=documents, thresholds={
        'ep': dict(precision=1.0, recall=1.0, modes=['sync', 'batch'], difficult_repeats=2),
    })))
    manifest = prepare_candidate_campaign(cohort, tmp_path, provider='openai', campaign_id='offline')
    paths = [tmp_path / p for p in manifest['run_paths']]
    path = tmp_path / 'ledger.sqlite'
    assert not path.exists()
    UsageBudget(path, '6')._connect().close()
    return paths, CampaignBudget(path, '6', 'offline', '6')


def ledger(budget):
    with sqlite3.connect(budget.path) as db:
        return db.execute('SELECT model,status,charged_microdollars FROM request ORDER BY id').fetchall()


def response(key='1'):
    return {
        'id': 'resp_' + key, 'model': 'gpt-6-luna', 'reasoning': {'effort': 'high'}, 'service_tier': 'default', 'status': 'completed',
        'usage': {'input_tokens': 51, 'input_tokens_details': {'cached_tokens': 0, 'cache_write_tokens': 0},
                  'output_tokens': 10, 'output_tokens_details': {'reasoning_tokens': 7}, 'total_tokens': 61},
        'output': [{'type': 'reasoning', 'summary': []},
                   {'type': 'message', 'role': 'assistant', 'status': 'completed',
                    'content': [{'type': 'output_text', 'text': '{"contracts": []}'}]}],
    }


def test_prepare_and_score_independent_openai_repeats(campaign, tmp_path):
    paths, budget = campaign
    assert len(paths) == 4 and not ledger(budget)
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
        assert summary['usage']['known_charged_microdollars'] == 11
        assert summary['thresholds']['ep']['difficult_repeats'] == 2
        first, second = summary['comparisons']['ep']
        assert not first['covered'] and first['proven_modes'] == {'sync': 1}
        assert not second['covered'] and not second['proven_modes']
        assert first['profiles'][0]['sync_batch_exact_agreement'] is None
        for view in ('prompt_only', 'evidence_validated'):
            modes = summary[view]['by_corpus']['ep']['by_mode']
            assert modes['sync']['states'] == {'success': 1, 'pending': 3}
            assert modes['batch']['states'] == {'pending': 4}
            runs = summary[view]['by_run']
            assert runs['offline-sync-1']['states'] == {'success': 1, 'pending': 1}
            assert runs['offline-sync-2']['states'] == {'pending': 2}
            assert runs['offline-batch-1']['exact_documents'] == 0
        run_sync(paths[0], **options)
        run_sync(paths[0], **options)
        assert len(sent) == 2
    assert 'Bearer example' not in paths[0].read_text()
    report = qualification_report(tmp_path / 'cohort.json', paths)
    assert report['usage']['known_charged_microdollars'] == 22
    assert not report['qualified']


@pytest.mark.parametrize('field', ['mode', 'provider', 'input', 'store', 'tools', 'max_output_tokens', 'schema', 'effort'])
def test_changed_openai_body_refused_even_with_replaced_digest(campaign, field):
    paths, budget = campaign
    run = json.loads(paths[0].read_text())
    p = run['attempts']['a']['provenance']
    if field in ('mode', 'provider'):
        p[field] = {'mode': 'batch', 'provider': 'anthropic'}[field]
    elif field == 'effort':
        p['request']['reasoning']['effort'] = p['effort'] = 'low'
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
    assert not ledger(budget)


def test_campaign_limit_includes_uncertain_reservations_and_survives_restart(campaign, tmp_path):
    from toronto_bids.llm_budget import BudgetExceeded

    paths, shared = campaign
    UsageBudget(shared.path, '6').reserve("historic-model", 2_000_000)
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
    ('wrong_effort', True), ('duplicate_key', True), ('nested_key', True),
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
    elif problem == 'wrong_effort':
        raw['reasoning']['effort'] = 'low'
    elif problem == 'duplicate_key':
        raw['output'][1]['content'][0]['text'] = '{"contracts":[{"bad":1}],"contracts":[]}'
    elif problem == 'nested_key':
        raw['output'][1]['content'][0]['text'] = '{"contracts":[{"stage":"bid","stage":"award"}]}'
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


@pytest.mark.parametrize('change', [
    'store', 'limit', 'truncation', 'cache', 'format', 'type', 'name', 'strict', 'schema',
    'no_visible_tokens', 'no_generation', 'consistent',
])
def test_response_settings_and_usage_must_support_the_scored_answer(campaign, change):
    paths, budget = campaign

    def sync(request):
        received = json.loads(request.content)
        raw = response()
        for key in ('store', 'max_output_tokens', 'truncation', 'prompt_cache_options', 'text'):
            raw[key] = received[key]
        fmt = raw['text']['format']
        if change == 'store':
            raw['store'] = 0
        elif change == 'limit':
            raw['max_output_tokens'] /= 1
        elif change == 'truncation':
            raw['truncation'] = 'auto'
        elif change == 'cache':
            raw['prompt_cache_options'] = {'mode': 'automatic'}
        elif change == 'format':
            raw['text'] = {}
        elif change == 'type':
            fmt['type'] = 'json_object'
        elif change == 'name':
            fmt['name'] = 'another'
        elif change == 'strict':
            fmt['strict'] = 1
        elif change == 'schema':
            fmt['schema']['additionalProperties'] = 0
        elif change == 'no_visible_tokens':
            raw['usage']['output_tokens_details']['reasoning_tokens'] = 10
        elif change == 'no_generation':
            raw['usage'].update(output_tokens=0, output_tokens_details={}, total_tokens=51)
        else:
            # Response metadata can include defaults and reordered properties.
            fmt.update(description=None, schema=dict(reversed(list(fmt['schema'].items()))))
            raw['prompt_cache_options']['ttl'] = '30m'
        return httpx.Response(200, json=raw)

    with httpx.Client(transport=httpx.MockTransport(sync)) as http:
        trial = run_sync(paths[0], budget=budget, api_key='test', http=http, limit=1)
    a = trial['attempts']['a']
    assert a['state'] == ('success' if change == 'consistent' else 'failed')
    assert ('extraction' in a) == (change == 'consistent')
    assert ledger(budget)[0][1:] == ('reported', 6 if change == 'no_generation' else 11)


def batch_server(path, *, issue=None):
    captured = []
    sent = []
    suffix = '-second' if path.stem.endswith('-2') else ''
    receipt = dict(id='batch_test' + suffix, endpoint='/v1/responses', input_file_id='file-source' + suffix)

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
            return httpx.Response(200, json={'id': receipt['input_file_id'], 'purpose': 'batch'})
        if request.url.path == '/v1/batches':
            assert request.method == 'POST'
            assert json.loads(path.read_text())['submission']['input_file_id'] == receipt['input_file_id']
            body = json.loads(request.content)
            assert body['input_file_id'] == receipt['input_file_id'] and body['endpoint'] == '/v1/responses'
            assert body['completion_window'] == '24h'
            assert 3600 <= body['output_expires_after']['seconds'] <= 2_592_000
            if issue == 'lost':
                raise httpx.ReadTimeout('lost creation receipt')
            return httpx.Response(200, json=dict(receipt, status='validating'))
        assert request.method == 'GET'
        if request.url.path == '/v1/batches/' + receipt['id']:
            result = dict(receipt, status='completed', output_file_id='file-output' + suffix, error_file_id=None,
                          request_counts=dict(total=2, completed=2, failed=0))
            if issue in ('aggregate', 'model', 'aggregate_total', 'aggregate_cached', 'aggregate_type',
                         'aggregate_reasoning', 'aggregate_incomplete'):
                result['model'] = 'different' if issue == 'model' else 'gpt-6-luna'
                result['usage'] = dict(
                    input_tokens=102, output_tokens=20, total_tokens=122,
                    input_tokens_details={'cached_tokens': 0}, output_tokens_details={'reasoning_tokens': 14},
                )
                usage = result['usage']
                if issue == 'aggregate_total':
                    usage.update(input_tokens=1102, total_tokens=1122)
                elif issue == 'aggregate_cached':
                    usage['input_tokens_details']['cached_tokens'] = 1
                elif issue == 'aggregate_type':
                    usage['input_tokens_details']['cached_tokens'] = False
                elif issue == 'aggregate_reasoning':
                    usage['output_tokens_details']['reasoning_tokens'] = 13
                elif issue == 'aggregate_incomplete':
                    del usage['total_tokens']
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
            if issue in ('expired', 'unknown', 'bad_expiry', 'swapped_files'):
                result.update(status='expired', error_file_id='file-errors',
                              request_counts=dict(total=2, completed=1, failed=1))
                if issue == 'bad_expiry':
                    result['status'] = 'completed'
                if issue == 'swapped_files':
                    result.update(output_file_id='file-errors', error_file_id='file-output')
            if issue == 'counts':
                result['request_counts'].update(completed=0, failed=2)
            if issue == 'cancelled':
                result.update(status='cancelled', output_file_id=None,
                              request_counts=dict(total=2, completed=0, failed=0))
            if issue == 'ambiguous_count':
                result['request_counts']['failed'] = False
            if issue == 'duplicate_receipt':
                return httpx.Response(200, text='{"output_file_id":"file-other",' + json.dumps(result)[1:])
            return httpx.Response(200, json=result)
        if request.url.path == '/v1/files/file-errors/content':
            return httpx.Response(200, text=json.dumps({'custom_id': sent[0]['custom_id'], 'response': None,
                'error': {'code': 'server_error' if issue == 'unknown' else 'batch_expired'}}))
        assert request.url.path == '/v1/files/file-output' + suffix + '/content'
        records = [{'custom_id': r['custom_id'], 'error': None, 'id': 'batch_req_' + str(i),
                    'response': {'status_code': 200, 'request_id': 'req_' + str(i),
                                 'body': response(path.stem + str(i))}} for i, r in enumerate(sent)]
        if issue in ('missing', 'expired', 'unknown', 'bad_expiry', 'swapped_files'):
            records.pop(0)
        if issue == 'both':
            records[1]['error'] = {'code': 'batch_expired'}
        if issue == 'duplicate_body':
            records[1]['response']['body'] = records[0]['response']['body']
        elif issue == 'duplicate':
            records[0] = records[1]
        elif issue == 'foreign':
            records[0]['custom_id'] = 'foreign'
        text = '\n'.join(json.dumps(row) for row in reversed(records))
        if issue == 'duplicate_field':
            text = text.replace('{"custom_id":', '{"custom_id":"other","custom_id":', 1)
        if issue == 'unicode':
            text = text.replace('"batch_req_0"', '"batch_req_0\u2028\u2029\u0085"')
        return httpx.Response(200, text=text)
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


@pytest.mark.parametrize('issue', ['source', 'file', 'foreign', 'duplicate', 'missing', 'duplicate_field', 'duplicate_receipt', 'lost'])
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
    budget.path = tmp_path / 'empty.sqlite'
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
    assert not ledger(budget)


@pytest.fixture
def completed(campaign, tmp_path):
    from toronto_bids.qualification_receipts import public_receipts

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
    return paths, budget


@pytest.mark.parametrize('change', [
    'top', 'private', 'usage', 'cache', 'empty_details', 'repeat', 'price', 'size',
])
def test_only_the_public_receipt_fields_and_integer_counts_can_be_replayed(completed, tmp_path, change):
    from toronto_bids.qualification_receipts import public_receipts, replay

    projected = public_receipts(tmp_path)
    first = projected['responses'][0]
    if change == 'top':
        projected['project_id'] = 'private'
    elif change == 'private':
        first['response_id'] = 'private'
    elif change == 'usage':
        first['usage']['provider_id'] = 'private'
    elif change == 'cache':
        first['usage']['input_tokens_details']['debug'] = 'private'
    elif change == 'empty_details':
        first['usage']['output_tokens_details'] = {}
    elif change == 'repeat':
        first['repeat'] = True
    elif change == 'price':
        first['charged_microdollars'] = float(first['charged_microdollars'])
    elif change == 'size':
        projected['planned_requests'] = float(projected['planned_requests'])
    projected['responses_sha256'] = identity(projected['responses'])
    with pytest.raises(ValueError):
        replay(tmp_path / 'cohort.json', projected)


@pytest.mark.parametrize('change', [
    'price_rule', 'policies', 'run_order', 'attempt_order', 'result_type', 'ambiguous_manifest',
])
def test_projection_must_reproduce_the_private_run_and_exact_billing_evidence(completed, tmp_path, change):
    from toronto_bids.qualification_receipts import public_receipts

    paths, _ = completed
    path = tmp_path / 'campaign.manifest'
    manifest = json.loads(path.read_text())
    if change == 'price_rule':
        manifest['price_rule'] = 'verbatim_v1'
    elif change == 'policies':
        manifest['settled_policies'] = {}
    elif change == 'run_order':
        manifest['run_paths'].reverse()
    elif change == 'attempt_order':
        path = paths[0]
        manifest = json.loads(path.read_text())
        manifest['attempts'] = dict(reversed(list(manifest['attempts'].items())))
    elif change == 'result_type':
        path = paths[2]
        manifest = json.loads(path.read_text())
        sub = manifest['submission']
        file = sub['last_status']['output_file_id']
        rows = [json.loads(line) for line in sub['files'][file].splitlines()]
        rows[0]['response']['body']['usage']['input_tokens_details']['cached_tokens'] = False
        sub['files'][file] = '\n'.join(map(json.dumps, rows))
    data = json.dumps(manifest)
    if change == 'ambiguous_manifest':
        data = '{"model":"other",' + data[1:]
    path.write_text(data)
    with pytest.raises(ValueError):
        public_receipts(tmp_path)


def test_public_replay_verifies_inputs_and_outputs_without_disclosing_private_metadata(completed, tmp_path, capsys):
    from toronto_bids.qualification_receipts import main, public_receipts, replay

    paths, budget = completed
    public = public_receipts(tmp_path)
    before = json.dumps(public)
    assert not any(s in before for s in ('private-', 'resp_first', 'batch_test', 'file-source', 'Public negative'))
    summary, report = replay(tmp_path / 'cohort.json', public)
    assert summary['unique_response_ids'] == 8
    assert summary['prompt_only']['total']['charged_microdollars'] == 68
    modes = summary['prompt_only']['by_corpus']['ep']['by_mode']
    assert modes['sync']['charged_microdollars'] == 44
    assert modes['batch']['charged_microdollars'] == 24
    assert all(m['exact_documents'] == 4 for m in modes.values())
    assert [r['exact_documents'] for r in summary['prompt_only']['by_run'].values()] == [2] * 4
    assert not summary['production_qualified']
    assert all(d['covered'] for d in report['corpora']['ep']['comparisons'])
    assert summary['comparisons']['ep'] == report['corpora']['ep']['comparisons']
    assert summary['thresholds'] == report['thresholds']
    assert summary['usage'] == report['usage']
    assert summary['tokens_by_mode'] == {
        'sync': dict(responses=4, input_tokens=204, output_tokens=40, reasoning_tokens=8, total_tokens=244,
                     cached_tokens=0, cache_write_tokens=0, reasoning_reports=4),
        'batch': dict(responses=4, input_tokens=204, output_tokens=40, reasoning_tokens=28, total_tokens=244,
                      cached_tokens=0, cache_write_tokens=0, reasoning_reports=4),
    }
    assert 'private-' not in json.dumps(summary)
    assert all(d['profiles'][0]['sync_batch_exact_agreement'] for d in summary['comparisons']['ep'])
    assert all(d['distinct_relationship_outputs'] == 1 for d in summary['comparisons']['ep'])
    assert json.dumps(public) == before
    receipts, reviews = tmp_path / 'public.json', tmp_path / 'reviews.json'
    receipts.write_text(before)
    reviews.write_text(json.dumps({'unused': {}}))
    assert main([str(tmp_path / 'cohort.json'), str(receipts), '--reviews', str(reviews)]) == 0
    annotated = json.loads(capsys.readouterr().out)
    assert annotated.pop('count_review_summary') == dict(
        warnings=0, distinct_keys=0, resolved=0, unresolved=0, declaration_errors=0, unchecked=0, unused_review_keys=['unused'],
    )
    assert annotated == json.loads(json.dumps(summary))
    # A one-token change rounds to the same charge. A digest of just the
    # extraction or a price check cannot detect it.
    changed = json.loads(before)
    for field in ('input_tokens', 'total_tokens'):
        changed['responses'][0]['usage'][field] += 1
    with pytest.raises(ValueError, match='digest'):
        replay(tmp_path / 'cohort.json', changed)
    for field, value in [('request_sha256', '0' * 64), ('document', 'b'), ('mode', 'batch'), ('effort', 'low'),
                         ('charged_microdollars', 0), ('text', '{"contracts":[{}]}')]:
        changed = json.loads(before)
        changed['responses'][0][field] = value
        changed['responses_sha256'] = identity(changed['responses'])
        with pytest.raises(ValueError):
            replay(tmp_path / 'cohort.json', changed)
    # Replaying one response as an independent repeat cannot supply coverage.
    changed = json.loads(before)
    changed['responses'][1]['response_id_sha256'] = changed['responses'][0]['response_id_sha256']
    changed['responses_sha256'] = identity(changed['responses'])
    with pytest.raises(ValueError):
        replay(tmp_path / 'cohort.json', changed)
    # The file, submission and input identities must agree before redaction.
    path = paths[2]
    saved = path.read_text()
    other = json.loads(paths[3].read_text())['submission']
    for change in ('origin', 'member', 'receipt', 'answer', 'provenance', 'model_status', 'file',
                   'counts', 'no_counts', 'batch_reuse', 'source_reuse', 'output_reuse', 'effort'):
        trial = json.loads(saved)
        sub = trial['submission']
        if change == 'counts':
            sub['last_status']['request_counts'].update(completed=0, failed=2)
        elif change == 'no_counts':
            del sub['last_status']['request_counts']
        elif change == 'batch_reuse':
            sub['receipt']['id'] = sub['last_status']['id'] = sub['remote_id'] = other['remote_id']
        elif change == 'source_reuse':
            sub['input_file_id'] = sub['upload']['id'] = other['input_file_id']
            sub['last_status']['input_file_id'] = sub['receipt']['input_file_id'] = other['input_file_id']
        elif change == 'output_reuse':
            prior = sub['last_status']['output_file_id']
            key = sub['last_status']['output_file_id'] = other['last_status']['output_file_id']
            sub['files'][key] = sub['files'].pop(prior)
        elif change == 'effort':
            trial['attempts']['a']['raw_response']['reasoning']['effort'] = 'low'
        elif change == 'origin':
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


def test_batch_uses_lf_boundaries_inside_jsonl(campaign):
    paths, budget = campaign
    _, client = batch_server(paths[2], issue='unicode')
    with client:
        options = dict(budget=budget, api_key='test', http=client)
        submit_batch(paths[2], **options)
        trial = collect_batch(paths[2], **options)
    assert all(a['state'] == 'success' for a in trial['attempts'].values())


@pytest.mark.parametrize('kind', ['empty', 'procurement', 'malformed'])
def test_cli_rejects_an_unrelated_ledger_before_writes(campaign, monkeypatch, kind):
    from toronto_bids.qualification_trials import main

    paths, budget = campaign
    budget.path = budget.path.with_name('unrelated.sqlite')
    with sqlite3.connect(budget.path) as db:
        if kind == 'procurement':
            db.execute('create table agency_bid(id integer primary key)')
        if kind == 'malformed':
            db.execute('create table request(id integer primary key, status text)')
    before = budget.path.read_bytes()
    contents = paths[0].read_bytes()
    monkeypatch.setenv('OPENAI_API_KEY', 'test')
    monkeypatch.setattr(httpx, 'post', lambda *a, **kw: pytest.fail('dispatched'))
    with pytest.raises(ValueError, match='ledger'):
        main(['sync', str(paths[0]), '--ledger', str(budget.path), '--limit', '1', '--campaign-usd', '6'])
    assert budget.path.read_bytes() == before
    assert paths[0].read_bytes() == contents


def test_stale_id_cannot_refund_an_unrelated_sync_hold(campaign):

    paths, shared = campaign
    UsageBudget(shared.path, '6').reserve("historic-model", 100)
    budget = CampaignBudget(shared.path, "6", "offline", "0.21")
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503))) as http:
        opts = dict(budget=budget, api_key='test', http=http)
        with pytest.raises(httpx.HTTPStatusError):
            run_sync(paths[0], limit=1, **opts)
        trial = json.loads(paths[2].read_text())
        trial['attempts']['b']['reservation'] = json.loads(paths[0].read_text())['attempts']['a']['reservation']
        paths[2].write_text(json.dumps(trial))
        before = ledger(budget)
        with pytest.raises(ValueError, match='reservation'):
            submit_batch(paths[2], **opts)
        assert ledger(budget) == before
        assert 'submission' not in json.loads(paths[2].read_text())


@pytest.mark.parametrize('change', ['duplicate', 'swapped', 'other_run', 'foreign_campaign', 'retry', 'missing'])
def test_reservations_are_specific_to_the_trial_and_document(campaign, change):

    paths, shared = campaign
    UsageBudget(shared.path, '6').reserve('historic-model', 50)
    budget = CampaignBudget(shared.path, '6', 'offline', '1')
    original = paths[2].read_bytes()
    calls, client = batch_server(paths[2])
    with client:
        opts = dict(budget=budget, api_key='test', http=client)
        submit_batch(paths[2], **opts)
        trial = json.loads(paths[2].read_text())
        a, b = trial['attempts'].values()
        if change == 'duplicate':
            a['reservation'] = b['reservation']
        elif change == 'swapped':
            a['reservation'], b['reservation'] = b['reservation'], a['reservation']
        elif change == 'other_run':
            _, second = batch_server(paths[3])
            with second:
                submit_batch(paths[3], budget=budget, api_key='test', http=second)
            a['reservation'] = json.loads(paths[3].read_text())['attempts']['a']['reservation']
        elif change == 'foreign_campaign':
            opts['budget'] = CampaignBudget(shared.path, '6', 'other', '1')
        elif change == 'missing':
            del a['reservation']
        before = ledger(budget)
        if change == 'retry':
            paths[2].write_bytes(original)
            with pytest.raises(ValueError, match='reservation'):
                submit_batch(paths[2], **opts)
        else:
            paths[2].write_text(json.dumps(trial))
            with pytest.raises(ValueError, match='reservation|campaign'):
                collect_batch(paths[2], **opts)
        assert calls == ['/v1/files', '/v1/batches']
        assert ledger(budget) == before


def test_batch_budget_refusal_releases_only_this_attempt_then_settles_once(campaign):
    from toronto_bids.llm_budget import BudgetExceeded

    paths, shared = campaign
    UsageBudget(shared.path, '6').reserve('historic-model', 500)
    budget = CampaignBudget(shared.path, '6', 'offline', '0.11')
    calls, client = batch_server(paths[2])
    with client:
        with pytest.raises(BudgetExceeded):
            submit_batch(paths[2], budget=budget, api_key='test', http=client)
        assert not calls
    assert ledger(budget) == [('historic-model', 'reserved', 500), ('gpt-6-luna', 'rejected', 0)]
    budget = CampaignBudget(shared.path, '6', 'offline', '0.21')
    calls, client = batch_server(paths[3])
    with client:
        opts = dict(budget=budget, api_key='test', http=client)
        submit_batch(paths[3], **opts)
        saved = paths[3].read_bytes()
        collect_batch(paths[3], **opts)
        paths[3].write_bytes(saved)
        collect_batch(paths[3], **opts)
    assert ledger(budget)[2:] == [('gpt-6-luna', 'reported', 6)] * 2


def test_report_contracts_and_unchecked_counts_when_there_are_no_scored_relations(tmp_path):
    # Two blank references cannot identify which contract the published count covers.
    paths, budget = _prepare(tmp_path, counts=True)
    blank = dict(reference=None, solicitation_type='unknown', title='Control', buyer=None, posted_date=None,
                 closed_date=None, documents_taken=None, declared_submissions=None, declared_compliant=None,
                 stage='single_stage', prequalified=[], invited_to_tender=[], bids=[], awards=[],
                 funding_source=None, decision_date=None, decision_body=None)
    responses = iter([[blank, blank], [], [dict(blank, declared_submissions=1)]])

    def serve(request):
        contracts = next(responses)
        raw = response(str(len(contracts)))
        raw['output'][1]['content'][0]['text'] = json.dumps({'contracts': contracts})
        return httpx.Response(200, json=raw)

    with httpx.Client(transport=httpx.MockTransport(serve)) as http:
        run_sync(paths[0], budget=budget, api_key='example', http=http)
        run_sync(paths[1], budget=budget, api_key='example', limit=1, http=http)
    summary = summarize_candidate_campaign(tmp_path, count_reviews={})
    checks = summary['source_count_checks']
    assert checks == [
        dict(run='offline-sync-1', document=name, reference=None, expected=1, state='contract_missing_or_ambiguous')
        for name in ('a', 'b')
    ] + [dict(run='offline-sync-2', document='a', reference=None, expected=1, actual=0,
              model_declaration=1, state='checked')]
    assert summary['count_review_summary']['warnings'] == 1
    assert summary['count_review_summary']['declaration_errors'] == 0
    assert summary['count_review_summary']['unchecked'] == 2
    for name in ('prompt_only', 'evidence_validated'):
        view = summary[name]
        assert view['total']['exact_relations']['expected'] == view['total']['exact_relations']['observed'] == 0
        assert view['total']['exact_documents'] == 1
        # Removing both unnumbered, empty stubs changes the first contract
        # from duplicated to absent. The source count still describes the raw reply.
        extra = name == 'prompt_only'
        assert view['contract_differences'] == [
            dict(run='offline-sync-1', document='a', contract_extras=[None] if extra else [],
                 contract_omissions=[] if extra else [None]),
            dict(run='offline-sync-1', document='b', contract_extras=[], contract_omissions=[None]),
        ]


def test_usage_omits_unknown_reasoning_counts_and_excludes_pending_trials(campaign, tmp_path):
    paths, budget = campaign

    def sync(request):
        raw = response()
        del raw['usage']['output_tokens_details']
        return httpx.Response(200, json=raw)

    with httpx.Client(transport=httpx.MockTransport(sync)) as http:
        run_sync(paths[0], budget=budget, api_key='test', http=http, limit=1)
    modes = summarize_candidate_campaign(tmp_path)['tokens_by_mode']
    assert modes['sync']['responses'] == 1 and modes['sync']['output_tokens'] == 10
    assert modes['sync']['reasoning_tokens'] is None and modes['sync']['reasoning_reports'] == 0
    assert modes['batch']['responses'] == modes['batch']['total_tokens'] == 0
    assert modes['batch']['reasoning_tokens'] is None


@pytest.mark.parametrize('action', ['sync', 'submit', 'collect'])
def test_openai_requires_a_campaign_budget_before_network_or_local_changes(campaign, action, tmp_path):
    paths, managed = campaign
    path = paths[0 if action == 'sync' else 2]
    calls, client = batch_server(path)
    with client:
        if action == 'collect':
            submit_batch(path, budget=managed, api_key='test', http=client)
            calls.clear()
        saved = path.read_bytes()
        budget = UsageBudget(tmp_path / 'new-ledger.sqlite', '6')
        dispatch = dict(sync=run_sync, submit=submit_batch, collect=collect_batch)[action]
        with pytest.raises(ValueError, match='campaign'):
            dispatch(path, budget=budget, api_key='test', http=client)
        assert not calls and not budget.path.exists()
        assert path.read_bytes() == saved


@pytest.mark.parametrize('change', ['remote', 'upload', 'creation', 'entire_submission'])
def test_cannot_charge_or_release_another_repeats_batch(campaign, change):
    paths, budget = campaign
    calls, client = batch_server(paths[2], issue='invalid_input')
    _, other = batch_server(paths[3])
    with client, other:
        submit_batch(paths[2], budget=budget, api_key='test', http=client)
        submit_batch(paths[3], budget=budget, api_key='test', http=other)
        first, second = [json.loads(path.read_text()) for path in paths[2:]]
        new = second['submission']
        for key in ('input_file_id', 'receipt', 'remote_id'):
            new[key] = first['submission'][key]
        if change != 'remote':
            new['upload'] = first['submission']['upload']
        if change in ('creation', 'entire_submission'):
            second['submission'] = first['submission']
            if change == 'entire_submission':
                for doc, attempt in second['attempts'].items():
                    attempt['custom_id'] = first['attempts'][doc]['custom_id']
        paths[3].write_text(json.dumps(second))
        with pytest.raises(ValueError, match='batch|reservation'):
            collect_batch(paths[3], budget=budget, api_key='test', http=client)
        assert calls == ['/v1/files', '/v1/batches']
        assert [row[1:] for row in ledger(budget)] == [('reserved', 104488)] * 4


@pytest.mark.parametrize('issue', ['counts', 'bad_expiry', 'ambiguous_count', 'missing', 'both',
                                   'swapped_files', 'cancelled', 'duplicate_body', 'model', 'aggregate_total',
                                   'aggregate_cached', 'aggregate_type', 'aggregate_reasoning', 'aggregate_incomplete'])
def test_terminal_receipts_have_to_reconcile_before_any_settlement(campaign, issue):
    paths, budget = campaign
    path = paths[2]
    _, client = batch_server(path, issue=issue)
    with client:
        options = dict(budget=budget, http=client, api_key='test')
        submit_batch(path, **options)
        with pytest.raises(ValueError):
            collect_batch(path, **options)
        with pytest.raises(ValueError, match='already'):
            submit_batch(path, **options)
    assert [row[1:] for row in ledger(budget)] == [('reserved', 104488)] * 2
    trial = json.loads(path.read_text())
    assert trial['submission']['state'] == 'unverified'
    assert all(a['state'] == 'failed' and 'reserved' in a['reason'] and 'charged_microdollars' not in a
               for a in trial['attempts'].values())


def test_terminal_model_and_token_counts_can_confirm_the_individual_batch_results(campaign):
    paths, budget = campaign
    path = paths[2]
    _, client = batch_server(path, issue='aggregate')
    with client:
        options = dict(budget=budget, http=client, api_key='test')
        submit_batch(path, **options)
        collect_batch(path, **options)
    assert [row[1:] for row in ledger(budget)] == [('reported', 6)] * 2


def test_reconcile_charged_tokens_including_nonscorable_attempts(campaign, tmp_path):
    paths, budget = campaign
    def sync(request):
        raw = response()
        raw['status'] = 'incomplete'
        return httpx.Response(200, json=raw)
    with httpx.Client(transport=httpx.MockTransport(sync)) as http:
        run_sync(paths[0], budget=budget, http=http, api_key='test', limit=1)
    summary = summarize_candidate_campaign(tmp_path)
    assert summary['unique_response_ids'] == summary['tokens_by_mode']['sync']['responses'] == 0
    assert summary['prompt_only']['total']['charged_microdollars'] == 11
    assert summary['billed_tokens_by_mode']['batch']['responses'] == 0
    assert summary['billed_tokens_by_mode']['sync'] == dict(
        responses=1, input_tokens=51, output_tokens=10, reasoning_tokens=7, total_tokens=61,
        cached_tokens=0, cache_write_tokens=0, reasoning_reports=1,
    )
    trial = json.loads(paths[0].read_text())
    trial['attempts']['a']['usage']['input_tokens'] = 100
    paths[0].write_text(json.dumps(trial))
    with pytest.raises(ValueError, match='usage'):
        summarize_candidate_campaign(tmp_path)
    # Removing both copied fields must not erase the billed incomplete response.
    for field in ('usage', 'charged_microdollars'):
        del trial['attempts']['a'][field]
    paths[0].write_text(json.dumps(trial))
    with pytest.raises(ValueError, match='usage'):
        summarize_candidate_campaign(tmp_path)


def test_failed_response_with_unverifiable_usage_stays_visible_and_reserved(campaign, tmp_path):
    paths, budget = campaign
    raw = response()
    raw['usage']['input_tokens'] = True
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=raw))) as http:
        run_sync(paths[0], budget=budget, http=http, api_key='test', limit=1)
    summary = summarize_candidate_campaign(tmp_path)
    assert summary['prompt_only']['total']['states']['failed'] == 1
    assert summary['billed_tokens_by_mode']['sync']['responses'] == 0
    assert ledger(budget)[0][1:] == ('reserved', 208976)


def test_review_required_preserves_execution_and_receipts_without_scoring(campaign, tmp_path, monkeypatch):
    from toronto_bids.qualification import QualificationEvidenceError
    from toronto_bids.qualification_receipts import public_receipts, replay

    def unavailable(*args):
        raise QualificationEvidenceError('source changed')

    monkeypatch.setattr('toronto_bids.qualification.relationships', unavailable)
    paths, budget = campaign
    ids = iter('1234')
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=response(next(ids))))) as http:
        for path in paths[:2]:
            run_sync(path, budget=budget, http=http, api_key='test')
    for path in paths[2:]:
        _, client = batch_server(path)
        with client:
            submit_batch(path, budget=budget, http=client, api_key='test')
            collect_batch(path, budget=budget, http=client, api_key='test')
    summary = summarize_candidate_campaign(tmp_path)
    assert summary['unique_response_ids'] == 8
    assert summary['prompt_only']['total']['states'] == {'source_review_required': 8}
    assert summary['prompt_only']['total']['exact_documents'] == 0
    assert not summary['production_qualified']
    assert summary['tokens_by_mode'] == summary['billed_tokens_by_mode']
    assert summary['tokens_by_mode']['batch']['responses'] == 4
    assert all(d['covered'] and not d['relationship_evaluation_complete'] for d in summary['comparisons']['ep'])
    rebuilt, _ = replay(tmp_path / 'cohort.json', public_receipts(tmp_path))
    assert rebuilt == summary
    trial = json.loads(paths[0].read_text())
    trial['attempts']['a']['provenance']['response_id'] = 'other'
    paths[0].write_text(json.dumps(trial))
    with pytest.raises(ValueError, match='provenance'):
        public_receipts(tmp_path)


@pytest.fixture
def unavailable_batch(campaign, tmp_path):
    paths, budget = campaign
    ids = iter("1234")
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=response(next(ids))))) as http:
        for path in paths[:2]:
            run_sync(path, budget=budget, api_key='test', http=http)
    for path in paths[2:]:
        _, client = batch_server(path, issue='aggregate')
        with client:
            submit_batch(path, budget=budget, api_key='test', http=client)
            if path == paths[2]:
                collect_batch(path, budget=budget, api_key='test', http=client)
    first, retry = [json.loads(path.read_text())['submission'] for path in paths[2:]]
    terminal = dict(first['last_status'], id=retry['remote_id'], input_file_id=retry['input_file_id'],
                    output_file_id='file-unavailable')
    return paths, budget, dict(terminal=terminal, result_http_status=404)


def test_public_replay_preserves_unavailable_batch_coverage_and_aggregate_usage(tmp_path, unavailable_batch):
    from toronto_bids.qualification_receipts import public_receipts, replay

    paths, budget, receipt = unavailable_batch
    before = [path.read_bytes() for path in paths]
    with pytest.raises(ValueError, match='incomplete'):
        public_receipts(tmp_path)
    projected = public_receipts(tmp_path, unavailable_batch=receipt)
    assert len(projected['responses']) == 6
    assert projected['planned_requests'] == 8
    assert projected['unavailable_batch'] == dict(
        repeat=2, result_http_status=404, request_counts=dict(total=2, completed=2, failed=0),
        usage=receipt['terminal']['usage'],
    )
    encoded = json.dumps(projected)
    assert 'file-unavailable' not in encoded and 'batch_test' not in encoded
    summary, report = replay(tmp_path / 'cohort.json', projected)
    assert summary['unavailable_batch'] == projected['unavailable_batch']
    assert summary['unique_response_ids'] == 6 and not summary['production_qualified']
    lost = report['runs'][-1]['documents']
    assert all(row['state'] == 'pending' and 'metrics' not in row for row in lost)
    assert summary['usage']['attempts_without_charge'] == 2
    assert summary['usage']['known_charged_microdollars'] == 56
    assert all(not item['covered'] for item in summary['comparisons']['ep'])
    assert [path.read_bytes() for path in paths] == before
    assert ledger(budget)[-2:] == [('gpt-6-luna', 'reserved', 104488)] * 2

    projected['unavailable_batch']['repeat'] = True
    projected['unavailable_batch_sha256'] = identity(projected['unavailable_batch'])
    with pytest.raises(ValueError):
        replay(tmp_path / 'cohort.json', projected)


@pytest.mark.parametrize('change', ['source', 'output', 'incomplete', 'totals', 'reasoning', 'status', 'http'])
def test_public_replay_requires_matching_terminal_metadata_for_unavailable_batch(tmp_path, unavailable_batch, change):
    from toronto_bids.qualification_receipts import public_receipts

    _, _, receipt = unavailable_batch
    terminal = receipt['terminal']
    if change == 'source':
        terminal['input_file_id'] = 'file-unrelated'
    elif change == 'output':
        terminal['output_file_id'] = 'file-output'
    elif change == 'incomplete':
        terminal['request_counts'].update(completed=1, failed=1)
    elif change == 'totals':
        terminal['usage']['total_tokens'] = True
    elif change == 'reasoning':
        terminal['usage']['output_tokens_details']['reasoning_tokens'] = 29
    elif change == 'status':
        terminal['status'] = 'in_progress'
    else:
        receipt['result_http_status'] = 403
    with pytest.raises(ValueError):
        public_receipts(tmp_path, unavailable_batch=receipt)


@pytest.mark.parametrize('change', ['input', 'request_digest', 'document_digest', 'selection'])
def test_unavailable_batch_must_still_bind_the_frozen_request(tmp_path, unavailable_batch, change):
    from toronto_bids.qualification_receipts import public_receipts

    paths, _, receipt = unavailable_batch
    batch = paths[-1]
    trial = json.loads(batch.read_text())
    p = trial['attempts']['a']['provenance']
    if change == 'input':
        p['request']['input'] = 'A different document'
    elif change == 'request_digest':
        del p['request_sha256']
    elif change == 'document_digest':
        p['document_sha256'] = '0' * 64
    else:
        locked = batch.with_name(trial['campaign'] + '.cohort')
        locked.write_text('{}')
    batch.write_text(json.dumps(trial))
    with pytest.raises(ValueError):
        public_receipts(tmp_path, unavailable_batch=receipt)

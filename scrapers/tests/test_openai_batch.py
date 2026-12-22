"""Provider isolation, billing and receipt checks for opt-in OpenAI batches."""

import json
import sqlite3
from types import SimpleNamespace

import httpx
import pytest

from toronto_bids import batch_extraction as batch, cli, config, extraction
from toronto_bids.extract import EXTRACTION_SCHEMA, EXTRACTOR_VERSION, ExtractionClient, build_prompt
from toronto_bids.store import db


@pytest.fixture(autouse=True)
def offline(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    monkeypatch.setenv('OPENAI_API_KEY', 'test-openai')
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'test-anthropic')
    monkeypatch.setenv('TB_LLM_PROVIDER', 'openai')
    monkeypatch.setenv('TB_LLM_MONTHLY_USD', '6')
    monkeypatch.delenv('TB_OPENAI_MODE', raising=False)
    monkeypatch.setattr(httpx, 'post', lambda *a, **k: pytest.fail('unexpected paid request'))
    monkeypatch.setattr(httpx, 'get', lambda *a, **k: pytest.fail('unexpected network request'))


def test_explicit_batch_rejects_unsupported_provider_before_opening_database(monkeypatch):
    monkeypatch.setenv('TB_LLM_PROVIDER', 'openrouter')
    monkeypatch.setattr(cli, '_open_db', lambda: pytest.fail('opened archive'))
    assert cli.main(['extract', '--batch', '--corpus', 'award_summary']) == 1
    assert cli.main(['extraction-batches', 'refresh', '--manifest', 'unused']) == 1


def test_failed_extraction_cannot_submit_an_unrelated_queue(monkeypatch):
    monkeypatch.setattr(cli, '_open_db', lambda: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(extraction, 'extract_corpus', lambda *a, **k: {'errors': 1, 'pending': 0})
    monkeypatch.setattr(batch.BatchQueue, 'submit', lambda *a, **k: pytest.fail('submitted'))
    assert cli.main(['extract', '--batch', '--corpus', 'award_summary']) == 1


def test_default_sync_mode_ignores_legacy_batch_controls(monkeypatch):
    monkeypatch.setenv('TB_CLAUDE_MODE', 'batch')
    with batch.nightly_batching():
        assert not batch.batching_enabled()
    monkeypatch.setenv('TB_OPENAI_MODE', 'batch')
    with batch.nightly_batching():
        assert batch.batching_enabled()
        with pytest.raises(batch.ExtractionPending):
            ExtractionClient().extract_document('digest', ['public report'])
    assert not batch.batching_enabled()


def test_status_and_hourly_collection_leave_legacy_jobs_untouched(conn, tmp_path, monkeypatch, capsys):
    from toronto_bids.claude import ClaudeExtractionClient

    monkeypatch.setenv('TB_LLM_PROVIDER', 'anthropic')
    legacy = batch.BatchQueue()
    with pytest.raises(batch.ExtractionPending):
        legacy.document('old', EXTRACTOR_VERSION, [ClaudeExtractionClient().request_body('legacy')])
    before = legacy.status()
    monkeypatch.setenv('TB_LLM_PROVIDER', 'openai')
    assert cli.main(['extraction-batches', 'status']) == 0
    assert json.loads(capsys.readouterr().out)['jobs'] == {}
    monkeypatch.setattr(cli, '_open_db', lambda: conn)
    assert cli.main(['extraction-batches', 'refresh', '--manifest', str(tmp_path / 'handoff')]) == 0
    assert legacy.status() == before
    assert not (tmp_path / 'handoff').exists()


class API:
    """Public Responses and Batch protocol, without provider access."""

    def __init__(self):
        self.calls = []
        self.rows = []
        self.status = 'in_progress'
        self.change = None

    def _request(self, url, headers, method):
        assert headers == {'Authorization': 'Bearer test-openai'}
        assert url.startswith('https://api.openai.com/v1/')
        self.calls.append((method, url.split('/v1/')[1]))
        return httpx.Request(method, url)

    def _receipt(self):
        return dict(id='batch_example', input_file_id='file-source', endpoint='/v1/responses',
                    status=self.status, output_file_id='file-output', error_file_id=None)

    def post(self, url, *, headers, timeout, **kwargs):
        request = self._request(url, headers, 'POST')
        if url.endswith('/files'):
            assert kwargs['data']['purpose'] == 'batch'
            self.rows = [json.loads(line) for line in kwargs['files']['file'][1].splitlines()]
            return httpx.Response(200, request=request, json={'id': 'file-source', 'purpose': 'batch'})
        assert url.endswith('/batches')
        assert kwargs['json']['input_file_id'] == 'file-source'
        assert kwargs['json']['endpoint'] == '/v1/responses'
        if self.change == 'lost':
            raise httpx.ReadTimeout('unknown outcome', request=request)
        return httpx.Response(200, request=request, json=self._receipt())

    def get(self, url, *, headers, timeout):
        request = self._request(url, headers, 'GET')
        if url.endswith('/batches/batch_example'):
            receipt = self._receipt()
            if self.change == 'file':
                receipt['input_file_id'] = 'file-wrong'
            if self.change == 'duplicate_output':
                return httpx.Response(200, request=request,
                                      text='{"output_file_id":"file-untrusted",' + json.dumps(receipt)[1:])
            return httpx.Response(200, request=request, json=receipt)
        assert url.endswith('/files/file-output/content')
        lines = []
        for i, row in enumerate(self.rows):
            contract = dict(reference=str(i), solicitation_type='unknown', title='report', buyer=None,
                            posted_date=None, closed_date=None, documents_taken=None, declared_submissions=None,
                            declared_compliant=None, stage='single_stage', prequalified=[], invited_to_tender=[],
                            bids=[], awards=[], funding_source=None, decision_date=None, decision_body=None)
            text = json.dumps({'contracts': [contract]})
            raw = dict(id='resp_' + str(i), model='gpt-6-luna', status='completed', service_tier='default',
                       reasoning=row['body']['reasoning'],
                       usage=dict(input_tokens=51, output_tokens=10, input_tokens_details=dict(cached_tokens=0, cache_write_tokens=0),
                                  total_tokens=61),
                       output=[dict(type='message', role='assistant', status='completed',
                                    content=[dict(type='output_text', text=text)])])
            if not i and self.change == 'effort':
                raw['reasoning'] = {'effort': 'low'}
            if not i and self.change == 'missing_effort':
                raw.pop('reasoning')
            if not i and self.change == 'ambiguous_text':
                raw['output'][0]['content'][0]['text'] = '{"contracts":[{}],' + text[1:]
            if not i and self.change == 'empty':
                raw['output'][0]['content'][0]['text'] = '{"contracts":[{}]}'
            if not i and self.change == 'invalid_enum':
                obj = json.loads(text)
                obj['contracts'][0]['stage'] = 'invented'
                raw['output'][0]['content'][0]['text'] = json.dumps(obj)
            if not i and self.change == 'inconsistent_writes':
                raw['usage']['input_tokens_details']['cache_write_tokens_details'] = {
                    'ttl_30m_tokens': 99, 'ttl_12h_tokens': 0,
                }
            if not i and self.change == 'unreported_writes':
                raw['usage']['input_tokens_details'].pop('cache_write_tokens', None)
            if not i and self.change == 'pending':
                raw['status'] = 'in_progress'
            if not i and self.change == 'accounting':
                raw['usage']['output_tokens_details'] = []
            if not i and self.change == 'bad_id':
                raw['id'] = ['invalid']
            if not i and self.change == 'truncated':
                raw['status'] = 'incomplete'
            if not i and self.change == 'usage':
                raw['usage']['input_tokens'] = -1
            lines.append(dict(custom_id=row['custom_id'], error=None, response=dict(status_code=200, body=raw)))
        if self.change == 'duplicate':
            lines[0] = lines[-1]
        if self.change == 'foreign':
            lines[0]['custom_id'] = 'unrelated'
        if self.change == 'unknown':
            lines[0].update(response=None, error=dict(code='server_error'))
        text = '\n'.join(json.dumps(r) for r in reversed(lines))
        if self.change == 'ambiguous_id':
            text = text.replace('{"custom_id":', '{"custom_id":"other","custom_id":', 1)
        if self.change == 'unicode':
            text = text.replace('"resp_0"', '"resp_0", "metadata": {"label":"one\u2028two\u2029three\u0085"}')
        return httpx.Response(200, text=text, request=request)


def charges(queue):
    with sqlite3.connect(queue.path) as conn:
        return conn.execute('SELECT status,charged_microdollars FROM request ORDER BY id').fetchall()


@pytest.fixture
def queued():
    api = API()
    with batch.nightly_batching(enabled=True):
        with pytest.raises(batch.ExtractionPending):
            ExtractionClient().extract_document('my-pdf', ['first chunk', 'second chunk'])
    queue = batch.BatchQueue(http=api)
    assert queue.status()['jobs'] == {'queued': 2}
    assert charges(queue) == []
    return queue, api


def test_restart_pending_and_ordered_import_use_only_openai(queued, conn, monkeypatch):
    queue, api = queued
    assert queue.submit()['submitted'] == 2
    assert api.calls == [('POST', 'files'), ('POST', 'batches')]
    for row, text in zip(api.rows, ['first chunk', 'second chunk']):
        body = row['body']
        assert row['url'] == '/v1/responses' and body['model'] == 'gpt-6-luna'
        assert body['input'] == build_prompt(text)
        assert body['reasoning'] == {'effort': 'high'} and body['store'] is False
        assert body['text']['format']['schema'] == EXTRACTION_SCHEMA
        assert body['text']['format']['strict']
        assert body['service_tier'] == 'default'
    assert charges(queue) == [('reserved', 104488)] * 2
    monkeypatch.setenv('TB_LLM_PROVIDER', 'anthropic')
    assert batch.BatchQueue().status()['jobs'] == {}
    monkeypatch.setenv('TB_LLM_PROVIDER', 'openai')
    restarted = batch.BatchQueue(http=api)
    assert restarted.collect(conn)['cached'] == 0
    assert db.get_extraction(conn, 'my-pdf', EXTRACTOR_VERSION) is None
    assert restarted.submit()['submitted'] == 0
    api.status = 'completed'
    assert restarted.collect(conn)['cached'] == 1
    assert restarted.collect(conn)['cached'] == 0
    data = json.loads(db.get_extraction(conn, 'my-pdf', EXTRACTOR_VERSION))
    assert [c['reference'] for c in data['contracts']] == ['0', '1']
    assert charges(queue) == [('reported', 6)] * 2
    ready = queue.ready_documents()
    assert [doc['sha256'] for doc in ready] == ['my-pdf']
    queue.acknowledge([ready[0]['id']])
    assert queue.ready_documents() == []


@pytest.mark.parametrize('change,expected', [
    ('file', ['reserved', 'reserved']), ('duplicate', ['reserved', 'reserved']),
    ('duplicate_output', ['reserved', 'reserved']),
    ('ambiguous_id', ['reserved', 'reserved']), ('ambiguous_text', ['reported', 'reported']),
    ('effort', ['reported', 'reported']), ('missing_effort', ['reported', 'reported']),
    ('foreign', ['reserved', 'reserved']), ('truncated', ['reported', 'reported']),
    ('usage', ['reserved', 'reported']), ('unknown', ['reserved', 'reported']),
    ('pending', ['reserved', 'reported']), ('bad_id', ['reported', 'reported']), ('accounting', ['reserved', 'reported']),
])
def test_mixed_result_never_admits_a_partial_document(queued, conn, change, expected):
    queue, api = queued
    queue.submit()
    api.status, api.change = 'completed', change
    result = queue.collect(conn)
    assert result['errors'] and not result['cached']
    assert [s for s, _ in charges(queue)] == expected
    assert not queue.ready_documents() and db.get_extraction(conn, 'my-pdf', EXTRACTOR_VERSION) is None


def test_lost_creation_requires_exact_receipt_before_recovery(queued, conn):
    queue, api = queued
    api.change = 'lost'
    with pytest.raises(httpx.ReadTimeout):
        queue.submit()
    api.status = 'completed'
    local = queue.status()['submissions'][0]['id']
    assert queue.submit()['submitted'] == 0
    assert len(api.calls) == 2
    api.change = 'file'
    with pytest.raises(ValueError):
        queue.attach(local, 'batch_example')
    api.change = 'foreign'
    with pytest.raises(ValueError):
        queue.attach(local, 'batch_example')
    api.change = None
    queue.attach(local, 'batch_example')
    assert queue.collect(conn)['cached'] == 1
    assert len([c for c in api.calls if c[0]=='POST']) == 2


@pytest.mark.parametrize('when', ['before', 'after'])
def test_refresh_cannot_attribute_an_independent_cached_answer_to_the_batch(when, queued, conn, tmp_path):
    from toronto_bids.batch_refresh import refresh

    queue, api = queued
    queue.submit()
    api.status = 'completed'
    if when == 'after':
        assert queue.collect(conn)['cached'] == 1
    replacement = '{"contracts": [{"reference": "independent", "bids": []}]}'
    db.mark_extracted(conn, 'my-pdf', EXTRACTOR_VERSION, replacement)
    manifest = tmp_path / 'handoff'
    result = refresh(queue, conn, manifest_path=manifest, export=lambda: pytest.fail('unexpected publication'))
    assert not result['ready_documents'] and not result['ignored_documents']
    assert any('differs' in e for e in result['errors'])
    assert not manifest.exists()
    assert db.get_extraction(conn, 'my-pdf', EXTRACTOR_VERSION) == replacement


@pytest.mark.parametrize('mutate', ['request', 'job', 'reservation'])
def test_receipts_cannot_settle_a_different_request(queued, conn, mutate):
    queue, api = queued
    queue.submit()
    api.status = 'completed'
    with sqlite3.connect(queue.path) as dbops:
        if mutate == 'request':
            dbops.execute("UPDATE openai_batch_job SET body='{}' WHERE rowid=1")
        else:
            manifest = json.loads(dbops.execute('SELECT manifest FROM openai_batch_submission').fetchone()[0])
            left, right = manifest.values()
            left[mutate], right[mutate] = right[mutate], left[mutate]
            if mutate == 'job':
                left['reservation'], right['reservation'] = right['reservation'], left['reservation']
            dbops.execute('UPDATE openai_batch_submission SET manifest=?', (json.dumps(manifest),))
    assert queue.collect(conn)['errors']
    assert not queue.ready_documents()
    assert charges(queue) == [('reserved', 104488)] * 2


def test_refresh_in_sync_mode_cannot_submit_queued_work(queued, conn, tmp_path, monkeypatch):
    from toronto_bids.batch_refresh import refresh

    queue, api = queued
    monkeypatch.setenv('TB_OPENAI_MODE', 'sync')
    result = refresh(queue, conn, manifest_path=tmp_path / 'unused', export=lambda: pytest.fail('unexpected export'))
    assert result['queue']['jobs'] == {'queued': 2}
    assert not api.calls and charges(queue) == []
    monkeypatch.setenv('TB_OPENAI_MODE', 'batch')
    result = refresh(queue, conn, manifest_path=tmp_path / 'unused', export=lambda: pytest.fail('unexpected export'))
    assert result['queue']['jobs'] == {'submitted': 2}
    assert len(api.calls) == 2


def test_explicit_openai_batch_command_never_calls_synchronous_client(monkeypatch):
    api = API()
    monkeypatch.setattr(httpx, 'post', api.post)
    monkeypatch.setattr(cli, '_open_db', lambda: SimpleNamespace(close=lambda: None))

    def extract(_, corpus, *, client, **kwargs):
        assert corpus == 'award_summary'
        with pytest.raises(batch.ExtractionPending):
            client.extract('Public source')
        return {'errors': 0, 'pending': 1}

    monkeypatch.setattr(extraction, 'extract_corpus', extract)
    assert cli.main(['extract', '--batch', '--corpus', 'award_summary', '--limit', '1']) == 2
    assert api.calls == [('POST', 'files'), ('POST', 'batches')]
    assert api.rows[0]['body']['input'] == build_prompt('Public source')


def test_upload_transport_failure_cannot_have_submitted_any_model_request(queued, monkeypatch):
    queue, api = queued

    def fail_upload(url, **kwargs):
        assert url.endswith('/files')
        raise httpx.ReadTimeout('file upload timed out')

    monkeypatch.setattr(api, 'post', fail_upload)
    with pytest.raises(httpx.ReadTimeout):
        queue.submit()
    assert charges(queue) == [('rejected', 0)] * 2
    assert queue.status()['jobs'] == {'failed': 2}
    assert queue.status()['submissions'][0]['status'] == 'rejected'


def test_uncertain_billing_cannot_be_requeued_as_a_confirmed_failure(queued, conn):
    queue, api = queued
    queue.submit()
    api.status, api.change = 'completed', 'unknown'
    result = queue.collect(conn)
    assert result['errors'] and queue.jobs()[0]['status'] == 'uncertain'
    with pytest.raises(ValueError, match='failed'):
        queue.retry(queue.jobs()[0]['id'])
    assert queue.submit()['submitted'] == 0
    assert charges(queue)[0] == ('reserved', 104488)


@pytest.mark.parametrize("change", ["empty", "inconsistent_writes", "invalid_enum", "unreported_writes"])
def test_incomplete_schema_and_unreliable_billing_are_not_publishable(queued, conn, change):
    queue, api = queued
    queue.submit()
    api.status, api.change = 'completed', change
    assert queue.collect(conn)['errors']
    assert not queue.ready_documents()
    assert charges(queue)[0] == (('reserved', 104488) if 'writes' in change else ('reported', 6))


def test_restoring_a_missing_cache_checks_the_persisted_request_again(queued, conn):
    queue, api = queued
    queue.submit()
    api.status = 'completed'
    assert queue.collect(conn)['cached'] == 1
    conn.execute("DELETE FROM extraction_cache")
    conn.commit()
    with sqlite3.connect(queue.path) as dbops:
        dbops.execute("UPDATE openai_batch_job SET body='{}'")
    result = queue.collect(conn)
    assert result['errors'] and not result['cached']
    assert db.get_extraction(conn, 'my-pdf', EXTRACTOR_VERSION) is None
    with batch.nightly_batching(enabled=True), pytest.raises(ValueError, match='request'):
        ExtractionClient().extract_document('my-pdf', ['first chunk', 'second chunk'])


def test_confirmed_input_validation_failure_is_terminal_and_unbilled(queued, conn):
    queue, api = queued
    queue.submit()
    api.status = 'failed'
    api._receipt = _invalid_input
    assert queue.collect(conn)['errors']
    assert queue.status()['jobs'] == {'failed': 2}
    assert charges(queue) == [('rejected', 0)] * 2
    assert not queue.ready_documents()
    queue.retry(queue.jobs()[0]['id'])
    assert queue.status()['jobs'] == {'failed': 1, 'queued': 1}


def test_recover_interrupted_upload_without_resending_a_creation(queued, conn, monkeypatch):
    queue, api = queued

    def interrupted(url, **kwargs):
        assert url.endswith('/files')
        raise KeyboardInterrupt

    monkeypatch.setattr(api, 'post', interrupted)
    with pytest.raises(KeyboardInterrupt):
        queue.submit()
    assert charges(queue) == [('reserved', 104488)] * 2
    assert 'recover-upload' in queue.collect(conn)['errors'][0]
    key = queue.status()['submissions'][0]['id']
    assert cli.main(['extraction-batches', 'recover-upload', key]) == 0
    assert charges(queue) == [('rejected', 0)] * 2
    assert queue.status()['jobs'] == {'failed': 2}
    assert cli.main(['extraction-batches', 'recover-upload', key]) == 1


def test_interrupted_creation_is_never_recoverable_as_an_upload(queued):
    queue, api = queued
    api.change = 'lost'
    with pytest.raises(httpx.ReadTimeout):
        queue.submit()
    key = queue.status()['submissions'][0]['id']
    assert cli.main(['extraction-batches', 'recover-upload', key]) == 1
    assert charges(queue) == [('reserved', 104488)] * 2


def test_stored_result_cannot_be_swapped_after_the_remote_receipt_is_settled(queued, conn):
    queue, api = queued
    queue.submit()
    api.status = 'completed'
    assert queue.collect(conn)['cached'] == 1
    conn.execute("DELETE FROM extraction_cache")
    conn.commit()
    with sqlite3.connect(queue.path) as dbops:
        dbops.execute("UPDATE openai_batch_job SET result=? WHERE rowid=1", ('{"contracts":[]}',))
    assert queue.collect(conn)['errors']
    assert db.get_extraction(conn, 'my-pdf', EXTRACTOR_VERSION) is None


def test_reservation_release_cannot_settle_another_provider_after_a_crash(queued, monkeypatch):
    queue, api = queued
    legacy = queue.budget.reserve("legacy", 400)

    def interrupted(url, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(api, 'post', interrupted)
    with pytest.raises(KeyboardInterrupt):
        queue.submit()
    with sqlite3.connect(queue.path) as dbops:
        dbops.execute("UPDATE openai_batch_job SET reservation=? WHERE rowid=1", (legacy,))
    key = queue.status()['submissions'][0]['id']
    with pytest.raises(ValueError):
        queue.recover_upload(key)
    assert charges(queue) == [('reserved', 400)] + [('reserved', 104488)] * 2


def test_direct_batch_client_respects_selected_provider(monkeypatch):
    monkeypatch.delenv('ANTHROPIC_API_KEY', raising=False)
    body = batch.BatchExtractionClient().request_body('public report')
    assert body['model'] == 'gpt-6-luna' and body['service_tier'] == 'default'


def _invalid_input():
    return dict(id='batch_example', input_file_id='file-source', endpoint='/v1/responses',
                status='failed', in_progress_at=None, output_file_id=None, error_file_id=None,
                request_counts={'completed': 0, 'failed': 0, 'total': 0},
                errors={'data': [{'code': 'invalid_request'}]})


@pytest.mark.parametrize("unclear", ["started", "failed_request", "server", "bool"])
def test_unclear_validation_failure_cannot_release_reservations(queued, conn, unclear):
    queue, api = queued
    queue.submit()
    receipt = _invalid_input()
    if unclear == "started":
        del receipt["in_progress_at"]
    elif unclear == "failed_request":
        receipt["request_counts"].update(failed=1, total=1)
    elif unclear == "server":
        receipt["errors"]["data"][0]["code"] = "server_error"
    elif unclear == "bool":
        receipt["request_counts"]["completed"] = False
    api._receipt = lambda: receipt
    assert queue.collect(conn)['errors']
    assert charges(queue) == [('reserved', 104488)] * 2
    with pytest.raises(ValueError, match='failed'):
        queue.retry(queue.jobs()[0]['id'])


def test_recover_confirmed_input_rejection_after_losing_creation_response(queued, conn):
    queue, api = queued
    api.change = 'lost'
    with pytest.raises(httpx.ReadTimeout):
        queue.submit()
    local = queue.status()['submissions'][0]['id']
    api._receipt = _invalid_input
    api.change = 'file'
    with pytest.raises(ValueError):
        queue.attach(local, 'batch_example')
    assert charges(queue) == [('reserved', 104488)] * 2
    api.change = None
    queue.attach(local, 'batch_example')
    assert queue.status()['jobs'] == {'failed': 2}
    assert charges(queue) == [('rejected', 0)] * 2
    with sqlite3.connect(queue.path) as ops:
        key, raw = ops.execute("SELECT remote_id, receipt FROM openai_batch_submission").fetchone()
        assert key == "batch_example" and json.loads(raw)["batch"] == _invalid_input()
    with pytest.raises(ValueError):
        queue.attach(local, 'batch_example')
    assert not queue.collect(conn)['cached']


def test_result_hash_cannot_travel_with_a_different_job(queued, conn):
    queue, api = queued
    queue.submit()
    api.status = 'completed'
    assert queue.collect(conn)['cached'] == 1
    conn.execute("DELETE FROM extraction_cache")
    conn.commit()
    with sqlite3.connect(queue.path) as ops:
        ops.execute("""UPDATE openai_batch_job SET (result, result_sha256)=
                       (SELECT result, result_sha256 FROM openai_batch_job WHERE rowid=2)
                       WHERE rowid=1""")
    assert queue.collect(conn)['errors']
    assert db.get_extraction(conn, 'my-pdf', EXTRACTOR_VERSION) is None


def test_jsonl_records_allow_unicode_line_separators_in_strings(queued, conn):
    queue, api = queued
    queue.submit()
    api.status, api.change = 'completed', 'unicode'
    assert queue.collect(conn)['cached'] == 1
    assert charges(queue) == [('reported', 6)] * 2
    saved = json.loads(db.get_extraction(conn, 'my-pdf', EXTRACTOR_VERSION))
    assert [c['reference'] for c in saved['contracts']] == ['0', '1']

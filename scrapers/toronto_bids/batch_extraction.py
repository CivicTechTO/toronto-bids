"""Provider-specific extraction queues and a shared billing ledger in llm-usage.sqlite."""

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import hashlib
import json
import os
import re
import sqlite3
import uuid

import httpx

from toronto_bids import openai_responses
from toronto_bids.claude import ClaudeExtractionClient, _charge, api_headers, parse_response, request_allowance
from toronto_bids.extract import EXTRACTOR_VERSION, validate_extraction
from toronto_bids.llm_budget import BudgetExceeded, UsageBudget
from toronto_bids.store.db import get_extraction, is_extracted

_MODE = ContextVar('batch_extraction_mode', default=False)
_PENDING = ContextVar('batch_extraction_pending', default=0)
_API = 'https://api.anthropic.com/v1/messages/batches'
_MAX_BYTES = 64 * 1024 * 1024


class _InvalidBatchFile(ValueError):
    """The provider confirmed input validation failed before any execution."""


class ExtractionPending(Exception):
    """Raised when document extraction is queued or in-flight rather than complete."""


def pending_events():
    return _PENDING.get()


def note_pending():
    _PENDING.set(_PENDING.get() + 1)


def batching_enabled():
    return _MODE.get()


def configured_batching():
    provider = os.environ.get('TB_LLM_PROVIDER', 'openai')
    if provider == 'openrouter':
        return False
    if provider == 'openai':
        key, default = 'TB_OPENAI_MODE', 'sync'
    elif provider == 'anthropic':
        key, default = 'TB_CLAUDE_MODE', 'batch'
    else:
        raise ValueError(f'Unknown TB_LLM_PROVIDER: {provider}')
    mode = os.environ.get(key, default)
    if mode not in ('batch', 'sync'):
        raise ValueError(f'{key} must be batch or sync')
    return mode == 'batch'


@contextmanager
def nightly_batching(enabled=None):
    if enabled is None:
        enabled = configured_batching()
    token = _MODE.set(enabled)
    pending = _PENDING.set(0)
    try:
        yield
    finally:
        _MODE.reset(token)
        _PENDING.reset(pending)


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _request_json(body):
    # Preserve schema property order (do not sort_keys); it affects constrained generation and job identity.
    return json.dumps(body, ensure_ascii=False, separators=(',', ':'))


def _job_key(version, body):
    return _sha(_json([version, _request_json(body)]))


def _sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _document_keys(doc):
    """Only the ordered jobs that produced this exact document are eligible."""
    try:
        keys = json.loads(doc['jobs'])
    except (TypeError, ValueError):
        return None
    if not isinstance(keys, list) or not keys or not all(isinstance(k, str) for k in keys):
        return None
    expected = _sha(_json([doc['sha256'], doc['version'], keys]))
    return keys if expected == doc['id'] else None


def _remote_id(value):
    if not isinstance(value, str) or not re.fullmatch(r'msgbatch_[A-Za-z0-9_-]{1,200}', value):
        raise ValueError('Invalid Claude message batch ID')
    return value


_CREDIT_EXHAUSTED_RE = re.compile(
    r'credit\s+balance\s+is\s+too\s+low'
    r'|insufficient\s+(?:api\s+)?credits?'
    r'|out\s+of\s+(?:api\s+)?credits?'
    r'|(?:api\s+)?credits?\s+(?:are\s+|have\s+been\s+)?exhausted',
    re.I,
)


def _credit_rejection_message(exc):
    """Return the billing message when an HTTP rejection confirms exhausted API credits, else None."""
    if not isinstance(exc, httpx.HTTPStatusError):
        return None
    status = exc.response.status_code
    if status not in (400, 402, 403):
        return None
    try:
        payload = exc.response.json()
    except (ValueError, TypeError):
        payload = None
    err = payload.get('error') if isinstance(payload, dict) and isinstance(payload.get('error'), dict) else None
    err_type = str(err.get('type') or '').strip().lower() if err else ''
    err_msg = str(err.get('message') or '').strip() if err else ''
    if status == 402:
        return err_msg or 'Payment required'
    if isinstance(payload, dict) and payload.get('type') == 'error' and err is not None:
        if err_type == 'billing_error' or _CREDIT_EXHAUSTED_RE.search(err_msg):
            return err_msg or err_type
    return None


def _verify_openai_body(body):
    from toronto_bids.extract import EXTRACTION_SCHEMA, build_prompt

    prefix = build_prompt('')
    try:
        expected = openai_responses.request_body(body['input'].removeprefix(prefix), prefix=prefix,
                                                schema=EXTRACTION_SCHEMA, model=body['model'],
                                                effort=body['reasoning']['effort'])
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError('Malformed OpenAI batch request') from exc
    if _request_json(expected) != _request_json(body):
        raise ValueError('Unreviewed OpenAI batch request')


def _batch_provider(provider):
    if provider is None:
        provider = os.environ.get('TB_LLM_PROVIDER', 'openai')
    if provider not in ('openai', 'anthropic'):
        raise ValueError(f'Batch extraction unsupported for TB_LLM_PROVIDER={provider}')
    return provider


class BatchQueue:
    def __init__(self, path=None, *, budget=None, http=None, api_key=None, provider=None):
        from toronto_bids.config import DATA_DIR
        self.provider = _batch_provider(provider)
        # Keep old collectors and restores isolated. Never interpolate user input into SQL.
        prefix = 'openai_batch_' if self.provider == 'openai' else 'batch_'
        self._job, self._document, self._submission = prefix + 'job', prefix + 'document', prefix + 'submission'
        default_limit = '100' if self.provider == 'openai' else '20'
        self.budget = budget or UsageBudget(path or DATA_DIR / 'llm-usage.sqlite',
                                            os.environ.get('TB_LLM_MONTHLY_USD', default_limit))
        self.path = self.budget.path
        self.http = http or httpx
        self.api_key = api_key

    def _connect(self):
        conn = self.budget._connect()
        conn.row_factory = sqlite3.Row
        conn.executescript(f'''
            CREATE TABLE IF NOT EXISTS {self._job} (
                id TEXT PRIMARY KEY, version TEXT NOT NULL, body TEXT NOT NULL,
                status TEXT NOT NULL, submission TEXT, reservation INTEGER,
                result TEXT, error TEXT
            );
            CREATE TABLE IF NOT EXISTS {self._document} (
                id TEXT PRIMARY KEY, sha256 TEXT NOT NULL, version TEXT NOT NULL,
                jobs TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'waiting', source TEXT NOT NULL DEFAULT 'unspecified'
            );
            CREATE TABLE IF NOT EXISTS {self._submission} (
                id TEXT PRIMARY KEY, remote_id TEXT UNIQUE, status TEXT NOT NULL,
                created_at TEXT NOT NULL, manifest TEXT NOT NULL, receipt TEXT, error TEXT
            );
        ''')
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            if 'source' not in {r[1] for r in conn.execute(f'PRAGMA table_info({self._document})')}:
                conn.execute(f"ALTER TABLE {self._document} ADD COLUMN source TEXT NOT NULL DEFAULT 'unspecified'")
            if self.provider == 'openai':
                columns = {r[1] for r in conn.execute(f'PRAGMA table_info({self._job})')}
                if 'result_sha256' not in columns:
                    conn.execute(f"ALTER TABLE {self._job} ADD COLUMN result_sha256 TEXT")
                columns = {r[1] for r in conn.execute(f'PRAGMA table_info({self._submission})')}
                if 'input_file_id' not in columns:
                    conn.execute(f"ALTER TABLE {self._submission} ADD COLUMN input_file_id TEXT")
        return conn

    def has_work(self):
        if not self.path.exists():
            return False
        with sqlite3.connect(self.path) as conn:
            if not conn.execute(f"SELECT 1 FROM sqlite_master WHERE name='{self._job}'").fetchone():
                return False
            return bool(conn.execute(f"SELECT 1 FROM {self._document} WHERE status='waiting' LIMIT 1").fetchone()
                        or conn.execute(f"SELECT 1 FROM {self._job} WHERE status IN ('submitting','submitted') LIMIT 1").fetchone())

    def status(self):
        if not self.path.exists():
            return {'jobs': {}, 'documents': {}, 'submissions': []}
        conn = self._connect()
        try:
            return {
                'jobs': dict(conn.execute(f'SELECT status,COUNT(*) FROM {self._job} GROUP BY status').fetchall()),
                'documents': dict(conn.execute(f'SELECT status,COUNT(*) FROM {self._document} GROUP BY status').fetchall()),
                'submissions': [dict(r) for r in conn.execute(
                    f'SELECT id,remote_id,status,created_at,error FROM {self._submission} ORDER BY created_at')],
            }
        finally:
            conn.close()

    def document(self, sha256, version, bodies, *, source='unspecified'):
        """Queue all document chunks atomically, or return the merged validated result if ready."""
        if not bodies:
            raise ValueError('A batch document must contain at least one chunk')
        keys = [_job_key(version, body) for body in bodies]
        manifest = _sha(_json([sha256, version, keys]))
        conn = self._connect()
        try:
            with conn:
                conn.execute('BEGIN IMMEDIATE')
                for key, body in zip(keys, bodies):
                    conn.execute(f'INSERT OR IGNORE INTO {self._job} (id,version,body,status) VALUES (?,?,?,\'queued\')',
                                 (key, version, _request_json(body)))
                conn.execute(f'INSERT OR IGNORE INTO {self._document} (id,sha256,version,jobs,source) VALUES (?,?,?,?,?)',
                             (manifest, sha256, version, _json(keys), source))
            rows = self._ordered_jobs(conn, keys, version)
            if any(r['status'] == 'uncertain' for r in rows):
                raise ValueError('Batch extraction requires billing and receipt review')
            errors = [r['error'] for r in rows if r['status'] == 'failed']
            if errors:
                raise ValueError('Batch extraction failed; inspect extraction-batches status and retry: ' + '; '.join(errors))
            if all(r['status'] == 'ready' for r in rows):
                return self._merge(rows)
            _PENDING.set(_PENDING.get() + 1)
            raise ExtractionPending(f'Extraction queued in {self.provider} batch; prior archive facts retained')
        finally:
            conn.close()

    @staticmethod
    def _merge(rows):
        from toronto_bids.extraction import check_declared_counts, dedup_contracts
        results = [validate_extraction(json.loads(r['result'])) for r in rows]
        result = results[0] if len(results) == 1 else {
            'contracts': dedup_contracts([c for r in results for c in r['contracts']])}
        flags = check_declared_counts(result)
        if flags:
            result['_flags'] = flags
        return result

    def _get(self, suffix):
        if self.provider != 'anthropic':
            raise ValueError('Claude receipts require the Anthropic queue')
        response = self.http.get(_API + suffix, headers=api_headers(self.api_key), timeout=120)
        response.raise_for_status()
        return response

    def submit(self, *, limit=100):
        if not 1 <= limit <= 100:
            raise ValueError('Batch submission limit must be between 1 and 100')
        openai = self.provider == 'openai'
        headers = openai_responses.api_headers(self.api_key) if openai else api_headers(self.api_key)
        conn = self._connect()
        local_id = uuid.uuid4().hex
        requests, manifest, size = [], {}, 0
        budget_error = None
        try:
            with conn:
                conn.execute('BEGIN IMMEDIATE')
                conn.execute(f"UPDATE {self._job} SET status='stale',error='Prompt version changed before submission' WHERE status='queued' AND version!=?", (EXTRACTOR_VERSION,))
                for row in conn.execute(f"SELECT * FROM {self._job} WHERE status='queued' ORDER BY rowid LIMIT ?", (limit,)).fetchall():
                    body = json.loads(row['body'])
                    if _job_key(row['version'], body) != row['id']:
                        raise ValueError('Queued request hash mismatch')
                    if len(row['body'].encode()) > _MAX_BYTES:
                        raise ValueError('One queued request exceeds the 64 MiB submission limit')
                    if size + len(row['body'].encode()) > _MAX_BYTES:
                        break
                    try:
                        if openai:
                            _verify_openai_body(body)
                            allowance = openai_responses.allowance(batch=True)
                        else:
                            allowance = request_allowance(body, batch=True)
                        reservation = self.budget.reserve(body['model'], allowance, conn=conn)
                    except BudgetExceeded as exc:
                        budget_error = str(exc)
                        break
                    custom_id = _sha(local_id + row['id'])
                    requests.append({'custom_id': custom_id, 'params': body})
                    manifest[custom_id] = {'job': row['id'], 'reservation': reservation}
                    size += len(row['body'].encode())
                    conn.execute(f"UPDATE {self._job} SET status='submitting',submission=?,reservation=? WHERE id=?",
                                 (local_id, reservation, row['id']))
                if requests:
                    state = 'uploading' if openai else 'submitting'
                    conn.execute(f'INSERT INTO {self._submission} (id,status,created_at,manifest) VALUES (?,?,?,?)',
                                 (local_id, state, datetime.now(timezone.utc).isoformat(), _json(manifest)))
            if not requests:
                if budget_error:
                    raise BudgetExceeded(budget_error)
                return {'submitted': 0}
            # Store the input receipt before creation so a lost response can be recovered.
            creating = False
            try:
                if openai:
                    upload = openai_responses.upload(self.http, headers, requests)
                    with conn:
                        cursor = conn.execute(
                            f"UPDATE {self._submission} SET input_file_id=?, status='submitting' "
                            "WHERE id=? AND status='uploading'", (upload['id'], local_id))
                        if cursor.rowcount != 1:
                            raise ValueError('Input upload already recovered')
                    creating = True
                    remote = openai_responses.create_batch(self.http, headers, upload['id'])['id']
                else:
                    response = self.http.post(_API, json={'requests': requests}, headers=headers, timeout=120)
                    response.raise_for_status()
                    remote = _remote_id(response.json().get('id'))
            except Exception as exc:
                # Upload by itself cannot enqueue a model request.
                rejected = ((openai and not creating) or
                            (isinstance(exc, httpx.HTTPStatusError) and
                             exc.response.status_code in (400, 401, 402, 403, 404, 413, 422, 429)))
                credit_error = _credit_rejection_message(exc) if rejected and not openai else None
                error_detail = (
                    f'Claude API billing rejection (HTTP {exc.response.status_code}): {credit_error}'
                    if credit_error else str(exc)
                )
                with conn:
                    conn.execute('BEGIN IMMEDIATE')
                    cursor = conn.execute(
                        f"UPDATE {self._submission} SET status=?,error=? WHERE id=? AND status IN ('uploading','submitting')",
                        ('rejected' if rejected else 'uncertain', error_detail, local_id))
                    if cursor.rowcount != 1:
                        raise
                    for item in manifest.values():
                        if credit_error:
                            conn.execute(
                                f"UPDATE {self._job} SET status='queued',submission=NULL,reservation=NULL,error=NULL WHERE id=?",
                                (item['job'],),
                            )
                        else:
                            conn.execute(f'UPDATE {self._job} SET status=?,error=? WHERE id=?',
                                         ('failed' if rejected else 'submitting', error_detail, item['job']))
                        if rejected:
                            self.budget.settle(item['reservation'], 0, 'rejected', conn=conn)
                if credit_error:
                    raise httpx.HTTPStatusError(
                        error_detail, request=exc.request, response=exc.response,
                    ) from exc
                raise
            with conn:
                conn.execute(f'UPDATE {self._submission} SET remote_id=?,status=\'submitted\' WHERE id=?', (remote, local_id))
                conn.execute(f"UPDATE {self._job} SET status='submitted' WHERE submission=?", (local_id,))
            return {'submitted': len(requests), 'local_id': local_id, 'remote_id': remote, 'budget_blocked': budget_error}
        finally:
            conn.close()

    def _receipt(self, remote, manifest, *, store=None):
        response = self._get('/' + _remote_id(remote) + '/results')
        text = response.text
        if store is not None:
            store(text)
        lines = [json.loads(line) for line in text.splitlines() if line.strip()]
        ids = [line.get('custom_id') for line in lines if isinstance(line, dict)]
        if len(ids) != len(lines) or len(ids) != len(set(ids)) or set(ids) != set(manifest):
            raise ValueError('Batch results contain missing, duplicate or foreign request IDs')
        return text, lines

    def _read_batch(self, batch, remote_id, manifest, *, store=None):
        """Return complete, verified rows, or None while requests are outstanding."""
        if self.provider == 'openai':
            headers = openai_responses.api_headers(self.api_key)
            data = openai_responses.retrieve_batch(self.http, headers, remote_id, batch['input_file_id'])
            if data.get('status') in ('validating', 'in_progress', 'finalizing', 'cancelling'):
                return None
            if data.get('status') not in ('completed', 'expired', 'failed', 'cancelled'):
                raise ValueError('Unknown OpenAI batch processing status')
            files = dict(openai_responses.result_files(self.http, headers, data))
            if store is not None:
                store(_json({'batch': data, 'files': files}))
            if openai_responses.input_rejected(data):
                raise _InvalidBatchFile('OpenAI rejected the input file before execution')
            return list(openai_responses.results(files, manifest).values())

        remote = self._get('/' + _remote_id(remote_id)).json()
        if not isinstance(remote, dict) or remote.get('id') != remote_id:
            raise ValueError('Batch retrieval returned a different ID')
        if remote.get('processing_status') in ('in_progress', 'canceling'):
            return None
        if remote.get('processing_status') != 'ended':
            raise ValueError('Unknown batch processing status')
        _, lines = self._receipt(remote_id, manifest, store=store)
        return lines

    def _record_openai(self, conn, item, line, effort):
        from toronto_bids.extract import EXTRACTION_SCHEMA

        status = 'uncertain'
        result, error = line.get('response'), line.get('error')
        message = result.get('body') if isinstance(result, dict) and result.get('status_code') == 200 else None
        try:
            if not result and isinstance(error, dict) and error.get('code') == 'batch_expired':
                self.budget.settle(item['reservation'], 0, 'rejected', conn=conn)
                status = 'failed'
                raise ValueError('OpenAI batch request expired')
            if error or not isinstance(message, dict):
                raise ValueError('OpenAI request failed with unknown billing')
            charge = openai_responses.charge(message, batch=True)
            self.budget.settle(item['reservation'], charge, 'reported', message['usage'], conn=conn)
            status = 'failed'
            data = openai_responses.parse_response(message, schema=EXTRACTION_SCHEMA, effort=effort)
        except (ValueError, TypeError, AttributeError) as exc:
            conn.execute(f"UPDATE {self._job} SET status=?,error=? WHERE id=?", (status, str(exc), item['job']))
        else:
            saved = _json(data)
            conn.execute(f"UPDATE {self._job} SET status='ready',result=?,result_sha256=?,error=NULL WHERE id=?",
                         (saved, _sha(item['job'] + saved), item['job']))

    def _record(self, conn, item, line):
        row = conn.execute(f'SELECT * FROM {self._job} WHERE id=?', (item['job'],)).fetchone()
        if (row is None or not row['submission'] or row['reservation'] != item['reservation']
                or _sha(row['submission'] + row['id']) != line['custom_id']
                or _job_key(row['version'], json.loads(row['body'])) != row['id']):
            raise ValueError('Batch receipt does not match the reserved request')
        if row['status'] in ('ready', 'failed'):
            return
        if self.provider == 'openai':
            effort = json.loads(row['body'])['reasoning']['effort']
            return self._record_openai(conn, item, line, effort)
        result = line.get('result')
        if not isinstance(result, dict):
            conn.execute(f"UPDATE {self._job} SET status='failed',error='Malformed batch result; billing unknown' WHERE id=?", (item['job'],))
            return
        kind = result.get('type')
        if kind in ('errored', 'expired', 'canceled'):
            self.budget.settle(item['reservation'], 0, 'rejected', conn=conn)
            conn.execute(f"UPDATE {self._job} SET status='failed',error=? WHERE id=?",
                         (_json(result), item['job']))
            return
        if kind != 'succeeded' or not isinstance(result.get('message'), dict):
            conn.execute(f"UPDATE {self._job} SET status='failed',error='Unknown batch result type; billing unknown' WHERE id=?", (item['job'],))
            return
        message = result['message']
        model = json.loads(row['body'])['model']
        try:
            if message.get('model', model) != model:
                raise ValueError('Batch response model differs from the reserved model')
            usage = message.get('usage')
            charge = (_charge(model, usage) + 1) // 2
            self.budget.settle(item['reservation'], charge, 'reported', usage, conn=conn)
            data = parse_response(message)
        except (ValueError, TypeError) as exc:
            # Keep reservation if usage is invalid; invalid extractions with valid usage are already settled.
            conn.execute(f"UPDATE {self._job} SET status='failed',error=? WHERE id=?", (str(exc), item['job']))
        else:
            conn.execute(f"UPDATE {self._job} SET status='ready',result=?,error=NULL WHERE id=?", (_json(data), item['job']))

    def collect(self, archive):
        """Poll active batches once and import completed documents into extraction_cache."""
        conn = self._connect()
        errors = []
        try:
            active = f"SELECT * FROM {self._submission} WHERE status IN ('uploading','submitting','uncertain','submitted')"
            for batch in conn.execute(active + ' ORDER BY created_at').fetchall():
                if batch['status'] == 'uploading':
                    errors.append(f"Input upload {batch['id']} incomplete. After interruption use recover-upload")
                    continue
                if not batch['remote_id']:
                    errors.append(f"Submission {batch['id']} has an uncertain receipt; use extraction-batches attach")
                    continue
                try:
                    manifest = json.loads(batch['manifest'])
                    def store_receipt(text):
                        with conn:
                            conn.execute(f'UPDATE {self._submission} SET receipt=? WHERE id=?', (text, batch['id']))
                    lines = self._read_batch(batch, batch['remote_id'], manifest, store=store_receipt)
                    if lines is None:
                        continue
                    with conn:
                        conn.execute('BEGIN IMMEDIATE')
                        for line in lines:
                            self._record(conn, manifest[line['custom_id']], line)
                        conn.execute(f"UPDATE {self._submission} SET status='ended',error=NULL WHERE id=?", (batch['id'],))
                except _InvalidBatchFile as exc:
                    with conn:
                        conn.execute('BEGIN IMMEDIATE')
                        self._reject_before_execution(conn, batch['id'], 'submitted', str(exc))
                    errors.append(f"{batch['id']}: {exc}")
                except (AttributeError, KeyError, ValueError, TypeError, httpx.HTTPError) as exc:
                    errors.append(f"{batch['id']}: {exc}")
                    with conn:
                        conn.execute(f'UPDATE {self._submission} SET error=? WHERE id=?', (str(exc), batch['id']))
            imported = self._import(conn, archive, errors)
            failures = conn.execute(f"SELECT COUNT(*) FROM {self._job} WHERE status='failed' AND version=?", (EXTRACTOR_VERSION,)).fetchone()[0]
            if failures:
                errors.append(f'{failures} batch request(s) failed; inspect extraction-batches status and retry')
            uncertain = conn.execute(f"SELECT COUNT(*) FROM {self._job} WHERE status='uncertain'").fetchone()[0]
            if uncertain:
                errors.append(f'{uncertain} batch request(s) require billing and receipt review')
            return {'cached': imported, 'errors': errors, 'queue': self.status()}
        finally:
            conn.close()

    def _reject_before_execution(self, conn, key, state, reason):
        """Release a verified non-execution once. Caller owns the write transaction."""
        cursor = conn.execute(f"UPDATE {self._submission} SET status='rejected',error=? WHERE id=? AND status=?",
                              (reason, key, state))
        if cursor.rowcount != 1:
            raise ValueError('Submission is no longer recoverable')
        saved = conn.execute(f"SELECT manifest FROM {self._submission} WHERE id=?", (key,)).fetchone()
        jobs = conn.execute(f"SELECT * FROM {self._job} WHERE submission=?", (key,)).fetchall()
        expected = {_sha(key + job['id']): {'job': job['id'], 'reservation': job['reservation']} for job in jobs}
        if not jobs or json.loads(saved['manifest']) != expected:
            raise ValueError('Jobs differ from the reserved submission')
        for job in jobs:
            if job['status'] not in ('submitted', 'submitting'):
                raise ValueError('Unexpected job state during recovery')
            conn.execute(f"UPDATE {self._job} SET status='failed',error=? WHERE id=?", (reason, job['id']))
            self.budget.settle(job['reservation'], 0, 'rejected', conn=conn)

    def recover_upload(self, local_id):
        """Fence off an interrupted upload before a create operation could start."""
        if self.provider != 'openai':
            raise ValueError('Only an interrupted OpenAI upload can be recovered here')
        conn = self._connect()
        try:
            with conn:
                conn.execute('BEGIN IMMEDIATE')
                row = conn.execute(f"SELECT * FROM {self._submission} WHERE id=?", (local_id,)).fetchone()
                if not row or row['input_file_id'] or row['remote_id']:
                    raise ValueError('Cannot release a possible batch creation')
                self._reject_before_execution(conn, local_id, 'uploading', 'Input upload interrupted')
        finally:
            conn.close()

    def _ordered_jobs(self, conn, keys, version):
        jobs = [conn.execute(f'SELECT * FROM {self._job} WHERE id=?', (key,)).fetchone() for key in keys]
        if any(job is None or job['version'] != version
               or _job_key(version, json.loads(job['body'])) != job['id'] for job in jobs):
            raise ValueError('Missing or incompatible batch request')
        if self.provider == 'openai' and any(
                job['status'] == 'ready' and (not job['result'] or _sha(job['id'] + job['result']) != job['result_sha256'])
                for job in jobs):
            raise ValueError('Stored answer differs from the verified batch result')
        return jobs

    def _import(self, conn, archive, errors):
        imported = 0
        for doc in conn.execute(f"SELECT * FROM {self._document} WHERE status IN ('waiting','cached')").fetchall():
            if doc['version'] != EXTRACTOR_VERSION:
                with conn:
                    conn.execute(f"UPDATE {self._document} SET status='stale' WHERE id=?", (doc['id'],))
                continue
            try:
                keys = _document_keys(doc)
                if keys is None:
                    raise ValueError('Batch document manifest does not match the recorded request')
                # A restored archive may lack the results of unacknowledged jobs.
                if doc['status'] == 'cached' and is_extracted(archive, doc['sha256'], doc['version']):
                    continue
                jobs = self._ordered_jobs(conn, keys, doc['version'])
                if any(row['status'] != 'ready' for row in jobs):
                    if doc['status'] == 'cached':
                        raise ValueError('Incomplete batch results for missing cache entry')
                    continue
                result = self._merge(jobs)
            except (ValueError, TypeError) as exc:
                errors.append(f"import:{doc['id']}: {exc}")
                continue
            # Idempotent across stores: INSERT OR IGNORE preserves existing cache entries on retry.
            cursor = archive.execute('INSERT OR IGNORE INTO extraction_cache (sha256,extractor_version,result_json) VALUES (?,?,?)',
                                     (doc['sha256'], doc['version'], _json(result)))
            archive.commit()
            imported += cursor.rowcount
            if doc['status'] == 'waiting':
                with conn:
                    conn.execute(f"UPDATE {self._document} SET status='cached' WHERE id=? AND status='waiting'", (doc['id'],))
        return imported

    def attach(self, local_id, remote_id):
        """Recover a lost remote_id for an uncertain submission after verifying every custom_id on the server."""
        conn = self._connect()
        try:
            batch = conn.execute(f'SELECT * FROM {self._submission} WHERE id=?', (local_id,)).fetchone()
            if batch is None or batch['remote_id'] or batch['status'] not in ('submitting', 'uncertain'):
                raise ValueError('Local submission is not awaiting receipt recovery')
            receipts = []
            try:
                if self._read_batch(batch, remote_id, json.loads(batch['manifest']), store=receipts.append) is None:
                    raise ValueError('Recovery requires an ended batch so its custom IDs can be verified')
            except _InvalidBatchFile as exc:
                # No output rows exist. Verify the stored input file, endpoint and
                # local manifest before releasing a rejected submission exactly once.
                with conn:
                    conn.execute('BEGIN IMMEDIATE')
                    self._reject_before_execution(conn, local_id, batch['status'], str(exc))
                    conn.execute(f"UPDATE {self._submission} SET remote_id=?,receipt=? WHERE id=?",
                                 (remote_id, receipts[0], local_id))
                return
            with conn:
                cursor = conn.execute(
                    f"UPDATE {self._submission} SET remote_id=?,status='submitted',error=NULL,receipt=? "
                    "WHERE id=? AND remote_id IS NULL AND status=? AND manifest=?",
                    (remote_id, receipts[0], local_id, batch['status'], batch['manifest']))
                if cursor.rowcount != 1:
                    raise ValueError('Local submission changed during recovery')
                conn.execute(f"UPDATE {self._job} SET status='submitted',error=NULL WHERE submission=?", (local_id,))
        finally:
            conn.close()

    def retry(self, job_id):
        conn = self._connect()
        try:
            with conn:
                cursor = conn.execute(f"UPDATE {self._job} SET status='queued',submission=NULL,reservation=NULL,error=NULL WHERE id=? AND status='failed'", (job_id,))
                if cursor.rowcount != 1:
                    raise ValueError('Only a known failed job can be retried')
        finally:
            conn.close()

    def ready_documents(self, *, archive=None, errors=None):
        conn = self._connect()
        try:
            with conn:
                conn.execute(f"UPDATE {self._document} SET status='stale' WHERE status='cached' AND version!=?", (EXTRACTOR_VERSION,))
            rows = conn.execute(f"SELECT * FROM {self._document} WHERE status='cached' AND version=?", (EXTRACTOR_VERSION,))
            ready = []
            for row in rows:
                keys = _document_keys(row)
                if not keys:
                    continue  # collect() already reported a damaged manifest.
                if archive is not None:
                    try:
                        self._verify_cached(conn, row, keys, archive)
                    except (ValueError, TypeError) as exc:
                        if errors is None:
                            raise
                        errors.append(f"apply:{row['id']}: {exc}")
                        continue
                ready.append({k: row[k] for k in ('id', 'sha256', 'source')})
            return ready
        finally:
            conn.close()

    def _verify_cached(self, conn, doc, keys, archive):
        # The archive cache intentionally outlives a provider change. A competing
        # answer must survive, but cannot satisfy this publication handoff.
        jobs = self._ordered_jobs(conn, keys, doc['version'])
        if any(job['status'] != 'ready' for job in jobs):
            raise ValueError('Missing or incompatible batch job')
        cached = get_extraction(archive, doc['sha256'], doc['version'])
        if cached is None or _json(json.loads(cached)) != _json(self._merge(jobs)):
            raise ValueError('Cached answer differs from completed batch')

    def acknowledge(self, document_ids, *, status='applied'):
        if status not in ('applied', 'superseded'):
            raise ValueError('Invalid document completion status')
        conn = self._connect()
        try:
            with conn:
                conn.execute('BEGIN IMMEDIATE')
                for doc_id in document_ids:
                    row = conn.execute(f'SELECT * FROM {self._document} WHERE id=?', (doc_id,)).fetchone()
                    if (row is None or row['version'] != EXTRACTOR_VERSION
                            or row['status'] not in ('cached', status) or not _document_keys(row)):
                        raise ValueError('Publication acknowledgement does not name ready documents')
                    conn.execute(f'UPDATE {self._document} SET status=? WHERE id=?', (status, doc_id))
        finally:
            conn.close()

    def list_remote(self):
        if self.provider == 'openai':
            response = self.http.get(openai_responses.BASE + '/batches?limit=100',
                                     headers=openai_responses.api_headers(self.api_key), timeout=120)
            response.raise_for_status()
            return response.json()
        return self._get('?limit=100').json()

    def jobs(self):
        conn = self._connect()
        try:
            return [dict(r) for r in conn.execute(f'SELECT id,version,status,submission,reservation,error FROM {self._job} ORDER BY rowid')]
        finally:
            conn.close()


class BatchExtractionClient:
    def __init__(self, *, provider=None, **kwargs):
        from toronto_bids.openai_client import OpenAIExtractionClient
        client = {'openai': OpenAIExtractionClient, 'anthropic': ClaudeExtractionClient}
        provider = _batch_provider(provider)
        self.client = client[provider](**kwargs)
        if len(self.client.models) != 1:
            raise ValueError('Batch extraction requires exactly one configured model')
        self.queue = BatchQueue(budget=self.client.budget, api_key=self.client.key, provider=provider)

    def request_body(self, text):
        if self.queue.provider == 'openai':
            from toronto_bids.extract import build_prompt, EXTRACTION_SCHEMA
            return openai_responses.request_body(text, prefix=build_prompt(''), schema=EXTRACTION_SCHEMA,
                                                model=self.client.models[0], effort=self.client.effort)
        return self.client.request_body(text)

    def extract_document(self, sha256, chunks, *, source='pdf'):
        return self.queue.document(sha256, EXTRACTOR_VERSION, [self.request_body(text) for text in chunks], source=source)

    def extract(self, text):
        return self.extract_document(_sha(text), [text], source='text')

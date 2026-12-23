"""Isolated, durable qualification trials; never admit results to the archive.

Requests use the production builder and existing shared spending ledger. A trial
file commits request/reservation identity before sending. Ambiguous attempts are
never automatically resent; raw responses and failed attempts remain inspectable.
"""

from contextlib import closing
from datetime import datetime, timezone
import fcntl
from functools import wraps
import json
from pathlib import Path
import sqlite3
import uuid

import httpx

from toronto_bids import openai_responses
from toronto_bids.claude import _charge, api_headers, parse_response, request_allowance
from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.llm_budget import BudgetExceeded, UsageBudget, microdollars
from toronto_bids.qualification import digest, identity, load_cohort, request_prompt_prefix, verify_openai_request


API = 'https://api.anthropic.com/v1/messages'
_PROFILE_FIELDS = ('provider', 'model', 'effort', 'prompt_version', 'schema_sha256')


class _ExistingLedger(UsageBudget):
    """Qualification must never initialize a fresh ledger in the target file."""

    def _connect(self):
        try:
            conn = sqlite3.connect(self.path.resolve().as_uri() + '?mode=rw', uri=True, timeout=30)
        except sqlite3.Error as exc:
            raise ValueError('Cannot open the existing spending ledger') from exc
        try:
            schema = conn.execute('PRAGMA table_info(request)').fetchall()
            fields = [(r[1], r[2], r[5]) for r in schema]
            if fields == [
                ('id', 'INTEGER', 1), ('created_at', 'TEXT', 0), ('month', 'TEXT', 0),
                ('model', 'TEXT', 0), ('charged_microdollars', 'INTEGER', 0),
                ('status', 'TEXT', 0), ('usage_json', 'TEXT', 0),
            ]:
                return conn
        except sqlite3.Error:
            pass
        conn.close()
        raise ValueError('Expected the shared operational spending ledger')


class CampaignBudget(_ExistingLedger):
    """Charge one trial campaign against both its own cap and the shared monthly cap."""

    def __init__(self, path, monthly_usd, campaign, campaign_usd):
        super().__init__(path, monthly_usd)
        if not campaign:
            raise ValueError('Missing campaign identity')
        self.campaign = campaign
        self.cap = microdollars(campaign_usd)

    def _attempt(self, trial, document):
        if trial['campaign'] != self.campaign:
            raise ValueError('Wrong qualification campaign')
        return identity([self.campaign, trial['id'], document])

    def reserve(self, model, allowance, *, trial, document):
        attempt = self._attempt(trial, document)
        with closing(self._connect()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            conn.execute("""CREATE TABLE IF NOT EXISTS qualification_reservation (
                request_id INTEGER PRIMARY KEY REFERENCES request(id), campaign TEXT NOT NULL, attempt TEXT
            )""")
            # Earlier reservations still count towards the cap. Never infer an
            # attempt from an old row's position or charge.
            if not conn.execute("SELECT 1 FROM pragma_table_info('qualification_reservation') "
                                "WHERE name='attempt'").fetchone():
                conn.execute('ALTER TABLE qualification_reservation ADD COLUMN attempt TEXT')
            conn.execute('CREATE UNIQUE INDEX IF NOT EXISTS qualification_attempt ON qualification_reservation(attempt)')
            if conn.execute('SELECT 1 FROM qualification_reservation WHERE attempt=?', (attempt,)).fetchone():
                raise ValueError('Prior reservation for this trial and document')
            spent = conn.execute("""
                SELECT coalesce(sum(charged_microdollars), 0) FROM request r
                JOIN qualification_reservation q ON r.id=q.request_id WHERE q.campaign=?
            """, (self.campaign,)).fetchone()[0]
            if spent + allowance > self.cap:
                raise BudgetExceeded('Qualification campaign budget would be exceeded')
            key = super().reserve(model, allowance, conn=conn)
            conn.execute('INSERT INTO qualification_reservation (request_id, campaign, attempt) VALUES (?,?,?)',
                         (key, self.campaign, attempt))
            return key

    def _batch_keys(self, trial):
        sub = trial['submission']
        requests = [(self._attempt(trial, doc), a['reservation'], a['custom_id'], a['provenance']['request_sha256'])
                    for doc, a in trial['attempts'].items()]
        receipt = [sub['id'], sub['upload'], sub['receipt'], trial['cohort_sha256'], requests]
        return identity(sub['remote_id']), identity(sub['input_file_id']), identity(receipt)

    def bind_batch(self, trial):
        """Record which reservations the creation receipt can settle, without storing provider IDs."""
        with closing(self._connect()) as conn, conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS qualification_batch (
                remote TEXT PRIMARY KEY, input_file TEXT UNIQUE NOT NULL, receipt TEXT NOT NULL
            )""")
            try:
                conn.execute('INSERT INTO qualification_batch (remote,input_file,receipt) VALUES (?,?,?)',
                             self._batch_keys(trial))
            except sqlite3.IntegrityError as exc:
                raise ValueError('Reused OpenAI batch or input file') from exc

    def verify_batch(self, trial):
        with closing(self._connect()) as conn:
            if trial.get('provider') == 'openai':
                table = conn.execute("""
                    SELECT 1 FROM sqlite_master WHERE type='table' AND name='qualification_batch'
                """).fetchone()
                if not table or not conn.execute("""
                    SELECT 1 FROM qualification_batch WHERE remote=? AND input_file=? AND receipt=?
                """, self._batch_keys(trial)).fetchone():
                    raise ValueError('Unverified OpenAI batch reservation or receipt')
            for doc, a in trial['attempts'].items():
                row = conn.execute("""SELECT 1 FROM qualification_reservation
                                      WHERE request_id=? AND campaign=? AND attempt=?""",
                                   (a.get('reservation'), self.campaign, self._attempt(trial, doc))).fetchone()
                if row is None:
                    raise ValueError('Batch reservation does not belong to this document')

    def settle(self, request_id, charge, status, usage=None, *, conn=None):
        if conn is None:
            return super().settle(request_id, charge, status, usage)
        if not conn.in_transaction:
            conn.execute('BEGIN IMMEDIATE')
        row = conn.execute("""
            SELECT r.status, r.charged_microdollars, r.usage_json FROM request r
            JOIN qualification_reservation q ON r.id=q.request_id WHERE r.id=? AND q.campaign=?
        """, (request_id, self.campaign)).fetchone()
        # A crash may separate ledger settlement from the durable trial write.
        if row == (status, charge, json.dumps(usage) if usage is not None else None):
            return
        if not row or row[0] != 'reserved' or not 0 <= charge <= row[1]:
            raise ValueError('Unknown or inconsistent campaign reservation')
        super().settle(request_id, charge, status, usage, conn=conn)


def _locked(fn):
    @wraps(fn)
    def run(path, **kwargs):
        with Path(str(path) + '.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fn(path, **kwargs)
    return run


def _write(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n')
    temporary.replace(path)


def prepare_trials(cohort_path, output_dir, *, request_factory, campaign_id, provider='anthropic'):
    """Offline preparation. Existing attempts cannot be overwritten or reused as repeats."""
    if provider not in ('anthropic', 'openai'):
        raise ValueError('Unknown trial provider')
    if not campaign_id or Path(campaign_id).name != campaign_id:
        raise ValueError('Invalid campaign id')
    cohort_path, output_dir = Path(cohort_path), Path(output_dir)
    cohort = load_cohort(cohort_path)
    output_dir.mkdir(parents=True, exist_ok=True)
    with (output_dir / (campaign_id + '.cohort')).open('xb') as stream:
        stream.write(cohort_path.read_bytes())
    paths = []
    for mode in ('sync', 'batch'):
        for repeat in (1, 2):
            trial = {'id': f'{campaign_id}-{mode}-{repeat}', 'campaign': campaign_id,
                     'mode': mode, 'repeat': repeat, 'attempts': {},
                     'cohort_sha256': digest(cohort_path.read_bytes())}
            if provider == 'openai':
                trial['provider'] = provider
            for doc in cohort['documents']:
                if repeat == 2 and not doc.get('difficult'):
                    # Not selected for this repeat: coverage still records the
                    # absent input. Campaign qualification uses explicit required
                    # attempt membership rather than treating it as a failure.
                    continue
                text = (cohort_path.parent / doc['text_path']).read_text()
                request = request_factory(text)
                if provider == 'openai':
                    prefix = request['input'].removesuffix(text)
                    effort = request['reasoning']['effort']
                    schema = request['text']['format']['schema']
                else:
                    prefix = request['messages'][0]['content'][0]['text']
                    effort = request['output_config']['effort']
                    schema = request['output_config']['format']['schema']
                trial['attempts'][doc['id']] = {
                    'state': 'pending', 'reason': 'prepared; no request sent', 'dispatch': 'prepared',
                    'provenance': {'document_sha256': doc['document_sha256'],
                                   'text_sha256': doc['text_sha256'], 'prompt_version': EXTRACTOR_VERSION,
                                   'model': request['model'], 'effort': effort,
                                   'mode': mode, 'request': request, 'request_sha256': identity(request),
                                   'schema_sha256': identity(schema)},
                }
                from toronto_bids.extract import build_prompt

                p = trial['attempts'][doc['id']]['provenance']
                if provider == 'openai':
                    p['provider'] = provider
                if prefix != build_prompt(''):
                    p['experimental_prompt'] = {'base_version': EXTRACTOR_VERSION, 'prefix': prefix,
                                                'sha256': digest(prefix.encode())}
                    p['prompt_version'] = 'eval-' + digest(prefix.encode())[:12]
                    request_prompt_prefix(p)
            trial['selected_documents'] = list(trial['attempts'])
            path = output_dir / (trial['id'] + '.json')
            # Exclusive create prevents replacing any previous paid attempt.
            with path.open('x') as stream:
                stream.write(json.dumps(trial, indent=2, ensure_ascii=False) + '\n')
            paths.append(path)
    if provider == 'openai':
        # Standalone trials lack the candidate campaign's parent manifest.
        first = next(iter(json.loads(paths[0].read_text())['attempts'].values()))
        with (output_dir / (campaign_id + '.profile')).open('x') as stream:
            json.dump({k: first['provenance'][k] for k in _PROFILE_FIELDS}, stream)
    return paths


def _verify_selection(path, trial):
    campaign, repeat = trial['campaign'], trial['repeat']
    expected_id = f"{campaign}-{trial['mode']}-{repeat}"
    if (not campaign or Path(campaign).name != campaign or type(repeat) is not int or repeat not in (1, 2)
            or expected_id != trial['id'] or Path(path).stem != expected_id):
        raise ValueError('Trial campaign or repeat changed')
    raw = Path(path).with_name(campaign + '.cohort').read_bytes()
    if digest(raw) != trial['cohort_sha256']:
        raise ValueError('Trial cohort changed')
    docs = [d for d in json.loads(raw)['documents'] if repeat == 1 or d.get('difficult')]
    ids = [d['id'] for d in docs]
    if trial['selected_documents'] != ids or list(trial['attempts']) != ids:
        raise ValueError('Trial membership changed')
    root = Path(path).parent
    manifest_path = root.parent / 'campaign.manifest'
    if root.name == 'runs' and manifest_path.is_file():
        profile = openai_responses.decode_json(manifest_path.read_bytes())
        if (profile['id'] != campaign or profile['cohort_sha256'] != trial['cohort_sha256']
                or 'runs/' + Path(path).name not in profile['run_paths']):
            raise ValueError('Trial campaign manifest changed')
    else:
        profile_path = root / (campaign + '.profile')
        if not profile_path.is_file():
            raise ValueError('Missing prepared OpenAI campaign profile')
        profile = openai_responses.decode_json(profile_path.read_bytes())
    for doc in docs:
        p = trial['attempts'][doc['id']]['provenance']
        if any(p.get(k) != profile[k] for k in _PROFILE_FIELDS):
            raise ValueError('Trial profile changed')
        if any(p.get(key) != doc[key] for key in ('document_sha256', 'text_sha256')):
            raise ValueError('Trial document identity changed')


def _load(path, mode):
    trial = openai_responses.decode_json(Path(path).read_bytes())
    if trial.get('mode') != mode:
        raise ValueError(f'Trial is not {mode}')
    provider = trial.get('provider', 'anthropic')
    if provider not in ('openai', 'anthropic'):
        raise ValueError('Unknown trial provider')
    if provider == 'openai':
        _verify_selection(path, trial)
    for a in trial['attempts'].values():
        p = a['provenance']
        if p.get('mode') != mode or p.get('provider', 'anthropic') != provider:
            raise ValueError('Prepared trial provider or mode changed')
        if provider == 'openai':
            verify_openai_request(p)
            continue
        prefix = request_prompt_prefix(p)
        content = p['request']['messages'][0]['content']
        if (p['request_sha256'] != identity(p['request']) or content[0].get('text') != prefix
                or digest(''.join(b['text'] for b in content[1:]).encode()) != p['text_sha256']):
            raise ValueError('Prepared request changed; create a new trial')
    return trial


def _for_dispatch(path, mode, budget):
    trial = _load(path, mode)
    if trial.get('provider') == 'openai' and (
            not isinstance(budget, CampaignBudget) or trial['campaign'] != budget.campaign):
        raise ValueError('OpenAI trials require the matching campaign budget')
    return trial


def _check_prepared(attempt):
    if (attempt.get('dispatch') != 'prepared' or attempt.get('state') != 'pending'
            or any(k in attempt for k in ('reservation', 'raw_response', 'extraction', 'charged_microdollars'))):
        raise ValueError('Prior reservation or response present, refusing to dispatch')


def _reserve(trial, document, budget):
    attempt = trial['attempts'][document]
    _check_prepared(attempt)
    p = attempt['provenance']
    batch = p['mode'] == 'batch'
    allowance = (openai_responses.allowance(batch=batch) if p.get('provider') == 'openai'
                 else request_allowance(p['request'], batch=batch))
    binding = dict(trial=trial, document=document) if isinstance(budget, CampaignBudget) else {}
    attempt.update(reservation=budget.reserve(p['model'], allowance, **binding), allowance_microdollars=allowance,
                   dispatch='uncertain', reason='request reserved; outcome not yet known')


def _response(attempt, message, budget):
    """Charge valid usage before validating extraction, including truncated outputs."""
    attempt['raw_response'] = message
    p = attempt['provenance']
    try:
        if message.get('model') != p['model']:
            raise ValueError('Response model differs from reserved model')
        usage = message.get('usage')
        openai = p.get('provider') == 'openai'
        if openai:
            charge = openai_responses.charge(message, batch=p['mode'] == 'batch')
        else:
            charge = _charge(p['model'], usage)
            if p['mode'] == 'batch':
                charge = (charge + 1) // 2
        budget.settle(attempt['reservation'], charge, 'reported', usage)
        attempt.update(usage=usage, charged_microdollars=charge)
        result = (openai_responses.parse_response(message, schema=p['request']['text']['format']['schema'],
                                                  effort=p['effort'])
                  if openai else parse_response(message))
    except (AttributeError, ValueError, TypeError, KeyError) as exc:
        attempt.update(state='failed', dispatch='received', reason=str(exc))
    else:
        attempt.update(state='success', dispatch='received', reason=None, extraction=result)
        p.update(response_id=message.get('id'), response_sha256=identity(result))


@_locked
def run_sync(path, *, budget, api_key=None, http=httpx, timeout=120, limit=None):
    trial = _for_dispatch(path, 'sync', budget)
    openai = trial.get('provider') == 'openai'
    headers = openai_responses.api_headers(api_key) if openai else api_headers(api_key)
    url = openai_responses.BASE + '/responses' if openai else API
    sent = 0
    for doc_id, a in trial['attempts'].items():
        if a['dispatch'] != 'prepared':
            continue
        if limit is not None and sent >= limit:
            break
        _reserve(trial, doc_id, budget)
        _write(path, trial)
        sent += 1
        try:
            response = http.post(url, json=a['provenance']['request'], headers=headers, timeout=timeout)
            response.raise_for_status()
            # Preserve the complete response before any local parsing failure.
            a['raw_response'] = openai_responses.decode_json(response.content) if openai else response.json()
            _write(path, trial)
            _response(a, a['raw_response'], budget)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (400, 401, 402, 403, 404, 413, 422, 429):
                budget.settle(a['reservation'], 0, 'rejected')
                a.update(state='failed', dispatch='rejected', reason=f'HTTP {exc.response.status_code}',
                         charged_microdollars=0)
            else:
                a['reason'] = f'HTTP {exc.response.status_code}; billing outcome unknown'
            _write(path, trial)
            raise
        except (httpx.TransportError, ValueError) as exc:
            a['reason'] = f'{type(exc).__name__}; billing outcome unknown'
            _write(path, trial)
            raise
        _write(path, trial)
    return trial


def _release_unsent(path, trial, budget, reserved, reason):
    trial['submission']['state'] = 'not_submitted'
    for key in reserved:
        budget.settle(key, 0, 'rejected')
    for a in trial['attempts'].values():
        a.update(state='failed', dispatch='not_submitted', charged_microdollars=0, reason=reason)
    _write(path, trial)


@_locked
def submit_batch(path, *, budget, api_key=None, http=httpx):
    trial = _for_dispatch(path, 'batch', budget)
    openai = trial.get('provider') == 'openai'
    headers = openai_responses.api_headers(api_key) if openai else api_headers(api_key)
    if trial.get('submission'):
        raise ValueError('Batch already has a durable submission; collect or investigate, never resend')
    for a in trial['attempts'].values():
        _check_prepared(a)
    submission = {'id': uuid.uuid4().hex, 'state': 'reserving',
                  'created_at': datetime.now(timezone.utc).isoformat()}
    trial['submission'] = submission
    _write(path, trial)
    requests, reserved = [], []
    try:
        for doc_id, a in trial['attempts'].items():
            _reserve(trial, doc_id, budget)
            reserved.append(a['reservation'])
            a['custom_id'] = identity([submission['id'], doc_id])
            requests.append({'custom_id': a['custom_id'], 'params': a['provenance']['request']})
            _write(path, trial)
    except ValueError:
        _release_unsent(path, trial, budget, reserved, 'batch reservation failed; no POST sent')
        raise
    if openai:
        try:
            upload = openai_responses.upload(http, headers, requests)
        except (httpx.HTTPError, ValueError, TypeError, AttributeError):
            _release_unsent(path, trial, budget, reserved, 'file upload failed; no batch creation attempted')
            raise
        submission.update(input_file_id=upload['id'], upload=upload)
    submission['state'] = 'uncertain'
    _write(path, trial)
    try:
        if openai:
            data = openai_responses.create_batch(http, headers, submission['input_file_id'])
            key = data['id']
        else:
            from toronto_bids.batch_extraction import _remote_id
            response = http.post(API + '/batches', json={'requests': requests}, headers=headers, timeout=120)
            response.raise_for_status()
            data = response.json()
            key = _remote_id(data.get('id'))
        submission.update(remote_id=key, state='submitted', receipt=data)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in (400, 401, 402, 403, 404, 413, 422, 429):
            for a in trial['attempts'].values():
                budget.settle(a['reservation'], 0, 'rejected')
                a.update(state='failed', dispatch='rejected', reason=f'HTTP {exc.response.status_code}',
                         charged_microdollars=0)
            submission['state'] = 'rejected'
        _write(path, trial)
        raise
    except (httpx.TransportError, ValueError):
        _write(path, trial)
        raise
    _write(path, trial)
    if openai:
        budget.bind_batch(trial)
    return submission


def verified_batch_rows(status, files, expected):
    """Require every result to agree with the terminal counts and the file it came from."""
    output, errors = status.get('output_file_id'), status.get('error_file_id')
    names = [openai_responses.file_id(value) for value in (output, errors) if value is not None]
    if (len(set(names)) != len(names) or set(files) != set(names) or status['input_file_id'] in names
            or status['status'] not in ('completed', 'expired', 'cancelled')):
        raise ValueError('Unverified OpenAI batch result files')
    rows = openai_responses.results(files, expected)
    success, seen = set(), set()
    for key, line in rows.items():
        response, error = line.get('response'), line.get('error')
        if response is not None and error is None and isinstance(response, dict):
            code = response.get('status_code')
            if type(code) is int and 400 <= code <= 599:
                continue
            body = response.get('body')
            if type(code) is not int or code != 200 or not isinstance(body, dict):
                raise ValueError('Invalid OpenAI batch response')
            rid = body.get('id')
            if not isinstance(rid, str) or not rid or rid in seen:
                raise ValueError('Duplicate or missing OpenAI response identity')
            success.add(key)
            seen.add(rid)
        elif response is None and isinstance(error, dict) and error.get('code'):
            if error['code'] == 'batch_expired' and status['status'] != 'expired':
                raise ValueError('Expiry conflicts with terminal OpenAI batch status')
        else:
            raise ValueError('Conflicting OpenAI batch result and error')
    counts = status.get('request_counts')
    measured = dict(total=len(expected), completed=len(success), failed=len(expected) - len(success))
    if not isinstance(counts, dict) or any(type(counts.get(k)) is not int or counts[k] != v
                                           for k, v in measured.items()):
        raise ValueError('Terminal batch counts differ from the trial')
    # A file containing error lines must never be accepted as the successful output.
    if bool(output) != bool(success) or bool(errors) != bool(measured['failed']):
        raise ValueError('OpenAI batch file roles conflict with counts')
    if output and errors:
        openai_responses.results({output: files[output]}, success)
    openai_responses.verify_batch_usage(status, (rows[k]['response']['body'] for k in success))
    return rows


def _collect_openai(path, trial, budget, api_key, http):
    submission = trial['submission']
    headers = openai_responses.api_headers(api_key)
    remote, source = submission['remote_id'], submission['input_file_id']
    openai_responses.check_batch(submission['receipt'], source, remote)
    data = openai_responses.retrieve_batch(http, headers, remote, source)
    submission['last_status'] = data
    _write(path, trial)
    if data['status'] in ('validating', 'in_progress', 'finalizing', 'cancelling'):
        return trial
    if data['status'] not in ('completed', 'expired', 'failed', 'cancelled'):
        raise ValueError('Unknown OpenAI batch status')
    manifest = {}
    for doc_id, a in trial['attempts'].items():
        key = identity([submission['id'], doc_id])
        if key != a['custom_id']:
            raise ValueError('OpenAI batch document identity changed')
        manifest[key] = a
    files = submission.setdefault('files', {})
    try:
        for key, content in openai_responses.result_files(http, headers, data):
            if files.setdefault(key, content) != content:
                raise ValueError('OpenAI batch file changed')
            _write(path, trial)
        rejected = not files and openai_responses.input_rejected(data)
        if not rejected:
            rows = verified_batch_rows(data, files, manifest)
    except ValueError:
        submission['state'] = 'unverified'
        for a in manifest.values():
            if a['dispatch'] == 'uncertain':
                a.update(state='failed', reason='Unverified terminal batch results; billing remains reserved')
        _write(path, trial)
        raise
    if rejected:
        for a in manifest.values():
            if a['dispatch'] != 'rejected':
                budget.settle(a['reservation'], 0, 'rejected')
                a.update(state='failed', dispatch='rejected', charged_microdollars=0,
                         reason='OpenAI input file rejected before execution')
                _write(path, trial)
        submission['state'] = 'ended'
        _write(path, trial)
        return trial
    for key, line in rows.items():
        a = manifest[key]
        if a['dispatch'] == 'received':
            continue
        result = line.get('response') or {}
        error = line.get('error') or {}
        if not error and result.get('status_code') == 200 and isinstance(result.get('body'), dict):
            _response(a, result['body'], budget)
        elif not result and error.get('code') == 'batch_expired':
            budget.settle(a['reservation'], 0, 'rejected')
            a.update(state='failed', dispatch='received', charged_microdollars=0, reason='batch_expired')
        else:
            a.update(state='failed', dispatch='received', reason='OpenAI batch error; billing remains reserved')
        _write(path, trial)
    submission['state'] = 'ended'
    _write(path, trial)
    return trial


@_locked
def collect_batch(path, *, budget, api_key=None, http=httpx):
    trial = _for_dispatch(path, 'batch', budget)
    submission = trial['submission']
    if submission['state'] == 'ended':
        return trial
    if not submission.get('remote_id'):
        raise ValueError('Unknown submission receipt; do not resend this trial')
    reservations = [a.get('reservation') for a in trial['attempts'].values()]
    if (any(type(k) is not int or k <= 0 for k in reservations)
            or len(set(reservations)) != len(reservations)):
        raise ValueError('Missing or duplicate batch reservation')
    if isinstance(budget, CampaignBudget):
        budget.verify_batch(trial)
    if trial.get('provider') == 'openai':
        return _collect_openai(path, trial, budget, api_key, http)
    from toronto_bids.batch_extraction import _remote_id

    remote_id = _remote_id(submission['remote_id'])
    url = API + '/batches/' + remote_id
    response = http.get(url, headers=api_headers(api_key), timeout=120)
    response.raise_for_status()
    data = response.json()
    if data.get('id') != remote_id:
        raise ValueError('Retrieved batch identity differs')
    if data.get('processing_status') in ('in_progress', 'canceling'):
        return trial
    if data.get('processing_status') != 'ended':
        raise ValueError('Unknown batch processing status')
    response = http.get(url + '/results', headers=api_headers(api_key), timeout=120)
    response.raise_for_status()
    submission['raw_results'] = response.text
    _write(path, trial)
    lines = [json.loads(line) for line in response.text.splitlines() if line.strip()]
    manifest = {a['custom_id']: a for a in trial['attempts'].values()}
    ids = [line.get('custom_id') for line in lines]
    if len(ids) != len(set(ids)) or set(ids) != set(manifest):
        raise ValueError('Missing, duplicate or foreign batch receipt membership')
    for line in lines:
        a = manifest[line['custom_id']]
        if a['dispatch'] == 'received':
            continue
        result = line['result']
        if result['type'] == 'succeeded':
            _response(a, result['message'], budget)
        elif result['type'] in ('errored', 'expired', 'canceled'):
            budget.settle(a['reservation'], 0, 'rejected')
            a.update(state='failed', dispatch='received', charged_microdollars=0, reason=result['type'])
        else:
            a.update(state='failed', reason='Unknown result type; billing remains reserved')
        _write(path, trial)
    submission['state'] = 'ended'
    _write(path, trial)
    return trial


def main(argv=None):
    """Explicit paid actions are separate from offline preparation/reporting."""
    import argparse
    import os
    from toronto_bids.claude import DEFAULT_MODEL, extraction_request

    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    prepare = sub.add_parser('prepare', help='Offline: preserve exact production requests')
    prepare.add_argument('--cohort', required=True)
    prepare.add_argument('--out-dir', required=True)
    prepare.add_argument('--campaign', required=True)
    prepare.add_argument('--provider', choices=['openai', 'anthropic'], default='anthropic')
    prepare.add_argument('--model')
    prepare.add_argument('--effort', default='high', choices=['low', 'medium', 'high', 'xhigh', 'max'])
    for action in ('sync', 'submit', 'collect'):
        p = sub.add_parser(action)
        p.add_argument('trial')
        if action == 'sync':
            p.add_argument('--limit', type=int, help='Send at most this many new synchronous requests')
        p.add_argument('--campaign-usd', help='Cap reported charges plus outstanding campaign reservations')
        p.add_argument('--ledger', required=True, help='Existing shared operational spending ledger')
    args = parser.parse_args(argv)
    if args.action == 'prepare':
        def build(text):
            if args.provider == 'openai':
                from toronto_bids.qualification_candidate import candidate_request
                return candidate_request(text, provider='openai', model=args.model, effort=args.effort)
            return extraction_request(text, model=args.model or DEFAULT_MODEL, effort=args.effort)

        paths = prepare_trials(args.cohort, args.out_dir, campaign_id=args.campaign,
                               provider=args.provider, request_factory=build)
        print(json.dumps({'trials': [str(p) for p in paths]}))
        return 0
    if not Path(args.ledger).is_file():
        parser.error('--ledger must identify the existing operational spending ledger')
    trial = _load(args.trial, 'sync' if args.action == 'sync' else 'batch')
    if trial.get('provider') == 'openai' and not args.campaign_usd:
        parser.error('OpenAI qualification requires --campaign-usd within the shared monthly budget')
    monthly = os.environ.get('TB_LLM_MONTHLY_USD', '20')
    budget = (CampaignBudget(Path(args.ledger), monthly, trial['campaign'], args.campaign_usd)
              if args.campaign_usd else _ExistingLedger(Path(args.ledger), monthly))
    if args.action == 'sync':
        if args.limit is not None and args.limit < 1:
            parser.error('--limit must be positive')
        result = run_sync(args.trial, budget=budget, limit=args.limit)
    elif args.action == 'submit':
        result = submit_batch(args.trial, budget=budget)
        print(json.dumps(result))
        return 2
    else:
        result = collect_batch(args.trial, budget=budget)
    states = [a['state'] for a in result['attempts'].values()]
    print(json.dumps({'id': result['id'], 'states': {s: states.count(s) for s in sorted(set(states))}}))
    return 1 if 'failed' in states else 2 if 'pending' in states else 0


if __name__ == '__main__':
    raise SystemExit(main())

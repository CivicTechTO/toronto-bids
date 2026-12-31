"""Replay strict OpenAI trials offline without publishing private provider metadata."""

import argparse
import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory

from toronto_bids import openai_responses
from toronto_bids.qualification_trials import _load, verified_batch_rows
from toronto_bids.qualification import digest, identity, load_cohort, load_count_reviews, qualification_report
from toronto_bids.qualification_candidate import (
    CANDIDATE_SCHEMA, prepare_candidate_campaign, summarize_candidate_campaign,
)


_PROFILE = ('id', 'provider', 'model', 'effort', 'prompt_version', 'schema_sha256', 'cohort_sha256', 'planned_requests')
_ANSWER = {
    'response_id_sha256', 'response_sha256', 'service_tier', 'status', 'usage', 'charged_microdollars', 'text',
}


def _public_usage(usage):
    """Keep measured token counts only. New provider metadata stays local by default."""
    result = {k: usage[k] for k in ('input_tokens', 'output_tokens', 'total_tokens')}
    details = usage['input_tokens_details']
    inputs = {k: details[k] for k in ('cached_tokens', 'cache_write_tokens')}
    if details.get('cache_write_tokens_details') is not None:
        inputs['cache_write_tokens_details'] = {k: details['cache_write_tokens_details'][k]
                                                 for k in ('ttl_30m_tokens', 'ttl_12h_tokens')}
    result['input_tokens_details'] = inputs
    outputs = usage.get('output_tokens_details', {})
    if 'reasoning_tokens' in outputs:
        result['output_tokens_details'] = {'reasoning_tokens': outputs['reasoning_tokens']}
    return result


def _recorded_batch(trial, seen):
    """Check the original creation and retrieval receipts before projecting the results."""
    sub = trial['submission']
    status, source = sub['last_status'], sub['input_file_id']
    if (sub['state'] != 'ended' or status.get('status') != 'completed'
            or sub['upload'].get('id') != source or sub['upload'].get('purpose') != 'batch'):
        raise ValueError('Unverified batch completion or upload')
    for record in (sub['receipt'], status):
        openai_responses.check_batch(record, source, sub['remote_id'])
    files = sub['files']
    if (status.get('error_file_id') or set(files) != {openai_responses.file_id(status.get('output_file_id'))}
            or source in files):
        raise ValueError('Unexpected result files for a successful batch')
    identifiers = {sub['id'], sub['remote_id'], source, status['output_file_id']}
    if len(identifiers) != 4 or not seen.isdisjoint(identifiers):
        raise ValueError('Reused OpenAI submission, batch or file identity')
    seen.update(identifiers)
    expected = {identity([sub['id'], doc]): a for doc, a in trial['attempts'].items()}
    rows = verified_batch_rows(status, files, expected)
    for key, a in expected.items():
        line = rows[key]
        result = line.get('response')
        if (key != a['custom_id'] or line.get('error') or not isinstance(result, dict)
                or result.get('status_code') != 200 or identity(result.get('body')) != identity(a['raw_response'])):
            raise ValueError('Batch file differs from scored answer')


def _unavailable_batch_profile(record, expected):
    """Validate aggregate counts only. They cannot replace per-response evidence or billing."""
    if (not isinstance(record, dict)
            or record.keys() != {'repeat', 'result_http_status', 'request_counts', 'usage'}
            or type(record['repeat']) is not int or record['repeat'] not in (1, 2)
            or type(record['result_http_status']) is not int or record['result_http_status'] != 404):
        raise ValueError('Invalid unavailable batch receipt')
    counts = record['request_counts']
    wanted = dict(total=expected, completed=expected, failed=0)
    if (not isinstance(counts, dict) or counts.keys() != wanted.keys()
            or any(type(counts[k]) is not int or counts[k] != n for k, n in wanted.items())):
        raise ValueError('Unavailable batch is not confirmed complete')
    usage = record['usage']
    fields = {'input_tokens', 'output_tokens', 'total_tokens', 'input_tokens_details', 'output_tokens_details'}
    if (not isinstance(usage, dict) or usage.keys() != fields
            or any(type(usage[k]) is not int for k in ('input_tokens', 'output_tokens', 'total_tokens'))):
        raise ValueError('Invalid aggregate usage on unavailable batch')
    inputs, outputs = usage['input_tokens_details'], usage['output_tokens_details']
    if (not isinstance(inputs, dict) or inputs.keys() != {'cached_tokens'}
            or type(inputs['cached_tokens']) is not int or inputs['cached_tokens'] != 0
            or not isinstance(outputs, dict) or outputs.keys() != {'reasoning_tokens'}
            or type(outputs['reasoning_tokens']) is not int
            or not 0 <= outputs['reasoning_tokens'] <= usage['output_tokens'] <= expected * openai_responses.MAX_OUTPUT
            or not expected <= usage['input_tokens'] <= expected * 922_000
            or usage['total_tokens'] != usage['input_tokens'] + usage['output_tokens']):
        raise ValueError('Inconsistent aggregate usage on unavailable batch')


def _unavailable_batch(trial, receipt, seen):
    sub, status = trial['submission'], receipt['terminal']
    source = sub['input_file_id']
    for record in (sub['receipt'], status):
        openai_responses.check_batch(record, source, sub['remote_id'])
    output = openai_responses.file_id(status.get('output_file_id'))
    identifiers = {sub['id'], sub['remote_id'], source, output}
    if (sub['state'] != 'submitted' or sub.get('files') or sub['upload'].get('id') != source
            or sub['upload'].get('purpose') != 'batch' or status.get('status') != 'completed'
            or status.get('model') != openai_responses.MODEL
            or status.get('error_file_id') or len(identifiers) != 4 or not seen.isdisjoint(identifiers)):
        raise ValueError('Unverified completion with unavailable Batch output')
    for doc, attempt in trial['attempts'].items():
        if (attempt.get('state') != 'pending' or attempt.get('dispatch') != 'uncertain'
                or attempt.get('custom_id') != identity([sub['id'], doc])
                or {'extraction', 'raw_response', 'usage', 'charged_microdollars'} & attempt.keys()):
            raise ValueError('Unavailable batch has conflicting local attempts')
    projected = dict(repeat=trial['repeat'], result_http_status=receipt['result_http_status'],
                     request_counts=status.get('request_counts'), usage=status.get('usage'))
    _unavailable_batch_profile(projected, len(trial['attempts']))
    seen.update(identifiers)
    return projected


def public_receipts(root, *, unavailable_batch=None):
    """Project verified trials and, if supplied, the terminal metadata for one unavailable Batch file."""
    root = Path(root)
    manifest = openai_responses.decode_json((root / 'campaign.manifest').read_bytes())
    if manifest['provider'] != 'openai':
        raise ValueError('Expected direct OpenAI trials')
    summary = summarize_candidate_campaign(root)
    if unavailable_batch is None and summary['unique_response_ids'] != manifest['planned_requests']:
        raise ValueError('Cannot publish incomplete trials as final receipts')
    rows, seen = [], set()
    gap = None
    for path in manifest['run_paths']:
        trial = openai_responses.decode_json((root / path).read_bytes())
        if trial.get('provider') != 'openai':
            raise ValueError('Trial provider differs from campaign')
        if trial['mode'] == 'batch':
            if (unavailable_batch is not None
                    and trial['submission']['remote_id'] == unavailable_batch['terminal'].get('id')):
                # Pending attempts never reach the scorer's request checks.
                try:
                    prepared = _load(root / path, 'batch')
                except (KeyError, TypeError) as exc:
                    raise ValueError('Invalid prepared request for unavailable Batch output') from exc
                gap = _unavailable_batch(prepared, unavailable_batch, seen)
                continue
            _recorded_batch(trial, seen)
        for doc, a in trial['attempts'].items():
            if a.get('dispatch') != 'received' or a.get('state') != 'success':
                raise ValueError('Unverified attempt in completed run')
            raw = a['raw_response']
            output = next(b for b in raw['output'] if b['type'] == 'message')
            p = a['provenance']
            rows.append(dict(
                document=doc, mode=trial['mode'], repeat=trial['repeat'],
                document_sha256=p['document_sha256'], text_sha256=p['text_sha256'],
                request_sha256=p['request_sha256'], response_sha256=p['response_sha256'],
                response_id_sha256=digest(raw['id'].encode()), service_tier=raw['service_tier'],
                model=raw['model'], effort=raw['reasoning']['effort'],
                status=raw['status'], usage=_public_usage(raw['usage']),
                charged_microdollars=a['charged_microdollars'], text=output['content'][0]['text'],
            ))
    projected = {k: manifest[k] for k in _PROFILE}
    projected.update(responses_sha256=identity(rows), responses=rows)
    if unavailable_batch is not None:
        if gap is None:
            raise ValueError('Unavailable Batch receipt does not match any trial')
        projected.update(unavailable_batch=gap, unavailable_batch_sha256=identity(gap))
    # Redaction must preserve the private run's scoring rules and results.
    rebuilt, _ = replay(root / 'cohort.json', projected)
    rebuilt.pop('unavailable_batch', None)
    if json.dumps(rebuilt, sort_keys=True) != json.dumps(summary, sort_keys=True):
        raise ValueError('Public receipts do not reproduce the private qualification summary')
    return projected


def _restore(row, attempt, document, trial):
    p = attempt['provenance']
    expected = dict(document=document, mode=trial['mode'], repeat=trial['repeat'], model=p['model'], effort=p['effort'],
                    **{k: p[k] for k in ('text_sha256', 'document_sha256', 'request_sha256')})
    if (not isinstance(row, dict) or row.keys() != expected.keys() | _ANSWER
            or type(row['repeat']) is not int or type(row['charged_microdollars']) is not int
            or any(row[k] != v for k, v in expected.items())):
        raise ValueError('Response does not match the frozen request or run')
    if not isinstance(row['response_id_sha256'], str) or not re.fullmatch('[0-9a-f]{64}', row['response_id_sha256']):
        raise ValueError('Invalid response ID digest')
    # Reconstruct just the validated envelope needed for the scorer. The original
    # provider IDs, private reasoning blocks and account fields stay local.
    raw = dict(id=row['response_id_sha256'], model=row['model'], service_tier=row['service_tier'],
               reasoning={'effort': row['effort']}, status=row['status'], usage=row['usage'], output=[
                   dict(type='message', role='assistant', status='completed',
                        content=[dict(type='output_text', text=row['text'])])])
    charge = openai_responses.charge(raw, batch=trial['mode'] == 'batch')
    if row['usage'] != _public_usage(row['usage']):
        raise ValueError('Unexpected usage fields in public receipt')
    result = openai_responses.parse_response(raw, schema=CANDIDATE_SCHEMA, effort=p['effort'])
    if identity(result) != row['response_sha256'] or charge != row['charged_microdollars']:
        raise ValueError('Extraction or charge differs from the public receipt')
    p.update(response_id=raw['id'], response_sha256=identity(result))
    attempt.update(state='success', dispatch='received', extraction=result, raw_response=raw,
                   usage=raw['usage'], reason=None, charged_microdollars=charge)


def replay(cohort_path, receipts, *, count_reviews=None):
    """Rebuild every request from its source and recompute all scores and charges."""
    cohort_path = Path(cohort_path)
    fields = {*_PROFILE, 'responses_sha256', 'responses'}
    gap_fields = {'unavailable_batch', 'unavailable_batch_sha256'}
    if (not isinstance(receipts, dict) or receipts.keys() not in (fields, fields | gap_fields)
            or type(receipts['planned_requests']) is not int or not isinstance(receipts['responses'], list)):
        raise ValueError('Invalid public receipt fields')
    gap = None
    if 'unavailable_batch' in receipts:
        gap = receipts['unavailable_batch']
        if not isinstance(gap, dict) or receipts['unavailable_batch_sha256'] != identity(gap):
            raise ValueError('Unavailable Batch receipt digest mismatch')
    if receipts.get('responses_sha256') != identity(receipts['responses']):
        raise ValueError('Response receipt digest mismatch')
    if digest(cohort_path.read_bytes()) != receipts['cohort_sha256']:
        raise ValueError('Different qualification cohort')
    cohort = load_cohort(cohort_path)
    with TemporaryDirectory() as work:
        out = Path(work)
        local = out / 'cohort.json'
        shutil.copyfile(cohort_path, local)
        for doc in cohort['documents']:
            sources = [doc['text_path']]
            if 'publication_path' in doc:
                sources.append(doc['publication_path'])
            for extra in doc.get('additional_evidence', []):
                sources.append(extra['text_path'])
                if extra.get('pdf_path'):
                    sources.append(extra['pdf_path'])
            for source in sources:
                path = Path(source)
                if path.is_absolute() or '..' in path.parts:
                    raise ValueError('Invalid source path')
                (out / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(cohort_path.parent / path, out / path)
        manifest = prepare_candidate_campaign(local, out, campaign_id=receipts['id'], provider='openai',
                                              model=receipts['model'], effort=receipts['effort'])
        if any(receipts[k] != manifest[k] for k in (
                'provider', 'model', 'prompt_version', 'schema_sha256', 'planned_requests')):
            raise ValueError('Different campaign profile')
        rows = iter(receipts['responses'])
        paths = [out / name for name in manifest['run_paths']]
        missing = 0
        for path in paths:
            trial = json.loads(path.read_text())
            if gap is not None and trial['mode'] == 'batch' and trial['repeat'] == gap.get('repeat'):
                missing = len(trial['attempts'])
                _unavailable_batch_profile(gap, missing)
                for attempt in trial['attempts'].values():
                    attempt.update(dispatch='uncertain', reason='Completed Batch result file unavailable')
            else:
                for doc, attempt in trial['attempts'].items():
                    row = next(rows, None)
                    if row is None:
                        raise ValueError('Incomplete response set')
                    _restore(row, attempt, doc, trial)
            path.write_text(json.dumps(trial, ensure_ascii=False))
        if (gap is not None and not missing
                or len(receipts['responses']) + missing != manifest['planned_requests']):
            raise ValueError('Incorrect response coverage')
        summary = summarize_candidate_campaign(out, count_reviews=count_reviews)
        if gap is not None:
            summary['unavailable_batch'] = gap
        return summary, qualification_report(local, paths)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cohort', type=Path)
    parser.add_argument('receipts', type=Path)
    parser.add_argument('--reviews', type=Path, action='append',
                        help='Show response-specific count decisions without changing qualification scores.')
    args = parser.parse_args(argv)
    reviews = load_count_reviews(args.reviews) if args.reviews else None
    summary, _ = replay(args.cohort, openai_responses.decode_json(args.receipts.read_bytes()), count_reviews=reviews)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

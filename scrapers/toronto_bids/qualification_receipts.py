"""Replay strict OpenAI trials offline without publishing private provider metadata."""

import argparse
import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory

from toronto_bids import openai_responses
from toronto_bids.qualification_trials import verified_batch_rows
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


def public_receipts(root):
    """Project complete, verified trials onto the public fields used for scoring."""
    root = Path(root)
    manifest = openai_responses.decode_json((root / 'campaign.manifest').read_bytes())
    if manifest['provider'] != 'openai':
        raise ValueError('Expected direct OpenAI trials')
    summary = summarize_candidate_campaign(root)
    if summary['unique_response_ids'] != manifest['planned_requests']:
        raise ValueError('Cannot publish incomplete trials as final receipts')
    rows, seen = [], set()
    for path in manifest['run_paths']:
        trial = openai_responses.decode_json((root / path).read_bytes())
        if trial.get('provider') != 'openai':
            raise ValueError('Trial provider differs from campaign')
        if trial['mode'] == 'batch':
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
    # Redaction must preserve the private run's scoring rules and results.
    rebuilt, _ = replay(root / 'cohort.json', projected)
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
    if (not isinstance(receipts, dict) or receipts.keys() != {*_PROFILE, 'responses_sha256', 'responses'}
            or type(receipts['planned_requests']) is not int or not isinstance(receipts['responses'], list)):
        raise ValueError('Invalid public receipt fields')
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
        if len(receipts['responses']) != manifest['planned_requests']:
            raise ValueError('Incomplete response set')
        rows = iter(receipts['responses'])
        paths = [out / name for name in manifest['run_paths']]
        for path in paths:
            trial = json.loads(path.read_text())
            for doc, a in trial['attempts'].items():
                _restore(next(rows), a, doc, trial)
            path.write_text(json.dumps(trial, ensure_ascii=False))
        return summarize_candidate_campaign(out, count_reviews=count_reviews), qualification_report(local, paths)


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

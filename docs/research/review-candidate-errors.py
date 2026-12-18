"""Explain the 2026-11-22 campaign's strict misses without changing its labels or scores."""
import json
from collections import Counter, defaultdict
from pathlib import Path

from toronto_bids.qualification import FIELDS, _evaluate, _key, _text, identity, relationships
from toronto_bids.qualification_candidate import BID_ROW, summarize_candidate_campaign, validate_candidate_extraction

ROOT = Path(__file__).resolve().parents[1] / 'ground-truth/extraction-qualification/followups/2026-11-22'


def reason(doc, observed, expected):
    """Only the specific field transitions supported by this source review."""
    delta = {f for f, a, b in zip(FIELDS, observed, expected) if a != b}
    if (doc == 'trca-D04' and delta == {'contract'}
            and (observed[1], expected[1]) == ('No. 10032967', '10032967')):
        return 'reference'
    if (doc == 'zoo-fence' and delta == {'supplier'}
            and (observed[0], expected[0]) == ('imperial fence, inc.', 'imperial fence inc.')):
        return 'punctuation'
    if delta == {'status'} and (observed[-1], expected[-1]) == ('not_stated', 'compliant'):
        if doc in {'composite', 'held-composite'}:
            return 'specifications'
        if doc == 'held-committee':
            return 'threshold'
    bases = {'committee': 'plus_HST', 'zoo-fence': 'plus_HST', 'bd-report': 'net_of_taxes'}
    if doc in bases and delta == {'basis'} and (observed[5], expected[5]) == ('unknown', bases[doc]):
        return 'tax_basis'
    if delta == {'amount'} and observed[4] and expected[4]:
        a, b = observed[4], expected[4]
        if doc == 'held-award-summary' and b.startswith('$') and a in (b[1:], '$ ' + b[1:]):
            return 'currency'
        if doc == 'held-composite' and a == b + ' net of G.S.T.':
            return 'tax_suffix'
        if doc == 'held-bd-report' and (a, b) == ('$598,190.50', '$623,190.50'):
            return 'contingency'
    if (doc == 'award-summary' and delta == {'amount', 'basis'}
            and observed[4:6] == (None, None) and expected[4:6] == ('$8,190,439.34', 'plus_HST')):
        return 'quote'
    return None


def pair(doc, observed, missing):
    matches = [(k, why) for k, n in missing.items() if n and (why := reason(doc, observed, k))]
    if len(matches) != 1:
        raise ValueError(f'{doc} discrepancy not reviewed or ambiguous: {observed}')
    key, why = matches[0]
    missing[key] -= 1
    return key, why


def positions(doc, projected, raw):
    """Keep each occurrence and the model's literal fields before price validation."""
    aliases = {_text(a['alias']): a['canonical'] for a in doc.get('reference_aliases', [])}
    entries = defaultdict(list)
    claims = (r for r in relationships(projected) if r['role'] in {'bid', 'award'})
    for i, contract in enumerate(projected['contracts']):
        for field in ('bids', 'awards'):
            for j, claim in enumerate(contract.get(field, [])):
                relation = next(claims)
                if relation['supplier'] != claim['supplier_name'] or relation['role'] + 's' != field:
                    raise ValueError('Changed relation order')
                ref = _text(relation['contract'])
                relation['contract'] = aliases.get(ref, ref)
                entries[_key(relation)].append((
                    f'contracts[{i}].{field}[{j}]', raw['contracts'][i][field][j], ref,
                ))
    return entries


def review():
    # Check the complete manifest, requests, source texts, projections and response IDs first.
    summary = summarize_candidate_campaign(ROOT, price_rule=BID_ROW)
    totals = summary['evidence_validated']['total']
    docs = {d['id']: d for d in json.loads((ROOT / 'cohort.json').read_text())['documents']}
    rows = []
    for path in json.loads((ROOT / 'campaign.manifest').read_text())['run_paths']:
        run = json.loads((ROOT / path).read_text())
        for name, attempt in run['attempts'].items():
            doc = docs[name]
            raw = attempt['extraction']
            projected, _ = validate_candidate_extraction(raw, (ROOT / doc['text_path']).read_text(),
                                                         price_rule=BID_ROW)
            metrics = _evaluate(doc, attempt, ROOT, projection=projected)['metrics']
            if metrics['duplicates'] or metrics['fabrications']:
                raise ValueError(f'{name} has a new error category')
            missing = Counter(map(_key, metrics['omissions']))
            if not missing:
                continue
            entries = positions(doc, projected, raw)
            for category in ('false_joins', 'attribute_errors'):
                for observed in metrics[category]:
                    key = _key(observed)
                    expected, why = pair(name, key, missing)
                    position, claim, ref = entries[key].pop(0)
                    # Never infer an electrical/mechanical lot from the order of identical claims.
                    labels = [i for i, label in enumerate(doc['relations']) if _key(label) == expected]
                    passages = [doc['relations'][i]['evidence'] for i in labels]
                    if not passages or not all(passages):
                        raise ValueError(f'{name} is missing label evidence')
                    p = attempt['provenance']
                    rows.append(dict(
                        run=run['id'], mode=run['mode'], repeat=run['repeat'], document=name,
                        source=doc['text_path'], url=doc.get('url') or doc['source_url'],
                        document_sha256=doc['document_sha256'], request_sha256=p['request_sha256'],
                        text_sha256=doc['text_sha256'], response_id=p['response_id'],
                        response_sha256=p['response_sha256'], projection_sha256=identity(projected),
                        position=position, raw=claim, raw_reference=ref, observed=observed,
                        expected=dict(zip(FIELDS, expected)), possible_labels=labels, evidence=passages,
                        reason=why, category=category,
                    ))
            if any(missing.values()):
                raise ValueError(f'Unexplained omissions in {name}')
    if (len(rows) != totals['exact_relations']['omissions']
            or len({r['response_id'] for r in rows}) != totals['requests'] - totals['exact_documents']):
        raise ValueError('Review coverage changed')
    return dict(campaign=summary['campaign'], price_rule=BID_ROW, frozen_totals=totals,
                cohort_sha256=summary['cohort_sha256'], prompt_version=summary['prompt_version'],
                production_qualified=summary['production_qualified'],
                reasons=Counter(r['reason'] for r in rows), occurrences=rows)


if __name__ == '__main__':
    print(json.dumps(review(), indent=2, ensure_ascii=False))

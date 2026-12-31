"""Separately versioned extraction candidate and evidence-backed validation (#302).

Isolated from production extraction: never modifies EXTRACTOR_VERSION,
EXTRACTION_SCHEMA, production caches, or archived facts.

Each candidate request adds a verbatim `amount_evidence` field on bids and
incorporates the settled #302 policy rules (strictly local tax basis and empty
contract arrays for ongoing-procurement status updates). Offline scoring
compares raw prompt-only outputs against deterministic evidence-backed
validation on the exact same responses.
"""

from collections import Counter
import copy
import json
import os
from pathlib import Path
import re

from toronto_bids import openai_responses
from toronto_bids.claude import DEFAULT_MODEL, EXTRACTION_SCHEMA, extraction_request
from toronto_bids.extract import EXTRACTOR_VERSION, build_prompt, validate_extraction
from toronto_bids.qualification import (
    _evaluate, _text, digest, identity, load_cohort, load_count_reviews, qualification_report,
)
from toronto_bids.qualification_comparison import _normal_name
from toronto_bids.qualification_trials import prepare_trials


_AWARD_CEILING_RE = re.compile(
    r'\b(?:for\s+up\s+to|up\s+to|upset\s+limit(?:\s+of|\s+in\s+the\s+amount\s+of)?)\s+',
    re.IGNORECASE,
)


def _build_candidate_schema():
    schema = copy.deepcopy(EXTRACTION_SCHEMA)
    bid_schema = schema['properties']['contracts']['items']['properties']['bids']['items']
    # Plain string (empty "" when amount_raw is null) to stay within Anthropic's
    # 16 union-typed parameter grammar limit (EXTRACTION_SCHEMA already uses 16).
    bid_schema['properties']['amount_evidence'] = {'type': 'string'}
    bid_schema['required'] = list(bid_schema['properties'])
    return schema


CANDIDATE_SCHEMA = _build_candidate_schema()
BID_ROW = 'bid_row_v2'
_VERBATIM = 'verbatim_v1'

CANDIDATE_CLARIFICATIONS = """SOURCE-RELATION CLARIFICATIONS FOR THIS EVALUATION:

Read every contract, table, appendix and procurement narrative. Preserve all
source-supported relationships, even when the document has no bidder-price table.

1. Explicit competitive participation belongs in bids even when no submitted price
is published. A named submitted tenderer, lowest acceptable bidder, or highest
scoring qualified proponent is a bidder. A recommended winner in a document that
explicitly establishes competitive bidding and that firm's submitted participation
must have a bid with amount_raw null if its tender price is absent. Merely naming
an award recipient, historical supplier, consultant or sole-source firm is not
enough. Do not manufacture the other bidder names to meet a declared count.

2. Keep each amount in its published role and ground every submitted bid price in
literal source evidence. A submitted price is not an award value. An award
allocation, upset limit, combined ceiling, contingency, option-year total, annual
service-spending forecast, funding budget or estimated demand is not a submitted
price. Unallocated forecasts/shared limits are not individual award values either.
For every entry in bids:
- If amount_raw is non-null, quote the bidder's actual row or submission sentence
  in amount_evidence. Include the bidder name and exact price together, including
  wrapped lines. A column heading alone cannot establish the price. In a table
  with "Tender Price Received" and "Recommended Contract Price", use the former
  for bids and reserve the latter for awards. Recheck the contract heading when
  the same firm bids on several contracts.
- If no submitted bid price is published for that bidder, set amount_raw to null
  and amount_evidence to "". Never copy an award value or "for up to" award ceiling
  into bids[].amount_raw unless the document explicitly states that exact figure
  as the bidder's submitted bid price.
Choose the stated initial-term award rather than an optional-renewal or
total-potential figure. Keep explicit per-supplier allocations distinct from
whole-tender prices and shared limits.
When a Contract Award Value gives a total followed by a breakdown, preserve the
printed total. For example, "$110,000 ($100,000 plus $10,000 contingency)" means
award amount_raw "$110,000" and contingency_raw "$10,000". Never add a separate
contingency authorization to a printed base award or compute an unstated total.

3. Tax basis (amount_basis) is strictly local to the clause or column heading
governing that specific amount. Read tax qualifiers in column headings and
narrative, not only beside a number:
- "Bid Price Excluding HST and Contingency", "Excl. HST", "Fee (Plus HST)"
  and an award's own "(excluding HST)" all establish plus_HST. A qualifier
  still applies when it wraps onto another line in the same column.
- "net of all applicable taxes and charges" means net_of_taxes. This wording
  explicitly establishes the net basis even without the letters HST.
- "Bid Price (Incl. HST)" and "including HST" mean including_HST.
- Generic wording such as "plus applicable taxes" or "including applicable taxes"
  (without naming HST), or pre-HST "net of G.S.T.", MUST be unknown. NEVER infer
  plus_HST on an award from a separate bid table or another amount in the document.
Apply the appropriate source heading to each amount, including an unpriced bidder
only when that heading actually applies.

4. Compliance status: use compliant ONLY when the document explicitly states that
the submitted bidder met specifications/requirements, passed the mandatory or
technical threshold, or was acceptable/compliant. High evaluation ranking,
recommendation for award, or satisfaction with services alone does NOT establish
compliant: use not_stated. Use non_compliant when the document explicitly states
the bidder did not meet mandatory/technical requirements or specifications (for
example, failing a minimum technical threshold). Keep a category-specific
disqualification attached to that participation only. Do not mark every listed
firm compliant just because the contract has a winner.
"The firm recommended for award is the lowest bidder meeting specifications"
establishes compliant for the named recommended bidder. A complete list of
five firms with exactly two marked as failing and an explicit statement that
three passed the technical threshold establishes compliant for the other three,
including losing firms. A partial list or a bare count cannot establish this.

5. The prequalified array means prequalification-ONLY firms: strictly exclude any
firm that proceeded to invited_to_tender or bids. Never repeat a firm from
invited_to_tender or bids inside prequalified. invited_to_tender retains every
explicitly invited firm, including those that submitted. Their actual submissions
also belong in bids. declared_submissions describes the tender/proposal stage for
the contract, not a preceding prequalification count or document-download count.

6. Separate service-category participations are separate bid/award entries even
when a supplier, reference and price repeat. Preserve their different statuses
and unpriced memberships. The schema has no category field: do not add fields or
invent modified references to encode a category. Do not collapse genuine repeated
source relationships into one supplier entry.

7. Keep names and dollar strings as printed, but exclude an explicitly identified
table footnote marker from the supplier name and monetary amount itself. Retain
the actual currency spelling, separators and spacing. A footnote is not a new
supplier or another amount. Do not normalize legal suffixes or identifiers.

8. Scope of contracts: emit a contract only when the document describes concrete
procurement participation or decisions (bids, awards, prequalification,
invitations to tender, or a specific contract award/rescission action). For
non-procurement reports or ongoing/planned procurement status updates with no
bids, awards, prequalification, or invitations (and no numbered contract action),
return {"contracts": []}. Never emit an empty unnumbered contract stub.

Before returning the required JSON, check every named supported participant and
each bid/award amount against its contract, stage, role, tax heading, evidence
quote and status. Preserve negative documents as contracts: [] and unknown facts
as null/unknown; never turn a missing source fact into an invented recipient or
submitted price.

"""


def candidate_request(text, *, model=None, effort='high', provider='anthropic'):
    """Build an isolated, separately versioned candidate request with bid price evidence."""
    marker = 'DOCUMENT TEXT:\n\n'
    original = build_prompt('')
    assert original.endswith(marker)
    prefix = original.removesuffix(marker) + CANDIDATE_CLARIFICATIONS + marker
    if provider == 'openai':
        return openai_responses.request_body(text, prefix=prefix, schema=CANDIDATE_SCHEMA,
                                            model=model or openai_responses.MODEL, effort=effort)
    if provider != 'anthropic':
        raise ValueError('Unknown trial provider')
    request = extraction_request(text, model=model or DEFAULT_MODEL, effort=effort)
    request['messages'][0]['content'][0]['text'] = prefix
    request['output_config']['format']['schema'] = copy.deepcopy(CANDIDATE_SCHEMA)
    return request


def _is_award_ceiling_quote(evidence_norm, amount_norm):
    """Detect an upset-limit/award-ceiling phrase immediately preceding the amount."""
    pattern = re.compile(_AWARD_CEILING_RE.pattern + re.escape(amount_norm), re.IGNORECASE)
    return bool(pattern.search(evidence_norm))


# The first price column is the only one this rule can verify. A later
# recommendation column may have a different value for the same supplier.
_PRICE_HEADING = re.compile(
    r'\b(?:(?P<bid>bid price|bids received|tender price|total evaluated|proponent fee|price submissions)'
    r'|^awards?(?=:?$)|award(?:ed)? (?:value|amount|price)|contract(?:or)? awards?|contract (?:amount|value)'
    r'|(?:recommended|selected) (?:contract|supplier|amount|price)|upset limit)\b'
)
_PRINTED_REFERENCE = re.compile(
    r'\b(rf[qtp]|contract|tender)(?:\s*(no\.?\s*#?|#)\s*|\s+)'
    r'((?=[\w-]*\d)[\w-]+)\b'
)
_ROW_PREFIX = re.compile(r'^(?:\d+[.)] )?\** *')
_PRICE = re.compile(r'(?:\$ ?)?((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)')
_SUBMISSION = re.compile(r' submitted (?:a )?(?:bid|tender) (?:of|for)\b')


def _reference_parts(match):
    # A generic "Contract #123" can also be "RFQ 123", but "RFP 123" is a different call.
    kind, _, number = match.groups()
    return (kind if kind.startswith('rf') else None), number


def _source_rows(text, contracts):
    """Track table headers and explicit reference boundaries within this input."""
    lines = [_normal_name(s) for s in text.splitlines()]
    # Keep unmarked references at the start of a heading. In running text
    # "extended the contract 3 times" is not a new call.
    labels = []
    for line in lines:
        printed = set()
        for match in _PRINTED_REFERENCE.finditer(line):
            if match[2] or printed or _ROW_PREFIX.fullmatch(line[:match.start()]) or _PRICE_HEADING.match(line):
                printed.add(_reference_parts(match))
        labels.append(printed)
    labelled = any(labels)
    # A bare number can stand for a single call type, never two different types.
    families = Counter(number for kind, number in set().union(*labels) if kind)
    scoped = len(contracts) > 1 or labelled
    references = {}
    if scoped:
        for contract in contracts:
            ref = contract.get('reference')
            if ref:
                key = _normal_name(ref)
                match = _PRINTED_REFERENCE.fullmatch(key)
                references[ref] = _reference_parts(match) if match else (None, key)

    current, bid_table = None, None
    for i, (line, printed) in enumerate(zip(lines, labels, strict=True)):
        # An isolated number in a price or note cannot reopen the former
        # table when an intervening heading is missing from the response.
        if labelled:
            matches = [ref for ref, (kind, key) in references.items() if printed and all(
                number == key and (family == kind if family and kind else families[key] < 2)
                for family, number in printed
            )]
        else:
            matches = [ref for ref, (_, key) in references.items()
                       if re.search(r'(?<![\w-])' + re.escape(key) + r'(?![\w-])', line)]
        if printed or matches:
            current = matches[0] if len(matches) == 1 else None
            bid_table = None
        heading = _PRICE_HEADING.search(line)
        if heading:
            bid_table = bool(heading['bid'])
        numbered_row = bid_table is None and re.match(r'^\d+[.)] ', line)
        if not (bid_table or numbered_row or _SUBMISSION.search(line)):
            continue
        if scoped and current is None:
            continue
        yield current, lines[i - 1] if i else '', line, lines[i + 1] if i + 1 < len(lines) else ''


def _quoted_bid_row(bid, reference, rows, source):
    """Bind the quoted price to this supplier, allowing wrapped PDF table cells."""
    name = _normal_name(bid['supplier_name'])
    evidence = _normal_name(bid['amount_evidence'])
    amount = _PRICE.fullmatch(_text(bid['amount_raw']))
    if not amount or not name:
        return False
    # PDF extraction can put the currency symbol in a separate column. Match
    # complete figures only, with no rounding or partial matches on digits.
    symbol = r'\$ ?' if amount[0].startswith('$') else r'(?:\$ )?'
    # A space may separate thousands or introduce a multiplier, currency or rate.
    end = r'(?! (?:\d|[%/]|(?:thousand|million|billion|per|usd|cad|eur|u\.?s)\b))(?=$| |[*†‡]|[.,](?! *\d))'
    price = symbol + re.escape(amount[1]) + end
    amount_token = re.compile(r'(?<!\S)' + price)
    for current, prior, line, following in rows:
        if current is not None and current != reference:
            continue
        match = amount_token.search(line)
        if not match:
            continue
        # A supplier name can wrap above and below a price-only line.
        printed_lead = (line[:match.start()] or prior).rstrip()
        lead = _ROW_PREFIX.sub('', printed_lead).rstrip(' *†‡')
        sentence = _SUBMISSION.search(lead)
        if sentence:
            if (lead[:sentence.start()] == name and sentence.end() == len(lead)
                    and evidence in source and lead + ' ' + match[0] in evidence):
                return True
            continue
        if not lead or name not in (lead, lead + ' ' + following):
            continue
        core = r'(?:^| )(?:\d+[.)] )?\** *' + re.escape(lead) + r'[*†‡]* ' + re.escape(match[0]) + end
        quoted = re.search(core, evidence)
        # A header and row may both be literal despite intervening columns.
        # Reject an invented prefix, including a longer, different supplier.
        if not quoted or not (printed_lead + ' ' + match[0]).endswith(quoted[0].strip()):
            continue
        row_quote = evidence[quoted.start():].strip()
        if row_quote not in source:
            # A bidder may quote the corresponding asterisk note from beneath
            # the table in parentheses. Verify both parts, including the marker.
            row, _, note = row_quote.partition(' (* ')
            if not (row.endswith('*') and row in source and note.endswith(')') and '* ' + note[:-1] in source):
                continue
        intro = evidence[:quoted.start()]
        heading = _PRICE_HEADING.search(intro)
        if not intro or (heading and heading['bid'] and intro in source):
            return True
    return False


def validate_candidate_extraction(extraction, source_text, *, price_rule=BID_ROW):
    """Apply deterministic, source-bound validation to a raw candidate extraction.

    Returns (validated_extraction, interventions) without mutating `extraction`.
    Every modification is recorded explicitly in `interventions` so raw prompt-only
    behavior and evidence-backed validation can be compared transparently.
    """
    validate_extraction(extraction)
    validated = copy.deepcopy(extraction)
    interventions = []
    if price_rule not in (BID_ROW, _VERBATIM):
        raise ValueError(f'Unknown candidate price rule: {price_rule}')
    source_norm = _text(source_text) if price_rule == _VERBATIM else _normal_name(source_text)
    rows = list(_source_rows(source_text, validated['contracts'])) if price_rule == BID_ROW else []

    kept_contracts = []
    for contract in validated['contracts']:
        ref = contract.get('reference')
        bids = contract.get('bids', [])
        awards = contract.get('awards', [])
        prequalified = contract.get('prequalified', [])
        invited = contract.get('invited_to_tender', [])

        # Rule 3: Remove empty unnumbered ongoing-procurement stubs.
        if (ref is None and not bids and not awards and not prequalified
                and not invited and contract.get('declared_submissions') is None):
            interventions.append({
                'rule': 'ongoing_procurement_empty_stub',
                'contract': None,
                'title': contract.get('title'),
                'reason': 'empty unnumbered contract with no bids, awards, prequalification, or invitations',
            })
            continue

        # Rule 2: Enforce prequalification-only membership.
        tender_participants = (
            {_normal_name(name) for name in invited if isinstance(name, str) and name.strip()}
            | {_normal_name(b['supplier_name']) for b in bids if isinstance(b.get('supplier_name'), str)}
        )
        if prequalified and tender_participants:
            filtered_preq = []
            for name in prequalified:
                if isinstance(name, str) and _normal_name(name) in tender_participants:
                    interventions.append({
                        'rule': 'prequalified_only_membership',
                        'contract': ref,
                        'supplier': name,
                        'reason': 'firm appears in invited_to_tender or bids',
                    })
                else:
                    filtered_preq.append(name)
            contract['prequalified'] = filtered_preq

        # Rule 1: Require literal source evidence for submitted bid prices.
        contract_award_amounts = {
            _text(award['amount_raw'])
            for award in awards
            if isinstance(award.get('amount_raw'), str) and award['amount_raw'].strip()
        }

        for bid in bids:
            amount_raw = bid.get('amount_raw')
            if amount_raw is None:
                continue
            amount_norm = _text(amount_raw)
            evidence = bid.get('amount_evidence')
            reason = None
            if not isinstance(evidence, str) or not evidence.strip():
                reason = 'missing amount_evidence for non-null submitted bid price'
            elif price_rule == BID_ROW:
                if not _quoted_bid_row(bid, ref, rows, source_norm):
                    reason = 'amount_evidence does not ground this supplier and submitted price in a source row'
            else:
                # Keep the original rule for reproducing the frozen November campaign.
                evidence_norm = _text(evidence)
                if evidence_norm not in source_norm:
                    reason = 'amount_evidence is not a verbatim substring of source text'
                elif amount_norm not in evidence_norm:
                    reason = 'amount_raw does not appear inside amount_evidence'
                elif (amount_norm in contract_award_amounts
                      and _is_award_ceiling_quote(evidence_norm, amount_norm)):
                    reason = 'amount_evidence quotes an upset-limit/award-ceiling phrase matching an award amount'
            if reason is not None:
                interventions.append({
                    'rule': 'submitted_price_evidence',
                    'contract': ref,
                    'supplier': bid['supplier_name'],
                    'original_amount': amount_raw,
                    'original_basis': bid.get('amount_basis'),
                    'original_evidence': evidence,
                    'reason': reason,
                })
                bid['amount_raw'] = None
                bid['amount_basis'] = None
                bid['amount_evidence'] = ''

        kept_contracts.append(contract)

    validated['contracts'] = kept_contracts
    return validated, interventions


def prepare_candidate_campaign(cohort_path, output_dir, *, campaign_id, prior_cohorts=(),
                               model=None, effort='high', provider='anthropic'):
    """Offline preparation for a separately versioned evidence-backed candidate campaign."""
    cohort_path, output_dir = Path(cohort_path), Path(output_dir)
    cohort = load_cohort(cohort_path)
    docs = {d['id']: d for d in cohort['documents']}
    held_out = [d['id'] for d in cohort['documents'] if d.get('evaluation_partition') == 'held_out_new_corpora']
    regression = [d['id'] for d in cohort['documents'] if d.get('evaluation_partition') == 'regression']
    if not held_out or not regression or set(held_out) & set(regression) or set(held_out) | set(regression) != set(docs):
        raise ValueError('Cohort must partition cleanly into held_out_new_corpora and regression')

    prior_hashes = {}
    prior_text_hashes = set()
    for p in prior_cohorts:
        p = Path(p)
        key = os.path.relpath(p.resolve(), output_dir.resolve())
        prior_hashes[key] = digest(p.read_bytes())
        prior_cohort = load_cohort(p)
        prior_text_hashes.update(d['text_sha256'] for d in prior_cohort['documents'])

    held_out_text_hashes = {docs[id]['text_sha256'] for id in held_out}
    if held_out_text_hashes & prior_text_hashes:
        raise ValueError('Held-out new-corpora source duplicates a prior cohort input')

    def build(text):
        return candidate_request(text, model=model, effort=effort, provider=provider)

    sample_request = build('')
    runs_dir = output_dir / 'runs'
    run_paths = prepare_trials(
        cohort_path,
        runs_dir,
        campaign_id=campaign_id,
        request_factory=build, provider=provider,
    )
    prefix = (sample_request['input'] if provider == 'openai'
              else sample_request['messages'][0]['content'][0]['text'])
    manifest = {
        'id': campaign_id,
        'cohort_sha256': digest(cohort_path.read_bytes()),
        'prior_cohort_sha256s': prior_hashes,
        'base_prompt_version': EXTRACTOR_VERSION,
        'price_rule': BID_ROW,
        'prompt_version': 'eval-' + digest(prefix.encode())[:12],
        'clarifications_sha256': digest(CANDIDATE_CLARIFICATIONS.encode()),
        'schema_sha256': identity(CANDIDATE_SCHEMA),
        'provider': provider,
        'model': sample_request['model'],
        'effort': effort,
        'modes': ['sync', 'batch'],
        'repeats': 2,
        'partitions': {
            'held_out_new_corpora': held_out,
            'regression': regression,
        },
        'planned_requests': sum(len(json.loads(p.read_text())['attempts']) for p in run_paths),
        'run_paths': [str(p.relative_to(output_dir)) for p in run_paths],
        'settled_policies': {
            'award_tax_basis': 'strictly_local_unknown',
            'ongoing_procurement_scope': 'empty_contracts_array',
        },
        'limitations': [
            ('Purposive source-level holdout across the seven previously absent corpora, not a random archive sample.'
             if cohort['version'] == 1 else
             'Five new Board sources selected for coverage. This sample cannot estimate archive-wide accuracy.'),
            'Agent-reviewed source labels, not independent human adjudication.',
            'Experimental candidate prompt and schema cannot confer production qualification without promotion review.',
        ],
    }
    with (output_dir / 'campaign.manifest').open('x') as stream:
        stream.write(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n')
    return manifest


def _review_counts(row, doc, attempt, root, reviews):
    """Annotate only the count findings from the original, unprojected response."""
    keys = {warning['review_key'] for warning in row['count_discrepancies']} & reviews.keys()
    if not keys:
        return
    frozen = doc.get('count_reviews', {})
    required = {'document_sha256', 'text_sha256', 'response_sha256', 'prompt_version',
                'contract_index', 'flag', 'evidence_pages'}
    for key in keys:
        review = reviews[key]
        if (key in frozen or not isinstance(review, dict) or not required <= review.keys()
                or review.get('document') != doc['id']
                or not review.get('url') or review['url'] != (doc.get('url') or doc.get('source_url'))):
            raise ValueError(f'Invalid or conflicting candidate count review: {key}')

    # Reuse the evaluator's exact count, supplier, page and response checks.
    # The original qualification report, scores and trial files stay untouched.
    supplement = {key: reviews[key] for key in keys}
    checked = _evaluate(dict(doc, count_reviews={**frozen, **supplement}), attempt, root)
    row['count_discrepancies'] = checked['count_discrepancies']


def _token_usage(rows):
    """Sum verified usage. Reasoning is part of output."""
    usage = [row['usage'] for row in rows]
    details = [u.get('output_tokens_details', {}) for u in usage]
    reasoning = [d['reasoning_tokens'] for d in details if 'reasoning_tokens' in d]
    return {
        'responses': len(usage),
        'input_tokens': sum(u['input_tokens'] for u in usage),
        'output_tokens': sum(u['output_tokens'] for u in usage),
        'total_tokens': sum(u['total_tokens'] for u in usage),
        'cached_tokens': sum(u['input_tokens_details']['cached_tokens'] for u in usage),
        'cache_write_tokens': sum(u['input_tokens_details']['cache_write_tokens'] for u in usage),
        'reasoning_reports': len(reasoning),
        'reasoning_tokens': sum(reasoning) if reasoning and len(reasoning) == len(usage) else None,
    }


def _check_billed_usage(attempt, row, *, batch):
    """Validate the billed copy even when a terminal response could not be scored."""
    raw = attempt.get('raw_response')
    charged, usage = row.get('charged_microdollars'), row.get('usage')
    try:
        measured = openai_responses.charge(raw, batch=batch)
    except ValueError:
        # Pending, rejected and unverifiable attempts may have no bill yet.
        if usage is None and (charged is None or (type(charged) is int and charged == 0)):
            return
        raise
    if (identity(raw['usage']) != identity(usage) or attempt.get('dispatch') != 'received'
            or type(charged) is not int or measured != charged):
        raise ValueError(f"Unverified billed usage for {row['document']}")


def summarize_candidate_campaign(root, *, prior_cohorts=(), price_rule=None, count_reviews=None):
    """Reproduce offline prompt-only vs evidence-backed validation measurements."""
    root = Path(root)
    manifest = json.loads((root / 'campaign.manifest').read_text())
    if price_rule is None:
        price_rule = manifest.get('price_rule', _VERBATIM)
    if price_rule not in (_VERBATIM, BID_ROW):
        raise ValueError(f'Unknown candidate price rule: {price_rule}')
    cohort_path = root / 'cohort.json'
    if digest(cohort_path.read_bytes()) != manifest['cohort_sha256']:
        raise ValueError('Frozen candidate cohort changed')
    cohort = load_cohort(cohort_path)
    docs = {d['id']: d for d in cohort['documents']}
    held_out = manifest['partitions']['held_out_new_corpora']
    memberships = {doc_id: name for name, ids in manifest['partitions'].items() for doc_id in ids}
    if (sum(map(len, manifest['partitions'].values())) != len(docs)
            or memberships != {key: doc['evaluation_partition'] for key, doc in docs.items()}):
        raise ValueError('Campaign partition membership changed')

    prior_paths = {root / path for path in manifest['prior_cohort_sha256s']}
    for p in prior_paths.union(prior_cohorts):
        p = Path(p)
        key = os.path.relpath(p.resolve(), root.resolve())
        expected_sha = manifest['prior_cohort_sha256s'].get(key)
        if expected_sha and digest(p.read_bytes()) != expected_sha:
            raise ValueError(f'Prior cohort identity changed: {key}')
        prior = load_cohort(p)
        if {docs[id]['text_sha256'] for id in held_out} & {d['text_sha256'] for d in prior['documents']}:
            raise ValueError('Held-out source duplicates a prior input')

    paths = [root / p for p in manifest['run_paths']]
    report = qualification_report(cohort_path, paths)
    by_run = {run['id']: run for run in report['runs']}

    raw_rows = []
    validated_rows = []
    interventions_log = []
    priced_bids = 0
    request_hashes = {}
    planned = {(mode, repeat) for mode in ('sync', 'batch') for repeat in (1, 2)}
    if manifest['modes'] != ['sync', 'batch'] or manifest['repeats'] != 2:
        raise ValueError('Trial modes or repeats differ from the candidate plan')
    for path in paths:
        run = json.loads(path.read_text())
        if run['cohort_sha256'] != manifest['cohort_sha256']:
            raise ValueError('Trial label identity changed')
        mode, repeat = run['mode'], run['repeat']
        expected = [key for key, doc in docs.items() if repeat == 1 or doc.get('difficult')]
        if ((mode, repeat) not in planned or run['campaign'] != manifest['id']
                or run['id'] != f"{manifest['id']}-{mode}-{repeat}"
                or run['selected_documents'] != expected):
            raise ValueError('Trial identity or selections differ from the candidate plan')
        planned.remove((mode, repeat))
        for row in by_run[run['id']]['documents']:
            doc_id = row['document']
            attempt = run['attempts'].get(doc_id)
            if row['state'] == 'not_selected':
                continue
            observation = dict(run=run['id'], mode=run['mode'], repeat=run['repeat'], **row)
            raw_rows.append(observation)
            if attempt is None:
                validated_rows.append(observation)
                continue
            p = attempt['provenance']
            if (p.get('provider', 'anthropic') != manifest.get('provider', 'anthropic')
                    or p.get('mode') != mode or p.get('model') != manifest['model'] or p.get('effort') != manifest['effort']
                    or p.get('prompt_version') != manifest['prompt_version']
                    or p.get('schema_sha256') != manifest['schema_sha256']):
                raise ValueError('Trial configuration differs from frozen candidate manifest')
            request_hash = p.get('request_sha256')
            if request_hash and request_hashes.setdefault(doc_id, request_hash) != request_hash:
                raise ValueError(f'Inconsistent candidate request identity for {doc_id}')
            if row['state'] in ('success', 'source_review_required') and row.get('provenance_issues'):
                raise ValueError(f'Unverified candidate response provenance for {doc_id}: {row["provenance_issues"]}')
            if manifest.get('provider') == 'openai':
                _check_billed_usage(attempt, row, batch=mode == 'batch')
            if row['state'] == 'success':
                if count_reviews is not None:
                    _review_counts(observation, docs[doc_id], attempt, root, count_reviews)
                priced_bids += sum(b.get('amount_raw') is not None
                                   for c in attempt['extraction']['contracts'] for b in c.get('bids', []))
                source_text = (root / docs[doc_id]['text_path']).read_text()
                validated_ext, interventions = validate_candidate_extraction(
                    attempt['extraction'], source_text, price_rule=price_rule,
                )
                if interventions:
                    interventions_log.append({
                        'run': run['id'], 'mode': run['mode'], 'repeat': run['repeat'],
                        'document': doc_id, 'interventions': interventions,
                    })
                # Never replace the raw model response identity with that of the projection.
                v_row = _evaluate(docs[doc_id], attempt, root, projection=validated_ext)
                validated_rows.append(dict(run=run['id'], mode=run['mode'], repeat=run['repeat'], **v_row))
            else:
                validated_rows.append(observation)

    if planned or len(raw_rows) != manifest['planned_requests']:
        raise ValueError('Trial selections differ from the frozen candidate plan')

    def aggregate(selected):
        scored = [r for r in selected if r['state'] == 'success' and 'metrics' in r]
        exact = {k: sum(r['metrics'][k] for r in scored) for k in ('expected', 'observed', 'correct')}
        exact.update({k: sum(len(r['metrics'][k]) for r in scored) for k in
                      ('omissions', 'attribute_errors', 'false_joins', 'fabrications', 'duplicates')})
        exact['planned_expected'] = sum(len(docs[r['document']]['relations']) for r in selected)
        return dict(
            requests=len(selected),
            states=dict(Counter(r['state'] for r in selected)),
            exact_relations=exact,
            numeric_correct=sum(r['amount_value_metrics']['correct'] for r in scored),
            exact_documents=sum(
                r.get('contracts_match', False)
                and r['metrics']['correct'] == r['metrics']['expected'] == r['metrics']['observed']
                for r in scored
            ),
            charged_microdollars=sum(r.get('charged_microdollars') or 0 for r in selected),
        )

    def with_modes(selected):
        return dict(aggregate(selected), by_mode={
            mode: aggregate([r for r in selected if r['mode'] == mode]) for mode in manifest['modes']
        })

    def summarize_view(rows):
        partitions = {
            name: with_modes([r for r in rows if r['document'] in doc_ids])
            for name, doc_ids in manifest['partitions'].items()
        }
        view = {'total': aggregate(rows), 'partitions': partitions}
        # Preserve the published format of earlier campaigns.
        paired = manifest.get('provider') == 'openai'
        if paired:
            # A control with zero relationships can still yield an extra empty contract.
            view['contract_differences'] = [
                {key: row[key] for key in ('run', 'document', 'contract_extras', 'contract_omissions')}
                for row in rows if row.get('contracts_match') is False
            ]
            view['by_run'] = {run: aggregate([r for r in rows if r['run'] == run]) for run in by_run}
        if price_rule == BID_ROW or paired:
            summarize_corpus = with_modes if paired else aggregate
            view['by_corpus'] = {
                corpus: summarize_corpus([r for r in rows if r['corpus'] == corpus])
                for corpus in sorted({d['corpus'] for d in docs.values()})
            }
        return view

    executed = [r for r in raw_rows if r['state'] in ('success', 'source_review_required')]
    ids = [r['provenance'].get('response_id') for r in executed]
    if len(ids) != len(set(ids)):
        raise ValueError('Every successful trial requires an independent response ID')
    summary = {
        'campaign': manifest['id'],
        'cohort_sha256': manifest['cohort_sha256'],
        'prompt_version': manifest['prompt_version'],
        'schema_sha256': manifest['schema_sha256'],
        'model': manifest['model'],
        'effort': manifest['effort'],
        'settled_policies': manifest['settled_policies'],
        'unique_response_ids': len({i for i in ids if i}),
        'prompt_only': summarize_view(raw_rows),
        'evidence_validated': summarize_view(validated_rows),
        'validation_interventions': interventions_log,
        'production_qualified': report['qualified'],
        'limitations': manifest['limitations'],
    }
    if manifest.get('provider') == 'openai':
        # Only comparison profiles and aggregate usage belong in public output.
        # A full run includes request text and private response identifiers.
        # A missing or repeated reference prevents a source count check. It
        # neither verifies the count nor establishes a numeric discrepancy.
        summary['source_count_checks'] = [
            dict(run=row['run'], document=row['document'], **check)
            for row in raw_rows for check in row.get('source_count_checks', [])
        ]
        summary['thresholds'] = report['thresholds']
        summary['usage'] = report['usage']
        # A valid execution can still await source review. An incomplete
        # generation can incur charges without yielding a scorable extraction.
        summary['tokens_by_mode'] = {
            mode: _token_usage(r for r in executed if r['mode'] == mode) for mode in manifest['modes']
        }
        summary['billed_tokens_by_mode'] = {
            mode: _token_usage(r for r in raw_rows if r['mode'] == mode and r.get('usage') is not None)
            for mode in manifest['modes']
        }
        summary['comparisons'] = {name: data['comparisons'] for name, data in report['corpora'].items()}
    if price_rule == BID_ROW:
        summary['price_rule'] = price_rule
        summary['submitted_prices'] = priced_bids
    if price_rule == BID_ROW or count_reviews is not None:
        # Keep reviews bound to the actual model response, never the projection.
        summary['count_reviews'] = [
            {key: row[key] for key in ('run', 'document', 'count_discrepancies', 'count_declaration_errors')}
            for row in raw_rows if row.get('count_discrepancies') or row.get('count_declaration_errors')
        ]
        summary['unresolved_adjudications'] = {
            corpus: data['unresolved_adjudications'] for corpus, data in report['corpora'].items()
            if data['unresolved_adjudications']
        }
    if count_reviews is not None:
        warnings = [f for row in summary['count_reviews'] for f in row['count_discrepancies']]
        keys = {f['review_key'] for f in warnings}
        resolved = sum(f['resolved'] for f in warnings)
        summary['count_review_summary'] = {
            'warnings': len(warnings), 'distinct_keys': len(keys), 'resolved': resolved,
            'unresolved': len(warnings) - resolved,
            'declaration_errors': sum(len(r['count_declaration_errors']) for r in summary['count_reviews']),
            'unused_review_keys': sorted(count_reviews.keys() - keys),
        }
        if 'source_count_checks' in summary:
            summary['count_review_summary']['unchecked'] = sum(
                check['state'] != 'checked' for check in summary['source_count_checks']
            )
    return summary


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description='Replay a frozen candidate campaign offline, writing only to stdout.')
    parser.add_argument('campaign', type=Path)
    parser.add_argument('--price-rule', choices=(_VERBATIM, BID_ROW), help='Override the original validation rule')
    parser.add_argument('--reviews', type=Path, action='append',
                        help='Show post-trial count decisions without altering scores. Repeat for disjoint files.')
    args = parser.parse_args()
    reviews = load_count_reviews(args.reviews) if args.reviews else None
    result = summarize_candidate_campaign(args.campaign, price_rule=args.price_rule, count_reviews=reviews)
    print(json.dumps(result, indent=2, ensure_ascii=False))

"""Offline, source-bound extraction qualification (#302).

Inputs are reviewed labels and immutable trial artifacts, never derived store rows.
No extraction client, operational database or paid request is opened by this module.
"""

from collections import Counter
import hashlib
import json
from pathlib import Path
import re

from toronto_bids.extract import validate_extraction
from toronto_bids.extraction import _as_count, check_declared_counts


FIELDS = ("supplier", "contract", "stage", "role", "amount", "basis", "status")
STATES = {"success", "pending", "failed", "skipped", "missing"}
# Freeze both inventories. Updating the production registry must not rescore old trials.
REQUIRED_CORPORA = frozenset({"award_summary", "ba_report", "bd_report", "committee", "composite",
                              "ep", "trca", "ttc", "waterfront", "zoo"})
# Main at 2cd267b, plus the separately published Waterfront ledger.
CURRENT_CORPORA = frozenset({"award_summary", "committee", "ep", "tchc", "tpa", "tpl", "tpsb",
                             "trca", "ttc_tmmis", "waterfront", "zoo"})
_COHORT_CORPORA = {1: REQUIRED_CORPORA, 2: CURRENT_CORPORA}


class QualificationEvidenceError(ValueError):
    """The production evidence gate requires review; the model JSON is not malformed."""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def identity(value):
    """Ordered JSON identity: schema property order is part of the request."""
    return digest(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())


def request_prompt_prefix(provenance):
    """Verify an original or explicitly isolated, hash-bound experimental prompt."""
    from toronto_bids.extract import EXTRACTOR_VERSION, build_prompt

    original = build_prompt('')
    experiment = provenance.get('experimental_prompt')
    if experiment is None:
        if provenance.get('prompt_version') != EXTRACTOR_VERSION:
            raise ValueError('Unverified production prompt version')
        return original
    if not isinstance(experiment, dict) or not isinstance(experiment.get('prefix'), str):
        raise ValueError('Malformed experimental prompt profile')
    prefix = experiment['prefix']
    marker = 'DOCUMENT TEXT:\n\n'
    sha = digest(prefix.encode())
    if (experiment.get('base_version') != EXTRACTOR_VERSION or experiment.get('sha256') != sha
            or provenance.get('prompt_version') != 'eval-' + sha[:12]
            or not prefix.startswith(original.removesuffix(marker)) or not prefix.endswith(marker)):
        raise ValueError('Experimental prompt identity changed')
    return prefix


def _text(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Relationship fields must be strings or null")
    return " ".join(value.split())


def _supplier_key(label):
    return label.replace("’", "'").casefold()


def _key(relation):
    values = [_text(relation[f]) for f in FIELDS]
    # Typography and case do not change a supplier; legal suffixes remain significant.
    if not values[0]:
        raise ValueError("Relationship missing supplier")
    values[0] = _supplier_key(values[0])
    return tuple(values)


def relationships(extraction):
    """Keep multiplicity, stage and role; do not merge repeated supplier claims."""
    validate_extraction(extraction)
    result = []
    for contract in extraction["contracts"]:
        reference, stage = contract.get("reference"), contract.get("stage")
        for field, role in (("bids", "bid"), ("awards", "award"),
                            ("prequalified", "prequalified"),
                            ("invited_to_tender", "invited_to_tender")):
            entries = contract.get(field, [])
            if not isinstance(entries, list):
                raise ValueError(f"{field} must be a list")
            for entry in entries:
                if role in {"bid", "award"}:
                    if not isinstance(entry, dict):
                        raise ValueError(f"{field} entry must be an object")
                    supplier = entry["supplier_name"]
                    amount, basis = entry.get("amount_raw"), entry.get("amount_basis")
                    status = entry.get("status") if role == "bid" else None
                else:
                    supplier, amount, basis, status = entry, None, None, None
                relation = dict(zip(FIELDS, (supplier, reference, stage, role, amount, basis, status)))
                _key(relation)
                result.append(relation)
    return result


def waterfront_relationships(doc, extraction, base):
    """Score the actual publication path, retaining every refused raw award."""
    from toronto_bids.sources.waterfront import parse_publication, verified_claims

    validate_extraction(extraction)
    rows = [r for r in parse_publication((base / doc['publication_path']).read_bytes())
            if r['publication_month'] == doc['publication_month']]
    observations = []
    try:
        _, errors = verified_claims(rows, extraction, observations=observations)
    except ValueError as exc:
        raise QualificationEvidenceError(str(exc)) from exc
    relations = []
    for observation in observations:
        contract = extraction['contracts'][observation['contract_index']]
        award = contract['awards'][observation['award_index']]
        if observation['disposition'] in {'admitted', 'duplicate'}:
            supplier, reference, amount = (observation[k] for k in ('supplier', 'publication_key', 'amount'))
        else:
            supplier, reference, amount = award['supplier_name'], contract.get('reference'), award.get('amount_raw')
        # The publication path stores supplier/value/source-block evidence, not a
        # model's invented reference, tax basis or tender status.
        relations.append(dict(zip(FIELDS, (supplier, reference, 'single_stage', 'award', amount, None, None))))
    unsupported = [r for r in relationships(extraction) if r['role'] != 'award']
    relations.extend(unsupported)
    return relations, errors


def score(expected, actual):
    """Exact full-relation metrics, with disjoint categories for surplus claims."""
    truth = Counter(_key(r) for r in expected)
    observed = Counter(_key(r) for r in actual)
    missing, extra = truth - observed, observed - truth
    errors = {k: [] for k in ("false_joins", "attribute_errors", "fabrications", "duplicates")}
    for key, count in extra.items():
        if key in truth:
            category = "duplicates"
        elif any(key[:4] == other[:4] for other in truth):
            category = "attribute_errors"
        elif any(key[0] == other[0] for other in truth):
            category = "false_joins"
        else:
            category = "fabrications"
        errors[category].extend([dict(zip(FIELDS, key))] * count)
    tp = sum((truth & observed).values())
    return {
        "expected": sum(truth.values()), "observed": sum(observed.values()),
        "correct": tp, "precision": tp / sum(observed.values()) if observed else 1.0,
        "recall": tp / sum(truth.values()) if truth else 1.0,
        "omissions": [dict(zip(FIELDS, k)) for k, n in missing.items() for _ in range(n)],
        **errors,
    }


def _amount_values(relations):
    """Supplement exact raw comparisons with the archive's existing strict parsers.

    No new money parser or relaxed qualification threshold: rates, foreign money
    and malformed values keep their literals. Bid-table footnotes follow the
    same established parse_bid_price rule as normal archive ingestion.
    """
    from toronto_bids.amount import parse_amount, parse_bid_price

    result = []
    for relation in relations:
        parser = parse_bid_price if relation['role'] == 'bid' else parse_amount
        numeric = parser(relation['amount'])
        amount = repr(numeric) if numeric is not None else relation['amount']
        result.append({**relation, 'amount': amount})
    return result


def load_cohort(path):
    path = Path(path)
    cohort = json.loads(path.read_text())
    version = cohort.get("version")
    if type(version) is not int or version not in _COHORT_CORPORA:
        raise ValueError("Unsupported qualification cohort version")
    required = _COHORT_CORPORA[version]
    if version == 2 and set(cohort["thresholds"]) != required:
        raise ValueError("Version 2 requires thresholds for all current corpora")
    ids = [d["id"] for d in cohort["documents"]]
    if len(ids) != len(set(ids)) or not ids:
        raise ValueError("Cohort document IDs must be unique and nonempty")
    for name, threshold in cohort["thresholds"].items():
        if name not in required or threshold != {
            "precision": 1.0, "recall": 1.0, "modes": ["sync", "batch"], "difficult_repeats": 2,
        }:
            raise ValueError("Qualification requires exact relations, both modes and difficult repeats")
    for doc in cohort["documents"]:
        if doc["corpus"] not in cohort["thresholds"]:
            raise ValueError(f"Missing predeclared threshold: {doc['corpus']}")
        # Missing files stay in the denominator; changed held bytes invalidate the review.
        source = path.parent / doc["text_path"]
        if source.exists() and digest(source.read_bytes()) != doc["text_sha256"]:
            raise ValueError(f"Source text hash changed: {doc['id']}")
        if doc['corpus'] == 'waterfront' and doc.get('publication_path'):
            from toronto_bids.sources.waterfront import parse_publication, extraction_text

            publication = (path.parent / doc['publication_path']).read_bytes()
            if digest(publication) != doc['document_sha256']:
                raise ValueError(f"Publication hash changed: {doc['id']}")
            rows = [r for r in parse_publication(publication)
                    if r['publication_month'] == doc['publication_month']]
            if source.exists() and extraction_text(doc['publication_month'], rows) != source.read_text():
                raise ValueError(f"Publication/input text mismatch: {doc['id']}")
        if doc["review_status"] == "reviewed":
            if not source.exists():
                continue
            evidence_text = source.read_text()
            for supplement in doc.get('additional_evidence', []):
                held = (path.parent / supplement['text_path']).read_bytes()
                if digest(held) != supplement['text_sha256']:
                    raise ValueError(f"Supplementary evidence hash changed: {doc['id']}")
                if supplement.get('pdf_path') and digest((path.parent / supplement['pdf_path']).read_bytes()) != supplement['held_pdf_sha256']:
                    raise ValueError(f"Supplementary PDF hash changed: {doc['id']}")
                evidence_text += '\n' + held.decode('utf-8')
            text = _text(evidence_text)
            for relation in doc["relations"]:
                _key(relation)
                if not relation.get("evidence") or any(_text(q) not in text for q in relation["evidence"]):
                    raise ValueError(f"Missing literal source evidence: {doc['id']}")
            for count in doc.get('source_counts', []):
                if (count['reference'] not in doc['contracts'] or type(count['submissions']) is not int
                        or count['submissions'] < 0 or not count.get('evidence')
                        or any(_text(q) not in text for q in count['evidence'])):
                    raise ValueError(f"Invalid independent count evidence: {doc['id']}")
            aliases = doc.get('reference_aliases', [])
            if len({a['alias'] for a in aliases}) != len(aliases):
                raise ValueError(f"Ambiguous reviewed reference alias: {doc['id']}")
            for alias in aliases:
                if (alias['canonical'] not in doc['contracts'] or not alias.get('evidence')
                        or any(_text(q) not in text for q in alias['evidence'])):
                    raise ValueError(f"Unbound reference alias: {doc['id']}")
            supplier_aliases = doc.get('supplier_aliases', [])
            if len({_text(a['alias']).casefold() for a in supplier_aliases}) != len(supplier_aliases):
                raise ValueError(f"Ambiguous reviewed supplier alias: {doc['id']}")
            for alias in supplier_aliases:
                if (alias['canonical'] not in {r['supplier'] for r in doc['relations']}
                        or not alias.get('evidence') or any(_text(q) not in text for q in alias['evidence'])):
                    raise ValueError(f"Unbound supplier alias: {doc['id']}")
            if not doc.get("review_notes"):
                raise ValueError(f"Missing review notes: {doc['id']}")
        elif doc["review_status"] != "pending":
            raise ValueError("Invalid review status")
    return cohort


def verify_openai_request(p, *, text=None):
    """Bind a direct Responses body to a reviewed profile before dispatch and scoring."""
    from toronto_bids import openai_responses
    from toronto_bids.qualification_candidate import candidate_request

    request = p["request"]
    if text is None:
        text = request.get("input", "").removeprefix(request_prompt_prefix(p))
    expected = candidate_request(text, provider='openai', model=p["model"], effort=p["effort"])
    if (p.get("provider") != "openai" or p["model"] != openai_responses.MODEL
            or request_prompt_prefix(p) + text != request.get("input")
            or digest(text.encode()) != p["text_sha256"]
            or identity(request) != p["request_sha256"] or identity(expected) != p["request_sha256"]
            or identity(expected["text"]["format"]["schema"]) != p["schema_sha256"]):
        raise ValueError("Prepared OpenAI request changed; create a new trial")


def _provenance(doc, attempt, extraction, text):
    """Unknown historical request identities remain unknown, never reconstructed as proof."""
    p = attempt.get("provenance", {})
    required = ("document_sha256", "text_sha256", "prompt_version", "model", "effort",
                "schema_sha256", "request_sha256", "mode", "response_sha256", "response_id")
    issues = [f"missing {field}" for field in required if not p.get(field)]
    if p.get("text_sha256") != doc["text_sha256"]:
        issues.append("text identity mismatch")
    if doc.get("document_sha256") and p.get("document_sha256") != doc["document_sha256"]:
        issues.append("document identity mismatch")
    if p.get("mode") not in {"sync", "batch"}:
        issues.append("unknown execution mode")
    if p.get("response_sha256") != identity(extraction):
        issues.append("response identity mismatch")
    openai = p.get("provider") == "openai"
    if openai:
        try:
            verify_openai_request(p, text=text)
        except (AttributeError, KeyError, TypeError, ValueError):
            issues.append("OpenAI request identity mismatch")
    elif p.get("request"):
        request = p["request"]
        if identity(request) != p.get("request_sha256"):
            issues.append("request identity mismatch")
        if identity(request.get("output_config", {}).get("format", {}).get("schema")) != p.get("schema_sha256"):
            issues.append("schema identity mismatch")
        if request.get("model") != p.get("model") or request.get("output_config", {}).get("effort") != p.get("effort"):
            issues.append("request configuration mismatch")
        messages = request.get("messages", [])
        content = messages[0].get("content", []) if len(messages) == 1 else []
        try:
            expected_prompt = request_prompt_prefix(p) + text
        except ValueError:
            expected_prompt = None
        if (len(messages) != 1 or messages[0].get("role") != "user"
                or not isinstance(content, list)
                or any(b.get("type") != "text" for b in content)
                or "".join(b.get("text", "") for b in content) != expected_prompt):
            issues.append("request prompt/text identity unverified")
    else:
        issues.append("exact request not retained")
    usage = attempt.get("usage") or {}
    if any(type(usage.get(k)) is not int or usage[k] < 0 for k in ("input_tokens", "output_tokens")):
        issues.append("measured usage missing or invalid")
    if type(attempt.get("charged_microdollars")) is not int or attempt["charged_microdollars"] < 0:
        issues.append("measured charge missing or invalid")
    raw = attempt.get('raw_response')
    if not isinstance(raw, dict):
        issues.append('raw OpenAI response not retained' if openai else 'raw Claude response not retained')
    else:
        from toronto_bids import openai_responses
        from toronto_bids.claude import _charge, parse_response

        if raw.get('id') != p.get('response_id') or raw.get('model') != p.get('model'):
            issues.append('raw response identity/model mismatch')
        if raw.get('usage') != attempt.get('usage'):
            issues.append('raw usage mismatch')
        try:
            parsed = (openai_responses.parse_response(raw, schema=p['request']['text']['format']['schema'],
                                                      effort=p['effort'])
                      if openai else parse_response(raw))
            if parsed != extraction:
                issues.append('parsed extraction differs from raw response')
            batch = p.get('mode') == 'batch'
            if openai:
                charge = openai_responses.charge(raw, batch=batch)
            else:
                charge = _charge(p.get('model'), raw.get('usage'))
                if batch:
                    charge = (charge + 1) // 2
            if charge != attempt.get('charged_microdollars'):
                issues.append('reported charge differs from reviewed usage rates')
        except (KeyError, TypeError, ValueError) as exc:
            issues.append(f'raw response/usage refused: {exc}')
    return issues


def _evaluate(doc, attempt, base, *, projection=None):
    row = {"document": doc["id"], "corpus": doc["corpus"],
           "scope_complete": doc.get('scope_complete', True),
           "input_scope": doc.get('input_scope', 'selected document'),
           "state": attempt.get("state", "missing"), "reason": attempt.get("reason"),
           'dispatch': attempt.get('dispatch'),
           'experimental_prompt': bool(attempt.get('provenance', {}).get('experimental_prompt')),
           "provenance": attempt.get("provenance", {}), "usage": attempt.get("usage"),
           "charged_microdollars": attempt.get("charged_microdollars")}
    if row["state"] not in STATES:
        raise ValueError(f"Unknown attempt state: {row['state']}")
    if not (base / doc["text_path"]).exists():
        row.update(state="missing", reason="source text missing")
    if row["state"] != "success":
        return row
    if doc["review_status"] != "reviewed":
        row.update(state="unreviewed", reason="independent source review pending")
        return row
    try:
        extraction = attempt["extraction"]
        row["provenance_issues"] = _provenance(doc, attempt, extraction, (base / doc["text_path"]).read_text())
        if projection is not None:
            extraction = projection
            row['projection_sha256'] = identity(projection)
        source_errors = []
        if doc['corpus'] == 'waterfront':
            actual, source_errors = waterfront_relationships(doc, extraction, base)
        else:
            actual = relationships(extraction)
        aliases = {_text(a['alias']): a['canonical'] for a in doc.get('reference_aliases', [])}
        supplier_aliases = {_text(a['alias']).casefold(): a['canonical'] for a in doc.get('supplier_aliases', [])}
        row['reference_normalizations'] = []
        row['supplier_normalizations'] = []
        for relation in actual:
            literal = _text(relation['contract'])
            if literal in aliases:
                row['reference_normalizations'].append({'literal': relation['contract'], 'canonical': aliases[literal]})
                relation['contract'] = aliases[literal]
            supplier = _text(relation['supplier']).casefold()
            if supplier in supplier_aliases:
                row['supplier_normalizations'].append({'literal': relation['supplier'],
                                                       'canonical': supplier_aliases[supplier]})
                relation['supplier'] = supplier_aliases[supplier]
        expected_relations = []
        row['label_supplier_normalizations'] = []
        for labelled in doc['relations']:
            expected = dict(labelled)
            supplier = _text(expected['supplier']).casefold()
            if supplier in supplier_aliases:
                row['label_supplier_normalizations'].append({'literal': expected['supplier'],
                                                             'canonical': supplier_aliases[supplier]})
                expected['supplier'] = supplier_aliases[supplier]
            expected_relations.append(expected)
        row['source_errors'] = source_errors
        row["metrics"] = score(expected_relations, actual)
        row['amount_value_metrics'] = score(_amount_values(expected_relations), _amount_values(actual))
        row["response_identity"] = identity(sorted((_key(r) for r in actual), key=repr))
        expected_refs = Counter(_text(r) for r in doc["contracts"])
        actual_refs = (Counter(list(dict.fromkeys(r['contract'] for r in actual))) if doc['corpus'] == 'waterfront'
                       else Counter(aliases.get(_text(c.get('reference')), _text(c.get('reference')))
                                    for c in extraction['contracts']))
        row["contracts_match"] = expected_refs == actual_refs
        row["contract_omissions"] = list((expected_refs - actual_refs).elements())
        row["contract_extras"] = list((actual_refs - expected_refs).elements())
        row["count_discrepancies"] = []
        # Count reviews always describe the original response, even when
        # relationship scoring uses a separately validated projection.
        response = attempt["extraction"]
        flags = _count_review_flags(response)
        row['source_count_checks'] = []
        row['count_declaration_errors'] = []
        for source_count in doc.get('source_counts', []):
            reference, expected = source_count['reference'], source_count['submissions']
            contracts = [(i, c) for i, c in enumerate(response['contracts'])
                         if aliases.get(_text(c.get('reference')), _text(c.get('reference'))) == reference]
            if len(contracts) != 1:
                row['source_count_checks'].append({'reference': reference, 'expected': expected,
                                                 'state': 'contract_missing_or_ambiguous'})
                continue
            index, contract = contracts[0]
            # An explicit non-response is a relationship but cannot fill a submission.
            actual = sum(bid.get('status') != 'no_bid' for bid in contract.get('bids', []))
            declaration = contract.get('declared_submissions')
            row['source_count_checks'].append({'reference': reference, 'expected': expected,
                                             'actual': actual, 'model_declaration': declaration, 'state': 'checked'})
            if declaration != expected:
                row['count_declaration_errors'].append({'reference': reference,
                                                       'expected': expected, 'model_declaration': declaration})
            flag = {'reference': reference, 'declared': expected, 'actual': actual, 'delta': actual - expected}
            # A raw row count can include a "no_bid". Replace that shortfall once,
            # retaining any separate discrepancy with the model's own declaration.
            flags = [(i, f) for i, f in flags
                     if i != index or f['declared'] != expected or f['actual'] == actual]
            already_flagged = any(i == index and f['declared'] == expected for i, f in flags)
            if actual < expected and not already_flagged:
                flags.append((index, {**flag, 'basis': 'independent_source'}))
        for index, flag in flags:
            # Reviews bind the source, response, reference and exact counts. A changed
            # response cannot silently inherit a previous subset justification.
            binding = {"text_sha256": doc["text_sha256"], "response_sha256": identity(response), "flag": flag}
            key = identity(binding)
            review = doc.get("count_reviews", {}).get(key)
            resolved = count_review_resolved(
                review, (base / doc["text_path"]).read_text(), contract=response['contracts'][index],
                multiple_contracts=len(response["contracts"]) > 1, contract_index=index,
                document_sha256=doc.get('document_sha256'),
                prompt_version=row['provenance'].get('prompt_version'), **binding,
            )
            row["count_discrepancies"].append({**flag, "review_key": key,
                                               "review": review, "resolved": resolved})
    except QualificationEvidenceError as exc:
        row.update(state='source_review_required', reason=str(exc))
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        row.update(state="malformed", reason=str(exc))
    return row


def _compare_modes(profile, extended):
    """Compare the parsed response separately from the two scored projections."""
    known = all(profile['configuration'].values())
    modes = {}
    paired = known
    identities = set()
    variants = {}
    for mode in ('sync', 'batch'):
        samples = profile[mode]
        ids = {r['provenance'].get('response_id') for r in samples} - {None, ''}
        paired &= bool(samples) and not any(r.get('provenance_issues') for r in samples)
        paired &= len(ids) == len(samples) and ids.isdisjoint(identities)
        identities.update(ids)
        variants[mode] = {
            'raw_extraction': {r['provenance']['response_sha256'] for r in samples
                               if r['provenance'].get('response_sha256')},
            # All repeats have the same labels. Deviations from that fixed
            # multiset describe contract multiplicity without inventing row IDs.
            'contract': {identity([sorted(r['contract_omissions'], key=repr), sorted(r['contract_extras'], key=repr)])
                         for r in samples if 'contracts_match' in r},
            'relationship': {r['response_identity'] for r in samples if 'response_identity' in r},
        }
        modes[mode] = {'observations': len(samples), 'distinct_response_ids': len(ids),
                       **{name + '_variants': len(values) for name, values in variants[mode].items()}}

    # The v1 and December v2 reports used relationship agreement. An OpenAI
    # repeat for the same document must not change another profile's metric.
    if not extended and not any(
        r["provenance"].get("provider") == "openai" for mode in modes for r in profile[mode]
    ):
        for mode in modes.values():
            mode.pop('contract_variants')
        a, b = variants['sync']['relationship'], variants['batch']['relationship']
        return {'configuration': profile['configuration'], 'modes': modes, 'request_identity_known': known,
                'sync_batch_exact_agreement': len(a) == 1 and a == b if known and a and b else None}

    def agree(name):
        sync, batch = variants['sync'][name], variants['batch'][name]
        unavailable = name != 'raw_extraction' and any(
            r['state'] != 'success' for mode in modes for r in profile[mode]
        )
        if not paired or not sync or not batch or unavailable:
            return None
        return len(sync) == len(batch) == 1 and sync == batch

    return {'configuration': profile['configuration'], 'modes': modes, 'request_identity_known': known,
            'sync_batch_exact_agreement': agree('raw_extraction'),
            'sync_batch_contract_agreement': agree('contract'),
            'sync_batch_relationship_agreement': agree('relationship')}


def qualification_report(cohort_path, run_paths, *, compare_outputs=False):
    """Compare parsed outputs for OpenAI profiles or by request. Keep historical reports reproducible."""
    cohort_path = Path(cohort_path)
    cohort = load_cohort(cohort_path)
    docs = {d["id"]: d for d in cohort["documents"]}
    runs, run_ids = [], set()
    for path in run_paths:
        raw = Path(path).read_bytes()
        run = json.loads(raw)
        if run["id"] in run_ids:
            raise ValueError("Run IDs must be unique; repeats require separate runs")
        run_ids.add(run["id"])
        attempts = run["attempts"]
        if set(attempts) - docs.keys():
            raise ValueError("Run contains documents outside the selected cohort")
        membership = run.get('selected_documents', list(docs))
        if set(membership) - docs.keys() or set(attempts) - set(membership):
            raise ValueError('Invalid predeclared trial membership')
        rows = []
        for doc in docs.values():
            if doc['id'] in membership:
                rows.append(_evaluate(doc, attempts.get(doc['id'], {'state': 'missing', 'reason': 'not in run'}),
                                      cohort_path.parent))
            else:
                rows.append({'document': doc['id'], 'corpus': doc['corpus'], 'state': 'not_selected',
                             'reason': 'outside predeclared trial membership', 'charged_microdollars': None})
        runs.append({"id": run["id"], "artifact_sha256": digest(raw), "documents": rows})
    corpora = {}
    for corpus in sorted(_COHORT_CORPORA[cohort["version"]]):
        selected = [d for d in docs.values() if d["corpus"] == corpus]
        rows = [r for run in runs for r in run["documents"] if r["corpus"] == corpus]
        metrics = [r["metrics"] for r in rows if "metrics" in r and r["state"] == "success"]
        counts = {k: sum(m[k] for m in metrics) for k in ("expected", "observed", "correct")}
        counts.update({k: sum(len(m[k]) for m in metrics) for k in
                       ("omissions", "false_joins", "attribute_errors", "fabrications", "duplicates")})
        counts["precision"] = (counts["correct"] / counts["observed"] if counts["observed"]
                               else 1.0 if metrics else None)
        counts["recall"] = (counts["correct"] / counts["expected"] if counts["expected"]
                            else 1.0 if metrics else None)
        qualified = bool(selected and runs and all(d.get('scope_complete', True) for d in selected))
        comparisons = []
        for doc in selected:
            observations = [r for r in rows if r["document"] == doc["id"]]
            complete = [r for r in observations if r['state'] in ('success', 'source_review_required')
                        and not r.get('provenance_issues')]
            groups = {}
            for r in complete:
                p = r["provenance"]
                config = tuple(p[k] for k in ("prompt_version", "model", "effort", "schema_sha256", "request_sha256"))
                group = groups.setdefault(config, {"sync": set(), "batch": set()})
                group[p["mode"]].add(p["response_id"])
            modes = Counter(r["provenance"]["mode"] for r in complete)
            repeats = 2 if doc.get("difficult") else 1
            coverage = any(all(len(g[m]) >= repeats for m in ("sync", "batch"))
                           and not (g["sync"] & g["batch"]) for g in groups.values())
            signatures = {r["response_identity"] for r in observations if r["state"] == "success"}
            profiles = {}
            for r in observations:
                if r['state'] not in ('success', 'source_review_required'):
                    continue
                p = r['provenance']
                fields = ('prompt_version', 'model', 'effort', 'schema_sha256', 'request_sha256')
                key = tuple(p.get(k) for k in fields)
                profile = profiles.setdefault(key, {'configuration': dict(zip(fields, key)),
                                                     'sync': [], 'batch': []})
                if p.get('mode') in ('sync', 'batch'):
                    profile[p['mode']].append(r)
            comparisons_by_profile = [_compare_modes(profile, compare_outputs) for profile in profiles.values()]
            comparisons.append({"document": doc["id"], "proven_modes": dict(modes),
                                "required_per_mode": repeats, "covered": coverage,
                                'relationship_evaluation_complete': bool(observations) and all(
                                    r['state'] in ('success', 'not_selected') for r in observations),
                                "distinct_relationship_outputs": len(signatures),
                                'profiles': comparisons_by_profile})
            qualified &= coverage
        # Every retained failed/incomplete trial stays visible and prevents a blanket pass.
        for row in rows:
            if row['state'] == 'not_selected':
                continue
            m = row.get("metrics", {})
            qualified &= (row["state"] == "success" and not row.get("provenance_issues")
                          and not row.get('experimental_prompt')
                          and row.get("contracts_match", False)
                          and m.get("precision") == 1 and m.get("recall") == 1
                          and not row.get('source_errors')
                          and not row.get('count_declaration_errors')
                          and not any(not f["resolved"] for f in row.get("count_discrepancies", [])))
        unresolved = [a for d in selected for a in d.get("adjudications", []) if a["status"] == "unresolved"]
        qualified &= not unresolved
        corpora[corpus] = {"selected": len(selected),
                           "reviewed_selected": sum(d["review_status"] == "reviewed" for d in selected),
                           "scored_document_attempts": len(metrics),
                           "selected_reviewed_relationships": sum(len(d["relations"]) for d in selected
                                                                  if d["review_status"] == "reviewed"),
                           "states": dict(Counter(r["state"] for r in rows)),
                           "metrics": counts, "comparisons": comparisons,
                           "unresolved_adjudications": unresolved, "qualified": bool(qualified)}
        value_metrics = [r['amount_value_metrics'] for r in rows if r['state'] == 'success']
        corpora[corpus]['amount_value_matches'] = {
            'expected': sum(m['expected'] for m in value_metrics),
            'observed': sum(m['observed'] for m in value_metrics),
            'correct': sum(m['correct'] for m in value_metrics),
        }
    all_rows = [r for run in runs for r in run['documents']]
    charges = [r['charged_microdollars'] for r in all_rows
               if type(r['charged_microdollars']) is int and r['charged_microdollars'] >= 0]
    from importlib import resources

    review_bytes = resources.files('toronto_bids.data').joinpath('publication_award_evidence.json').read_bytes()
    return {"version": 1, "cohort_sha256": digest(cohort_path.read_bytes()),
            'publication_recipient_registry_sha256': digest(review_bytes),
            "thresholds": cohort["thresholds"], "selected": len(docs), "runs": runs,
            "corpora": corpora, "qualified": all(c["qualified"] for c in corpora.values()),
            "usage": {"known_charged_microdollars": sum(charges),
                      'unattempted_inputs': sum(r['state'] in ('missing', 'not_selected') for r in all_rows),
                      'prepared_not_sent': sum(r.get('dispatch') == 'prepared' for r in all_rows),
                      "attempts_without_charge": sum(r['charged_microdollars'] is None
                          and r['state'] not in ('missing', 'not_selected')
                          and r.get('dispatch') != 'prepared' for r in all_rows)}}


def _count_review_flags(extraction):
    """Distinguish repeated shortfalls without invalidating unique legacy reviews."""
    indexed = [(index, flag) for index, contract in enumerate(extraction["contracts"])
               for flag in check_declared_counts({"contracts": [contract]})]
    counts = Counter(identity(flag) for _, flag in indexed)
    # References can repeat or be absent. The full response hash already binds
    # contract order, so its zero-based index distinguishes even identical rows.
    return [(index, {**flag, "contract_index": index} if counts[identity(flag)] > 1 else flag)
            for index, flag in indexed]


def _page_contains(page, quote):
    """A quote must not turn 1234 or 123-PP into an apparent reference to 123."""
    phrase = _text(quote)
    start = r"(?<![\w‐‑–-])" if phrase[0].isalnum() else ""
    end = r"(?![\w‐‑–-])" if phrase[-1].isalnum() else ""
    return re.search(start + re.escape(phrase) + end, _text(page)) is not None


def _quotes_reference(reference, quote):
    """Keep the call type and complete identifiers in order within one passage."""
    def words(value):
        return re.findall(r"[^\W_]+(?:-[^\W_]+)*-?", re.sub("[‐‑–]", "-", value.casefold()))

    # A meeting date can interrupt a City call and contract number. Other
    # columns can interrupt a project title or a hyphenated code at a line break.
    wanted = words(reference)
    tokens = iter(words(quote))
    for word in wanted:
        for token in tokens:
            if token == word:
                break
            if token.endswith("-") and word.startswith(token):
                word = word[len(token):]  # e.g. "25061-" followed by "PP" on the next line
        else:
            return False
    return bool(wanted)


def _selected_site(row, headings, first, second, selected):
    """Read one call, the submitted and opened counts, the price and the whole vendor cell."""
    opened, price, reference, start, stop = selected
    vendor = headings.get("vendor")
    if not vendor or not start <= vendor.start() < vendor.end() <= stop:
        return False
    line = first.string
    if (line != row[0] or not line[start:stop].strip() or second[0] != str(opened)
            or line[second.end():].split()[:1] != [price] or any("$" in part for part in row[1:])):
        return False
    # In these tables columns are separated by at least two spaces. Do
    # not accept a slice that silently drops a name prefix or legal suffix.
    for part in row:
        cell = part[start:stop].strip()
        if cell:
            left = part.index(cell, start, stop)
            right = left + len(cell)
            if part[max(0, left - 2):left].strip() or part[right:right + 2].strip():
                return False
    # An address or a price can contain the same number as another call.
    limit = min(headings["submitted"].start(), first.start())
    prefix = " ".join(part[:limit] for part in row)
    calls = re.compile(r"\b(?:RFQ|RFP|RFPQ)\b", re.I)
    return (len(calls.findall(prefix)) == 1 and calls.search(line[:limit]) is not None
            and _quotes_reference(reference, prefix))


def _row_count(header, row, declared, *, selected=None):
    if declared is None:
        return True
    # In the Housing schedules only the pair under Submitted and Envelopes
    # Opened counts. A date, term or street number can repeat either value.
    headings = {m[0].casefold(): m for line in header
                for m in re.finditer(r"\b(?:submitted|envelopes|opened|vendor)\b", line, re.I)}
    if "envelopes" not in headings:
        return selected is None and str(declared) in " ".join(row).split()
    if not {"submitted", "opened"} <= headings.keys():
        return False

    submitted, envelopes = headings["submitted"], headings["envelopes"]
    pairs = []
    for line in row:
        # Some centered single digits touch the left edge of their heading.
        cells = [m for m in re.finditer(r"\S+", line)
                 if m.end() >= submitted.start() and m.start() < envelopes.end()]
        if len(cells) == 2 and all(cell[0].isdecimal() for cell in cells):
            first, second = cells
            if first.start() < submitted.end() <= second.start() + 1:
                if selected is not None and not _selected_site(row, headings, first, second, selected):
                    return False
                pairs.append((first[0], second[0]))
    return len(pairs) == 1 and pairs[0][0] == str(declared) and int(pairs[0][1]) <= declared


def _vendor_quote(review, text, reference, contract, *, bid_index=0, opened=None) -> str | None:
    """Read the named supplier from a quoted row of a fixed-width PDF transcript."""
    column = review["vendor_column"]
    if not isinstance(column, dict) or not review.get("text_sha256") or not review.get("evidence_pages"):
        return None
    fields = ("page", "first_line", "last_line", "start", "stop")
    if any(type(column.get(k)) is not int for k in fields):
        return None
    # Physical pages and lines start at one. Column positions use Python slices.
    page, first, last, start, stop = (column[k] for k in fields)
    if page not in review["evidence_pages"] or not 0 <= start < stop:
        return None
    lines = text.split("\f")[page - 1].splitlines()
    if not 1 <= first <= last <= len(lines):
        return None
    row = lines[first - 1:last]
    if opened is not None and last < len(lines):
        # The supplier or location can continue on another line.
        following = lines[last]
        if following[start:].strip() and "$" not in following:
            return None
    # A vendor can win several sites under the same number. Keep this row's
    # count and any quoted price together, including when the name wraps.
    quote = _text(" ".join(row))
    count = _as_count(contract.get("declared_submissions"))
    price = contract["bids"][bid_index].get("amount_raw")
    if price is not None and (not isinstance(price, str) or not price.strip()):
        return None
    selected = (opened, price, reference, start, stop) if opened is not None else None
    if not _row_count(lines[:first - 1], row, count, selected=selected):
        return None
    if price is not None and f" {_text(price)} " not in f" {quote} ":
        return None
    if reference and not _quotes_reference(reference, quote):
        return None
    if _text(" ".join(line[start:stop] for line in row)) != review.get("named_bidder"):
        return None
    for p, q in zip(review["evidence_pages"], review["evidence"]):
        if p == page and _text(q) == quote:
            return quote
    return None


def _vendor_rows(review, text, contract, binding):
    """Check every selected site against a separate row, including repeat suppliers."""
    required = {"contract_index", "url", "document_sha256", "prompt_version", "response_sha256", "flag"}
    if (review["disposition"] != "published_subset" or not isinstance(contract, dict)
            or not required <= review.keys() & binding.keys()
            or any(k in review for k in ("named_bidder", "named_bidders", "vendor_column"))):
        return False
    sites, bids = review["vendor_rows"], contract.get("bids")
    reference = contract.get("reference")
    count = _as_count(contract.get("declared_submissions"))
    if (not isinstance(sites, list) or not isinstance(bids, list) or len(sites) != len(bids)
            or count is None or not 2 <= len(sites) < count
            or not isinstance(reference, str) or not reference.strip()):
        return False
    previous = (0, 0)
    seen = set()
    for i, (site, bid) in enumerate(zip(sites, bids)):
        if (not isinstance(site, dict) or set(site) != {"named_bidder", "vendor_column", "opened"}
                or not isinstance(bid, dict) or type(site["opened"]) is not int or site["opened"] < 1
                or not isinstance(site["named_bidder"], str) or not site["named_bidder"].strip()
                or bid.get("status") not in (None, "not_stated", "compliant")
                or site["named_bidder"] != bid.get("supplier_name") or not bid.get("amount_raw")):
            return False
        quote = _vendor_quote(review | site, text, reference, contract, bid_index=i, opened=site["opened"])
        if not quote or quote in seen:
            return False
        seen.add(quote)
        column = site["vendor_column"]
        if (column["page"], column["first_line"]) <= previous:
            return False
        previous = (column["page"], column["last_line"])
    return True


def _minutes_evidence(review, text, url, parent):
    """Bind a Police Board report slice to its original minutes and physical pages."""
    if (parent is None or not isinstance(url, str) or review.get("url") != url
            or "url_aliases" in review or not review.get("evidence_pages")
            or not review.get("text_sha256") or review.get("document_sha256") != review["text_sha256"]):
        return False
    match = re.fullmatch(r"https://tpsb\.ca/[^?#\s]+\.pdf#page=([1-9][0-9]*)", url)
    sha, full_text = parent
    if (not match or not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{64}", sha)
            or full_text is not None and not isinstance(full_text, str)
            or review.get("minutes_pdf_sha256") != sha):
        return False
    numbers = review.get("minutes_pdf_pages")
    if not isinstance(numbers, list) or len(numbers) != len(review["evidence"]):
        return False
    # The archive normally holds a digest-only parent. The slice's added
    # meeting header cannot establish a quotation on its first PDF page.
    first_page = text.partition("\f")[0]
    if first_page.startswith("Toronto Police Service Board — Public Minutes"):
        first_page = first_page.partition("\n\n")[2]
    pages = full_text.split("\f") if full_text is not None else None
    for local, physical, quote in zip(review["evidence_pages"], numbers, review["evidence"]):
        if type(physical) is not int or str(physical - local + 1) != match[1]:
            return False
        if local == 1 and _text(quote) not in _text(first_page):
            return False
        if pages is not None and (physical > len(pages) or _text(quote) not in _text(pages[physical - 1])):
            return False
    return True


def _report_evidence(source, record, primary_url, primary_sha):
    """A second publication can confirm an ambiguous count without a model response."""
    if not isinstance(source, dict) or record is None:
        return False
    url, sha, text = record
    if (not isinstance(url, str) or not url.strip() or url == primary_url or source.get("url") != url
            or not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{64}", sha)
            or sha == primary_sha or source.get("document_sha256") != sha
            or not isinstance(text, str) or source.get("text_sha256") != digest(text.encode())):
        return False
    pages = text.split("\f")
    positions, quotes = source.get("evidence_pages"), source.get("evidence")
    return (isinstance(positions, list) and isinstance(quotes, list) and len(positions) == len(quotes) > 0
            and all(type(page) is int and 1 <= page <= len(pages)
                    and isinstance(quote, str) and quote.strip() and _page_contains(pages[page - 1], quote)
                    for page, quote in zip(positions, quotes)))


def count_review_resolved(review, text, *, contract=None, multiple_contracts=False, minutes_parent=None,
                          supporting_record=None, **binding):
    # A new transcript of the same PDF may reveal names outside the quoted passages.
    if not isinstance(review, dict) or not isinstance(text, str):
        return False
    if "text_sha256" in review and review["text_sha256"] != digest(text.encode()):
        return False
    # Legacy reviews carry only the key. When a review also states its source
    # or contract identity, a copied key cannot excuse contradictory evidence.
    url = binding.get("url")
    if "supporting_report" in review:
        if (not review.get("evidence_pages") or not review.get("text_sha256") or review.get("url") != url
                or not _report_evidence(review["supporting_report"], supporting_record, url,
                                        binding.get("document_sha256"))):
            return False
    if "url_aliases" in review:
        # Multiple archive links can point at identical PDF bytes. The key
        # still binds the response and the full transcript must be identical.
        aliases = review["url_aliases"]
        primary = review.get("url")
        if (not isinstance(primary, str) or not primary or not isinstance(aliases, list) or not aliases
                or not all(isinstance(url, str) and url.strip() for url in aliases)
                or len(set(aliases)) != len(aliases) or primary in aliases
                or not review.get("text_sha256") or not review.get("evidence_pages")
                or binding.get("url") not in [primary, *aliases]):
            return False
        binding.pop("url")
    if any(identity(review[k]) != identity(v) for k, v in binding.items() if k in review):
        return False
    quotes = review.get("evidence")
    if not (isinstance(review.get("reason"), str) and review["reason"].strip()
            and isinstance(quotes, list) and quotes
            and review.get("disposition") in ("published_subset", "unpublished_bidders")
            and all(isinstance(q, str) and q.strip() and _text(q) in _text(text) for q in quotes)):
        return False
    if "evidence_pages" in review:
        pages, numbers = text.split("\f"), review["evidence_pages"]
        if not (isinstance(numbers, list) and len(numbers) == len(quotes)
                and all(type(n) is int and 1 <= n <= len(pages) and _page_contains(pages[n - 1], q)
                        for n, q in zip(numbers, quotes))):
            return False
        if not isinstance(contract, dict):
            return False
        if contract.get("bids"):
            if not any(k in review for k in ("named_bidder", "named_bidders", "vendor_rows")):
                return False
        elif review["disposition"] != "unpublished_bidders":
            return False
    if ("minutes_pdf_sha256" in review or "minutes_pdf_pages" in review
            or isinstance(url, str) and "#page=" in url):
        if not _minutes_evidence(review, text, url, minutes_parent):
            return False
    # One bidder can appear against several calls in the same document.
    # Keep legacy key-only decisions, but require a quoted reference when
    # a structured review identifies a contract in a multi-contract report.
    reference = None
    if multiple_contracts and any(k in review for k in ("flag", "contract_index", "evidence_pages",
                                                        "named_bidder", "named_bidders")):
        if not isinstance(contract, dict):
            return False
        reference = contract.get("reference")
        if reference is not None and not isinstance(reference, str):
            return False
        if reference and "vendor_column" not in review and not any(_quotes_reference(reference, q) for q in quotes):
            return False
    if "vendor_rows" in review:
        return _vendor_rows(review, text, contract, binding)
    if any(k in review for k in ("named_bidder", "named_bidders", "vendor_column")):
        if review["disposition"] != "published_subset" or not isinstance(contract, dict):
            return False
        if "named_bidders" in review:
            # A report can name several proponents at closing while withholding
            # others. Verify the complete named subset in cached response order.
            names = review["named_bidders"]
            if ("named_bidder" in review or "vendor_column" in review
                    or not review.get("evidence_pages") or not review.get("text_sha256")
                    or not isinstance(names, list) or len(names) < 2):
                return False
        else:
            names = [review.get("named_bidder")]
        if (not all(isinstance(name, str) and name.strip() for name in names)
                or len(set(names)) != len(names)
                or [b["supplier_name"] for b in contract.get("bids", [])] != names):
            return False
        if "vendor_column" in review:
            # A repeated warning carries its position in the flag. With no
            # price the vendor column alone cannot distinguish those sites.
            if "contract_index" in binding.get("flag", {}) and contract["bids"][0].get("amount_raw") is None:
                return False
            return bool(_vendor_quote(review, text, reference, contract))
        return all(any(_page_contains(q, name) for q in quotes) for name in names)
    return True


def _resolve_shared_counts(contracts, checked):
    """Require the same documented call total across every one-bid part."""
    for ref in {contracts[i].get("reference") for i in checked}:
        if not ref:
            continue
        parts = [i for i, c in enumerate(contracts) if c.get("reference") == ref]
        if len(parts) < 2 or any(i not in checked or contracts[i].get("stage") != "single_stage"
                                 or contracts[i].get("declared_submissions") != len(parts) for i in parts):
            continue
        reviews = [checked[i]["review"] for i in parts]
        required = {"flag", "contract_index", "url", "document_sha256", "prompt_version", "response_sha256",
                    "text_sha256", "evidence_pages", "named_bidder", "count_quote"}
        if any(not required.issubset(r) or "vendor_column" in r for r in reviews):
            continue
        common = {identity({k: v for k, v in r.items() if k not in {"flag", "contract_index", "named_bidder"}})
                  for r in reviews}
        names = {_text(r["named_bidder"]) for r in reviews}
        quote = reviews[0]["count_quote"]
        if (len(common) != 1 or len(names) != len(parts) or quote not in reviews[0]["evidence"]
                or not re.fullmatch(rf"Number of Bids:\s*\w+\s*\({len(parts)}\)", quote, re.IGNORECASE)):
            continue
        for i in parts:
            checked[i]["resolved"] = True


def _table_reference(reference):
    # An introduction can list "RFT No. 101, 102" while the table says "RFT # 102".
    return re.sub(r"\bNo\.\s*(?=\d)", "", reference, flags=re.I)


def _table_cited(contract, quotes, references):
    """Match one printed price row per firm, using prices only as row boundaries."""
    ref = contract["reference"]
    if not any(_quotes_reference(ref, q) for q in quotes):
        return False
    table_ref = _table_reference(ref)
    rows = []
    for quote in quotes:
        if "$" not in quote or not _quotes_reference(table_ref, quote):
            continue
        # A single passage spanning several references cannot say which firm
        # bid on which option. Quote each row of a mixed table separately.
        if any(other != table_ref and _quotes_reference(other, quote) for other in references):
            return False
        rows.extend(quote.split("$")[:-1])
    # A response can order bidders by price even when the publisher did not.
    names = [bid["supplier_name"] for bid in contract["bids"]]
    matches = []
    for row in rows:
        candidates = [s for s in names if _text(row).endswith(s) and _page_contains(row, s)]
        if len(candidates) != 1:
            return False
        matches.append(candidates[0])
    return Counter(matches) == Counter(names)


def _combined_declaration(reviews, declared, text):
    """One unambiguous, page-checked declaration with matching words and digits."""
    words = ("zero one two three four five six seven eight nine ten eleven twelve thirteen "
             "fourteen fifteen sixteen seventeen eighteen nineteen").split()
    if not 0 < declared < len(words):
        return False
    number = f"{words[declared]} ({declared})"
    forms = {f"{number} submissions were received", f"{number} bids were received",
             f"submissions were received from the {number} underlined proponents"}
    quote = reviews[0]["count_quote"]
    return (isinstance(quote, str) and quote.casefold() in forms
            and _text(text).casefold().count(quote.casefold()) == 1
            and all(r["count_quote"] == quote and quote in r["evidence"] for r in reviews))


def _resolve_combined_submissions(contracts, checked, text):
    """Count a firm once across separately numbered tables in one report."""
    required = {"flag", "contract_index", "url", "document_sha256", "prompt_version", "response_sha256",
                "text_sha256", "evidence_pages", "count_quote", "table_indices"}
    for declared in {item["declared"] for item in checked.values()}:
        indices = [i for i, c in enumerate(contracts) if _as_count(c.get("declared_submissions")) == declared]
        if len(indices) < 2:
            continue
        reviews = [checked[i]["review"] for i in indices if i in checked]
        if any(not required.issubset(r) or identity(r["table_indices"]) != identity(indices)
               or "vendor_column" in r or "url_aliases" in r for r in reviews):
            continue
        if not _combined_declaration(reviews, declared, text):
            continue
        tables = {i: contracts[i] for i in indices}
        references = [c.get("reference") for c in tables.values()]
        if (not all(isinstance(s, str) and s.strip() for s in references)
                or len({_text(s).casefold() for s in references}) != len(indices)
                or any(c.get("stage") != "single_stage" or not c.get("bids") for c in tables.values())):
            continue
        if _all_rows_match(tables, declared, checked, reviews):
            for i in indices:
                if i in checked:
                    checked[i]["resolved"] = True


def _all_rows_match(tables, declared, checked, reviews):
    table_refs = [_table_reference(c["reference"]) for c in tables.values()]
    names = set()
    for i, contract in tables.items():
        rows = [b.get("supplier_name") for b in contract["bids"]]
        if not all(isinstance(s, str) and s.strip() for s in rows):
            return False
        if any(b.get("status") not in (None, "not_stated", "compliant", "non_compliant",
                                       "disqualified", "withdrawn") for b in contract["bids"]):
            return False
        local = {_supplier_key(_text(s)) for s in rows}
        if len(local) != len(rows) or len(rows) > declared:
            return False
        # Complete tables produce no warning key. Their evidence must
        # accompany each short table, and no short table may be skipped.
        if len(rows) < declared and i not in checked:
            return False
        witnesses = [checked[i]["review"]] if i in checked else reviews
        if not all(_table_cited(contract, r["evidence"], table_refs) for r in witnesses):
            return False
        names.update(local)
    return len(names) == declared


def load_count_reviews(paths):
    """Combine dated evidence without silently replacing a decision or one of its fields."""
    def unique(items):
        result = dict(items)
        if len(result) != len(items):
            raise ValueError("Duplicate count review key or field")
        return result

    reviews = {}
    for path in paths:
        decisions = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique)
        if not isinstance(decisions, dict):
            raise ValueError("Count reviews must be an object keyed by review identity")
        duplicates = reviews.keys() & decisions.keys()
        if duplicates:
            raise ValueError(f"Duplicate count review in {path}: {min(duplicates)}")
        reviews.update(decisions)
    return reviews


def count_discrepancy_report(conn, *, reviews=None):
    """Read cached runtime shortfalls, binding every review to unchanged evidence.

    Does not reject extraction or change admitted facts. An unresolved result is a
    review queue, including warnings written by both synchronous and batch paths.
    """
    from toronto_bids.extract import EXTRACTOR_VERSION

    if reviews is not None and not isinstance(reviews, dict):
        raise ValueError("Count reviews must be an object keyed by review identity")
    reviews = reviews or {}
    rows = conn.execute(
        "SELECT bp.url,bp.sha256,bp.text,ec.result_json FROM background_pdf bp "
        "JOIN extraction_cache ec ON ec.sha256=bp.sha256 "
        "WHERE ec.extractor_version=? ORDER BY bp.url", (EXTRACTOR_VERSION,)
    ).fetchall()
    findings, malformed = [], []
    for row in rows:
        url, sha256, text, raw = row
        try:
            result = validate_extraction(json.loads(raw))
            flags = _count_review_flags(result)
            if not flags:
                continue
            response_sha256 = identity(result)
            groups = {"shared_declaration": {}, "combined_submissions": {}}
            for index, flag in flags:
                binding = {"document_sha256": sha256, "prompt_version": EXTRACTOR_VERSION,
                           "response_sha256": response_sha256, "flag": flag}
                key = identity(binding)
                review = reviews.get(key)
                parent = None
                if review and "#page=" in url:
                    parent = conn.execute("SELECT sha256,text FROM background_pdf WHERE url=?",
                                          (url.partition("#")[0],)).fetchone()
                supporting = review.get("supporting_report") if isinstance(review, dict) else None
                record = None
                if isinstance(supporting, dict) and isinstance(supporting.get("url"), str):
                    record = conn.execute("SELECT url,sha256,text FROM background_pdf WHERE url=?",
                                          (supporting["url"],)).fetchone()
                # A whole-call declaration is never resolved by one partial review.
                # First verify each published subset, then require the complete group.
                disposition = review.get("disposition") if isinstance(review, dict) else None
                grouped = isinstance(disposition, str) and disposition in groups
                resolved = count_review_resolved(
                    dict(review, disposition="published_subset") if grouped else review,
                    text, contract=result["contracts"][index], contract_index=index, url=url,
                    multiple_contracts=len(result["contracts"]) > 1, minutes_parent=parent,
                    supporting_record=record, **binding,
                )
                finding = {"url": url, "document_sha256": sha256, "prompt_version": EXTRACTOR_VERSION,
                           **flag, "review_key": key, "review": review, "resolved": resolved and not grouped}
                if grouped and resolved:
                    groups[disposition][index] = finding
                findings.append(finding)
            _resolve_shared_counts(result["contracts"], groups["shared_declaration"])
            _resolve_combined_submissions(result["contracts"], groups["combined_submissions"], text)
        except (ValueError, TypeError, KeyError) as exc:
            malformed.append({"url": url, "reason": str(exc)})
    return {"reviewed_cache_documents": len(rows), "findings": findings, "malformed": malformed,
            "unused_review_keys": sorted(set(reviews) - {f["review_key"] for f in findings}),
            "unresolved": sum(not f["resolved"] for f in findings)}

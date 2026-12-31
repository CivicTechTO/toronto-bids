"""Independent relations, coverage and evidence-bound count reviews (#302)."""

import copy
import json
from itertools import count
from pathlib import Path

import pytest

from toronto_bids.extract import EXTRACTOR_VERSION, build_prompt
from toronto_bids.qualification import (
    REQUIRED_CORPORA, _amount_values, count_discrepancy_report, count_review_resolved, digest, identity,
    load_cohort, qualification_report, relationships, score,
)
from toronto_bids.store.db import mark_extracted


def relation(**changes):
    return {"supplier": "Supplier Ltd.", "contract": "123", "stage": "single_stage",
            "role": "bid", "amount": "$10", "basis": "plus_HST", "status": "not_stated", **changes}


def extraction():
    return {"contracts": [{"reference": "123", "stage": "single_stage",
                            "bids": [{"supplier_name": "Supplier Ltd.", "amount_raw": "$10",
                                      "amount_basis": "plus_HST", "status": "not_stated"}],
                            "awards": []}]}


def test_full_relations_distinguish_false_joins_attributes_fabrications_and_duplicates():
    expected = [relation(), relation(contract="456", amount=None, status="disqualified")]
    actual = [relation(), relation(), relation(contract="789"),
              relation(contract="456", amount="$20"), relation(supplier="Invented Inc.")]
    result = score(expected, actual)
    assert result["correct"] == 1 and result["expected"] == 2 and result["observed"] == 5
    assert result["precision"] == 0.2 and result["recall"] == 0.5
    assert all(len(result[k]) == 1 for k in
               ("omissions", "false_joins", "attribute_errors", "fabrications", "duplicates"))


def test_amount_value_diagnostics_do_not_erase_raw_qualifiers_or_change_exact_score():
    expected = [relation(amount='$1,000.00')]
    actual = [relation(amount='$1,000.00*')]
    assert score(expected, actual)['correct'] == 0
    assert score(_amount_values(expected), _amount_values(actual))['correct'] == 1
    # A suffix identifying a rate or foreign currency is not a footnote or CAD amount.
    for amount in ['$1,000.00 USD', '$1,000.00/MT', '$1,000.01']:
        assert score(_amount_values(expected), _amount_values([relation(amount=amount)]))['correct'] == 0


@pytest.mark.parametrize("change", [dict(stage="prequalification_then_tender"), dict(role="award"),
                                      dict(basis="including_HST"), dict(status="no_bid"), dict(amount=None)])
def test_each_relationship_field_is_load_bearing(change):
    result = score([relation()], [relation(**change)])
    assert result["correct"] == 0 and len(result["omissions"]) == 1


def test_prequalification_and_invitation_are_separate_from_bids_and_awards():
    value = extraction()
    value["contracts"][0].update(prequalified=["Supplier Ltd."], invited_to_tender=["Other Ltd."])
    assert [r["role"] for r in relationships(value)] == ["bid", "prequalified", "invited_to_tender"]
    value["contracts"][0]["prequalified"] = None
    with pytest.raises(ValueError):
        relationships(value)


@pytest.fixture
def cohort(tmp_path):
    text = "Supplier Ltd. submitted $10."
    (tmp_path / "source.txt").write_text(text)
    threshold = {"precision": 1.0, "recall": 1.0, "modes": ["sync", "batch"], "difficult_repeats": 2}
    doc = {"id": "sample", "corpus": "ep", "text_path": "source.txt", "text_sha256": digest(text.encode()),
           "document_sha256": "a" * 64, "review_status": "reviewed", "contracts": ["123"],
           "relations": [{**relation(), "evidence": [text]}], "review_notes": "Table and tax heading reviewed."}
    data = {"version": 1, "thresholds": {c: threshold for c in REQUIRED_CORPORA}, "documents": [doc]}
    path = tmp_path / "cohort.json"
    path.write_text(json.dumps(data))
    return path, data


_response_ids = count()

def test_current_cohort_reports_each_active_corpus_and_preserves_legacy_coverage(cohort):
    path, data = cohort
    original = qualification_report(path, [])
    legacy = {"award_summary", "ba_report", "bd_report", "committee", "composite",
              "ep", "trca", "ttc", "waterfront", "zoo"}
    assert set(original["corpora"]) == legacy
    active = legacy - {"ba_report", "bd_report", "composite", "ttc"} | {"ttc_tmmis", "tpa", "tchc", "tpl", "tpsb"}
    data["version"] = 2
    data["thresholds"] = {name: data["thresholds"]["ep"] for name in active}
    data["documents"][0]["corpus"] = "tpsb"
    path.write_text(json.dumps(data))
    report = qualification_report(path, [run_file(path, "empty", {})])
    assert set(report["corpora"]) == active
    assert report["corpora"]["tpsb"]["states"] == {"missing": 1}
    assert not report["qualified"] and not any(c["qualified"] for c in report["corpora"].values())
    data["thresholds"].pop("ttc_tmmis")
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="corpora"):
        load_cohort(path)
    data["thresholds"]["ttc"] = data["thresholds"]["ep"]
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="corpora"):
        load_cohort(path)


def attempt(doc, *, mode="sync", effort="high"):
    request = {"model": "claude-sonnet-5-5", "output_config": {"effort": effort, "format": {"schema": {}}},
               "messages": [{"role": "user", "content": [{"type": "text", "text": build_prompt("Supplier Ltd. submitted $10.")}]}]}
    result = extraction()
    response_id = f"response-{next(_response_ids)}"
    usage = {"input_tokens": 10, "output_tokens": 5}
    return {"state": "success", "extraction": result, "usage": {"input_tokens": 10, "output_tokens": 5},
            "charged_microdollars": 70 if mode == 'sync' else 35,
            'raw_response': {'id': response_id, 'model': request['model'], 'stop_reason': 'end_turn',
                             'content': [{'type': 'text', 'text': json.dumps(result)}], 'usage': usage},
            "provenance": {"document_sha256": doc["document_sha256"], "text_sha256": doc["text_sha256"],
                           "prompt_version": EXTRACTOR_VERSION, "model": request["model"], "effort": effort,
                           "schema_sha256": identity({}), "request_sha256": identity(request), "mode": mode,
                           "response_sha256": identity(result), "request": request,
                           "response_id": response_id}}


def run_file(path, id, attempts):
    result = path.parent / (id + ".json")
    result.write_text(json.dumps({"id": id, "attempts": attempts}))
    return result


def test_all_selected_documents_remain_visible_in_every_run(cohort):
    path, data = cohort
    runs = [run_file(path, "empty", {}), run_file(path, "pending", {"sample": {"state": "pending"}})]
    result = qualification_report(path, runs)
    assert result["selected"] == 1 and not result["qualified"]
    assert result["corpora"]["ep"]["states"] == {"missing": 1, "pending": 1}
    assert not result["corpora"]["ttc"]["qualified"]


def test_modes_must_share_identical_request_and_configuration(cohort):
    path, data = cohort
    doc = data["documents"][0]
    runs = [run_file(path, "sync", {"sample": attempt(doc)}),
            run_file(path, "batch", {"sample": attempt(doc, mode="batch", effort="medium")})]
    assert not qualification_report(path, runs)["corpora"]["ep"]["qualified"]
    runs[1] = run_file(path, "batch", {"sample": attempt(doc, mode="batch")})
    assert qualification_report(path, runs)["corpora"]["ep"]["qualified"]
    assert not qualification_report(path, runs)["qualified"]  # Other corpora absent.


def test_difficult_cases_require_independent_repeats_and_keep_failed_trials(cohort):
    path, data = cohort
    data["documents"][0]["difficult"] = True
    path.write_text(json.dumps(data))
    doc = data["documents"][0]
    runs = [run_file(path, str(i), {"sample": attempt(doc, mode=mode)})
            for i, mode in enumerate(["sync", "batch", "sync", "batch"])]
    assert qualification_report(path, runs)["corpora"]["ep"]["qualified"]
    runs.append(run_file(path, "failed", {"sample": {"state": "failed", "reason": "truncated"}}))
    assert not qualification_report(path, runs)["corpora"]["ep"]["qualified"]
    with pytest.raises(ValueError, match="unique"):
        qualification_report(path, [runs[0], runs[0]])


def test_unknown_historical_provenance_is_scored_but_never_qualified(cohort):
    path, data = cohort
    old = attempt(data["documents"][0])
    del old["provenance"]["request"]
    run = run_file(path, "old", {"sample": old})
    row = qualification_report(path, [run])["runs"][0]["documents"][0]
    assert row["metrics"]["correct"] == 1
    assert "exact request not retained" in row["provenance_issues"]


def test_request_cannot_claim_different_input_text(cohort):
    path, data = cohort
    value = attempt(data["documents"][0])
    p = value["provenance"]
    p["request"]["messages"][0]["content"][0]["text"] = "Different document"
    p["request_sha256"] = identity(p["request"])
    run = run_file(path, "wrong-text", {"sample": value})
    row = qualification_report(path, [run])["runs"][0]["documents"][0]
    assert "request prompt/text identity unverified" in row["provenance_issues"]


def test_parsed_response_cannot_disagree_with_retained_claude_output(cohort):
    path, data = cohort
    value = attempt(data['documents'][0])
    value['raw_response']['content'][0]['text'] = '{"contracts": []}'
    run = run_file(path, 'changed-response', {'sample': value})
    row = qualification_report(path, [run])['runs'][0]['documents'][0]
    assert 'parsed extraction differs from raw response' in row['provenance_issues']


def test_reusing_a_response_does_not_count_as_independent_repeats(cohort):
    path, data = cohort
    doc = data["documents"][0]
    doc["difficult"] = True
    path.write_text(json.dumps(data))
    sync, batch = attempt(doc), attempt(doc, mode="batch")
    runs = [run_file(path, str(i), {"sample": value}) for i, value in enumerate([sync, batch, sync, batch])]
    assert not qualification_report(path, runs)["corpora"]["ep"]["qualified"]


def test_malformed_responses_and_missing_text_are_not_empty_successes(cohort):
    path, data = cohort
    bad = attempt(data["documents"][0])
    bad["extraction"] = {"contracts": [{"bids": None}]}
    run = run_file(path, "bad", {"sample": bad})
    assert qualification_report(path, [run])["runs"][0]["documents"][0]["state"] == "malformed"
    (path.parent / "source.txt").unlink()
    assert qualification_report(path, [run])["runs"][0]["documents"][0]["state"] == "missing"


def test_changed_source_or_unbound_labels_refuse_evaluation(cohort):
    path, data = cohort
    data["documents"][0]["relations"][0]["evidence"] = ["not printed"]
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="literal source"):
        load_cohort(path)
    (path.parent / "source.txt").write_text("Changed source")
    with pytest.raises(ValueError, match="hash changed"):
        load_cohort(path)


def test_empty_negative_document_still_detects_fabricated_empty_contract(cohort):
    path, data = cohort
    doc = data["documents"][0]
    doc.update(contracts=[], relations=[])
    path.write_text(json.dumps(data))
    value = attempt(doc)
    value["extraction"] = {"contracts": [{"reference": "invented", "bids": [], "awards": []}]}
    run = run_file(path, "negative", {"sample": value})
    row = qualification_report(path, [run])["runs"][0]["documents"][0]
    assert row["metrics"]["correct"] == 0
    assert row["contract_extras"] == ["invented"] and not row["contracts_match"]


def test_independent_source_count_finds_shortfall_when_model_omits_declaration(cohort):
    path, data = cohort
    doc = data['documents'][0]
    source = path.parent / 'source.txt'
    source.write_text(source.read_text() + '\nThree submissions received.')
    doc['text_sha256'] = digest(source.read_bytes())
    doc['source_counts'] = [{'reference': '123', 'submissions': 3, 'evidence': ['Three submissions received.']}]
    path.write_text(json.dumps(data))
    run = run_file(path, 'missing-count', {'sample': attempt(doc)})
    row = qualification_report(path, [run])['runs'][0]['documents'][0]
    assert row['count_declaration_errors'] == [{'reference': '123', 'expected': 3, 'model_declaration': None}]
    assert row['count_discrepancies'][0]['declared'] == 3
    assert row['count_discrepancies'][0]['basis'] == 'independent_source'


@pytest.mark.parametrize("submissions", [2, 3])
def test_independent_submission_count_excludes_an_explicit_no_bid(cohort, submissions):
    path, data = cohort
    doc = data["documents"][0]
    count_quote = f"{submissions} submissions received."
    text = f"Supplier Ltd. submitted $10. {count_quote} Other supplier No Bid."
    (path.parent / "source.txt").write_text(text)
    doc["text_sha256"] = digest(text.encode())
    doc["source_counts"] = [{"reference": "123", "submissions": submissions, "evidence": [count_quote]}]
    path.write_text(json.dumps(data))
    result = extraction()
    contract = result["contracts"][0]
    contract["declared_submissions"] = submissions
    contract["bids"].append({"supplier_name": "Other supplier", "status": "no_bid",
                             "amount_raw": None, "amount_basis": None})
    run = run_file(path, "count", {"sample": {"state": "success", "extraction": result}})
    row = qualification_report(path, [run])["runs"][0]["documents"][0]
    assert row["metrics"]["observed"] == 2
    assert row["source_count_checks"][0]["actual"] == 1
    flag, = row["count_discrepancies"]
    assert flag["delta"] == 1 - submissions


def test_trial_count_review_cannot_clear_a_second_identical_shortfall(cohort):
    path, data = cohort
    doc = data["documents"][0]
    value = attempt(doc)
    contracts = value["extraction"]["contracts"]
    contracts[0]["declared_submissions"] = 2
    contracts.append(copy.deepcopy(contracts[0]))
    value["provenance"]["response_sha256"] = identity(value["extraction"])
    value["raw_response"]["content"][0]["text"] = json.dumps(value["extraction"])
    run = run_file(path, "duplicates", {"sample": value})
    row = qualification_report(path, [run])["runs"][0]["documents"][0]
    first, second = row["count_discrepancies"]
    assert first["review_key"] != second["review_key"]
    doc["count_reviews"] = {first["review_key"]: {
        "disposition": "published_subset", "reason": "One supplier named.", "evidence": ["Supplier Ltd."]
    }}
    path.write_text(json.dumps(data))
    row = qualification_report(path, [run])["runs"][0]["documents"][0]
    assert [f["resolved"] for f in row["count_discrepancies"]] == [True, False]
    # A validation projection can remove an unsupported price without
    # changing the identity of the response behind a count review.
    from toronto_bids.qualification import _evaluate

    projected = copy.deepcopy(value["extraction"])
    projected["contracts"][0]["bids"][0]["amount_raw"] = None
    scored = _evaluate(doc, value, path.parent, projection=projected)
    assert scored["count_discrepancies"] == row["count_discrepancies"]


def test_mode_agreement_is_reported_only_for_matching_known_requests(cohort):
    path, data = cohort
    doc = data['documents'][0]
    runs = [run_file(path, 'sync', {'sample': attempt(doc)}),
            run_file(path, 'batch', {'sample': attempt(doc, mode='batch')})]
    profile = qualification_report(path, runs)['corpora']['ep']['comparisons'][0]['profiles'][0]
    assert profile['sync_batch_exact_agreement'] is True
    old = attempt(doc)
    old['provenance']['request_sha256'] = None
    run = run_file(path, 'historical', {'sample': old})
    profile = qualification_report(path, [run])['corpora']['ep']['comparisons'][0]['profiles'][0]
    assert profile['sync_batch_exact_agreement'] is None


def test_only_explicit_source_reviewed_reference_aliases_are_normalized(cohort):
    path, data = cohort
    doc = data['documents'][0]
    source = path.parent / 'source.txt'
    source.write_text(source.read_text() + '\nRFQ 123')
    doc['text_sha256'] = digest(source.read_bytes())
    doc['reference_aliases'] = [{'alias': 'RFQ 123', 'canonical': '123', 'evidence': ['RFQ 123']}]
    path.write_text(json.dumps(data))
    value = attempt(doc)
    value['extraction']['contracts'][0]['reference'] = 'RFQ 123'
    run = run_file(path, 'prefix', {'sample': value})
    row = qualification_report(path, [run])['runs'][0]['documents'][0]
    assert row['metrics']['correct'] == 1 and row['contracts_match']
    assert row['reference_normalizations'] == [{'literal': 'RFQ 123', 'canonical': '123'}]
    value['extraction']['contracts'][0]['reference'] = 'RFQ 456'
    run = run_file(path, 'other-contract', {'sample': value})
    row = qualification_report(path, [run])['runs'][0]['documents'][0]
    assert len(row['metrics']['false_joins']) == 1 and not row['contracts_match']


def test_supplier_alias_is_document_bound_and_does_not_accept_another_name(cohort):
    path, data = cohort
    doc = data['documents'][0]
    source = path.parent / 'source.txt'
    source.write_text(source.read_text() + '\nSupplier Ltd. is also printed as Vendor.')
    doc['text_sha256'] = digest(source.read_bytes())
    doc['supplier_aliases'] = [{'alias': 'Vendor', 'canonical': 'Supplier Ltd.',
                              'evidence': ['Supplier Ltd. is also printed as Vendor.']}]
    path.write_text(json.dumps(data))
    value = attempt(doc)
    value['extraction']['contracts'][0]['bids'][0]['supplier_name'] = 'Vendor'
    run = run_file(path, 'alternate-spelling', {'sample': value})
    row = qualification_report(path, [run])['runs'][0]['documents'][0]
    assert row['metrics']['correct'] == 1
    assert row['supplier_normalizations'] == [{'literal': 'Vendor', 'canonical': 'Supplier Ltd.'}]
    value['extraction']['contracts'][0]['bids'][0]['supplier_name'] = 'Another Vendor'
    run = run_file(path, 'unreviewed-name', {'sample': value})
    row = qualification_report(path, [run])['runs'][0]['documents'][0]
    assert len(row['metrics']['fabrications']) == 1


def test_source_aliases_apply_to_label_spellings_as_well_as_observations(cohort):
    path, data = cohort
    doc = data['documents'][0]
    source = path.parent / 'source.txt'
    source.write_text(source.read_text() + '\nSupplier Ltd. is also printed as Vendor.')
    doc['text_sha256'] = digest(source.read_bytes())
    doc['supplier_aliases'] = [{'alias': 'Vendor', 'canonical': 'Supplier Ltd.',
                              'evidence': ['Supplier Ltd. is also printed as Vendor.']}]
    doc['relations'].append({**relation(supplier='Vendor'), 'evidence': ['Vendor']})
    path.write_text(json.dumps(data))
    value = attempt(doc)
    value['extraction']['contracts'][0]['bids'].append(copy.deepcopy(value['extraction']['contracts'][0]['bids'][0]))
    run = run_file(path, 'same-source-firm', {'sample': value})
    row = qualification_report(path, [run])['runs'][0]['documents'][0]
    assert row['metrics']['correct'] == 2
    assert doc['relations'][1]['supplier'] == 'Vendor'  # Original labels survive.


def test_runtime_shortfalls_have_source_bound_reviews_without_changing_facts(conn):
    value = extraction()
    value["contracts"][0]["declared_submissions"] = 4
    conn.execute("INSERT INTO background_pdf(url,sha256,text) VALUES ('https://source','hash','Only the winner is public.')")
    mark_extracted(conn, "hash", EXTRACTOR_VERSION, result_json=json.dumps(value))
    before = conn.iterdump()
    before = list(before)
    report = count_discrepancy_report(conn)
    assert report["unresolved"] == 1
    key = report["findings"][0]["review_key"]
    reviews = {key: {"disposition": "unpublished_bidders", "reason": "Roster is not public.",
                     "evidence": ["Only the winner is public."]}}
    assert count_discrepancy_report(conn, reviews=reviews)["unresolved"] == 0
    assert list(conn.iterdump()) == before
    reviews[key]["evidence"] = ["Not in source"]
    assert count_discrepancy_report(conn, reviews=reviews)["unresolved"] == 1
    reviews[key]["evidence"] = ["Only the winner is public."]
    changed = copy.deepcopy(value)
    changed["contracts"][0]["declared_submissions"] = 5
    mark_extracted(conn, "hash", EXTRACTOR_VERSION, result_json=json.dumps(changed))
    assert count_discrepancy_report(conn, reviews=reviews)["unresolved"] == 1


def test_published_subset_can_require_the_entire_reviewed_transcript(conn):
    value = extraction()
    value["contracts"][0]["declared_submissions"] = 2
    text = "Two bids received.\fThe lowest bidder was Supplier Ltd."
    conn.execute("INSERT INTO background_pdf(url,sha256,text) VALUES ('https://source','hash',?)", (text,))
    mark_extracted(conn, "hash", EXTRACTOR_VERSION, result_json=json.dumps(value))
    key = count_discrepancy_report(conn)["findings"][0]["review_key"]
    reviews = {key: {"disposition": "published_subset", "reason": "Only one bidder is named.",
                     "evidence": ["Two bids received.", "Supplier Ltd."], "text_sha256": digest(text.encode())}}
    assert count_discrepancy_report(conn, reviews=reviews)["unresolved"] == 0
    # Reprocessing the same PDF can reveal a bidder without changing either quote.
    for changed in (text + "\fOther bidder Ltd.", None):
        conn.execute("UPDATE background_pdf SET text=?", (changed,))
        report = count_discrepancy_report(conn, reviews=reviews)
        assert report["unresolved"] == 1 and not report["malformed"]


def test_runtime_count_reviews_bind_repeated_shortfalls_to_one_contract(conn):
    value = {"contracts": [
        {}, {"reference": None, "title": "Toner", "declared_submissions": 2},
        {}, {"reference": None, "title": "Fencing", "declared_submissions": 2},
        {"reference": None, "title": "Roofing", "declared_submissions": 4},
    ]}
    conn.execute("INSERT INTO background_pdf(url,sha256,text) VALUES ('https://source','hash','Toner and Roofing')")
    mark_extracted(conn, "hash", EXTRACTOR_VERSION, result_json=json.dumps(value))
    # Historical report keys for this exact response. Only Roofing was unambiguous.
    ambiguous = "05d2b811b09f23c59e7166951317d8064e6b98a1860cc467fe059b70a0ac8ee5"
    unique = "ef539b9992c6c9d1604bff2e9477d4be88fecb5a051ea711ec4c11d3854d9c41"
    reviews = {key: {"disposition": "unpublished_bidders", "reason": "No bidder names.",
                     "evidence": [name]} for key, name in [(ambiguous, "Toner"), (unique, "Roofing")]}
    report = count_discrepancy_report(conn, reviews=reviews)
    assert report["unused_review_keys"] == [ambiguous]
    assert [f["resolved"] for f in report["findings"]] == [False, False, True]
    toner, fencing, roofing = report["findings"]
    assert [toner["contract_index"], fencing["contract_index"]] == [1, 3]
    assert toner["review_key"] != fencing["review_key"]
    assert roofing["review_key"] == unique
    reviews[toner["review_key"]] = reviews.pop(ambiguous)
    report = count_discrepancy_report(conn, reviews=reviews)
    assert report["unused_review_keys"] == []
    assert [f["resolved"] for f in report["findings"]] == [True, False, True]


@pytest.mark.parametrize("conflict", [
    {"disposition": []}, {"document_sha256": "different"}, {"response_sha256": "different"},
    {"prompt_version": "other"}, {"url": "https://other"}, {"contract_index": 1},
    {"flag": {"reference": "123", "declared": 3, "actual": 1, "delta": -2}},
    {"evidence_pages": [1]}, {"evidence_pages": [True]}, {"named_bidder": "Other Ltd."},
])
def test_malformed_review_cannot_hide_a_warning_or_resolve_the_wrong_contract(conn, conflict):
    data = extraction()
    first = data["contracts"][0]
    first["declared_submissions"] = 2
    data["contracts"].append(dict(first, reference="456"))
    quotes = ["Call 123 names Supplier Ltd.", "Call 456 names Supplier Ltd."]
    text = "Board summary.\f" + "\n".join(quotes)
    conn.execute("INSERT INTO background_pdf(url,sha256,text) VALUES ('https://source','hash',?)", (text,))
    mark_extracted(conn, "hash", EXTRACTOR_VERSION, result_json=json.dumps(data))
    keys = [f["review_key"] for f in count_discrepancy_report(conn)["findings"]]
    review = {"disposition": "published_subset", "reason": "Only one name.",
              "document_sha256": "hash", "url": "https://source", "response_sha256": identity(data),
              "prompt_version": EXTRACTOR_VERSION, "named_bidder": "Supplier Ltd.", "evidence_pages": [2]}
    reviews = {key: dict(review, contract_index=i, evidence=[quotes[i]]) for i, key in enumerate(keys)}
    reviews[keys[0]].update(conflict)
    report = count_discrepancy_report(conn, reviews=reviews)
    assert report["malformed"] == []
    assert report["unresolved"] == 1
    assert [f["resolved"] for f in report["findings"]] == [False, True]


@pytest.mark.parametrize("conflict", [
    None, "missing", "same_name", "another_call", "another_stage", "third_part", "count",
    "unquoted_count", "evidence", "swapped", "broken_page", "transcript", "contract_index",
])
def test_call_wide_declaration_requires_every_part_of_the_same_response(conn, conflict):
    contracts = []
    quotes = ["Call 123", "Number of Bids: Two (2)", "Part A Alpha", "Part B Beta"]
    names = ["Alpha", "Alpha" if conflict == "same_name" else "Beta"]
    for name in names:
        part = extraction()["contracts"][0]
        part["declared_submissions"] = 3 if conflict == "count" else 2
        part["bids"][0]["supplier_name"] = name
        contracts.append(part)
    if conflict == "another_call":
        contracts[-1]["reference"] = "456"
        quotes.append("Call 456")
    if conflict == "third_part":
        contracts.append({"reference": "123"})
    if conflict == "another_stage":
        contracts[-1]["stage"] = "prequalification_then_tender"
    if conflict == "unquoted_count":
        quotes.remove("Number of Bids: Two (2)")
    text = "\n".join(quotes)
    conn.execute("INSERT INTO background_pdf(url,sha256,text) VALUES ('https://source','hash',?)", (text,))
    mark_extracted(conn, "hash", EXTRACTOR_VERSION, result_json=json.dumps({"contracts": contracts}))
    flags = count_discrepancy_report(conn)["findings"]
    assert len(flags) == 2
    reviews = {}
    for i, row in enumerate(flags):
        flag = {k: row[k] for k in ("reference", "declared", "actual", "delta", "contract_index") if k in row}
        reviews[row["review_key"]] = dict(
            disposition="shared_declaration", reason="One count for both parts.", named_bidder=names[i],
            evidence=list(quotes), evidence_pages=[1] * len(quotes), contract_index=i, flag=flag,
            text_sha256=digest(text.encode()), count_quote="Number of Bids: Two (2)",
            response_sha256=identity({"contracts": contracts}),
            **{k: row[k] for k in ("document_sha256", "prompt_version", "url")},
        )
    other = reviews[flags[-1]["review_key"]]
    if conflict == "missing":
        reviews.pop(flags[-1]["review_key"])
    if conflict == "swapped":
        other["named_bidder"] = names[0]
    if conflict == "broken_page":
        other["evidence_pages"][1] = 2
    if conflict == "transcript":
        other.pop("text_sha256")
    if conflict == "contract_index":
        other["contract_index"] = 0
    if conflict == "evidence":
        other["evidence"][-2] = "Part A"
    report = count_discrepancy_report(conn, reviews=reviews)
    assert report["malformed"] == []
    assert [r["resolved"] for r in report["findings"]] == [conflict is None] * 2


def test_same_supplier_and_count_cannot_exchange_calls_within_one_report(conn):
    refs = ["RFP 10-10", "RFQ 10-10", "RFP 10-100", "RFP 10", "RFP 20-10", "RFP 10-20"]
    contracts = [dict(extraction()["contracts"][0], reference=ref, declared_submissions=3) for ref in refs]
    quotes = [f"{ref} received three bids. Supplier Ltd. recommended." for ref in refs]
    text = "\f".join(quotes)
    conn.execute("INSERT INTO background_pdf(url,sha256,text) VALUES ('https://source','hash',?)", (text,))
    mark_extracted(conn, "hash", EXTRACTOR_VERSION, result_json=json.dumps({"contracts": contracts}))
    keys = [f["review_key"] for f in count_discrepancy_report(conn)["findings"]]
    reviews = {key: dict(disposition="published_subset", reason="Only the selected bidder is named.",
                         contract_index=i, named_bidder="Supplier Ltd.", text_sha256=digest(text.encode()),
                         evidence_pages=[i + 1], evidence=[quotes[i]]) for i, key in enumerate(keys)}
    assert count_discrepancy_report(conn, reviews=reviews)["unresolved"] == 0
    # Wrong call type, partial number, lost repetition or inverted tokens.
    for i, j in [(0, 1), (0, 2), (0, 3), (3, 0), (4, 5)]:
        changed = dict(reviews[keys[i]], evidence=[quotes[j]], evidence_pages=[j + 1])
        report = count_discrepancy_report(conn, reviews={**reviews, keys[i]: changed})
        assert [row["review_key"] for row in report["findings"] if not row["resolved"]] == [keys[i]]
    # A shortened excerpt cannot convert the longer call on page 1 into the short one.
    clipped = dict(reviews[keys[3]], evidence=["RFP 10", "Supplier Ltd. recommended."], evidence_pages=[1, 1])
    report = count_discrepancy_report(conn, reviews={**reviews, keys[3]: clipped})
    assert [row["review_key"] for row in report["findings"] if not row["resolved"]] == [keys[3]]


@pytest.mark.parametrize(("count", "price"), [(6, "$100"), (16, "$10"), (7, "$10")])
def test_same_bidder_on_one_call_cannot_clear_a_different_site(conn, count, price):
    # The reference, vendor and amount or count repeat across two site rows.
    rows = ["RFQ 42   Supplier Ltd.   6           4           $10   York",
            f"RFQ 42   Supplier Ltd.   {count:<12}6           {price}   Weston"]
    header = "RFX      Vendor          Submitted   Envelopes Opened   Price   Site"
    text = "\n".join([header, *rows])
    first = dict(extraction()["contracts"][0], reference="RFQ 42", declared_submissions=6)
    second = dict(first, declared_submissions=count, bids=[dict(first["bids"][0], amount_raw=price)])
    conn.execute("INSERT INTO background_pdf(url,sha256,text) VALUES ('https://source','hash',?)", (text,))
    mark_extracted(conn, "hash", EXTRACTOR_VERSION, result_json=json.dumps({"contracts": [first, second]}))
    keys = [f["review_key"] for f in count_discrepancy_report(conn)["findings"]]

    def review(i):
        return dict(disposition="published_subset", reason="Only the selected firm is named for this site.",
                    named_bidder="Supplier Ltd.", evidence=[rows[i]], evidence_pages=[1],
                    vendor_column=dict(page=1, first_line=i + 2, last_line=i + 2, start=9, stop=22),
                    text_sha256=digest(text.encode()))

    reviews = {k: review(i) for i, k in enumerate(keys)}
    assert count_discrepancy_report(conn, reviews=reviews)["unresolved"] == 0
    swapped = count_discrepancy_report(conn, reviews={keys[0]: review(1), keys[1]: review(0)})
    assert not swapped["malformed"]
    assert swapped["unresolved"] == 2


@pytest.mark.parametrize(("declaration", "price", "pending"), [
    ("6", "$10", 1), (" 06 ", "$10", 1), (6, 10, 2), (6, "", 2), (6, ["$10"], 2),
])
def test_vendor_review_never_drops_sibling_warnings(conn, declaration, price, pending):
    data = extraction()
    first = data["contracts"][0]
    first.update(reference="RFQ 42", declared_submissions=declaration)
    first["bids"][0]["amount_raw"] = price
    data["contracts"].append({"reference": "RFQ 73", "declared_submissions": 3})
    header = "RFX      Vendor          Submitted   Envelopes Opened   Price"
    row = "RFQ 42   Supplier Ltd.   6           4                  $10"
    text = header + "\n" + row + "\nRFQ 73"
    conn.execute("INSERT INTO background_pdf(url,sha256,text) VALUES ('https://source','hash',?)", (text,))
    mark_extracted(conn, "hash", EXTRACTOR_VERSION, result_json=json.dumps(data))
    findings = count_discrepancy_report(conn)["findings"]
    review = dict(disposition="published_subset", reason="One named winner.", named_bidder="Supplier Ltd.",
                  evidence=[row], evidence_pages=[1], text_sha256=digest(text.encode()),
                  vendor_column=dict(page=1, first_line=2, last_line=2, start=9, stop=22))
    report = count_discrepancy_report(conn, reviews={findings[0]["review_key"]: review})
    assert not report["malformed"]
    assert [r["reference"] for r in report["findings"]] == ["RFQ 42", "RFQ 73"]
    assert not report["findings"][1]["resolved"] and report["unresolved"] == pending


@pytest.mark.parametrize(("reference", "claimed", "tail"), [
    ("RFQ 42", 6, "6    4 Weston Rd"),
    ("RFQ 42", 2021, "October 2021   90 Mornelle"),
    ("RFQ 21250", 21250, "12   2 King St"),
])
def test_submitted_count_excludes_neighbouring_numbers(reference, claimed, tail):
    header = "RFX          Submitted   Envelopes   Price    Vendor           Months   Site"
    row = f"{reference:<13}7           6           $10      Supplier Ltd.    {tail}"
    text = header + "\n" + "                         Opened\n" + row
    start = row.index("Supplier")
    review = dict(disposition="published_subset", reason="One named winner.", named_bidder="Supplier Ltd.",
                  evidence=[row], evidence_pages=[1], text_sha256=digest(text.encode()),
                  vendor_column=dict(page=1, first_line=3, last_line=3, start=start, stop=start + 13))
    contract = dict(extraction()["contracts"][0], reference=reference, declared_submissions=7)
    assert count_review_resolved(review, text, contract=contract, multiple_contracts=True)
    assert not count_review_resolved(review, text, contract=dict(contract, declared_submissions=claimed),
                                     multiple_contracts=True)


@pytest.fixture
def selected_sites(conn):
    data = extraction()
    call, = data["contracts"]
    call.update(reference="RFQ 42", declared_submissions=6)
    call["bids"].append(dict(call["bids"][0], amount_raw="$20"))
    data["contracts"].append({"reference": "RFQ 73", "declared_submissions": 3})
    header = "RFX      Submitted    Envelopes Opened   Price     Vendor          Location"
    first = "RFQ 42   6            4                  $10       Supplier Ltd.   West"
    second = "RFQ 42   6            2                  $20       Supplier Ltd.   East"
    text = "\n".join([header, first, second, "RFQ 73"])
    conn.execute("INSERT INTO background_pdf(url,sha256,text) VALUES ('https://source','hash',?)", (text,))
    mark_extracted(conn, "hash", EXTRACTOR_VERSION, result_json=json.dumps(data))
    findings = count_discrepancy_report(conn)["findings"]
    key = findings[0]["review_key"]

    def site(line, opened):
        return {"named_bidder": "Supplier Ltd.", "opened": opened,
                "vendor_column": dict(page=1, first_line=line, last_line=line, start=51, stop=65)}

    review = dict(disposition="published_subset", reason="The two sites list only the selections.",
                  text_sha256=digest(text.encode()), evidence=[header, first, second], evidence_pages=[1, 1, 1],
                  vendor_rows=[site(2, 4), site(3, 2)], url="https://source", document_sha256="hash",
                  response_sha256=identity(data), prompt_version=EXTRACTOR_VERSION, contract_index=0,
                  flag=dict(reference="RFQ 42", declared=6, actual=2, delta=-4))
    return key, review


def test_selected_sites_can_repeat_a_supplier_but_need_distinct_printed_rows(conn, selected_sites):
    key, review = selected_sites
    checked = count_discrepancy_report(conn, reviews={key: review})
    assert not checked["malformed"]
    assert [r["resolved"] for r in checked["findings"]] == [True, False]
    assert checked["unresolved"] == 1


def test_partial_or_invalid_sites_leave_both_warnings_visible(conn, selected_sites):
    key, review = selected_sites
    first, second = review["vendor_rows"]
    column = second["vendor_column"]
    damaged = [
        {"vendor_rows": [first]},
        {"vendor_rows": [second, first]},
        {"vendor_rows": [first, first]},
        {"vendor_rows": [first, None]},
        {"vendor_rows": [first, dict(second, named_bidder="Another supplier")]},
        {"vendor_rows": [first, dict(second, opened=first["opened"])]},
        {"vendor_rows": [first, dict(second, opened=True)]},
        {"vendor_rows": [first, dict(second, vendor_column=dict(column, start=52))]},
        {"vendor_rows": [first, dict(second, vendor_column=dict(column, first_line="three"))]},
        {"vendor_rows": [dict(first, vendor_column=dict(column, first_line=2)), second]},
        {"evidence": review["evidence"][:-1], "evidence_pages": [1, 1]},
        {"named_bidders": ["Supplier Ltd.", "Supplier Ltd."]},
        {"disposition": "unpublished_bidders"},
    ]
    for candidate in [{k: v for k, v in review.items() if k != "contract_index"}, *(review | d for d in damaged)]:
        checked = count_discrepancy_report(conn, reviews={key: candidate})
        assert not checked["malformed"]
        assert checked["unresolved"] == len(checked["findings"]) == 2, candidate


@pytest.mark.parametrize("variant", [
    "street", "location", "short_name", "price", "no_bid", "prior_row", "subtotal", "unrelated", "two_calls", "cut", "cut_location",
])
def test_selected_sites_require_a_bid_on_the_printed_call_and_the_actual_vendor_column(conn, selected_sites, variant):
    key, review = selected_sites
    row = review["evidence"][2]
    if variant == "street":
        row = row.replace("RFQ 42", "RFQ 73").replace("East", "42 East Street")
    elif variant == "location":
        row = row.replace("Supplier Ltd.   East", "Acme Co.        Supplier Ltd.")
        review["vendor_rows"][1]["vendor_column"].update(start=67, stop=80)
    elif variant == "short_name":
        row = row.replace("Supplier Ltd.   East", "Supplier Ltd. II  East")
        review["vendor_rows"][1]["vendor_column"]["stop"] = 64
    elif variant == "price":
        row = row.replace("$20", "$30").replace("East", "East $20")
    elif variant == "prior_row":
        row = "                                                                   West\n" + row
        review["vendor_rows"][1]["vendor_column"]["last_line"] = 4
    elif variant == "two_calls":
        row = row.replace("RFQ 42", "RFQ 73") + "\nRFQ 42"
        review["vendor_rows"][1]["vendor_column"]["last_line"] = 4
    elif variant == "subtotal":
        row += "\nTotal committee awards                   $1,000"
        review["vendor_rows"][1]["vendor_column"]["last_line"] = 4
    elif variant == "unrelated":
        row = row.replace("Supplier Ltd.", "             ")
        row += "\nRFQ 73   n/a          n/a                $30       Supplier Ltd.   North"
        review["vendor_rows"][1]["vendor_column"]["last_line"] = 4
    elif variant == "no_bid":
        result = json.loads(conn.execute("SELECT result_json FROM extraction_cache").fetchone()[0])
        result["contracts"][0]["bids"][1]["status"] = "no_bid"
        conn.execute("UPDATE extraction_cache SET result_json=?", (json.dumps(result),))
        review["response_sha256"] = identity(result)
        key = count_discrepancy_report(conn)["findings"][0]["review_key"]
    review["evidence"][2] = row
    text = "\n".join([*review["evidence"], "RFQ 73"])
    if variant in ("cut", "cut_location"):
        extra = " " * 51 + "& Partners" if variant == "cut" else " " * 67 + "Crescent"
        text = text.replace("\nRFQ 73", "\n" + extra + "\nRFQ 73")
    review["text_sha256"] = digest(text.encode())
    conn.execute("UPDATE background_pdf SET text=?", (text,))
    checked = count_discrepancy_report(conn, reviews={key: review})
    assert not checked["malformed"] and not checked["unused_review_keys"]
    assert checked["unresolved"] == len(checked["findings"]) == 2


def test_reprinted_selection_cannot_explain_two_priced_sites(conn, selected_sites):
    _, review = selected_sites
    data = json.loads(conn.execute("SELECT result_json FROM extraction_cache").fetchone()[0])
    data["contracts"][0]["bids"][1]["amount_raw"] = "$10"
    conn.execute("UPDATE extraction_cache SET result_json=?", (json.dumps(data),))
    review["response_sha256"] = identity(data)
    review["vendor_rows"][1]["opened"] = 4
    header, row, _ = review["evidence"]
    review.update(evidence=[header, row], evidence_pages=[1, 1])
    text = "\n".join([header, row, row, "RFQ 73"])
    review["text_sha256"] = digest(text.encode())
    conn.execute("UPDATE background_pdf SET text=?", (text,))
    key = count_discrepancy_report(conn)["findings"][0]["review_key"]
    checked = count_discrepancy_report(conn, reviews={key: review})
    assert not checked["malformed"] and not checked["unused_review_keys"]
    assert checked["unresolved"] == 2


def test_unpriced_repeated_site_rows_cannot_be_cleared_by_a_shared_name_and_count(conn):
    lines = ["RFQ 42   Supplier Ltd.   7           6           " + site for site in ("North", "South")]
    text = "RFX      Vendor          Submitted   Envelopes Opened\n" + "\n".join(lines)
    contracts = [dict(reference="RFQ 42", title=site, declared_submissions=7,
                      bids=[{"supplier_name": "Supplier Ltd.", "amount_raw": None}]) for site in ("North", "South")]
    conn.execute("INSERT INTO background_pdf(url,sha256,text) VALUES ('https://source','hash',?)", (text,))
    mark_extracted(conn, "hash", EXTRACTOR_VERSION, result_json=json.dumps({"contracts": contracts}))
    keys = [f["review_key"] for f in count_discrepancy_report(conn)["findings"]]
    reviews = {key: dict(disposition="published_subset", reason="One named winner.",
                         named_bidder="Supplier Ltd.", evidence=[lines[1-i]], evidence_pages=[1],
                         text_sha256=digest(text.encode()),
                         vendor_column=dict(page=1, first_line=3-i, last_line=3-i, start=9, stop=22))
               for i, key in enumerate(keys)}
    result = count_discrepancy_report(conn, reviews=reviews)
    assert not result["malformed"] and result["unresolved"] == 2


def test_reference_can_wrap_inside_one_quote_but_must_identify_the_vendor_row():
    text = "RFP 42-  Firm Ltd.\nPP       \nRFP 73   Firm Ltd."
    contract = {"reference": "RFP 42-PP", "bids": [{"supplier_name": "Firm Ltd."}]}
    review = dict(disposition="published_subset", reason="Only the selected bidder is named.",
                  named_bidder="Firm Ltd.", text_sha256=digest(text.encode()),
                  evidence=["RFP 42- Firm Ltd. PP", "RFP 73 Firm Ltd."], evidence_pages=[1, 1])

    def resolved(**changes):
        return count_review_resolved(review | changes, text, contract=contract, multiple_contracts=True)

    column = dict(page=1, first_line=1, last_line=2, start=9, stop=18)
    assert resolved(vendor_column=column)
    assert not resolved(vendor_column=dict(column, first_line=3, last_line=3))
    assert not resolved(evidence=["RFP 42-", "Firm Ltd. PP"])
    assert not resolved(evidence=["Firm Ltd."], evidence_pages=[1])
    assert not count_review_resolved(review, text, contract=dict(contract, reference=42), multiple_contracts=True)


def test_december_runtime_reviews_preserve_prior_decisions_and_bind_library_evidence():
    docs = Path(__file__).resolve().parents[2] / "docs"
    prior = json.loads((docs / "ground-truth/extraction-qualification/runtime-count-reviews.json").read_text())
    reviews = json.loads((docs / "research/runtime-count-reviews-2026-12-17.json").read_text())
    assert prior.items() <= reviews.items()
    library = {k: v for k, v in reviews.items() if v.get("url", "").startswith("https://cdn-web-main.bibliocms.com/")}
    assert len(library) == len({v["url"] for v in library.values()}) == 20
    assert sum(v["flag"]["declared"] for v in library.values()) == 125
    for key, review in library.items():
        assert key == identity({k: review[k] for k in ("document_sha256", "prompt_version", "response_sha256", "flag")})
        assert review["disposition"] == "published_subset" and review["flag"]["actual"] == 1
        assert review["flag"]["reference"] not in {"142-24-TPL-RFT", "198-23-TPL_RFT"}  # Compliance or late bids.
        assert len(bytes.fromhex(review["text_sha256"])) == 32
        assert any(review["named_bidder"] in quote for quote in review["evidence"])
        assert len(review["evidence_pages"]) == len(review["evidence"]) and min(review["evidence_pages"]) >= 1


def test_december_multi_contract_counts_bind_each_flag_and_vendor():
    root = Path(__file__).resolve().parents[2] / "docs"
    prior = json.loads((root / "ground-truth/extraction-qualification/runtime-count-reviews.json").read_text())
    reviews = json.loads((root / "research/runtime-count-reviews-2026-12-17.json").read_text())
    suffixes = ("backgroundfile-20609.pdf", "backgroundfile-264668.pdf", "backgroundfile-289561.pdf",
                "q4_2022_procurement_award_committee_awards_and_revenue_contracts_w_attachment_a.pdf")
    extra = {k: v for k, v in reviews.items() if k not in prior and v["url"].endswith(suffixes)}
    assert len(extra) == len({(v["url"], v["contract_index"]) for v in extra.values()}) == 51
    assert sum("vendor_column" in v for v in extra.values()) == 12
    for suffix, n, total, named in [("20609.pdf", 16, 110, 1), ("264668.pdf", 8, 36, 0),
                                    ("289561.pdf", 11, 39, 0), ("attachment_a.pdf", 16, 69, 1)]:
        group = {k: v for k, v in extra.items() if v["url"].endswith(suffix)}
        assert len(group) == n
        assert sum(v["flag"]["declared"] for v in group.values()) == total
        for key, review in group.items():
            assert key == identity({k: review[k] for k in ("document_sha256", "prompt_version", "response_sha256", "flag")})
            assert len(bytes.fromhex(review["text_sha256"])) == 32
            assert len(review["evidence_pages"]) == len(review["evidence"]) and min(review["evidence_pages"]) >= 1
            assert review["flag"]["actual"] == named
            assert bool(review.get("named_bidder")) == bool(named)
            assert review["disposition"] == ("published_subset" if named else "unpublished_bidders")


def test_all_december_count_decisions_cover_distinct_contracts_and_complete_name_sets():
    docs = Path(__file__).resolve().parents[2] / "docs"
    reviews = json.loads((docs / "research/runtime-count-reviews-2026-12-17.json").read_text())
    dated = {k: v for k, v in reviews.items() if "flag" in v}
    assert len(dated) == len({(v["url"], v["contract_index"]) for v in dated.values()}) == 1068
    assert sum(len(v["evidence"]) for v in dated.values()) == 5313
    assert sum(len(v.get("supporting_report", {}).get("evidence", [])) for v in dated.values()) == 21
    assert sum(len(v.get("url_aliases", [])) for v in dated.values()) == 2
    assert sum("vendor_column" in v for v in dated.values()) == 109
    assert sum("named_bidders" in v for v in dated.values()) == 69
    assert sum(v["disposition"] == "shared_declaration" for v in dated.values()) == 5
    assert sum("minutes_pdf_sha256" in v for v in dated.values()) == 9
    assert sum(v["flag"]["declared"] for v in dated.values()) == 6222
    assert sum(v["flag"]["actual"] for v in dated.values()) == 1253
    for key, review in dated.items():
        assert key == identity({k: review[k] for k in ("document_sha256", "prompt_version", "response_sha256", "flag")})
        assert len(bytes.fromhex(review["text_sha256"])) == 32
        assert len(review["evidence_pages"]) == len(review["evidence"]) and min(review["evidence_pages"]) > 0
        names = review.get("named_bidders", [review["named_bidder"]] if "named_bidder" in review else [])
        assert len(names) == len(set(names)) == review["flag"]["actual"]
        if review["disposition"] == "shared_declaration":
            assert len(names) == 1 and review["count_quote"] in review["evidence"]
            assert review["flag"]["contract_index"] == review["contract_index"]
        else:
            assert review["disposition"] == ("published_subset" if names else "unpublished_bidders")
        if "vendor_column" not in review:
            assert all(any(name in quote for quote in review["evidence"]) for name in names)


def test_page_bound_reviews_require_complete_names_and_word_boundaries():
    text = "Three submissions. Northstar received the award."
    review = dict(disposition="published_subset", reason="The report names only the selected firm.",
                  evidence=[text], evidence_pages=[1], text_sha256=digest(text.encode()))
    contract = {"bids": [{"supplier_name": "North"}]}
    assert not count_review_resolved(review, text, contract=contract)
    assert not count_review_resolved(dict(review, named_bidder="North"), text, contract=contract)
    assert not count_review_resolved(dict(review, disposition="unpublished_bidders"), text, contract=contract)
    contract["bids"][0]["supplier_name"] = "Northstar"
    assert count_review_resolved(dict(review, named_bidder="Northstar"), text, contract=contract)


def test_wrapped_vendor_requires_correct_column_full_row_page_and_cached_bidder():
    text = "Cover.\fName     Award\nA. Firm  Roof\nLtd.     Main St."
    column = dict(page=2, first_line=2, last_line=3, start=0, stop=8)
    review = dict(disposition="published_subset", reason="Only the selected bidder is named.",
                  named_bidder="A. Firm Ltd.", vendor_column=column, text_sha256=digest(text.encode()),
                  evidence=["A. Firm Roof Ltd. Main St."], evidence_pages=[2])
    contract = {"bids": [{"supplier_name": "A. Firm Ltd."}]}
    assert count_review_resolved(review, text, contract=contract)
    assert not count_review_resolved(review, text, contract={"bids": []})
    assert not count_review_resolved(dict(review, evidence=["Main St."]), text, contract=contract)
    assert not count_review_resolved(dict(review, named_bidder=None), text, contract=contract)
    for change in ({"page": 1}, {"page": True}, {"first_line": 0}, {"last_line": 2},
                   {"start": -1}, {"stop": 10}, {"stop": "8"}, {"stop": 0}):
        assert not count_review_resolved(dict(review, vendor_column={**column, **change}), text, contract=contract)


def test_named_subset_verifies_every_published_bidder_in_the_bound_response(conn):
    text = "Five proposals.\fTwo met the requirements.\nWest Ltd.\nNorth\nInc."
    names = ["West Ltd.", "North Inc."]
    bids = [{"supplier_name": name} for name in names]
    value = {"contracts": [{"reference": "A", "declared_submissions": 5, "bids": bids}]}
    conn.execute("INSERT INTO background_pdf(url,sha256,text) VALUES ('https://source','hash',?)", (text,))
    mark_extracted(conn, "hash", EXTRACTOR_VERSION, result_json=json.dumps(value))
    finding, = count_discrepancy_report(conn)["findings"]
    key = finding["review_key"]
    review = dict(disposition="published_subset", reason="Only the two qualifying firms are named.",
                  named_bidders=names, text_sha256=digest(text.encode()), contract_index=0,
                  evidence=["Five proposals.", "West Ltd.", "North Inc."], evidence_pages=[1, 2, 2])
    report = count_discrepancy_report(conn, reviews={key: review})
    assert report["unresolved"] == 0 and report["findings"][0]["actual"] == 2
    for change in ({"named_bidders": names[:1]}, {"named_bidders": names[::-1]},
                   {"named_bidders": names + ["Extra Ltd."]}, {"named_bidders": "West Ltd."},
                   {"named_bidders": [["West Ltd."], "North Inc."]}, {"named_bidders": [names[0]] * 2},
                   {"named_bidder": "West Ltd."}, {"vendor_column": {}}, {"contract_index": 1},
                   {"evidence_pages": [1, 1, 2]}, {"text_sha256": None},
                   {"evidence": ["Five proposals.", "West Ltd."], "evidence_pages": [1, 2]},
                   {"disposition": "unpublished_bidders"}):
        result = count_discrepancy_report(conn, reviews={key: {**review, **change}})
        assert result["unresolved"] == 1 and not result["malformed"], change
    single = dict(review, named_bidder=names[0])
    del single["named_bidders"]
    assert not count_review_resolved(single, text, contract=value["contracts"][0])


def test_repeated_report_resolves_only_reviewed_urls_with_the_same_transcript(conn):
    value = extraction()
    value["contracts"][0]["declared_submissions"] = 3
    text = "Three proposals. Only Supplier Ltd. is named."
    for url in ["report", "decision", "unreviewed", "changed"]:
        conn.execute("INSERT INTO background_pdf(url,sha256,text) VALUES (?,'same',?)",
                     (url, text + " Additional submission." if url == "changed" else text))
    mark_extracted(conn, "same", EXTRACTOR_VERSION, result_json=json.dumps(value))
    keys = {f["review_key"] for f in count_discrepancy_report(conn)["findings"]}
    key, = keys
    review = dict(disposition="published_subset", reason="Only the selected firm is named.",
                  evidence=[text], evidence_pages=[1], text_sha256=digest(text.encode()),
                  url="report", url_aliases=["decision", "changed"], named_bidder="Supplier Ltd.")
    report = count_discrepancy_report(conn, reviews={key: review})
    assert {f["url"] for f in report["findings"] if f["resolved"]} == {"report", "decision"}
    for aliases in ("decision", [], [None], ["decision", "decision"], ["report"], [["report"]]):
        report = count_discrepancy_report(conn, reviews={key: dict(review, url_aliases=aliases)})
        assert report["unresolved"] == 4 and report["malformed"] == []


def test_review_can_require_a_second_publication_without_an_extraction(conn):
    value = extraction()
    value["contracts"][0]["declared_submissions"] = 3
    text = "Three bids. Only Supplier Ltd. is named."
    summary = "Annual summary\fProject ABC. Supplier Ltd. 3 responses."
    conn.execute("INSERT INTO background_pdf(url,sha256,text) VALUES ('report',?,?)", ("a" * 64, text))
    mark_extracted(conn, "a" * 64, EXTRACTOR_VERSION, result_json=json.dumps(value))
    key = count_discrepancy_report(conn)["findings"][0]["review_key"]
    supporting = dict(url="annual", document_sha256="b" * 64, text_sha256=digest(summary.encode()),
                      evidence_pages=[2], evidence=["Project ABC. Supplier Ltd. 3 responses."])
    review = dict(disposition="published_subset", reason="The annual table confirms three bids.",
                  evidence=[text], evidence_pages=[1], text_sha256=digest(text.encode()),
                  url="report", named_bidder="Supplier Ltd.", supporting_report=supporting)

    def resolved(**changes):
        report = count_discrepancy_report(conn, reviews={key: dict(review, **changes)})
        assert report["malformed"] == [] and len(report["findings"]) == 1
        return report["findings"][0]["resolved"]

    assert not resolved()
    conn.execute("INSERT INTO background_pdf(url,sha256,text) VALUES ('annual',?,?)", ("b" * 64, summary))
    assert resolved()
    for bad in [None, [], {}, dict(supporting, url=[]), dict(supporting, text_sha256="changed"),
                dict(supporting, evidence_pages=[1]), dict(supporting, evidence_pages=[True]),
                dict(supporting, evidence_pages=[3]), dict(supporting, evidence_pages=[2, 2]),
                dict(supporting, evidence=[""]), dict(supporting, evidence=["3 response"]),
                dict(supporting, document_sha256="a" * 64),
                dict(supporting, url="report", document_sha256="a" * 64, text_sha256=digest(text.encode()),
                     evidence_pages=[1], evidence=[text])]:
        assert not resolved(supporting_report=bad)
    conn.execute("UPDATE background_pdf SET text=text||' Corrected' WHERE url='annual'")
    assert not resolved()
    conn.execute("UPDATE background_pdf SET text=?, sha256=? WHERE url='annual'", (summary, "c" * 64))
    assert not resolved()


def test_minutes_review_checks_the_parent_and_each_physical_page(conn):
    parent = "https://tpsb.ca/wp-content/uploads/minutes.pdf"
    url = parent + "#page=2"
    sha = digest(b"full public minutes")
    section = "Toronto Police Service Board — Public Minutes\n\nThree proposals.\fSupplier Ltd. was selected."
    section_sha = digest(section.encode())
    value = extraction()
    value["contracts"][0]["declared_submissions"] = 3
    conn.execute("INSERT INTO background_pdf(url,sha256,text) VALUES (?,?,?)", (url, section_sha, section))
    mark_extracted(conn, section_sha, EXTRACTOR_VERSION, result_json=json.dumps(value))
    finding, = count_discrepancy_report(conn)["findings"]
    review = dict(disposition="published_subset", reason="Only the selected supplier is named.",
                  url=url, document_sha256=section_sha, text_sha256=section_sha, named_bidder="Supplier Ltd.",
                  evidence=["Three proposals.", "Supplier Ltd."], evidence_pages=[1, 2],
                  minutes_pdf_sha256=sha, minutes_pdf_pages=[2, 3])

    def resolved(candidate):
        report = count_discrepancy_report(conn, reviews={finding["review_key"]: candidate})
        assert report["malformed"] == []
        row, = report["findings"]
        return row["resolved"]

    # Only the row at the URL before the fragment can authenticate the slice.
    conn.execute("INSERT INTO background_pdf(url,sha256) VALUES (?,?)", (parent + ".other", sha))
    assert not resolved(review)
    conn.execute("INSERT INTO background_pdf(url,sha256) VALUES (?,?)", (parent, sha))
    assert resolved(review)  # The archive stores only the parent digest.
    for removed in ({"url"}, {"document_sha256"}, {"text_sha256"}, {"evidence_pages"},
                    {"minutes_pdf_pages"}, {"minutes_pdf_sha256"}, {"minutes_pdf_pages", "minutes_pdf_sha256"}):
        assert not resolved({k: v for k, v in review.items() if k not in removed})
    for conflict in ({"url": parent}, {"url": parent + "#page=1", "url_aliases": [url]},
                     {"minutes_pdf_sha256": section_sha}, {"minutes_pdf_pages": [2, 2]},
                     {"minutes_pdf_pages": [3, 4]}, {"minutes_pdf_pages": [2]}, {"minutes_pdf_pages": [2, 3.0]},
                     {"evidence_pages": [2, 1], "minutes_pdf_pages": [3, 2]},
                     {"evidence": ["Public Minutes", "Supplier Ltd."]}):
        assert not resolved(review | conflict), conflict
    for suffix in ("0", "02", "two", "2#page=3"):
        bad = parent + "#page=" + suffix
        conn.execute("UPDATE background_pdf SET url=? WHERE url=?", (bad, url))
        assert not resolved(review | {"url": bad})
        conn.execute("UPDATE background_pdf SET url=? WHERE url=?", (url, bad))
    conn.execute("UPDATE background_pdf SET text=? WHERE url=?",
                 ("Cover\fThree proposals.\fSupplier Ltd. was selected.", parent))
    assert resolved(review)
    conn.execute("UPDATE background_pdf SET text=? WHERE url=?",
                 ("Cover\fThree proposals.\fDifferent supplier.\fSupplier Ltd. was selected.", parent))
    assert not resolved(review)
    conn.execute("UPDATE background_pdf SET sha256=?,text=NULL WHERE url=?", (digest(b"revised"), parent))
    assert not resolved(review)


def test_packaged_cohort_loads_and_report_is_reproducible():
    root = Path(__file__).resolve().parents[2] / "docs/ground-truth/extraction-qualification"
    cohort = load_cohort(root / "cohort.json")
    assert {d["corpus"] for d in cohort["documents"]} == REQUIRED_CORPORA
    runs = sorted((root / "runs").glob("*.json"))
    assert qualification_report(root / "cohort.json", runs) == json.loads((root / "report.json").read_text())


def test_real_runtime_subset_dispositions_are_count_only_and_read_only(conn):
    root = Path(__file__).resolve().parents[2] / 'docs/ground-truth/extraction-qualification'
    cohort = load_cohort(root / 'cohort.json')
    docs = {d['document_sha256']: d for d in cohort['documents']}
    proofs = json.loads((root / 'runtime-count-review-evidence.json').read_text())
    reviews = json.loads((root / 'runtime-count-reviews.json').read_text())
    for proof in proofs:
        finding = proof['finding']
        doc = docs[finding['document_sha256']]
        conn.execute('INSERT OR IGNORE INTO background_pdf(url,sha256,text) VALUES (?,?,?)',
                     (finding['url'], finding['document_sha256'], (root / doc['text_path']).read_text()))
        mark_extracted(conn, finding['document_sha256'], finding['prompt_version'],
                       result_json=json.dumps(proof['extraction']))
    before = list(conn.iterdump())
    result = count_discrepancy_report(conn, reviews=reviews)
    assert len(result['findings']) == 5 and result['unresolved'] == 1
    resolved = [f for f in result['findings'] if f['resolved']]
    assert len(resolved) == 4
    assert all(f['review']['other_material_issues'] for f in resolved)
    assert list(conn.iterdump()) == before


def test_cli_reports_incomplete_evidence_without_opening_database(cohort, monkeypatch):
    from toronto_bids import cli

    path, data = cohort
    monkeypatch.setattr(cli, "_open_db", lambda: pytest.fail("Qualification must not open operational DB"))
    run = run_file(path, "pending", {"sample": {"state": "pending"}})
    out = path.parent / "report.json"
    assert cli.main(["qualify-extraction", "--cohort", str(path), "--run", str(run), "--out", str(out)]) == 1
    assert json.loads(out.read_text())["corpora"]["ep"]["states"] == {"pending": 1}


def test_count_cli_does_not_create_a_missing_database(tmp_path, monkeypatch, capsys):
    from toronto_bids import cli

    missing = tmp_path / "missing.sqlite"
    monkeypatch.setattr(cli.config, "DB_PATH", missing)
    assert cli.main(["extraction-counts"]) == 1
    assert not missing.exists()
    assert "unable to open" in capsys.readouterr().err


def test_count_review_supplements_keep_every_dated_decision(tmp_path, monkeypatch, capsys):
    from toronto_bids import cli
    from toronto_bids.store import db

    monkeypatch.setattr(cli.config, "DB_PATH", tmp_path / "snapshot.sqlite")
    first, second = tmp_path / "first.json", tmp_path / "second.json"
    with db.connect(cli.config.DB_PATH) as conn:
        db.init_db(conn)
        value = extraction()
        value["contracts"][0]["declared_submissions"] = 4
        for n in [1, 2]:
            conn.execute("INSERT INTO background_pdf(url,sha256,text) VALUES (?,?,?)",
                         (f"https://example.org/{n}", str(n), "Four bids. Only Supplier Ltd. named."))
            mark_extracted(conn, str(n), EXTRACTOR_VERSION, result_json=json.dumps(value))
        one, two = count_discrepancy_report(conn)["findings"]
    record = {"reason": "Only one supplier is named.", "disposition": "published_subset",
              "evidence": ["Only Supplier Ltd. named."]}
    first.write_text(json.dumps({one["review_key"]: record}))
    second.write_text(json.dumps({two["review_key"]: record}))
    report = tmp_path / "counts.json"
    args = ["extraction-counts", "--out", str(report), "--reviews", str(first)]
    assert cli.main(args) == 1
    assert json.loads(report.read_text())["unresolved"] == 1
    args.extend(["--reviews", str(second)])
    assert cli.main(args) == 0
    assert json.loads(report.read_text())["unresolved"] == 0

    published = report.read_bytes()
    second.write_text(json.dumps({one["review_key"]: dict(record, reason="Revised")}))
    assert cli.main(args) == 1
    assert "Duplicate count review" in capsys.readouterr().err
    assert report.read_bytes() == published
    second.write_text("[]")
    assert cli.main(args) == 1
    assert "must be an object" in capsys.readouterr().err
    assert report.read_bytes() == published
    second.write_text('{"repeated": {}, "repeated": {}}')
    assert cli.main(args) == 1
    assert "Duplicate count review" in capsys.readouterr().err
    assert report.read_bytes() == published


def test_december_18_supplement_binds_only_seven_new_library_count_subsets():
    base = Path(__file__).resolve().parents[2] / "docs/research"
    prior = json.loads((base / "runtime-count-reviews-2026-12-17.json").read_text())
    updates = json.loads((base / "runtime-count-reviews-2026-12-18.json").read_text())
    assert len(updates) == 7 and not prior.keys() & updates.keys()
    assert sum(v["flag"]["declared"] for v in updates.values()) == 45
    assert sum(v["flag"]["actual"] for v in updates.values()) == 8
    assert sum(len(v["evidence"]) for v in updates.values()) == 26
    for key, review in updates.items():
        assert review["url"].startswith("https://cdn-web-main.bibliocms.com/")
        assert review["disposition"] == "published_subset"
        assert key == identity({k: review[k] for k in ("document_sha256", "prompt_version", "response_sha256", "flag")})
        names = review.get("named_bidders") or [review["named_bidder"]]
        assert len(names) == review["flag"]["actual"]
        assert all(any(name in quote for quote in review["evidence"]) for name in names)
        assert len(review["text_sha256"]) == 64
        assert len(review["evidence"]) == len(review["evidence_pages"]) and min(review["evidence_pages"]) > 0


def tender(reference, *names):
    return {"reference": reference, "stage": "single_stage", "declared_submissions": 3,
            "bids": [{"supplier_name": name} for name in names]}


@pytest.fixture
def categories():
    return [tender("RFT # 101", "Alpha", "Beta"), tender("RFT # 102", "Beta", "Gamma")]


def review_tables(conn, contracts, *, total="Three (3) submissions were received", introduction="",
                  tables=("RFT # 101 Alpha $40 Beta $60", "RFT # 102 Beta $20 Gamma $30"),
                  extra="", edits=None, remove=None, sibling=None, positions=None):
    text = introduction + " " + total + " for both categories.\f" + "\n".join(tables) + extra
    conn.execute("INSERT INTO background_pdf(url,sha256,text) VALUES ('https://report','hash',?)", (text,))
    result = {"contracts": contracts}
    mark_extracted(conn, "hash", EXTRACTOR_VERSION, result_json=json.dumps(result))
    flags = count_discrepancy_report(conn)["findings"]
    assert len(flags) == 2
    reviews = {}
    for index, row in enumerate(flags):
        names = [b["supplier_name"] for b in contracts[index]["bids"]]
        review = dict(
            disposition="combined_submissions", reason="Firms could bid in both categories.",
            table_indices=positions or list(range(len(contracts))), contract_index=index, count_quote=total,
            evidence=[total, tables[index]], evidence_pages=[1, 2],
            text_sha256=digest(text.encode()), response_sha256=identity(result),
            flag={k: row[k] for k in ("reference", "declared", "actual", "delta")},
            **{k: row[k] for k in ("document_sha256", "prompt_version", "url")},
        )
        review["named_bidder" if len(names) == 1 else "named_bidders"] = names[0] if len(names) == 1 else names
        if sibling:
            review["evidence"].append(sibling)
            review["evidence_pages"].append(2)
        if introduction:
            review["evidence"].append(introduction)
            review["evidence_pages"].append(1)
        reviews[row["review_key"]] = review
    second = flags[1]["review_key"]
    reviews[second].update(edits or {})
    if remove == "review":
        reviews.pop(second)
    elif remove:
        reviews[second].pop(remove)
    report = count_discrepancy_report(conn, reviews=reviews)
    assert not report["malformed"]
    assert len(report["findings"]) == 2
    return report["unresolved"]


@pytest.mark.parametrize("total, expected", [
    ("Three (3) submissions were received", 0),
    ("submissions were received from the three (3) underlined proponents", 0),
    ("Three (3) firms downloaded the documents", 2),
    ("Four (4) submissions were received", 2),
])
def test_submission_total_counts_distinct_firms_across_tables(conn, categories, total, expected):
    assert review_tables(conn, categories, total=total) == expected


@pytest.mark.parametrize("edits, remove", [
    ({}, "review"), ({}, "text_sha256"), ({"contract_index": 0}, None),
    ({"count_quote": "Four (4) bids were received"}, None), ({"url": "https://other"}, None),
    ({"table_indices": [1]}, None), ({"named_bidders": ["Gamma", "Beta"]}, None),
])
def test_submission_total_requires_both_matching_reviews(conn, categories, edits, remove):
    assert review_tables(conn, categories, edits=edits, remove=remove) == 2


@pytest.mark.parametrize("heading, introduction, expected", [
    ("RFT # 102", "RFT No. 101, 102.", 0), ("RFT # 102", "", 2),
    ("RFT # 102A", "RFT No. 101, 102.", 2), ("RFP # 102", "RFT No. 101, 102.", 2),
])
def test_submission_total_needs_the_full_numbered_reference(conn, categories, heading, introduction, expected):
    categories[0]["reference"], categories[1]["reference"] = "RFT No. 101", "RFT No. 102"
    tables = ["RFT # 101 Alpha $40 Beta $60", heading + " Beta $20 Gamma $30"]
    assert review_tables(conn, categories, tables=tables, introduction=introduction) == expected


@pytest.mark.parametrize("names, cited, expected", [
    (["Alpha", "Beta", "Gamma"], True, 0), (["Alpha", "Beta", "Gamma"], False, 2),
    (["Alpha", "Beta", "Delta"], True, 2), (["Alpha", "Beta", "Beta"], True, 2),
])
def test_submission_total_checks_tables_with_no_warning(conn, categories, names, cited, expected):
    categories.append(tender("RFT # 103", *names))
    table = "RFT # 103 " + " ".join(f"{name} ${i}" for i, name in enumerate(names, 1))
    assert review_tables(conn, categories, extra="\n" + table, sibling=table if cited else None) == expected


@pytest.mark.parametrize("change", [
    {"stage": "prequalification_then_tender"}, {"reference": "RFT # 101"},
    {"bids": [{"supplier_name": "Beta"}] * 2},
])
def test_submission_total_requires_distinct_tables_and_bidders_at_one_stage(conn, categories, change):
    categories[1].update(change)
    assert review_tables(conn, categories) == 2


def test_submission_total_cannot_borrow_a_name_from_another_table(conn, categories):
    tables = ["RFT # 101 Alpha $40 Beta $60", "RFT # 102 Gamma $30"]
    edits = {"evidence": ["Three (3) submissions were received", *tables], "evidence_pages": [1, 2, 2]}
    assert review_tables(conn, categories, tables=tables, edits=edits) == 2


@pytest.mark.parametrize("count, reference, expected", [
    ("3", None, 0), ("3", "RFT # 103", 2), (3, 103, 2),
])
def test_submission_total_checks_digit_strings_and_nontext_sibling_refs(conn, categories, count, reference, expected):
    if reference is None:
        for contract in categories:
            contract["declared_submissions"] = count
    else:
        third = tender(reference, "Alpha", "Beta", "Gamma")
        third["declared_submissions"] = count
        categories.append(third)
    table = "RFT # 103 Alpha $10 Beta $20 Gamma $30"
    positions = [0, 1] if isinstance(reference, str) else None
    assert review_tables(conn, categories, extra="\n" + table, sibling=table, positions=positions) == expected


@pytest.mark.parametrize("name, status", [("ALPHA", "compliant"), ("Gamma", "no_bid")])
def test_submission_total_counts_neither_declines_nor_case_variants(conn, categories, name, status):
    categories[1]["bids"][1].update(supplier_name=name, status=status)
    tables = ["RFT # 101 Alpha $40 Beta $60", f"RFT # 102 Beta $20 {name} $30"]
    assert review_tables(conn, categories, tables=tables) == 2


def test_submission_total_requires_distinct_numbered_references(conn, categories):
    categories[1]["reference"] = "rft # 101"
    tables = ["RFT # 101 Alpha $40 Beta $60", "rft # 101 Beta $20 Gamma $30"]
    assert review_tables(conn, categories, tables=tables) == 2


@pytest.mark.parametrize("total, extra, pages", [
    ("Four (3) bids were received", "", [1, 2]),
    ("Three (3) submissions were received", "\fThree (3) submissions were received", [3, 2]),
])
def test_submission_total_requires_a_single_consistent_printed_declaration(conn, categories, total, extra, pages):
    assert review_tables(conn, categories, total=total, extra=extra, edits={"evidence_pages": pages}) == 2


def test_submission_total_cannot_exchange_suppliers_in_one_mixed_passage(conn, categories):
    combined = "RFT # 101 Alpha $40 Gamma $60 RFT # 102 Beta $20"
    assert review_tables(conn, categories, tables=[combined, combined]) == 2


def test_submission_total_keeps_an_omission_visible_when_the_firm_also_bid_elsewhere(conn, categories):
    categories[0]["bids"].pop()  # Beta still appears in the second table
    assert review_tables(conn, categories) == 2


def test_submission_total_accepts_separately_cited_rows_with_a_trailing_contract_number(conn, categories):
    quotes = ["Alpha $40 RFT # 101", "Beta $60 RFT # 101", "Beta $20 RFT # 102", "Gamma $30 RFT # 102"]
    tables = [" ".join(quotes[:2]), quotes[2]]
    edits = {"evidence": ["Three (3) submissions were received", *quotes[2:]], "evidence_pages": [1, 2, 2]}
    assert review_tables(conn, categories, tables=tables, extra=" " + quotes[3], edits=edits) == 0


def test_submission_total_matches_each_printed_name_once_even_if_price_order_differs(conn, categories):
    tables = ["RFT # 101 Beta $60 Alpha $40", "RFT # 102 Beta $20 Gamma $30"]
    assert review_tables(conn, categories, tables=tables) == 0


@pytest.mark.parametrize('change', ['empty_contract', 'title', 'second_copy', 'unverified'])
def test_compare_parsed_outputs_contracts_and_relationships_separately(cohort, change):
    from toronto_bids.qualification import CURRENT_CORPORA

    path, data = cohort
    data['version'] = 2
    data['thresholds'] = {name: data['thresholds']['ep'] for name in CURRENT_CORPORA}
    path.write_text(json.dumps(data))
    doc = data['documents'][0]
    sync, batch = attempt(doc), attempt(doc, mode='batch')
    value = sync['extraction']
    if change == 'title':
        value['contracts'][0]['title'] = 'Corrected title'
    elif change == 'unverified':
        sync['provenance']['response_id'] = 'someone_else'
    else:
        ref = '123' if change == 'second_copy' else 'extra'
        value['contracts'].append(dict(reference=ref, stage='single_stage', bids=[], awards=[]))
    sync['provenance']['response_sha256'] = identity(value)
    sync['raw_response']['content'][0]['text'] = json.dumps(value)
    files = [run_file(path, 'sync', {'sample': sync}), run_file(path, 'batch', {'sample': batch})]
    # Both existing report versions compare relationships. Keep the historical
    # report byte-reproducible while making the additional checks explicit.
    legacy = qualification_report(path, files)['corpora']['ep']['comparisons'][0]['profiles'][0]
    assert 'sync_batch_contract_agreement' not in legacy
    assert 'contract_variants' not in legacy['modes']['sync']
    if change == 'title':
        assert legacy['sync_batch_exact_agreement'] is True
    report = qualification_report(path, files, compare_outputs=True)
    profile = report['corpora']['ep']['comparisons'][0]['profiles'][0]
    if change == 'unverified':
        assert profile['sync_batch_exact_agreement'] is None
        assert profile['sync_batch_relationship_agreement'] is None
        assert profile['sync_batch_contract_agreement'] is None
    else:
        assert profile['sync_batch_exact_agreement'] is False
        assert profile['sync_batch_relationship_agreement'] is True
        assert profile['sync_batch_contract_agreement'] is (change == 'title')

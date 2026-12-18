import json

import pytest

from toronto_bids.extract import EXTRACTOR_VERSION
from toronto_bids.extraction import (
    CORPORA,
    backfill_from_extraction,
    check_declared_counts,
    dedup_contracts,
    extract_and_backfill,
    extract_corpus,
    split_document,
)
from toronto_bids.store.db import get_extraction, is_extracted, mark_extracted


class FakeClient:
    def __init__(self, result=None):
        self.calls = []
        self.result = result or {"contracts": []}

    def extract(self, text):
        self.calls.append(text)
        return self.result


class _SequenceClient:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def extract(self, text):
        self.calls.append(text)
        r = self.responses.pop(0)
        if isinstance(r, BaseException):
            raise r
        return r


class _FailingClient:
    def extract(self, text):
        raise ValueError("model retired")


def _insert_pdf(conn, *, url, sha, text="text", kind="agency_board", doc_num=None, reference=None):
    conn.execute(
        "INSERT INTO background_pdf (url, kind, sha256, text, document_number, reference) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (url, kind, sha, text, doc_num, reference),
    )
    conn.commit()


def _cache_doc(conn, *, url, sha, extraction, kind="agency_board", text="text", doc_num=None, reference=None, version=EXTRACTOR_VERSION):
    _insert_pdf(conn, url=url, sha=sha, text=text, kind=kind, doc_num=doc_num, reference=reference)
    mark_extracted(conn, sha, version, result_json=json.dumps(extraction))


def _write_gt(tmp_path, entries, url="https://example.com/d01.pdf"):
    gt = {
        "labeller": "test",
        "documents": [
            {
                "id": "D01",
                "url": url,
                "none_present": False,
                "completed": True,
                "entries": entries,
            }
        ],
    }
    path = tmp_path / "gt.json"
    path.write_text(json.dumps(gt))
    return path


def _one_contract(declared):
    return {
        "contracts": [
            {
                "reference": "RFT 1",
                "declared_submissions": declared,
                "bids": [{"supplier_name": "A", "amount_raw": "$1"}],
                "awards": [],
            }
        ]
    }


def _cache_award_summary(conn, sha, version, *bidders):
    result = {"contracts": [{"reference": "RFT 1", "bids": [{"supplier_name": b} for b in bidders]}]}
    mark_extracted(conn, sha, version, result_json=json.dumps(result))


def _award_summary_bidders(conn):
    return {
        r["bidder_name_raw"]
        for r in conn.execute("SELECT bidder_name_raw FROM bid WHERE source='award_summary'")
    }


def test_unknown_corpus_raises(conn):
    with pytest.raises(ValueError, match="Unknown corpus 'bogus'"):
        extract_corpus(conn, "bogus", client=FakeClient(), labels={})


@pytest.mark.parametrize(
    "text, label, precache, expected_calls, stat_key",
    [
        ("some text", False, False, 0, "skipped_classification"),
        ("contract text", True, False, 1, "extracted"),
        ("mystery text", None, False, 1, "extracted"),
        ("already done", None, True, 0, "cached"),
        (None, None, False, 0, "no_text"),
    ],
)
def test_extract_corpus_gating_and_caching(conn, text, label, precache, expected_calls, stat_key):
    url = "https://example.com/doc.pdf"
    _insert_pdf(conn, url=url, sha="sha1", text=text)
    if precache:
        mark_extracted(conn, "sha1", EXTRACTOR_VERSION, result_json='{"contracts": []}')

    labels = {} if label is None else {url: label}
    result = {"contracts": [{"reference": "RFT 999", "bids": [], "awards": []}]}
    client = FakeClient(result)
    stats = extract_corpus(
        conn,
        "trca",
        client=client,
        labels=labels,
        where="kind='agency_board'",
        classifier=None,
    )

    assert len(client.calls) == expected_calls
    assert stats[stat_key] == 1
    if stat_key == "extracted":
        cached = json.loads(get_extraction(conn, "sha1", EXTRACTOR_VERSION))
        assert cached["contracts"][0]["reference"] == "RFT 999"


def test_extract_corpus_respects_limit(conn):
    for i in range(5):
        _insert_pdf(conn, url=f"https://example.com/{i}.pdf", sha=f"sha{i}", text=f"text {i}")

    client = FakeClient()
    stats = extract_corpus(
        conn, "trca", client=client, labels={}, where="kind='agency_board'", limit=2, classifier=None
    )
    assert len(client.calls) == 2
    assert stats["extracted"] == 2


@pytest.mark.parametrize(
    "extraction, expected_delta",
    [
        (
            {
                "contracts": [
                    {
                        "reference": "RFT 123",
                        "declared_submissions": 5,
                        "bids": [{"supplier_name": "A"}, {"supplier_name": "B"}, {"supplier_name": "C"}],
                        "awards": [],
                    }
                ]
            },
            -2,
        ),
        (_one_contract("8"), -7),
        (
            {
                "contracts": [
                    {
                        "reference": "RFT 456",
                        "declared_submissions": 2,
                        "declared_compliant": 2,
                        "bids": [
                            {"supplier_name": "A", "status": "compliant"},
                            {"supplier_name": "B", "status": "compliant"},
                            {"supplier_name": "C", "status": "non_compliant"},
                        ],
                        "awards": [],
                    }
                ]
            },
            None,
        ),
        (_one_contract(None), None),
        (_one_contract("eight"), None),
        (_one_contract(""), None),
        (_one_contract("8.5"), None),
        (_one_contract(True), None),
        (_one_contract([8]), None),
        (_one_contract({"n": 8}), None),
    ],
)
def test_check_declared_counts(extraction, expected_delta):
    flags = check_declared_counts(extraction)
    if expected_delta is None:
        assert flags == []
    else:
        assert len(flags) == 1
        assert flags[0]["delta"] == expected_delta


def test_extract_corpus_stores_flags_on_shortfall(conn):
    _insert_pdf(conn, url="https://example.com/flagged.pdf", sha="ggg")
    stats = extract_corpus(
        conn,
        "trca",
        client=FakeClient(_one_contract("8")),
        labels={},
        where="kind='agency_board'",
        classifier=None,
    )
    assert stats["extracted"] == 1
    assert stats["errors"] == 0
    assert stats["count_flags"] == 1

    cached = json.loads(get_extraction(conn, "ggg", EXTRACTOR_VERSION))
    assert cached["_flags"][0]["declared"] == 8
    assert cached["_flags"][0]["actual"] == 1


@pytest.mark.parametrize(
    "text, max_chars, expected",
    [
        ("", 1, [""]),
        ("short text", 10, ["short text"]),
        ("abc\n\ndefgh", 6, ["abc\n\n", "defgh"]),
        ("\n\nabc\n\n", 1, list("\n\nabc\n\n")),
    ],
)
def test_split_document(text, max_chars, expected):
    assert split_document(text, max_chars=max_chars) == expected


def test_split_document_rejects_non_positive_limit():
    with pytest.raises(ValueError, match="max_chars must be positive"):
        split_document("text", max_chars=0)


@pytest.mark.parametrize(
    "text, expected_requests",
    [("short paragraph", 1), ("abcde" * 80_000 + "vwxyz" * 20_000, 2)],
    ids=["short", "500k-paragraph"],
)
def test_extract_corpus_bounds_requests_without_changing_text(conn, text, expected_requests):
    _insert_pdf(conn, url="https://example.com/report.pdf", sha="report", text=text, kind="award_summary")
    client = FakeClient()

    stats = extract_corpus(conn, "award_summary", client=client, labels={}, max_chars=400_000)

    assert stats["extracted"] == 1
    assert len(client.calls) == expected_requests
    assert all(len(chunk) <= 400_000 for chunk in client.calls)
    assert "".join(client.calls) == text


def test_extract_corpus_splits_large_doc_and_merges(conn):
    big_text = "\n\n".join("x" * 200 for _ in range(10))
    _insert_pdf(conn, url="https://example.com/big.pdf", sha="hhh", text=big_text)

    client = _SequenceClient(
        {"contracts": [{"reference": "RFT A", "bids": [{"supplier_name": "X", "amount_raw": "$1"}], "awards": []}]},
        {"contracts": [{"reference": "RFT B", "bids": [{"supplier_name": "Y", "amount_raw": "$2"}], "awards": []}]},
        {"contracts": []},
        {"contracts": []},
        {"contracts": []},
    )
    stats = extract_corpus(
        conn, "trca", client=client, labels={}, where="kind='agency_board'", max_chars=500, classifier=None
    )
    assert stats["split"] >= 1
    assert len(client.calls) > 1

    cached = json.loads(get_extraction(conn, "hhh", EXTRACTOR_VERSION))
    refs = {c["reference"] for c in cached["contracts"]}
    assert {"RFT A", "RFT B"} <= refs


def test_dedup_contracts_merges_on_reference_and_preserves_unreferenced():
    contracts = [
        {"reference": "RFT 1", "bids": [{"supplier_name": "A"}], "awards": []},
        {"reference": "RFT 1", "bids": [{"supplier_name": "A"}, {"supplier_name": "B"}], "awards": []},
        {"reference": "RFT 2", "bids": [{"supplier_name": "C"}], "awards": []},
        {"reference": None, "bids": [{"supplier_name": "D"}], "awards": []},
        {"reference": "", "bids": [{"supplier_name": "E"}], "awards": []},
    ]
    result = dedup_contracts(contracts)
    assert len(result) == 4
    rft1 = next(c for c in result if c["reference"] == "RFT 1")
    assert len(rft1["bids"]) == 2
    no_ref_names = [c["bids"][0]["supplier_name"] for c in result if not c.get("reference")]
    assert no_ref_names == ["D", "E"]


def test_dedup_contracts_merges_bids_and_awards_across_chunks():
    contracts = [
        {
            "reference": "RFT 100",
            "solicitation_type": "RFT",
            "title": "Watermain Replacement",
            "bids": [
                {"supplier_name": "Alpha Ltd.", "amount_raw": "$100,000", "amount_basis": "plus_HST", "status": "compliant", "rank": 1},
                {"supplier_name": "Beta Inc.", "amount_raw": "$120,000", "amount_basis": "plus_HST", "status": "compliant", "rank": 2},
            ],
            "awards": [],
            "decision_date": None,
        },
        {
            "reference": "RFT 100",
            "solicitation_type": "unknown",
            "title": "",
            "bids": [],
            "awards": [
                {"supplier_name": "Alpha Ltd.", "amount_raw": "$100,000", "amount_basis": "plus_HST", "contingency_raw": "10%", "value_confidential": False},
            ],
            "decision_date": "2025-05-01",
        },
    ]
    merged = dedup_contracts(contracts)
    assert len(merged) == 1
    c = merged[0]
    assert [b["supplier_name"] for b in c["bids"]] == ["Alpha Ltd.", "Beta Inc."]
    assert len(c["awards"]) == 1 and c["awards"][0]["supplier_name"] == "Alpha Ltd."
    assert c["decision_date"] == "2025-05-01"
    assert c["solicitation_type"] == "RFT"
    assert "_merge_conflicts" not in c


def test_dedup_contracts_dedups_identical_facts_and_keeps_distinct_lines():
    contracts = [
        {
            "reference": "VOR 200",
            "bids": [
                {"supplier_name": "Alpha Ltd.", "amount_raw": "$100,000", "amount_basis": "unknown", "status": "not_stated", "rank": None},
                {"supplier_name": "Beta Inc.", "amount_raw": "$150,000", "amount_basis": "plus_HST", "status": "compliant", "rank": 2},
            ],
            "awards": [
                {"supplier_name": "Alpha Ltd.", "amount_raw": "$100,000", "amount_basis": "plus_HST", "contingency_raw": None, "value_confidential": False},
                {"supplier_name": "Alpha Ltd.", "amount_raw": "$200,000", "amount_basis": "plus_HST", "contingency_raw": None, "value_confidential": False},
            ],
        },
        {
            "reference": "VOR 200",
            "bids": [
                # Enriches Alpha without double-counting, repeats Beta identically, adds Gamma.
                {"supplier_name": "Alpha Ltd.", "amount_raw": "$100,000", "amount_basis": "plus_HST", "status": "compliant", "rank": 1},
                {"supplier_name": "Beta Inc.", "amount_raw": "$150,000", "amount_basis": "plus_HST", "status": "compliant", "rank": 2},
                {"supplier_name": "Gamma Co.", "amount_raw": "$175,000", "amount_basis": "plus_HST", "status": "compliant", "rank": 3},
            ],
            "awards": [
                # Repeats one Alpha line and adds distinct Beta award line.
                {"supplier_name": "Alpha Ltd.", "amount_raw": "$100,000", "amount_basis": "plus_HST", "contingency_raw": None, "value_confidential": False},
                {"supplier_name": "Beta Inc.", "amount_raw": "$150,000", "amount_basis": "plus_HST", "contingency_raw": None, "value_confidential": False},
            ],
        },
    ]
    merged = dedup_contracts(contracts)
    assert len(merged) == 1
    c = merged[0]
    assert [b["supplier_name"] for b in c["bids"]] == ["Alpha Ltd.", "Beta Inc.", "Gamma Co."]
    assert c["bids"][0]["amount_basis"] == "plus_HST" and c["bids"][0]["status"] == "compliant" and c["bids"][0]["rank"] == 1
    assert [(a["supplier_name"], a["amount_raw"]) for a in c["awards"]] == [
        ("Alpha Ltd.", "$100,000"),
        ("Alpha Ltd.", "$200,000"),
        ("Beta Inc.", "$150,000"),
    ]
    assert "_merge_conflicts" not in c


def test_dedup_contracts_keeps_conflicts_reviewable_without_double_counting():
    contracts = [
        {
            "reference": "RFP 300",
            "decision_date": "2025-01-10",
            "bids": [{"supplier_name": "Alpha Ltd.", "amount_raw": "$100,000", "amount_basis": "plus_HST", "status": "compliant", "rank": 1}],
            "awards": [{"supplier_name": "Alpha Ltd.", "amount_raw": "$100,000", "amount_basis": "plus_HST", "value_confidential": False}],
        },
        {
            "reference": "RFP 300",
            "decision_date": "2025-02-14",
            "bids": [{"supplier_name": "Alpha Ltd.", "amount_raw": "$113,000", "amount_basis": "including_HST", "status": "compliant", "rank": 1}],
            "awards": [{"supplier_name": "Alpha Ltd.", "amount_raw": "$113,000", "amount_basis": "including_HST", "value_confidential": False}],
        },
    ]
    merged = dedup_contracts(contracts)
    assert len(merged) == 1
    c = merged[0]
    # No double-counting in bids or awards.
    assert len(c["bids"]) == 1 and c["bids"][0]["amount_raw"] == "$100,000"
    assert len(c["awards"]) == 1 and c["awards"][0]["amount_raw"] == "$100,000"
    assert c["decision_date"] == "2025-01-10"
    # Conflicting facts preserved for review.
    conflicts = c["_merge_conflicts"]
    by_kind = {entry["kind"]: entry for entry in conflicts}
    assert set(by_kind) == {"bid", "award", "field"}
    assert by_kind["bid"]["conflicting"]["amount_raw"] == "$113,000"
    assert by_kind["bid"]["differing_fields"] == ["amount_basis", "amount_raw"]
    assert by_kind["award"]["conflicting"]["amount_raw"] == "$113,000"
    assert by_kind["field"] == {
        "kind": "field",
        "field": "decision_date",
        "kept": "2025-01-10",
        "conflicting": "2025-02-14",
    }


def test_sync_extract_corpus_split_retains_bids_and_awards(conn):
    big_text = "\n\n".join(f"Section {i}: " + ("y" * 220) for i in range(4))
    _insert_pdf(conn, url="https://pub-trca.escribemeetings.com/split-merge.pdf", sha="split-sync", text=big_text)

    client = _SequenceClient(
        {
            "contracts": [
                {
                    "reference": "RFT 555",
                    "bids": [
                        {"supplier_name": "Alpha", "amount_raw": "$100", "status": "compliant"},
                        {"supplier_name": "Beta", "amount_raw": "$120", "status": "compliant"},
                    ],
                    "awards": [],
                }
            ]
        },
        {
            "contracts": [
                {
                    "reference": "RFT 555",
                    "bids": [],
                    "awards": [{"supplier_name": "Alpha", "amount_raw": "$100"}],
                }
            ]
        },
        {"contracts": []},
        {"contracts": []},
    )
    stats = extract_corpus(
        conn, "trca", client=client, labels={}, where="kind='agency_board'", max_chars=500, classifier=None
    )
    assert stats["split"] == 1
    cached = json.loads(get_extraction(conn, "split-sync", EXTRACTOR_VERSION))
    assert len(cached["contracts"]) == 1
    c = cached["contracts"][0]
    assert {b["supplier_name"] for b in c["bids"]} == {"Alpha", "Beta"}
    assert [a["supplier_name"] for a in c["awards"]] == ["Alpha"]


def test_backfill_agency_bids_from_extraction(conn):
    conn.execute("INSERT INTO buyer (id, slug, name) VALUES (2, 'trca', 'TRCA')")
    _cache_doc(
        conn,
        url="https://pub-trca.escribemeetings.com/report.pdf",
        sha="aaa",
        extraction={
            "contracts": [
                {
                    "reference": "10037330",
                    "bids": [
                        {"supplier_name": "Acme Ltd.", "amount_raw": "$100.00"},
                        {"supplier_name": "Beta Inc.", "amount_raw": "$200.00"},
                    ],
                    "awards": [{"supplier_name": "Acme Ltd.", "amount_raw": "$100.00"}],
                }
            ]
        },
    )

    result = backfill_from_extraction(conn, "trca")
    assert result["bids_written"] == 2
    assert result["awards_written"] == 1
    names = {r["bidder_name_raw"] for r in conn.execute("SELECT bidder_name_raw FROM agency_bid WHERE source='trca_board'")}
    assert names == {"Acme Ltd.", "Beta Inc."}
    awards = conn.execute("SELECT supplier_name_raw FROM agency_award WHERE source='trca_board'").fetchall()
    assert [a["supplier_name_raw"] for a in awards] == ["Acme Ltd."]


def test_backfill_bid_table_from_extraction(conn):
    _cache_doc(
        conn,
        url="https://example.com/form.pdf",
        kind="award_summary",
        sha="bbb",
        doc_num="5247418372",
        extraction={
            "contracts": [
                {
                    "reference": "RFT 999",
                    "bids": [
                        {"supplier_name": "Alpha Co.", "amount_raw": "$500.00"},
                        {"supplier_name": "Gamma Inc.", "amount_raw": "$600.00"},
                    ],
                    "awards": [],
                }
            ]
        },
    )

    result = backfill_from_extraction(conn, "award_summary")
    assert result["bids_written"] == 2
    bids = conn.execute("SELECT document_number FROM bid WHERE source='award_summary'").fetchall()
    assert len(bids) == 2
    assert bids[0]["document_number"] == "5247418372"


@pytest.mark.parametrize(
    "amount_basis, hst_basis",
    [
        ("including_HST", "including"),
        ("plus_HST", "excluding"),
        ("net_of_taxes", None),
        ("unknown", None),
        (None, None),
        ("something_new", None),
    ],
)
def test_backfill_maps_amount_basis_onto_hst_basis(conn, amount_basis, hst_basis):
    bid = {"supplier_name": "Alpha Co.", "amount_raw": "$500.00"}
    if amount_basis is not None:
        bid["amount_basis"] = amount_basis
    _cache_doc(
        conn,
        url="https://example.com/hhh.pdf",
        kind="award_summary",
        sha="hhh",
        doc_num="5247418372",
        extraction={"contracts": [{"reference": "RFT 999", "bids": [bid], "awards": []}]},
    )

    backfill_from_extraction(conn, "award_summary")
    row = conn.execute("SELECT hst_basis, price_header FROM bid WHERE source='award_summary'").fetchone()
    assert row["hst_basis"] == hst_basis
    assert row["price_header"] is None


def test_backfill_committee_keys_each_contract_on_its_own_document_number(conn):
    _cache_doc(
        conn,
        url="https://example.com/ccc.pdf",
        kind="committee_award",
        sha="ccc",
        doc_num="1111122222",
        extraction={
            "contracts": [
                {"reference": "Request for Tender No. 1111122222", "bids": [{"supplier_name": "Alpha Co.", "amount_raw": "$1.00"}]},
                {
                    "reference": "Doc3333344444",
                    "bids": [
                        {"supplier_name": "Beta Inc.", "amount_raw": "$2.00"},
                        {"supplier_name": "Alpha Co.", "amount_raw": "$1.00"},
                    ],
                },
            ]
        },
    )

    result = backfill_from_extraction(conn, "committee")
    assert result["bids_written"] == 3
    got = sorted(
        (r["document_number"], r["bidder_name_raw"])
        for r in conn.execute("SELECT document_number, bidder_name_raw FROM bid WHERE source='committee_award'")
    )
    assert got == [
        ("1111122222", "Alpha Co."),
        ("3333344444", "Alpha Co."),
        ("3333344444", "Beta Inc."),
    ]


@pytest.mark.parametrize(
    "reference",
    [
        "",
        None,
        "RFP 999",
        "Doc3333344444, Contract No. 22TE-17WS",
        "Tender Call No. 317-2010, Contract No. 10TE-17WS",
        "Request for Quotation 3905-10-0097",
        "1111111111",
    ],
)
def test_backfill_committee_unusable_reference_falls_back_to_pdf_document(conn, reference):
    _cache_doc(
        conn,
        url="https://example.com/ddd.pdf",
        kind="committee_award",
        sha="ddd",
        doc_num="5555566666",
        extraction={"contracts": [{"reference": reference, "bids": [{"supplier_name": "Alpha Co.", "amount_raw": "$1.00"}]}]},
    )

    backfill_from_extraction(conn, "committee")
    rows = conn.execute("SELECT document_number FROM bid WHERE source='committee_award'").fetchall()
    assert [r["document_number"] for r in rows] == ["5555566666"]


def test_backfill_award_summary_ignores_contract_reference(conn):
    _cache_doc(
        conn,
        url="https://example.com/eee.pdf",
        kind="award_summary",
        sha="eee",
        doc_num="5247418372",
        extraction={"contracts": [{"reference": "Doc3333344444", "bids": [{"supplier_name": "Alpha Co.", "amount_raw": "$1.00"}]}]},
    )

    backfill_from_extraction(conn, "award_summary")
    rows = conn.execute("SELECT document_number FROM bid WHERE source='award_summary'").fetchall()
    assert [r["document_number"] for r in rows] == ["5247418372"]


def test_backfill_safety_guards(conn):
    with pytest.raises(ValueError, match="Unknown corpus 'bogus'"):
        backfill_from_extraction(conn, "bogus")

    # Unseeded buyer raises RuntimeError.
    _cache_doc(
        conn,
        url="https://pub-trca.escribemeetings.com/unseeded.pdf",
        sha="unseeded",
        extraction={"contracts": [{"reference": "10037330", "bids": [{"supplier_name": "Acme"}]}]},
    )
    with pytest.raises(RuntimeError, match="buyer is not seeded"):
        backfill_from_extraction(conn, "trca")

    # Empty supplier names are skipped cleanly across award_summary and agency corpora.
    conn.execute("INSERT INTO buyer (id, slug, name) VALUES (2, 'trca', 'TRCA')")
    _cache_doc(
        conn,
        url="https://pub-trca.escribemeetings.com/empty_name.pdf",
        sha="trca_empty",
        extraction={
            "contracts": [
                {
                    "reference": "10037331",
                    "bids": [{"supplier_name": ""}, {"supplier_name": "Valid Bid"}],
                    "awards": [{"supplier_name": None}, {"supplier_name": "Valid Award"}],
                }
            ]
        },
    )
    _cache_doc(
        conn,
        url="https://example.com/as_empty.pdf",
        kind="award_summary",
        sha="as_empty",
        doc_num="1234567890",
        extraction={"contracts": [{"reference": "RFT 1", "bids": [{"supplier_name": ""}, {"supplier_name": "AS Co."}]}]},
    )

    assert backfill_from_extraction(conn, "trca")["bids_written"] == 2
    assert backfill_from_extraction(conn, "award_summary")["bids_written"] == 1


def test_backfill_rebuild_drops_rows_no_longer_derived(conn):
    _insert_pdf(conn, url="https://example.com/a.pdf", kind="award_summary", sha="s1", doc_num="1111111111")
    _cache_award_summary(conn, "s1", EXTRACTOR_VERSION, "Alpha Co.", "Stale Ltd.")
    backfill_from_extraction(conn, "award_summary")
    _cache_award_summary(conn, "s1", EXTRACTOR_VERSION, "Alpha Co.")

    backfill_from_extraction(conn, "award_summary")
    assert _award_summary_bidders(conn) == {"Alpha Co."}


def test_backfill_empty_derived_set_deletes_nothing(conn):
    conn.execute(
        "INSERT INTO bid (bidder_name_raw, document_number, source) "
        "VALUES ('Kept Inc.', '1111111111', 'award_summary')"
    )
    conn.commit()

    result = backfill_from_extraction(conn, "award_summary")
    assert result["bids_written"] == 0
    assert _award_summary_bidders(conn) == {"Kept Inc."}


def test_backfill_coverage_floor_guards_partial_reextraction(conn):
    for i in range(4):
        _insert_pdf(conn, url=f"https://example.com/{i}.pdf", kind="award_summary", sha=f"s{i}", doc_num=f"{i}" * 10)
        _cache_award_summary(conn, f"s{i}", "v0-old", f"Old Bidder {i}")
        conn.execute(
            "INSERT INTO bid (bidder_name_raw, document_number, source) VALUES (?, ?, 'award_summary')",
            (f"Old Bidder {i}", f"{i}" * 10),
        )
    conn.commit()

    _cache_award_summary(conn, "s0", EXTRACTOR_VERSION, "New Bidder 0")
    with pytest.raises(RuntimeError, match="1 of 4"):
        backfill_from_extraction(conn, "award_summary")
    assert _award_summary_bidders(conn) == {f"Old Bidder {i}" for i in range(4)}

    for i in (1, 2):
        _cache_award_summary(conn, f"s{i}", EXTRACTOR_VERSION, f"New Bidder {i}")
    result = backfill_from_extraction(conn, "award_summary")
    assert result["bids_written"] == 3
    # Above the swap floor, unresolved documents still own their supported facts.
    assert _award_summary_bidders(conn) == {f"New Bidder {i}" for i in range(3)} | {"Old Bidder 3"}
    _cache_award_summary(conn, "s3", EXTRACTOR_VERSION, "New Bidder 3")
    backfill_from_extraction(conn, "award_summary")
    assert _award_summary_bidders(conn) == {f"New Bidder {i}" for i in range(4)}


@pytest.mark.parametrize("pending", [False, True])
def test_refresh_preserves_failed_or_pending_replacement(conn, monkeypatch, pending):
    from toronto_bids import extract
    from toronto_bids.batch_extraction import ExtractionPending

    for i in range(2):
        _insert_pdf(conn, url=f"https://example.com/{i}.pdf", kind="award_summary", sha=f"s{i}", doc_num=f"{i}" * 10)
        _cache_award_summary(conn, f"s{i}", EXTRACTOR_VERSION, f"Bidder {i}")
    backfill_from_extraction(conn, "award_summary")
    # An updated PDF at the same URL has a new hash, so it doesn't count toward the coverage floor.
    conn.execute("UPDATE background_pdf SET sha256='replacement' WHERE sha256='s1'")
    conn.commit()
    error = ExtractionPending("queued") if pending else ValueError("malformed response")
    monkeypatch.setattr(extract, "ExtractionClient", lambda: _SequenceClient(error))
    log = []
    extract_and_backfill(conn, "award_summary", log=log.append)
    assert any(("PENDING" if pending else "FAILED") in line for line in log)
    assert _award_summary_bidders(conn) == {"Bidder 0", "Bidder 1"}
    _cache_award_summary(conn, "replacement", EXTRACTOR_VERSION, "Corrected")
    backfill_from_extraction(conn, "award_summary")
    assert _award_summary_bidders(conn) == {"Bidder 0", "Corrected"}


@pytest.mark.parametrize("invalid", [
    {}, {"contracts": None}, {"contracts": [{"bids": "bad"}]},
    {"contracts": [{"bids": [{"supplier_name": "Bad price", "amount_raw": False}]}]},
    {"contracts": [{"reference": ["Bad reference"], "bids": [{"supplier_name": "Bad reference"}]}]},
    {"contracts": [{"awards": [{"supplier_name": "Bad flag", "value_confidential": "false"}]}]},
])
def test_malformed_cached_result_cannot_erase_supported_facts(conn, invalid):
    for i in range(2):
        _insert_pdf(conn, url=f"https://example.com/{i}.pdf", kind="award_summary", sha=f"s{i}", doc_num=f"{i}" * 10)
        _cache_award_summary(conn, f"s{i}", EXTRACTOR_VERSION, f"Bidder {i}")
    backfill_from_extraction(conn, "award_summary")
    mark_extracted(conn, "s1", EXTRACTOR_VERSION, result_json=json.dumps(invalid))
    with pytest.raises(ValueError, match="example.com/1.pdf"):
        backfill_from_extraction(conn, "award_summary")
    assert _award_summary_bidders(conn) == {"Bidder 0", "Bidder 1"}


def test_pending_agency_document_keeps_its_bid_and_award_while_others_change(conn):
    conn.execute("INSERT INTO buyer (id, slug, name) VALUES (2, 'trca', 'TRCA')")
    for i in range(2):
        _cache_doc(conn, url=f"https://pub-trca.escribemeetings.com/{i}.pdf", sha=f"s{i}",
                   extraction={"contracts": [{"reference": f"1001234{i}", "bids": [{"supplier_name": f"Bid {i}"}],
                                              "awards": [{"supplier_name": f"Winner {i}"}]}]})
    backfill_from_extraction(conn, "trca")
    conn.execute("UPDATE background_pdf SET sha256='new' WHERE sha256='s1'")
    mark_extracted(conn, "s0", EXTRACTOR_VERSION, result_json=json.dumps({"contracts": [
        {"reference": "10012340", "bids": [{"supplier_name": "Changed"}], "awards": [{"supplier_name": "Changed"}]},
    ]}))
    backfill_from_extraction(conn, "trca")
    assert {r[0] for r in conn.execute("SELECT bidder_name_raw FROM agency_bid")} == {"Changed", "Bid 1"}
    assert {r[0] for r in conn.execute("SELECT supplier_name_raw FROM agency_award")} == {"Changed", "Winner 1"}


def test_repeated_reports_preserve_the_same_heading_and_source_across_sqlite_plans(conn):
    conn.execute("INSERT INTO buyer (id, slug, name) VALUES (2, 'trca', 'TRCA')")
    for label in ("individual report", "minutes"):
        _cache_doc(conn, url=f"https://pub-trca.escribemeetings.com/{label}.pdf", sha=label,
                   extraction={"contracts": [{"reference": "10012345", "title": label,
                                              "bids": [{"supplier_name": "Firm"}],
                                              "awards": [{"supplier_name": "Firm", "amount_raw": "$85"}]}]})

    def replay(reverse):
        conn.execute(f"PRAGMA reverse_unordered_selects={reverse}")
        conn.execute("DELETE FROM agency_solicitation")
        backfill_from_extraction(conn, "trca")
        return tuple(conn.execute("SELECT s.title,b.report_url,a.report_url FROM agency_solicitation s "
                                  "JOIN agency_bid b USING(buyer_id,native_ref) "
                                  "JOIN agency_award a USING(buyer_id,native_ref)").fetchone())

    assert replay(0) == replay(1)


def test_pending_agency_rows_resist_conflicting_keys_from_another_active_report(conn):
    conn.execute("INSERT INTO buyer (id, slug, name) VALUES (2, 'trca', 'TRCA')")
    active = "https://pub-trca.escribemeetings.com/current.pdf"
    pending = "https://pub-trca.escribemeetings.com/decision.pdf"

    def entry(price, date):
        return {"reference": "10012345", "decision_date": date,
                "bids": [{"supplier_name": "Firm", "amount_raw": price}],
                "awards": [{"supplier_name": "Firm", "amount_raw": "$85"}]}

    _cache_doc(conn, url=active, sha="a", extraction={"contracts": []})
    _cache_doc(conn, url=pending, sha="b", extraction={"contracts": [entry("$80", "2024-10-25")]})
    backfill_from_extraction(conn, "trca")
    conn.execute("UPDATE background_pdf SET sha256='new' WHERE sha256='b'")
    mark_extracted(conn, "a", EXTRACTOR_VERSION, result_json=json.dumps({"contracts": [
        entry("$85", "2024-10-11"), {"reference": "10012346", "bids": [{"supplier_name": "New"}]},
    ]}))
    backfill_from_extraction(conn, "trca")
    assert [tuple(row) for row in conn.execute(
        "SELECT bidder_name_raw,bid_price,report_url FROM agency_bid ORDER BY 1"
    )] == [("Firm", "$80", pending), ("New", None, active)]
    assert tuple(conn.execute("SELECT award_date,report_url FROM agency_award").fetchone()) == (
        "2024-10-25", pending,
    )
    mark_extracted(conn, "new", EXTRACTOR_VERSION, result_json='{"contracts":[]}')
    backfill_from_extraction(conn, "trca")
    assert tuple(conn.execute("SELECT award_date,report_url FROM agency_award").fetchone()) == (
        "2024-10-11", active,
    )


def test_committee_sweep_waits_for_all_parent_reports(conn):
    for i in range(2):
        _cache_doc(conn, url=f"https://example.com/{i}.pdf", kind="committee_award", sha=f"s{i}", doc_num="1111111111",
                   extraction={"contracts": [{"reference": f"RFT 123456789{i}", "bids": [{"supplier_name": f"Bid {i}"}]}]})
    backfill_from_extraction(conn, "committee")
    conn.execute("UPDATE background_pdf SET sha256='new' WHERE sha256='s1'")
    backfill_from_extraction(conn, "committee")
    assert {r[0] for r in conn.execute("SELECT bidder_name_raw FROM bid")} == {"Bid 0", "Bid 1"}
    _cache_award_summary(conn, "new", EXTRACTOR_VERSION, "Corrected")
    backfill_from_extraction(conn, "committee")
    assert {r[0] for r in conn.execute("SELECT bidder_name_raw FROM bid")} == {"Bid 0", "Corrected"}


@pytest.mark.parametrize("corpus,kind", [("committee", "committee_award"), ("award_summary", "award_summary")])
@pytest.mark.parametrize("code", [404, 410])
def test_dead_pdf_cannot_block_a_price_correction(conn, corpus, kind, code):
    _insert_pdf(conn, url="https://example.com/report", sha="report", kind=kind, doc_num="1234567890")
    _insert_pdf(conn, url="https://example.com/gone", sha=None, kind=kind,
                doc_num="2222222222" if corpus == "committee" else "1234567890")
    conn.execute("UPDATE background_pdf SET http_status=? WHERE sha256 IS NULL", (code,))
    for amount in ("$100", "$110"):
        extraction = {"contracts": [{"bids": [{"supplier_name": "Firm", "amount_raw": amount}]}]}
        mark_extracted(conn, "report", EXTRACTOR_VERSION, json.dumps(extraction))
        backfill_from_extraction(conn, corpus)
        assert [r[0] for r in conn.execute("SELECT bid_price FROM bid")] == [amount]


@pytest.mark.parametrize("corpus,code,slug", [("ep", "EP", "exhibition-place"), ("zoo", "ZB", "toronto-zoo")])
def test_retire_only_verified_empty_board_meeting_keys(conn, corpus, code, slug):
    source = f"{corpus}_board"
    conn.execute("INSERT INTO buyer(id,slug,name) VALUES (1,?,?)", (slug, slug))
    for n in range(1, 9):
        ref = f"2020.{code}{n}"
        url = f"https://www.toronto.ca/legdocs/mmis/2020/{code.lower()}/bgrd/backgroundfile-{9000+n}.pdf"
        _cache_doc(conn, url=url, sha=f"{n}" * 64, reference=ref, text="Important  purchase\nreport",
                   extraction={"contracts": [{"reference": f"Contract {n}", "bids": [{"supplier_name": "Firm"}]}]})
        conn.execute(
            "INSERT INTO agency_solicitation(buyer_id,native_ref,title,status,source,posted_date,portal_url) "
            "VALUES(1, ?, ?, ?, ?, ?, ?)",
            (ref + ".7" if n == 2 else ref, "A different title" if n == 3 else "Important purchase report",
             "cancelled" if n == 4 else "awarded", source, "2020-05-04" if n == 5 else None, url if n == 6 else None),
        )
        if n == 7:
            conn.execute("INSERT INTO agency_bid(buyer_id,native_ref,bidder_name_raw,source) "
                         "VALUES(1, ?, 'Another bidder', 'other')", (ref,))
        if n == 8:
            conn.execute("INSERT INTO agency_award(buyer_id,native_ref,supplier_name_raw,source) "
                         "VALUES(1, ?, 'Another winner', 'other')", (ref,))
    for _ in range(2):
        backfill_from_extraction(conn, corpus)
        remaining = {r[0] for r in conn.execute("SELECT native_ref FROM agency_solicitation WHERE native_ref LIKE '2020.%'")}
        assert remaining == {f"2020.{code}2.7", *(f"2020.{code}{n}" for n in range(3, 9))}
        assert conn.execute("SELECT count(*) FROM background_pdf").fetchone()[0] == 8


@pytest.mark.parametrize("failure_point", ["upsert", "sweep"])
def test_backfill_rolls_back_on_swap_or_sweep_failure(conn, monkeypatch, failure_point):
    import toronto_bids.store.db as db

    _insert_pdf(conn, url="https://example.com/a.pdf", kind="award_summary", sha="s1", doc_num="1111111111")
    _cache_award_summary(conn, "s1", EXTRACTOR_VERSION, "Alpha Co.", "Beta Inc.")
    backfill_from_extraction(conn, "award_summary")
    _cache_award_summary(conn, "s1", EXTRACTOR_VERSION, "Alpha Co.", "Gamma Ltd.")

    target = conn
    if failure_point == "upsert":
        real = db._rebuild_upsert
        calls = []

        def flaky(c, row):
            calls.append(row)
            if len(calls) == 2:
                raise RuntimeError("disk full")
            return real(c, row)

        monkeypatch.setattr(db, "_rebuild_upsert", flaky)
    else:
        class FailingSweep:
            def __init__(self, real):
                self._real = real

            def __getattr__(self, name):
                return getattr(self._real, name)

            def execute(self, sql, *args):
                if sql.startswith("DELETE FROM bid WHERE"):
                    raise RuntimeError("disk full")
                return self._real.execute(sql, *args)

        target = FailingSweep(conn)

    with pytest.raises(RuntimeError, match="disk full"):
        backfill_from_extraction(target, "award_summary")

    assert _award_summary_bidders(conn) == {"Alpha Co.", "Beta Inc."}


_OLD = "2020-01-01 00:00:00"


@pytest.mark.parametrize("corpus", ["award_summary", "trca"])
def test_backfill_rebuild_preserves_first_seen_of_surviving_rows(conn, corpus):
    if corpus == "award_summary":
        _insert_pdf(conn, url="https://example.com/a.pdf", kind="award_summary", sha="s1", doc_num="1111111111")
        _cache_award_summary(conn, "s1", EXTRACTOR_VERSION, "Alpha Co.", "Stale Ltd.")
        tables = ("bid",)
    else:
        conn.execute("INSERT INTO buyer (id, slug, name) VALUES (2, 'trca', 'TRCA')")
        _cache_doc(
            conn,
            url="https://pub-trca.escribemeetings.com/r.pdf",
            sha="aaa",
            extraction={
                "contracts": [
                    {
                        "reference": "10037330",
                        "bids": [{"supplier_name": "Acme Ltd.", "amount_raw": "$100.00"}],
                        "awards": [{"supplier_name": "Acme Ltd.", "amount_raw": None}],
                    }
                ]
            },
        )
        tables = ("agency_bid", "agency_award")

    backfill_from_extraction(conn, corpus)
    for table in tables:
        conn.execute(f"UPDATE {table} SET first_seen = ?, last_seen = ?", (_OLD, _OLD))
    conn.commit()

    if corpus == "award_summary":
        before_id = conn.execute("SELECT id FROM bid WHERE bidder_name_raw = 'Alpha Co.'").fetchone()[0]
        _cache_award_summary(conn, "s1", EXTRACTOR_VERSION, "Alpha Co.", "New Inc.")
        backfill_from_extraction(conn, corpus)
        rows = {
            r["bidder_name_raw"]: (r["id"], r["first_seen"], r["last_seen"])
            for r in conn.execute("SELECT id, bidder_name_raw, first_seen, last_seen FROM bid WHERE source='award_summary'")
        }
        assert set(rows) == {"Alpha Co.", "New Inc."}
        assert rows["Alpha Co."][0] == before_id
        assert rows["Alpha Co."][1] == _OLD and rows["Alpha Co."][2] > _OLD
        assert rows["New Inc."][1] > _OLD
    else:
        backfill_from_extraction(conn, corpus)
        for table in tables:
            rows = conn.execute(f"SELECT first_seen, last_seen FROM {table}").fetchall()
            assert len(rows) == 1, table
            assert rows[0]["first_seen"] == _OLD and rows[0]["last_seen"] > _OLD


def test_backfill_rebuild_clears_unset_columns_and_leaves_other_sources_alone(conn):
    conn.execute(
        "INSERT INTO bid (bidder_name_raw, reference, source) VALUES ('Panel Bidder', '2018.BA1.1', 'bid_award_panel')"
    )
    _insert_pdf(conn, url="https://example.com/a.pdf", kind="award_summary", sha="s1", doc_num="1111111111")

    def cache(basis):
        bid = {"supplier_name": "Alpha Co.", "amount_raw": "$5.00", "amount_basis": basis}
        mark_extracted(conn, "s1", EXTRACTOR_VERSION, result_json=json.dumps({"contracts": [{"reference": "RFT 1", "bids": [bid]}]}))

    cache("including_HST")
    backfill_from_extraction(conn, "award_summary")
    cache("unknown")
    backfill_from_extraction(conn, "award_summary")

    assert conn.execute("SELECT hst_basis FROM bid WHERE source='award_summary'").fetchone()[0] is None
    assert conn.execute("SELECT COUNT(*) FROM bid WHERE source = 'bid_award_panel'").fetchone()[0] == 1


def test_extract_and_backfill_keyless_behavior(conn, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    conn.execute("INSERT INTO buyer (id, slug, name) VALUES (2, 'trca', 'TRCA')")
    _cache_doc(
        conn,
        url="https://pub-trca.escribemeetings.com/has-text.pdf",
        sha="ttt",
        extraction={"contracts": [{"reference": "10037330", "awards": [{"supplier_name": "Builder Co.", "amount_raw": "$1,000.00"}], "bids": []}]},
    )
    _insert_pdf(conn, url="https://pub-trca.escribemeetings.com/image-only.pdf", sha="iii", text=None)

    assert extract_and_backfill(conn, "trca")["awards_written"] == 1

    # With an uncached document that has text, missing credentials must raise.
    _insert_pdf(conn, url="https://example.com/uncached.pdf", kind="award_summary", sha="uuu", text="contract text")
    with pytest.raises(ValueError):
        extract_and_backfill(conn, "award_summary")


@pytest.mark.parametrize("bad", [
    {},
    {"contracts": [{"bids": [{"supplier_name": "Company", "amount_raw": {"price": "$60"}}]}]},
    {"contracts": [{"awards": [{"supplier_name": "Company", "amount_raw": 50000}]}]},
])
def test_malformed_document_is_never_cached_as_success(conn, bad):
    _insert_pdf(conn, url="https://example.com/changed.pdf", sha="bad")
    client = _SequenceClient(bad)
    stats = extract_corpus(conn, "trca", client=client, labels={}, where="kind='agency_board'", classifier=None)
    assert stats["errors"] == 1 and stats["extracted"] == 0
    assert not is_extracted(conn, "bad", EXTRACTOR_VERSION)


def test_one_bad_response_does_not_block_the_rest_of_the_corpus(conn):
    _insert_pdf(conn, url="https://example.com/a.pdf", sha="a1", text="text a")
    _insert_pdf(conn, url="https://example.com/b.pdf", sha="b1", text="text b")
    client = _SequenceClient(TypeError("unexpected shape"), {"contracts": []})
    logged = []

    stats = extract_corpus(
        conn, "trca", client=client, labels={}, where="kind='agency_board'", log=logged.append, classifier=None
    )

    assert stats["errors"] == 1
    assert stats["extracted"] == 1
    assert client.calls == ["text a", "text b"]
    assert not is_extracted(conn, "a1", EXTRACTOR_VERSION)
    assert is_extracted(conn, "b1", EXTRACTOR_VERSION)
    assert any("FAILED https://example.com/a.pdf" in m for m in logged)


@pytest.mark.parametrize(
    "client_factory, track_failures, expected_failures",
    [
        (_FailingClient, True, [("extract:award_summary", "2 of 2 documents failed extraction")]),
        (lambda: FakeClient(), True, []),
        (_FailingClient, False, None),
    ],
)
def test_extract_and_backfill_failure_reporting(conn, monkeypatch, client_factory, track_failures, expected_failures):
    import toronto_bids.extract as extract_mod

    monkeypatch.setattr(extract_mod, "ExtractionClient", client_factory)
    for i in range(2):
        _insert_pdf(conn, url=f"https://example.com/form{i}.pdf", kind="award_summary", sha=f"s{i}")

    failures = [] if track_failures else None
    logged = []
    result = extract_and_backfill(conn, "award_summary", log=logged.append, failures=failures)
    assert result["bids_written"] == 0
    if track_failures:
        assert failures == expected_failures
        if expected_failures:
            assert sum(m.startswith("  FAILED") for m in logged) == 2
            assert any("2 errors, 0 count flags" in m for m in logged)

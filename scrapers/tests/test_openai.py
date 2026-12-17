"""Direct OpenAI GPT-6 Luna provider and money-boundary tests; never call a paid API."""

import sqlite3
from unittest.mock import patch

import httpx
import pytest

from toronto_bids.extract import EXTRACTION_SCHEMA, EXTRACTOR_VERSION, ExtractionClient, build_prompt
from toronto_bids.llm_budget import BudgetExceeded, UsageBudget
from toronto_bids.openai_client import OpenAIExtractionClient, _charge


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr("toronto_bids.config.DATA_DIR", tmp_path)
    monkeypatch.delenv("TB_OPENAI_MODEL", raising=False)
    monkeypatch.delenv("TB_OPENAI_EFFORT", raising=False)
    monkeypatch.delenv("TB_OPENAI_SERVICE_TIER", raising=False)
    monkeypatch.delenv("TB_LLM_MONTHLY_USD", raising=False)
    return OpenAIExtractionClient(api_key="test-openai-key", retries=0)


def response(finish="stop", content='{"contracts": []}', refusal=None, service_tier="flex"):
    return {
        "service_tier": service_tier,
        "choices": [
            {
                "finish_reason": finish,
                "message": {"role": "assistant", "content": content, "refusal": refusal},
            }
        ],
        "usage": {
            "prompt_tokens": 2000,
            "completion_tokens": 400,
            "total_tokens": 2400,
            "prompt_tokens_details": {"cached_tokens": 1000},
            "completion_tokens_details": {"reasoning_tokens": 250},
        },
    }


def posted(monkeypatch, data, status=200):
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return httpx.Response(status, json=data, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    return calls


def rows(client):
    with sqlite3.connect(client.budget.path) as conn:
        return conn.execute("SELECT charged_microdollars, status FROM request").fetchall()


def test_default_provider_uses_direct_openai_and_never_falls_back(monkeypatch, tmp_path):
    monkeypatch.setattr("toronto_bids.config.DATA_DIR", tmp_path)
    with patch.dict(
        "os.environ",
        {"ANTHROPIC_API_KEY": "claude-key", "OPENROUTER_API_KEY": "legacy-key"},
        clear=True,
    ):
        with pytest.raises(ValueError, match="OPENAI_API_KEY"):
            ExtractionClient()
        with patch.dict("os.environ", {"OPENAI_API_KEY": "direct-openai-key"}):
            client = ExtractionClient()
            assert isinstance(client._openai, OpenAIExtractionClient)
            assert client._claude is None
            assert client._openai.models == ["gpt-6-luna"]
            assert client._openai.service_tier == "flex"
            assert client._openai.budget.limit == 100_000_000


def test_request_preserves_prompt_schema_and_billing(client, monkeypatch):
    calls = posted(monkeypatch, response())
    assert client.extract("Public report") == {"contracts": []}
    url, kwargs = calls[0]
    assert url == "https://api.openai.com/v1/chat/completions"
    body = kwargs["json"]
    assert body["model"] == "gpt-6-luna"
    assert body["max_completion_tokens"] == 32768
    assert body["service_tier"] == "flex"
    assert body["reasoning_effort"] == "high"
    assert "temperature" not in body
    assert body["response_format"] == {
        "type": "json_schema",
        "json_schema": {
            "name": "procurement_extraction",
            "strict": True,
            "schema": EXTRACTION_SCHEMA,
        },
    }
    assert body["messages"] == [{"role": "user", "content": build_prompt("Public report")}]
    assert EXTRACTOR_VERSION == "v1-b63aa8c835ae"
    assert kwargs["headers"]["Authorization"] == "Bearer test-openai-key"
    assert kwargs["timeout"] == 600.0
    # Flex rates: 1000 uncached * 0.05 + 1000 cached * 0.005 + 400 output * 0.25 = 50 + 5 + 100 = 155
    assert rows(client) == [(155, "reported")]


@pytest.mark.parametrize("finish,content,refusal", [
    ("length", '{"contracts": []}', None),
    ("content_filter", '{"contracts": []}', None),
    ("stop", None, "I cannot assist with that"),
    ("stop", "not JSON", None),
    ("stop", '{"contracts": [{"bids": null}]}', None),
])
def test_billed_bad_outputs_refused_and_accounted(client, monkeypatch, finish, content, refusal):
    posted(monkeypatch, response(finish=finish, content=content, refusal=refusal))
    with pytest.raises(ValueError):
        client.extract("report")
    assert rows(client) == [(155, "reported")]


def test_timeout_reservation_survives_process_restart(client, monkeypatch):
    def timeout(*args, **kwargs):
        raise httpx.ReadTimeout("response lost")

    monkeypatch.setattr(httpx, "post", timeout)
    with pytest.raises(httpx.ReadTimeout):
        client.extract("report")
    charge, state = rows(client)[0]
    assert state == "reserved" and charge > 8192
    budget = UsageBudget(client.budget.path, str(charge / 1_000_000))
    with pytest.raises(BudgetExceeded):
        budget.reserve("gpt-6-luna", 1)


@pytest.mark.parametrize("status", [400, 401, 402, 404])
def test_definite_rejection_releases_budget_without_retry(client, monkeypatch, status):
    calls = posted(monkeypatch, {"error": "rejected"}, status)
    client.retries = 3
    client.backoff = 0
    with pytest.raises(httpx.HTTPStatusError):
        client.extract("report")
    assert len(calls) == 1
    assert rows(client) == [(0, "rejected")]


@pytest.mark.parametrize("status, first_status", [(429, "rejected"), (500, "reserved")])
def test_retryable_http_errors_reconcile_reservation_and_retry(client, monkeypatch, status, first_status):
    calls = []

    def post(url, **kwargs):
        calls.append(url)
        if len(calls) == 1:
            return httpx.Response(status, json={"error": "transient"}, request=httpx.Request("POST", url))
        return httpx.Response(200, json=response(), request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    client.retries = 1
    client.backoff = 0
    assert client.extract("report") == {"contracts": []}
    assert len(calls) == 2
    ledger = rows(client)
    assert [state for _, state in ledger] == [first_status, "reported"]
    assert (ledger[0][0] == 0) is (first_status == "rejected")
    assert ledger[1][0] == 155


def test_budget_blocks_before_network_without_retry(client, monkeypatch):
    client.budget.limit = 0
    calls = posted(monkeypatch, response())
    client.retries = 3
    with pytest.raises(BudgetExceeded):
        client.extract("report")
    assert not calls
    assert rows(client) == []


def test_pricing_tiers_and_long_context():
    # Standard <=272k: 1000 uncached * 0.10 + 1000 cached * 0.01 + 400 * 0.50 = 100 + 10 + 200 = 310
    assert _charge(
        "gpt-6-luna",
        {"prompt_tokens": 2000, "completion_tokens": 400, "prompt_tokens_details": {"cached_tokens": 1000}},
        service_tier="default",
    ) == 310
    # Flex >272k: input 2x (0.10), cached 2x (0.01), output 1.5x (0.375)
    # 200_000 * 0.10 + 100_000 * 0.01 + 1_000 * 0.375 = 20_000 + 1_000 + 375 = 21_375
    assert _charge(
        "gpt-6-luna",
        {"prompt_tokens": 300_000, "completion_tokens": 1000, "prompt_tokens_details": {"cached_tokens": 100_000}},
        service_tier="flex",
    ) == 21375
    # Priority <=272k: 2x standard = 620
    assert _charge(
        "gpt-6-luna",
        {"prompt_tokens": 2000, "completion_tokens": 400, "prompt_tokens_details": {"cached_tokens": 1000}},
        service_tier="priority",
    ) == 620


@pytest.mark.parametrize(
    "usage",
    [
        None,
        [],
        {"completion_tokens": 10},
        {"prompt_tokens": 10},
        {"prompt_tokens": -1, "completion_tokens": 10},
        {"prompt_tokens": True, "completion_tokens": 10},
        {"prompt_tokens": 10, "completion_tokens": 10, "prompt_tokens_details": {"cached_tokens": 11}},
        {"prompt_tokens": 10, "completion_tokens": 10, "prompt_tokens_details": {"cached_tokens": -1}},
        {"prompt_tokens": 10, "completion_tokens": 10, "prompt_tokens_details": "bad"},
    ],
)
def test_charge_rejects_invalid_usage_counters(usage):
    with pytest.raises(ValueError):
        _charge("gpt-6-luna", usage)


def test_unpriced_model_refused_before_any_call(client):
    with pytest.raises(ValueError, match="reviewed price"):
        OpenAIExtractionClient(api_key="test", models=["gpt-6.1-luna"])


@pytest.mark.parametrize("effort", ["none", "low", "medium", "high", "xhigh", "max"])
def test_effort_override(client, monkeypatch, effort):
    monkeypatch.setenv("TB_OPENAI_EFFORT", effort)
    tuned = OpenAIExtractionClient(api_key="test", retries=0)
    assert tuned.request_body("report")["reasoning_effort"] == effort


def test_invalid_effort_and_tier_rejected(client, monkeypatch):
    monkeypatch.setenv("TB_OPENAI_EFFORT", "extreme")
    with pytest.raises(ValueError, match="TB_OPENAI_EFFORT"):
        OpenAIExtractionClient(api_key="test")
    monkeypatch.delenv("TB_OPENAI_EFFORT")
    monkeypatch.setenv("TB_OPENAI_SERVICE_TIER", "batch")
    with pytest.raises(ValueError, match="TB_OPENAI_SERVICE_TIER"):
        OpenAIExtractionClient(api_key="test")


def test_nightly_skips_claude_batch_queue_when_provider_is_openai(monkeypatch, tmp_path):
    from toronto_bids import cli, nightly as nightly_mod
    from toronto_bids.batch_extraction import BatchQueue

    monkeypatch.setenv("TB_LLM_PROVIDER", "openai")
    monkeypatch.setenv("TB_CLAUDE_MODE", "invalid-ignored-for-openai")

    called = []
    monkeypatch.setattr(BatchQueue, "has_work", lambda self: (called.append(True), True)[1])
    monkeypatch.setattr(nightly_mod, "run_nightly", lambda args=None: 0)
    assert cli._cmd_nightly(None) == 0
    assert not called


def test_unnamed_bidder_stored_in_bid_without_creating_supplier(conn):
    import json
    from toronto_bids.extract import EXTRACTOR_VERSION, UNNAMED_BIDDER, validate_extraction
    from toronto_bids.extraction import backfill_from_extraction
    from toronto_bids.linking.supplier import build_supplier_dimension
    from toronto_bids.store.db import mark_extracted

    conn.execute(
        "INSERT INTO background_pdf (url, document_number, kind, sha256, text) "
        "VALUES ('http://example.com/award.pdf', '5713434353', 'award_summary', 'sha-overlea', 'text')"
    )
    validated = validate_extraction({
        "contracts": [{
            "reference": "26ECS-BE-13SB",
            "declared_submissions": 2,
            "bids": [
                {"supplier_name": "Limen Const. Ltd.", "amount_raw": "$52,988,603.75", "amount_basis": "plus_HST", "status": "compliant", "rank": 1},
                {"supplier_name": "", "amount_raw": "$73,571,824.34", "amount_basis": "plus_HST", "status": "compliant", "rank": 6},
            ],
            "awards": [
                {"supplier_name": "Limen Const. Ltd.", "amount_raw": "$63,586,324.50", "amount_basis": "net_of_taxes"},
            ],
        }]
    })
    mark_extracted(conn, "sha-overlea", EXTRACTOR_VERSION, result_json=json.dumps(validated))
    backfill_from_extraction(conn, "award_summary")
    supplier_count = build_supplier_dimension(conn)
    assert supplier_count == 1
    bids = conn.execute(
        "SELECT bidder_name_raw, bid_price, supplier_id FROM bid WHERE document_number='5713434353' ORDER BY bid_price"
    ).fetchall()
    assert [(b["bidder_name_raw"], b["bid_price"], b["supplier_id"] is not None) for b in bids] == [
        ("Limen Const. Ltd.", "$52,988,603.75", True),
        (UNNAMED_BIDDER, "$73,571,824.34", False),
    ]
    suppliers = [r["display_name"] for r in conn.execute("SELECT display_name FROM supplier")]
    assert suppliers == ["Limen Const. Ltd."]

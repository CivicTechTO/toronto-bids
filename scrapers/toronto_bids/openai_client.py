"""Direct OpenAI Chat Completions API (GPT-6 Luna); shared prompt/cache contract lives in extract.py."""

import json
import os
from decimal import Decimal, ROUND_CEILING

from toronto_bids.extract import EXTRACTION_SCHEMA, build_prompt, parse_llm_response
from toronto_bids.llm_budget import BudgetExceeded, UsageBudget

DEFAULT_MODEL = "gpt-6-luna"
DEFAULT_SERVICE_TIER = "flex"
DEFAULT_EFFORT = "high"
MAX_TOKENS = 32768
_LONG_CONTEXT_THRESHOLD = 272_000

# USD per million tokens (standard tier, <= 272k input tokens), checked 2026-12-17.
# (uncached_input, cached_input, output)
_RATES = {
    "gpt-6-luna": ("0.10", "0.01", "0.50"),
}
# Prompts exceeding 272k input tokens scale input/cached by 2x and output by 1.5x.
_LONG_MULTIPLIERS = (Decimal("2"), Decimal("2"), Decimal("1.5"))
_TIER_MULTIPLIERS = {
    "flex": Decimal("0.5"),
    "default": Decimal("1"),
    "standard": Decimal("1"),
    "priority": Decimal("2"),
}
_CONFIGURABLE_TIERS = {"flex", "default", "priority"}
_VALID_EFFORTS = {"none", "low", "medium", "high", "xhigh", "max"}


def _effective_rates(model: str, input_tokens: int, service_tier: str):
    if service_tier not in _TIER_MULTIPLIERS:
        raise ValueError(f"Unknown OpenAI service tier: {service_tier}")
    base = tuple(Decimal(r) for r in _RATES[model])
    if input_tokens > _LONG_CONTEXT_THRESHOLD:
        base = tuple(r * m for r, m in zip(base, _LONG_MULTIPLIERS))
    mult = _TIER_MULTIPLIERS[service_tier]
    return tuple(r * mult for r in base)


def _charge(model: str, usage, *, service_tier: str = DEFAULT_SERVICE_TIER) -> int:
    if not isinstance(usage, dict):
        raise ValueError("OpenAI response missing usage counters")
    prompt_tokens = usage.get("prompt_tokens")
    completion_tokens = usage.get("completion_tokens")
    if type(prompt_tokens) is not int or prompt_tokens < 0:
        raise ValueError("Invalid OpenAI usage counter: prompt_tokens")
    if type(completion_tokens) is not int or completion_tokens < 0:
        raise ValueError("Invalid OpenAI usage counter: completion_tokens")
    details = usage.get("prompt_tokens_details")
    cached_tokens = 0
    if details is not None:
        if not isinstance(details, dict):
            raise ValueError("Invalid OpenAI usage counter: prompt_tokens_details")
        cached_tokens = details.get("cached_tokens", 0)
        if type(cached_tokens) is not int or cached_tokens < 0 or cached_tokens > prompt_tokens:
            raise ValueError("Invalid OpenAI usage counter: cached_tokens")
    uncached_input = prompt_tokens - cached_tokens
    rates = _effective_rates(model, prompt_tokens, service_tier)
    # Tokens * USD/MTok is already microdollars. Round upward, never undercount.
    cost = (
        rates[0] * uncached_input
        + rates[1] * cached_tokens
        + rates[2] * completion_tokens
    )
    return int(cost.to_integral_value(rounding=ROUND_CEILING))


def parse_response(response: dict) -> dict:
    choices = response.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ValueError("OpenAI returned malformed choices")
    choice = choices[0]
    if choice.get("finish_reason") != "stop":
        raise ValueError(f"OpenAI extraction incomplete: finish_reason={choice.get('finish_reason')}")
    message = choice.get("message")
    if not isinstance(message, dict):
        raise ValueError("OpenAI returned malformed message")
    refusal = message.get("refusal")
    if refusal:
        raise ValueError(f"OpenAI extraction refused: {refusal}")
    content = message.get("content")
    if not isinstance(content, str):
        raise ValueError("OpenAI returned malformed extraction content")
    return parse_llm_response({"choices": [{"message": {"content": content}}]})


def request_allowance(body: dict) -> int:
    model = body["model"]
    tier = body.get("service_tier", DEFAULT_SERVICE_TIER)
    input_bound = len(json.dumps(body, ensure_ascii=False).encode()) + 4096
    rates = _effective_rates(model, input_bound, tier)
    cost = rates[0] * input_bound + rates[2] * body["max_completion_tokens"]
    return int(cost.to_integral_value(rounding=ROUND_CEILING))


def api_headers(api_key: str | None = None) -> dict:
    key = api_key or os.environ.get("OPENAI_API_KEY", "")
    if not key.strip() or key.startswith("your-"):
        raise ValueError("OPENAI_API_KEY is not set or is a placeholder. Configure a direct OpenAI API key.")
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


class OpenAIExtractionClient:
    """Extract contracts directly via OpenAI Chat Completions API (GPT-6 Luna + Flex by default)."""

    def __init__(self, api_key=None, models=None, retries=3, backoff=1.0, timeout=None):
        from toronto_bids.config import DATA_DIR

        self.key = api_headers(api_key)["Authorization"].removeprefix("Bearer ")
        self.models = models or [os.environ.get("TB_OPENAI_MODEL", DEFAULT_MODEL)]
        for model in self.models:
            if model not in _RATES:
                raise ValueError(f"OpenAI model has no reviewed price schedule: {model}")
        self.effort = os.environ.get("TB_OPENAI_EFFORT") or DEFAULT_EFFORT
        if self.effort not in _VALID_EFFORTS:
            raise ValueError("TB_OPENAI_EFFORT must be none, low, medium, high, xhigh or max")
        self.service_tier = os.environ.get("TB_OPENAI_SERVICE_TIER") or DEFAULT_SERVICE_TIER
        if self.service_tier not in _CONFIGURABLE_TIERS:
            raise ValueError("TB_OPENAI_SERVICE_TIER must be flex, default or priority")
        self.budget = UsageBudget(
            DATA_DIR / "llm-usage.sqlite", os.environ.get("TB_LLM_MONTHLY_USD", "100")
        )
        self.retries = retries
        self.backoff = backoff
        self.timeout = timeout if timeout is not None else (600.0 if self.service_tier == "flex" else 120.0)

    def request_body(self, text: str, model: str | None = None) -> dict:
        return {
            "model": model or self.models[0],
            "max_completion_tokens": MAX_TOKENS,
            "reasoning_effort": self.effort,
            "service_tier": self.service_tier,
            "messages": [{"role": "user", "content": build_prompt(text)}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "procurement_extraction",
                    "strict": True,
                    "schema": EXTRACTION_SCHEMA,
                },
            },
        }

    def extract(self, text: str) -> dict:
        import time
        import httpx

        last = None
        for model in self.models:
            for attempt in range(self.retries + 1):
                try:
                    return self._call(httpx, model, text)
                except BudgetExceeded:
                    raise
                except (httpx.HTTPStatusError, httpx.TransportError, ValueError) as exc:
                    last = exc
                    if isinstance(exc, httpx.HTTPStatusError):
                        status = exc.response.status_code
                        if status in (401, 402, 403):
                            raise
                        if status < 500 and status != 429:
                            break
                    if attempt < self.retries:
                        time.sleep(self.backoff * 2**attempt)
        raise last

    def _call(self, httpx, model: str, text: str) -> dict:
        body = self.request_body(text, model=model)
        allowance = request_allowance(body)
        reservation = self.budget.reserve(model, allowance)
        try:
            resp = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                json=body,
                headers=api_headers(self.key),
                timeout=self.timeout,
            )
            resp.raise_for_status()
        except httpx.HTTPStatusError as exc:
            if 400 <= exc.response.status_code < 500:
                self.budget.settle(reservation, 0, "rejected")
            raise
        response = resp.json()
        if not isinstance(response, dict):
            raise ValueError("OpenAI returned a non-object response")
        usage = response.get("usage")
        billed_tier = response.get("service_tier") or self.service_tier
        self.budget.settle(reservation, _charge(model, usage, service_tier=billed_tier), "reported", usage)
        # Account even malformed, refused or truncated outputs: these are billed.
        return parse_response(response)

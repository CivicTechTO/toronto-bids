"""LLM bid extraction client (direct OpenAI GPT-6 Luna default; Claude and OpenRouter opt-in)."""

import hashlib
import json
import os
import re

MODELS = [
    "openai/gpt-5.6-luna",
]

_PLACEHOLDER_KEY = "your-openrouter-api-key"

UNNAMED_BIDDER = "[Unnamed bidder]"

def _schema_object(properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _schema_array(item):
    return {"type": "array", "items": item}


# Mirrors the shared prompt; transport constraint shared by Claude and OpenAI clients.
_SCHEMA_TEXT = {"type": ["string", "null"]}
_SCHEMA_COUNT = {"type": ["integer", "null"]}
_SCHEMA_BASIS = {
    "anyOf": [
        {"type": "string", "enum": ["plus_HST", "net_of_taxes", "including_HST", "unknown"]},
        {"type": "null"},
    ]
}
EXTRACTION_SCHEMA = _schema_object({
    "contracts": _schema_array(_schema_object({
        "reference": _SCHEMA_TEXT,
        "solicitation_type": {"type": "string", "enum": [
            "RFT", "RFP", "RFQ", "RFSQ", "VOR", "sole_source", "blanket", "unknown",
        ]},
        "title": {"type": "string"},
        "buyer": _SCHEMA_TEXT,
        "posted_date": _SCHEMA_TEXT,
        "closed_date": _SCHEMA_TEXT,
        "documents_taken": {"type": ["integer", "string", "null"]},
        "declared_submissions": _SCHEMA_COUNT,
        "declared_compliant": _SCHEMA_COUNT,
        "stage": {"type": "string", "enum": ["single_stage", "prequalification_then_tender"]},
        "prequalified": _schema_array({"type": "string"}),
        "invited_to_tender": _schema_array({"type": "string"}),
        "bids": _schema_array(_schema_object({
            "supplier_name": {"type": "string"},
            "amount_raw": _SCHEMA_TEXT,
            "amount_basis": _SCHEMA_BASIS,
            "status": {"type": "string", "enum": [
                "compliant", "non_compliant", "disqualified", "withdrawn", "no_bid", "not_stated",
            ]},
            "rank": _SCHEMA_COUNT,
        })),
        "awards": _schema_array(_schema_object({
            "supplier_name": {"type": "string"},
            "amount_raw": _SCHEMA_TEXT,
            "amount_basis": _SCHEMA_BASIS,
            "contingency_raw": _SCHEMA_TEXT,
            "value_confidential": {"type": "boolean"},
        })),
        "funding_source": _SCHEMA_TEXT,
        "decision_date": _SCHEMA_TEXT,
        "decision_body": _SCHEMA_TEXT,
    })),
})

_PROMPT_TEMPLATE = """\
You are a procurement-document data extractor for the City of Toronto archive.

Given the full text of a board report or award document, extract EVERY procurement
contract described in it. A single document may describe SEVERAL contracts.

Return a JSON object with this exact structure:

{{
  "contracts": [
    {{
      "reference": "RFT/RFP/RFQ/contract number as printed",
      "solicitation_type": "RFT | RFP | RFQ | RFSQ | VOR | sole_source | blanket | unknown",
      "title": "what is being bought",
      "buyer": "which body is procuring",
      "posted_date": "YYYY-MM-DD or null",
      "closed_date": "YYYY-MM-DD or null",
      "documents_taken": "stated count of firms that downloaded documents, or null",
      "declared_submissions": integer count of submissions stated by the document, or null,
      "declared_compliant": integer count of compliant submissions, or null,
      "stage": "single_stage | prequalification_then_tender",
      "prequalified": ["names of firms that made pre-qualification submissions only"],
      "invited_to_tender": ["names of firms invited to submit tenders"],
      "bids": [
        {{
          "supplier_name": "verbatim, exactly as printed (REQUIRED)",
          "amount_raw": "verbatim dollar amount or null if none shown",
          "amount_basis": "plus_HST | net_of_taxes | including_HST | unknown | null",
          "status": "compliant | non_compliant | disqualified | withdrawn | no_bid | not_stated",
          "rank": integer or null
        }}
      ],
      "awards": [
        {{
          "supplier_name": "verbatim (REQUIRED)",
          "amount_raw": "verbatim or null",
          "amount_basis": "plus_HST | net_of_taxes | including_HST | unknown | null",
          "contingency_raw": "stated contingency or null",
          "value_confidential": true or false
        }}
      ],
      "funding_source": "budget line or null",
      "decision_date": "YYYY-MM-DD or null",
      "decision_body": "Board of Directors | Bid Award Panel | CPO | committee name | null"
    }}
  ]
}}

CRITICAL RULES — each was learned from a real extraction error:

1. Pre-qualified != bid. A firm that made a pre-qualification submission and was never
   issued tender documents NEVER BID. Put them in "prequalified", NOT in "bids".
   A firm invited to tender but who did not submit goes in "invited_to_tender", not "bids".

2. A disqualified bidder IS a bid with status "disqualified" and amount_raw null.
   Withdrawn, non-compliant, and "no bid" are likewise bids with the appropriate status.

3. declared_submissions is the count the document states ("Eight (8) submissions were
   received"). Extract it even when it looks redundant — it is the runtime self-check.

4. Names and amounts VERBATIM, including typos, numeric-leading firm names
   ("2489960 Ontario Inc."), and legal suffixes. Normalisation belongs downstream.

5. Multiple awards on one contract is normal (Vendor of Record arrangements).

6. If the document describes NO procurement contracts, return {{"contracts": []}}.

7. amount_basis is load-bearing. "Plus HST" and "net of all applicable taxes" are different
   bases and must not be confused.

DOCUMENT TEXT:

{text}"""


def _prompt_hash():
    return hashlib.sha256(_PROMPT_TEMPLATE.encode()).hexdigest()[:12]


EXTRACTOR_VERSION = f"v1-{_prompt_hash()}"


def _real_openrouter_key() -> str | None:
    value = os.environ.get("OPENROUTER_API_KEY")
    if value is None or value == _PLACEHOLDER_KEY:
        return None
    return value


def build_prompt(text: str) -> str:
    return _PROMPT_TEMPLATE.format(text=text)


def _check_text(record, keys, index):
    for key in keys:
        value = record.get(key)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"'{key}' in contract {index} must be text or null")


def validate_extraction(data, *, from_cache=False) -> dict:
    """Validate extraction JSON shape, raising ValueError on any structural mismatch."""
    if not isinstance(data, dict):
        raise ValueError(
            f"Extraction result is not a JSON object: {type(data).__name__}"
        )
    if "contracts" not in data:
        raise ValueError("Extraction result missing 'contracts' key")
    if not isinstance(data["contracts"], list):
        raise ValueError("'contracts' must be a list")
    for i, contract in enumerate(data["contracts"]):
        if not isinstance(contract, dict):
            raise ValueError(f"Contract {i} is not a dict")
        _check_text(contract, ("reference", "title", "posted_date", "closed_date", "decision_date", "award_date"), i)
        for key in ("bids", "awards"):
            if not isinstance(contract.get(key, []), list):
                raise ValueError(f"'{key}' in contract {i} must be a list")
            # Skip legacy empty cells only alongside named parties. Keep even a
            # falsey amount or status for validation before replacing prior rows.
            entries = contract.get(key, [])
            if from_cache and any(isinstance(e, dict) and e.get("supplier_name") for e in entries):
                contract[key] = [
                    e for e in entries if not (
                        isinstance(e, dict) and "supplier_name" in e
                        and all(value in ("", None) for value in e.values())
                    )
                ]
        for bid in contract.get("bids", []):
            if not isinstance(bid, dict):
                raise ValueError(f"Bid in contract {i} is not a dict")
            _check_text(bid, ("amount_raw", "amount_basis", "status", "price_header"), i)
            name = bid.get("supplier_name")
            if not isinstance(name, str):
                raise ValueError(
                    f"Bid in contract {i} missing required 'supplier_name'"
                )
            if not name.strip():
                amount = bid.get("amount_raw")
                if isinstance(amount, str) and amount.strip():
                    bid["supplier_name"] = UNNAMED_BIDDER
                else:
                    raise ValueError(
                        f"Bid in contract {i} missing required 'supplier_name'"
                    )
        for award in contract.get("awards", []):
            if not isinstance(award, dict):
                raise ValueError(f"Award in contract {i} is not a dict")
            _check_text(award, ("amount_raw", "amount_basis"), i)
            if not isinstance(award.get("value_confidential", False), bool):
                raise ValueError(f"'value_confidential' in contract {i} must be a boolean")
            if "supplier_name" not in award or not isinstance(award["supplier_name"], str) or not award["supplier_name"].strip():
                raise ValueError(
                    f"Award in contract {i} missing required 'supplier_name'"
                )
    return data


def cached_contracts(row):
    """Identify the affected report even when a review reads a related document first."""
    try:
        result = json.loads(row["result_json"])
        return validate_extraction(result, from_cache=True)["contracts"]
    except (ValueError, TypeError) as exc:
        raise ValueError(f"Invalid cached extraction for {row['url']}: {exc}") from exc


def parse_llm_response(response: dict) -> dict:
    content = response["choices"][0]["message"]["content"]
    fence = re.match(r"```(?:json)?\s*\n?(.*?)\n?\s*```", content, re.DOTALL)
    if fence:
        content = fence.group(1)
    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValueError(f"LLM returned malformed JSON: {exc}") from exc
    return validate_extraction(data)


class ExtractionClient:
    """Extract contracts via OpenAI (default), Claude, or OpenRouter.

    Retries 429, 5xx, transport errors, and ValueError per model before falling through;
    skips to the next model on other 4xx; raises immediately on 401/403.
    """

    def __init__(
        self,
        api_key: str | None = None,
        models: list[str] | None = None,
        retries: int = 3,
        backoff: float = 1.0,
        timeout: float | None = None,
        provider: str | None = None,
    ):
        provider = provider or os.environ.get("TB_LLM_PROVIDER", "openai")
        from toronto_bids.batch_extraction import BatchExtractionClient, batching_enabled

        self._openai = None
        self._claude = None
        if batching_enabled():
            client = BatchExtractionClient(provider=provider, api_key=api_key, models=models, retries=retries,
                                           backoff=backoff, timeout=timeout or 120.0)
            if provider == "openai":
                self._openai = client
            else:
                self._claude = client
            return
        if provider == "openai":
            from toronto_bids.openai_client import OpenAIExtractionClient

            self._openai = OpenAIExtractionClient(
                api_key=api_key,
                models=models,
                retries=retries,
                backoff=backoff,
                timeout=timeout,
            )
            return
        if provider == "anthropic":
            from toronto_bids.claude import ClaudeExtractionClient

            self._claude = ClaudeExtractionClient(
                api_key=api_key,
                models=models,
                retries=retries,
                backoff=backoff,
                timeout=120.0 if timeout is None else timeout,
            )
            return
        if provider != "openrouter":
            raise ValueError(f"Unknown TB_LLM_PROVIDER: {provider}")
        self._api_key = api_key or _real_openrouter_key()
        if not self._api_key:
            raise ValueError(
                "OPENROUTER_API_KEY is not set or is a placeholder. "
                "Set it in scrapers/.env with a real key."
            )
        self._models = models or list(MODELS)
        self._retries = retries
        self._backoff = backoff
        self._timeout = 120.0 if timeout is None else timeout

    def extract_document(self, sha256, chunks, *, source='pdf'):
        delegate = self._openai or self._claude
        if delegate is not None and hasattr(delegate, "extract_document"):
            return delegate.extract_document(sha256, chunks, source=source)
        from toronto_bids.extraction import dedup_contracts

        results = [self.extract(text) for text in chunks]
        return results[0] if len(results) == 1 else {
            "contracts": dedup_contracts([c for result in results for c in result["contracts"]])}

    def extract(self, text: str) -> dict:
        import time

        import httpx

        if self._openai is not None:
            return self._openai.extract(text)
        if self._claude is not None:
            return self._claude.extract(text)

        prompt = build_prompt(text)
        last_exc = None
        for model in self._models:
            for attempt in range(self._retries + 1):
                try:
                    return self._call(httpx, model, prompt)
                except (httpx.HTTPStatusError, httpx.TransportError, ValueError) as exc:
                    last_exc = exc
                    if isinstance(exc, httpx.HTTPStatusError):
                        status = exc.response.status_code
                        if status in (401, 403):
                            # Auth failure applies to all models.
                            raise
                        if status < 500 and status != 429:
                            # Non-retryable client error for this model; try next model.
                            break
                    if attempt < self._retries:
                        time.sleep(self._backoff * (2**attempt))
        raise last_exc  # type: ignore[misc]

    def _call(self, httpx, model: str, prompt: str) -> dict:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        body = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        if model.startswith("openai/"):
            body["service_tier"] = "flex"
        resp = httpx.post(
            "https://openrouter.ai/api/v1/chat/completions",
            json=body,
            headers=headers,
            timeout=self._timeout,
        )
        resp.raise_for_status()
        return parse_llm_response(resp.json())

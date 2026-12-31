"""Direct, text-only OpenAI Responses requests. No SDK retries or provider fallback."""

import copy
from decimal import Decimal, ROUND_CEILING
import json
import os
import re

MODEL = "gpt-6-luna"
MAX_OUTPUT = 32_768
BASE = "https://api.openai.com/v1"
ENDPOINT = "/v1/responses"


def request_body(text, *, prefix, schema, model=MODEL, effort="high"):
    if model != MODEL or effort not in ("none", "low", "medium", "high", "xhigh", "max"):
        raise ValueError("Unreviewed OpenAI model or reasoning effort")
    return {
        "model": model, "reasoning": {"effort": effort},
        "service_tier": "default", "max_output_tokens": MAX_OUTPUT,
        "store": False, "truncation": "disabled",
        # No explicit breakpoints. Disable both cache reads and writes.
        "prompt_cache_options": {"mode": "explicit"},
        "input": prefix + text,
        "text": {"format": {"type": "json_schema", "name": "procurement_extraction",
                            "strict": True, "schema": copy.deepcopy(schema)}},
    }


def api_headers(api_key=None):
    key = (api_key or os.environ.get("OPENAI_API_KEY", "")).strip()
    if not key or key.startswith("your-"):
        raise ValueError("Set OPENAI_API_KEY for the direct OpenAI API")
    return {"Authorization": f"Bearer {key}"}


def allowance(*, batch):
    # Global rates, 2026-12-22. Bound the *whole* input by the published model
    # maximum, including schema, instructions and framing. No cache writes.
    # https://developers.openai.com/api/docs/models/gpt-6-luna.md
    return _cost(922_000, MAX_OUTPUT, batch=batch)


def _cost(inputs, outputs, *, batch):
    # USD per million tokens = microdollars per token. Round up once per row.
    # https://developers.openai.com/api/docs/pricing/
    rates = ("0.20", "0.75") if inputs > 272_000 else ("0.10", "0.50")
    amount = Decimal(rates[0]) * inputs + Decimal(rates[1]) * outputs
    if batch:
        amount /= 2
    return int(amount.to_integral_value(rounding=ROUND_CEILING))


def charge(response, *, batch):
    if not isinstance(response, dict) or response.get("status") not in ("completed", "failed", "incomplete", "cancelled"):
        raise ValueError("No terminal OpenAI usage")
    if response.get("model") != MODEL:
        raise ValueError("Unknown OpenAI model")
    tiers = ("default", "batch") if batch else ("default",)
    if response.get("service_tier") not in tiers:
        raise ValueError("Unverified OpenAI service tier")
    usage = response.get("usage")
    if not isinstance(usage, dict):
        raise ValueError("Missing OpenAI usage")
    inputs, outputs = usage.get("input_tokens"), usage.get("output_tokens")
    details = usage.get("input_tokens_details")
    output_details = usage.get("output_tokens_details", {})
    if not isinstance(output_details, dict):
        raise ValueError("Malformed OpenAI output token details")
    reasoning = output_details.get("reasoning_tokens", 0)
    if not isinstance(details, dict):
        raise ValueError("Missing OpenAI input token details")
    split = details.get("cache_write_tokens_details")
    if split is not None and (not isinstance(split, dict) or any(
            type(split.get(k)) is not int or split[k] != 0 for k in ("ttl_30m_tokens", "ttl_12h_tokens"))):
        raise ValueError("Unexpected OpenAI cache writes")
    if (type(inputs) is not int or not 0 < inputs <= 922_000
            or type(outputs) is not int or not 0 <= outputs <= MAX_OUTPUT
            or type(reasoning) is not int or not 0 <= reasoning <= outputs
            or type(usage.get("total_tokens")) is not int or usage["total_tokens"] != inputs + outputs
            or any(type(details.get(k)) is not int or details[k] != 0
                   for k in ("cached_tokens", "cache_write_tokens"))):
        raise ValueError("Inconsistent OpenAI usage or unexpected cache activity")
    return _cost(inputs, outputs, batch=batch)


def _matches(value, schema):
    """Only the strict extraction schema subset (closed objects with all fields required)."""
    if "anyOf" in schema:
        return any(_matches(value, variant) for variant in schema["anyOf"])
    types = schema["type"]
    if isinstance(types, str):
        types = [types]
    kind = {str: "string", int: "integer", bool: "boolean", type(None): "null",
            list: "array", dict: "object"}.get(type(value))
    if kind not in types or ("enum" in schema and value not in schema["enum"]):
        return False
    if kind == "object":
        fields = schema["properties"]
        return (value.keys() == fields.keys()
                and all(_matches(value[key], rule) for key, rule in fields.items()))
    if kind == "array":
        return all(_matches(item, schema["items"]) for item in value)
    return True


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Ambiguous OpenAI JSON object with duplicate fields")
    return obj


def decode_json(data):
    """Reject ambiguous field identities even inside nested envelopes."""
    return json.loads(data, object_pairs_hook=_unique_object)


def _verify_echo(response, schema):
    """A response may omit settings or add defaults, but cannot contradict the request."""
    if (response.get("store", False) is not False
            or type(response.get("max_output_tokens", MAX_OUTPUT)) is not int
            or response.get("max_output_tokens", MAX_OUTPUT) != MAX_OUTPUT
            or response.get("truncation", "disabled") != "disabled"):
        raise ValueError("OpenAI response settings differ from request")
    if "prompt_cache_options" in response:
        options = response["prompt_cache_options"]
        if not isinstance(options, dict) or options.get("mode") != "explicit":
            raise ValueError("OpenAI cache policy differs from request")
    if "text" in response:
        text = response["text"]
        fmt = text.get("format") if isinstance(text, dict) else None
        # The server can reorder keys. JSON encoding keeps false distinct from 0.
        if (not isinstance(fmt, dict) or fmt.get("type") != "json_schema"
                or fmt.get("name") != "procurement_extraction" or fmt.get("strict") is not True
                or json.dumps(fmt.get("schema"), sort_keys=True) != json.dumps(schema, sort_keys=True)):
            raise ValueError("OpenAI response format differs from request")


def parse_response(response, *, schema, effort):
    from toronto_bids.extract import validate_extraction

    reasoning = response.get("reasoning")
    if not isinstance(reasoning, dict) or reasoning.get("effort") != effort:
        raise ValueError("OpenAI response reasoning effort differs from request")

    if (response.get("status") != "completed" or response.get("error")
            or response.get("incomplete_details") or not isinstance(response.get("id"), str)
            or not response["id"].strip()):
        raise ValueError("Incomplete OpenAI response")
    _verify_echo(response, schema)
    # A failed generation can be billed without yielding any visible tokens.
    # A complete extraction must have produced text beyond its reasoning.
    usage = response.get("usage")
    details = usage.get("output_tokens_details", {}) if isinstance(usage, dict) else None
    if (not isinstance(details, dict) or type(usage.get("output_tokens")) is not int
            or type(details.get("reasoning_tokens", 0)) is not int
            or usage["output_tokens"] <= details.get("reasoning_tokens", 0)):
        raise ValueError("No visible OpenAI output tokens for extraction")
    output = response.get("output")
    if not isinstance(output, list) or any(not isinstance(o, dict) for o in output):
        raise ValueError("Malformed OpenAI output")
    messages = [o for o in output if o.get("type") != "reasoning"]
    if (len(messages) != 1 or messages[0].get("type") != "message"
            or messages[0].get("role") != "assistant" or messages[0].get("status") != "completed"):
        raise ValueError("Expected one completed OpenAI assistant message")
    blocks = messages[0].get("content")
    if (not isinstance(blocks, list) or len(blocks) != 1 or not isinstance(blocks[0], dict)
            or blocks[0].get("type") != "output_text" or not isinstance(blocks[0].get("text"), str)):
        raise ValueError("Refused or malformed OpenAI extraction")
    value = decode_json(blocks[0]["text"])
    if not _matches(value, schema):
        raise ValueError("OpenAI response does not satisfy the submitted extraction schema")
    return validate_extraction(value)


# Persist file and batch receipts separately. Only ever use generated URL paths.
def file_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"file-[A-Za-z0-9_-]+", value):
        raise ValueError("Invalid OpenAI file identifier")
    return value


def batch_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"batch_[A-Za-z0-9_-]+", value):
        raise ValueError("Invalid OpenAI batch identifier")
    return value


def upload(http, headers, requests):
    lines = ({"custom_id": item["custom_id"], "method": "POST", "url": ENDPOINT,
              "body": item["params"]} for item in requests)
    content = "".join(json.dumps(line, ensure_ascii=False, separators=(",", ":")) + "\n"
                      for line in lines).encode()
    if not 1 <= len(requests) <= 50_000 or len(content) > 200_000_000:
        raise ValueError("OpenAI batch exceeds file or request limits")
    response = http.post(BASE + "/files", headers=headers, timeout=120,
                         data={"purpose": "batch", "expires_after[anchor]": "created_at",
                               "expires_after[seconds]": "172800"},
                         files={"file": ("procurement.jsonl", content, "application/jsonl")})
    response.raise_for_status()
    data = decode_json(response.content)
    if data.get("purpose") != "batch" or data.get("bytes", len(content)) != len(content):
        raise ValueError("OpenAI upload receipt mismatch")
    file_id(data.get("id"))
    return data


def verify_batch_usage(batch, responses):
    """Reconcile optional Batch totals with the returned responses before settlement."""
    if batch.get("model") is not None and batch["model"] != MODEL:
        raise ValueError("Terminal OpenAI batch model differs from request")
    totals = batch.get("usage")
    if totals is None:
        return
    if not isinstance(totals, dict):
        raise ValueError("Invalid terminal OpenAI batch usage")
    measured = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    reasoning = 0
    for response in responses:
        charge(response, batch=True)  # validates usage and requires uncached input
        usage = response["usage"]
        for key in measured:
            measured[key] += usage[key]
        tokens = usage.get("output_tokens_details", {}).get("reasoning_tokens")
        if tokens is None:
            raise ValueError("Missing reasoning usage in OpenAI batch result")
        reasoning += tokens

    def matches(record, counts):
        return isinstance(record, dict) and all(
            type(record.get(k)) is int and record[k] == v for k, v in counts.items()
        )

    if (not matches(totals, measured)
            or not matches(totals.get("input_tokens_details"), {"cached_tokens": 0})
            or not matches(totals.get("output_tokens_details"), {"reasoning_tokens": reasoning})):
        raise ValueError("Terminal OpenAI batch usage differs from results")


def check_batch(data, input_file, remote_id=None):
    key = batch_id(data.get("id"))
    if (data.get("endpoint") != ENDPOINT or data.get("input_file_id") != file_id(input_file)
            or (remote_id is not None and remote_id != key)):
        raise ValueError("OpenAI batch receipt mismatch")
    return key


def create_batch(http, headers, input_file):
    body = {"input_file_id": file_id(input_file), "endpoint": ENDPOINT, "completion_window": "24h",
            "output_expires_after": {"anchor": "created_at", "seconds": 172800}}
    response = http.post(BASE + "/batches", headers=headers, json=body, timeout=120)
    response.raise_for_status()
    data = decode_json(response.content)
    check_batch(data, input_file)
    return data


def retrieve_batch(http, headers, remote_id, input_file):
    response = http.get(BASE + "/batches/" + batch_id(remote_id), headers=headers, timeout=120)
    response.raise_for_status()
    data = decode_json(response.content)
    check_batch(data, input_file, remote_id)
    return data


def input_rejected(data):
    """Only release reservations for explicit pre-execution validation failures."""
    if (data.get("status") != "failed" or "in_progress_at" not in data or data["in_progress_at"] is not None
            or data.get("output_file_id") or data.get("error_file_id")):
        return False
    counts, errors = data.get("request_counts"), data.get("errors")
    if not isinstance(counts, dict) or not isinstance(errors, dict):
        return False
    reasons = errors.get("data")
    return (all(type(counts.get(k)) is int and counts[k] == 0 for k in ("completed", "failed", "total"))
            and isinstance(reasons, list) and bool(reasons)
            and all(isinstance(e, dict) and e.get("code") in (
                "invalid_request", "invalid_request_error", "invalid_json_line", "duplicate_custom_id",
            ) for e in reasons))


def result_files(http, headers, data):
    files = [file_id(data[key]) for key in ("output_file_id", "error_file_id") if data.get(key)]
    if len(files) != len(set(files)) or data["input_file_id"] in files:
        raise ValueError("OpenAI batch returned conflicting file IDs")
    for key in files:
        response = http.get(BASE + "/files/" + key + "/content", headers=headers, timeout=120)
        response.raise_for_status()
        yield key, response.text


def results(files, expected):
    rows = {}
    for content in files.values():
        for line in content.split("\n"):
            if not line.strip():
                continue
            item = decode_json(line)
            key = item.get("custom_id") if isinstance(item, dict) else None
            if not isinstance(key, str) or key not in expected or key in rows:
                raise ValueError("Duplicate or foreign OpenAI batch result")
            rows[key] = item
    if rows.keys() != set(expected):
        raise ValueError("Missing OpenAI batch result")
    return rows

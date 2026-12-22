# Document extraction and batch processing

PDFs (Award Summary Forms, committee reports, agency board reports) and Waterfront monthly award HTML blocks are parsed into structured bids and awards using a single shared LLM prompt (`extract.py`).

## Pipeline (`extraction.py`)

1. **Classifier gate (`classify.py`)**: Agency board corpora contain many non-procurement PDFs (minutes, permits, governance). Before calling the LLM, an offline pure-Python TF-IDF + LinearSVC model (`data/document_classifier.json.gz`) skips confidently non-procurement documents. City `award_summary` and `committee` corpora are never skipped.
2. **Cache (`extraction_cache`)**: Keyed by `(sha256, extractor_version)` where `EXTRACTOR_VERSION` hashes the prompt template. Already-cached documents are skipped automatically; if credentials are unset and everything is cached, backfill runs offline.
3. **Chunking & dedup**: Documents over 400,000 characters are split on blank-line boundaries (`split_document`) and merged across chunks by contract reference (`dedup_contracts`).
4. **Backfill (`backfill_from_extraction`)**: Rebuilds derived rows (`bid`, `agency_bid`, `agency_award`) using mark-and-sweep (`db.rebuild_rows`) inside a single transaction, preserving `id` and `first_seen` for unchanged rows, and fills `agency_solicitation` with `overwrite=False`. Refuses a swap if fewer than 50% of previously extracted documents are cached at the current `EXTRACTOR_VERSION`.

### Active corpora

- City: `award_summary`, `committee`
- Agencies: `trca`, `zoo`, `ep`, `tpa`, `ttc_tmmis`, `tchc`, `tpl`, `tpsb`

## Direct OpenAI & Claude APIs and spend budget (`openai_client.py`, `claude.py`, `llm_budget.py`)

- Default provider is the direct OpenAI Chat Completions API (`TB_LLM_PROVIDER=openai`, `OPENAI_API_KEY`, model `gpt-6-luna`, `service_tier=flex` for 50% off, `reasoning_effort=high`, strict JSON schema output, and automatic prompt caching).
- Direct Anthropic Claude (`TB_LLM_PROVIDER=anthropic`, `ANTHROPIC_API_KEY`) and legacy OpenRouter (`TB_LLM_PROVIDER=openrouter`, `OPENROUTER_API_KEY`) remain opt-in with no automatic fallback between paid providers.
- `llm_budget.py` enforces an atomic monthly USD spend cap (`TB_LLM_MONTHLY_USD`, default `$100` for OpenAI and `$20` for Claude, stored in `<DATA_DIR>/llm-usage.sqlite`), reserving worst-case microdollars before each call and settling actual usage afterward.

## Batch extraction

Synchronous OpenAI Flex remains the default. To queue future nightly work with the [OpenAI Batch API](https://developers.openai.com/api/docs/guides/batch/), set `TB_LLM_PROVIDER=openai` and `TB_OPENAI_MODE=batch`. For a single corpus use `tb extract --batch --corpus award_summary --limit 1`. This queues uncached work and can submit previously queued requests for the selected provider. Exit code 2 means work is pending. Use `--limit 0` without `--batch` to replay the existing cache offline.

OpenAI sends one JSONL input file to `/v1/files` and submits a 24-hour job for `/v1/responses`. Each request uses the production prompt and ordered JSON schema. The qualification experiment on the separate branch does not change these. `TB_OPENAI_SERVICE_TIER` selects a tier for synchronous calls. Batch uses its own [half-price schedule](https://developers.openai.com/api/docs/pricing/). The Flex and Batch discounts do not combine. Explicit caching with no breakpoints disables reads and writes in the batch. The collector requests a two-day expiry for each uploaded and generated file. Preserve the local receipts and [review provider retention](https://developers.openai.com/api/docs/guides/your-data/) before submitting documents.

The OpenAI collector checks that the returned reasoning effort matches the saved request before caching an answer. Duplicate fields in a receipt, result row or extraction make the result ambiguous. A document needs all its chunks to pass. An unreadable result file leaves its reservations outstanding. If usage is known for a malformed answer, the collector records the charge and withholds the answer. Unicode separators inside JSON strings stay inside that record.

Anthropic Message Batches remain available with `TB_LLM_PROVIDER=anthropic` and `TB_CLAUDE_MODE=batch`. OpenRouter has no batch mode. Each direct provider has independent job, submission and document tables inside the existing private `llm-usage.sqlite`. Both charge the same spending ledger. A switch leaves older work in its own queue. Use the corresponding provider setting for every command, including recovery and publication acknowledgement.

### Operating the queue

- `tb extraction-batches status` lists local jobs and submissions without a provider request. `submit --limit N` explicitly submits up to N queued requests, from 1 to 100. Resubmitting does not repeat a pending job.
- `tb nightly` in batch mode collects completed jobs and submits queued work. The [optional collector](../deploy/README.md#hourly-batch-collector-optional) uses `refresh --manifest PATH` to collect, apply supported facts, rebuild suppliers and export a handoff. In sync mode refresh can still collect outstanding selected-provider jobs and leaves unsubmitted requests queued. Use `collect` for collection without submission or publication.
- `acknowledge --manifest PATH` marks exactly the handoff documents applied after successful publication. Missing chunks, invalid results and a cache entry that differs from a completed batch cannot enter that handoff. An independent cached result remains intact.
- If an OpenAI upload stopped before batch creation, `recover-upload LOCAL_ID` releases unsubmitted jobs. It checks the reservation list, rejects a recorded input file or Batch ID, and blocks an interrupted uploader from proceeding. Use this only after confirming the uploader has stopped. Explicitly retry any work still needed.
- If creation timed out, use `list-remote` and `attach LOCAL_ID REMOTE_ID` to recover an ended submission. OpenAI requires the recorded input file and endpoint. Each request must appear once across the output and error files. If validation rejected the entire file before execution, recovery checks the validation errors, zero request counts and absence of a start time or result files before releasing any reservation. Never resubmit an ambiguous attempt. `retry JOB_ID` explicitly requeues a known failed request and can incur another charge.

The [Luna input limit](https://developers.openai.com/api/docs/models/gpt-6-luna.md) and 32,768 maximum output tokens give a conservative reservation of US$0.104488 per OpenAI Batch request at global long-context rates. The ledger charges reported usage for each response, including incomplete output. A confirmed expiry or an upload failure before batch creation releases that reservation. Missing usage and uncertain billing retain it. Monitor costs and outstanding reservations in the [deployment guide](../deploy/README.md#usage-and-budget-accounting).

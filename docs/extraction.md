# Document Extraction & Claude Batching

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

## Asynchronous Claude Message Batches (`batch_extraction.py`, `batch_refresh.py`)

Only active when `TB_LLM_PROVIDER=anthropic` and `TB_CLAUDE_MODE=batch`: uncached extractions are queued into `<DATA_DIR>/llm-usage.sqlite` and submitted as Message Batches (50% cost reduction) rather than blocking the nightly run:

- `tb nightly` collects completed batches at the start and submits newly queued work at the end.
- `deploy/tb-batch-collect.sh` (hourly systemd timer) runs `tb extraction-batches refresh --manifest ...` to collect finished batches, backfill derived tables, rebuild suppliers, export, publish, and acknowledge completed IDs.
- Manual management: `tb extraction-batches {status,submit,collect,refresh,acknowledge,attach,retry,list-remote}`.

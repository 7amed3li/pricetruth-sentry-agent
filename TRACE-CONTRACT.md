# PriceTruth trace contract

Contract version: `evidence-tuple-v3-regional`
Checker version: `pricetruth-audit/3.0.0`
OpenTelemetry GenAI semantic conventions: pinned to the revision read in the
2026-12-19 research round (`open-telemetry/semantic-conventions-genai`, GenAI
evaluation, invoke-agent, and client-inference documents). Attribute names
below are the contract; a convention rename requires a contract version bump,
not a silent rename.

## Span tree and parentage

- `gen_ai.invoke_agent` is the root for one complete audit.
  - `gen_ai.execute_tool` is a child for each deterministic tool call.
  - `pricetruth.verify_price` is a child for each locale, item, and phase.
  - `gen_ai.chat` is a child, exactly once, after deterministic tools finish.
  - `pricetruth.validate_model_output` is a sibling of `gen_ai.chat`, never
    nested inside it, so a passed validation is not grouped as a model error.

## Required attributes

Root: `gen_ai.conversation.id`, `pricetruth.version`,
`pricetruth.verdict`, `pricetruth.checker_version`,
`pricetruth.contract_version`, `pricetruth.input_hash`,
`pricetruth.evidence_hash`, `pricetruth.separable_denominator`,
`pricetruth.conservative_denominator`, `pricetruth.finding_count`,
`pricetruth.unresolved_count`, and total token usage.

Tool spans: tool name, arguments, result summary, attempt, cache-bypass flag
where applicable, status, and `error.type` on failure.

Verify spans: `pricetruth.language`, `pricetruth.dish` or item id,
`pricetruth.surface`, `pricetruth.check_outcome`,
`pricetruth.source_tuple_id`, `pricetruth.source_id`,
`pricetruth.source_version`, `pricetruth.source_retrieved_at`, expected and
shown minor units, currency, tax basis, jurisdiction, price role, quantity
basis, availability, region, variant, selector, observed-at time, and
evaluation score. The deterministic audit core emits these as
`trace_attributes.verify_spans`; root attributes are emitted as
`trace_attributes.root` so a Sentry rerun can apply the same contract without
re-deriving denominators or hashes.

Model span: exact model identity, provider, input messages in parts format,
system instructions, output messages, finish reason, temperature, and
provider-reported input, output, and total tokens. Estimated tokens are
refused; missing provider usage fails the run instead of being invented.

Validation span: `gen_ai.evaluation.name=model_grounding`,
`gen_ai.evaluation.score.value`, status, and error type only on genuine
validation failure.

## Error categories

`error.type` is one of `ToolUnavailableError`, `ValueError` for model-output
grounding failure, `TimeoutError`, or the concrete exception class for an
unexpected tool failure. A recovered tool error keeps its error span beside
the successful retry. Verdicts `tool_error_recovered`, `unresolved`, and
`stale_detected_and_recovered` are never rewritten as silent `clean`.

## Content policy

Spans may carry the synthetic or client-approved price evidence needed to
replay the audit: raw price value, URL, surface, selector, position, expected
tuple, shown tuple, severity, and provenance hashes. Spans must not carry API
keys, authorization headers, DSNs, customer personal data, private prompts, or
health details. A hash proves bytes did not change after hashing; it does not
prove the required price reached comparison. Coverage denominators and
unresolved evidence carry that proof obligation.

## Token aggregation

Total tokens are provider input tokens plus provider output tokens for the
single grounded model call, exactly as reported by llama.cpp
`usage.prompt_tokens` and `usage.completion_tokens` in recorded runs. Tool
spans do not add model tokens. Warmup runs are excluded from ABBA metrics.
Token totals are not converted to dollars for the local model.

## Privacy, retention, evaluation separation

- Content capture is off by default: no prompt, response, tool arguments, or retrieval query on spans. Structured tuples, hashes, verdicts, timestamps, and provenance only. Content requires explicit per-customer opt-in.
- Scrub in the SDK before send (`beforeSendSpan` equivalent), not only server-side, so sensitive data does not travel.
- Sentry full-fidelity span retention is 30 days on documented plans, so Sentry is not the long-term evidence store. Export the evidence pack (JSON/Markdown, hashes, source register) to customer-controlled storage.
- OpenTelemetry GenAI conventions are Development status: pin the implemented version, keep an internal canonical schema, adapt per destination. Sentry complex attributes are JSON strings; OpenTelemetry structured values differ, so one payload does not fit both.
- Emit separate evaluations (tuple comparability, amount, currency, region, freshness, provenance) with low-cardinality reason labels. One blended truth score hides the failure reason and is not used.
- Deterministic code decides amount/currency/region/tax/freshness. A model may extract or explain; it never owns the verdict.

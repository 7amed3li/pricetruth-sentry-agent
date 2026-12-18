# PriceTruth Agent

PriceTruth audits whether every locale of a restaurant menu shows the same
database-bound prices. It was built for the DEV Sentry Agent Tracing Challenge.

Deterministic tools run first. One grounded model call then reports verified
diffs as structured JSON, and a field-by-field validator fails the run if the
model invents, drops, or changes a locale, dish, expected price, or shown
price. The model never decides prices.

## Links

- Code: https://github.com/7amed3li/pricetruth-sentry-agent
- Hosted demo (judge replay toggle): https://7amed3li.github.io/pricetruth-sentry-agent/
- Demo video: https://raw.githubusercontent.com/7amed3li/pricetruth-sentry-agent/main/demo/demo.mp4

## Trace shape

- `gen_ai.invoke_agent` wraps one audit and carries verdict plus total usage.
- `gen_ai.execute_tool` wraps `fetch_price_source`, `fetch_locale_page`, and
  `compare_prices` with arguments, result, locale, and version.
- `pricetruth.verify_price` grades every locale/dish/phase cell with
  `check_outcome`: `accepted_current`, `accepted_stale`, `rejected_stale`,
  `rejected_current`, or `version_drift_only`.
- `gen_ai.chat` wraps the single model call after tools, with system
  instructions, input/output messages, finish reason, and provider token usage.
- `pricetruth.validate_model_output` scores grounding. Success is ok with
  score 1.0 and creates no error; genuine hallucination errors and fails.
- A conversation id groups the run in Sentry Conversations.

## Versions

- `v1` refetches the price source for all 11 locales and accepts stale Arabic
  and Persian locale data, producing six final mismatches.
- `v2` fetches the versioned source once, rejects old locale source versions,
  refetches stale locales without cache, and reports
  `stale_detected_and_recovered`, never silent `clean`.
- `v3` ports the evaluated `full_v3` policy into the live agent: version drift
  separated from price mismatch (`version_drift_only`), extra dishes detected,
  formatting normalized, and broken-tool recovery reported as
  `tool_error_recovered` with the error span kept in the trace.

<!-- BEGIN BROKEN_TOOL -->
Broken-tool v3 run, sent live to Sentry and confirmed in the UI: verdict `tool_error_recovered`, 1 error span, 24 tool calls, 90 in + 20 out = 110 tokens, 0 final mismatches, validation passed, never silent clean.
<!-- END BROKEN_TOOL -->

<!-- BEGIN HELDOUT_V3 -->
Held-out v3 run, sent live to Sentry and confirmed in the UI: verdict `mismatch` with mismatches ru/serpme_kahvalti expected 1350 shown 1400, zh/phantom_soup expected None shown 77; ko old-but-correct graded `version_drift_only`, ur formatting normalized to `accepted_current`; 23 tool calls, 149 in + 98 out = 247 tokens, validation passed. Controlled faults only, not production accuracy.
<!-- END HELDOUT_V3 -->

## Recorded real-model ABBA

Order v1, v2, v2, v1, warmup excluded. Local
Qwen2.5-0.5B-Instruct Q4_K_M through llama.cpp.

<!-- BEGIN ABBA_TABLE -->
| Version | Model calls | Tool calls | Provider input | Provider output | Total tokens | Verdict |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| v1 | 1 | 33 | 285 | 266 | 551 | `mismatch`, 6 final mismatches |
| v2 | 1 | 27 | 92 | 22 | 114 | `stale_detected_and_recovered`, 6 recovered |
<!-- END ABBA_TABLE -->

## Fault-injection evaluation

Ground truth is the injected fault label per locale/dish cell. Model narration
is excluded. `full_v3` is now also ported into the live agent (`--version v3`)
and exercised on held-out controlled faults. This is not human validation and
not production accuracy.

<!-- BEGIN FAULT_TABLE -->
| Policy | Cells | TP | FP | FN | Precision | Recall | False-clean scenarios |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `naive_v1` | 331 | 14 | 2 | 8 | 0.875 | 0.636 | 2 |
| `full_v2` | 331 | 21 | 3 | 1 | 0.875 | 0.955 | 1 |
| `full_v3` | 331 | 22 | 0 | 0 | 1.000 | 1.000 | 0 |
<!-- END FAULT_TABLE -->

## Run

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python src/agent.py --version v1 --out /tmp/pricetruth-v1.json
.venv/bin/python src/agent.py --version v2 --out /tmp/pricetruth-v2.json
.venv/bin/python src/agent.py --version v3 --scenario broken_tool --out /tmp/broken-tool-v3-offline.json
.venv/bin/python src/agent.py --version v3 --scenario heldout_v3 --out /tmp/heldout-v3-offline.json
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python scripts/render_metrics.py
```

Without keys, tests use a deterministic planner and label token counts as
estimated. For a real model and real Sentry traces, one command downloads a
local Qwen2.5-0.5B-Instruct Q4_K_M GGUF model (free, no account) into
`~/.cache/pricetruth-models`, runs it through llama.cpp with measured token
usage, and refuses to fall back to the planner:

```bash
SENTRY_DSN='...' scripts/run_real.sh
```

Paired ABBA evidence (warmup excluded):

```bash
SENTRY_DSN='...' MODEL_PATH="$HOME/.cache/pricetruth-models/qwen2.5-0.5b-instruct-q4_k_m.gguf" \
  REQUIRE_REAL_MODEL=1 .venv/bin/python scripts/paired_abba.py
```

Secrets stay in environment variables. Manual spans carry the synthetic
prompt, tool arguments/results, and model output for the Conversations
transcript. No customer data, credentials, or private prompts are sent.

## Measurement definitions

- Exact local model identity on spans: `Qwen2.5-0.5B-Instruct Q4_K_M`;
  runtime/provider attribute: `llama.cpp`. Environment overrides cannot rename
  the known local GGUF.
- Input/output tokens are llama.cpp `usage.prompt_tokens` and
  `usage.completion_tokens`. `total_tokens` and
  `gen_ai.usage.total_tokens` are their explicit sum: v1 285 + 266 = 551;
  v2 92 + 22 = 114.
- Rendered-prompt tokenization explains the provider input split: v2 user
  message 69 + system prompt 10 + chat template 13 = 92. v1 user message 262
  + system prompt 10 + chat template 13 = 285.
- Sentry UI split confirmed equal to provider usage: v1 285 in + 266 out =
  551; v2 92 in + 22 out = 114. Exact model label, validation ok score 1,
  `accepted_stale` on ar/fa in v1, recovered `accepted_current` in v2, and
  Explore group-by `check_outcome` / version / language all verified in UI.
- `duration_ms` is local wall time for the audit root boundary (tools, model,
  validation), excluding Sentry initialization/flush and JSON serialization.
  CPU variance makes separate-run durations non-headline evidence.
- `metrics.json` is the single rendered-numbers source, generated by
  `scripts/render_metrics.py` from the recorded ABBA, fault-injection,
  broken-tool and held-out JSON.
  README, DEV draft, and demo page render from it.
- Tests passing: <!-- BEGIN TEST_COUNT -->41<!-- END TEST_COUNT -->.

## Product pilot

PriceTruth is being developed audit-first, not dashboard-first. `src/audit.py`
is the deterministic sellable core: canonical money in minor units, localized
parsing that refuses ambiguous separators, visible/schema/feed/source
comparison, explicit coverage denominator, multi-axis evidence state,
`unresolved` instead of false-clean, evidence hash, and JSON/Markdown reports
from CSV or JSON observations.

```bash
.venv/bin/python src/audit.py examples/pilot-audit.json \
  --json-out /tmp/pricetruth-audit.json --md-out /tmp/pricetruth-audit.md
```

<!-- BEGIN EVIDENCE_TUPLE_V2 -->
Evidence Tuple v3 regional (`evidence-tuple-v3-regional`, checker `pricetruth-audit/3.0.0`) refuses clean when tax basis, jurisdiction, price role, quantity basis, validity, availability, region, variant, selector, observed-at time, source version, or source provenance is missing, stale, future-dated, or ambiguous. Legitimate regional and variant prices are checked against their own source tuples. Known-answer controls: fault recall 20/20 (1.000), false alarms 0/6 (0.000), separable denominator 58, conservative denominator 62. Controls are not production accuracy and not human validation. Trace contract: `TRACE-CONTRACT.md`.
<!-- END EVIDENCE_TUPLE_V2 -->

Buyer, pricing anchors, pilot offer, and the 14-day validation test are in
`PRODUCT.md`. Demand is not yet proven; paid pilots are the gate before SaaS.

## 720-row paired control matrix

The integrated matrix has 80 bundles × 9 paired controls: healthy exact, healthy decoy, equivalent mutant, amount fault, claim-context fault, availability/validity fault, missing evidence, ambiguous parse, and stale/conflicting source. Results: 240 clean, 240 mismatch, 240 unresolved; fault recall 1.0 on 240 fault rows; false-clean 0; false-alarm rate 0; decided coverage 0.666667. Equivalent mutants are excluded from mutation denominators. This is a controlled fixture, not production accuracy or human validation. Data: `matrix/matrix-720.csv`, metrics: `matrix/metrics.json`.

# PriceTruth Agent

PriceTruth audits whether every locale of a restaurant menu shows the same
database-bound prices. It was built for the DEV Sentry Agent Tracing Challenge.

The interesting part is the trace shape:

- `gen_ai.invoke_agent` wraps one audit.
- `gen_ai.chat` wraps every model call and carries token usage.
- `gen_ai.execute_tool` wraps `fetch_price_source`, `fetch_locale_page`, and
  `compare_prices`.
- A conversation id groups the run in Sentry Conversations.

## Versions

- `v1` is the realistic first attempt: it refetches the price source for all
  11 locales, resends the menu on every model turn, and trusts a stale locale
  cache. The trace shows repeated tool work, wasted input tokens, and six
  stale-price mismatches in Arabic and Persian.
- `v2` fetches the versioned source once, sends compact diff-only prompts, and
  detects stale locale data by source version and refetches those two locales without cache. The same audit finishes clean.

## Run

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python src/agent.py --version v1 --out runs/v1.json
.venv/bin/python src/agent.py --version v2 --out runs/v2.json
.venv/bin/python -m unittest discover -s tests -v
```

Without keys, the demo uses a deterministic planner and labels token counts as
estimated in its JSON report. For a real model and real Sentry traces:

```bash
export SENTRY_DSN='...'
export MODEL_API_KEY='...'
export MODEL_NAME='openai/gpt-4o-mini'
export MODEL_BASE_URL='https://openrouter.ai/api/v1'
export MODEL_PROVIDER='openrouter'
.venv/bin/python src/agent.py --version v1 --out runs/v1-sentry.json
.venv/bin/python src/agent.py --version v2 --out runs/v2-sentry.json
```

Secrets stay in environment variables. Prompt and response bodies are not put
on manual spans; the spans carry operation, provider, model, agent, locale,
conversation, verdict, and token attributes.

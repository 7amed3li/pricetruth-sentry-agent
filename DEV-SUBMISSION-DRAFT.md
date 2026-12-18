---
title: Sentry traces caught my menu agent trusting stale prices in two languages
published: false
tags: devchallenge, sentrychallenge, ai, agents
---

*This is a submission for the [Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02)*

## What I Built

**PriceTruth** audits a multilingual restaurant menu. The rule behind it is simple: a price must come from one database source, so changing the database changes every locale. If one language quietly keeps an old cached price, customers see two truths for the same dish.

The agent checks 11 locales against one versioned price source. It is a framework-free Python tool loop, which keeps every boundary visible:

- model call: decide the next audit step and explain diffs
- `fetch_price_source`: read the database-bound source and its version
- `fetch_locale_page`: read what one locale displays
- `compare_prices`: deterministic comparison, no model judgment

I kept two versions. `v1` is the realistic first attempt. `v2` is the fix the traces pointed to.

## Demo

<!-- REQUIRED BEFORE PUBLISHING: add the hosted demo link or demo video produced from demo/index.html and the live runs. -->

## Code

https://github.com/7amed3li/pricetruth-sentry-agent

## How I Traced My Agent with Sentry

I used `sentry-sdk` 3.1.0 in Python with `traces_sample_rate=1.0` and manual GenAI spans:

- `gen_ai.invoke_agent` wraps one complete audit.
- `gen_ai.chat` wraps every model call and records provider, requested and response model, input tokens, and output tokens.
- `gen_ai.execute_tool` wraps every tool call and records the tool name and locale.
- `gen_ai.conversation.id` groups each audit in Conversations.

Prompt and response bodies are not placed on the manual spans. The useful debugging data here is structure, latency, token use, locale, source version, and verdict, not customer content.

In Sentry, I checked **Explore → Agents** for the aggregate model and tool picture, then opened individual traces to see the exact sequence that produced a wrong verdict.

## What the Traces Showed

### 1. How the agent performs

The offline mirror run, used for reproducible tests before live keys are attached, produced this shape:

| Version | Model calls | Tool calls | Input tokens | Output tokens | Result |
| --- | ---: | ---: | ---: | ---: | --- |
| v1 | 11 | 33 | 363 estimated | 297 estimated | 6 mismatches |
| v2 | 11 | 25 | 209 estimated | 297 estimated | clean |

<!-- REQUIRED BEFORE PUBLISHING: replace or supplement this table with live Sentry latency, token, and cost numbers from the real model runs. Do not publish estimated tokens as live cost. -->

### 2. What went wrong

The v1 trace made three problems obvious:

1. `fetch_price_source` ran 11 times, once per locale, even though the source version never changed during the audit.
2. Every model turn resent the menu context, so input tokens paid repeatedly for data the tools already owned.
3. Arabic and Persian locale pages came from a stale cache. The agent compared them faithfully, but the displayed prices were old: Adana/Urfa, Vali Kebabı, and serpme kahvaltı differed in both locales, for six mismatches total.

The important detail was not just that prices differed. The trace showed where the wrong truth entered: locale fetch, not comparison and not the model explanation.

### 3. How I fixed it

In v2 I changed the audit contract:

- fetch the versioned price source once and reuse it
- send compact diff-only model prompts instead of the whole menu
- treat locale data with an old source version as stale, not as a valid display
- keep comparison deterministic so the model cannot talk its way around a numeric mismatch

The v2 trace drops from 33 to 25 tool calls, removes ten repeated source fetches, lowers estimated input tokens from 363 to 209 in the offline mirror, and finishes clean across all 11 locales.

## Traces and Screenshots

<!-- REQUIRED BEFORE PUBLISHING: insert real Sentry screenshots showing the Agents overview, one v1 trace waterfall with repeated fetch_price_source spans, token usage, and one v2 trace. Do not substitute local mockups. -->

## Bonus

The clearest bonus finding was wasted work, not just wasted tokens. Ten of the eleven source fetches bought no new information because the source version was unchanged. Conversations also made the two audit versions easy to compare as complete runs instead of isolated model calls.

## Additional Details

AI tools helped build and review this entry. The price fixtures are synthetic and public-safe. No customer data, credentials, or private prompts are sent to Sentry.

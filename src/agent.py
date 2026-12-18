"""PriceTruth: a small multilingual menu-price audit agent.

The agent is deliberately framework-free so every model and tool boundary is
visible in Sentry Agent Tracing. A real OpenAI-compatible model is used when
MODEL_API_KEY is set. Without a key, a deterministic planner keeps tests and
the demo reproducible; local reports label that mode honestly.
"""
from __future__ import annotations

import argparse
import json
import os
import time
import urllib.request
from dataclasses import asdict, dataclass, field
from typing import Any

try:
    import sentry_sdk
except ImportError:  # pragma: no cover - exercised only before install
    sentry_sdk = None  # type: ignore[assignment]

AGENT_NAME = "PriceTruth"
LOCALES = ["tr", "en", "ar", "de", "fr", "es", "ru", "fa", "ur", "ko", "zh"]
SOURCE_VERSION = "2026-12-13T00:00:00+03:00"
SOURCE_PRICES = {"adana_urfa": 725, "vali_kebabi": 970, "serpme_kahvalti": 1350}
# Synthetic stale values reproduce the class of bug this challenge entry audits.
STALE_PRICES = {"adana_urfa": 690, "vali_kebabi": 940, "serpme_kahvalti": 1300}


@dataclass
class ModelResult:
    text: str
    input_tokens: int
    output_tokens: int
    model: str
    provider: str
    estimated_tokens: bool = False


@dataclass
class RunReport:
    version: str
    mode: str
    verdict: str
    mismatches: list[dict[str, Any]]
    model_calls: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_tokens: bool = False
    duration_ms: float = 0.0
    trace_events: list[dict[str, Any]] = field(default_factory=list)


class Tracer:
    """Sentry spans plus a local mirror used for tests and the demo."""

    def __init__(self, report: RunReport) -> None:
        self.report = report

    def span(self, op: str, name: str, attributes: dict[str, Any]):
        self.report.trace_events.append({"op": op, "name": name, "attributes": attributes})
        if sentry_sdk is None or not os.getenv("SENTRY_DSN"):
            return _NullSpan()
        return sentry_sdk.start_span(name=name, attributes={"sentry.op": op, **attributes})


class _NullSpan:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def set_attribute(self, key: str, value: Any) -> None:
        pass


def init_sentry(transport=None) -> bool:
    dsn = os.getenv("SENTRY_DSN")
    if not dsn or sentry_sdk is None:
        return False
    sentry_sdk.init(
        dsn=dsn,
        transport=transport,
        traces_sample_rate=1.0,
        environment=os.getenv("SENTRY_ENVIRONMENT", "sentry-challenge"),
        data_collection={
            "user_info": False,
            "http_bodies": [],
            "gen_ai": {"inputs": False, "outputs": False},
            "database_query_data": False,
            "stack_frame_variables": False,
            "frame_context_lines": 0,
        },
    )
    return True


def estimate_tokens(text: str) -> int:
    return max(1, round(len(text.split()) * 1.33))


def call_model(prompt: str) -> ModelResult:
    """Call an OpenAI-compatible endpoint, or the labelled offline planner."""
    api_key = os.getenv("MODEL_API_KEY")
    model = os.getenv("MODEL_NAME", "openai/gpt-4o-mini")
    if not api_key:
        text = (
            "Compare the database price source with every locale. "
            "Report only dishes whose displayed price differs, with locale and both values."
        )
        return ModelResult(
            text=text,
            input_tokens=estimate_tokens(prompt),
            output_tokens=estimate_tokens(text),
            model="scripted-planner",
            provider="offline",
            estimated_tokens=True,
        )

    base_url = os.getenv("MODEL_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
    body = json.dumps(
        {
            "model": model,
            "messages": [
                {"role": "system", "content": "You audit menu prices. Be exact and concise."},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0,
        }
    ).encode()
    request = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=body,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        payload = json.load(response)
    usage = payload.get("usage") or {}
    return ModelResult(
        text=payload["choices"][0]["message"]["content"],
        input_tokens=int(usage.get("prompt_tokens") or estimate_tokens(prompt)),
        output_tokens=int(usage.get("completion_tokens") or 0),
        model=str(payload.get("model") or model),
        provider=os.getenv("MODEL_PROVIDER", "openrouter"),
        estimated_tokens=not bool(usage),
    )


def fetch_price_source() -> dict[str, Any]:
    time.sleep(0.01)
    return {"version": SOURCE_VERSION, "prices": dict(SOURCE_PRICES)}


def fetch_locale_page(locale: str, *, stale_cache: bool) -> dict[str, Any]:
    time.sleep(0.004)
    prices = dict(STALE_PRICES if stale_cache and locale in {"ar", "fa"} else SOURCE_PRICES)
    return {"locale": locale, "prices": prices, "source_version": "old" if stale_cache and locale in {"ar", "fa"} else SOURCE_VERSION}


def compare_prices(source: dict[str, Any], page: dict[str, Any]) -> list[dict[str, Any]]:
    mismatches = []
    for dish, expected in source["prices"].items():
        shown = page["prices"].get(dish)
        if shown != expected:
            mismatches.append(
                {"locale": page["locale"], "dish": dish, "expected": expected, "shown": shown}
            )
    return mismatches


def run_agent(version: str = "v2", *, sentry_transport=None) -> RunReport:
    if version not in {"v1", "v2"}:
        raise ValueError("version must be v1 or v2")
    sentry_enabled = init_sentry(transport=sentry_transport)
    report = RunReport(
        version=version,
        mode="sentry" if sentry_enabled else "offline-mirror",
        verdict="pending",
        mismatches=[],
    )
    tracer = Tracer(report)
    started = time.perf_counter()
    conversation_id = f"pricetruth-{version}-{int(time.time())}"

    root_attrs = {
        "gen_ai.operation.name": "invoke_agent",
        "gen_ai.agent.name": AGENT_NAME,
        "gen_ai.conversation.id": conversation_id,
        "pricetruth.version": version,
    }
    with tracer.span("gen_ai.invoke_agent", f"invoke_agent {AGENT_NAME}", root_attrs) as root:
        # v1 sends the whole synthetic menu on every locale turn. v2 sends one
        # compact instruction and reuses one versioned source fetch.
        locales = LOCALES if version == "v1" else LOCALES
        source: dict[str, Any] | None = None
        for locale in locales:
            prompt = (
                f"Audit locale {locale}. Source version {SOURCE_VERSION}. "
                + (json.dumps({"menu": SOURCE_PRICES, "locales": LOCALES}) if version == "v1" else "Use the cached source and return diffs only.")
            )
            model_attrs = {
                "gen_ai.operation.name": "chat",
                "gen_ai.provider.name": os.getenv("MODEL_PROVIDER", "openrouter" if os.getenv("MODEL_API_KEY") else "offline"),
                "gen_ai.request.model": os.getenv("MODEL_NAME", "openai/gpt-4o-mini" if os.getenv("MODEL_API_KEY") else "scripted-planner"),
                "gen_ai.agent.name": AGENT_NAME,
                "gen_ai.conversation.id": conversation_id,
            }
            with tracer.span("gen_ai.chat", f"chat {model_attrs['gen_ai.request.model']}", model_attrs) as span:
                result = call_model(prompt)
                span.set_attribute("gen_ai.response.model", result.model)
                span.set_attribute("gen_ai.usage.input_tokens", result.input_tokens)
                span.set_attribute("gen_ai.usage.output_tokens", result.output_tokens)
            report.model_calls += 1
            report.input_tokens += result.input_tokens
            report.output_tokens += result.output_tokens
            report.estimated_tokens = report.estimated_tokens or result.estimated_tokens

            if version == "v1" or source is None:
                with tracer.span(
                    "gen_ai.execute_tool",
                    "execute_tool fetch_price_source",
                    {
                        "gen_ai.operation.name": "execute_tool",
                        "gen_ai.tool.name": "fetch_price_source",
                        "gen_ai.agent.name": AGENT_NAME,
                        "gen_ai.conversation.id": conversation_id,
                    },
                ):
                    source = fetch_price_source()
                report.tool_calls += 1

            with tracer.span(
                "gen_ai.execute_tool",
                "execute_tool fetch_locale_page",
                {
                    "gen_ai.operation.name": "execute_tool",
                    "gen_ai.tool.name": "fetch_locale_page",
                    "gen_ai.agent.name": AGENT_NAME,
                    "gen_ai.conversation.id": conversation_id,
                    "pricetruth.locale": locale,
                },
            ) as span:
                page = fetch_locale_page(locale, stale_cache=True)
                span.set_attribute("pricetruth.source_version", page["source_version"])
                span.set_attribute("pricetruth.stale", page["source_version"] != SOURCE_VERSION)
            report.tool_calls += 1

            if version == "v2" and page["source_version"] != SOURCE_VERSION:
                with tracer.span(
                    "gen_ai.execute_tool",
                    "execute_tool fetch_locale_page",
                    {
                        "gen_ai.operation.name": "execute_tool",
                        "gen_ai.tool.name": "fetch_locale_page",
                        "gen_ai.agent.name": AGENT_NAME,
                        "gen_ai.conversation.id": conversation_id,
                        "pricetruth.locale": locale,
                        "pricetruth.cache_bypass": True,
                    },
                ) as span:
                    page = fetch_locale_page(locale, stale_cache=False)
                    span.set_attribute("pricetruth.source_version", page["source_version"])
                    span.set_attribute("pricetruth.stale", False)
                report.tool_calls += 1

            with tracer.span(
                "gen_ai.execute_tool",
                "execute_tool compare_prices",
                {
                    "gen_ai.operation.name": "execute_tool",
                    "gen_ai.tool.name": "compare_prices",
                    "gen_ai.agent.name": AGENT_NAME,
                    "gen_ai.conversation.id": conversation_id,
                    "pricetruth.locale": locale,
                },
            ):
                report.mismatches.extend(compare_prices(source, page))
            report.tool_calls += 1

        report.verdict = "mismatch" if report.mismatches else "clean"
        root.set_attribute("pricetruth.verdict", report.verdict)
        root.set_attribute("pricetruth.mismatch_count", len(report.mismatches))

    report.duration_ms = round((time.perf_counter() - started) * 1000, 2)
    if sentry_enabled and sentry_sdk is not None:
        sentry_sdk.flush(timeout=5)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the PriceTruth agent")
    parser.add_argument("--version", choices=["v1", "v2"], default="v2")
    parser.add_argument("--out", help="Optional JSON report path")
    args = parser.parse_args()
    report = run_agent(args.version)
    payload = json.dumps(asdict(report), ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(payload + "\n")
    print(payload)


if __name__ == "__main__":
    main()

"""PriceTruth: a small multilingual menu-price audit agent.

The agent is deliberately framework-free so every model and tool boundary is
visible in Sentry Agent Tracing. A real OpenAI-compatible model is used when
MODEL_API_KEY is set. Without a key, a deterministic planner keeps tests and
the demo reproducible; local reports label that mode honestly.
"""
from __future__ import annotations

import argparse
import json
import re
import os
import time
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

try:
    import sentry_sdk
except ImportError:  # pragma: no cover - exercised only before install
    sentry_sdk = None  # type: ignore[assignment]

AGENT_NAME = "PriceTruth"
LOCAL_MODEL_NAME = "Qwen2.5-0.5B-Instruct Q4_K_M"
LOCAL_MODEL_FILE = "qwen2.5-0.5b-instruct-q4_k_m.gguf"
LOCAL_PROVIDER_NAME = "llama.cpp"
SYSTEM_PROMPT = "You audit menu prices. Be exact and concise."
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
    finish_reason: str = "stop"


VERDICTS = {
    "clean", "clean_with_version_drift", "mismatch",
    "stale_detected_and_recovered", "still_stale",
    "tool_error_recovered", "unverified",
}
SCENARIOS = {"stale_cache", "broken_tool", "heldout_v3"}


class ToolUnavailableError(RuntimeError):
    """Controlled broken-tool fault: first locale fetch fails, retry recovers."""


@dataclass
class RunReport:
    version: str
    mode: str
    verdict: str
    mismatches: list[dict[str, Any]]
    initial_mismatches: list[dict[str, Any]] = field(default_factory=list)
    recovered_mismatches: list[dict[str, Any]] = field(default_factory=list)
    model_calls: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_tokens: bool = False
    duration_ms: float = 0.0
    conversation_id: str = ""
    trace_id: str = ""
    scenario: str = "stale_cache"
    tool_errors: list[dict[str, Any]] = field(default_factory=list)
    version_drifts: list[dict[str, Any]] = field(default_factory=list)
    model_validation: str = "pending"
    model_output: dict[str, Any] | None = None
    trace_events: list[dict[str, Any]] = field(default_factory=list)


class _Span:
    def __init__(self, event, sentry_span=None):
        self.event=event; self.sentry_span=sentry_span; self._ctx=None
    def __enter__(self):
        if self.sentry_span is not None:
            self._ctx=self.sentry_span.__enter__()
        return self
    def __exit__(self, exc_type, exc, tb):
        if exc_type is not None:
            self.event["status"]="error"
            self.event["attributes"]["error.type"]=exc_type.__name__
            self.set_attribute("error.type", exc_type.__name__)
        if self.sentry_span is not None:
            return self.sentry_span.__exit__(exc_type, exc, tb)
        return False
    def set_attribute(self, key, value):
        self.event["attributes"][key]=value
        if self._ctx is not None and hasattr(self._ctx,"set_attribute"):
            self._ctx.set_attribute(key,value)
        elif self.sentry_span is not None and hasattr(self.sentry_span,"set_attribute"):
            self.sentry_span.set_attribute(key,value)
    def set_status(self,status):
        self.event["status"]=status
        self.set_attribute("pricetruth.span_status",status)


class Tracer:
    """Sentry spans plus a complete local mirror for contract tests."""
    def __init__(self, report):
        self.report=report; self.stack=[]
    def span(self, op, name, attributes):
        event={"span_id":uuid.uuid4().hex[:16],
               "parent_span_id":self.stack[-1]["span_id"] if self.stack else None,
               "op":op,"name":name,"status":"ok","attributes":dict(attributes)}
        self.report.trace_events.append(event)
        sentry_span=None
        if sentry_sdk is not None and os.getenv("SENTRY_DSN"):
            sentry_span=sentry_sdk.start_span(name=name, attributes={"sentry.op":op, **attributes})
        outer=self
        class Ctx(_Span):
            def __enter__(self):
                outer.stack.append(event); return super().__enter__()
            def __exit__(self,*args):
                try: return super().__exit__(*args)
                finally: outer.stack.pop()
        return Ctx(event,sentry_span)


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


_LOCAL_LLM = None


def call_local_model(prompt: str) -> ModelResult:
    """Run a real local GGUF model through llama.cpp.

    Token counts come from llama.cpp's own tokenizer usage in the chat
    completion response, so they are measured, not estimated.
    """
    global _LOCAL_LLM
    model_path = os.environ["MODEL_PATH"]
    if _LOCAL_LLM is None:
        from llama_cpp import Llama

        _LOCAL_LLM = Llama(
            model_path=model_path,
            n_ctx=int(os.getenv("MODEL_N_CTX", "2048")),
            n_threads=int(os.getenv("MODEL_THREADS", "4")),
            verbose=False,
        )
    response = _LOCAL_LLM.create_chat_completion(
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        temperature=0,
        max_tokens=int(os.getenv("MODEL_MAX_TOKENS", "512")),
        response_format={"type": "json_object"},
    )
    usage = response.get("usage") or {}
    if not usage:
        raise RuntimeError("llama.cpp returned no token usage; refusing to estimate")
    return ModelResult(
        text=response["choices"][0]["message"]["content"],
        input_tokens=int(usage["prompt_tokens"]),
        output_tokens=int(usage["completion_tokens"]),
        model=LOCAL_MODEL_NAME if os.path.basename(model_path) == LOCAL_MODEL_FILE else os.path.basename(model_path),
        provider=LOCAL_PROVIDER_NAME,
        estimated_tokens=False,
        finish_reason=str(response["choices"][0].get("finish_reason") or "stop"),
    )


def call_model(prompt: str) -> ModelResult:
    """Call a real model (local GGUF or OpenAI-compatible), or the labelled offline planner."""
    if os.getenv("MODEL_PATH"):
        return call_local_model(prompt)
    if os.getenv("REQUIRE_REAL_MODEL") == "1":
        raise RuntimeError(
            "REQUIRE_REAL_MODEL=1 but neither MODEL_PATH (local GGUF) nor MODEL_API_KEY is set"
        )
    api_key = os.getenv("MODEL_API_KEY")
    model = os.getenv("MODEL_NAME", "openai/gpt-4o-mini")
    if not api_key:
        marker="GROUND_TRUTH_JSON="
        payload=json.loads(prompt.split(marker,1)[1]) if marker in prompt else {"verdict":"unverified","mismatches":[]}
        text=json.dumps(payload, ensure_ascii=False, sort_keys=True)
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
                {"role": "system", "content": SYSTEM_PROMPT},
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
        finish_reason=str(payload["choices"][0].get("finish_reason") or "stop"),
    )


def fetch_price_source() -> dict[str, Any]:
    time.sleep(0.01)
    return {"version": SOURCE_VERSION, "prices": dict(SOURCE_PRICES)}


def fetch_locale_page(locale: str, *, stale_cache: bool, scenario: str = "stale_cache",
                      attempt: int = 1) -> dict[str, Any]:
    time.sleep(0.004)
    if scenario == "broken_tool" and locale == "ur" and attempt == 1:
        raise ToolUnavailableError("locale page tool unavailable for ur (controlled fault)")
    prices: dict[str, Any] = dict(SOURCE_PRICES)
    version = SOURCE_VERSION
    if scenario == "stale_cache" and stale_cache and locale in {"ar", "fa"}:
        prices, version = dict(STALE_PRICES), "old"
    elif scenario == "heldout_v3":
        # Held-out faults: locale/dish/value combinations absent from tuning matrix.
        if locale == "ko":
            version = "old"  # version drift only; prices are correct
        elif locale == "ru":
            prices["serpme_kahvalti"] = 1400  # fresh version, wrong price
        elif locale == "zh":
            prices["phantom_soup"] = 77  # extra dish not in source
        elif locale == "ur":
            prices["adana_urfa"] = f"{SOURCE_PRICES['adana_urfa']} TL"  # formatting only
    return {"locale": locale, "prices": prices, "source_version": version}


def _normalize_price(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    match = re.fullmatch(r"\s*([0-9][0-9.,]*)\s*(?:TL|₺)?\s*", value)
    if not match:
        return value
    parsed = float(match.group(1).replace(".", "").replace(",", "."))
    return int(parsed) if parsed.is_integer() else parsed


def compare_prices(source: dict[str, Any], page: dict[str, Any], *,
                   normalize_prices: bool = False,
                   detect_extra_dishes: bool = False) -> list[dict[str, Any]]:
    """full_v3 comparison: normalize formatting, optionally flag extra dishes.

    Version drift is graded separately in verify_price; an old version with
    correct prices is not a price mismatch.
    """
    mismatches = []
    dishes = set(source["prices"]) | (set(page["prices"]) if detect_extra_dishes else set())
    for dish in sorted(dishes):
        expected = source["prices"].get(dish)
        shown = page["prices"].get(dish)
        comparable = _normalize_price(shown) if normalize_prices else shown
        if comparable != expected:
            mismatches.append(
                {"locale": page["locale"], "dish": dish, "expected": expected, "shown": shown}
            )
    return mismatches


def _messages(role: str, text: str) -> str:
    return json.dumps([{"role": role, "parts": [{"type": "text", "content": text}]}],
                      ensure_ascii=False, sort_keys=True)


def validate_model_output(text: str, verdict: str, mismatches: list[dict[str, Any]]) -> dict[str, Any]:
    """Field-by-field gate: invented locale/dish/value or verdict fails the run."""
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("model output is not structured JSON") from exc
    if not isinstance(parsed, dict) or set(parsed) != {"verdict", "mismatches"}:
        raise ValueError("model output must contain exactly verdict and mismatches")
    if parsed["verdict"] not in VERDICTS or parsed["verdict"] != verdict:
        raise ValueError("model verdict does not match deterministic verdict")
    if not isinstance(parsed["mismatches"], list):
        raise ValueError("model mismatches must be a list")
    def key(item):
        if not isinstance(item, dict) or set(item) != {"locale", "dish", "expected", "shown"}:
            raise ValueError("each mismatch must contain exactly locale, dish, expected, shown")
        allowed_dishes = set(SOURCE_PRICES) | {m["dish"] for m in mismatches}
        if item["locale"] not in LOCALES or item["dish"] not in allowed_dishes:
            raise ValueError("hallucinated locale or dish")
        return (item["locale"], item["dish"], item["expected"], item["shown"])
    if sorted(map(key, parsed["mismatches"])) != sorted(map(key, mismatches)):
        raise ValueError("model mismatches do not match deterministic diffs field-by-field")
    return parsed


def run_agent(version: str = "v2", *, scenario: str = "stale_cache",
              sentry_transport=None) -> RunReport:
    if version not in {"v1", "v2", "v3"}:
        raise ValueError("version must be v1, v2 or v3")
    if scenario not in SCENARIOS:
        raise ValueError(f"scenario must be one of {sorted(SCENARIOS)}")
    sentry_enabled = init_sentry(transport=sentry_transport)
    if sentry_enabled and sentry_sdk is not None:
        sentry_sdk.new_trace()
    conversation_id = f"pricetruth-{version}-{uuid.uuid4().hex[:12]}"
    report = RunReport(version=version, mode="sentry" if sentry_enabled else "offline-mirror",
                       verdict="unverified", mismatches=[], scenario=scenario, conversation_id=conversation_id,
                       trace_id=uuid.uuid4().hex)
    if sentry_enabled and sentry_sdk is not None:
        sentry_sdk.set_tag("gen_ai.conversation.id", conversation_id)
        sentry_sdk.set_tag("pricetruth.version", version)
        sentry_sdk.set_tag("pricetruth.scenario", scenario)
        ai_api = getattr(sentry_sdk, "ai", None)
        if ai_api is not None and hasattr(ai_api, "set_conversation_id"):
            ai_api.set_conversation_id(conversation_id)
    tracer = Tracer(report); started = time.perf_counter()
    user_text = "Audit every locale against the versioned price source and explain only verified diffs."
    root_attrs = {"gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": AGENT_NAME,
                  "gen_ai.conversation.id": conversation_id, "pricetruth.version": version,
                  "pricetruth.scenario": scenario,
                  "gen_ai.input.messages": _messages("user", user_text)}
    try:
        with tracer.span("gen_ai.invoke_agent", f"invoke_agent {AGENT_NAME}", root_attrs) as root:
            if sentry_enabled and sentry_sdk is not None:
                current = sentry_sdk.get_current_span()
                if current is not None and getattr(current, "trace_id", None):
                    report.trace_id = current.trace_id
                    root.set_attribute("pricetruth.sentry_trace_id", report.trace_id)
            def tool(name, args, fn, locale=None):
                attrs = {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": name,
                         "gen_ai.agent.name": AGENT_NAME, "gen_ai.conversation.id": conversation_id,
                         "pricetruth.version": version,
                         "gen_ai.tool.call.arguments": json.dumps(args, sort_keys=True)}
                if locale: attrs.update({"pricetruth.locale": locale, "pricetruth.language": locale})
                report.tool_calls += 1  # attempted calls, including broken-tool failure
                with tracer.span("gen_ai.execute_tool", f"execute_tool {name}", attrs) as span:
                    result = fn()
                    span.set_attribute("gen_ai.tool.call.result",
                                       json.dumps(result, ensure_ascii=False, sort_keys=True)[:2000])
                return result

            def verify(locale, source, page, phase):
                diffs = compare_prices(source, page, normalize_prices=version == "v3",
                                       detect_extra_dishes=version == "v3")
                stale = page["source_version"] != SOURCE_VERSION
                by_dish = {d["dish"]: d for d in diffs}
                dishes = sorted(set(source["prices"]) | (set(page["prices"]) if version == "v3" else set()))
                for dish in dishes:
                    expected = source["prices"].get(dish)
                    shown = page["prices"].get(dish)
                    if stale and dish in by_dish:
                        outcome = "rejected_stale" if version in {"v2", "v3"} and phase == "initial" else "accepted_stale"
                    elif stale and version == "v3":
                        outcome = "version_drift_only"
                    elif stale:
                        outcome = "rejected_stale" if version == "v2" and phase == "initial" else "accepted_current"
                    else:
                        outcome = "rejected_current" if dish in by_dish else "accepted_current"
                    attrs = {"gen_ai.operation.name": "verify_price", "gen_ai.agent.name": AGENT_NAME,
                             "gen_ai.conversation.id": conversation_id, "pricetruth.version": version,
                             "pricetruth.language": locale, "pricetruth.locale": locale,
                             "pricetruth.dish": dish, "pricetruth.expected": expected,
                             "pricetruth.shown": shown, "pricetruth.phase": phase,
                             "pricetruth.source_version": page["source_version"],
                             "pricetruth.check_outcome": outcome,
                             "pricetruth.scenario": scenario,
                             "pricetruth.version_drift": stale,
                             "gen_ai.evaluation.name": "price_truth_ground_truth",
                             "gen_ai.evaluation.score.value": 1.0 if outcome in {"accepted_current", "rejected_stale", "version_drift_only", "rejected_current"} else 0.0}
                    with tracer.span("pricetruth.verify_price", f"verify_price {locale}/{dish}", attrs):
                        pass
                return diffs

            # Tools first: deterministic audit completes before any model call.
            source = None; stale_seen = False
            for locale in LOCALES:
                if version == "v1" or source is None:
                    source = tool("fetch_price_source", {}, fetch_price_source, locale)
                try:
                    page = tool("fetch_locale_page",
                                {"locale": locale, "cache_bypass": False, "scenario": scenario, "attempt": 1},
                                lambda locale=locale: fetch_locale_page(
                                    locale, stale_cache=True, scenario=scenario, attempt=1), locale)
                except ToolUnavailableError as exc:
                    # Broken tool: error span stays in trace; recovery is explicit.
                    report.tool_errors.append({"locale": locale, "tool": "fetch_locale_page",
                                               "error_type": type(exc).__name__, "recovered": True})
                    page = tool("fetch_locale_page",
                                {"locale": locale, "cache_bypass": True, "scenario": scenario, "attempt": 2},
                                lambda locale=locale: fetch_locale_page(
                                    locale, stale_cache=False, scenario=scenario, attempt=2), locale)
                initial = tool("compare_prices", {"locale": locale, "phase": "initial"},
                               lambda source=source, page=page: verify(locale, source, page, "initial"), locale)
                report.initial_mismatches.extend(initial)
                final = initial
                if page["source_version"] != SOURCE_VERSION:
                    stale_seen = True
                    if version == "v3" and not initial:
                        report.version_drifts.append({"locale": locale,
                                                      "source_version": page["source_version"],
                                                      "outcome": "version_drift_only"})
                    elif version in {"v2", "v3"}:
                        page = tool("fetch_locale_page", {"locale": locale, "cache_bypass": True, "scenario": scenario, "attempt": 2},
                                    lambda locale=locale: fetch_locale_page(locale, stale_cache=False, scenario=scenario, attempt=2), locale)
                        final = tool("compare_prices", {"locale": locale, "phase": "recovered"},
                                     lambda source=source, page=page: verify(locale, source, page, "recovered"), locale)
                        if not final: report.recovered_mismatches.extend(initial)
                report.mismatches.extend(final)

            if report.mismatches and stale_seen and version == "v1":
                verdict = "mismatch"
            elif report.mismatches:
                verdict = "still_stale" if stale_seen and any(
                    m["locale"] in {"ar", "fa"} for m in report.mismatches) and scenario == "stale_cache" else "mismatch"
            elif report.tool_errors:
                verdict = "tool_error_recovered"
            elif stale_seen and report.recovered_mismatches:
                verdict = "stale_detected_and_recovered"
            elif report.version_drifts:
                verdict = "clean_with_version_drift"
            else:
                verdict = "clean"

            grounded = {"verdict": verdict, "mismatches": report.mismatches}
            prompt = (f"Return ONLY JSON with exactly verdict and mismatches. The mismatches array MUST contain "
                      f"exactly {len(report.mismatches)} objects, one for every object below, including every locale. "
                      "Copy every locale, dish, expected and shown value exactly; invent nothing. GROUND_TRUTH_JSON="
                      + json.dumps(grounded, ensure_ascii=False, sort_keys=True))
            provider = LOCAL_PROVIDER_NAME if os.getenv("MODEL_PATH") else os.getenv("MODEL_PROVIDER", "openrouter" if os.getenv("MODEL_API_KEY") else "offline")
            model_name = (LOCAL_MODEL_NAME if os.path.basename(os.environ["MODEL_PATH"]) == LOCAL_MODEL_FILE else os.path.basename(os.environ["MODEL_PATH"])) if os.getenv("MODEL_PATH") else os.getenv("MODEL_NAME", "openai/gpt-4o-mini" if os.getenv("MODEL_API_KEY") else "scripted-planner")
            model_attrs = {"gen_ai.operation.name": "chat", "gen_ai.provider.name": provider,
                           "gen_ai.request.model": model_name, "gen_ai.agent.name": AGENT_NAME,
                           "gen_ai.conversation.id": conversation_id, "pricetruth.version": version,
                           "gen_ai.request.temperature": 0.0,
                           "gen_ai.system_instructions": SYSTEM_PROMPT,
                           "gen_ai.input.messages": _messages("user", prompt)}
            with tracer.span("gen_ai.chat", f"chat {model_name}", model_attrs) as span:
                result = call_model(prompt)
                span.set_attribute("gen_ai.response.model", result.model)
                span.set_attribute("gen_ai.usage.input_tokens", result.input_tokens)
                span.set_attribute("gen_ai.usage.output_tokens", result.output_tokens)
                span.set_attribute("gen_ai.response.finish_reasons", json.dumps([result.finish_reason]))
                span.set_attribute("gen_ai.output.messages", _messages("assistant", result.text))
                span.set_attribute("gen_ai.usage.total_tokens", result.input_tokens + result.output_tokens)
            # Validation is a sibling span: a successful model call stays ok,
            # successful validation creates no error, and only a genuine
            # grounding failure errors (on the validation/root spans).
            validation_attrs = {"gen_ai.operation.name": "validate_model_output",
                                "gen_ai.agent.name": AGENT_NAME,
                                "gen_ai.conversation.id": conversation_id,
                                "pricetruth.version": version,
                                "gen_ai.evaluation.name": "model_grounding"}
            with tracer.span("pricetruth.validate_model_output", "validate_model_output", validation_attrs) as vspan:
                try:
                    report.model_output = validate_model_output(result.text, verdict, report.mismatches)
                except ValueError:
                    report.model_validation = "failed"; report.verdict = "unverified"
                    vspan.set_status("error"); vspan.set_attribute("error.type", "ModelGroundingError")
                    vspan.set_attribute("gen_ai.evaluation.score.value", 0.0)
                    root.set_attribute("pricetruth.model_validation", "failed")
                    raise
                report.model_validation = "passed"
                vspan.set_attribute("gen_ai.evaluation.score.value", 1.0)
            root.set_attribute("pricetruth.model_validation", "passed")
            report.model_calls = 1; report.input_tokens = result.input_tokens
            report.output_tokens = result.output_tokens; report.total_tokens = result.input_tokens + result.output_tokens; report.estimated_tokens = result.estimated_tokens
            report.verdict = verdict
            root.set_attribute("gen_ai.usage.input_tokens", result.input_tokens)
            root.set_attribute("gen_ai.usage.output_tokens", result.output_tokens)
            root.set_attribute("gen_ai.usage.total_tokens", result.input_tokens + result.output_tokens)
            root.set_attribute("pricetruth.verdict", verdict)
            root.set_attribute("pricetruth.mismatch_count", len(report.mismatches))
            root.set_attribute("pricetruth.tool_error_count", len(report.tool_errors))
            root.set_attribute("pricetruth.version_drift_count", len(report.version_drifts))
            root.set_attribute("pricetruth.scenario", scenario)
            root.set_attribute("pricetruth.initial_mismatch_count", len(report.initial_mismatches))
            root.set_attribute("pricetruth.recovered_mismatch_count", len(report.recovered_mismatches))
            root.set_attribute("gen_ai.output.messages", _messages("assistant", result.text))
    finally:
        report.duration_ms = round((time.perf_counter() - started) * 1000, 2)
        if sentry_enabled and sentry_sdk is not None:
            sentry_sdk.flush(timeout=5)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the PriceTruth agent")
    parser.add_argument("--version", choices=["v1", "v2", "v3"], default="v2")
    parser.add_argument("--scenario", choices=sorted(SCENARIOS), default="stale_cache")
    parser.add_argument("--out", help="Optional JSON report path")
    args = parser.parse_args(); report = run_agent(args.version, scenario=args.scenario)
    payload = json.dumps(asdict(report), ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle: handle.write(payload + "\n")
    print(payload)


if __name__ == "__main__":
    main()

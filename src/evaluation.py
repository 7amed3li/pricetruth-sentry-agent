"""Deterministic fault-injection evaluation for PriceTruth.

This module deliberately excludes model narration. It evaluates the audit
core that decides verdicts: locale pages, source versions, schema checks,
normalization, and recovery refetches. Ground truth is the injected fault
label for every locale/dish cell. It is not human validation.
"""
from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass
from typing import Any

from agent import LOCALES, SOURCE_PRICES, SOURCE_VERSION, STALE_PRICES


@dataclass(frozen=True)
class Policy:
    name: str
    stale_guard: bool
    schema_guard: bool
    normalize_prices: bool
    separate_version_drift: bool = False
    detect_extra_dishes: bool = False


POLICIES = [
    Policy("naive_v1", False, False, False),
    Policy("stale_guard_only", True, False, False),
    Policy("schema_guard_only", False, True, False),
    Policy("full_v2", True, True, True),
    Policy("full_v3", True, True, True, True, True),
]


def _page(locale: str, prices: dict[str, Any], version: str = SOURCE_VERSION) -> dict[str, Any]:
    return {"locale": locale, "prices": dict(prices), "source_version": version}


def build_scenario(name: str) -> tuple[dict[str, dict[str, Any]], set[tuple[str, str]], dict[str, dict[str, Any]]]:
    """Return pages, true mismatch cells, and recovery pages by locale."""
    pages = {locale: _page(locale, SOURCE_PRICES) for locale in LOCALES}
    recovery = {locale: _page(locale, SOURCE_PRICES) for locale in LOCALES}
    truth: set[tuple[str, str]] = set()

    def stale(locale: str) -> None:
        pages[locale] = _page(locale, STALE_PRICES, version="old")
        truth.update((locale, dish) for dish in SOURCE_PRICES)

    def missing(locale: str, dish: str) -> None:
        prices = dict(SOURCE_PRICES)
        del prices[dish]
        pages[locale] = _page(locale, prices)
        # A retry cannot invent a dish the locale truly does not publish.
        recovery[locale] = _page(locale, prices)
        truth.add((locale, dish))

    def formatting(locale: str, dish: str) -> None:
        prices: dict[str, Any] = dict(SOURCE_PRICES)
        prices[dish] = f"{SOURCE_PRICES[dish]} TL"
        pages[locale] = _page(locale, prices)
        recovery[locale] = _page(locale, prices)

    def empty(locale: str) -> None:
        pages[locale] = _page(locale, {})
        truth.update((locale, dish) for dish in SOURCE_PRICES)

    if name == "clean_control":
        pass
    elif name == "stale_cache":
        stale("ar")
        stale("fa")
    elif name == "missing_dish":
        missing("de", "vali_kebabi")
    elif name == "formatting_only":
        formatting("fr", "vali_kebabi")
    elif name == "empty_tool_result":
        empty("ur")
    elif name == "old_but_correct":
        pages["ar"] = _page("ar", SOURCE_PRICES, version="old")
    elif name == "fresh_but_wrong":
        prices = dict(SOURCE_PRICES); prices["vali_kebabi"] = 999
        pages["de"] = _page("de", prices); recovery["de"] = _page("de", prices)
        truth.add(("de", "vali_kebabi"))
    elif name == "still_stale_after_bypass":
        stale("ar"); recovery["ar"] = _page("ar", STALE_PRICES, version="old")
    elif name == "extra_dish":
        prices = dict(SOURCE_PRICES); prices["ghost_dish"] = 123
        pages["es"] = _page("es", prices); recovery["es"] = _page("es", prices)
        truth.add(("es", "ghost_dish"))
    elif name == "mixed_faults":
        stale("ar")
        missing("de", "vali_kebabi")
        formatting("fr", "vali_kebabi")
        empty("ur")
    else:
        raise ValueError(f"unknown scenario: {name}")
    return pages, truth, recovery


SCENARIOS = [
    "clean_control",
    "stale_cache",
    "missing_dish",
    "formatting_only",
    "empty_tool_result",
    "old_but_correct",
    "fresh_but_wrong",
    "still_stale_after_bypass",
    "extra_dish",
    "mixed_faults",
]


def _normalize(value: Any, enabled: bool) -> Any:
    if not enabled or not isinstance(value, str):
        return value
    match = re.fullmatch(r"\s*([0-9][0-9.,]*)\s*(?:TL|₺)?\s*", value)
    if not match:
        return value
    number = match.group(1).replace(".", "").replace(",", ".")
    parsed = float(number)
    return int(parsed) if parsed.is_integer() else parsed


def evaluate(policy: Policy, scenario: str) -> dict[str, Any]:
    pages, truth, recovery = build_scenario(scenario)
    predicted: set[tuple[str, str]] = set()
    recovered: set[tuple[str, str]] = set()
    tool_calls = 0
    retries = 0

    for locale in LOCALES:
        page = pages[locale]
        tool_calls += 1  # fetch_locale_page
        if policy.stale_guard and page["source_version"] != SOURCE_VERSION:
            # The stale incident is detected before recovery; do not erase it.
            # v3 separates harmless version drift (old version, correct prices)
            # from an actual price mismatch.
            if not (policy.separate_version_drift and page["prices"] == SOURCE_PRICES):
                predicted.update((locale, dish) for dish in SOURCE_PRICES)
            page = recovery[locale]
            tool_calls += 1
            retries += 1
            if page["source_version"] == SOURCE_VERSION:
                recovered.update((locale, dish) for dish in SOURCE_PRICES)
            continue

        prices = page["prices"]
        schema_broken = set(prices) != set(SOURCE_PRICES)
        if policy.schema_guard and schema_broken:
            page = recovery[locale]
            prices = page["prices"]
            tool_calls += 1
            retries += 1
            if set(prices) == set(SOURCE_PRICES):
                # Record the broken-tool incident before recovery, exactly as
                # with stale cache. Recovery must not erase detection.
                predicted.update((locale, dish) for dish in SOURCE_PRICES)
                recovered.update((locale, dish) for dish in SOURCE_PRICES)
                continue

        if policy.detect_extra_dishes:
            dishes = set(SOURCE_PRICES) | set(prices)
        else:
            dishes = SOURCE_PRICES if policy.schema_guard else prices
        for dish in dishes:
            shown = _normalize(prices.get(dish), policy.normalize_prices)
            if shown != SOURCE_PRICES.get(dish):
                predicted.add((locale, dish))

    tp = len(predicted & truth)
    fp = len(predicted - truth)
    fn = len(truth - predicted)
    cells = len(LOCALES) * len(SOURCE_PRICES) + len({cell for cell in truth if cell[1] not in SOURCE_PRICES})
    tn = cells - tp - fp - fn
    return {
        "scenario": scenario,
        "policy": policy.name,
        "cells": cells,
        "true_mismatches": len(truth),
        "predicted_mismatches": len(predicted),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": round(tp / (tp + fp), 4) if tp + fp else 1.0,
        "recall": round(tp / (tp + fn), 4) if tp + fn else 1.0,
        "false_clean": bool(truth and not predicted),
        "recovered_cells": len(recovered & truth),
        "tool_calls": tool_calls,
        "retries": retries,
    }


def run_matrix() -> dict[str, Any]:
    rows = [evaluate(policy, scenario) for scenario in SCENARIOS for policy in POLICIES]
    summary: dict[str, Any] = {}
    for policy in POLICIES:
        selected = [row for row in rows if row["policy"] == policy.name]
        tp = sum(row["tp"] for row in selected)
        fp = sum(row["fp"] for row in selected)
        fn = sum(row["fn"] for row in selected)
        summary[policy.name] = {
            "scenarios": len(selected),
            "cells": sum(row["cells"] for row in selected),
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": round(tp / (tp + fp), 4) if tp + fp else 1.0,
            "recall": round(tp / (tp + fn), 4) if tp + fn else 1.0,
            "false_clean_scenarios": sum(row["false_clean"] for row in selected),
            "recovered_cells": sum(row["recovered_cells"] for row in selected),
            "tool_calls": sum(row["tool_calls"] for row in selected),
            "retries": sum(row["retries"] for row in selected),
        }
    return {
        "ground_truth": "injected fault labels per locale/dish cell; not human validation",
        "model_narration_included": False,
        "policies": [asdict(policy) for policy in POLICIES],
        "summary": summary,
        "rows": rows,
    }


def markdown(result: dict[str, Any]) -> str:
    lines = [
        "# PriceTruth fault-injection evaluation",
        "",
        "Ground truth is the injected fault label for each locale/dish cell. "
        "Model narration is excluded; this evaluates the deterministic audit core. "
        "This is not human validation.",
        "",
        "| Policy | Cells | TP | FP | FN | Precision | Recall | False-clean scenarios | Recovered cells | Tool calls |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, row in result["summary"].items():
        lines.append(
            f"| {name} | {row['cells']} | {row['tp']} | {row['fp']} | {row['fn']} | "
            f"{row['precision']:.3f} | {row['recall']:.3f} | {row['false_clean_scenarios']} | "
            f"{row['recovered_cells']} | {row['tool_calls']} |"
        )
    lines += ["", "## Scenario rows", ""]
    lines.append("| Scenario | Policy | TP | FP | FN | False clean | Recovered | Tool calls |")
    lines.append("|---|---|---:|---:|---:|---|---:|---:|")
    for row in result["rows"]:
        lines.append(
            f"| {row['scenario']} | {row['policy']} | {row['tp']} | {row['fp']} | {row['fn']} | "
            f"{str(row['false_clean']).lower()} | {row['recovered_cells']} | {row['tool_calls']} |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json-out")
    parser.add_argument("--md-out")
    args = parser.parse_args()
    result = run_matrix()
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as handle:
            json.dump(result, handle, indent=2)
            handle.write("\n")
    text = markdown(result)
    if args.md_out:
        with open(args.md_out, "w", encoding="utf-8") as handle:
            handle.write(text)
    print(text)


if __name__ == "__main__":
    main()

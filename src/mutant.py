"""Snapshot replay mutant challenge for the PriceTruth audit core.

A clean multilingual price snapshot is replayed under deterministic planted
faults. Each mutant is scored independently: a mutant is caught only when the
audit refuses clean and points at the mutated item/locale/surface. This is a
checker-quality gate, not production accuracy and not human validation.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from audit import Observation, audit_observations

def _obs(item, locale, surface, raw, currency=None, source_version="snapshot-v1"):
    return Observation(item, locale, surface, raw, currency, source_version,
        url="https://example.invalid/menu", tax_basis="included", jurisdiction="TR",
        price_role="active", quantity_basis="per_person",
        valid_from="2026-12-19T00:00:00+03:00", valid_through="2026-12-20T00:00:00+03:00",
        availability="in_stock", region="TR-34", variant="standard", selector=".price",
        position=1, observed_at="2026-12-19T01:00:00+03:00", exponent_source="ISO4217",
        rounding_mode="half_up", rounding_increment=1, rounding_stage="display", source_id="snapshot-source", source_uri="https://example.invalid/source.json", source_retrieved_at="2026-12-19T00:30:00+03:00", source_content_hash="d"*64, source_precedence=1)


LOCALES = ["en", "ar", "de"]
SURFACES = ["visible", "schema"]
ITEMS = {
    "serpme_kahvalti": 1350,
    "adana_urfa": 725,
    "vali_kebabi": 970,
    "kunefe": 250,
    "ayran": 90,
}


def clean_snapshot() -> list[Observation]:
    rows: list[Observation] = []
    for item, price in ITEMS.items():
        rows.append(_obs(item, "", "source", price, "TRY"))
        for locale in LOCALES:
            if locale == "de":
                visible = f"{price:,}".replace(",", ".") + ",00 ₺"
            elif locale == "ar":
                visible = f"{price} TL"
            else:
                visible = f"₺{price:,}.00"
            rows.append(_obs(item, locale, "visible", visible))
            rows.append(_obs(item, locale, "schema", price, "TRY"))
    return rows


def _replace(rows: list[Observation], item: str, locale: str, surface: str,
             **changes: Any) -> list[Observation]:
    out = []
    for row in rows:
        if (row.item_id, row.locale, row.surface) == (item, locale, surface):
            out.append(replace(row, **changes))
        else:
            out.append(row)
    return out


def _drop(rows: list[Observation], item: str, locale: str, surface: str) -> list[Observation]:
    return [r for r in rows if (r.item_id, r.locale, r.surface) != (item, locale, surface)]


Mutator = Callable[[list[Observation]], list[Observation]]

MUTANTS: list[dict[str, Any]] = [
    {"id": "visible_stale_ar", "item": "serpme_kahvalti", "locale": "ar", "surface": "visible",
     "apply": lambda r: _replace(r, "serpme_kahvalti", "ar", "visible", raw="1300 TL")},
    {"id": "schema_stale_de", "item": "adana_urfa", "locale": "de", "surface": "schema",
     "apply": lambda r: _replace(r, "adana_urfa", "de", "schema", raw=690)},
    {"id": "visible_missing_en", "item": "vali_kebabi", "locale": "en", "surface": "visible",
     "apply": lambda r: _drop(r, "vali_kebabi", "en", "visible")},
    {"id": "schema_missing_ar", "item": "kunefe", "locale": "ar", "surface": "schema",
     "apply": lambda r: _drop(r, "kunefe", "ar", "schema")},
    {"id": "currency_swap_visible", "item": "ayran", "locale": "en", "surface": "visible",
     "apply": lambda r: _replace(r, "ayran", "en", "visible", raw="€90.00")},
    {"id": "currency_swap_schema", "item": "ayran", "locale": "de", "surface": "schema",
     "apply": lambda r: _replace(r, "ayran", "de", "schema", currency="EUR")},
    {"id": "minor_unit_rounding", "item": "kunefe", "locale": "en", "surface": "visible",
     "apply": lambda r: _replace(r, "kunefe", "en", "visible", raw="₺249.99")},
    {"id": "extra_item_no_source", "item": "phantom_soup", "locale": "ar", "surface": "visible",
     "apply": lambda r: r + [_obs("phantom_soup", "ar", "visible", "77 TL")]},
    {"id": "duplicate_contradictory", "item": "adana_urfa", "locale": "en", "surface": "visible",
     "apply": lambda r: r + [_obs("adana_urfa", "en", "visible", "₺690.00")]},
    {"id": "ambiguous_separator_fr_style", "item": "serpme_kahvalti", "locale": "ar", "surface": "visible",
     "apply": lambda r: _replace(r, "serpme_kahvalti", "ar", "visible", raw="1.350 TL")},
    {"id": "source_contradiction", "item": "vali_kebabi", "locale": "", "surface": "source",
     "apply": lambda r: r + [_obs("vali_kebabi", "tr", "source", 940, "TRY")]},
    {"id": "visible_zero", "item": "ayran", "locale": "ar", "surface": "visible",
     "apply": lambda r: _replace(r, "ayran", "ar", "visible", raw="0 TL")},
    {"id": "schema_zero", "item": "kunefe", "locale": "de", "surface": "schema",
     "apply": lambda r: _replace(r, "kunefe", "de", "schema", raw=0)},
    {"id": "visible_blank", "item": "adana_urfa", "locale": "ar", "surface": "visible",
     "apply": lambda r: _replace(r, "adana_urfa", "ar", "visible", raw="")},
    {"id": "visible_text_price", "item": "vali_kebabi", "locale": "de", "surface": "visible",
     "apply": lambda r: _replace(r, "vali_kebabi", "de", "visible", raw="ask us")},
    {"id": "swapped_item_prices", "item": "serpme_kahvalti", "locale": "en", "surface": "visible",
     "apply": lambda r: _replace(r, "serpme_kahvalti", "en", "visible", raw="₺725.00")},
    {"id": "decimal_shift", "item": "kunefe", "locale": "ar", "surface": "visible",
     "apply": lambda r: _replace(r, "kunefe", "ar", "visible", raw="25.0 TL")},
    {"id": "thousands_shift", "item": "ayran", "locale": "de", "surface": "visible",
     "apply": lambda r: _replace(r, "ayran", "de", "visible", raw="90.000,00 ₺")},
    {"id": "schema_missing_currency", "item": "serpme_kahvalti", "locale": "en", "surface": "schema",
     "apply": lambda r: _replace(r, "serpme_kahvalti", "en", "schema", currency=None)},
    {"id": "visible_wrong_locale_value", "item": "vali_kebabi", "locale": "ar", "surface": "visible",
     "apply": lambda r: _replace(r, "vali_kebabi", "ar", "visible", raw="940 TL")},
]


def _points_at(result: dict[str, Any], mutant: dict[str, Any]) -> bool:
    for entry in result["findings"] + result["unresolved"]:
        if entry.get("item_id") != mutant["item"]:
            continue
        if mutant["surface"] == "source":
            return True
        if entry.get("locale") == mutant["locale"] and entry.get("surface") == mutant["surface"]:
            return True
        # Missing-source extra items are reported at item level.
        if entry.get("reason") in {"missing_source_truth", "missing_regional_source_truth"}:
            return True
    return False


def run_mutant_challenge() -> dict[str, Any]:
    base = clean_snapshot()
    control = audit_observations(base, expected_locales=LOCALES, expected_surfaces=SURFACES, generated_at="2026-12-19T02:00:00+03:00", max_source_age_seconds=86400)
    results = []
    for mutant in MUTANTS:
        rows = mutant["apply"](copy.deepcopy(base))
        result = audit_observations(rows, expected_locales=LOCALES, expected_surfaces=SURFACES, generated_at="2026-12-19T02:00:00+03:00", max_source_age_seconds=86400)
        caught = result["verdict"] != "clean" and _points_at(result, mutant)
        results.append({
            "id": mutant["id"],
            "item_id": mutant["item"],
            "locale": mutant["locale"],
            "surface": mutant["surface"],
            "verdict": result["verdict"],
            "caught": caught,
            "false_clean": result["verdict"] == "clean",
            "findings": len(result["findings"]),
            "unresolved": len(result["unresolved"]),
            "coverage": result["evidence"]["coverage"],
            "evidence_hash": result["evidence_hash"],
        })
    caught = sum(1 for r in results if r["caught"])
    payload = {
        "challenge": "snapshot_replay_mutants",
        "ground_truth": "planted mutant labels; not human validation; not production accuracy",
        "snapshot": {"items": len(ITEMS), "locales": LOCALES, "surfaces": SURFACES,
                     "cells": len(ITEMS) * len(LOCALES) * len(SURFACES)},
        "control": {"verdict": control["verdict"], "coverage": control["evidence"]["coverage"],
                    "false_alarm": control["verdict"] != "clean"},
        "mutants": len(results),
        "caught": caught,
        "recall": round(caught / len(results), 4) if results else 0.0,
        "false_clean": sum(1 for r in results if r["false_clean"]),
        "results": results,
    }
    payload["challenge_hash"] = hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Replay planted price mutants against a clean snapshot")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    payload = run_mutant_challenge()
    if args.out:
        args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: payload[k] for k in
                      ("control", "mutants", "caught", "recall", "false_clean", "challenge_hash")},
                     indent=2))
    raise SystemExit(0 if payload["recall"] >= 0.9 and payload["false_clean"] == 0
                     and not payload["control"]["false_alarm"] else 2)


if __name__ == "__main__":
    main()

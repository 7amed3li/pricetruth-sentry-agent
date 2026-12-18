"""Sellable PriceTruth audit core.

Canonical money, explicit coverage, and evidence axes for multilingual
price/data drift. Deterministic: no model can turn missing or ambiguous
evidence into clean.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, Iterable

CHECKER_VERSION = "pricetruth-audit/3.0.0"
CONTRACT_VERSION = "evidence-tuple-v3-regional"
CORE_REQUIRED_FIELDS = ("tax_basis", "jurisdiction", "price_role", "quantity_basis",
                        "valid_from", "valid_through", "availability", "region",
                        "variant", "selector", "observed_at", "source_version")
CONTEXT_FIELDS = CORE_REQUIRED_FIELDS + ("exponent_source", "rounding_mode",
                                         "rounding_increment", "rounding_stage")

CURRENCY_SCALE = {"TRY": 2, "EUR": 2, "USD": 2, "GBP": 2, "JPY": 0, "KWD": 3}
CURRENCY_SYMBOLS = {"₺": "TRY", "TL": "TRY", "€": "EUR", "$": "USD", "£": "GBP", "¥": "JPY"}
DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")


@dataclass(frozen=True)
class Money:
    amount_minor: int
    currency: str
    scale: int

    @classmethod
    def from_major(cls, amount: Decimal, currency: str) -> "Money":
        currency = currency.upper()
        scale = CURRENCY_SCALE[currency]
        minor = amount * (Decimal(10) ** scale)
        if minor != minor.to_integral_value():
            raise ValueError("amount has more precision than currency scale")
        return cls(int(minor), currency, scale)


@dataclass(frozen=True)
class Observation:
    item_id: str
    locale: str
    surface: str  # source | visible | schema | feed
    raw: Any
    currency: str | None = None
    source_version: str | None = None
    url: str | None = None
    tax_basis: str | None = None
    jurisdiction: str | None = None
    price_role: str | None = None
    quantity_basis: str | None = None
    valid_from: str | None = None
    valid_through: str | None = None
    availability: str | None = None
    region: str | None = None
    variant: str | None = None
    selector: str | None = None
    position: str | int | None = None
    observed_at: str | None = None
    exponent_source: str | None = None
    rounding_mode: str | None = None
    rounding_increment: str | int | None = None
    rounding_stage: str | None = None
    source_id: str | None = None
    source_uri: str | None = None
    source_retrieved_at: str | None = None
    source_content_hash: str | None = None
    source_precedence: int | None = None
    scope_type: str | None = None
    scope_definition_version: str | None = None
    amount_basis: str | None = None
    tax_class: str | None = None

    def tuple_dict(self, money: Money | None = None) -> dict[str, Any]:
        data = asdict(self)
        if money is not None:
            data["money"] = asdict(money)
        return data


def _detect_currency(text: str, declared: str | None) -> str | None:
    if declared:
        return declared.upper()
    upper = text.upper()
    for symbol, currency in CURRENCY_SYMBOLS.items():
        if symbol.upper() in upper:
            return currency
    match = re.search(r"\b(TRY|EUR|USD|GBP|JPY|KWD)\b", upper)
    return match.group(1) if match else None


def parse_money(raw: Any, *, currency: str | None = None, locale: str = "") -> Money:
    """Parse localized display money into canonical minor units.

    Ambiguous separator forms raise ValueError instead of guessing. Callers
    must surface that as unresolved evidence, never clean.
    """
    if isinstance(raw, dict):
        return Money(int(raw["amount_minor"]), str(raw["currency"]).upper(),
                     int(raw.get("scale", CURRENCY_SCALE[str(raw["currency"]).upper()])))
    if isinstance(raw, (int, float, Decimal)) and not isinstance(raw, bool):
        if not currency:
            raise ValueError("numeric money requires declared currency")
        return Money.from_major(Decimal(str(raw)), currency)
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("missing money value")
    text = raw.translate(DIGITS).strip()
    detected = _detect_currency(text, currency)
    if not detected or detected not in CURRENCY_SCALE:
        raise ValueError("unknown or missing currency")
    numeric = re.sub(r"(?i)\b(TRY|EUR|USD|GBP|JPY|KWD|TL)\b|[₺€$£¥\s\u00a0\u202f']", "", text)
    if not re.fullmatch(r"[+-]?[0-9][0-9.,]*", numeric):
        raise ValueError(f"unparseable money: {raw!r}")
    sign = -1 if numeric.startswith("-") else 1
    numeric = numeric.lstrip("+-")
    # Locale decides separator meaning only when the form is otherwise
    # ambiguous. A single separator followed by exactly three digits and no
    # other separator is ambiguous across locales (1.250 / 1,250).
    if re.fullmatch(r"[0-9]{1,3}[.,][0-9]{3}", numeric):
        lang = locale.lower().split("-")[0]
        if lang in {"de", "tr", "es", "it", "nl"}:
            numeric = numeric.replace(".", "").replace(",", "")
        elif lang in {"en", "ja", "ko", "zh"}:
            numeric = numeric.replace(",", "").replace(".", "")
        else:
            raise ValueError(f"ambiguous money separator: {raw!r}")
    elif "," in numeric and "." in numeric:
        decimal = "," if numeric.rfind(",") > numeric.rfind(".") else "."
        grouping = "." if decimal == "," else ","
        numeric = numeric.replace(grouping, "").replace(decimal, ".")
    elif "," in numeric:
        parts = numeric.split(",")
        numeric = numeric.replace(",", ".") if len(parts[-1]) != 3 else numeric.replace(",", "")
    elif numeric.count(".") > 1:
        numeric = numeric.replace(".", "")
    try:
        amount = Decimal(numeric) * sign
    except InvalidOperation as exc:
        raise ValueError(f"unparseable money: {raw!r}") from exc
    return Money.from_major(amount, detected)



def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


def _entry(row: Observation, reason: str, *, severity: str = "medium",
           expected: dict[str, Any] | None = None,
           shown: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"item_id": row.item_id, "locale": row.locale, "surface": row.surface,
            "region": row.region, "variant": row.variant,
            "reason": reason, "severity": severity, "raw_value": row.raw,
            "url": row.url, "selector": row.selector, "position": row.position,
            "observed_at": row.observed_at, "source_version": row.source_version,
            "expected": expected, "shown": shown or row.tuple_dict()}


def _context_mismatches(source: Observation, shown: Observation) -> list[str]:
    fields = ("tax_basis", "jurisdiction", "price_role", "quantity_basis",
              "valid_from", "valid_through", "availability", "region", "variant",
              "exponent_source", "rounding_mode", "rounding_increment", "rounding_stage",
              "scope_type", "scope_definition_version", "amount_basis", "tax_class")
    return [f for f in fields
            if getattr(source, f) is not None and getattr(shown, f) is not None
            and getattr(source, f) != getattr(shown, f)]


def _source_key(row: Observation) -> tuple[str, str, str]:
    return (row.item_id, row.region or "", row.variant or "")


def _observation_key(row: Observation) -> tuple[str, str, str, str, str]:
    return (row.item_id, row.locale, row.surface, row.region or "", row.variant or "")


def _source_tuple_id(row: Observation) -> str:
    payload = {f: getattr(row, f) for f in (
        "item_id", "region", "variant", "jurisdiction", "tax_basis", "price_role",
        "quantity_basis", "valid_from", "valid_through", "availability",
        "source_id", "source_version", "source_precedence", "scope_type",
        "scope_definition_version", "amount_basis", "tax_class")}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


def audit_observations(observations: Iterable[Observation], *,
                       expected_locales: Iterable[str],
                       expected_surfaces: Iterable[str] = ("visible", "schema"),
                       expected_regions: Iterable[str] | None = None,
                       expected_variants: Iterable[str] | None = None,
                       required_fields: Iterable[str] = CORE_REQUIRED_FIELDS,
                       generated_at: str | None = None,
                       max_source_age_seconds: int | None = None) -> dict[str, Any]:
    """Audit each shown tuple against its own regional/variant source tuple.

    A different legitimate regional price is not a mismatch. Conversely, a
    price copied from another region or variant cannot borrow that tuple's
    truth. Missing/ambiguous source selection is unresolved, never clean.
    """
    rows = list(observations)
    locales = sorted(set(expected_locales))
    surfaces = sorted(set(expected_surfaces))
    required = tuple(required_fields)
    generated = _parse_time(generated_at) if generated_at else None
    if generated_at and generated is None:
        raise ValueError("generated_at must be timezone-aware ISO 8601")
    source_rows = [r for r in rows if r.surface == "source"]
    regions = sorted(set(expected_regions)) if expected_regions is not None else sorted(
        {r.region for r in rows if r.region})
    variants = sorted(set(expected_variants)) if expected_variants is not None else sorted(
        {r.variant for r in rows if r.variant})
    sources: dict[tuple[str, str, str], list[tuple[Observation, Money]]] = {}
    findings: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str, str]] = set()
    canonical: dict[tuple[str, str, str, str, str], tuple[Observation, Money]] = {}
    source_ages: list[float] = []

    for row in rows:
        key = _observation_key(row)
        # Source rows may legitimately repeat item/region/variant when tax,
        # role, validity, or precedence differs; selection handles ambiguity.
        if row.surface != "source" and key in seen:
            unresolved.append(_entry(row, "duplicate_observation", severity="high"))
            continue
        seen.add(key)
        missing = [f for f in required if getattr(row, f, None) in (None, "")]
        if row.surface == "source":
            missing += [f for f in ("source_id", "source_uri", "source_retrieved_at",
                                    "source_content_hash")
                        if getattr(row, f, None) in (None, "")]
        if missing:
            unresolved.append(_entry(row, "missing_required_evidence:" + ",".join(sorted(set(missing))),
                                     severity="high"))
        observed = _parse_time(row.observed_at)
        if row.observed_at and observed is None:
            unresolved.append(_entry(row, "observed_at_not_timezone_aware", severity="high"))
        valid_from, valid_through = _parse_time(row.valid_from), _parse_time(row.valid_through)
        if (row.valid_from and valid_from is None) or (row.valid_through and valid_through is None):
            unresolved.append(_entry(row, "validity_not_timezone_aware", severity="high"))
        elif valid_from and valid_through and valid_from > valid_through:
            unresolved.append(_entry(row, "validity_interval_inverted", severity="high"))
        elif observed and ((valid_from and observed < valid_from) or
                           (valid_through and observed > valid_through)):
            unresolved.append(_entry(row, "observed_outside_validity", severity="high"))
        try:
            money = parse_money(row.raw, currency=row.currency, locale=row.locale)
        except (ValueError, KeyError, TypeError) as exc:
            unresolved.append(_entry(row, str(exc), severity="high"))
            continue
        if row.surface == "source":
            retrieved = _parse_time(row.source_retrieved_at)
            if row.source_retrieved_at and retrieved is None:
                unresolved.append(_entry(row, "source_retrieved_at_not_timezone_aware", severity="high"))
            if row.source_content_hash and not re.fullmatch(r"[0-9a-fA-F]{64}", row.source_content_hash):
                unresolved.append(_entry(row, "source_content_hash_not_sha256", severity="high"))
            if generated is not None and retrieved is not None:
                age = (generated - retrieved).total_seconds()
                source_ages.append(age)
                if age < 0:
                    unresolved.append(_entry(row, "source_retrieved_in_future", severity="high"))
                elif max_source_age_seconds is not None and age > max_source_age_seconds:
                    unresolved.append(_entry(row, "source_stale", severity="high"))
            elif max_source_age_seconds is not None:
                unresolved.append(_entry(row, "source_freshness_unverifiable", severity="high"))
            sources.setdefault(_source_key(row), []).append((row, money))
        else:
            canonical[key] = (row, money)

    items = sorted({row.item_id for row in rows})
    comparable_cells = 0
    checked_cells = 0
    trace_verify: list[dict[str, Any]] = []

    def select_source(shown: Observation) -> tuple[Observation, Money] | None:
        candidates = sources.get(_source_key(shown), [])
        if not candidates:
            unresolved.append(_entry(shown, "missing_regional_source_truth", severity="critical"))
            return None
        # Exact context first. Region/variant already keyed; remaining fields
        # distinguish tax/role/quantity/validity/availability claims.
        exact = [(r, m) for r, m in candidates if not _context_mismatches(r, shown)]
        pool = exact or candidates
        if len(pool) == 1:
            return pool[0]
        precedences = [r.source_precedence for r, _ in pool]
        if all(v is not None for v in precedences):
            best = max(precedences)
            winners = [(r, m) for r, m in pool if r.source_precedence == best]
            if len(winners) == 1:
                return winners[0]
            if len({m for _, m in winners}) == 1 and not any(
                    _context_mismatches(winners[0][0], r) for r, _ in winners[1:]):
                return winners[0]
        unresolved.append(_entry(
            shown, "ambiguous_source_tuple", severity="critical",
            expected={"candidate_source_tuple_ids": [_source_tuple_id(r) for r, _ in pool]}))
        return None

    for item in items:
        for region in regions:
            for variant in variants:
                if (item, region, variant) not in sources:
                    unresolved.append({
                        "item_id": item, "locale": None, "surface": "source",
                        "region": region, "variant": variant,
                        "reason": "missing_regional_source_truth", "severity": "critical",
                        "raw_value": None, "url": None, "selector": None, "position": None,
                        "observed_at": None, "source_version": None,
                        "expected": None, "shown": None})
                for locale in locales:
                    for surface in surfaces:
                        key = (item, locale, surface, region, variant)
                        if key not in canonical:
                            if not any(u.get("item_id") == item and u.get("locale") == locale
                                       and u.get("surface") == surface
                                       and u.get("region") == region
                                       and u.get("variant") == variant for u in unresolved):
                                unresolved.append({
                                    "item_id": item, "locale": locale, "surface": surface,
                                    "region": region, "variant": variant,
                                    "reason": "missing_observation", "severity": "high",
                                    "raw_value": None, "url": None, "selector": None,
                                    "position": None, "observed_at": None,
                                    "source_version": None, "expected": None, "shown": None})
                            continue
                        checked_cells += 1
                        row, shown = canonical[key]
                        selected = select_source(row)
                        if selected is None:
                            continue
                        source_row, expected = selected
                        comparable_cells += 1
                        context = _context_mismatches(source_row, row)
                        outcome = "accepted_current"
                        if shown != expected or context:
                            kind = ("currency_mismatch" if shown.currency != expected.currency else
                                    "value_mismatch" if shown != expected else "context_mismatch")
                            outcome = "rejected_current"
                            finding = _entry(row, kind,
                                             severity="high" if shown != expected else "medium",
                                             expected=source_row.tuple_dict(expected),
                                             shown=row.tuple_dict(shown))
                            finding["kind"] = kind
                            finding["context_mismatches"] = context
                            finding["source_tuple_id"] = _source_tuple_id(source_row)
                            findings.append(finding)
                        trace_verify.append({
                            "pricetruth.item_id": item, "pricetruth.locale": locale,
                            "pricetruth.surface": surface, "pricetruth.region": region,
                            "pricetruth.variant": variant,
                            "pricetruth.source_tuple_id": _source_tuple_id(source_row),
                            "pricetruth.source_id": source_row.source_id,
                            "pricetruth.source_version": source_row.source_version,
                            "pricetruth.source_retrieved_at": source_row.source_retrieved_at,
                            "pricetruth.expected_minor": expected.amount_minor,
                            "pricetruth.shown_minor": shown.amount_minor,
                            "pricetruth.currency": expected.currency,
                            "pricetruth.check_outcome": outcome,
                            "gen_ai.evaluation.name": "price_truth_ground_truth",
                            "gen_ai.evaluation.score.value": 1.0 if outcome == "accepted_current" else 0.0})

    expected_cells = len(items) * len(regions) * len(variants) * len(locales) * len(surfaces)
    evidence = {
        "items": len(items), "locales": locales, "surfaces": surfaces,
        "regions": regions, "variants": variants,
        "source_tuples": sum(len(v) for v in sources.values()),
        "expected_cells": expected_cells, "checked_cells": checked_cells,
        "coverage": round(checked_cells / expected_cells, 4) if expected_cells else 0.0,
        "separable_denominator": comparable_cells,
        "conservative_denominator": expected_cells,
        "separable_coverage": round(comparable_cells / expected_cells, 4) if expected_cells else 0.0,
        "conservative_coverage": round(checked_cells / expected_cells, 4) if expected_cells else 0.0,
        "unresolved_count": len(unresolved), "finding_count": len(findings),
        "source_items": len({k[0] for k in sources}), "required_fields": list(required),
        "max_source_age_seconds_observed": max(source_ages) if source_ages else None,
    }
    if unresolved:
        verdict = "unresolved"
    elif findings:
        verdict = "mismatch"
    elif expected_cells and checked_cells == expected_cells and comparable_cells == expected_cells:
        verdict = "clean"
    else:
        verdict = "unresolved"
    input_payload = {"contract_version": CONTRACT_VERSION, "required_fields": list(required),
                     "expected_locales": locales, "expected_surfaces": surfaces,
                     "expected_regions": regions, "expected_variants": variants,
                     "observations": [asdict(r) for r in rows]}
    input_hash = hashlib.sha256(json.dumps(input_payload, sort_keys=True,
                                           ensure_ascii=False, default=str).encode()).hexdigest()
    provenance = {"checker_version": CHECKER_VERSION, "contract_version": CONTRACT_VERSION,
                  "input_hash": input_hash,
                  "source_versions": sorted({r.source_version for r in rows if r.source_version}),
                  "source_ids": sorted({r.source_id for r in source_rows if r.source_id}),
                  "source_uris": sorted({r.source_uri for r in source_rows if r.source_uri}),
                  "source_retrieved_at": sorted({r.source_retrieved_at for r in source_rows
                                                 if r.source_retrieved_at}),
                  "source_content_hashes": sorted({r.source_content_hash for r in source_rows
                                                   if r.source_content_hash}),
                  "observed_at": sorted({r.observed_at for r in rows if r.observed_at}),
                  "urls": sorted({r.url for r in rows if r.url})}
    payload = {"verdict": verdict, "checker_version": CHECKER_VERSION,
               "contract_version": CONTRACT_VERSION, "generated_at": generated_at,
               "input_hash": input_hash, "provenance": provenance,
               "evidence": evidence, "findings": findings, "unresolved": unresolved,
               "trace_attributes": {
                   "root": {"pricetruth.verdict": verdict,
                            "pricetruth.checker_version": CHECKER_VERSION,
                            "pricetruth.contract_version": CONTRACT_VERSION,
                            "pricetruth.input_hash": input_hash,
                            "pricetruth.separable_denominator": comparable_cells,
                            "pricetruth.conservative_denominator": expected_cells,
                            "pricetruth.finding_count": len(findings),
                            "pricetruth.unresolved_count": len(unresolved),
                            "pricetruth.source_tuple_count": evidence["source_tuples"]},
                   "verify_spans": trace_verify},
               "axes": {
                   "source_state": "complete" if all(
                       (i, r, v) in sources for i in items for r in regions for v in variants)
                   else "partial",
                   "extraction_state": "ambiguous" if unresolved else "unambiguous",
                   "comparison_state": "mismatch" if findings else ("match" if verdict == "clean" else "unresolved"),
                   "evidence_state": "complete" if evidence["coverage"] == 1.0 and not unresolved else "partial",
               }}
    payload["evidence_hash"] = hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()
    payload["trace_attributes"]["root"]["pricetruth.evidence_hash"] = payload["evidence_hash"]
    return payload

def load_observations(path: Path) -> tuple[list[Observation], list[str], list[str], dict[str, Any]]:
    if path.suffix.lower() == ".csv":
        with path.open(newline="", encoding="utf-8") as handle:
            data = list(csv.DictReader(handle))
        meta: dict[str, Any] = {}
    else:
        doc = json.loads(path.read_text(encoding="utf-8"))
        data = doc["observations"] if isinstance(doc, dict) else doc
        meta = doc if isinstance(doc, dict) else {}
    fields = set(Observation.__dataclass_fields__)
    rows = []
    for r in data:
        values = {k: v for k, v in r.items() if k in fields}
        values["item_id"] = str(r["item_id"])
        values["locale"] = str(r.get("locale", ""))
        values["surface"] = str(r["surface"])
        values["raw"] = r.get("raw", r.get("price"))
        rows.append(Observation(**values))
    locales = meta.get("expected_locales") or sorted({r.locale for r in rows if r.surface != "source"})
    surfaces = meta.get("expected_surfaces") or ["visible", "schema"]
    return rows, list(locales), list(surfaces), meta


def _control_row(surface: str, raw: Any, **overrides: Any) -> Observation:
    base = dict(item_id="dish", locale="" if surface == "source" else "en", surface=surface,
                raw=raw, currency="TRY", source_version="control-v1",
                url="https://example.invalid/menu", tax_basis="included", jurisdiction="TR",
                price_role="active", quantity_basis="per_person",
                valid_from="2026-12-19T00:00:00+03:00",
                valid_through="2026-12-20T00:00:00+03:00", availability="in_stock",
                region="TR-34", variant="standard", selector=".price", position=1,
                observed_at="2026-12-19T01:00:00+03:00", exponent_source="ISO4217",
                rounding_mode="half_up", rounding_increment=1, rounding_stage="display",
                source_id="control-source", source_uri="https://example.invalid/source.json",
                source_retrieved_at="2026-12-19T00:30:00+03:00",
                source_content_hash="a" * 64, source_precedence=1,
                scope_type="region", scope_definition_version="regions-v1",
                amount_basis="fixed", tax_class="standard")
    base.update(overrides)
    return Observation(**base)


def run_controls() -> dict[str, Any]:
    """Known-answer controls. Fault recall and false alarms stay separate."""
    def case(name: str, kind: str, rows: list[Observation], expected_verdict: str) -> dict[str, Any]:
        result = audit_observations(rows, expected_locales=["en"],
                                    generated_at="2026-12-19T02:00:00+03:00",
                                    max_source_age_seconds=86400)
        passed = result["verdict"] == expected_verdict
        return {"id": name, "kind": kind, "expected_verdict": expected_verdict,
                "verdict": result["verdict"], "passed": passed,
                "findings": len(result["findings"]), "unresolved": len(result["unresolved"]),
                "separable_denominator": result["evidence"]["separable_denominator"],
                "conservative_denominator": result["evidence"]["conservative_denominator"],
                "evidence_hash": result["evidence_hash"]}
    source = _control_row("source", 725)
    visible = _control_row("visible", "₺725.00")
    schema = _control_row("schema", 725)
    regional_sources = [source, _control_row("source", 690, region="TR-06")]
    regional_shown = [visible, schema,
                      _control_row("visible", "690 TL", region="TR-06"),
                      _control_row("schema", 690, region="TR-06")]
    variant_sources = [source, _control_row("source", 900, variant="large")]
    variant_shown = [visible, schema,
                     _control_row("visible", "900 TL", variant="large"),
                     _control_row("schema", 900, variant="large")]
    cases = [
        case("positive_clean", "positive", [source, visible, schema], "clean"),
        case("equivalence_formatting", "equivalence",
             [source, _control_row("visible", "725 TL"), schema], "clean"),
        case("equivalence_arabic_digits", "equivalence",
             [source, _control_row("visible", "٧٢٥ ₺"), schema], "clean"),
        case("regional_prices_are_legitimate", "positive",
             regional_sources + regional_shown, "clean"),
        case("variant_prices_are_legitimate", "positive",
             variant_sources + variant_shown, "clean"),
        case("negative_value", "negative",
             [source, _control_row("visible", "690 TL"), schema], "mismatch"),
        case("healthy_decoy_other_region_price", "healthy_decoy",
             regional_sources + [visible, schema,
                                 _control_row("visible", "725 TL", region="TR-06"),
                                 _control_row("schema", 690, region="TR-06")], "mismatch"),
        case("healthy_decoy_other_variant_price", "healthy_decoy",
             variant_sources + [visible, schema,
                                _control_row("visible", "725 TL", variant="large"),
                                _control_row("schema", 900, variant="large")], "mismatch"),
        case("healthy_decoy_wrong_role", "healthy_decoy",
             [source, _control_row("visible", "725 TL", price_role="member"), schema], "mismatch"),
        case("healthy_decoy_wrong_tax", "healthy_decoy",
             [source, _control_row("visible", "725 TL", tax_basis="excluded"), schema], "mismatch"),
        case("healthy_decoy_wrong_jurisdiction", "healthy_decoy",
             [source, _control_row("visible", "725 TL", jurisdiction="DE"), schema], "mismatch"),
        case("healthy_decoy_wrong_quantity", "healthy_decoy",
             [source, _control_row("visible", "725 TL", quantity_basis="per_group"), schema], "mismatch"),
        case("healthy_decoy_unavailable", "healthy_decoy",
             [source, _control_row("visible", "725 TL", availability="out_of_stock"), schema], "mismatch"),
        case("healthy_decoy_wrong_validity", "healthy_decoy",
             [source, _control_row("visible", "725 TL",
                                   valid_through="2026-12-25T00:00:00+03:00"), schema], "mismatch"),
        case("healthy_decoy_wrong_rounding", "healthy_decoy",
             [source, _control_row("visible", "725 TL", rounding_stage="checkout"), schema], "mismatch"),
        case("missing_tax_basis", "negative",
             [source, _control_row("visible", "725 TL", tax_basis=None), schema], "unresolved"),
        case("missing_selector", "negative",
             [source, _control_row("visible", "725 TL", selector=None), schema], "unresolved"),
        case("missing_regional_source", "negative",
             [source, visible, schema,
              _control_row("visible", "690 TL", region="TR-06"),
              _control_row("schema", 690, region="TR-06")], "unresolved"),
        case("stale_source", "negative",
             [_control_row("source", 725,
                           source_retrieved_at="2026-12-17T00:30:00+03:00"),
              visible, schema], "unresolved"),
        case("future_source", "negative",
             [_control_row("source", 725,
                           source_retrieved_at="2026-12-19T03:00:00+03:00"),
              visible, schema], "unresolved"),
        case("missing_provenance", "negative",
             [_control_row("source", 725, source_id=None, source_uri=None,
                           source_retrieved_at=None, source_content_hash=None),
              visible, schema], "unresolved"),
        case("bad_provenance_hash", "negative",
             [_control_row("source", 725, source_content_hash="not-a-hash"),
              visible, schema], "unresolved"),
        case("ambiguous_source_tuple", "negative",
             [source, _control_row("source", 690, source_id="other-source"),
              visible, schema], "unresolved"),
        case("healthy_decoy_scope_definition_changed", "healthy_decoy",
             [source, _control_row("visible", "725 TL", scope_definition_version="regions-v2"), schema], "mismatch"),
        case("healthy_decoy_converted_amount_basis", "healthy_decoy",
             [source, _control_row("visible", "725 TL", amount_basis="converted"), schema], "mismatch"),
        case("precedence_resolves_source", "positive",
             [source, _control_row("source", 690, source_id="old-source",
                                   source_precedence=0),
              visible, schema], "clean"),
    ]
    fault_cases = [c for c in cases if c["kind"] in {"negative", "healthy_decoy"}]
    healthy_cases = [c for c in cases if c["kind"] in {"positive", "equivalence"}]
    fault_caught = sum(c["passed"] for c in fault_cases)
    false_alarms = sum(not c["passed"] for c in healthy_cases)
    payload = {"contract_version": CONTRACT_VERSION, "checker_version": CHECKER_VERSION,
               "ground_truth": "known-answer controls; not production accuracy; not human validation",
               "cases": cases, "fault_cases": len(fault_cases), "fault_caught": fault_caught,
               "fault_recall": round(fault_caught / len(fault_cases), 4) if fault_cases else 0.0,
               "healthy_cases": len(healthy_cases), "false_alarms": false_alarms,
               "false_alarm_rate": round(false_alarms / len(healthy_cases), 4) if healthy_cases else 0.0,
               "separable_denominator": sum(c["separable_denominator"] for c in cases),
               "conservative_denominator": sum(c["conservative_denominator"] for c in cases)}
    payload["controls_hash"] = hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return payload

def markdown_report(result: dict[str, Any]) -> str:
    e = result["evidence"]
    lines = ["# PriceTruth Audit", "",
             f"Verdict: **{result['verdict']}**",
             f"Coverage: {e['checked_cells']}/{e['expected_cells']} cells "
             f"({e['coverage']:.1%}), {e['items']} items, locales {', '.join(e['locales'])}, "
             f"surfaces {', '.join(e['surfaces'])}, regions {', '.join(e['regions'])}, variants {', '.join(e['variants'])}.",
             f"Checker: `{result['checker_version']}`", f"Input hash: `{result['input_hash']}`", f"Evidence hash: `{result['evidence_hash']}`", f"Denominators: separable {e['separable_denominator']}, conservative {e['conservative_denominator']}", "", "## Findings", ""]
    if result["findings"]:
        lines += ["| Item | Locale | Surface | Kind | Expected minor | Shown minor | Currency |",
                  "|---|---|---|---|---:|---:|---|"]
        for f in result["findings"]:
            lines.append(f"| {f['item_id']} | {f['locale']} | {f['surface']} | {f['kind']} | "
                         f"{f['expected']['money']['amount_minor']} | {f['shown']['money']['amount_minor']} | "
                         f"{f['expected']['money']['currency']}->{f['shown']['money']['currency']} |")
    else:
        lines.append("No value mismatches in checked cells.")
    lines += ["", "## Unresolved evidence", ""]
    if result["unresolved"]:
        lines += [f"- `{u}`" for u in result["unresolved"]]
    else:
        lines.append("None.")
    lines += ["", "Clean is only reported at complete coverage with no unresolved evidence.", ""]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit multilingual price drift from CSV/JSON observations")
    parser.add_argument("input", type=Path)
    parser.add_argument("--json-out", type=Path)
    parser.add_argument("--md-out", type=Path)
    args = parser.parse_args()
    rows, locales, surfaces, meta = load_observations(args.input)
    result = audit_observations(
        rows, expected_locales=locales, expected_surfaces=surfaces,
        expected_regions=meta.get("expected_regions"),
        expected_variants=meta.get("expected_variants"),
        required_fields=meta.get("required_fields", CORE_REQUIRED_FIELDS),
        generated_at=meta.get("generated_at"),
        max_source_age_seconds=meta.get("max_source_age_seconds"))
    if args.json_out:
        args.json_out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.md_out:
        args.md_out.write_text(markdown_report(result), encoding="utf-8")
    print(json.dumps({"verdict": result["verdict"], "coverage": result["evidence"]["coverage"],
                      "findings": len(result["findings"]), "unresolved": len(result["unresolved"]),
                      "evidence_hash": result["evidence_hash"]}, indent=2))
    raise SystemExit(0 if result["verdict"] == "clean" else 2)


if __name__ == "__main__":
    main()

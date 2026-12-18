#!/usr/bin/env python3
"""Deterministic 80-bundle x 9-control PriceTruth evaluation matrix.

This is a controlled checker-grading fixture, not production accuracy and not
human validation. Equivalent mutants are excluded from mutation denominators.
Abstentions remain visible in conservative denominators and cost accounting.
"""
from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from dataclasses import asdict, dataclass, replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REQUIRED = (
    "amount_minor", "currency", "exponent", "tax_basis", "jurisdiction",
    "price_role", "quantity_basis", "availability", "validity", "region",
    "variant", "surface", "source_version", "observed_at",
)
CONTROLS = (
    "healthy_exact",
    "healthy_decoy",
    "equivalent_mutant",
    "amount_fault",
    "claim_context_fault",
    "availability_validity_fault",
    "missing_evidence",
    "ambiguous_parse",
    "stale_or_conflicting_source",
)
FAULT_CONTROLS = {
    "amount_fault", "claim_context_fault", "availability_validity_fault"
}
HEALTHY_CONTROLS = {"healthy_exact", "healthy_decoy"}
ABSTAIN_CONTROLS = {
    "missing_evidence", "ambiguous_parse", "stale_or_conflicting_source"
}
COSTS = {
    "false_clean": 10.0,
    "false_alarm": 3.0,
    "abstain_on_fault": 2.0,
    "abstain_on_healthy": 1.0,
    "correct": 0.0,
}


@dataclass(frozen=True)
class TupleClaim:
    amount_minor: int | None
    currency: str | None
    exponent: int | None
    tax_basis: str | None
    jurisdiction: str | None
    price_role: str | None
    quantity_basis: str | None
    availability: str | None
    validity: str | None
    region: str | None
    variant: str | None
    surface: str | None
    source_version: str | None
    observed_at: str | None
    raw: str
    parse_status: str = "ok"
    source_freshness: str = "fresh"


@dataclass(frozen=True)
class Row:
    bundle_id: str
    control: str
    expected: str
    decision: str
    outcome: str
    cost: float
    separable_included: bool
    conservative_included: bool
    equivalent_mutant: bool
    evidence_hash: str
    detail: str


def decide(expected: TupleClaim, shown: TupleClaim) -> tuple[str, str]:
    """Evidence Tuple v2 decision: unknown required evidence abstains."""
    if shown.parse_status != "ok":
        return "unresolved", f"parse_status={shown.parse_status}"
    if shown.source_freshness != "fresh":
        return "unresolved", f"source_freshness={shown.source_freshness}"
    missing = [f for f in REQUIRED if getattr(shown, f) is None]
    if missing:
        return "unresolved", "missing=" + ",".join(missing)
    differing = [
        f for f in REQUIRED if getattr(expected, f) != getattr(shown, f)
    ]
    if differing:
        return "mismatch", "differing=" + ",".join(differing)
    return "clean", "tuple_equal"


def bundles() -> list[tuple[str, TupleClaim]]:
    currencies = [
        ("TRY", 2, "tr-TR", "TR"), ("EUR", 2, "de-DE", "DE"),
        ("USD", 2, "en-US", "US"), ("AED", 2, "ar-AE", "AE"),
        ("SAR", 2, "ar-SA", "SA"), ("GBP", 2, "en-GB", "GB"),
        ("JPY", 0, "ja-JP", "JP"), ("KWD", 3, "ar-KW", "KW"),
        ("CHF", 2, "de-CH", "CH"), ("EGP", 2, "ar-EG", "EG"),
    ]
    contexts = [
        ("visible", "active", "per_person", "in_stock"),
        ("schema", "active", "per_group", "in_stock"),
        ("feed", "sale", "per_person", "preorder"),
        ("visible", "member", "per_person", "in_stock"),
        ("schema", "unit", "per_100g", "in_stock"),
        ("feed", "active", "per_night", "limited"),
        ("visible", "bundle", "per_bundle", "in_stock"),
        ("schema", "installment", "per_month", "in_stock"),
    ]
    out = []
    n = 0
    for ci, (currency, exponent, locale, jurisdiction) in enumerate(currencies):
        for xi, (surface, role, quantity, availability) in enumerate(contexts):
            n += 1
            amount = (900 + ci * 137 + xi * 89) * (10 ** exponent)
            claim = TupleClaim(
                amount_minor=amount,
                currency=currency,
                exponent=exponent,
                tax_basis="included" if (ci + xi) % 2 == 0 else "excluded",
                jurisdiction=jurisdiction,
                price_role=role,
                quantity_basis=quantity,
                availability=availability,
                validity="2026-12-19/2026-12-31+03:00",
                region=locale,
                variant=f"variant-{xi + 1}",
                surface=surface,
                source_version=f"source-v{n}",
                observed_at="2026-12-19T00:50:00+03:00",
                raw=f"{amount} {currency}",
            )
            out.append((f"bundle-{n:03d}-{locale}-{surface}-{role}", claim))
    return out


def transform(control: str, claim: TupleClaim) -> tuple[TupleClaim, str]:
    if control == "healthy_exact":
        return claim, "clean"
    if control == "healthy_decoy":
        # Same claim, different raw representation and nearby decoy numbers.
        return replace(claim, raw=f"rating 4.9; SKU 1350; {claim.raw}"), "clean"
    if control == "equivalent_mutant":
        # Representation-only change; semantics identical by construction.
        return replace(claim, raw=f"{claim.currency} {claim.amount_minor}"), "clean"
    if control == "amount_fault":
        return replace(claim, amount_minor=claim.amount_minor + 10 ** claim.exponent), "mismatch"
    if control == "claim_context_fault":
        return replace(
            claim,
            tax_basis="excluded" if claim.tax_basis == "included" else "included",
            price_role="strikethrough" if claim.price_role != "strikethrough" else "active",
        ), "mismatch"
    if control == "availability_validity_fault":
        return replace(
            claim,
            availability="out_of_stock" if claim.availability != "out_of_stock" else "in_stock",
            validity="2025-01-01/2025-01-31+03:00",
        ), "mismatch"
    if control == "missing_evidence":
        return replace(claim, tax_basis=None, quantity_basis=None), "unresolved"
    if control == "ambiguous_parse":
        return replace(claim, raw="1.250", parse_status="ambiguous"), "unresolved"
    if control == "stale_or_conflicting_source":
        return replace(claim, source_freshness="stale"), "unresolved"
    raise ValueError(control)


def outcome(control: str, expected: str, decision: str) -> tuple[str, float]:
    if decision == expected:
        if decision == "unresolved":
            return "correct_abstention", COSTS["abstain_on_healthy"]
        return "correct", COSTS["correct"]
    if expected == "mismatch" and decision == "clean":
        return "false_clean", COSTS["false_clean"]
    if expected == "clean" and decision == "mismatch":
        return "false_alarm", COSTS["false_alarm"]
    if expected == "mismatch" and decision == "unresolved":
        return "abstain_on_fault", COSTS["abstain_on_fault"]
    if expected == "clean" and decision == "unresolved":
        return "abstain_on_healthy", COSTS["abstain_on_healthy"]
    return "wrong_abstention_or_decision", COSTS["abstain_on_fault"]


def build_rows() -> list[Row]:
    rows = []
    for bundle_id, claim in bundles():
        for control in CONTROLS:
            shown, expected = transform(control, claim)
            decision, detail = decide(claim, shown)
            result, cost = outcome(control, expected, decision)
            equivalent = control == "equivalent_mutant"
            separable = (not equivalent) and decision != "unresolved"
            conservative = not equivalent
            payload = json.dumps(
                {"bundle": bundle_id, "control": control,
                 "expected": asdict(claim), "shown": asdict(shown)},
                sort_keys=True,
            ).encode()
            rows.append(Row(
                bundle_id=bundle_id,
                control=control,
                expected=expected,
                decision=decision,
                outcome=result,
                cost=cost,
                separable_included=separable,
                conservative_included=conservative,
                equivalent_mutant=equivalent,
                evidence_hash=hashlib.sha256(payload).hexdigest(),
                detail=detail,
            ))
    return rows


def ratio(num: int, den: int) -> float | None:
    return None if den == 0 else round(num / den, 6)


def metrics(rows: list[Row]) -> dict:
    by_control = Counter(r.control for r in rows)
    by_decision = Counter(r.decision for r in rows)
    by_outcome = Counter(r.outcome for r in rows)
    faults = [r for r in rows if r.control in FAULT_CONTROLS]
    healthy = [r for r in rows if r.control in HEALTHY_CONTROLS]
    equivalent = [r for r in rows if r.equivalent_mutant]
    abstentions = [r for r in rows if r.decision == "unresolved"]
    separable_faults = [r for r in faults if r.separable_included]
    conservative_faults = [r for r in faults if r.conservative_included]
    separable_healthy = [r for r in healthy if r.separable_included]
    conservative_healthy = [r for r in healthy if r.conservative_included]
    total_cost = round(sum(r.cost for r in rows), 6)
    return {
        "schema": "pricetruth-matrix-720-v1",
        "bundles": 80,
        "controls_per_bundle": 9,
        "rows": len(rows),
        "controls": list(CONTROLS),
        "rows_by_control": dict(sorted(by_control.items())),
        "decisions": dict(sorted(by_decision.items())),
        "outcomes": dict(sorted(by_outcome.items())),
        "fault_rows": len(faults),
        "healthy_rows": len(healthy),
        "equivalent_mutant_rows": len(equivalent),
        "equivalent_mutants_excluded_from_mutation_denominators": True,
        "equivalent_mutant_clean": sum(r.decision == "clean" for r in equivalent),
        "abstentions": len(abstentions),
        "coverage_decided": ratio(len(rows) - len(abstentions), len(rows)),
        "fault_recall_separable": ratio(
            sum(r.decision == "mismatch" for r in separable_faults),
            len(separable_faults),
        ),
        "fault_recall_conservative": ratio(
            sum(r.decision == "mismatch" for r in conservative_faults),
            len(conservative_faults),
        ),
        "false_clean_separable": sum(
            r.outcome == "false_clean" for r in separable_faults
        ),
        "false_clean_conservative": sum(
            r.outcome == "false_clean" for r in conservative_faults
        ),
        "false_alarm_rate_separable": ratio(
            sum(r.outcome == "false_alarm" for r in separable_healthy),
            len(separable_healthy),
        ),
        "false_alarm_rate_conservative": ratio(
            sum(r.outcome == "false_alarm" for r in conservative_healthy),
            len(conservative_healthy),
        ),
        "denominators": {
            "separable_fault": len(separable_faults),
            "conservative_fault": len(conservative_faults),
            "separable_healthy": len(separable_healthy),
            "conservative_healthy": len(conservative_healthy),
            "separable_all_non_equivalent": sum(r.separable_included for r in rows),
            "conservative_all_non_equivalent": sum(r.conservative_included for r in rows),
        },
        "cost_model": COSTS,
        "total_cost": total_cost,
        "mean_cost_per_row": round(total_cost / len(rows), 6) if rows else None,
        "abstention_sensitivity": {
            "total_cost_by_abstention_unit_cost": {
                str(unit): round(len(abstentions) * unit, 6)
                for unit in (0.5, 1.0, 2.0, 5.0)
            },
            "note": (
                "Sensitivity only; abstention rows have no separable "
                "fault/healthy label in this fixture."
            ),
            "cost_ratios": {
                "false_clean_to_abstention": COSTS["false_clean"] / COSTS["abstain_on_healthy"],
                "false_alarm_to_abstention": COSTS["false_alarm"] / COSTS["abstain_on_healthy"],
            },
        },
        "claim_limit": (
            "Controlled paired fixture only. Not production accuracy, "
            "not human validation, not evidence of market demand."
        ),
    }


def render_readme(m: dict) -> str:
    return f"""# PriceTruth 720-row paired control matrix

Generated from `metrics.json`, the single numeric source for this fixture.

- Bundles: {m['bundles']}
- Controls per bundle: {m['controls_per_bundle']}
- Rows: {m['rows']}
- Fault rows: {m['fault_rows']}
- Healthy rows: {m['healthy_rows']}
- Equivalent mutant rows: {m['equivalent_mutant_rows']} (excluded from mutation denominators)
- Abstentions: {m['abstentions']}
- Decided coverage: {m['coverage_decided']}
- Fault recall, separable denominator {m['denominators']['separable_fault']}: {m['fault_recall_separable']}
- Fault recall, conservative denominator {m['denominators']['conservative_fault']}: {m['fault_recall_conservative']}
- False-clean, separable/conservative: {m['false_clean_separable']}/{m['false_clean_conservative']}
- False-alarm rate, separable/conservative: {m['false_alarm_rate_separable']}/{m['false_alarm_rate_conservative']}
- Total modeled cost: {m['total_cost']}
- Mean modeled cost per row: {m['mean_cost_per_row']}

Controls: {', '.join(m['controls'])}.

Limit: {m['claim_limit']}
"""


def main() -> None:
    rows = build_rows()
    m = metrics(rows)
    (ROOT / "metrics.json").write_text(
        json.dumps(m, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    with (ROOT / "matrix-720.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(asdict(rows[0]).keys()))
        writer.writeheader()
        writer.writerows(asdict(r) for r in rows)
    (ROOT / "README.md").write_text(render_readme(m), encoding="utf-8")
    print(json.dumps(m, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

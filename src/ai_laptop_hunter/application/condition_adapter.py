"""Translate current analyzer assertions into Stage 3 policy inputs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ai_laptop_hunter.domain.condition_evidence import CONDITION_PARSER_VERSION
from ai_laptop_hunter.domain.deal_evaluation import Confidence

_HARD = frozenset(
    {
        "cracked_display",
        "liquid_damage",
        "no_boot",
        "no_display",
        "severe_motherboard_or_power_fault",
        "parts_only",
    }
)
_POLICY_CODES = {
    "no_boot": ("no_boot_or_no_display",),
    "no_display": ("no_boot_or_no_display",),
    "missing_charger": ("missing_charger_non_gaming", "missing_charger_gaming"),
    "weak_battery": ("weak_battery_non_gaming",),
    "cosmetic_wear": ("cosmetic_wear",),
}


@dataclass(frozen=True, slots=True)
class ConditionProjection:
    signals: tuple[str, ...] = ()
    confidence: Confidence = "low"
    source: str = "pending/unparsed"
    reason_codes: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()
    parser_version: str | None = None


def adapt_condition(value: Any) -> ConditionProjection:
    """Unknown or old analysis is not usable evidence for a current candidate."""
    if not isinstance(value, dict) or value.get("parser_version") != CONDITION_PARSER_VERSION:
        return ConditionProjection()
    raw = value.get("assertions")
    if not isinstance(raw, list):
        return ConditionProjection()
    assertions = [
        item
        for item in raw
        if isinstance(item, dict)
        and item.get("source") in {"title", "description", "ocr"}
        and item.get("polarity") in {"positive", "negative"}
        and isinstance(item.get("signal"), str)
        and isinstance(item.get("rule_id"), str)
    ]
    positive = {str(item["signal"]) for item in assertions if item["polarity"] == "positive"}
    negative = {str(item["signal"]) for item in assertions if item["polarity"] == "negative"}
    declared_conflicts = value.get("conflicts")
    declared = (
        {item for item in declared_conflicts if isinstance(item, str)}
        if isinstance(declared_conflicts, list)
        else set()
    )
    conflicts = tuple(sorted((positive & negative) | (declared & positive)))
    active = positive - set(conflicts)
    policy_signals: set[str] = set()
    for code in active:
        if code == "clean_global_claim":
            continue
        if code in _HARD:
            if any(
                item["signal"] == code
                and item["polarity"] == "positive"
                and item["source"] in {"title", "description"}
                for item in assertions
            ):
                policy_signals.update(_POLICY_CODES.get(code, (code,)))
        else:
            policy_signals.update(_POLICY_CODES.get(code, (code,)))
    direct = [item for item in assertions if item["source"] in {"title", "description"}]
    usable = any(item["signal"] not in conflicts for item in direct)
    source = "pending/unparsed"
    if assertions:
        source = "structured_conflict" if conflicts else "ocr_only"
        if direct and not conflicts:
            source = (
                "explicit_clean_seller_claim"
                if active == {"clean_global_claim"}
                else "structured_condition_claim"
            )
    return ConditionProjection(
        signals=tuple(sorted(policy_signals)),
        confidence="medium" if usable and not conflicts else "low",
        source=source,
        reason_codes=tuple(sorted(active - {"clean_global_claim"})),
        conflicts=conflicts,
        parser_version=CONDITION_PARSER_VERSION,
    )

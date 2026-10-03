"""Single pure extractor for offline datasets and future shadow/live inference."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import cast

from ai_laptop_hunter.domain.personalization import PersonalizationFeatures

# Schema v1 accepts generic machine codes only, never arbitrary condition text.
_CONDITION_CODES = frozenset(
    {
        "cracked_display",
        "liquid_damage",
        "no_boot",
        "no_display",
        "severe_motherboard_or_power_fault",
        "parts_only",
        "structural_hinge_or_case_damage",
        "missing_keyboard_key",
        "missing_charger",
        "weak_battery",
        "cosmetic_wear",
        "clean_global_claim",
    }
)
_CONDITION_SIGNALS = (
    _CONDITION_CODES
    - {"no_boot", "no_display", "missing_charger", "weak_battery", "clean_global_claim"}
) | {
    "no_boot_or_no_display",
    "missing_charger_non_gaming",
    "missing_charger_gaming",
    "weak_battery_non_gaming",
}
_COVERAGE_CODES = frozenset(
    {
        "bounded_newest_first_page",
        "search_price_window",
        "search_bounds_unknown",
    }
)
_CONFIDENCE = frozenset({"low", "medium", "high"})
_RISK = _CONFIDENCE | {"unknown"}


class InvalidPersonalizationEvidence(ValueError):
    def __init__(self, reason: str = "malformed_evidence") -> None:
        super().__init__(reason)
        self.reason = reason


def extract_personalization_features(
    evaluation: Mapping[str, object], evidence: Mapping[str, object]
) -> PersonalizationFeatures:
    """Require supported, complete frozen sections. Explicit null scalars stay missing.

    Unknown extra source fields are ignored by the allowlist. Missing required keys,
    wrong types, non-finite numbers and unrecognised machine codes exclude the row.
    No mutable repository, human annotations, identities or bands enter this API.
    """
    if evidence.get("schema_version") != "1":
        raise InvalidPersonalizationEvidence("unsupported_evidence_version")
    candidate = _mapping(evidence, "candidate")
    hardware = _mapping(candidate, "hardware")
    condition = _mapping(evidence, "condition")
    seller = _mapping(evidence, "seller")
    private_verified = candidate.get("source_scope") == "private_verified"
    if private_verified and (
        seller.get("risk") != "low"
        or seller.get("risk_source") != "private_verified"
        or any(seller.get(key) is not None for key in (
            "seller_type", "commercial_score", "commercial_confidence"
        ))
    ):
        raise InvalidPersonalizationEvidence("nonneutral_private_seller_evidence")
    market_value = _value(evidence, "market_estimate")
    market = None if market_value is None else _mapping(evidence, "market_estimate")
    if candidate.get("economic_currency_code") != "KZT" or candidate.get("price_unit") != "minor":
        raise InvalidPersonalizationEvidence("unsupported_economic_units")
    condition_confidence = _category(condition, "confidence", _CONFIDENCE, required=True)
    seller_risk = _category(seller, "risk", _RISK, required=True)
    if (
        condition_confidence != _value(evaluation, "condition_confidence")
        or seller_risk != _value(evaluation, "seller_risk")
        or _integer(candidate, "asking_price_minor") != _integer(evaluation, "asking_price_minor")
    ):
        raise InvalidPersonalizationEvidence("inconsistent_frozen_inputs")
    if any(
        _integer(market, source) != _integer(evaluation, output)
        for source, output in (
            ("quick_sale_low", "quick_sale_low_minor"),
            ("quick_sale_base", "quick_sale_base_minor"),
            ("quick_sale_high", "quick_sale_high_minor"),
        )
    ) or _category(market, "market_confidence", _CONFIDENCE) != _category(
        evaluation, "market_confidence", _CONFIDENCE
    ):
        raise InvalidPersonalizationEvidence("inconsistent_frozen_inputs")
    return PersonalizationFeatures(
        asking_price_minor=_integer(evaluation, "asking_price_minor"),
        quick_sale_low_minor=_integer(evaluation, "quick_sale_low_minor"),
        quick_sale_base_minor=_integer(evaluation, "quick_sale_base_minor"),
        quick_sale_high_minor=_integer(evaluation, "quick_sale_high_minor"),
        baseline_reserve_minor=_integer(evaluation, "baseline_reserve_minor"),
        unit_repair_reserve_minor=_integer(evaluation, "unit_repair_reserve_minor"),
        charger_accessory_reserve_minor=_integer(evaluation, "charger_accessory_reserve_minor"),
        known_extra_costs_minor=_integer(evaluation, "known_extra_costs_minor"),
        all_in_cost_minor=_integer(evaluation, "all_in_cost_minor"),
        margin_low_minor=_integer(evaluation, "margin_low_minor"),
        margin_base_minor=_integer(evaluation, "margin_base_minor"),
        margin_high_minor=_integer(evaluation, "margin_high_minor"),
        comparator_level=_category(market, "comparator_level", frozenset({"A", "B", "C", "D"})),
        physical_comparable_count=_integer(market, "physical_comparable_count"),
        effective_sample_size=_number(market, "effective_sample_size"),
        excluded_outlier_count=_integer(market, "excluded_outlier_count"),
        market_confidence=_category(evaluation, "market_confidence", _CONFIDENCE),
        q50=_integer(market, "q50"),
        q80=_integer(market, "q80"),
        price_spread_ratio=_number(market, "price_spread_ratio"),
        coverage_limited=_boolean(market, "coverage_limited"),
        coverage_reasons=None
        if market is None
        else _codes(market, "coverage_reasons", _COVERAGE_CODES),
        liquidity=_required_category(
            evaluation, "liquidity", frozenset({"fast", "normal", "slow", "unknown"})
        ),
        evidence_confidence=_category(evaluation, "evidence_confidence", _CONFIDENCE),
        condition_confidence=_required_category(evaluation, "condition_confidence", _CONFIDENCE),
        final_confidence=_category(evaluation, "final_confidence", _CONFIDENCE),
        condition_risk=_required_category(evaluation, "condition_risk", _RISK),
        seller_risk=_required_category(evaluation, "seller_risk", _RISK),
        cpu=_text(hardware, "cpu"),
        gpu=_text(hardware, "gpu"),
        gpu_kind=_category(hardware, "gpu_kind", frozenset({"integrated", "discrete"})),
        ram_gb=_integer(hardware, "ram_gb"),
        ssd_gb=_integer(hardware, "ssd_gb"),
        brand=_text(hardware, "brand"),
        family=_text(hardware, "family"),
        device_class=_text(hardware, "device_class"),
        exact_model_key=_text(hardware, "exact_model_key"),
        condition_signals=_codes(condition, "signals", _CONDITION_SIGNALS),
        condition_reason_codes=_codes(condition, "reason_codes", _CONDITION_CODES),
        condition_conflicts=_codes(condition, "conflicts", _CONDITION_CODES),
        seller_type=_category(
            seller,
            "seller_type",
            frozenset({"private", "likely_commercial", "commercial", "unknown"}),
        ),
        commercial_score=_integer(seller, "commercial_score"),
        commercial_confidence=_number(seller, "commercial_confidence"),
        city_key=_required_text(candidate, "city_key"),
        summary_evidence_quality=_category(
            candidate,
            "summary_evidence_quality",
            frozenset({"exact_summary", "partial_summary", "detail_confirmed", "ambiguous"}),
        ),
    )


def _value(source: Mapping[str, object], key: str) -> object:
    if key not in source:
        raise InvalidPersonalizationEvidence()
    return source[key]


def _mapping(source: Mapping[str, object], key: str) -> Mapping[str, object]:
    value = _value(source, key)
    if not isinstance(value, dict):
        raise InvalidPersonalizationEvidence()
    return cast(dict[str, object], value)


def _integer(source: Mapping[str, object] | None, key: str) -> int | None:
    value = None if source is None else _value(source, key)
    if value is not None and type(value) is not int:
        raise InvalidPersonalizationEvidence()
    return value


def _number(source: Mapping[str, object] | None, key: str) -> float | None:
    value = None if source is None else _value(source, key)
    if value is None:
        return None
    if type(value) not in (int, float):
        raise InvalidPersonalizationEvidence()
    try:
        number = float(cast(float, value))
    except OverflowError as error:
        raise InvalidPersonalizationEvidence() from error
    if not math.isfinite(number):
        raise InvalidPersonalizationEvidence()
    return number


def _boolean(source: Mapping[str, object] | None, key: str) -> bool | None:
    value = None if source is None else _value(source, key)
    if value is not None and type(value) is not bool:
        raise InvalidPersonalizationEvidence()
    return value


def _text(source: Mapping[str, object], key: str) -> str | None:
    value = _value(source, key)
    if value is not None and (not isinstance(value, str) or not value.strip()):
        raise InvalidPersonalizationEvidence()
    return value


def _required_text(source: Mapping[str, object], key: str) -> str:
    value = _text(source, key)
    if value is None:
        raise InvalidPersonalizationEvidence()
    return value


def _category(
    source: Mapping[str, object] | None,
    key: str,
    allowed: frozenset[str],
    *,
    required: bool = False,
) -> str | None:
    value = None if source is None else _text(source, key)
    if (value is None and required) or (value is not None and value not in allowed):
        raise InvalidPersonalizationEvidence()
    return value


def _required_category(source: Mapping[str, object], key: str, allowed: frozenset[str]) -> str:
    value = _category(source, key, allowed, required=True)
    assert value is not None
    return value


def _codes(source: Mapping[str, object], key: str, allowed: frozenset[str]) -> tuple[str, ...]:
    value = _value(source, key)
    if not isinstance(value, (list, tuple)) or any(
        not isinstance(code, str) or code not in allowed for code in value
    ):
        raise InvalidPersonalizationEvidence()
    return tuple(sorted(set(cast(list[str], value))))

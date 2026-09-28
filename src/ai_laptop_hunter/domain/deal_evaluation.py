"""Pure, policy-driven deal economics and batch decision bands."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Literal, cast

from ai_laptop_hunter.domain.deal_policy import DealPolicy
from ai_laptop_hunter.domain.hardware import HardwareCatalog, LaptopFamily
from ai_laptop_hunter.domain.market_evidence import MarketHardware
from ai_laptop_hunter.domain.quick_sale import QuickSaleEstimate
from ai_laptop_hunter.domain.sellers import SellerEligibility

Confidence = Literal["low", "medium", "high"]
Risk = Literal["low", "medium", "high", "unknown"]
Liquidity = Literal["fast", "normal", "slow", "unknown"]
DealBand = Literal["hot", "potential", "ordinary", "bad"]
_CONFIDENCE_ORDER: tuple[Confidence, ...] = ("low", "medium", "high")
_RISK_ORDER: tuple[Risk, ...] = ("unknown", "low", "medium", "high")


@dataclass(frozen=True, slots=True)
class DealCandidate:
    listing_id: str
    asking_price_minor: int | None
    quick_sale_estimate: QuickSaleEstimate | None
    hardware: MarketHardware
    seller_eligibility: SellerEligibility
    condition_confidence: Confidence
    seller_risk: Risk
    is_gaming: bool
    condition_signals: tuple[str, ...] = ()
    known_charger_cost_minor: int | None = None
    known_extra_costs_minor: int = 0


@dataclass(frozen=True, slots=True)
class DealEvaluation:
    listing_id: str
    eligible: bool
    exclusion_reason: str | None
    band: DealBand | None
    asking_price_minor: int | None
    quick_sale_low_minor: int | None
    quick_sale_base_minor: int | None
    quick_sale_high_minor: int | None
    baseline_reserve_minor: int | None
    unit_repair_reserve_minor: int | None
    charger_accessory_reserve_minor: int | None
    known_extra_costs_minor: int | None
    all_in_cost_minor: int | None
    margin_low_minor: int | None
    margin_base_minor: int | None
    margin_high_minor: int | None
    liquidity: Liquidity
    liquidity_source: str
    market_confidence: Confidence | None
    evidence_confidence: Confidence | None
    condition_confidence: Confidence
    final_confidence: Confidence | None
    condition_risk: Risk
    seller_risk: Risk
    hard_reject_reasons: tuple[str, ...]
    applied_reserve_reason_codes: tuple[str, ...]
    stronger_candidate_count: int | None
    unknown_reasons: tuple[str, ...]
    policy_schema_version: str


def evaluate_deal_batch(
    candidates: Iterable[DealCandidate], policy: DealPolicy, catalog: HardwareCatalog
) -> tuple[DealEvaluation, ...]:
    """Evaluate economics first, then count stronger alternatives across this batch."""
    inputs = tuple(candidates)
    ids = [item.listing_id for item in inputs]
    if len(ids) != len(set(ids)):
        raise ValueError("Batch candidates must have unique listing IDs")
    first_pass = tuple(_economics(item, policy, catalog) for item in inputs)
    guidance = policy.decision_policy.margin_guidance
    stronger = tuple(
        item.eligible
        and item.margin_base_minor is not None
        and item.margin_base_minor >= guidance.clearly_attractive_kzt
        and item.liquidity in {"fast", "normal"}
        and item.final_confidence in {"medium", "high"}
        for item in first_pass
    )
    total_stronger = sum(stronger)
    return tuple(
        item
        if not item.eligible
        else replace(
            item,
            stronger_candidate_count=total_stronger - int(stronger[index]),
            band=_band(item, total_stronger - int(stronger[index]), policy),
        )
        for index, item in enumerate(first_pass)
    )


def _economics(
    candidate: DealCandidate, policy: DealPolicy, catalog: HardwareCatalog
) -> DealEvaluation:
    _validate_candidate(candidate, policy)
    version = f"deal_policy.v{policy.schema_version}"
    estimate = candidate.quick_sale_estimate
    quick_sale = (
        (None, None, None)
        if estimate is None
        else (estimate.quick_sale_low, estimate.quick_sale_base, estimate.quick_sale_high)
    )
    if candidate.seller_eligibility in {
        SellerEligibility.FILTERED_BLACKLIST,
        SellerEligibility.FILTERED_COMMERCIAL,
    }:
        return DealEvaluation(
            listing_id=candidate.listing_id,
            eligible=False,
            exclusion_reason=candidate.seller_eligibility.value,
            band=None,
            asking_price_minor=candidate.asking_price_minor,
            quick_sale_low_minor=quick_sale[0],
            quick_sale_base_minor=quick_sale[1],
            quick_sale_high_minor=quick_sale[2],
            baseline_reserve_minor=None,
            unit_repair_reserve_minor=None,
            charger_accessory_reserve_minor=None,
            known_extra_costs_minor=None,
            all_in_cost_minor=None,
            margin_low_minor=None,
            margin_base_minor=None,
            margin_high_minor=None,
            liquidity="unknown",
            liquidity_source="not_evaluated",
            market_confidence=None,
            evidence_confidence=None,
            condition_confidence=candidate.condition_confidence,
            final_confidence=None,
            condition_risk="unknown",
            seller_risk=candidate.seller_risk,
            hard_reject_reasons=(),
            applied_reserve_reason_codes=(),
            stronger_candidate_count=None,
            unknown_reasons=(),
            policy_schema_version=version,
        )

    signals = set(candidate.condition_signals)
    condition = policy.condition_policy
    hard_reject = [name for name in condition.hard_reject if name in signals]
    if candidate.hardware.brand and candidate.hardware.brand.strip().casefold() in {
        brand.casefold() for brand in policy.profile.explicit_no_name_reject
    }:
        hard_reject.append("explicit_no_name_brand")
    reserve_codes: list[str] = []
    repair_units = 0
    condition_risk: Risk = "high" if hard_reject else "low"
    for name, trigger in condition.reserve_triggers.items():
        if name not in signals or name.startswith("missing_charger_"):
            continue
        if name == "weak_battery_non_gaming" and candidate.is_gaming:
            continue
        if trigger.units is None:
            continue
        repair_units += trigger.units
        reserve_codes.append(name)
        if _RISK_ORDER.index(trigger.risk) > _RISK_ORDER.index(condition_risk):
            condition_risk = cast(Risk, trigger.risk)
    costs = policy.profile.costs
    repair_reserve = min(repair_units * costs.minor_repair_unit_kzt, costs.minor_repair_cap_kzt)
    charger_reserve = 0
    if signals & {"missing_charger_non_gaming", "missing_charger_gaming"}:
        charger_code = (
            "missing_charger_gaming" if candidate.is_gaming else "missing_charger_non_gaming"
        )
        trigger = condition.reserve_triggers[charger_code]
        charger_cost = (
            candidate.known_charger_cost_minor
            if candidate.known_charger_cost_minor is not None
            else trigger.fallback_kzt
        )
        if charger_cost is None:
            raise ValueError("Charger reserve is missing from the policy")
        charger_reserve = charger_cost
        reserve_codes.append(charger_code)
        if _RISK_ORDER.index(trigger.risk) > _RISK_ORDER.index(condition_risk):
            condition_risk = cast(Risk, trigger.risk)
    family = _family(candidate.hardware, catalog)
    liquidity: Liquidity = "unknown" if family is None else cast(Liquidity, family.liquidity_prior)
    evidence_confidence = _evidence_confidence(candidate.hardware, family)
    market_confidence: Confidence | None = None if estimate is None else estimate.market_confidence
    final_confidence = (
        None
        if market_confidence is None
        else min(
            (market_confidence, evidence_confidence, candidate.condition_confidence),
            key=_CONFIDENCE_ORDER.index,
        )
    )
    baseline = costs.baseline_refurbishment_kzt
    all_in = (
        None
        if candidate.asking_price_minor is None
        else candidate.asking_price_minor
        + baseline
        + repair_reserve
        + charger_reserve
        + candidate.known_extra_costs_minor
    )
    margins = (
        (None, None, None)
        if all_in is None or estimate is None
        else (
            estimate.quick_sale_low - all_in,
            estimate.quick_sale_base - all_in,
            estimate.quick_sale_high - all_in,
        )
    )
    unknown = []
    if candidate.asking_price_minor is None:
        unknown.append("asking_price_unknown")
    if estimate is None:
        unknown.append("quick_sale_estimate_unknown")
    if family is None:
        unknown.append("liquidity_family_unknown_or_ambiguous")
    if not candidate.hardware.exact_model_key and family is None:
        unknown.append("model_or_family_unknown")
    if not candidate.hardware.cpu:
        unknown.append("cpu_unknown")
    if candidate.hardware.gpu_kind not in {"integrated", "discrete"}:
        unknown.append("gpu_state_unknown")
    if candidate.hardware.ram_gb is None or candidate.hardware.ram_gb <= 0:
        unknown.append("ram_unknown")
    if candidate.hardware.ssd_gb is None or candidate.hardware.ssd_gb <= 0:
        unknown.append("ssd_unknown")
    return DealEvaluation(
        listing_id=candidate.listing_id,
        eligible=True,
        exclusion_reason=None,
        band=None,
        asking_price_minor=candidate.asking_price_minor,
        quick_sale_low_minor=quick_sale[0],
        quick_sale_base_minor=quick_sale[1],
        quick_sale_high_minor=quick_sale[2],
        baseline_reserve_minor=baseline,
        unit_repair_reserve_minor=repair_reserve,
        charger_accessory_reserve_minor=charger_reserve,
        known_extra_costs_minor=candidate.known_extra_costs_minor,
        all_in_cost_minor=all_in,
        margin_low_minor=margins[0],
        margin_base_minor=margins[1],
        margin_high_minor=margins[2],
        liquidity=liquidity,
        liquidity_source="family_prior" if family else "unknown",
        market_confidence=market_confidence,
        evidence_confidence=evidence_confidence,
        condition_confidence=candidate.condition_confidence,
        final_confidence=final_confidence,
        condition_risk=condition_risk,
        seller_risk=candidate.seller_risk,
        hard_reject_reasons=tuple(hard_reject),
        applied_reserve_reason_codes=tuple(reserve_codes),
        stronger_candidate_count=None,
        unknown_reasons=tuple(unknown),
        policy_schema_version=version,
    )


def _family(hardware: MarketHardware, catalog: HardwareCatalog) -> LaptopFamily | None:
    if not hardware.family:
        return None
    matches = [
        item
        for item in catalog.laptop_families
        if item.family.casefold() == hardware.family.casefold()
        and (not hardware.brand or item.brand.casefold() == hardware.brand.casefold())
    ]
    return matches[0] if len(matches) == 1 else None


def _evidence_confidence(hardware: MarketHardware, family: LaptopFamily | None) -> Confidence:
    cpu = bool(hardware.cpu)
    gpu_state = hardware.gpu_kind in {"integrated", "discrete"}
    ram = hardware.ram_gb is not None and hardware.ram_gb > 0
    ssd = hardware.ssd_gb is not None and hardware.ssd_gb > 0
    if (bool(hardware.exact_model_key) or family is not None) and cpu and gpu_state and ram and ssd:
        return "high"
    if cpu and gpu_state and (ram or ssd):
        return "medium"
    return "low"


def _band(result: DealEvaluation, stronger_count: int, policy: DealPolicy) -> DealBand:
    guidance = policy.decision_policy.margin_guidance
    scarcity = policy.decision_policy.scarcity_rule
    base, low, high = result.margin_base_minor, result.margin_low_minor, result.margin_high_minor
    confident = result.final_confidence in {"medium", "high"}
    if (
        result.hard_reject_reasons
        or (high is not None and high < 0)
        or (base is not None and base <= 0 and confident)
        or (
            result.liquidity == "slow"
            and base is not None
            and base < guidance.lower_valid_profit_kzt
            and confident
        )
    ):
        return "bad"
    if (
        base is not None
        and low is not None
        and base >= guidance.hot_typical_kzt
        and low >= guidance.clearly_attractive_kzt
        and confident
        and result.condition_risk != "high"
        and result.seller_risk != "high"
        and (
            result.liquidity == "fast"
            or (
                result.liquidity == "normal"
                and base >= policy.decision_policy.hot_normal_margin_min_kzt
            )
        )
    ):
        return "hot"
    if base is not None and (
        (
            base >= guidance.clearly_attractive_kzt
            and high is not None
            and high > 0
            and result.liquidity in {"fast", "normal", "unknown"}
        )
        or (
            scarcity.lower_margin_min_kzt <= base < scarcity.lower_margin_max_exclusive_kzt
            and result.liquidity == "fast"
            and confident
            and stronger_count < scarcity.stronger_candidate_count_threshold
        )
        or (base >= guidance.hot_typical_kzt and result.final_confidence == "low")
    ):
        return "potential"
    return "ordinary"


def _validate_candidate(candidate: DealCandidate, policy: DealPolicy) -> None:
    if not candidate.listing_id:
        raise ValueError("Listing ID is required")
    for value in (
        candidate.asking_price_minor,
        candidate.known_charger_cost_minor,
        candidate.known_extra_costs_minor,
    ):
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError("Known deal costs must be non-negative integers")
    if candidate.condition_confidence not in _CONFIDENCE_ORDER or candidate.seller_risk not in (
        "low",
        "medium",
        "high",
        "unknown",
    ):
        raise ValueError("Invalid confidence or seller risk")
    if type(candidate.is_gaming) is not bool:
        raise ValueError("Gaming status must be explicit")
    if candidate.hardware.device_class and (
        (candidate.hardware.device_class == "gaming") != candidate.is_gaming
    ):
        raise ValueError("Gaming status conflicts with known device class")
    allowed = (
        set(policy.condition_policy.hard_reject)
        | set(policy.condition_policy.reserve_triggers)
        | set(policy.condition_policy.accepted_without_extra_reserve)
    )
    if set(candidate.condition_signals) - allowed:
        raise ValueError("Unknown structured condition signal")
    estimate = candidate.quick_sale_estimate
    if estimate is not None and not (
        0 <= estimate.quick_sale_low <= estimate.quick_sale_base <= estimate.quick_sale_high
    ):
        raise ValueError("Quick-sale range must be non-negative and ordered")

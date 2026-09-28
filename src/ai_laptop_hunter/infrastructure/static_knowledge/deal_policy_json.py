"""Strict JSON loader for versioned deal policy data."""

from __future__ import annotations

import re
from pathlib import Path
from types import MappingProxyType
from typing import Any

from ai_laptop_hunter.domain.deal_policy import (
    ConditionPolicy,
    CostPolicy,
    DealPolicy,
    DealProfile,
    DecisionPolicy,
    MarginGuidance,
    MarketLearningPolicy,
    PurchaseBudget,
    ReserveTrigger,
    ScarcityRule,
)
from ai_laptop_hunter.domain.errors import ConfigurationError
from ai_laptop_hunter.domain.hardware import normalized_alias
from ai_laptop_hunter.infrastructure.static_knowledge.policy_shape import POLICY_SHAPE
from ai_laptop_hunter.infrastructure.static_knowledge.validation import (
    boolean_at,
    frozen_object,
    integer_at,
    list_at,
    number_at,
    object_at,
    read_document,
    text_at,
)

_COMPARATOR_REQUIREMENTS = {
    "A": {
        "exact_model_match",
        "same_gpu_or_both_integrated",
        "cpu_tier_delta<=1",
        "ram_bucket_delta<=1",
        "ssd_bucket_delta<=1",
    },
    "B": {
        "same_product_family",
        "same_device_class",
        "gpu_tier_delta<=1_or_both_integrated",
        "cpu_tier_delta<=1",
    },
    "C": {
        "same_device_class",
        "gpu_kind_match",
        "gpu_tier_delta<=1",
        "cpu_tier_delta<=1",
        "ram_bucket_delta<=1",
        "ssd_bucket_delta<=1",
    },
    "D": {"same_device_class", "gpu_kind_match", "gpu_tier_delta<=2", "cpu_tier_delta<=2"},
}


def load_deal_policy(path: Path) -> DealPolicy:
    """Load all policy sections atomically; no free-text rules are executed here."""
    try:
        data = read_document(path, "deal policy")
        _validate_shape(data, POLICY_SHAPE, "deal_policy")
        if data["schema_version"] != "1" or data["status"] != "runtime":
            raise ValueError("unsupported deal policy schema or status")
        _validate_semantics(data)
        sections = frozen_object(data)
        return DealPolicy(
            schema_version="1",
            profile=_profile(data["profile"]),
            market_learning=_market_learning(data["market_learning"]),
            comparator_levels=MappingProxyType(
                {
                    level: tuple(item["requirements"])
                    for level, item in data["comparator_levels"].items()
                }
            ),
            condition_policy=_condition_policy(data["condition_policy"]),
            decision_policy=_decision_policy(data["decision_policy"]),
            sections=sections,
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ConfigurationError(f"Invalid deal policy: {path}: {error}") from error


def _profile(data: dict[str, Any]) -> DealProfile:
    budget = data["purchase_budget_kzt"]
    costs = data["costs_kzt"]
    resale = data["target_resale_days"]
    return DealProfile(
        purchase_budget=PurchaseBudget(
            budget["soft_min"], budget["soft_max"], budget["hard_filter"]
        ),
        default_cities=tuple(data["default_cities"]),
        optional_city_groups=tuple(tuple(group) for group in data["optional_city_groups"]),
        auto_expand_geography=data["auto_expand_geography"],
        preferred_brands_soft=tuple(data["preferred_brands_soft"]),
        explicit_no_name_reject=tuple(data["explicit_no_name_reject"]),
        excellent_resale_days_max=resale["excellent_max"],
        acceptable_resale_days_max=resale["acceptable_max"],
        costs=CostPolicy(
            baseline_refurbishment_kzt=costs["baseline_refurbishment"],
            minor_repair_unit_kzt=costs["conditional_minor_repair_unit"],
            minor_repair_cap_kzt=costs["conditional_minor_repair_cap"],
            missing_charger_non_gaming_kzt=costs["missing_charger_non_gaming_fallback"],
            missing_charger_gaming_kzt=costs["missing_charger_gaming_fallback"],
        ),
    )


def _market_learning(data: dict[str, Any]) -> MarketLearningPolicy:
    return MarketLearningPolicy(
        recency_half_life_days=data["recency_half_life_days"],
        maximum_observation_age_days=data["maximum_observation_age_days"],
        outlier_iqr_multiplier=float(data["outlier_filter"]["multiplier"]),
        medium_effective_sample_min=data["effective_sample_size"]["medium_confidence_min"],
        high_effective_sample_min=data["effective_sample_size"]["high_confidence_min"],
        high_confidence_max_spread_ratio=float(data["high_confidence_max_spread_ratio"]),
        source_weights=MappingProxyType(
            {key: float(value) for key, value in data["source_weights"].items()}
        ),
        similarity_weights=MappingProxyType(
            {key: float(value) for key, value in data["similarity_weights"].items()}
        ),
        evidence_weights=MappingProxyType(
            {key: float(value) for key, value in data["evidence_weights"].items()}
        ),
        quick_sale_quantiles=MappingProxyType(
            {key: float(value) for key, value in data["quick_sale_quantiles"].items()}
        ),
        confidence_quantiles=MappingProxyType(
            {key: float(value) for key, value in data["confidence_quantiles"].items()}
        ),
        same_city_only=data["same_city_only"],
        disappearance_proxy_enabled=data["disappearance_proxy"]["enabled"],
    )


def _condition_policy(data: dict[str, Any]) -> ConditionPolicy:
    return ConditionPolicy(
        hard_reject=tuple(data["hard_reject"]),
        reserve_triggers=MappingProxyType(
            {
                name: ReserveTrigger(
                    risk=trigger["risk"],
                    units=trigger.get("units"),
                    fallback_kzt=trigger.get("fallback_kzt"),
                    known_cost_override=trigger.get("known_cost_override", False),
                )
                for name, trigger in data["reserve_triggers"].items()
            }
        ),
        accepted_without_extra_reserve=tuple(data["accepted_without_extra_reserve"]),
    )


def _decision_policy(data: dict[str, Any]) -> DecisionPolicy:
    margin = data["margin_guidance_kzt"]
    scarcity = data["scarcity_rule"]
    normal_hot = re.fullmatch(
        r"fast OR \(normal AND margin_base>=(\d+)\)",
        data["bands"]["hot"]["liquidity_condition"],
    )
    if normal_hot is None:
        raise ValueError("decision_policy.bands.hot.liquidity_condition is unsupported")
    return DecisionPolicy(
        margin_guidance=MarginGuidance(
            hot_typical_kzt=margin["hot_typical"],
            clearly_attractive_kzt=margin["clearly_attractive"],
            lower_valid_profit_kzt=margin["lower_valid_profit"],
        ),
        scarcity_rule=ScarcityRule(
            stronger_candidate_count_threshold=scarcity["stronger_candidate_count_threshold"],
            lower_margin_min_kzt=scarcity["lower_margin_potential_range_kzt"]["min"],
            lower_margin_max_exclusive_kzt=scarcity["lower_margin_potential_range_kzt"][
                "max_exclusive"
            ],
        ),
        hot_normal_margin_min_kzt=int(normal_hot.group(1)),
    )


def _validate_shape(value: Any, shape: Any, location: str) -> None:
    if isinstance(shape, dict):
        item = object_at(value, location, set(shape))
        for key, child_shape in shape.items():
            _validate_shape(item[key], child_shape, f"{location}.{key}")
    elif isinstance(shape, list):
        for index, child in enumerate(list_at(value, location)):
            _validate_shape(child, shape[0], f"{location}[{index}]")
    elif shape == "text":
        text_at(value, location)
    elif shape == "integer":
        integer_at(value, location)
    elif shape == "number":
        number_at(value, location)
    elif shape == "boolean":
        boolean_at(value, location)
    else:
        raise ValueError(f"Unsupported policy schema at {location}")


def _distinct(values: list[str], location: str) -> None:
    aliases = [normalized_alias(value) for value in values]
    if len(aliases) != len(set(aliases)):
        raise ValueError(f"{location} has duplicate normalized values")


def _validate_semantics(data: dict[str, Any]) -> None:
    profile = data["profile"]
    budget = profile["purchase_budget_kzt"]
    if budget["soft_min"] >= budget["soft_max"] or budget["hard_filter"]:
        raise ValueError("profile.purchase_budget_kzt must be a soft increasing range")
    cities = [
        *profile["default_cities"],
        *(city for group in profile["optional_city_groups"] for city in group),
    ]
    _distinct(cities, "profile cities")
    if profile["auto_expand_geography"]:
        raise ValueError("profile.auto_expand_geography must be false")
    brands = [*profile["preferred_brands_soft"], *profile["explicit_no_name_reject"]]
    _distinct(brands, "profile brands")
    resale = profile["target_resale_days"]
    if not 0 < resale["excellent_max"] < resale["acceptable_max"]:
        raise ValueError("profile.target_resale_days must increase")
    costs = profile["costs_kzt"]
    if (
        any(value < 0 for value in costs.values())
        or costs["conditional_minor_repair_cap"] < costs["conditional_minor_repair_unit"]
    ):
        raise ValueError("profile.costs_kzt repair cap must cover one unit")
    required_true = {
        "no_invented_hardware",
        "no_invented_sale_price",
        "unknown_is_not_bad",
        "human_decision_remains_final",
        "seller_eligibility_gate_precedes_scoring",
        "no_disappearance_sale_inference",
        "same_city_market_only",
        "context_safe_hardware_and_defect_parsing",
    }
    invariants = data["invariants"]
    if (
        any(invariants[key] is not True for key in required_true)
        or invariants["self_predictions_may_train_model"] is not False
    ):
        raise ValueError("policy invariants conflict with approved safety rules")
    selection = data["collector_selection"]
    if (
        selection["open_first_n_without_ranking"]
        or selection["provisional_search_pages_per_run"] != 1
        or selection["detail_target_default"] < selection["minimum_exploration_slots"]
    ):
        raise ValueError("collector_selection conflicts with the provisional navigation envelope")
    if abs(selection["exploitation_fraction"] + selection["exploration_fraction"] - 1) > 1e-9:
        raise ValueError("collector_selection fractions must sum to one")
    market = data["market_learning"]
    if (
        not market["automatic"]
        or market["use_human_labels_for_market_price"]
        or market["confirmed_sale_inference_from_disappearance"]
        or market["disappearance_proxy"]["enabled"]
        or not market["same_city_only"]
        or market["cross_city_pooling"]
    ):
        raise ValueError("market_learning conflicts with evidence and geography safeguards")
    if market["maximum_observation_age_days"] <= market["recency_half_life_days"]:
        raise ValueError("market_learning observation age must exceed half-life")
    if market["outlier_filter"]["method"] != "iqr" or market["outlier_filter"]["multiplier"] <= 0:
        raise ValueError("market_learning outlier filter is invalid")
    if set(market["similarity_weights"]) != set(data["comparator_levels"]):
        raise ValueError("similarity weights must cover every comparator level")
    weights = [market["similarity_weights"][key] for key in ("A", "B", "C", "D")]
    if weights != sorted(weights, reverse=True) or any(weight <= 0 for weight in weights):
        raise ValueError("similarity weights must decrease and be positive")
    if (
        market["effective_sample_size"]["high_confidence_min"]
        <= market["effective_sample_size"]["medium_confidence_min"]
    ):
        raise ValueError("effective sample thresholds must increase")
    quantiles = market["quick_sale_quantiles"]
    if not 0 < quantiles["low"] < quantiles["base"] < quantiles["high"] < 1:
        raise ValueError("quick-sale quantiles must increase within zero and one")
    confidence_quantiles = market["confidence_quantiles"]
    if not 0 < confidence_quantiles["median"] < confidence_quantiles["upper"] < 1:
        raise ValueError("confidence quantiles must increase within zero and one")
    if market["high_confidence_max_spread_ratio"] <= 0:
        raise ValueError("high-confidence spread limit must be positive")
    evidence = market["evidence_weights"]
    if not (
        evidence["detail_or_ocr_confirmed_hardware"]
        > evidence["summary_exact_model_plus_cpu_gpu"]
        > evidence["summary_partial_compatible_family_hardware"]
        > evidence["ambiguous_hardware"]
        == 0
    ) or any(weight < 0 for weight in evidence.values()):
        raise ValueError("evidence weights must be non-negative and strictly ordered")
    for key, weight in market["source_weights"].items():
        if weight <= 0:
            raise ValueError(f"source_weights.{key} must be positive")
    seed_weight = data["historical_calibration_seeds"]["use_weight"]
    if (
        seed_weight != "eligible_user_closed_sold_deal"
        or seed_weight not in market["source_weights"]
    ):
        raise ValueError("historical_calibration_seeds.use_weight must reference closed deals")
    for level, item in data["comparator_levels"].items():
        _distinct(item["requirements"], f"comparator_levels.{level}.requirements")
        if set(item["requirements"]) != _COMPARATOR_REQUIREMENTS[level]:
            raise ValueError(f"comparator_levels.{level}.requirements are unsupported")
    conditions = data["condition_policy"]
    _distinct(conditions["hard_reject"], "condition_policy.hard_reject")
    _distinct(
        conditions["accepted_without_extra_reserve"],
        "condition_policy.accepted_without_extra_reserve",
    )
    if set(conditions["hard_reject"]) & set(conditions["accepted_without_extra_reserve"]):
        raise ValueError("condition policy contains contradictory condition references")
    for name, trigger in conditions["reserve_triggers"].items():
        if trigger["risk"] not in {"medium", "high"}:
            raise ValueError(f"condition_policy.reserve_triggers.{name}.risk is invalid")
        if "units" in trigger and trigger["units"] < 1:
            raise ValueError(f"condition_policy.reserve_triggers.{name}.units is invalid")
        if "known_cost_override" in trigger and not trigger["known_cost_override"]:
            raise ValueError(f"condition_policy.reserve_triggers.{name} needs known cost override")
    if (
        conditions["reserve_triggers"]["missing_charger_non_gaming"]["fallback_kzt"]
        != costs["missing_charger_non_gaming_fallback"]
        or conditions["reserve_triggers"]["missing_charger_gaming"]["fallback_kzt"]
        != costs["missing_charger_gaming_fallback"]
    ):
        raise ValueError("condition charger reserves disagree with profile costs")
    if not data["deal_economics"]["baseline_refurbishment_always_applied"]:
        raise ValueError("deal_economics must apply the baseline reserve")
    decision = data["decision_policy"]
    if decision["priority_order"] != [
        "hard_reject",
        "deal_band",
        "liquidity",
        "margin_base",
        "confidence",
        "risk",
    ]:
        raise ValueError("decision_policy.priority_order has unsupported signals")
    if set(decision["bands"]) != set(data["human_feedback"]["labels"]):
        raise ValueError("decision bands and human feedback labels disagree")
    margin = decision["margin_guidance_kzt"]
    if not 0 < margin["lower_valid_profit"] < margin["clearly_attractive"] < margin["hot_typical"]:
        raise ValueError("decision margin guidance must increase")
    scarcity = decision["scarcity_rule"]
    if (
        scarcity["lower_margin_potential_range_kzt"]["min"] != margin["lower_valid_profit"]
        or scarcity["lower_margin_potential_range_kzt"]["max_exclusive"]
        != margin["clearly_attractive"]
        or scarcity["stronger_candidate_count_threshold"] < 1
    ):
        raise ValueError("scarcity margin range disagrees with guidance")
    bands = decision["bands"]
    hot_normal = re.fullmatch(
        r"fast OR \(normal AND margin_base>=(\d+)\)", bands["hot"]["liquidity_condition"]
    )
    if hot_normal is None or int(hot_normal.group(1)) < margin["hot_typical"]:
        raise ValueError("hot normal-liquidity threshold is unsupported")
    expected_hot = {
        "no_hard_reject",
        f"margin_base>={margin['hot_typical']}",
        f"margin_low>={margin['clearly_attractive']}",
        "confidence in {medium,high}",
        "condition_risk not high",
        "seller_risk not high",
    }
    expected_potential = {
        f"margin_base>={margin['clearly_attractive']} AND margin_high>0 "
        "AND liquidity in {fast,normal,unknown}",
        f"{margin['lower_valid_profit']}<=margin_base<{margin['clearly_attractive']} "
        "AND liquidity==fast AND confidence in {medium,high} AND "
        f"stronger_candidate_count<{scarcity['stronger_candidate_count_threshold']}",
        f"margin_base>={margin['hot_typical']} AND confidence==low",
    }
    expected_bad = {
        "hard_reject",
        "margin_high<0",
        "margin_base<=0 AND confidence in {medium,high}",
        f"liquidity==slow AND margin_base<{margin['lower_valid_profit']} "
        "AND confidence in {medium,high}",
    }
    band_lists = (
        bands["hot"]["all"],
        bands["potential"]["any"],
        bands["ordinary"]["any"],
        bands["bad"]["any"],
    )
    if (
        any(len(rules) != len(set(rules)) for rules in band_lists)
        or set(bands["hot"]["all"]) != expected_hot
        or set(bands["potential"]["any"]) != expected_potential
        or bands["potential"]["requires"] != "no_hard_reject"
        or set(bands["bad"]["any"]) != expected_bad
        or set(bands["ordinary"]["any"])
        != {
            "margin_base>0 AND not hot AND not potential",
            "numeric_margin_unknown AND no_hard_reject AND not bad",
        }
        or scarcity["stronger_candidate_definition"]
        != f"margin_base>={margin['clearly_attractive']} AND liquidity in {{fast,normal}} "
        "AND confidence in {medium,high}"
    ):
        raise ValueError("decision_policy contains unsupported band rules")
    evidence_confidence = data["confidence"]["evidence"]
    if evidence_confidence != {
        "high": "model_or_family_known AND cpu_known AND gpu_state_known AND ram_known "
        "AND storage_known",
        "medium": "cpu_known AND gpu_state_known AND (ram_known OR storage_known)",
        "low": "otherwise",
    } or data["confidence"]["final"] != (
        "minimum(market_confidence, evidence_confidence, condition_confidence)"
    ):
        raise ValueError("confidence rules are unsupported")
    if (
        data["human_feedback"]["self_predictions_may_train_model"]
        or not data["human_feedback"]["activation_requires_holdout_validation"]
    ):
        raise ValueError("human feedback training safeguards are invalid")

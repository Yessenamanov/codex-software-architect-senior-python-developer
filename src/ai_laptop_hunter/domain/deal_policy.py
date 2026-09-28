"""Immutable, versioned bootstrap policy data."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from ai_laptop_hunter.domain.hardware import FrozenObject


@dataclass(frozen=True, slots=True)
class PurchaseBudget:
    soft_min_kzt: int
    soft_max_kzt: int
    hard_filter: bool


@dataclass(frozen=True, slots=True)
class CostPolicy:
    baseline_refurbishment_kzt: int
    minor_repair_unit_kzt: int
    minor_repair_cap_kzt: int
    missing_charger_non_gaming_kzt: int
    missing_charger_gaming_kzt: int


@dataclass(frozen=True, slots=True)
class DealProfile:
    purchase_budget: PurchaseBudget
    default_cities: tuple[str, ...]
    optional_city_groups: tuple[tuple[str, ...], ...]
    auto_expand_geography: bool
    preferred_brands_soft: tuple[str, ...]
    explicit_no_name_reject: tuple[str, ...]
    excellent_resale_days_max: int
    acceptable_resale_days_max: int
    costs: CostPolicy


@dataclass(frozen=True, slots=True)
class MarketLearningPolicy:
    recency_half_life_days: int
    maximum_observation_age_days: int
    outlier_iqr_multiplier: float
    medium_effective_sample_min: int
    high_effective_sample_min: int
    high_confidence_max_spread_ratio: float
    source_weights: Mapping[str, float]
    similarity_weights: Mapping[str, float]
    evidence_weights: Mapping[str, float]
    quick_sale_quantiles: Mapping[str, float]
    confidence_quantiles: Mapping[str, float]
    same_city_only: bool
    disappearance_proxy_enabled: bool


@dataclass(frozen=True, slots=True)
class ReserveTrigger:
    risk: str
    units: int | None
    fallback_kzt: int | None
    known_cost_override: bool


@dataclass(frozen=True, slots=True)
class ConditionPolicy:
    hard_reject: tuple[str, ...]
    reserve_triggers: Mapping[str, ReserveTrigger]
    accepted_without_extra_reserve: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class MarginGuidance:
    hot_typical_kzt: int
    clearly_attractive_kzt: int
    lower_valid_profit_kzt: int


@dataclass(frozen=True, slots=True)
class ScarcityRule:
    stronger_candidate_count_threshold: int
    lower_margin_min_kzt: int
    lower_margin_max_exclusive_kzt: int


@dataclass(frozen=True, slots=True)
class DecisionPolicy:
    margin_guidance: MarginGuidance
    scarcity_rule: ScarcityRule
    hot_normal_margin_min_kzt: int


@dataclass(frozen=True, slots=True)
class DealPolicy:
    schema_version: str
    profile: DealProfile
    market_learning: MarketLearningPolicy
    comparator_levels: Mapping[str, tuple[str, ...]]
    condition_policy: ConditionPolicy
    decision_policy: DecisionPolicy
    sections: FrozenObject

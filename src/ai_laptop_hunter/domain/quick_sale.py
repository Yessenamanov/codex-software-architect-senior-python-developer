"""Pure, same-city quick-sale estimates from qualified asking-price evidence."""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from ai_laptop_hunter.domain.deal_policy import DealPolicy
from ai_laptop_hunter.domain.hardware import HardwareCatalog
from ai_laptop_hunter.domain.market_evidence import (
    MarketCandidate,
    MarketComparable,
    MarketHardware,
)
from ai_laptop_hunter.domain.market_price import _exclude_iqr_outliers

ComparatorLevel = Literal["A", "B", "C", "D"]
_LEVELS: tuple[ComparatorLevel, ...] = ("A", "B", "C", "D")


@dataclass(frozen=True, slots=True)
class QuickSaleEstimate:
    quick_sale_low: int
    quick_sale_base: int
    quick_sale_high: int
    comparator_level: ComparatorLevel
    physical_comparable_count: int
    effective_sample_size: float
    excluded_outlier_count: int
    market_confidence: Literal["high", "medium", "low"]
    q50: int
    q80: int
    price_spread_ratio: float
    comparable_listing_ids: tuple[str, ...]
    level_counts: tuple[tuple[str, int], ...]
    coverage_limited: bool
    coverage_reasons: tuple[str, ...]
    exclusion_counts: tuple[tuple[str, int], ...]


@dataclass(frozen=True, slots=True)
class _WeightedComparable:
    comparable: MarketComparable
    weight: float


class QuickSaleMarketEstimator:
    """Select each listing's best matching level, then expand until Kish support is enough."""

    def __init__(self, policy: DealPolicy, catalog: HardwareCatalog) -> None:
        self._policy = policy.market_learning
        self._requirements = policy.comparator_levels
        self._catalog = catalog

    def estimate(
        self,
        candidate: MarketCandidate,
        comparables: Iterable[MarketComparable],
        *,
        as_of: datetime,
    ) -> QuickSaleEstimate | None:
        if as_of.tzinfo is None:
            raise ValueError("as_of must include a timezone")
        excluded: Counter[str] = Counter()
        newest: dict[str, MarketComparable] = {}
        for sample in comparables:
            previous = newest.get(sample.listing_id)
            if previous is None or sample.observed_at > previous.observed_at:
                newest[sample.listing_id] = sample
        assigned: dict[str, list[_WeightedComparable]] = {level: [] for level in _LEVELS}
        for sample in newest.values():
            reason = self._excluded_reason(candidate, sample, as_of)
            if reason is not None:
                excluded[reason] += 1
                continue
            level = self._best_level(candidate.hardware, sample.hardware)
            if level is None:
                excluded["hardware_mismatch_or_unknown"] += 1
                continue
            evidence_weight = self._evidence_weight(sample)
            if evidence_weight <= 0:
                excluded["insufficient_summary_evidence"] += 1
                continue
            age_days = max(0.0, (as_of - sample.observed_at).total_seconds() / 86_400)
            weight = (
                self._policy.source_weights[sample.source_kind]
                * self._policy.similarity_weights[level]
                * evidence_weight
                * 0.5 ** (age_days / self._policy.recency_half_life_days)
            )
            assigned[level].append(_WeightedComparable(sample, weight))
        pool: list[_WeightedComparable] = []
        for level in _LEVELS:
            pool.extend(assigned[level])
            filtered = self._filter_outliers(pool)
            effective = _effective_sample_size(filtered)
            if effective < self._policy.medium_effective_sample_min:
                continue
            low = _weighted_quantile(filtered, self._policy.quick_sale_quantiles["low"])
            base = _weighted_quantile(filtered, self._policy.quick_sale_quantiles["base"])
            high = _weighted_quantile(filtered, self._policy.quick_sale_quantiles["high"])
            q50 = _weighted_quantile(filtered, self._policy.confidence_quantiles["median"])
            q80 = _weighted_quantile(filtered, self._policy.confidence_quantiles["upper"])
            spread = (q80 - low) / q50
            if (
                effective >= self._policy.high_effective_sample_min
                and level in {"A", "B"}
                and spread <= self._policy.high_confidence_max_spread_ratio
            ):
                confidence: Literal["high", "medium", "low"] = "high"
            elif level in {"A", "B", "C"}:
                confidence = "medium"
            else:
                confidence = "low"
            reasons: set[str] = set()
            for item in filtered:
                sample = item.comparable
                if sample.bounded_newest_first:
                    reasons.add("bounded_newest_first_page")
                if (
                    sample.search_minimum_price_minor is not None
                    or sample.search_maximum_price_minor is not None
                ):
                    reasons.add("search_price_window")
                if not sample.search_bounds_known:
                    reasons.add("search_bounds_unknown")
            return QuickSaleEstimate(
                quick_sale_low=low,
                quick_sale_base=base,
                quick_sale_high=high,
                comparator_level=level,
                physical_comparable_count=len(filtered),
                effective_sample_size=effective,
                excluded_outlier_count=len(pool) - len(filtered),
                market_confidence=confidence,
                q50=q50,
                q80=q80,
                price_spread_ratio=spread,
                comparable_listing_ids=tuple(
                    sorted(item.comparable.listing_id for item in filtered)
                ),
                level_counts=tuple((name, len(assigned[name])) for name in _LEVELS),
                coverage_limited=bool(reasons),
                coverage_reasons=tuple(sorted(reasons)),
                exclusion_counts=tuple(sorted(excluded.items())),
            )
        return None

    def _excluded_reason(
        self, candidate: MarketCandidate, sample: MarketComparable, as_of: datetime
    ) -> str | None:
        if sample.listing_id == candidate.listing_id:
            return "candidate_itself"
        if not candidate.city_key or sample.city_key != candidate.city_key:
            return "other_or_unknown_city"
        if sample.price_minor is None or sample.price_minor <= 0:
            return "invalid_price"
        if sample.currency_code != "KZT":
            return "non_kzt"
        if sample.source_kind != "active_asking_price":
            return "unvalidated_sale_source"
        if sample.eligibility_status in {"filtered_blacklist", "filtered_commercial"}:
            return "filtered_seller"
        if sample.observed_at.tzinfo is None:
            return "invalid_observation_time"
        if (as_of - sample.observed_at).total_seconds() > (
            self._policy.maximum_observation_age_days * 86_400
        ):
            return "stale_observation"
        return None

    def _evidence_weight(self, sample: MarketComparable) -> float:
        quality = sample.evidence_quality
        hardware = sample.hardware
        gpu_evidenced = hardware.gpu is not None or hardware.gpu_kind == "integrated"
        if quality == "detail_confirmed":
            key = "detail_or_ocr_confirmed_hardware"
        elif quality == "exact_summary" and (
            hardware.exact_model_key and hardware.cpu and gpu_evidenced
        ):
            key = "summary_exact_model_plus_cpu_gpu"
        elif quality == "partial_summary" and (
            hardware.brand and hardware.family and hardware.cpu and gpu_evidenced
        ):
            key = "summary_partial_compatible_family_hardware"
        else:
            key = "ambiguous_hardware"
        return self._policy.evidence_weights[key]

    def _best_level(
        self, candidate: MarketHardware, comparable: MarketHardware
    ) -> ComparatorLevel | None:
        candidate_gpu = self._catalog.gpu_for(candidate.gpu) if candidate.gpu else None
        comparable_gpu = self._catalog.gpu_for(comparable.gpu) if comparable.gpu else None
        if candidate.gpu_kind != comparable.gpu_kind or candidate.gpu_kind not in {
            "integrated",
            "discrete",
        }:
            return None
        if candidate.gpu is None and candidate.gpu_kind != "integrated":
            return None
        if comparable.gpu is None and comparable.gpu_kind != "integrated":
            return None
        if candidate.gpu is not None and (
            candidate_gpu is None or candidate_gpu.kind != candidate.gpu_kind
        ):
            return None
        if comparable.gpu is not None and (
            comparable_gpu is None or comparable_gpu.kind != comparable.gpu_kind
        ):
            return None
        for level in _LEVELS:
            if all(
                self._requirement_met(rule, candidate, comparable)
                for rule in self._requirements[level]
            ):
                return level
        return None

    def _requirement_met(
        self, rule: str, candidate: MarketHardware, comparable: MarketHardware
    ) -> bool:
        if rule == "exact_model_match":
            return bool(
                candidate.exact_model_key
                and candidate.exact_model_key == comparable.exact_model_key
            )
        if rule == "same_gpu_or_both_integrated":
            return candidate.gpu_kind == comparable.gpu_kind == "integrated" or bool(
                candidate.gpu and candidate.gpu == comparable.gpu
            )
        if rule == "same_product_family":
            return bool(
                candidate.brand
                and candidate.family
                and candidate.brand.casefold() == (comparable.brand or "").casefold()
                and candidate.family.casefold() == (comparable.family or "").casefold()
            )
        if rule == "same_device_class":
            return bool(
                candidate.device_class and candidate.device_class == comparable.device_class
            )
        if rule == "gpu_kind_match":
            return bool(candidate.gpu_kind and candidate.gpu_kind == comparable.gpu_kind)
        if "<=" not in rule:
            raise ValueError(f"Unsupported comparator requirement: {rule}")
        dimension, limit_text = rule.split("<=", 1)
        if limit_text.endswith("_or_both_integrated"):
            if candidate.gpu_kind == comparable.gpu_kind == "integrated":
                return True
            limit_text = limit_text.removesuffix("_or_both_integrated")
        limit = int(limit_text)
        if dimension == "cpu_tier_delta":
            first = self._catalog.cpu_for(candidate.cpu) if candidate.cpu else None
            second = self._catalog.cpu_for(comparable.cpu) if comparable.cpu else None
            return (
                first is not None
                and second is not None
                and abs(first.comparison_tier - second.comparison_tier) <= limit
            )
        if dimension == "gpu_tier_delta":
            first_gpu = self._catalog.gpu_for(candidate.gpu) if candidate.gpu else None
            second_gpu = self._catalog.gpu_for(comparable.gpu) if comparable.gpu else None
            return (
                first_gpu is not None
                and second_gpu is not None
                and abs(first_gpu.comparison_tier - second_gpu.comparison_tier) <= limit
            )
        if dimension in {"ram_bucket_delta", "ssd_bucket_delta"}:
            first_capacity = candidate.ram_gb if dimension.startswith("ram") else candidate.ssd_gb
            second_capacity = (
                comparable.ram_gb if dimension.startswith("ram") else comparable.ssd_gb
            )
            if first_capacity is None or second_capacity is None:
                return False
            buckets = (
                self._catalog.ram_buckets_gb
                if dimension.startswith("ram")
                else self._catalog.ssd_buckets_gb
            )
            return (
                abs(_bucket(first_capacity, buckets) - _bucket(second_capacity, buckets)) <= limit
            )
        raise ValueError(f"Unsupported comparator requirement: {rule}")

    def _filter_outliers(self, pool: list[_WeightedComparable]) -> tuple[_WeightedComparable, ...]:
        prices = tuple(item.comparable.price_minor for item in pool)
        # Eligibility above guarantees non-null, positive prices.
        valid_prices = tuple(price for price in prices if price is not None)
        retained_prices = set(
            _exclude_iqr_outliers(valid_prices, self._policy.outlier_iqr_multiplier)
        )
        return tuple(item for item in pool if item.comparable.price_minor in retained_prices)


def _bucket(capacity: int, buckets: tuple[int, ...]) -> int:
    return max(0, bisect_right(buckets, capacity) - 1)


def _effective_sample_size(samples: tuple[_WeightedComparable, ...]) -> float:
    total = sum(item.weight for item in samples)
    squared = sum(item.weight**2 for item in samples)
    return total**2 / squared if squared else 0.0


def _weighted_quantile(samples: tuple[_WeightedComparable, ...], quantile: float) -> int:
    ordered = sorted(
        samples, key=lambda item: (item.comparable.price_minor or 0, item.comparable.listing_id)
    )
    target = quantile * sum(item.weight for item in ordered)
    cumulative = 0.0
    for item in ordered:
        cumulative += item.weight
        if cumulative >= target:
            assert item.comparable.price_minor is not None
            return item.comparable.price_minor
    assert ordered and ordered[-1].comparable.price_minor is not None
    return ordered[-1].comparable.price_minor

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from ai_laptop_hunter.domain.hardware import CpuModel, GpuModel, HardwareCatalog
from ai_laptop_hunter.domain.market_evidence import (
    EvidenceQuality,
    MarketCandidate,
    MarketComparable,
    MarketHardware,
)
from ai_laptop_hunter.domain.quick_sale import QuickSaleMarketEstimator
from ai_laptop_hunter.infrastructure.static_knowledge.deal_policy_json import load_deal_policy

NOW = datetime(2026, 9, 28, tzinfo=UTC)
ROOT = Path(__file__).parents[1]


def _catalog() -> HardwareCatalog:
    cpus = tuple(
        CpuModel(name, "intel", "test", "U", "mainstream", tier, ())
        for name, tier in (("CPU 5", 5), ("CPU 6", 6), ("CPU 7", 7))
    )
    gpus = tuple(
        GpuModel(name, "nvidia", "discrete", tier, (), False)
        for name, tier in (("GPU 4", 4), ("GPU 5", 5), ("GPU 6", 6))
    ) + (GpuModel("iGPU", "intel", "integrated", 1, (), False),)
    return HardwareCatalog("1", cpus, gpus, (), (4, 8, 16, 32), (128, 256, 512, 1024), {})


def _estimator() -> QuickSaleMarketEstimator:
    return QuickSaleMarketEstimator(
        load_deal_policy(ROOT / "resources" / "deal_policy.v1.json"), _catalog()
    )


def _hardware(**changes: Any) -> MarketHardware:
    base = MarketHardware(
        cpu="CPU 5",
        gpu="GPU 4",
        gpu_kind="discrete",
        ram_gb=16,
        ssd_gb=512,
        brand="Brand",
        family="Family",
        device_class="gaming",
        exact_model_key="model-1",
    )
    return replace(base, **changes)


def _candidate(**changes: Any) -> MarketCandidate:
    return MarketCandidate("target", "экибастуз", _hardware(**changes))


def _sample(
    listing_id: str,
    price: int = 100_000,
    *,
    hardware: MarketHardware | None = None,
    observed_at: datetime = NOW,
    evidence_quality: EvidenceQuality = "exact_summary",
    **changes: Any,
) -> MarketComparable:
    base = MarketComparable(
        listing_id=listing_id,
        city_key="экибастуз",
        price_minor=price,
        currency_code="KZT",
        observed_at=observed_at,
        hardware=hardware or _hardware(),
        evidence_quality=evidence_quality,
    )
    return replace(base, **changes)


@pytest.mark.parametrize(
    "hardware,quality,expected",
    [
        (_hardware(), "exact_summary", "A"),
        (_hardware(exact_model_key="model-2"), "partial_summary", "B"),
        (_hardware(family="Other", exact_model_key=None, gpu="GPU 5"), "partial_summary", "C"),
        (
            _hardware(family="Other", exact_model_key=None, gpu="GPU 6", cpu="CPU 7"),
            "partial_summary",
            "D",
        ),
    ],
)
def test_comparator_levels_expand_to_first_supported_level(
    hardware: MarketHardware, quality: EvidenceQuality, expected: str
) -> None:
    samples = tuple(
        _sample(f"other-{index}", hardware=hardware, evidence_quality=quality) for index in range(4)
    )
    estimate = _estimator().estimate(_candidate(), samples, as_of=NOW)

    assert estimate is not None
    assert estimate.comparator_level == expected
    assert estimate.physical_comparable_count == 4
    assert estimate.market_confidence == ("low" if expected == "D" else "medium")


@pytest.mark.parametrize(
    "comparable_hardware,quality,expected",
    [
        (_hardware(gpu=None, gpu_kind="integrated"), "exact_summary", "A"),
        (
            _hardware(gpu=None, gpu_kind="integrated", exact_model_key="other"),
            "partial_summary",
            "B",
        ),
    ],
)
def test_explicit_integrated_only_evidence_matches_a_or_b_without_canonical_igpu(
    comparable_hardware: MarketHardware, quality: EvidenceQuality, expected: str
) -> None:
    candidate = _candidate(gpu=None, gpu_kind="integrated")
    samples = tuple(
        _sample(f"integrated-{index}", hardware=comparable_hardware, evidence_quality=quality)
        for index in range(4)
    )

    estimate = _estimator().estimate(candidate, samples, as_of=NOW)

    assert estimate is not None
    assert estimate.comparator_level == expected
    assert estimate.physical_comparable_count == 4


def test_integrated_only_c_and_d_still_require_catalog_gpu_tiers() -> None:
    candidate = _candidate(gpu=None, gpu_kind="integrated")
    hardware = _hardware(gpu=None, gpu_kind="integrated", family="Other", exact_model_key=None)
    samples = tuple(
        _sample(f"broad-{index}", hardware=hardware, evidence_quality="detail_confirmed")
        for index in range(4)
    )

    assert _estimator().estimate(candidate, samples, as_of=NOW) is None


@pytest.mark.parametrize(
    "candidate_gpu,sample_gpu,sample_kind",
    [
        (None, "GPU 4", "discrete"),
        ("GPU 4", None, "discrete"),
        ("GPU 4", "unknown GPU", "discrete"),
        ("GPU 4", "iGPU", "discrete"),
    ],
)
def test_discrete_comparisons_require_matching_catalog_gpu_evidence(
    candidate_gpu: str | None, sample_gpu: str | None, sample_kind: str
) -> None:
    candidate = _candidate(gpu=candidate_gpu)
    hardware = _hardware(gpu=sample_gpu, gpu_kind=sample_kind)
    samples = tuple(
        _sample(f"discrete-{index}", hardware=hardware, evidence_quality="detail_confirmed")
        for index in range(4)
    )

    assert _estimator().estimate(candidate, samples, as_of=NOW) is None


def test_each_listing_has_one_best_level_and_one_weight() -> None:
    samples = (_sample("best"),) + tuple(
        _sample(
            f"family-{index}",
            hardware=_hardware(exact_model_key="different"),
            evidence_quality="partial_summary",
        )
        for index in range(4)
    )
    estimate = _estimator().estimate(_candidate(), samples, as_of=NOW)

    assert estimate is not None
    assert estimate.comparator_level == "B"
    assert estimate.level_counts == (("A", 1), ("B", 4), ("C", 0), ("D", 0))
    assert estimate.physical_comparable_count == 5
    assert len(estimate.comparable_listing_ids) == len(set(estimate.comparable_listing_ids))


def test_filters_city_identity_price_currency_age_seller_gpu_and_seed_source() -> None:
    eligible = tuple(_sample(f"valid-{index}") for index in range(4))
    excluded = (
        _sample("target"),
        _sample("astana", city_key="астана"),
        _sample("pavlodar", city_key="павлодар"),
        _sample("aksu", city_key="аксу"),
        _sample("almaty", city_key="алматы"),
        _sample("no-price", price_minor=None),
        _sample("zero-price", price_minor=0),
        _sample("usd", currency_code="USD"),
        _sample("stale", observed_at=NOW - timedelta(days=181)),
        _sample("blacklisted", eligibility_status="filtered_blacklist"),
        _sample("commercial", eligibility_status="filtered_commercial"),
        _sample("integrated", hardware=_hardware(gpu="iGPU", gpu_kind="integrated")),
        _sample("ambiguous", evidence_quality="ambiguous"),
        _sample("seed", source_kind="eligible_user_closed_sold_deal"),
    )
    estimate = _estimator().estimate(_candidate(), eligible + excluded, as_of=NOW)

    assert estimate is not None
    assert estimate.comparable_listing_ids == tuple(f"valid-{index}" for index in range(4))
    assert dict(estimate.exclusion_counts)["other_or_unknown_city"] == 4
    assert dict(estimate.exclusion_counts)["filtered_seller"] == 2


def test_duplicate_current_listing_never_adds_a_second_weight() -> None:
    samples = tuple(_sample(f"valid-{index}") for index in range(3))
    repeated = _sample("valid-0", 120_000, observed_at=NOW + timedelta(minutes=1))
    assert _estimator().estimate(_candidate(), samples + (repeated,), as_of=NOW) is None


def test_iqr_outlier_excluded_before_weighting_and_quantiles_are_empirical() -> None:
    samples = tuple(
        _sample(f"valid-{index}", price)
        for index, price in enumerate((100_000, 101_000, 102_000, 103_000, 900_000))
    )
    estimate = _estimator().estimate(_candidate(), samples, as_of=NOW)

    assert estimate is not None
    assert estimate.excluded_outlier_count == 1
    assert estimate.physical_comparable_count == 4
    assert (estimate.quick_sale_low, estimate.quick_sale_base, estimate.quick_sale_high) == (
        100_000,
        101_000,
        101_000,
    )


def test_recency_decay_is_deterministic_from_as_of_and_old_evidence_expires() -> None:
    samples = tuple(_sample(f"new-{index}") for index in range(3)) + tuple(
        _sample(f"old-{index}", observed_at=NOW - timedelta(days=45)) for index in range(2)
    )
    estimate = _estimator().estimate(_candidate(), samples, as_of=NOW)
    repeated = _estimator().estimate(_candidate(), samples, as_of=NOW)

    assert estimate == repeated
    assert estimate is not None
    assert estimate.effective_sample_size == pytest.approx((4.0**2) / 3.5)
    assert _estimator().estimate(_candidate(), samples, as_of=NOW + timedelta(days=181)) is None


def test_less_than_four_effective_samples_stays_unknown() -> None:
    samples = tuple(_sample(f"valid-{index}") for index in range(3))
    assert _estimator().estimate(_candidate(), samples, as_of=NOW) is None


def test_minimum_effective_sample_is_read_from_runtime_policy() -> None:
    policy = load_deal_policy(ROOT / "resources" / "deal_policy.v1.json")
    stricter = replace(
        policy,
        market_learning=replace(policy.market_learning, medium_effective_sample_min=5),
    )
    samples = tuple(_sample(f"valid-{index}") for index in range(4))

    assert QuickSaleMarketEstimator(stricter, _catalog()).estimate(
        _candidate(), samples, as_of=NOW
    ) is None


def test_detail_confirmed_synthetic_evidence_outweighs_summary_evidence() -> None:
    samples = tuple(_sample(f"summary-{index}", 100_000) for index in range(4)) + tuple(
        _sample(f"detail-{index}", 200_000, evidence_quality="detail_confirmed")
        for index in range(4)
    )
    estimate = _estimator().estimate(_candidate(), samples, as_of=NOW)

    assert estimate is not None
    assert estimate.q50 == 200_000
    assert estimate.effective_sample_size < estimate.physical_comparable_count


def test_weighted_empirical_quick_sale_quantiles_follow_cumulative_weight() -> None:
    samples = tuple(_sample(f"summary-{index}", 100_000) for index in range(2)) + tuple(
        _sample(f"detail-{index}", 200_000, evidence_quality="detail_confirmed")
        for index in range(4)
    )

    estimate = _estimator().estimate(_candidate(), samples, as_of=NOW)

    assert estimate is not None
    assert estimate.effective_sample_size >= 4
    assert (estimate.quick_sale_low, estimate.quick_sale_base, estimate.quick_sale_high) == (
        100_000,
        200_000,
        200_000,
    )


def test_narrow_a_pool_can_be_high_confidence_and_reports_bounded_coverage() -> None:
    samples = tuple(
        _sample(
            f"valid-{index}",
            100_000 + index * 1_000,
            bounded_newest_first=True,
            search_minimum_price_minor=50_000,
            search_maximum_price_minor=200_000,
        )
        for index in range(8)
    )
    estimate = _estimator().estimate(_candidate(), samples, as_of=NOW)

    assert estimate is not None
    assert estimate.market_confidence == "high"
    assert estimate.coverage_limited is True
    assert estimate.coverage_reasons == ("bounded_newest_first_page", "search_price_window")

from dataclasses import replace
from pathlib import Path
from typing import Literal

import pytest

from ai_laptop_hunter.domain.deal_policy import DealPolicy
from ai_laptop_hunter.domain.market_evidence import MarketHardware
from ai_laptop_hunter.domain.quick_sale import ComparatorLevel, QuickSaleEstimate
from ai_laptop_hunter.domain.summary_pre_rank import SummaryPreRankCandidate, SummaryPreRanker
from ai_laptop_hunter.infrastructure.static_knowledge.deal_policy_json import load_deal_policy

ROOT = Path(__file__).parents[1]


@pytest.fixture
def policy() -> DealPolicy:
    return load_deal_policy(ROOT / "resources" / "deal_policy.v1.json")


def _candidate(
    listing_id: str,
    *,
    asking: int = 80_000,
    low: int = 110_000,
    base: int = 120_000,
    confidence: Literal["high", "medium", "low"] = "medium",
    level: ComparatorLevel = "A",
    brand: str = "Dell",
) -> SummaryPreRankCandidate:
    estimate = QuickSaleEstimate(
        quick_sale_low=low, quick_sale_base=base, quick_sale_high=base,
        comparator_level=level, physical_comparable_count=8, effective_sample_size=8,
        excluded_outlier_count=0, market_confidence=confidence, q50=base, q80=base,
        price_spread_ratio=0.1, comparable_listing_ids=(), level_counts=(),
        coverage_limited=True, coverage_reasons=("bounded_newest_first_page",),
        exclusion_counts=(),
    )
    return SummaryPreRankCandidate(
        listing_id, asking,
        MarketHardware(
            cpu="Intel Core i5-1135G7", gpu="Intel Iris Xe", gpu_kind="integrated",
            ram_gb=16, ssd_gb=512, brand=brand, family="Latitude", device_class="business",
        ),
        "partial_summary", estimate,
    )


def _unknown(listing_id: str) -> SummaryPreRankCandidate:
    return replace(_candidate(listing_id), estimate=None, evidence_quality="ambiguous")


def test_strong_economics_and_low_margin_precede_base_margin(policy: DealPolicy) -> None:
    candidates = (
        _candidate("weak", asking=100_000),
        _candidate("strong", asking=70_000),
        _candidate("high-base", low=109_000, base=200_000),
        _candidate("high-low", low=111_000, base=112_000),
    )
    assert SummaryPreRanker(policy).select(candidates, max_detail_pages=4) == (
        "strong", "high-low", "high-base", "weak"
    )


def test_base_margin_breaks_equal_low_margin(policy: DealPolicy) -> None:
    assert SummaryPreRanker(policy).select(
        (_candidate("first"), _candidate("higher-base", base=130_000)), max_detail_pages=2
    ) == ("higher-base", "first")


def test_confidence_comparator_brand_and_discovery_ties(policy: DealPolicy) -> None:
    candidates = (
        _candidate("low-A", confidence="low"),
        _candidate("medium-A"),
        _candidate("high-D", confidence="high", level="D"),
        _candidate("high-C", confidence="high", level="C"),
        _candidate("high-B", confidence="high", level="B"),
        _candidate("other", confidence="high", brand="Other"),
        _candidate("acer", confidence="high", brand="Acer"),
        _candidate("hp", confidence="high", brand="HP"),
        _candidate("asus", confidence="high", brand="Asus"),
        _candidate("lenovo", confidence="high", brand="Lenovo"),
        _candidate("dell-first", confidence="high", brand="dElL"),
        _candidate("dell-second", confidence="high"),
    )
    # Budget < 5 has no exploration; each suffix also checks the next tie key.
    ranker = SummaryPreRanker(policy)
    expected = (
        "dell-first", "dell-second", "lenovo", "asus", "hp", "acer", "other",
        "high-B", "high-C", "high-D", "medium-A", "low-A",
    )
    remaining: tuple[SummaryPreRankCandidate, ...] = candidates
    for listing_id in expected:
        assert ranker.select(remaining, max_detail_pages=1) == (listing_id,)
        remaining = tuple(item for item in remaining if item.listing_id != listing_id)
    assert ranker.select(candidates, max_detail_pages=4) == expected[:4]


@pytest.mark.parametrize("budget", [0, 1, 4, 5, 6, 7, 8, 9, 10, 11, 20])
def test_budget_split_reserves_exploration_and_caps_plan(policy: DealPolicy, budget: int) -> None:
    known = tuple(_candidate(f"known-{index}", asking=60_000 + index) for index in range(22))
    unknown = (_unknown("unknown-first"), _unknown("unknown-second"))
    candidates = unknown[:1] + known + unknown[1:]
    slots = 2 if budget >= 10 else int(budget >= 5)
    plan = SummaryPreRanker(policy).select(candidates, max_detail_pages=budget)
    assert plan == tuple(item.listing_id for item in known[:budget - slots]) + (
        "unknown-first", "unknown-second"
    )[:slots]
    assert len(plan) == budget
    assert len(set(plan)) == budget
    assert SummaryPreRanker(policy).select(candidates, max_detail_pages=budget) == plan


def test_ten_candidates_produce_eight_exploit_then_two_explore(policy: DealPolicy) -> None:
    known = tuple(_candidate(f"known-{index}") for index in range(8))
    plan = SummaryPreRanker(policy).select(
        (_unknown("unknown-first"),) + known + (_unknown("unknown-second"),),
        max_detail_pages=10,
    )
    assert plan == tuple(item.listing_id for item in known) + ("unknown-first", "unknown-second")


def test_exploration_prefers_unknown_then_incomplete_then_remaining(policy: DealPolicy) -> None:
    exploit = tuple(_candidate(f"exploit-{index}", asking=50_000) for index in range(8))
    complete = _candidate("complete")
    incomplete = replace(_candidate("incomplete"), hardware=MarketHardware(brand="Dell"))
    ambiguous = replace(_candidate("ambiguous"), evidence_quality="ambiguous")
    unknown = _unknown("unknown")
    ranker = SummaryPreRanker(policy)
    assert ranker.select(
        exploit + (complete, incomplete, ambiguous, unknown), max_detail_pages=10
    )[-2:] == ("unknown", "incomplete")
    assert ranker.select(
        exploit + (complete, ambiguous, incomplete), max_detail_pages=10
    )[-2:] == ("ambiguous", "incomplete")
    assert ranker.select(exploit + (complete,), max_detail_pages=10)[-1:] == ("complete",)


@pytest.mark.parametrize("kind", ["all-known", "all-unknown", "few"])
def test_short_pools_backfill_without_duplicates(policy: DealPolicy, kind: str) -> None:
    candidates = tuple(_candidate(f"listing-{index}") for index in range(12))
    if kind == "all-unknown":
        candidates = tuple(replace(item, estimate=None) for item in candidates)
    elif kind == "few":
        candidates = candidates[:3]
    plan = SummaryPreRanker(policy).select(candidates + candidates, max_detail_pages=10)
    assert plan == tuple(item.listing_id for item in candidates[:10])
    assert len(plan) == len(set(plan)) == min(10, len(candidates))


def test_missing_price_is_conservative_and_unknown_is_not_bad(policy: DealPolicy) -> None:
    missing_price = replace(_candidate("missing-price"), asking_price_minor=None)
    negative_margin = _candidate("negative-margin", asking=200_000)
    ranker = SummaryPreRanker(policy)
    assert ranker.select(
        (_unknown("unknown"), missing_price, negative_margin), max_detail_pages=3
    ) == ("negative-margin", "unknown", "missing-price")
    exploit = tuple(_candidate(f"exploit-{index}") for index in range(4))
    assert ranker.select(exploit + (missing_price,), max_detail_pages=5)[-1] == "missing-price"


@pytest.mark.parametrize("budget", [4, 10])
@pytest.mark.parametrize("unusable_kind", ["unknown-price", "no-estimate"])
def test_unusable_candidate_cannot_take_reserved_exploit_slot(
    policy: DealPolicy, budget: int, unusable_kind: str
) -> None:
    unusable = replace(_candidate("unusable", confidence="high"), asking_price_minor=None)
    if unusable_kind == "no-estimate":
        unusable = replace(unusable, asking_price_minor=80_000, estimate=None)
    assert not unusable.usable_estimate
    usable = tuple(_candidate(f"usable-{index}", asking=100_000 + index) for index in range(12))
    plan = SummaryPreRanker(policy).select((unusable,) + usable, max_detail_pages=budget)
    if budget == 10:
        assert plan == tuple(item.listing_id for item in usable[:8]) + (
            "unusable", "usable-8"
        )
    else:
        assert plan == tuple(item.listing_id for item in usable[:4])


def test_exploit_shortfall_backfills_by_exploration_discovery_order(policy: DealPolicy) -> None:
    first_unknown = replace(_unknown("first-unknown"), hardware=MarketHardware(brand="Other"))
    early_missing_price = replace(
        _candidate("early-missing-price", confidence="low", level="D", brand="Other"),
        asking_price_minor=None,
    )
    late_missing_price = replace(
        _candidate("late-missing-price", confidence="high", level="A", brand="Dell"),
        asking_price_minor=None,
    )
    late_unknown = _unknown("late-unknown")
    usable = tuple(_candidate(f"usable-{index}", asking=100_000 - index) for index in range(6))
    candidates = (
        first_unknown, usable[0], early_missing_price, *usable[1:],
        late_missing_price, late_unknown,
    )
    plan = SummaryPreRanker(policy).select(candidates + candidates, max_detail_pages=10)
    assert plan == tuple(item.listing_id for item in reversed(usable)) + (
        "first-unknown", "early-missing-price", "late-missing-price", "late-unknown"
    )
    assert len(plan) == len(set(plan)) == 10


def test_unknown_price_shares_exploration_category_zero_with_no_estimate(
    policy: DealPolicy,
) -> None:
    missing_price = replace(_candidate("missing-price", brand="Other"), asking_price_minor=None)
    no_estimate = _unknown("no-estimate")
    usable = tuple(_candidate(f"usable-{index}") for index in range(8))
    assert SummaryPreRanker(policy).select(
        (missing_price, no_estimate) + usable, max_detail_pages=10
    ) == tuple(item.listing_id for item in usable) + ("missing-price", "no-estimate")


def test_brand_order_comes_from_policy(policy: DealPolicy) -> None:
    custom = replace(
        policy, profile=replace(policy.profile, preferred_brands_soft=("Acer", "Dell"))
    )
    assert SummaryPreRanker(custom).select(
        (_candidate("dell"), _candidate("acer", brand="Acer")), max_detail_pages=1
    ) == ("acer",)


def test_negative_budget_is_rejected(policy: DealPolicy) -> None:
    with pytest.raises(ValueError, match="negative"):
        SummaryPreRanker(policy).select((), max_detail_pages=-1)

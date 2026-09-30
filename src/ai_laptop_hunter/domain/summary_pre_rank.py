"""Pure summary selection; preliminary economics never become final deal truth."""

from __future__ import annotations

from dataclasses import dataclass

from ai_laptop_hunter.domain.deal_policy import DealPolicy
from ai_laptop_hunter.domain.market_evidence import EvidenceQuality, MarketHardware
from ai_laptop_hunter.domain.quick_sale import QuickSaleEstimate


@dataclass(frozen=True, slots=True)
class SummaryPreRankCandidate:
    listing_id: str
    asking_price_minor: int | None
    hardware: MarketHardware
    evidence_quality: EvidenceQuality
    estimate: QuickSaleEstimate | None

    @property
    def usable_estimate(self) -> bool:
        return (
            self.estimate is not None
            and self.asking_price_minor is not None
            and self.asking_price_minor > 0
        )

    @property
    def incomplete_hardware(self) -> bool:
        hardware = self.hardware
        return self.evidence_quality == "ambiguous" or not (
            hardware.cpu
            and hardware.gpu_kind in {"integrated", "discrete"}
            and (hardware.gpu or hardware.gpu_kind == "integrated")
            and hardware.ram_gb
            and hardware.ssd_gb
            and hardware.brand
            and hardware.family
            and hardware.device_class
        )


class SummaryPreRanker:
    """Select exploit first, then explore the remainder in stable discovery order."""

    def __init__(self, policy: DealPolicy) -> None:
        self._baseline = policy.profile.costs.baseline_refurbishment_kzt
        self._brands = tuple(brand.casefold() for brand in policy.profile.preferred_brands_soft)

    def select(
        self, candidates: tuple[SummaryPreRankCandidate, ...], *, max_detail_pages: int
    ) -> tuple[str, ...]:
        if max_detail_pages < 0:
            raise ValueError("Detail budget cannot be negative")
        # Keep the first observation of an ID, including its original discovery position.
        unique: dict[str, SummaryPreRankCandidate] = {}
        for item in candidates:
            unique.setdefault(item.listing_id, item)
        exploration_slots = 2 if max_detail_pages >= 10 else int(max_detail_pages >= 5)
        exploit_slots = max_detail_pages - exploration_slots
        discovered = tuple(enumerate(unique.values()))
        ordered = sorted(
            (pair for pair in discovered if pair[1].usable_estimate),
            key=lambda pair: self._exploit_key(pair[1], pair[0]),
        )
        selected = ordered[:exploit_slots]
        selected_ids = {item.listing_id for _, item in selected}
        remaining = sorted(
            (pair for pair in discovered if pair[1].listing_id not in selected_ids),
            key=lambda pair: (self._exploration_category(pair[1]), pair[0]),
        )
        # Exploration's final category is any remaining candidate, so it also backfills.
        selected.extend(remaining[: max_detail_pages - len(selected)])
        return tuple(item.listing_id for _, item in selected)

    def _exploit_key(
        self, item: SummaryPreRankCandidate, discovery_order: int
    ) -> tuple[int, int, int, int, int, int]:
        estimate = item.estimate
        assert estimate is not None
        assert item.asking_price_minor is not None
        margin_low = estimate.quick_sale_low - item.asking_price_minor - self._baseline
        margin_base = estimate.quick_sale_base - item.asking_price_minor - self._baseline
        brand = (item.hardware.brand or "").casefold()
        brand_order = self._brands.index(brand) if brand in self._brands else len(self._brands)
        return (
            -margin_low,
            -margin_base,
            {"high": 0, "medium": 1, "low": 2}.get(estimate.market_confidence, 3),
            {"A": 0, "B": 1, "C": 2, "D": 3}.get(estimate.comparator_level, 4),
            brand_order,
            discovery_order,
        )

    @staticmethod
    def _exploration_category(item: SummaryPreRankCandidate) -> int:
        if not item.usable_estimate:
            return 0
        return 1 if item.incomplete_hardware else 2

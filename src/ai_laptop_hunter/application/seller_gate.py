"""Gate expensive listing work behind a persisted seller-eligibility decision."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from ai_laptop_hunter.application.seller_intelligence import (
    SellerIntelligenceService,
    SellerListingInput,
)
from ai_laptop_hunter.domain.sellers import SellerDecision, SellerEligibility


@dataclass(frozen=True, slots=True)
class SellerGateMetrics:
    listings_discovered: int
    listings_filtered_by_blacklist: int
    listings_filtered_as_commercial: int
    images_not_downloaded_due_to_filter: int
    ocr_jobs_avoided: int
    analysis_jobs_avoided: int


class SellerProcessingGate:
    """Run the supplied expensive pipeline only for seller-eligible listings."""

    def __init__(self, intelligence: SellerIntelligenceService) -> None:
        self._intelligence = intelligence
        self._metrics = SellerGateMetrics(0, 0, 0, 0, 0, 0)

    @property
    def metrics(self) -> SellerGateMetrics:
        return self._metrics

    def process(
        self,
        listing: SellerListingInput,
        observed_at: datetime,
        expensive_pipeline: Callable[[], None],
    ) -> SellerDecision:
        decision = self._intelligence.evaluate(listing, observed_at)
        if decision.eligibility in {
            SellerEligibility.FILTERED_BLACKLIST,
            SellerEligibility.FILTERED_COMMERCIAL,
        }:
            self._metrics = SellerGateMetrics(
                self._metrics.listings_discovered + 1,
                self._metrics.listings_filtered_by_blacklist
                + int(decision.eligibility is SellerEligibility.FILTERED_BLACKLIST),
                self._metrics.listings_filtered_as_commercial
                + int(decision.eligibility is SellerEligibility.FILTERED_COMMERCIAL),
                self._metrics.images_not_downloaded_due_to_filter + 1,
                self._metrics.ocr_jobs_avoided + 1,
                self._metrics.analysis_jobs_avoided + 1,
            )
            return decision
        self._metrics = SellerGateMetrics(
            self._metrics.listings_discovered + 1,
            self._metrics.listings_filtered_by_blacklist,
            self._metrics.listings_filtered_as_commercial,
            self._metrics.images_not_downloaded_due_to_filter,
            self._metrics.ocr_jobs_avoided,
            self._metrics.analysis_jobs_avoided,
        )
        expensive_pipeline()
        return decision

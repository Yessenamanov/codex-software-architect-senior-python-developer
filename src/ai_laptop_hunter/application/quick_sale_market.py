"""Read the current same-city summary projection for a pure quick-sale estimate."""

from __future__ import annotations

from datetime import datetime

from ai_laptop_hunter.domain.quick_sale import QuickSaleEstimate, QuickSaleMarketEstimator
from ai_laptop_hunter.infrastructure.repositories.market_summaries import (
    SQLiteMarketSummaryRepository,
)


class EstimateQuickSaleForListing:
    def __init__(
        self, repository: SQLiteMarketSummaryRepository, estimator: QuickSaleMarketEstimator
    ) -> None:
        self._repository = repository
        self._estimator = estimator

    def execute(self, listing_id: str, *, as_of: datetime) -> QuickSaleEstimate | None:
        candidate = self._repository.candidate(listing_id)
        if candidate is None:
            return None
        return self._estimator.estimate(
            candidate,
            self._repository.comparables_in_city(candidate.city_key),
            as_of=as_of,
        )

"""Read summary evidence once per city and build an ephemeral ranked detail plan."""

from __future__ import annotations

from datetime import datetime

from ai_laptop_hunter.domain.geography import normalize_city
from ai_laptop_hunter.domain.listings import ListingSummary
from ai_laptop_hunter.domain.market_evidence import MarketCandidate, MarketHardware
from ai_laptop_hunter.domain.money import parse_olx_kzt_price
from ai_laptop_hunter.domain.quick_sale import QuickSaleMarketEstimator
from ai_laptop_hunter.domain.summary_pre_rank import SummaryPreRankCandidate, SummaryPreRanker
from ai_laptop_hunter.infrastructure.repositories.market_summaries import (
    SQLiteMarketSummaryRepository,
)


class PlanSummaryDetails:
    def __init__(
        self,
        repository: SQLiteMarketSummaryRepository,
        estimator: QuickSaleMarketEstimator,
        ranker: SummaryPreRanker,
    ) -> None:
        self._repository = repository
        self._estimator = estimator
        self._ranker = ranker

    def execute(
        self,
        summaries: tuple[ListingSummary, ...],
        *,
        max_detail_pages: int,
        as_of: datetime,
    ) -> tuple[str, ...]:
        pools = {
            city: self._repository.comparables_in_city(city)
            for city in sorted({normalize_city(item.location_date_text) for item in summaries})
        }
        evidence = {item.listing_id: item for pool in pools.values() for item in pool}
        candidates: list[SummaryPreRankCandidate] = []
        for summary in summaries:
            source = evidence.get(summary.source_id)
            hardware = MarketHardware() if source is None else source.hardware
            estimate = None
            if source is not None:
                estimate = self._estimator.estimate(
                    MarketCandidate(source.listing_id, source.city_key, hardware),
                    pools[source.city_key],
                    as_of=as_of,
                )
            price = parse_olx_kzt_price(summary.price_text)
            candidates.append(SummaryPreRankCandidate(
                listing_id=summary.source_id,
                asking_price_minor=None if price is None else price.minor_amount,
                hardware=hardware,
                evidence_quality="ambiguous" if source is None else source.evidence_quality,
                estimate=estimate,
            ))
        return self._ranker.select(tuple(candidates), max_detail_pages=max_detail_pages)

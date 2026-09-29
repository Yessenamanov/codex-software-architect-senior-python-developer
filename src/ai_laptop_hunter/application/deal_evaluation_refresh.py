"""Assemble only current structured evidence and persist deterministic deal batches."""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from ai_laptop_hunter.domain.deal_evaluation import (
    DealCandidate,
    DealEvaluation,
    evaluate_deal_batch,
)
from ai_laptop_hunter.domain.geography import normalize_city
from ai_laptop_hunter.domain.quick_sale import QuickSaleEstimate, QuickSaleMarketEstimator
from ai_laptop_hunter.domain.sellers import SellerEligibility
from ai_laptop_hunter.infrastructure.repositories.deal_evaluations import (
    EvaluationInput,
    EvaluationVersion,
    SQLiteDealEvaluationRepository,
)
from ai_laptop_hunter.infrastructure.repositories.market_summaries import (
    SQLiteMarketSummaryRepository,
)
from ai_laptop_hunter.infrastructure.static_knowledge.deal_policy_json import load_deal_policy
from ai_laptop_hunter.infrastructure.static_knowledge.hardware_json import load_hardware_catalog

LOGGER = logging.getLogger(__name__)
EVALUATOR_VERSION = "stage4a.1.0.0"


class RefreshDealEvaluations:
    def __init__(
        self,
        evaluations: SQLiteDealEvaluationRepository,
        market: SQLiteMarketSummaryRepository,
        policy_path: Path,
        catalog_path: Path,
    ) -> None:
        self._evaluations = evaluations
        self._market = market
        self._policy_path = policy_path
        self._catalog_path = catalog_path

    def execute(self, *, enabled_cities: tuple[str, ...], as_of: datetime) -> bool:
        if as_of.tzinfo is None:
            raise ValueError("Evaluation time must include a timezone")
        cities = tuple(
            sorted({normalize_city(city) for city in enabled_cities if normalize_city(city)})
        )
        policy_bytes = self._policy_path.read_bytes()
        catalog_bytes = self._catalog_path.read_bytes()
        policy = load_deal_policy(self._policy_path)
        catalog = load_hardware_catalog(self._catalog_path)
        if (
            policy_bytes != self._policy_path.read_bytes()
            or catalog_bytes != self._catalog_path.read_bytes()
        ):
            raise ValueError("Policy or catalog changed while loading")
        version = EvaluationVersion(
            EVALUATOR_VERSION,
            policy.schema_version,
            hashlib.sha256(policy_bytes).hexdigest(),
            catalog.schema_version,
            hashlib.sha256(catalog_bytes).hexdigest(),
        )
        inputs = self._evaluations.current_inputs(cities)
        estimator = QuickSaleMarketEstimator(policy, catalog)
        comparable_pools = {
            city: self._market.comparables_in_city(city)
            for city in sorted({item.city_key for item in inputs})
        }
        accepted: list[tuple[EvaluationInput, DealCandidate]] = []
        failed_ids: list[str] = []
        fingerprints: list[dict[str, object]] = []
        for source in inputs:
            try:
                eligibility = SellerEligibility(source.eligibility_status)
                estimate: QuickSaleEstimate | None = None
                if eligibility not in {
                    SellerEligibility.FILTERED_BLACKLIST,
                    SellerEligibility.FILTERED_COMMERCIAL,
                }:
                    estimate = estimator.estimate(
                        source.market_candidate, comparable_pools[source.city_key], as_of=as_of
                    )
                candidate = DealCandidate(
                    listing_id=source.listing_id,
                    asking_price_minor=source.asking_price_minor,
                    quick_sale_estimate=estimate,
                    hardware=source.hardware,
                    seller_eligibility=eligibility,
                    condition_confidence="low",
                    seller_risk="unknown",
                    is_gaming=None,
                    condition_signals=(),
                    known_charger_cost_minor=None,
                    known_extra_costs_minor=0,
                )
                # Validate per listing before the batch pass so one bad record cannot abort it.
                evaluate_deal_batch((candidate,), policy, catalog)
            except Exception as error:
                LOGGER.warning("Deal evaluation input skipped for %s: %s", source.listing_id, error)
                failed_ids.append(source.listing_id)
                continue
            accepted.append((source, candidate))
            fingerprints.append(_candidate_fingerprint(source, estimate))
        results: tuple[DealEvaluation, ...] = evaluate_deal_batch(
            (candidate for _, candidate in accepted), policy, catalog
        )
        payload = {
            "version": asdict(version),
            "scope": {"mode": "enabled_cities" if cities else "all_known_cities", "cities": cities},
            "candidates": fingerprints,
            "failed_listing_ids": failed_ids,
        }
        digest = hashlib.sha256(
            json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode(
                "utf-8"
            )
        ).hexdigest()
        return self._evaluations.append_batch(
            evaluated_at=as_of.astimezone(UTC),
            enabled_cities=cities,
            input_sha256=digest,
            version=version,
            rows=tuple(
                (source, result) for (source, _), result in zip(accepted, results, strict=True)
            ),
        )


def _candidate_fingerprint(
    source: EvaluationInput, estimate: QuickSaleEstimate | None
) -> dict[str, object]:
    market: dict[str, object] | None = None
    if estimate is not None:
        market = {
            "low": estimate.quick_sale_low,
            "base": estimate.quick_sale_base,
            "high": estimate.quick_sale_high,
            "confidence": estimate.market_confidence,
            "comparable_ids": estimate.comparable_listing_ids,
            "coverage_limited": estimate.coverage_limited,
            "coverage_reasons": estimate.coverage_reasons,
        }
    return {
        "listing_id": source.listing_id,
        "city": source.city_key,
        "asking_price_minor": source.asking_price_minor,
        "hardware": asdict(source.hardware),
        "eligibility": source.eligibility_status,
        "market": market,
        "condition_source": "unparsed",
    }

"""Assemble only current structured evidence and persist deterministic deal batches."""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ai_laptop_hunter.application.analysis_persistence import ANALYZER_VERSION
from ai_laptop_hunter.application.condition_adapter import ConditionProjection, adapt_condition
from ai_laptop_hunter.application.seller_risk import SellerRiskProjection, adapt_seller_risk
from ai_laptop_hunter.domain.deal_evaluation import (
    DealCandidate,
    DealEvaluation,
    evaluate_deal_batch,
)
from ai_laptop_hunter.domain.deal_policy import DealPolicy
from ai_laptop_hunter.domain.geography import normalize_city
from ai_laptop_hunter.domain.hardware import HardwareCatalog
from ai_laptop_hunter.domain.owner_policy import (
    OWNER_POLICY_HARD_REJECT_CODE,
    OwnerPolicyResult,
    evaluate_owner_policy,
)
from ai_laptop_hunter.domain.quick_sale import QuickSaleEstimate, QuickSaleMarketEstimator
from ai_laptop_hunter.domain.sellers import SellerEligibility
from ai_laptop_hunter.infrastructure.repositories.deal_evaluations import (
    EvaluationInput,
    EvaluationVersion,
    SQLiteDealEvaluationRepository,
)
from ai_laptop_hunter.infrastructure.repositories.evaluation_currentness import (
    EVALUATION_EVIDENCE_SCHEMA_VERSION,
)
from ai_laptop_hunter.infrastructure.repositories.market_summaries import (
    SQLiteMarketSummaryRepository,
    market_pool_fingerprint,
)
from ai_laptop_hunter.infrastructure.static_knowledge.deal_policy_json import load_deal_policy
from ai_laptop_hunter.infrastructure.static_knowledge.hardware_json import load_hardware_catalog

LOGGER = logging.getLogger(__name__)
EVALUATOR_VERSION = "private-source.1.0.0"


class RefreshDealEvaluations:
    def __init__(
        self,
        evaluations: SQLiteDealEvaluationRepository,
        market: SQLiteMarketSummaryRepository,
        policy_path: Path,
        catalog_path: Path,
        seller_confidence_threshold: float | None = None,
    ) -> None:
        self._evaluations = evaluations
        self._market = market
        self._policy_path = policy_path
        self._catalog_path = catalog_path
        self._seller_confidence_threshold = seller_confidence_threshold

    def reconcile_notifications(self, as_of: datetime) -> bool:
        """Recover missing Hot intents even when the evaluation fingerprint is unchanged."""
        return self._evaluations.reconcile_hot_notifications(as_of)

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
        accepted: list[
            tuple[
                EvaluationInput,
                DealCandidate,
                ConditionProjection,
                SellerRiskProjection,
                OwnerPolicyResult,
            ]
        ] = []
        market_fingerprints = {
            city: market_pool_fingerprint(pool) for city, pool in comparable_pools.items()
        }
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
                condition = _current_condition(source)
                seller = _current_seller_risk(source, self._seller_confidence_threshold)
                candidate = DealCandidate(
                    listing_id=source.listing_id,
                    asking_price_minor=source.asking_price_minor,
                    quick_sale_estimate=estimate,
                    hardware=source.hardware,
                    seller_eligibility=eligibility,
                    condition_confidence=condition.confidence,
                    seller_risk=seller.risk,
                    is_gaming=None,
                    condition_signals=condition.signals,
                    known_charger_cost_minor=None,
                    known_extra_costs_minor=0,
                )
                # Validate per listing before the batch pass so one bad record cannot abort it.
                evaluate_deal_batch((candidate,), policy, catalog)
                owner_policy = evaluate_owner_policy(source.hardware, catalog)
            except Exception as error:
                LOGGER.warning("Deal evaluation input skipped for %s: %s", source.listing_id, error)
                failed_ids.append(source.listing_id)
                continue
            accepted.append((source, candidate, condition, seller, owner_policy))
        results = _evaluate_candidate_batch(
            tuple(candidate for _, candidate, _, _, _ in accepted),
            {
                source.listing_id: owner_policy
                for source, _, _, _, owner_policy in accepted
            },
            policy,
            catalog,
        )
        rows: list[tuple[EvaluationInput, DealEvaluation, dict[str, object]]] = []
        for (source, candidate, condition, seller, owner_policy), result in zip(
            accepted, results, strict=True
        ):
            evidence = _evaluation_evidence(
                source, candidate, condition, seller, self._seller_confidence_threshold,
                market_fingerprints[source.city_key],
            )
            provenance: dict[str, object] = {
                "condition_source": condition.source,
                "condition_analyzer_version": source.condition_analyzer_version,
                "condition_parser_version": condition.parser_version,
                "condition_reason_codes": condition.reason_codes,
                "condition_conflicts": condition.conflicts,
                "seller_risk_source": seller.source,
                "seller_type": seller.seller_type,
                "seller_commercial_score": seller.commercial_score,
                "seller_commercial_confidence": seller.commercial_confidence,
                "evaluation_evidence": evidence,
                "owner_policy": asdict(owner_policy),
                "training_evidence_v2": _training_evidence_v2(
                    source, candidate, result, evidence, owner_policy, catalog, version
                ),
            }
            rows.append((source, result, provenance))
            fingerprints.append(
                {"listing_id": source.listing_id, "provenance": _fingerprint_value(provenance)}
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
            rows=tuple(rows),
        )


def _evaluate_candidate_batch(
    candidates: tuple[DealCandidate, ...],
    owner_policies: dict[str, OwnerPolicyResult],
    policy: DealPolicy,
    catalog: HardwareCatalog,
) -> tuple[DealEvaluation, ...]:
    """Keep owner rejects out of scarcity counts while retaining their economics."""
    if len({candidate.listing_id for candidate in candidates}) != len(candidates):
        raise ValueError("Batch candidates must have unique listing IDs")
    rejected_ids = {
        listing_id
        for listing_id, result in owner_policies.items()
        if result.result == "rejected"
    }
    normal = tuple(
        candidate for candidate in candidates if candidate.listing_id not in rejected_ids
    )
    rejected = tuple(
        candidate for candidate in candidates if candidate.listing_id in rejected_ids
    )
    results_by_id = {
        result.listing_id: result
        for result in (
            *(evaluate_deal_batch(normal, policy, catalog) if normal else ()),
            *(evaluate_deal_batch(rejected, policy, catalog) if rejected else ()),
        )
    }
    for candidate in rejected:
        result = results_by_id[candidate.listing_id]
        results_by_id[candidate.listing_id] = replace(
            result,
            band="bad",
            stronger_candidate_count=None,
            hard_reject_reasons=(*result.hard_reject_reasons, OWNER_POLICY_HARD_REJECT_CODE),
        )
    return tuple(results_by_id[candidate.listing_id] for candidate in candidates)


def _evaluation_evidence(
    source: EvaluationInput,
    candidate: DealCandidate,
    condition: ConditionProjection,
    seller: SellerRiskProjection,
    seller_confidence_threshold: float | None,
    market_dependency_sha256: str,
) -> dict[str, object]:
    """Freeze the actual inputs; never reconstruct features from mutable rows on a click."""
    return {
        "schema_version": EVALUATION_EVIDENCE_SCHEMA_VERSION,
        "candidate": {
            "listing_id": candidate.listing_id,
            "city_key": source.city_key,
            "asking_price_minor": candidate.asking_price_minor,
            "currency_code": source.currency_code,
            "economic_currency_code": "KZT",
            "price_unit": "minor",
            "hardware": asdict(candidate.hardware),
            "eligibility_status": candidate.seller_eligibility.value,
            "snapshot_id": source.snapshot_id,
            "market_run_id": source.market_run_id,
            "market_dependency_sha256": market_dependency_sha256,
            "is_gaming": candidate.is_gaming,
            "known_charger_cost_minor": candidate.known_charger_cost_minor,
            "known_extra_costs_minor": candidate.known_extra_costs_minor,
            "summary_parser_version": source.summary_parser_version,
            "summary_catalog_version": source.summary_catalog_version,
            "summary_knowledge_version": source.summary_knowledge_version,
            "summary_evidence_quality": source.summary_evidence_quality,
            "summary_title_sha256": source.summary_title_sha256,
            "source_scope": source.source_scope,
        },
        "condition": {
            "signals": candidate.condition_signals,
            "confidence": candidate.condition_confidence,
            "source": condition.source,
            "analyzer_version": source.condition_analyzer_version,
            "source_sha256": (
                None
                if source.condition_evidence_json is None
                else hashlib.sha256(source.condition_evidence_json.encode("utf-8")).hexdigest()
            ),
            "parser_version": condition.parser_version,
            "reason_codes": condition.reason_codes,
            "conflicts": condition.conflicts,
        },
        "seller": {
            "risk": candidate.seller_risk,
            "risk_source": seller.source,
            "seller_type": seller.seller_type,
            "commercial_score": seller.commercial_score,
            "commercial_confidence": seller.commercial_confidence,
            "confidence_threshold": (
                None if source.source_scope == "private_verified" else seller_confidence_threshold
            ),
        },
        "market_estimate": (
            None if candidate.quick_sale_estimate is None else asdict(candidate.quick_sale_estimate)
        ),
    }


def _training_evidence_v2(
    source: EvaluationInput,
    candidate: DealCandidate,
    result: DealEvaluation,
    evaluation_evidence: dict[str, object],
    owner_policy: OwnerPolicyResult,
    catalog: HardwareCatalog,
    version: EvaluationVersion,
) -> dict[str, object]:
    """Create a self-contained, decision-time evidence contract for future human learning."""
    hardware = candidate.hardware
    cpu = catalog.cpu_for(hardware.cpu) if hardware.cpu is not None else None
    gpu = catalog.gpu_for(hardware.gpu) if hardware.gpu is not None else None
    family = next(
        (
            item
            for item in catalog.laptop_families
            if item.brand.casefold() == (hardware.brand or "").casefold()
            and item.family.casefold() == (hardware.family or "").casefold()
        ),
        None,
    )
    condition = evaluation_evidence.get("condition")
    condition_parser_version = (
        condition.get("parser_version") if isinstance(condition, dict) else None
    )
    return {
        "schema_version": "2",
        "identity": {
            "listing_id": source.listing_id,
            "snapshot_id": source.snapshot_id,
            "source_scope": source.source_scope,
            "city_key": source.city_key,
            "currency_code": source.currency_code,
            "asking_price_minor": candidate.asking_price_minor,
            "title_sha256": source.summary_title_sha256,
            "parser_version": source.summary_parser_version,
            "source_evidence_quality": source.summary_evidence_quality,
        },
        "hardware": {
            "manufacturer": hardware.brand,
            "displayed_model": None,
            "family": hardware.family,
            "exact_model_key": hardware.exact_model_key,
            "device_class": hardware.device_class,
            "cpu_raw": None,
            "cpu_normalized": hardware.cpu,
            "cpu_catalog": None if cpu is None else asdict(cpu),
            "gpu_raw": {
                "integrated": None,
                "discrete": None,
            },
            "gpu_normalized": hardware.gpu,
            "gpu_kind": hardware.gpu_kind,
            "gpu_catalog": None if gpu is None else asdict(gpu),
            "ram_gb": hardware.ram_gb,
            "ssd_gb": hardware.ssd_gb,
            "year_or_generation": None,
            "family_catalog": None if family is None else asdict(family),
            "catalog_version": version.hardware_catalog_schema_version,
            "catalog_sha256": version.hardware_catalog_sha256,
        },
        "evaluation_evidence": evaluation_evidence,
        "economics": {
            key: getattr(result, key)
            for key in (
                "asking_price_minor", "quick_sale_low_minor", "quick_sale_base_minor",
                "quick_sale_high_minor", "baseline_reserve_minor", "unit_repair_reserve_minor",
                "charger_accessory_reserve_minor", "known_extra_costs_minor", "all_in_cost_minor",
                "margin_low_minor", "margin_base_minor", "margin_high_minor", "liquidity",
                "liquidity_source", "market_confidence", "evidence_confidence",
                "condition_confidence", "final_confidence", "condition_risk", "seller_risk",
                "is_gaming", "hard_reject_reasons", "applied_reserve_reason_codes",
                "unknown_reasons",
            )
        },
        "owner_policy": asdict(owner_policy),
        "versions": {
            "evaluator_version": version.evaluator_version,
            "policy_schema_version": version.policy_schema_version,
            "policy_sha256": version.policy_sha256,
            "hardware_catalog_schema_version": version.hardware_catalog_schema_version,
            "hardware_catalog_sha256": version.hardware_catalog_sha256,
            "condition_analyzer_version": source.condition_analyzer_version,
            "condition_parser_version": condition_parser_version,
            "summary_parser_version": source.summary_parser_version,
            "summary_catalog_version": source.summary_catalog_version,
            "summary_knowledge_version": source.summary_knowledge_version,
            "schema_version": "2",
        },
    }


def _fingerprint_value(value: Any) -> Any:
    """Ignore floating arithmetic noise from uniform recency-weight decay, not evidence changes.

    Persist original aggregate values; only hash floats at a stable precision. Evaluation
    wall-clock time is not input identity; observation recency is in the market dependency.
    Collection run IDs remain audit provenance only. Time-induced
    sample exclusion/estimate changes still affect the fingerprint through semantic evidence.
    """
    if isinstance(value, float):
        return round(value, 12)
    if isinstance(value, dict):
        return {
            key: _fingerprint_value(item)
            for key, item in value.items()
            if key != "market_run_id"
        }
    if isinstance(value, (tuple, list)):
        return [_fingerprint_value(item) for item in value]
    return value


def _current_condition(source: EvaluationInput) -> ConditionProjection:
    if source.condition_analyzer_version != ANALYZER_VERSION or not source.condition_evidence_json:
        return ConditionProjection()
    try:
        payload = json.loads(source.condition_evidence_json)
    except (TypeError, ValueError):
        return ConditionProjection()
    return adapt_condition(payload.get("condition_evidence") if isinstance(payload, dict) else None)


def _current_seller_risk(source: EvaluationInput, threshold: float | None) -> SellerRiskProjection:
    if source.source_scope == "private_verified":
        return SellerRiskProjection("low", "private_verified", None, None, None)
    if threshold is None:
        return SellerRiskProjection(
            "unknown",
            "threshold_unavailable",
            source.seller_type,
            source.seller_commercial_score,
            source.seller_commercial_confidence,
        )
    return adapt_seller_risk(
        eligibility=source.eligibility_status,
        seller_type=source.seller_type,
        score=source.seller_commercial_score,
        confidence=source.seller_commercial_confidence,
        confidence_threshold=threshold,
    )

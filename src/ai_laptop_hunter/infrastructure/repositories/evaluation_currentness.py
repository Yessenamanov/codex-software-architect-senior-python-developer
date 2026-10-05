"""Shared semantic-currentness check for frozen deal evaluations."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import TypeGuard, cast

from ai_laptop_hunter.infrastructure.repositories.market_summaries import (
    SQLiteMarketSummaryRepository,
)
from ai_laptop_hunter.infrastructure.repositories.private_scope import (
    PRIVATE_SELLER_ALLOWED_SQL,
    PRIVATE_SELLER_ELIGIBILITY_SQL,
)

EVALUATION_EVIDENCE_SCHEMA_VERSION = "1"


def _is_string_keyed_object(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict) and all(isinstance(key, str) for key in value)

CURRENT_SOURCE_JOINS = """
    LEFT JOIN (
        WITH city_fingerprints AS MATERIALIZED (
            SELECT cities.city_key, cf_market_semantic_sha256(cities.city_key) AS sha256
            FROM (SELECT DISTINCT city_key FROM market_summaries
                  WHERE source_scope = 'private_verified') AS cities
        )
        SELECT city_key, sha256 FROM city_fingerprints
    ) AS current_market ON current_market.city_key = m.city_key
    LEFT JOIN listing_snapshots AS snapshot
      ON snapshot.id = a.current_snapshot_id
      AND snapshot.listing_id = a.listing_id
    LEFT JOIN sellers AS s ON s.internal_id = a.seller_id
    LEFT JOIN analysis_runs AS r ON r.id = (
        SELECT MAX(id) FROM analysis_runs WHERE snapshot_id = snapshot.id
    )
"""

CURRENT_SOURCE_COLUMNS = f"""
    e.id = (SELECT MAX(id) FROM deal_evaluations WHERE listing_id = a.listing_id)
      AND e.snapshot_id = snapshot.id
      AND m.source_scope = 'private_verified'
      AND {PRIVATE_SELLER_ALLOWED_SQL}
      AND a.title IS snapshot.title
      AND a.description IS snapshot.description
      AND a.current_price_minor IS snapshot.price_minor
      AND a.currency_code IS snapshot.currency_code,
    json_object(
        'snapshot_id', e.snapshot_id,
        'eligibility_status', {PRIVATE_SELLER_ELIGIBILITY_SQL},
        'source_scope', m.source_scope,
        'city_key', m.city_key, 'currency_code', m.currency_code,
        'asking_price_minor', CASE WHEN m.currency_code = 'KZT' THEN m.asking_price_minor END,
        'hardware', json_object(
            'cpu', m.cpu, 'gpu', m.gpu, 'gpu_kind', m.gpu_kind,
            'ram_gb', m.ram_gb, 'ssd_gb', m.ssd_gb, 'brand', m.brand,
            'family', m.family, 'device_class', m.device_class, 'exact_model_key', m.exact_model_key
        ),
        'summary_parser_version', m.parser_version,
        'summary_catalog_version', m.catalog_version,
        'summary_knowledge_version', m.knowledge_version,
        'summary_evidence_quality', m.evidence_quality,
        'summary_title_sha256', m.title_sha256,
        'market_dependency_sha256', current_market.sha256
    ),
    s.seller_type, s.commercial_score, s.commercial_confidence,
    r.analyzer_version, r.extracted_attributes_json
"""

CURRENT_EVALUATION_SQL = (
    "cf_evaluation_is_current(e.provenance_json, a.listing_id, "
    f"{CURRENT_SOURCE_COLUMNS}) = 1"
)


def register_currentness_function(connection: sqlite3.Connection) -> None:
    market = SQLiteMarketSummaryRepository(connection)
    connection.create_function("cf_market_semantic_sha256", 1, market.semantic_fingerprint)
    connection.create_function("cf_evaluation_is_current", 9, evaluation_is_current)


def evaluation_is_current(
    provenance_json: object,
    listing_id: object,
    *current: object,
) -> int:
    """Compare frozen target and market identities, excluding the collection run ID."""
    if len(current) != 7 or not isinstance(provenance_json, str) or not isinstance(listing_id, str):
        return 0
    if current[0] != 1 or not isinstance(current[1], str):
        return 0
    try:
        provenance = json.loads(provenance_json)
        source = json.loads(current[1])
    except (TypeError, ValueError):
        return 0
    evidence = provenance.get("evaluation_evidence") if isinstance(provenance, dict) else None
    candidate = evidence.get("candidate") if isinstance(evidence, dict) else None
    seller = evidence.get("seller") if isinstance(evidence, dict) else None
    condition = evidence.get("condition") if isinstance(evidence, dict) else None
    if (
        not isinstance(evidence, dict)
        or evidence.get("schema_version") != EVALUATION_EVIDENCE_SCHEMA_VERSION
        or not isinstance(candidate, dict)
        or candidate.get("listing_id") != listing_id
        or not isinstance(seller, dict)
        or not isinstance(condition, dict)
        or "market_estimate" not in evidence
        or not isinstance(source, dict)
        or source.get("source_scope") != "private_verified"
    ):
        return 0

    # market_run_id is audit provenance. It is deliberately absent from this projection.
    if any(key not in candidate or candidate[key] != value for key, value in source.items()):
        return 0
    # For private-verified listings, the evaluator treats automated commercial heuristics as
    # neutral. The effective eligibility projection above still includes explicit owner controls.
    if "analyzer_version" not in condition or condition["analyzer_version"] != current[5]:
        return 0
    payload = current[6]
    if "source_sha256" not in condition:
        return int(current[5] is None and payload is None)
    digest = (
        hashlib.sha256(payload.encode("utf-8")).hexdigest()
        if isinstance(payload, str)
        else None
    )
    return int(condition["source_sha256"] == digest)


def current_evidence_is_current(
    provenance_json: object,
    listing_id: str,
    current: tuple[object, ...],
) -> bool:
    return bool(evaluation_is_current(provenance_json, listing_id, *current))


def supported_current_evidence(value: object, listing_id: str) -> dict[str, object] | None:
    if not isinstance(value, str):
        return None
    try:
        provenance = json.loads(value)
    except ValueError:
        return None
    evidence = provenance.get("evaluation_evidence") if isinstance(provenance, dict) else None
    candidate = evidence.get("candidate") if isinstance(evidence, dict) else None
    if (
        not isinstance(evidence, dict)
        or evidence.get("schema_version") != EVALUATION_EVIDENCE_SCHEMA_VERSION
        or not isinstance(candidate, dict)
        or candidate.get("listing_id") != listing_id
        or not isinstance(evidence.get("condition"), dict)
        or not isinstance(evidence.get("seller"), dict)
        or "market_estimate" not in evidence
    ):
        return None
    return cast(dict[str, object], evidence)


def same_material_listing_facts(
    previous_provenance: object,
    current_provenance: object,
    listing_id: str,
) -> bool:
    """Allow explicit HUMAN reconfirmation only across evaluation/market-only changes.

    Reuse the frozen currentness evidence. Market run identity and its semantic market
    dependency digest may change; source candidate facts and the complete condition
    projection must remain identical. Missing/unsupported evidence fails closed.
    """
    previous = supported_current_evidence(previous_provenance, listing_id)
    current = supported_current_evidence(current_provenance, listing_id)
    if previous is None or current is None:
        return False
    previous_candidate = previous.get("candidate")
    current_candidate = current.get("candidate")
    previous_condition = previous.get("condition")
    current_condition = current.get("condition")
    if not (
        _is_string_keyed_object(previous_candidate)
        and _is_string_keyed_object(current_candidate)
        and _is_string_keyed_object(previous_condition)
        and _is_string_keyed_object(current_condition)
    ):
        return False
    required_candidate_keys = {
        "snapshot_id",
        "eligibility_status",
        "source_scope",
        "city_key",
        "currency_code",
        "asking_price_minor",
        "hardware",
        "summary_parser_version",
        "summary_catalog_version",
        "summary_knowledge_version",
        "summary_evidence_quality",
        "summary_title_sha256",
    }
    if (
        not required_candidate_keys.issubset(previous_candidate)
        or not required_candidate_keys.issubset(current_candidate)
        or type(previous_candidate.get("snapshot_id")) is not int
        or cast(int, previous_candidate["snapshot_id"]) <= 0
        or type(current_candidate.get("snapshot_id")) is not int
        or cast(int, current_candidate["snapshot_id"]) <= 0
        or not {"analyzer_version", "source_sha256"}.issubset(previous_condition)
        or not {"analyzer_version", "source_sha256"}.issubset(current_condition)
    ):
        return False
    ignored_market_keys = {"market_run_id", "market_dependency_sha256"}
    previous_facts = {
        key: value for key, value in previous_candidate.items() if key not in ignored_market_keys
    }
    current_facts = {
        key: value for key, value in current_candidate.items() if key not in ignored_market_keys
    }
    return previous_facts == current_facts and previous_condition == current_condition

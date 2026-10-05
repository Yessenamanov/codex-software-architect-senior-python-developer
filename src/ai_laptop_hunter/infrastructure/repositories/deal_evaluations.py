"""Current evaluation inputs, append-only history, and read-only opportunity projections."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import cast

from ai_laptop_hunter.application.personalization_artifact import (
    PERSONALIZATION_ARTIFACT_SCHEMA_VERSION,
)
from ai_laptop_hunter.domain.deal_evaluation import DealEvaluation
from ai_laptop_hunter.domain.geography import normalize_city
from ai_laptop_hunter.domain.market_evidence import MarketCandidate, MarketHardware
from ai_laptop_hunter.domain.personalization import PERSONALIZATION_FEATURE_SCHEMA_VERSION
from ai_laptop_hunter.infrastructure.personalization_artifacts import (
    PersonalizationArtifactStore,
    PersonalizationStoreError,
)
from ai_laptop_hunter.infrastructure.repositories.evaluation_currentness import (
    CURRENT_EVALUATION_SQL,
    CURRENT_SOURCE_JOINS,
    register_currentness_function,
)
from ai_laptop_hunter.infrastructure.repositories.private_scope import (
    PRIVATE_SELLER_ALLOWED_SQL,
    PRIVATE_SELLER_ELIGIBILITY_SQL,
)


@dataclass(frozen=True, slots=True)
class EvaluationInput:
    listing_id: str
    snapshot_id: int
    market_run_id: str
    city_key: str
    asking_price_minor: int | None
    hardware: MarketHardware
    eligibility_status: str
    condition_analyzer_version: str | None = None
    condition_evidence_json: str | None = None
    seller_type: str | None = None
    seller_commercial_score: int | None = None
    seller_commercial_confidence: float | None = None
    currency_code: str | None = "KZT"
    summary_parser_version: str | None = None
    summary_catalog_version: str | None = None
    summary_knowledge_version: str | None = None
    summary_evidence_quality: str | None = None
    source_scope: str = "legacy_unverified"
    summary_title_sha256: str | None = None

    @property
    def market_candidate(self) -> MarketCandidate:
        return MarketCandidate(self.listing_id, self.city_key, self.hardware)


@dataclass(frozen=True, slots=True)
class EvaluationVersion:
    evaluator_version: str
    policy_schema_version: str
    policy_sha256: str
    hardware_catalog_schema_version: str
    hardware_catalog_sha256: str


@dataclass(frozen=True, slots=True)
class OpportunityItem:
    listing_id: str
    source_url: str
    title: str
    location_text: str | None
    last_seen_at: str
    evaluated_at: str
    band: str
    asking_price_minor: int | None
    quick_sale_low_minor: int | None
    quick_sale_base_minor: int | None
    quick_sale_high_minor: int | None
    baseline_reserve_minor: int | None
    unit_repair_reserve_minor: int | None
    charger_accessory_reserve_minor: int | None
    known_extra_costs_minor: int | None
    all_in_cost_minor: int | None
    margin_low_minor: int | None
    margin_base_minor: int | None
    margin_high_minor: int | None
    liquidity: str
    liquidity_source: str
    market_confidence: str | None
    evidence_confidence: str | None
    condition_confidence: str
    final_confidence: str | None
    condition_risk: str
    seller_risk: str
    hard_reject_reasons: tuple[str, ...]
    reserve_reasons: tuple[str, ...]
    unknown_reasons: tuple[str, ...]
    condition_source: str
    condition_reason_codes: tuple[str, ...] = ()
    condition_conflicts: tuple[str, ...] = ()
    seller_risk_source: str = "unknown"


_OPPORTUNITY_FROM = f"""
    FROM deal_evaluations AS e
    JOIN deal_evaluation_batches AS b ON b.id = e.batch_id
    JOIN advertisements AS a ON a.listing_id = e.listing_id
    JOIN market_summaries AS m ON m.listing_id = a.listing_id
    {CURRENT_SOURCE_JOINS}
    WHERE e.batch_id = (SELECT MAX(id) FROM deal_evaluation_batches)
      AND e.band = ? AND e.eligible = 1
      AND a.status = 'active'
      AND NOT EXISTS (SELECT 1 FROM listing_archives AS archive
                      WHERE archive.listing_id = a.listing_id)
      AND m.source_scope = 'private_verified'
      AND {CURRENT_EVALUATION_SQL}
      AND json_extract(e.provenance_json,
          '$.evaluation_evidence.candidate.source_scope') = 'private_verified'
      AND {PRIVATE_SELLER_ALLOWED_SQL}
      AND (a.title LIKE ? OR a.model LIKE ? OR a.manufacturer LIKE ?
           OR a.cpu LIKE ? OR a.location_text LIKE ?)
"""
_OPPORTUNITY_ORDER = """
    ORDER BY CASE e.liquidity WHEN 'fast' THEN 0 WHEN 'normal' THEN 1
                              WHEN 'unknown' THEN 2 ELSE 3 END,
             e.margin_base_minor DESC,
             CASE e.final_confidence WHEN 'high' THEN 0 WHEN 'medium' THEN 1
                                     WHEN 'low' THEN 2 ELSE 3 END,
             CASE e.condition_risk WHEN 'low' THEN 0 WHEN 'medium' THEN 1
                                    WHEN 'unknown' THEN 2 ELSE 3 END,
             b.evaluated_at DESC, a.last_seen_at DESC, e.listing_id
"""

# Revalidate the frozen Stage 8A probability contract on the read side, too.
_PREDICTION_JOIN = """
    LEFT JOIN personalization_shadow_predictions AS p
      ON p.deal_evaluation_id = e.id AND p.listing_id = e.listing_id
     AND p.artifact_id = ? AND p.artifact_schema_version = ?
     AND p.feature_schema_version = ?
     AND typeof(p.hot) IN ('real', 'integer') AND p.hot BETWEEN 0 AND 1
     AND typeof(p.potential) IN ('real', 'integer') AND p.potential BETWEEN 0 AND 1
     AND typeof(p.ordinary) IN ('real', 'integer') AND p.ordinary BETWEEN 0 AND 1
     AND typeof(p.bad) IN ('real', 'integer') AND p.bad BETWEEN 0 AND 1
     AND abs(p.hot + p.potential + p.ordinary + p.bad - 1.0) <= 0.000000001
     AND p.predicted_class = CASE
         WHEN p.hot >= p.potential AND p.hot >= p.ordinary AND p.hot >= p.bad THEN 'hot'
         WHEN p.potential >= p.ordinary AND p.potential >= p.bad THEN 'potential'
         WHEN p.ordinary >= p.bad THEN 'ordinary' ELSE 'bad' END
"""
_PERSONALIZED_ORDER = _OPPORTUNITY_ORDER.replace(
    "ORDER BY",
    """ORDER BY CASE WHEN COUNT(p.id) OVER () = COUNT(*) OVER ()
                     THEN 3 * p.hot + 2 * p.potential + p.ordinary END DESC,""",
    1,
)


class SQLiteDealEvaluationRepository:
    def __init__(
        self,
        connection: sqlite3.Connection,
        *,
        personalization_store: PersonalizationArtifactStore | None = None,
        personalized_ranking_enabled: bool = False,
    ) -> None:
        self._connection = connection
        register_currentness_function(connection)
        self._personalization_store = personalization_store
        self._personalized_ranking_enabled = personalized_ranking_enabled

    def reconcile_hot_notifications(self, as_of: datetime) -> bool:
        """Project only the current contiguous Hot transition into durable intents."""
        if as_of.tzinfo is None:
            raise ValueError("Notification timestamp must include a timezone")
        timestamp = as_of.astimezone(UTC).isoformat(timespec="seconds")
        created = False
        with self._connection:
            current = self._connection.execute(
                f"""SELECT e.id, e.listing_id, e.snapshot_id, e.band, e.eligible,
                          a.status, {PRIVATE_SELLER_ELIGIBILITY_SQL}, m.source_scope,
                          json_extract(e.provenance_json,
                              '$.evaluation_evidence.candidate.source_scope')
                   FROM deal_evaluations e
                   JOIN advertisements a ON a.listing_id = e.listing_id
                   LEFT JOIN market_summaries m ON m.listing_id = a.listing_id
                   {CURRENT_SOURCE_JOINS}
                   WHERE e.batch_id = (SELECT MAX(id) FROM deal_evaluation_batches)
                     AND {CURRENT_EVALUATION_SQL}"""
            ).fetchall()
            for (
                evaluation_id, listing_id, _snapshot_id, band, eligible, status,
                gate, scope, evaluation_scope,
            ) in current:
                active_hot = (
                    band == "hot"
                    and eligible == 1
                    and status == "active"
                    and gate in {"eligible", "unknown_seller"}
                    and scope == "private_verified"
                    and evaluation_scope == "private_verified"
                )
                if not active_hot:
                    self._connection.execute(
                        """UPDATE notifications SET superseded_at = ?
                           WHERE listing_id = ? AND notification_type = 'deal_hot'
                             AND status IN ('pending', 'failed') AND superseded_at IS NULL""",
                        (timestamp, listing_id),
                    )
                    continue
                prior_non_hot = self._connection.execute(
                    """SELECT COALESCE(MAX(id), 0) FROM deal_evaluations
                       WHERE listing_id = ? AND id < ? AND (band IS NULL OR band <> 'hot'
                           OR COALESCE(json_extract(provenance_json,
                               '$.evaluation_evidence.candidate.source_scope'),
                               'legacy_unverified') <> 'private_verified')""",
                    (listing_id, evaluation_id),
                ).fetchone()[0]
                transition = self._connection.execute(
                    """SELECT id FROM deal_evaluations
                       WHERE listing_id = ? AND id > ? AND id <= ? AND band = 'hot'
                       ORDER BY id LIMIT 1""",
                    (listing_id, prior_non_hot, evaluation_id),
                ).fetchone()
                if transition is None:
                    continue
                transition_id = transition[0]
                transition_key = f"deal_hot:{transition_id}:%"
                self._connection.execute(
                    """UPDATE notifications SET superseded_at = ?
                       WHERE listing_id = ? AND notification_type = 'deal_hot'
                         AND status IN ('pending', 'failed') AND superseded_at IS NULL
                         AND idempotency_key NOT LIKE ?""",
                    (timestamp, listing_id, transition_key),
                )
                for channel in ("windows", "telegram"):
                    cursor = self._connection.execute(
                        """INSERT INTO notifications (
                               listing_id, snapshot_id, notification_type, channel,
                               idempotency_key, status, created_at, deal_evaluation_id
                           ) VALUES (?, ?, 'deal_hot', ?, ?, 'pending', ?, ?)
                           ON CONFLICT(idempotency_key) DO NOTHING""",
                        (
                            listing_id,
                            _snapshot_id,
                            channel,
                            f"deal_hot:{transition_id}:{channel}",
                            timestamp,
                            evaluation_id,
                        ),
                    )
                    created = created or cursor.rowcount == 1
                    self._connection.execute(
                        """UPDATE notifications SET snapshot_id = ?, deal_evaluation_id = ?
                           WHERE idempotency_key = ? AND status IN ('pending', 'failed')
                             AND superseded_at IS NULL""",
                        (
                            _snapshot_id,
                            evaluation_id,
                            f"deal_hot:{transition_id}:{channel}",
                        ),
                    )
        return created

    def current_inputs(self, enabled_cities: tuple[str, ...]) -> tuple[EvaluationInput, ...]:
        """Require proven current detail identity; legacy NULL recovers on reobservation."""
        cities = tuple(
            sorted({normalize_city(city) for city in enabled_cities if normalize_city(city)})
        )
        where_city = (
            "AND m.city_key IN (" + ", ".join("?" for _ in cities) + ")"
            if cities
            else "AND m.city_key <> ''"
        )
        rows = self._connection.execute(
            f"""
            SELECT a.listing_id, snapshot.id,
                   m.last_run_id, m.city_key, m.asking_price_minor,
                   m.currency_code, m.cpu, m.gpu, m.gpu_kind, m.ram_gb, m.ssd_gb,
                   m.brand, m.family, m.device_class, m.exact_model_key,
                   {PRIVATE_SELLER_ELIGIBILITY_SQL},
                   r.analyzer_version, r.extracted_attributes_json,
                   s.seller_type, s.commercial_score, s.commercial_confidence,
                   m.parser_version, m.catalog_version, m.knowledge_version, m.evidence_quality,
                   m.source_scope, m.title_sha256
            FROM advertisements AS a
            JOIN listing_snapshots AS snapshot
              ON snapshot.id = a.current_snapshot_id AND snapshot.listing_id = a.listing_id
            JOIN market_summaries AS m ON m.listing_id = a.listing_id
            LEFT JOIN sellers AS s ON s.internal_id = a.seller_id
            LEFT JOIN analysis_runs AS r ON r.id = (
                SELECT MAX(id) FROM analysis_runs WHERE snapshot_id = snapshot.id
            )
            WHERE a.status = 'active' AND m.source_scope = 'private_verified' {where_city}
            ORDER BY a.listing_id
            """,
            cities,
        ).fetchall()
        return tuple(
            EvaluationInput(
                listing_id=str(row[0]),
                snapshot_id=int(row[1]),
                market_run_id=str(row[2]),
                city_key=str(row[3]),
                asking_price_minor=(
                    int(row[4]) if row[4] is not None and row[5] == "KZT" else None
                ),
                hardware=MarketHardware(
                    cpu=row[6],
                    gpu=row[7],
                    gpu_kind=row[8],
                    ram_gb=row[9],
                    ssd_gb=row[10],
                    brand=row[11],
                    family=row[12],
                    device_class=row[13],
                    exact_model_key=row[14],
                ),
                eligibility_status=str(row[15]),
                condition_analyzer_version=_optional_text(row[16]),
                condition_evidence_json=_optional_text(row[17]),
                seller_type=_optional_text(row[18]),
                seller_commercial_score=_optional_int(row[19]),
                seller_commercial_confidence=(None if row[20] is None else float(row[20])),
                currency_code=_optional_text(row[5]),
                summary_parser_version=_optional_text(row[21]),
                summary_catalog_version=_optional_text(row[22]),
                summary_knowledge_version=_optional_text(row[23]),
                summary_evidence_quality=_optional_text(row[24]),
                source_scope=str(row[25]),
                summary_title_sha256=_optional_text(row[26]),
            )
            for row in rows
        )

    def append_batch(
        self,
        *,
        evaluated_at: datetime,
        enabled_cities: tuple[str, ...],
        input_sha256: str,
        version: EvaluationVersion,
        rows: tuple[tuple[EvaluationInput, DealEvaluation, dict[str, object]], ...],
    ) -> bool:
        if evaluated_at.tzinfo is None:
            raise ValueError("Evaluation timestamp must include a timezone")
        with self._connection:
            previous = self._connection.execute(
                "SELECT input_sha256 FROM deal_evaluation_batches ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if previous is not None and previous[0] == input_sha256:
                return False
            batch_id = self._connection.execute(
                """
                INSERT INTO deal_evaluation_batches (
                    evaluated_at, evaluator_version, policy_schema_version, policy_sha256,
                    hardware_catalog_schema_version, hardware_catalog_sha256,
                    scope_json, input_sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    evaluated_at.astimezone(UTC).isoformat(timespec="seconds"),
                    version.evaluator_version,
                    version.policy_schema_version,
                    version.policy_sha256,
                    version.hardware_catalog_schema_version,
                    version.hardware_catalog_sha256,
                    json.dumps(
                        {
                            "mode": "enabled_cities" if enabled_cities else "all_known_cities",
                            "cities": enabled_cities,
                        },
                        sort_keys=True,
                        ensure_ascii=False,
                    ),
                    input_sha256,
                ),
            ).lastrowid
            assert batch_id is not None
            self._connection.executemany(
                """
                INSERT INTO deal_evaluations (
                    batch_id, listing_id, snapshot_id, market_run_id, eligible,
                    exclusion_reason, band, asking_price_minor, quick_sale_low_minor,
                    quick_sale_base_minor, quick_sale_high_minor, baseline_reserve_minor,
                    unit_repair_reserve_minor, charger_accessory_reserve_minor,
                    known_extra_costs_minor, all_in_cost_minor, margin_low_minor,
                    margin_base_minor, margin_high_minor, liquidity, liquidity_source,
                    market_confidence, evidence_confidence, condition_confidence,
                    final_confidence, condition_risk, seller_risk, is_gaming,
                    stronger_candidate_count, hard_reject_reasons_json,
                    reserve_reasons_json, unknown_reasons_json, provenance_json
                ) VALUES ({})
                """.format(", ".join("?" for _ in range(33))),
                [
                    (
                        batch_id,
                        source.listing_id,
                        source.snapshot_id,
                        source.market_run_id,
                        int(result.eligible),
                        result.exclusion_reason,
                        result.band,
                        result.asking_price_minor,
                        result.quick_sale_low_minor,
                        result.quick_sale_base_minor,
                        result.quick_sale_high_minor,
                        result.baseline_reserve_minor,
                        result.unit_repair_reserve_minor,
                        result.charger_accessory_reserve_minor,
                        result.known_extra_costs_minor,
                        result.all_in_cost_minor,
                        result.margin_low_minor,
                        result.margin_base_minor,
                        result.margin_high_minor,
                        result.liquidity,
                        result.liquidity_source,
                        result.market_confidence,
                        result.evidence_confidence,
                        result.condition_confidence,
                        result.final_confidence,
                        result.condition_risk,
                        result.seller_risk,
                        None if result.is_gaming is None else int(result.is_gaming),
                        result.stronger_candidate_count,
                        json.dumps(result.hard_reject_reasons),
                        json.dumps(result.applied_reserve_reason_codes),
                        json.dumps(result.unknown_reasons),
                        json.dumps(provenance, ensure_ascii=False, sort_keys=True),
                    )
                    for source, result, provenance in rows
                ],
            )
        return True

    def count_opportunities(self, band: str, query: str = "") -> int:
        row = self._connection.execute(
            "SELECT COUNT(*) " + _OPPORTUNITY_FROM,
            _opportunity_args(band, query),
        ).fetchone()
        return int(row[0]) if row else 0

    def page_opportunities(
        self, band: str, query: str = "", *, limit: int = 100, offset: int = 0
    ) -> list[OpportunityItem]:
        if not 1 <= limit <= 500 or offset < 0:
            raise ValueError("Invalid opportunity page")
        args = (*_opportunity_args(band, query), limit, offset)
        projection = """
            SELECT e.listing_id, a.source_url, a.title, a.location_text, a.last_seen_at,
                   b.evaluated_at, e.band, e.asking_price_minor,
                   e.quick_sale_low_minor, e.quick_sale_base_minor, e.quick_sale_high_minor,
                   e.baseline_reserve_minor, e.unit_repair_reserve_minor,
                   e.charger_accessory_reserve_minor, e.known_extra_costs_minor,
                   e.all_in_cost_minor, e.margin_low_minor, e.margin_base_minor,
                   e.margin_high_minor, e.liquidity, e.liquidity_source,
                   e.market_confidence, e.evidence_confidence, e.condition_confidence,
                   e.final_confidence, e.condition_risk, e.seller_risk,
                   e.hard_reject_reasons_json, e.reserve_reasons_json,
                   e.unknown_reasons_json, e.provenance_json
            """
        artifact_id = self._ranking_artifact_id()
        if artifact_id is not None:
            # Window counts see the entire filtered band before LIMIT/OFFSET. Coverage
            # and ordering share one SQLite statement/snapshot, never a per-page sort.
            ranked_from = _OPPORTUNITY_FROM.replace(
                "\n    WHERE e.batch_id =",
                _PREDICTION_JOIN + "\n    WHERE e.batch_id =", 1,
            )
            try:
                cursor = self._connection.execute(
                    projection + ranked_from + _PERSONALIZED_ORDER + " LIMIT ? OFFSET ?",
                    (artifact_id, PERSONALIZATION_ARTIFACT_SCHEMA_VERSION,
                     PERSONALIZATION_FEATURE_SCHEMA_VERSION, *args),
                )
                return [_opportunity_item(row) for row in cursor]
            except sqlite3.DatabaseError:
                # Optional shadow storage can be unavailable; retain the original read path.
                pass
        cursor = self._connection.execute(
            projection + _OPPORTUNITY_FROM + _OPPORTUNITY_ORDER + " LIMIT ? OFFSET ?", args
        )
        return [_opportunity_item(row) for row in cursor]

    def current_decision(self, listing_id: str) -> OpportunityItem | None:
        """Return only this listing's exact, semantically current private evaluation."""
        projection = f"""
            SELECT e.listing_id, a.source_url, a.title, a.location_text, a.last_seen_at,
                   b.evaluated_at, e.band, e.asking_price_minor,
                   e.quick_sale_low_minor, e.quick_sale_base_minor, e.quick_sale_high_minor,
                   e.baseline_reserve_minor, e.unit_repair_reserve_minor,
                   e.charger_accessory_reserve_minor, e.known_extra_costs_minor,
                   e.all_in_cost_minor, e.margin_low_minor, e.margin_base_minor,
                   e.margin_high_minor, e.liquidity, e.liquidity_source,
                   e.market_confidence, e.evidence_confidence, e.condition_confidence,
                   e.final_confidence, e.condition_risk, e.seller_risk,
                   e.hard_reject_reasons_json, e.reserve_reasons_json,
                   e.unknown_reasons_json, e.provenance_json
            FROM deal_evaluations AS e
            JOIN deal_evaluation_batches AS b ON b.id = e.batch_id
            JOIN advertisements AS a ON a.listing_id = e.listing_id
            JOIN market_summaries AS m ON m.listing_id = a.listing_id
            {CURRENT_SOURCE_JOINS}
            WHERE e.listing_id = ?
              AND e.id = (SELECT MAX(id) FROM deal_evaluations WHERE listing_id = a.listing_id)
              AND e.band IN ('hot', 'potential', 'ordinary', 'bad') AND e.eligible = 1
              AND a.status = 'active' AND m.source_scope = 'private_verified'
              AND json_extract(e.provenance_json,
                  '$.evaluation_evidence.candidate.source_scope') = 'private_verified'
              AND {PRIVATE_SELLER_ALLOWED_SQL}
              AND {CURRENT_EVALUATION_SQL}
        """
        row = self._connection.execute(projection, (listing_id,)).fetchone()
        return None if row is None else _opportunity_item(row)

    def _ranking_artifact_id(self) -> str | None:
        if not self._personalized_ranking_enabled or self._personalization_store is None:
            return None
        try:
            # selection() validates artifact bytes, SHA-256 and schema compatibility.
            # Re-read on each page: there is no automatic promotion or cached selection.
            return self._personalization_store.selection(
                check_prediction=False
            ).selected_artifact_id
        except (OSError, PersonalizationStoreError):
            return None


def _opportunity_args(band: str, query: str) -> tuple[str, ...]:
    if band not in {"hot", "potential"}:
        raise ValueError("Unsupported opportunity band")
    search = f"%{query.strip()}%"
    return (band, search, search, search, search, search)


def _opportunity_item(row: tuple[object, ...]) -> OpportunityItem:
    provenance = json.loads(str(row[30]))
    return OpportunityItem(
        listing_id=str(row[0]),
        source_url=str(row[1]),
        title=str(row[2]),
        location_text=None if row[3] is None else str(row[3]),
        last_seen_at=str(row[4]),
        evaluated_at=str(row[5]),
        band=str(row[6]),
        asking_price_minor=_optional_int(row[7]),
        quick_sale_low_minor=_optional_int(row[8]),
        quick_sale_base_minor=_optional_int(row[9]),
        quick_sale_high_minor=_optional_int(row[10]),
        baseline_reserve_minor=_optional_int(row[11]),
        unit_repair_reserve_minor=_optional_int(row[12]),
        charger_accessory_reserve_minor=_optional_int(row[13]),
        known_extra_costs_minor=_optional_int(row[14]),
        all_in_cost_minor=_optional_int(row[15]),
        margin_low_minor=_optional_int(row[16]),
        margin_base_minor=_optional_int(row[17]),
        margin_high_minor=_optional_int(row[18]),
        liquidity=str(row[19]),
        liquidity_source=str(row[20]),
        market_confidence=_optional_text(row[21]),
        evidence_confidence=_optional_text(row[22]),
        condition_confidence=str(row[23]),
        final_confidence=_optional_text(row[24]),
        condition_risk=str(row[25]),
        seller_risk=str(row[26]),
        hard_reject_reasons=tuple(json.loads(str(row[27]))),
        reserve_reasons=tuple(json.loads(str(row[28]))),
        unknown_reasons=tuple(json.loads(str(row[29]))),
        condition_source=str(provenance.get("condition_source", "unparsed")),
        condition_reason_codes=tuple(provenance.get("condition_reason_codes", ())),
        condition_conflicts=tuple(provenance.get("condition_conflicts", ())),
        seller_risk_source=str(provenance.get("seller_risk_source", "unknown")),
    )


def _optional_int(value: object) -> int | None:
    return None if value is None else cast(int, value)


def _optional_text(value: object) -> str | None:
    return None if value is None else str(value)

"""Append-only predictions linked to exact immutable deterministic evaluations."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime

from ai_laptop_hunter.application.personalization_artifact import (
    PERSONALIZATION_ARTIFACT_SCHEMA_VERSION,
)
from ai_laptop_hunter.application.personalization_model import PersonalizationPrediction
from ai_laptop_hunter.domain.personalization import (
    PERSONALIZATION_FEATURE_SCHEMA_VERSION,
    utc_timestamp,
)


@dataclass(frozen=True, slots=True)
class ShadowEvaluation:
    deal_evaluation_id: int
    listing_id: str
    evaluation: dict[str, object]
    provenance_json: str


@dataclass(frozen=True, slots=True)
class ShadowPredictionRecord:
    id: int
    deal_evaluation_id: int
    listing_id: str
    artifact_id: str
    artifact_schema_version: str
    feature_schema_version: str
    predicted_class: str
    hot: float
    potential: float
    ordinary: float
    bad: float
    predicted_at: str


class SQLiteShadowPredictionRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def pending_current(self, artifact_id: str) -> tuple[ShadowEvaluation, ...]:
        # Same semantic scalar names as the Stage 7B extractor. No mutable table joins.
        cursor = self._connection.execute(
            """SELECT e.* FROM deal_evaluations e
               WHERE e.batch_id = (SELECT MAX(id) FROM deal_evaluation_batches)
                 AND e.eligible = 1 AND NOT EXISTS (
                     SELECT 1 FROM personalization_shadow_predictions p
                     WHERE p.artifact_id = ? AND p.deal_evaluation_id = e.id
                 ) ORDER BY e.id""",
            (artifact_id,),
        )
        names = tuple(column[0] for column in cursor.description)
        results = []
        for row in cursor:
            values = dict(zip(names, row, strict=True))
            results.append(
                ShadowEvaluation(
                    int(values["id"]),
                    str(values["listing_id"]),
                    values,
                    str(values["provenance_json"]),
                )
            )
        return tuple(results)

    def append(
        self,
        evaluation: ShadowEvaluation,
        artifact_id: str,
        prediction: PersonalizationPrediction,
        predicted_at: datetime,
    ) -> bool:
        timestamp = utc_timestamp(predicted_at).isoformat(timespec="microseconds")
        if len(prediction.probabilities) != 4:
            raise ValueError("Shadow prediction requires four canonical probabilities")
        # One atomic statement makes concurrent observers/restarts idempotent; SQL triggers
        # reject direct REPLACE/UPDATE/DELETE, including REPLACE with recursive_triggers off.
        with self._connection:
            cursor = self._connection.execute(
                """INSERT INTO personalization_shadow_predictions (
                       deal_evaluation_id, listing_id, artifact_id, artifact_schema_version,
                       feature_schema_version, predicted_class, hot, potential, ordinary, bad,
                       predicted_at
                   ) SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                   WHERE NOT EXISTS (
                       SELECT 1 FROM personalization_shadow_predictions
                       WHERE artifact_id = ? AND deal_evaluation_id = ?
                   )""",
                (
                    evaluation.deal_evaluation_id,
                    evaluation.listing_id,
                    artifact_id,
                    PERSONALIZATION_ARTIFACT_SCHEMA_VERSION,
                    PERSONALIZATION_FEATURE_SCHEMA_VERSION,
                    prediction.predicted_class.value,
                    *prediction.probabilities,
                    timestamp,
                    artifact_id,
                    evaluation.deal_evaluation_id,
                ),
            )
        return cursor.rowcount == 1

    def for_evaluation(self, deal_evaluation_id: int) -> tuple[ShadowPredictionRecord, ...]:
        rows = self._connection.execute(
            """SELECT id, deal_evaluation_id, listing_id, artifact_id, artifact_schema_version,
                      feature_schema_version, predicted_class, hot, potential, ordinary, bad,
                      predicted_at FROM personalization_shadow_predictions
               WHERE deal_evaluation_id = ? ORDER BY id""",
            (deal_evaluation_id,),
        ).fetchall()
        return tuple(ShadowPredictionRecord(*row) for row in rows)

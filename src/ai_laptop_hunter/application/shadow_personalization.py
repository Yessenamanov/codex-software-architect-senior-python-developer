"""Optional observer. Results are durable evidence and never deterministic inputs."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime

from ai_laptop_hunter.application.personalization_features import extract_personalization_features
from ai_laptop_hunter.infrastructure.personalization_artifacts import PersonalizationArtifactStore
from ai_laptop_hunter.infrastructure.repositories.shadow_predictions import (
    SQLiteShadowPredictionRepository,
)

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ShadowObservationResult:
    selected_artifact_id: str | None = None
    stored: int = 0
    failed: int = 0


class ObserveShadowPersonalization:
    def __init__(
        self,
        store: PersonalizationArtifactStore,
        repository: SQLiteShadowPredictionRepository,
    ) -> None:
        self._store = store
        self._repository = repository

    def execute(self, *, as_of: datetime) -> ShadowObservationResult:
        artifact_id = None
        stored = failed = 0
        try:
            artifact_id = self._store.selection().selected_artifact_id
            if artifact_id is None:
                return ShadowObservationResult()
            # One validated model per observation run, reused for every evaluation.
            artifact = self._store.load(artifact_id)
            for evaluation in self._repository.pending_current(artifact_id):
                try:
                    provenance = json.loads(evaluation.provenance_json)
                    evidence = provenance["evaluation_evidence"]
                    if (
                        not isinstance(evidence, dict)
                        or not isinstance(evidence.get("candidate"), dict)
                        or evidence["candidate"].get("listing_id") != evaluation.listing_id
                    ):
                        raise ValueError("Shadow evidence identity mismatch")
                    features = extract_personalization_features(evaluation.evaluation, evidence)
                    prediction = artifact.candidate.predict(features)
                    stored += self._repository.append(evaluation, artifact_id, prediction, as_of)
                except Exception:
                    failed += 1
                    LOGGER.exception(
                        "Shadow prediction failed for artifact %s evaluation %s; Hunter unchanged",
                        artifact_id,
                        evaluation.deal_evaluation_id,
                    )
        except Exception:
            failed += 1
            LOGGER.exception("Shadow personalization unavailable; deterministic Hunter unchanged")
        return ShadowObservationResult(artifact_id, stored, failed)

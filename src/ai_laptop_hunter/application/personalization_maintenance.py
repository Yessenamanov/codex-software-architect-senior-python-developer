"""Explicit offline candidate maintenance. Never wired to startup, labels or collection."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from ai_laptop_hunter.application.personalization_artifact import (
    ArtifactTrainingMetadata,
    PersonalizationArtifact,
)
from ai_laptop_hunter.application.personalization_dataset import (
    BuildPersonalizationDataset,
    PersonalizationSource,
    chronological_split,
    dataset_fingerprint,
)
from ai_laptop_hunter.application.personalization_health import (
    PersonalizationDataGrowth,
    describe_data_growth,
)
from ai_laptop_hunter.application.personalization_metrics import (
    PersonalizationMetrics,
    evaluate_personalization,
)
from ai_laptop_hunter.application.personalization_model import (
    PersonalizationCandidate,
    PersonalizationTrainingResult,
)
from ai_laptop_hunter.domain.personalization import (
    HumanLearningRow,
    PersonalizationSplit,
    utc_timestamp,
)
from ai_laptop_hunter.infrastructure.personalization_artifacts import (
    PersonalizationArtifactStore,
)


class ComparisonStatus(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    NOT_COMPARABLE = "not_comparable"


@dataclass(frozen=True, slots=True)
class PersonalizationMetricDeltas:
    """Candidate minus selected, with no winner, quality tier or promotion decision."""

    accuracy: float
    balanced_accuracy: float
    macro_f1: float
    confusion_matrix: tuple[tuple[int, ...], ...]
    mean_absolute_ordinal_distance: float
    catastrophic_disagreement_count: int
    catastrophic_disagreement_rate: float


def metric_deltas(
    candidate: PersonalizationMetrics | None, selected: PersonalizationMetrics | None
) -> PersonalizationMetricDeltas | None:
    if candidate is None or selected is None:
        return None
    if candidate.example_count != selected.example_count:
        raise ValueError("Comparison metrics must cover the same holdout count")
    return PersonalizationMetricDeltas(
        candidate.accuracy - selected.accuracy,
        candidate.balanced_accuracy - selected.balanced_accuracy,
        candidate.macro_f1 - selected.macro_f1,
        tuple(
            tuple(a - b for a, b in zip(left, right, strict=True))
            for left, right in zip(
                candidate.confusion_matrix, selected.confusion_matrix, strict=True
            )
        ),
        candidate.mean_absolute_ordinal_distance - selected.mean_absolute_ordinal_distance,
        candidate.catastrophic_disagreement_count - selected.catastrophic_disagreement_count,
        candidate.catastrophic_disagreement_rate - selected.catastrophic_disagreement_rate,
    )


@dataclass(frozen=True, slots=True)
class CandidateComparison:
    status: ComparisonStatus
    reason: str
    selected_metrics: PersonalizationMetrics | None = None
    candidate_minus_selected: PersonalizationMetricDeltas | None = None


def compare_candidate(
    training: PersonalizationTrainingResult,
    split: PersonalizationSplit,
    selected: PersonalizationCandidate,
    selected_metadata: ArtifactTrainingMetadata | None,
    human_history: tuple[HumanLearningRow, ...],
) -> CandidateComparison:
    """Same immutable holdout; both models use their own frozen encoder and pure predict.

    Version-1 selected TRAIN events were strictly before its persisted split cutoff.
    Additionally reject possible listing reuse from relabels: a later HUMAN timestamp
    alone does not prove that the same immutable evidence was never used in TRAIN.
    """
    if (
        utc_timestamp(training.split_cutoff) != utc_timestamp(split.cutoff)
        or training.dataset_fingerprint != dataset_fingerprint((*split.train, *split.holdout))
    ):
        raise ValueError("Comparison split must match the candidate training dataset/split")
    if selected_metadata is None:
        return CandidateComparison(ComparisonStatus.NOT_COMPARABLE, "missing_training_metadata")
    try:
        selected_cutoff = utc_timestamp(selected_metadata.split_cutoff)
    except ValueError:
        return CandidateComparison(ComparisonStatus.NOT_COMPARABLE, "invalid_training_cutoff")
    if utc_timestamp(split.cutoff) < selected_cutoff:
        return CandidateComparison(ComparisonStatus.NOT_COMPARABLE, "earlier_current_split")
    holdout_ids = {item.listing_id for item in split.holdout}
    try:
        possible_train_ids = {
            row.listing_id
            for row in human_history
            if row.deal_evaluation_id is not None
            and utc_timestamp(datetime.fromisoformat(row.labelled_at)) < selected_cutoff
        }
    except ValueError:
        return CandidateComparison(ComparisonStatus.NOT_COMPARABLE, "invalid_human_history_time")
    if holdout_ids & possible_train_ids:
        return CandidateComparison(
            ComparisonStatus.NOT_COMPARABLE, "possible_selected_train_identity"
        )
    human = tuple(item.target for item in split.holdout)
    predictions = tuple(selected.predict(item.features).predicted_class for item in split.holdout)
    selected_metrics = evaluate_personalization(human, predictions)
    return CandidateComparison(
        ComparisonStatus.AVAILABLE,
        "same_temporally_isolated_holdout",
        selected_metrics,
        metric_deltas(training.model_metrics, selected_metrics),
    )


@dataclass(frozen=True, slots=True)
class ManualRetrainingResult:
    candidate_artifact_id: str
    # Accepted trainer result owns fingerprint, counts, readiness, HUMAN distributions,
    # baseline and candidate metrics; do not introduce a duplicate training contract.
    training: PersonalizationTrainingResult
    selected_artifact_id: str | None
    comparison: CandidateComparison
    data_growth: PersonalizationDataGrowth


@dataclass(frozen=True, slots=True)
class _LearningSnapshot:
    rows: tuple[HumanLearningRow, ...]

    def learning_rows(self) -> tuple[HumanLearningRow, ...]:
        return self.rows


class RetrainPersonalizationManually:
    def __init__(
        self, repository: PersonalizationSource, store: PersonalizationArtifactStore
    ) -> None:
        self._repository = repository
        self._store = store

    def execute(
        self, *, dataset_cutoff: datetime, split_cutoff: datetime
    ) -> ManualRetrainingResult:
        dataset_cutoff, split_cutoff = utc_timestamp(dataset_cutoff), utc_timestamp(split_cutoff)
        snapshot = _LearningSnapshot(self._repository.learning_rows())
        dataset = BuildPersonalizationDataset(snapshot).execute(cutoff=dataset_cutoff)
        split = chronological_split(dataset, cutoff=split_cutoff)
        # Fitting is reachable only through this explicit maintenance operation.
        from ai_laptop_hunter.application.personalization_training import TrainPersonalizationModel

        training = TrainPersonalizationModel().execute(dataset, split)
        artifact = PersonalizationArtifact.from_training_result(training)
        candidate_id = self._store.save(artifact)
        selected_id = None
        selected_metadata = None
        comparison = CandidateComparison(ComparisonStatus.UNAVAILABLE, "no_selected_artifact")
        try:
            selected_id = self._store.selection().selected_artifact_id
            if selected_id is not None:
                selected = self._store.load(selected_id)
                selected_metadata = selected.training_metadata
                comparison = compare_candidate(
                    training, split, selected.candidate, selected_metadata, snapshot.rows
                )
        except (OSError, ValueError):
            # Candidate is already durable; optional broken selection is never repaired/mutated.
            comparison = CandidateComparison(
                ComparisonStatus.UNAVAILABLE, "selected_state_unavailable"
            )
        return ManualRetrainingResult(
            candidate_id,
            training,
            selected_id,
            comparison,
            describe_data_growth(selected_metadata, artifact.training_metadata),
        )

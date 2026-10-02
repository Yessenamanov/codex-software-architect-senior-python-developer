"""Read-only prospective HUMAN performance and descriptive target-distribution change."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from ai_laptop_hunter.application.personalization_artifact import ArtifactTrainingMetadata
from ai_laptop_hunter.application.personalization_metrics import (
    PERSONALIZATION_TARGET_ORDER,
    PersonalizationMetrics,
    evaluate_personalization,
)
from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.personalization import ListingLabel, TargetDistribution, utc_timestamp


@dataclass(frozen=True, slots=True)
class ShadowHumanRow:
    artifact_id: str
    deal_evaluation_id: int
    listing_id: str
    predicted_class: str
    predicted_at: str
    human_label_event_id: int
    label: str
    labelled_at: str


class ShadowHealthSource(Protocol):
    def labelled_shadow_rows(self, artifact_id: str) -> tuple[ShadowHumanRow, ...]: ...


@dataclass(frozen=True, slots=True)
class ProspectiveShadowHealth:
    artifact_id: str
    cutoff: datetime
    usable_labelled_count: int
    human_target_distribution: TargetDistribution
    metrics: PersonalizationMetrics | None


class EvaluateProspectiveShadowHealth:
    def __init__(self, repository: ShadowHealthSource) -> None:
        self._repository = repository

    def execute(self, *, artifact_id: str, cutoff: datetime) -> ProspectiveShadowHealth:
        cutoff = utc_timestamp(cutoff)
        latest: dict[tuple[int, str], tuple[datetime, ShadowHumanRow]] = {}
        for row in self._repository.labelled_shadow_rows(artifact_id):
            if row.artifact_id != artifact_id:
                continue
            labelled_at = _timestamp(row.labelled_at)
            if labelled_at > cutoff:
                continue
            key = row.deal_evaluation_id, row.listing_id
            previous = latest.get(key)
            if previous is None or (labelled_at, row.human_label_event_id) > (
                previous[0],
                previous[1].human_label_event_id,
            ):
                latest[key] = labelled_at, row
        human, predicted = [], []
        for key in sorted(latest):
            labelled_at, row = latest[key]
            # Select the latest HUMAN event first; relabels are never separate examples.
            if _timestamp(row.predicted_at) <= labelled_at:
                human.append(ListingLabel(row.label))
                predicted.append(ListingLabel(row.predicted_class))
        counts = Counter(human)
        return ProspectiveShadowHealth(
            artifact_id,
            cutoff,
            len(human),
            TargetDistribution(*(counts[label] for label in PERSONALIZATION_TARGET_ORDER)),
            evaluate_personalization(human, predicted),
        )


def _timestamp(value: str) -> datetime:
    try:
        return utc_timestamp(datetime.fromisoformat(value))
    except ValueError as error:
        raise PersistenceError("Invalid immutable health timestamp") from error


def target_distribution_distance(
    selected: TargetDistribution, current: TargetDistribution
) -> float | None:
    """Total variation of normalized HUMAN targets; not a full market-drift measure."""
    left = tuple(getattr(selected, label.value) for label in PERSONALIZATION_TARGET_ORDER)
    right = tuple(getattr(current, label.value) for label in PERSONALIZATION_TARGET_ORDER)
    if any(value < 0 for value in (*left, *right)):
        raise ValueError("Target counts must be non-negative")
    left_total, right_total = sum(left), sum(right)
    if not left_total or not right_total:
        return None
    return (
        math.fsum(abs(a / left_total - b / right_total) for a, b in zip(left, right, strict=True))
        / 2
    )


@dataclass(frozen=True, slots=True)
class PersonalizationDataGrowth:
    selected_train_count: int | None
    current_train_count: int
    train_count_change: int | None
    usable_label_count_change: int | None
    selected_train_targets: TargetDistribution | None
    current_train_targets: TargetDistribution
    target_distribution_total_variation: float | None
    selected_split_cutoff: datetime | None
    current_split_cutoff: datetime


def describe_data_growth(
    selected: ArtifactTrainingMetadata | None, current: ArtifactTrainingMetadata
) -> PersonalizationDataGrowth:
    return PersonalizationDataGrowth(
        None if selected is None else selected.train_count,
        current.train_count,
        None if selected is None else current.train_count - selected.train_count,
        None
        if selected is None
        else (
            current.train_count
            + current.holdout_count
            - selected.train_count
            - selected.holdout_count
        ),
        None if selected is None else selected.train_class_counts,
        current.train_class_counts,
        None
        if selected is None
        else target_distribution_distance(selected.train_class_counts, current.train_class_counts),
        None if selected is None else utc_timestamp(selected.split_cutoff),
        utc_timestamp(current.split_cutoff),
    )

"""Immutable model contracts and pure inference, shared by artifacts and offline training."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from ai_laptop_hunter.application.personalization_encoding import PersonalizationFeatureEncoder
from ai_laptop_hunter.application.personalization_metrics import (
    PERSONALIZATION_TARGET_ORDER,
    PersonalizationMetrics,
)
from ai_laptop_hunter.domain.personalization import (
    ListingLabel,
    PersonalizationFeatures,
    TargetDistribution,
)

PERSONALIZATION_TRAINER_VERSION = "1"


class TrainingReadiness(StrEnum):
    TECHNICAL_ONLY = "technical_only"
    INITIAL_CALIBRATION = "initial_calibration"
    MEANINGFUL_PERSONALIZATION = "meaningful_personalization"


def training_readiness(train_count: int) -> TrainingReadiness:
    """Count guidance only, never a quality claim or promotion/activation gate."""
    if train_count < 0:
        raise ValueError("Train count must be non-negative")
    if train_count < 50:
        return TrainingReadiness.TECHNICAL_ONLY
    if train_count < 300:
        return TrainingReadiness.INITIAL_CALIBRATION
    return TrainingReadiness.MEANINGFUL_PERSONALIZATION


@dataclass(frozen=True, slots=True)
class LogisticHyperparameters:
    solver: str = "lbfgs"
    c: float = 1.0
    l1_ratio: float = 0.0  # L2 regularization in sklearn >=1.8, no deprecated penalty argument.
    tol: float = 1e-8
    max_iter: int = 2000
    random_state: int = 0
    fit_intercept: bool = True
    class_weight: None = None


@dataclass(frozen=True, slots=True)
class PersonalizationPrediction:
    """Probabilities always Hot, Potential, Ordinary, Bad; unseen TRAIN classes = 0."""

    probabilities: tuple[float, ...]
    predicted_class: ListingLabel


@dataclass(frozen=True, slots=True)
class PersonalizationCandidate:
    """Immutable fitted state, without a mutable sklearn estimator or pickle contract.

    Training delegates optimization to sklearn. Prediction evaluates the learned linear
    logits and stable softmax only; binary coefficients are expanded to equivalent
    two-class softmax logits at extraction. No custom optimizer is implemented.
    """

    encoder: PersonalizationFeatureEncoder
    classes: tuple[ListingLabel, ...]
    coefficients: tuple[tuple[float, ...], ...]
    intercepts: tuple[float, ...]

    def predict(self, features: PersonalizationFeatures) -> PersonalizationPrediction:
        encoded = self.encoder.transform(features)
        logits = tuple(
            intercept
            + math.fsum(weight * value for weight, value in zip(weights, encoded, strict=True))
            for weights, intercept in zip(self.coefficients, self.intercepts, strict=True)
        )
        if not logits or not all(math.isfinite(value) for value in logits):
            raise ValueError("Non-finite model logits")
        maximum = max(logits)
        exponentials = tuple(math.exp(value - maximum) for value in logits)
        total = math.fsum(exponentials)
        observed = dict(zip(self.classes, (value / total for value in exponentials), strict=True))
        probabilities = tuple(observed.get(label, 0.0) for label in PERSONALIZATION_TARGET_ORDER)
        index = max(range(4), key=probabilities.__getitem__)
        return PersonalizationPrediction(probabilities, PERSONALIZATION_TARGET_ORDER[index])


@dataclass(frozen=True, slots=True)
class PersonalizationTrainingResult:
    trainer_version: str
    feature_schema_version: str
    dataset_schema_version: str
    dataset_fingerprint: str
    split_cutoff: datetime
    train_count: int
    holdout_count: int
    train_class_counts: TargetDistribution
    holdout_class_counts: TargetDistribution
    readiness: TrainingReadiness
    baseline_class: ListingLabel
    baseline_metrics: PersonalizationMetrics | None
    model_metrics: PersonalizationMetrics | None
    candidate: PersonalizationCandidate
    hyperparameters: LogisticHyperparameters
    library_versions: tuple[tuple[str, str], ...]



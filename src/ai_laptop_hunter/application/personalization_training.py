"""Offline logistic training only. No runtime wiring, database access or activation."""

from __future__ import annotations

import math
import warnings
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from ai_laptop_hunter.application.personalization_dataset import (
    chronological_split,
    dataset_fingerprint,
    target_distribution,
)
from ai_laptop_hunter.application.personalization_encoding import PersonalizationFeatureEncoder
from ai_laptop_hunter.application.personalization_metrics import (
    PERSONALIZATION_TARGET_ORDER,
    PersonalizationMetrics,
    evaluate_personalization,
    majority_baseline,
)
from ai_laptop_hunter.domain.personalization import (
    PERSONALIZATION_DATASET_SCHEMA_VERSION,
    PERSONALIZATION_FEATURE_SCHEMA_VERSION,
    ListingLabel,
    PersonalizationDataset,
    PersonalizationFeatures,
    PersonalizationSplit,
    TargetDistribution,
    utc_timestamp,
)

PERSONALIZATION_TRAINER_VERSION = "1"


class TrainingReadiness(StrEnum):
    TECHNICAL_ONLY = "technical_only"
    INITIAL_CALIBRATION = "initial_calibration"
    MEANINGFUL_PERSONALIZATION = "meaningful_personalization"


class PersonalizationTrainingError(ValueError):
    """Invalid/insufficient training contract or optimizer non-convergence."""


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


class TrainPersonalizationModel:
    def execute(
        self,
        dataset: PersonalizationDataset,
        split: PersonalizationSplit,
    ) -> PersonalizationTrainingResult:
        """Consume the exact Stage7B dataset/split; validate before train-only fitting.

        Technical minimum: >=2 unique train identities and >=2 HUMAN classes.
        Empty holdout permits experimentation and returns None metrics explicitly.
        Parameters are fixed v1; holdout never selects parameters or preprocessing.
        """
        if (
            dataset.dataset_schema_version != PERSONALIZATION_DATASET_SCHEMA_VERSION
            or dataset.feature_schema_version != PERSONALIZATION_FEATURE_SCHEMA_VERSION
            or any(
                item.feature_schema_version != PERSONALIZATION_FEATURE_SCHEMA_VERSION
                for item in dataset.examples
            )
        ):
            raise PersonalizationTrainingError("Unsupported dataset/feature schema")
        if dataset.fingerprint != dataset_fingerprint(dataset.examples):
            raise PersonalizationTrainingError("Dataset fingerprint mismatch")
        if any(
            utc_timestamp(item.labelled_at) > utc_timestamp(dataset.cutoff)
            for item in dataset.examples
        ):
            raise PersonalizationTrainingError("Dataset contains events after build cutoff")
        if split != chronological_split(dataset, cutoff=split.cutoff):
            raise PersonalizationTrainingError(
                "Split does not match dataset chronological contract"
            )
        if not split.train:
            raise PersonalizationTrainingError("Train split is empty")
        labels = tuple(item.target for item in split.train)
        if len(set(labels)) < 2:
            raise PersonalizationTrainingError("Train requires at least two human target classes")
        encoder = PersonalizationFeatureEncoder.fit(tuple(item.features for item in split.train))
        parameters = LogisticHyperparameters()
        candidate, versions = _fit_candidate(encoder, split, parameters)
        baseline = majority_baseline(labels)
        human = tuple(item.target for item in split.holdout)
        predictions = tuple(
            candidate.predict(item.features).predicted_class for item in split.holdout
        )
        return PersonalizationTrainingResult(
            PERSONALIZATION_TRAINER_VERSION,
            dataset.feature_schema_version,
            dataset.dataset_schema_version,
            dataset.fingerprint,
            utc_timestamp(split.cutoff),
            len(split.train),
            len(split.holdout),
            target_distribution(split.train),
            target_distribution(split.holdout),
            training_readiness(len(split.train)),
            baseline,
            evaluate_personalization(human, (baseline,) * len(human)),
            evaluate_personalization(human, predictions),
            candidate,
            parameters,
            versions,
        )


def _fit_candidate(
    encoder: PersonalizationFeatureEncoder,
    split: PersonalizationSplit,
    parameters: LogisticHyperparameters,
) -> tuple[PersonalizationCandidate, tuple[tuple[str, str], ...]]:
    # Imported only by offline training, never the desktop startup/inference path.
    import numpy as np
    import scipy  # type: ignore[import-untyped]
    import sklearn  # type: ignore[import-untyped]
    from sklearn.exceptions import ConvergenceWarning  # type: ignore[import-untyped]
    from sklearn.linear_model import LogisticRegression  # type: ignore[import-untyped]
    from threadpoolctl import threadpool_limits  # type: ignore[import-untyped]

    matrix = np.asarray(tuple(encoder.transform(item.features) for item in split.train))
    labels = tuple(PERSONALIZATION_TARGET_ORDER.index(item.target) for item in split.train)
    model = LogisticRegression(
        solver=parameters.solver,
        C=parameters.c,
        l1_ratio=parameters.l1_ratio,
        tol=parameters.tol,
        max_iter=parameters.max_iter,
        random_state=parameters.random_state,
        fit_intercept=parameters.fit_intercept,
        class_weight=parameters.class_weight,
    )
    try:
        with warnings.catch_warnings(), threadpool_limits(limits=1):
            warnings.simplefilter("error", ConvergenceWarning)
            model.fit(matrix, labels)
    except ConvergenceWarning as error:
        raise PersonalizationTrainingError("Logistic optimizer did not converge") from error
    classes = tuple(PERSONALIZATION_TARGET_ORDER[int(index)] for index in model.classes_)
    coefficients = tuple(tuple(float(value) for value in row) for row in model.coef_)
    intercepts = tuple(float(value) for value in model.intercept_)
    if len(classes) == 2:
        weights = coefficients[0]
        intercept = intercepts[0]
        coefficients = (
            tuple(-value / 2 for value in weights),
            tuple(value / 2 for value in weights),
        )
        intercepts = (-intercept / 2, intercept / 2)
    if not all(math.isfinite(value) for row in coefficients for value in row) or not all(
        math.isfinite(value) for value in intercepts
    ):
        raise PersonalizationTrainingError("Non-finite fitted model state")
    return PersonalizationCandidate(encoder, classes, coefficients, intercepts), (
        ("scikit-learn", sklearn.__version__),
        ("numpy", np.__version__),
        ("scipy", scipy.__version__),
    )

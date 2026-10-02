"""Versioned, content-addressed Stage 7D artifact; no training imports at load time."""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import asdict, dataclass, fields
from datetime import datetime
from typing import Any, cast

from ai_laptop_hunter.application.personalization_encoding import (
    CATEGORICAL_FEATURES,
    CODE_VOCABULARIES,
    NUMERIC_FEATURES,
    PERSONALIZATION_ENCODER_VERSION,
    CategoricalEncoding,
    NumericEncoding,
    PersonalizationFeatureEncoder,
)
from ai_laptop_hunter.application.personalization_metrics import (
    PERSONALIZATION_TARGET_ORDER,
    PersonalizationMetrics,
)
from ai_laptop_hunter.application.personalization_model import (
    PERSONALIZATION_TRAINER_VERSION,
    LogisticHyperparameters,
    PersonalizationCandidate,
    PersonalizationTrainingResult,
    TrainingReadiness,
    training_readiness,
)
from ai_laptop_hunter.domain.personalization import (
    PERSONALIZATION_DATASET_SCHEMA_VERSION,
    PERSONALIZATION_FEATURE_SCHEMA_VERSION,
    ListingLabel,
    PersonalizationFeatures,
    TargetDistribution,
)

PERSONALIZATION_ARTIFACT_SCHEMA_VERSION = "1"
_MAX_ARTIFACT_BYTES = 4 * 1024 * 1024
_MAX_FEATURES = 8192
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")


class PersonalizationArtifactError(ValueError):
    """Malformed, incompatible, or modified personalization artifact."""


@dataclass(frozen=True, slots=True)
class ArtifactTrainingMetadata:
    split_cutoff: datetime
    train_count: int
    holdout_count: int
    train_class_counts: TargetDistribution


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def _pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in items:
        if key in result:
            raise PersonalizationArtifactError("Duplicate JSON key")
        result[key] = value
    return result


def _object(value: object, keys: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != keys:
        raise PersonalizationArtifactError("Invalid artifact object fields")
    return value


def _string(value: object) -> str:
    if not isinstance(value, str) or not value or len(value) > 4096:
        raise PersonalizationArtifactError("Invalid artifact string")
    return value


def _count(value: object) -> int:
    if type(value) is not int or not 0 <= value <= 10**9:
        raise PersonalizationArtifactError("Invalid artifact count")
    return value


def _number(value: object) -> float:
    if type(value) not in (int, float) or not math.isfinite(cast(float, value)):
        raise PersonalizationArtifactError("Invalid artifact number")
    return float(cast(float, value))


def _label(value: object) -> ListingLabel:
    if type(value) is not str or value not in {item.value for item in PERSONALIZATION_TARGET_ORDER}:
        raise PersonalizationArtifactError("Invalid artifact label")
    return ListingLabel(value)


def _metrics(value: object, holdout_count: int) -> None:
    if value is None:
        return
    row = _object(value, {field.name for field in fields(PersonalizationMetrics)})
    if _count(row["example_count"]) != holdout_count or holdout_count == 0:
        raise PersonalizationArtifactError("Invalid metrics example count")
    for name in ("accuracy", "balanced_accuracy", "macro_f1",
                 "catastrophic_disagreement_rate"):
        if not 0 <= _number(row[name]) <= 1:
            raise PersonalizationArtifactError("Invalid metric rate")
    if not 0 <= _number(row["mean_absolute_ordinal_distance"]) <= 3:
        raise PersonalizationArtifactError("Invalid ordinal distance")
    if _count(row["catastrophic_disagreement_count"]) > holdout_count:
        raise PersonalizationArtifactError("Invalid disagreement count")
    matrix = row["confusion_matrix"]
    if (not isinstance(matrix, list) or len(matrix) != 4
            or any(not isinstance(line, list) or len(line) != 4 for line in matrix)):
        raise PersonalizationArtifactError("Invalid confusion matrix")
    if sum(_count(cell) for line in matrix for cell in line) != holdout_count:
        raise PersonalizationArtifactError("Invalid confusion matrix count")


def _distribution(value: object, expected_count: int) -> None:
    row = _object(value, {field.name for field in fields(TargetDistribution)})
    if sum(_count(row[label.value]) for label in PERSONALIZATION_TARGET_ORDER) != expected_count:
        raise PersonalizationArtifactError("Invalid class distribution")


def _candidate(value: object, *, check_prediction: bool) -> PersonalizationCandidate:
    row = _object(value, {"encoder", "classes", "coefficients", "intercepts"})
    raw_encoder = _object(row["encoder"], {"version", "numeric", "categorical"})
    if raw_encoder["version"] != PERSONALIZATION_ENCODER_VERSION:
        raise PersonalizationArtifactError("Unsupported encoder version")
    numeric = raw_encoder["numeric"]
    categorical = raw_encoder["categorical"]
    if (not isinstance(numeric, list) or len(numeric) != len(NUMERIC_FEATURES)
            or not isinstance(categorical, list)
            or len(categorical) != len(CATEGORICAL_FEATURES)):
        raise PersonalizationArtifactError("Invalid encoder dimensions")
    numeric_state = []
    for name, item in zip(NUMERIC_FEATURES, numeric, strict=True):
        item = _object(item, {"name", "imputation", "mean", "scale"})
        if item["name"] != name:
            raise PersonalizationArtifactError("Invalid numeric feature order")
        scale = _number(item["scale"])
        if scale <= 0:
            raise PersonalizationArtifactError("Invalid numeric scale")
        numeric_state.append(NumericEncoding(name, _number(item["imputation"]),
                                             _number(item["mean"]), scale))
    categorical_state = []
    for name, item in zip(CATEGORICAL_FEATURES, categorical, strict=True):
        item = _object(item, {"name", "categories"})
        categories = item["categories"]
        if (item["name"] != name or not isinstance(categories, list)
                or len(categories) > _MAX_FEATURES
                or any(type(category) is not str or not category or len(category) > 256
                       for category in categories)
                or categories != sorted(set(categories))):
            raise PersonalizationArtifactError("Invalid categorical vocabulary")
        categorical_state.append(CategoricalEncoding(name, tuple(categories)))
    encoder = PersonalizationFeatureEncoder(PERSONALIZATION_ENCODER_VERSION,
                                            tuple(numeric_state), tuple(categorical_state))
    width = len(encoder.feature_names)
    if width > _MAX_FEATURES:
        raise PersonalizationArtifactError("Encoder feature width exceeds limit")
    classes = row["classes"]
    if (not isinstance(classes, list) or not 2 <= len(classes) <= 4
            or classes != [label.value for label in PERSONALIZATION_TARGET_ORDER
                           if label.value in classes]):
        raise PersonalizationArtifactError("Invalid trained classes")
    trained = tuple(_label(item) for item in classes)
    weights = row["coefficients"]
    intercepts = row["intercepts"]
    if (not isinstance(weights, list) or len(weights) != len(trained)
            or not isinstance(intercepts, list) or len(intercepts) != len(trained)):
        raise PersonalizationArtifactError("Invalid coefficient row or intercept count")
    if any(not isinstance(line, list) or len(line) != width for line in weights):
        raise PersonalizationArtifactError("Invalid coefficient width")
    candidate = PersonalizationCandidate(encoder, trained,
                                         tuple(tuple(_number(cell) for cell in line)
                                               for line in weights),
                                         tuple(_number(item) for item in intercepts))
    if not check_prediction:
        # Read-side ranking validates frozen state but must never run fresh inference.
        return candidate
    # Exercise the existing pure prediction path, including the fixed code vocabulary.
    defaults: dict[str, Any] = {field.name: None for field in fields(PersonalizationFeatures)}
    defaults.update(liquidity="unknown", condition_confidence="low", condition_risk="unknown",
                    seller_risk="unknown", city_key="unknown", condition_signals=(),
                    condition_reason_codes=(), condition_conflicts=())
    prediction = candidate.predict(PersonalizationFeatures(**defaults))
    if not math.isclose(sum(prediction.probabilities), 1.0, abs_tol=1e-12):
        raise PersonalizationArtifactError("Candidate cannot produce probabilities")
    return candidate


def _validate(content: object, *, check_prediction: bool) -> PersonalizationCandidate:
    row = _object(content, {"schema_version", "trainer_version", "feature_schema_version",
                            "dataset_schema_version", "dataset_fingerprint", "split_cutoff",
                            "train_count", "holdout_count", "train_class_counts",
                            "holdout_class_counts", "readiness", "baseline_class",
                            "baseline_metrics", "model_metrics", "candidate",
                            "hyperparameters", "library_versions", "code_vocabularies",
                            "feature_names"})
    for field, expected in (("schema_version", PERSONALIZATION_ARTIFACT_SCHEMA_VERSION),
                            ("trainer_version", PERSONALIZATION_TRAINER_VERSION),
                            ("feature_schema_version", PERSONALIZATION_FEATURE_SCHEMA_VERSION),
                            ("dataset_schema_version", PERSONALIZATION_DATASET_SCHEMA_VERSION)):
        if row[field] != expected:
            raise PersonalizationArtifactError(f"Unsupported {field}")
    if type(row["dataset_fingerprint"]) is not str or not _SHA256.fullmatch(
            row["dataset_fingerprint"]):
        raise PersonalizationArtifactError("Invalid dataset fingerprint")
    try:
        cutoff = datetime.fromisoformat(_string(row["split_cutoff"]))
    except ValueError as error:
        raise PersonalizationArtifactError("Invalid split cutoff") from error
    if cutoff.tzinfo is None or cutoff.utcoffset() is None:
        raise PersonalizationArtifactError("Split cutoff must be timezone aware")
    train_count = _count(row["train_count"])
    holdout_count = _count(row["holdout_count"])
    if train_count < 2 or row["readiness"] != training_readiness(train_count).value:
        raise PersonalizationArtifactError("Invalid readiness or train count")
    _distribution(row["train_class_counts"], train_count)
    _distribution(row["holdout_class_counts"], holdout_count)
    _label(row["baseline_class"])
    _metrics(row["baseline_metrics"], holdout_count)
    _metrics(row["model_metrics"], holdout_count)
    if (row["baseline_metrics"] is None) != (holdout_count == 0) or (
        (row["model_metrics"] is None) != (holdout_count == 0)
    ):
        raise PersonalizationArtifactError("Invalid absent holdout metrics")
    if row["hyperparameters"] != asdict(LogisticHyperparameters()):
        raise PersonalizationArtifactError("Unsupported hyperparameters")
    versions = row["library_versions"]
    if (not isinstance(versions, list) or len(versions) != 3
            or [item[0] for item in versions if isinstance(item, list) and len(item) == 2]
            != ["scikit-learn", "numpy", "scipy"]):
        raise PersonalizationArtifactError("Invalid library versions")
    for item in versions:
        _string(item[1])
    if row["code_vocabularies"] != [[name, list(codes)] for name, codes in CODE_VOCABULARIES]:
        raise PersonalizationArtifactError("Unsupported code vocabulary")
    candidate = _candidate(row["candidate"], check_prediction=check_prediction)
    trained_from_counts = tuple(
        label for label in PERSONALIZATION_TARGET_ORDER
        if row["train_class_counts"][label.value] > 0
    )
    if candidate.classes != trained_from_counts or row["baseline_class"] != max(
        PERSONALIZATION_TARGET_ORDER,
        key=lambda label: row["train_class_counts"][label.value],
    ).value:
        raise PersonalizationArtifactError("Candidate classes or baseline contradict train labels")
    if row["feature_names"] != list(candidate.encoder.feature_names):
        raise PersonalizationArtifactError("Invalid feature schema columns")
    return candidate


@dataclass(frozen=True, slots=True)
class PersonalizationArtifact:
    artifact_id: str
    canonical_bytes: bytes
    candidate: PersonalizationCandidate

    @property
    def readiness(self) -> TrainingReadiness:
        return TrainingReadiness(json.loads(self.canonical_bytes)["content"]["readiness"])

    @property
    def holdout_metrics(self) -> PersonalizationMetrics | None:
        """Persisted descriptive metrics; never fit or predict for a status display."""
        row = json.loads(self.canonical_bytes)["content"]["model_metrics"]
        if row is None:
            return None
        row["confusion_matrix"] = tuple(tuple(line) for line in row["confusion_matrix"])
        return PersonalizationMetrics(**row)

    @property
    def training_metadata(self) -> ArtifactTrainingMetadata:
        """Read existing validated metadata without changing the artifact schema/identity."""
        checked = self.from_bytes(self.canonical_bytes, check_prediction=False)
        content = json.loads(checked.canonical_bytes)["content"]
        return ArtifactTrainingMetadata(
            datetime.fromisoformat(content["split_cutoff"]),
            content["train_count"],
            content["holdout_count"],
            TargetDistribution(**content["train_class_counts"]),
        )

    @classmethod
    def from_training_result(cls, result: PersonalizationTrainingResult) -> PersonalizationArtifact:
        content = asdict(result)
        content["schema_version"] = PERSONALIZATION_ARTIFACT_SCHEMA_VERSION
        content["split_cutoff"] = result.split_cutoff.isoformat()
        content["code_vocabularies"] = CODE_VOCABULARIES
        content["feature_names"] = result.candidate.encoder.feature_names
        try:
            raw = _canonical(content)
        except (TypeError, ValueError, UnicodeError) as error:
            raise PersonalizationArtifactError("Training result cannot be serialized") from error
        return cls.from_bytes(_canonical({"artifact_id": hashlib.sha256(raw).hexdigest(),
                                          "content": content}))

    @classmethod
    def from_bytes(cls, raw: bytes, *, check_prediction: bool = True) -> PersonalizationArtifact:
        if len(raw) > _MAX_ARTIFACT_BYTES:
            raise PersonalizationArtifactError("Artifact exceeds size limit")
        try:
            envelope = _object(json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs,
                                          parse_constant=lambda _: (_ for _ in ()).throw(
                                              PersonalizationArtifactError("Non-finite JSON"))),
                               {"artifact_id", "content"})
            candidate = _validate(envelope["content"], check_prediction=check_prediction)
            content = _canonical(envelope["content"])
            artifact_id = hashlib.sha256(content).hexdigest()
            if envelope["artifact_id"] != artifact_id:
                raise PersonalizationArtifactError("Artifact checksum mismatch")
            canonical = _canonical(envelope)
            if raw != canonical:
                raise PersonalizationArtifactError("Non-canonical artifact JSON")
        except (UnicodeError, json.JSONDecodeError, TypeError, ValueError, OverflowError,
                KeyError, RecursionError) as error:
            raise PersonalizationArtifactError("Invalid personalization artifact") from error
        return cls(artifact_id, canonical, candidate)

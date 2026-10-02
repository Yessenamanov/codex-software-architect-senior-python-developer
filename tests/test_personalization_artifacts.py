"""Synthetic Stage 7D artifact integrity and lifecycle tests."""

from __future__ import annotations

import hashlib
import json
import math
import os
from dataclasses import fields, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from ai_laptop_hunter.application.personalization_artifact import (
    PersonalizationArtifact,
    PersonalizationArtifactError,
)
from ai_laptop_hunter.application.personalization_encoding import PersonalizationFeatureEncoder
from ai_laptop_hunter.application.personalization_metrics import evaluate_personalization
from ai_laptop_hunter.application.personalization_training import (
    LogisticHyperparameters,
    PersonalizationCandidate,
    PersonalizationTrainingResult,
    TrainingReadiness,
)
from ai_laptop_hunter.domain.personalization import (
    ListingLabel,
    PersonalizationFeatures,
    TargetDistribution,
)
from ai_laptop_hunter.infrastructure.personalization_artifacts import (
    PersonalizationArtifactStore,
    PersonalizationStoreError,
)


def _features() -> PersonalizationFeatures:
    values: dict[str, Any] = {field.name: None for field in fields(PersonalizationFeatures)}
    values.update(liquidity="unknown", condition_confidence="low", condition_risk="unknown",
                  seller_risk="unknown", city_key="ekibastuz", condition_signals=(),
                  condition_reason_codes=(), condition_conflicts=())
    return PersonalizationFeatures(**values)


def _result() -> PersonalizationTrainingResult:
    encoder = PersonalizationFeatureEncoder.fit((_features(),))
    width = len(encoder.feature_names)
    candidate = PersonalizationCandidate(encoder, (ListingLabel.HOT, ListingLabel.BAD),
                                         ((0.0,) * width, (0.0,) * width), (0.0, 0.0))
    return PersonalizationTrainingResult(
        "1", "1", "1", "a" * 64, datetime(2026, 9, 1, tzinfo=UTC), 2, 0,
        TargetDistribution(hot=1, bad=1), TargetDistribution(),
        TrainingReadiness.TECHNICAL_ONLY, ListingLabel.HOT, None, None, candidate,
        LogisticHyperparameters(), (("scikit-learn", "1.9.1"), ("numpy", "2.0"),
                                    ("scipy", "1.0")),
    )


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def _mutate(artifact: PersonalizationArtifact, change: str, value: object,
            *, checksum: bool = True) -> bytes:
    envelope = json.loads(artifact.canonical_bytes)
    target = envelope["content"]
    parts = change.split("/")
    for part in parts[:-1]:
        target = target[int(part)] if isinstance(target, list) else target[part]
    if isinstance(target, list):
        target[int(parts[-1])] = value
    else:
        target[parts[-1]] = value
    if checksum:
        envelope["artifact_id"] = hashlib.sha256(_canonical(envelope["content"])).hexdigest()
    return _canonical(envelope)


def test_result_artifact_roundtrip_prediction_and_identity() -> None:
    result = _result()
    artifact = PersonalizationArtifact.from_training_result(result)
    loaded = PersonalizationArtifact.from_bytes(artifact.canonical_bytes)
    assert loaded.candidate == result.candidate
    assert loaded.candidate.predict(_features()) == result.candidate.predict(_features())
    assert loaded.artifact_id == artifact.artifact_id
    assert loaded.canonical_bytes == artifact.canonical_bytes
    assert (PersonalizationArtifact.from_training_result(_result()).artifact_id
            == artifact.artifact_id)
    assert b'"baseline_metrics":null' in artifact.canonical_bytes


def test_meaningful_changes_change_identity_and_clock_does_not() -> None:
    result = _result()
    first = PersonalizationArtifact.from_training_result(result)
    candidate = result.candidate
    coefficients = (tuple(1.0 if i == 0 else 0.0 for i in range(
        len(candidate.encoder.feature_names))), candidate.coefficients[1])
    changed = replace(result, candidate=replace(candidate, coefficients=coefficients))
    assert PersonalizationArtifact.from_training_result(changed).artifact_id != first.artifact_id
    assert PersonalizationArtifact.from_training_result(
        replace(result, dataset_fingerprint="b" * 64)).artifact_id != first.artifact_id
    # There is no save time or path in artifact content.
    assert PersonalizationArtifact.from_training_result(result).artifact_id == first.artifact_id


def test_holdout_metrics_preserved_in_canonical_order() -> None:
    original = _result()
    labels = (ListingLabel.HOT, ListingLabel.BAD)
    baseline = evaluate_personalization(labels, (ListingLabel.HOT,) * 2)
    model = evaluate_personalization(labels, labels)
    result = replace(original, holdout_count=2,
                     holdout_class_counts=TargetDistribution(hot=1, bad=1),
                     baseline_metrics=baseline, model_metrics=model)
    artifact = PersonalizationArtifact.from_training_result(result)
    content = json.loads(artifact.canonical_bytes)["content"]
    assert content["baseline_metrics"]["confusion_matrix"] == [
        [1, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [1, 0, 0, 0]
    ]
    assert content["model_metrics"]["confusion_matrix"] == [
        [1, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 1]
    ]
    assert PersonalizationArtifact.from_bytes(artifact.canonical_bytes).canonical_bytes == (
        artifact.canonical_bytes
    )


@pytest.mark.parametrize(
    "path,value",
    [
        ("schema_version", "2"),
        ("trainer_version", "2"),
        ("feature_schema_version", "2"),
        ("dataset_schema_version", "2"),
        ("candidate/encoder/version", "2"),
        ("candidate/classes", ["hot", "invalid"]),
        ("candidate/classes", ["hot", "hot"]),
        ("candidate/classes", ["hot"]),
        ("candidate/coefficients", [[0.0]]),
        ("candidate/intercepts", [0.0]),
        ("candidate/coefficients/0", [0.0]),
        ("candidate/intercepts/0", float("nan")),
        ("candidate/intercepts/0", float("inf")),
        ("candidate/encoder/numeric/0/scale", 0.0),
        ("candidate/encoder/categorical/0/categories", ["z", "a"]),
        ("code_vocabularies", []),
        ("feature_names", []),
    ],
)
@pytest.mark.parametrize("check_prediction", [True, False])
def test_invalid_contract_rejected(path: str, value: object, check_prediction: bool) -> None:
    artifact = PersonalizationArtifact.from_training_result(_result())
    if isinstance(value, float) and not math.isfinite(value):
        envelope = json.loads(artifact.canonical_bytes)
        target = envelope["content"]
        for part in path.split("/")[:-1]:
            target = target[int(part)] if isinstance(target, list) else target[part]
        if isinstance(target, list):
            target[int(path.split("/")[-1])] = value
        else:
            target[path.split("/")[-1]] = value
        raw = json.dumps(envelope).encode("utf-8")
    else:
        raw = _mutate(artifact, path, value)
    with pytest.raises(PersonalizationArtifactError):
        PersonalizationArtifact.from_bytes(raw, check_prediction=check_prediction)


@pytest.mark.parametrize("check_prediction", [True, False])
def test_malformed_checksum_and_noncanonical_rejected(check_prediction: bool) -> None:
    artifact = PersonalizationArtifact.from_training_result(_result())
    for raw in (b"{bad", _mutate(artifact, "dataset_fingerprint", "b" * 64, checksum=False),
                artifact.canonical_bytes + b" ", b'{"artifact_id":1,"artifact_id":2}'):
        with pytest.raises(PersonalizationArtifactError):
            PersonalizationArtifact.from_bytes(raw, check_prediction=check_prediction)


def test_store_immutable_idempotent_and_rejects_corruption(tmp_path: Path) -> None:
    artifact = PersonalizationArtifact.from_training_result(_result())
    store = PersonalizationArtifactStore(tmp_path)
    assert store.list_ids() == ()
    assert store.selection().selected_artifact_id is None
    assert store.save(artifact) == store.save(artifact) == artifact.artifact_id
    assert store.list_ids() == (artifact.artifact_id,)
    assert store.load(artifact.artifact_id).candidate == artifact.candidate
    target = tmp_path / "personalization" / "artifacts" / f"{artifact.artifact_id}.json"
    target.write_bytes(b"corrupt")
    with pytest.raises(PersonalizationStoreError):
        store.save(artifact)
    with pytest.raises(PersonalizationStoreError):
        store.load(artifact.artifact_id)
    with pytest.raises(PersonalizationStoreError):
        store.load("../escape")


def test_selection_rollback_is_stack_and_does_not_remove_artifacts(tmp_path: Path) -> None:
    store = PersonalizationArtifactStore(tmp_path)
    a = PersonalizationArtifact.from_training_result(_result())
    b = PersonalizationArtifact.from_training_result(replace(_result(),
                                                           dataset_fingerprint="b" * 64))
    store.save(a)
    store.save(b)
    with pytest.raises(PersonalizationStoreError, match="No previous"):
        store.rollback()
    with pytest.raises(PersonalizationStoreError):
        store.select("c" * 64)
    assert store.selection().selected_artifact_id is None
    assert store.select(a.artifact_id).history == (None,)
    assert store.select(a.artifact_id).history == (None,)
    assert store.select(b.artifact_id).history == (None, a.artifact_id)
    assert store.rollback().selected_artifact_id == a.artifact_id
    assert store.rollback().selected_artifact_id is None
    assert store.list_ids() == tuple(sorted((a.artifact_id, b.artifact_id)))
    with pytest.raises(PersonalizationStoreError, match="No previous"):
        store.rollback()


def test_selection_corruption_and_corrupt_artifact_fail_closed(tmp_path: Path) -> None:
    store = PersonalizationArtifactStore(tmp_path)
    artifact = PersonalizationArtifact.from_training_result(_result())
    store.save(artifact)
    target = tmp_path / "personalization" / "artifacts" / f"{artifact.artifact_id}.json"
    target.write_bytes(b"bad")
    with pytest.raises(PersonalizationStoreError):
        store.select(artifact.artifact_id)
    state = tmp_path / "personalization" / "selection.json"
    state.write_text("{bad", encoding="utf-8")
    with pytest.raises(PersonalizationStoreError):
        store.selection()


def test_failed_atomic_writes_leave_no_accepted_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = PersonalizationArtifactStore(tmp_path)
    artifact = PersonalizationArtifact.from_training_result(_result())

    def fail_link(_source: object, _target: object) -> None:
        raise OSError("simulated link failure")

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", fail_link)
        with pytest.raises(OSError, match="simulated"):
            store.save(artifact)
    assert store.list_ids() == ()
    assert not tuple((tmp_path / "personalization" / "artifacts").glob("*.tmp"))

    store.save(artifact)

    def fail_replace(_source: object, _target: object) -> None:
        raise OSError("simulated replace failure")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_replace)
        with pytest.raises(OSError, match="simulated"):
            store.select(artifact.artifact_id)
    assert store.selection().selected_artifact_id is None
    assert not tuple((tmp_path / "personalization").glob("*.tmp"))


def test_duplicate_selection_keys_fail_closed(tmp_path: Path) -> None:
    state = tmp_path / "personalization" / "selection.json"
    state.parent.mkdir(parents=True)
    state.write_text('{"schema_version":"1","schema_version":"1",'
                     '"selected_artifact_id":null,"history":[]}', encoding="utf-8")
    with pytest.raises(PersonalizationStoreError):
        PersonalizationArtifactStore(tmp_path).selection()

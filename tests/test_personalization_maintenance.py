"""Stage 9 explicit orchestration, same-holdout isolation and inert candidate lifecycle."""

from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import fields, replace
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from test_deal_evaluation_persistence import NOW
from test_personalization_artifacts import _features, _result
from test_personalization_dataset import CUTOFF
from test_personalization_dataset import database as database  # noqa: F401
from test_personalization_training import SPLIT_AT, _dataset
from test_shadow_personalization import _snapshot

from ai_laptop_hunter.application.personalization_artifact import (
    ArtifactTrainingMetadata,
    PersonalizationArtifact,
)
from ai_laptop_hunter.application.personalization_dataset import (
    BuildPersonalizationDataset,
    chronological_split,
)
from ai_laptop_hunter.application.personalization_health import (
    describe_data_growth,
    target_distribution_distance,
)
from ai_laptop_hunter.application.personalization_maintenance import (
    ComparisonStatus,
    RetrainPersonalizationManually,
    compare_candidate,
    metric_deltas,
)
from ai_laptop_hunter.application.personalization_metrics import evaluate_personalization
from ai_laptop_hunter.application.personalization_model import (
    PersonalizationCandidate,
    PersonalizationPrediction,
)
from ai_laptop_hunter.application.personalization_training import TrainPersonalizationModel
from ai_laptop_hunter.domain.personalization import (
    HumanLearningRow,
    ListingLabel,
    PersonalizationFeatures,
    TargetDistribution,
)
from ai_laptop_hunter.infrastructure.personalization_artifacts import PersonalizationArtifactStore
from ai_laptop_hunter.infrastructure.repositories.personalization import (
    SQLitePersonalizationRepository,
)

ROOT = Path(__file__).resolve().parents[1]


def test_manual_pipeline_exact_dataset_split_durable_candidate_no_selection(
    database: sqlite3.Connection, tmp_path: Path
) -> None:
    repository = SQLitePersonalizationRepository(database)
    store = PersonalizationArtifactStore(tmp_path)
    expected = BuildPersonalizationDataset(repository).execute(cutoff=CUTOFF)
    split = chronological_split(expected, cutoff=NOW + timedelta(days=4))
    before = _snapshot(database)
    original = TrainPersonalizationModel.execute
    with patch.object(
        TrainPersonalizationModel, "execute", autospec=True, side_effect=original
    ) as fit:
        result = RetrainPersonalizationManually(repository, store).execute(
            dataset_cutoff=CUTOFF, split_cutoff=split.cutoff
        )
    assert fit.call_count == 1
    assert fit.call_args.args[1:] == (expected, split)
    assert result.training.dataset_fingerprint == expected.fingerprint
    assert (result.training.train_count, result.training.holdout_count) == (2, 2)
    assert result.training.holdout_class_counts == TargetDistribution(hot=1, bad=1)
    assert result.training.model_metrics is not None
    assert result.training.baseline_metrics is not None
    restarted = PersonalizationArtifactStore(tmp_path)
    loaded = restarted.load(result.candidate_artifact_id)
    assert loaded.candidate == result.training.candidate
    assert restarted.selection().selected_artifact_id is None
    assert not (tmp_path / "personalization/selection.json").exists()
    assert result.selected_artifact_id is None
    assert result.comparison.status == ComparisonStatus.UNAVAILABLE
    assert result.comparison.reason == "no_selected_artifact"
    assert result.data_growth.selected_train_count is None
    assert _snapshot(database) == before


def test_existing_selection_unchanged_explicit_select_and_rollback(
    database: sqlite3.Connection, tmp_path: Path
) -> None:
    store = PersonalizationArtifactStore(tmp_path)
    selected = PersonalizationArtifact.from_training_result(_result())
    store.select(store.save(selected))
    path = tmp_path / "personalization/selection.json"
    before = path.read_bytes()
    result = RetrainPersonalizationManually(
        SQLitePersonalizationRepository(database), store
    ).execute(dataset_cutoff=CUTOFF, split_cutoff=NOW + timedelta(days=4))
    assert result.selected_artifact_id == selected.artifact_id
    assert path.read_bytes() == before
    assert result.comparison.status == ComparisonStatus.AVAILABLE
    dataset = BuildPersonalizationDataset(SQLitePersonalizationRepository(database)).execute(
        cutoff=CUTOFF
    )
    holdout = chronological_split(dataset, cutoff=result.training.split_cutoff).holdout
    human = tuple(item.target for item in holdout)
    assert result.training.model_metrics == evaluate_personalization(
        human,
        tuple(result.training.candidate.predict(item.features).predicted_class for item in holdout),
    )
    expected = evaluate_personalization(
        human, tuple(selected.candidate.predict(item.features).predicted_class for item in holdout)
    )
    assert result.comparison.selected_metrics == expected
    assert result.comparison.candidate_minus_selected == metric_deltas(
        result.training.model_metrics, expected
    )
    assert (
        store.select(result.candidate_artifact_id).selected_artifact_id
        == result.candidate_artifact_id
    )
    assert store.rollback().selected_artifact_id == selected.artifact_id
    assert store.list_ids() == tuple(sorted((selected.artifact_id, result.candidate_artifact_id)))


@pytest.mark.parametrize("failure", ["selection", "missing", "corrupt", "incompatible"])
def test_selected_state_failure_preserves_candidate_and_selection_bytes(
    database: sqlite3.Connection, tmp_path: Path, failure: str
) -> None:
    store = PersonalizationArtifactStore(tmp_path)
    selected = PersonalizationArtifact.from_training_result(_result())
    store.select(store.save(selected))
    path = tmp_path / "personalization/selection.json"
    artifact_path = tmp_path / "personalization/artifacts" / f"{selected.artifact_id}.json"
    if failure == "selection":
        path.write_text('{"invalid":true}', encoding="utf-8")
    elif failure == "missing":
        artifact_path.unlink()
    elif failure == "corrupt":
        artifact_path.write_bytes(b"broken artifact")
    else:
        content = json.loads(artifact_path.read_bytes())
        content["content"]["feature_schema_version"] = "future"
        artifact_path.write_text(json.dumps(content), encoding="utf-8")
    before = path.read_bytes()
    result = RetrainPersonalizationManually(
        SQLitePersonalizationRepository(database), store
    ).execute(dataset_cutoff=CUTOFF, split_cutoff=NOW + timedelta(days=4))
    assert store.load(result.candidate_artifact_id).candidate == result.training.candidate
    assert result.comparison.status == ComparisonStatus.UNAVAILABLE
    assert result.comparison.selected_metrics is None
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "offset,status",
    [
        (-1, ComparisonStatus.NOT_COMPARABLE),
        (0, ComparisonStatus.AVAILABLE),
        (1, ComparisonStatus.AVAILABLE),
    ],
)
def test_current_split_earlier_equal_later_than_selected(
    offset: int, status: ComparisonStatus, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset = _dataset()
    split = chronological_split(dataset, cutoff=SPLIT_AT + timedelta(days=offset))
    training = TrainPersonalizationModel().execute(dataset, split)
    selected = _result().candidate
    metadata = ArtifactTrainingMetadata(SPLIT_AT, 2, 0, TargetDistribution(hot=1, bad=1))
    calls: list[PersonalizationFeatures] = []
    original = PersonalizationCandidate.predict

    def observed(
        self: PersonalizationCandidate, features: PersonalizationFeatures
    ) -> PersonalizationPrediction:
        calls.append(features)
        return original(self, features)

    monkeypatch.setattr(PersonalizationCandidate, "predict", observed)
    comparison = compare_candidate(training, split, selected, metadata, ())
    assert comparison.status == status
    assert calls == ([item.features for item in split.holdout] if offset >= 0 else [])
    if offset < 0:
        assert comparison.selected_metrics is None


@pytest.mark.parametrize(
    "metadata",
    [None, ArtifactTrainingMetadata(datetime(2026, 9, 1), 2, 0, TargetDistribution(hot=1, bad=1))],
)
def test_insufficient_temporal_metadata_not_comparable(
    metadata: ArtifactTrainingMetadata | None,
) -> None:
    dataset = _dataset()
    split = chronological_split(dataset, cutoff=SPLIT_AT)
    training = TrainPersonalizationModel().execute(dataset, split)
    comparison = compare_candidate(training, split, _result().candidate, metadata, ())
    assert comparison.status == ComparisonStatus.NOT_COMPARABLE
    assert comparison.selected_metrics is None
    assert comparison.candidate_minus_selected is None


@pytest.mark.parametrize("mismatch", ["split", "dataset"])
def test_comparison_rejects_metrics_from_another_split_or_dataset(mismatch: str) -> None:
    dataset = _dataset()
    split = chronological_split(dataset, cutoff=SPLIT_AT)
    training = TrainPersonalizationModel().execute(dataset, split)
    if mismatch == "split":
        split = chronological_split(dataset, cutoff=SPLIT_AT + timedelta(days=1))
    else:
        training = replace(training, dataset_fingerprint="f" * 64)
    with pytest.raises(ValueError, match="must match"):
        compare_candidate(training, split, _result().candidate, None, ())


def test_invalid_manual_cutoff_fails_before_read_or_save(tmp_path: Path) -> None:
    class Source:
        def learning_rows(self) -> tuple[HumanLearningRow, ...]:
            raise AssertionError("Invalid cutoff must fail before reading source")

    store = PersonalizationArtifactStore(tmp_path)
    with pytest.raises(ValueError, match="timezone"):
        RetrainPersonalizationManually(Source(), store).execute(
            dataset_cutoff=datetime(2026, 10, 1), split_cutoff=SPLIT_AT
        )
    assert store.list_ids() == ()


def test_late_relabel_of_selected_train_identity_cannot_be_holdout(
    database: sqlite3.Connection, tmp_path: Path
) -> None:
    store = PersonalizationArtifactStore(tmp_path)
    selected = PersonalizationArtifact.from_training_result(
        replace(_result(), split_cutoff=NOW + timedelta(days=3))
    )
    store.select(store.save(selected))
    result = RetrainPersonalizationManually(
        SQLitePersonalizationRepository(database), store
    ).execute(dataset_cutoff=CUTOFF, split_cutoff=NOW + timedelta(days=4))
    assert result.comparison.status == ComparisonStatus.NOT_COMPARABLE
    assert result.comparison.reason == "possible_selected_train_identity"
    assert store.load(result.candidate_artifact_id)
    assert store.selection().selected_artifact_id == selected.artifact_id


def test_empty_holdout_retains_none_metrics(database: sqlite3.Connection, tmp_path: Path) -> None:
    store = PersonalizationArtifactStore(tmp_path)
    store.select(store.save(PersonalizationArtifact.from_training_result(_result())))
    result = RetrainPersonalizationManually(
        SQLitePersonalizationRepository(database), store
    ).execute(dataset_cutoff=CUTOFF, split_cutoff=CUTOFF + timedelta(days=1))
    assert result.training.holdout_count == 0
    assert result.training.model_metrics is result.training.baseline_metrics is None
    assert result.comparison.status == ComparisonStatus.AVAILABLE
    assert result.comparison.selected_metrics is None
    assert result.comparison.candidate_minus_selected is None


def test_exact_metric_deltas_and_no_decision_fields() -> None:
    hot, bad = ListingLabel.HOT, ListingLabel.BAD
    candidate = evaluate_personalization((hot, bad), (hot, bad))
    selected = evaluate_personalization((hot, bad), (bad, hot))
    delta = metric_deltas(candidate, selected)
    assert delta is not None
    assert delta.accuracy == delta.balanced_accuracy == 1
    assert delta.macro_f1 == 0.5
    assert delta.mean_absolute_ordinal_distance == -3
    assert delta.catastrophic_disagreement_count == -2
    assert delta.catastrophic_disagreement_rate == -1
    assert delta.confusion_matrix == ((1, 0, 0, -1), (0, 0, 0, 0), (0, 0, 0, 0), (-1, 0, 0, 1))
    assert metric_deltas(None, selected) is None
    from ai_laptop_hunter.application.personalization_maintenance import (
        CandidateComparison,
        ManualRetrainingResult,
    )

    for cls in (CandidateComparison, ManualRetrainingResult):
        assert not {"winner", "promote", "recommendation", "score", "tier"}.intersection(
            field.name for field in fields(cls)
        )


@pytest.mark.parametrize(
    "left,right,expected",
    [
        (TargetDistribution(hot=1), TargetDistribution(hot=10), 0.0),
        (TargetDistribution(hot=1), TargetDistribution(bad=1), 1.0),
        (TargetDistribution(hot=2, bad=2), TargetDistribution(hot=3, bad=1), 0.25),
        (TargetDistribution(), TargetDistribution(hot=1), None),
        (TargetDistribution(hot=1), TargetDistribution(), None),
    ],
)
def test_descriptive_total_variation(
    left: TargetDistribution, right: TargetDistribution, expected: float | None
) -> None:
    assert target_distribution_distance(left, right) == expected


def test_growth_distributions_and_utc_cutoffs() -> None:
    selected = ArtifactTrainingMetadata(SPLIT_AT, 4, 1, TargetDistribution(hot=2, bad=2))
    current = ArtifactTrainingMetadata(
        SPLIT_AT + timedelta(days=1), 8, 3, TargetDistribution(hot=6, bad=2)
    )
    growth = describe_data_growth(selected, current)
    assert (growth.selected_train_count, growth.current_train_count) == (4, 8)
    assert growth.train_count_change == 4
    assert growth.usable_label_count_change == 6
    assert growth.selected_train_targets == selected.train_class_counts
    assert growth.current_train_targets == current.train_class_counts
    assert growth.target_distribution_total_variation == 0.25
    assert growth.selected_split_cutoff == SPLIT_AT
    assert growth.current_split_cutoff == current.split_cutoff
    assert describe_data_growth(None, current).target_distribution_total_variation is None


def test_manual_service_has_no_runtime_importers_or_triggers() -> None:
    # Startup, worker, collector and label-write paths must never import manual maintenance.
    for path in (ROOT / "src").rglob("*.py"):
        if path.name == "personalization_maintenance.py":
            continue
        assert "personalization_maintenance" not in path.read_text(encoding="utf-8"), str(path)
    source = (ROOT / "src/ai_laptop_hunter/application/personalization_maintenance.py").read_text(
        encoding="utf-8"
    )
    assert ".select(" not in source and ".rollback(" not in source
    assert not any(token in source for token in ("Thread(", "Timer(", "schedule.", "watchdog"))


@pytest.mark.parametrize(
    "train_classes",
    [
        (ListingLabel.HOT, ListingLabel.BAD),
        tuple(ListingLabel),
    ],
)
def test_explanation_reconciles_exact_encoder_logits_and_prediction(
    train_classes: tuple[ListingLabel, ...],
) -> None:
    dataset = _dataset(train_classes=train_classes)
    training = TrainPersonalizationModel().execute(
        dataset, chronological_split(dataset, cutoff=SPLIT_AT)
    )
    model = training.candidate
    features = dataset.examples[-1].features
    explanation = model.explain(features)
    assert explanation == model.explain(features)
    assert explanation.prediction == model.predict(features)
    assert explanation.feature_names == model.encoder.feature_names
    assert explanation.encoded_values == model.encoder.transform(features)
    for index, row in enumerate(explanation.classes):
        assert row.label == model.classes[index]
        assert row.intercept == model.intercepts[index]
        products = tuple(
            weight * value
            for weight, value in zip(
                model.coefficients[index], model.encoder.transform(features), strict=True
            )
        )
        assert row.contributions == products
        assert row.intercept + math.fsum(products) == pytest.approx(row.logit, abs=1e-12)
    logits = tuple(row.logit for row in explanation.classes)
    exponentials = tuple(math.exp(value - max(logits)) for value in logits)
    normalized = dict(
        zip(model.classes, (value / math.fsum(exponentials) for value in exponentials), strict=True)
    )
    assert explanation.prediction.probabilities == pytest.approx(
        tuple(normalized.get(label, 0.0) for label in ListingLabel), abs=1e-12
    )


def test_contributor_ties_use_encoder_order_and_zero_is_omitted() -> None:
    model = _result().candidate
    features = _features()
    encoded = model.encoder.transform(features)
    active = [i for i, value in enumerate(encoded) if value == 1][:4]
    weights = [0.0] * len(encoded)
    for index, amount in zip(active, (2.0, 2.0, -3.0, -3.0), strict=True):
        weights[index] = amount
    model = replace(model, coefficients=(tuple(weights), tuple(weights)))
    row = model.explain(features, top_count=1).classes[0]
    assert row.top_positive == ((model.encoder.feature_names[active[0]], 2.0),)
    assert row.top_negative == ((model.encoder.feature_names[active[2]], -3.0),)
    assert model.explain(features, top_count=0).classes[0].top_positive == ()
    with pytest.raises(ValueError):
        model.explain(features, top_count=-1)

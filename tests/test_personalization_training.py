"""Stage7C synthetic training, untouched holdout and canonical prediction contract."""

from __future__ import annotations

import math
from dataclasses import FrozenInstanceError, fields, replace
from datetime import UTC, datetime, timedelta
from typing import NoReturn

import numpy as np
import pytest
from sklearn.exceptions import ConvergenceWarning  # type: ignore[import-untyped]
from sklearn.linear_model import LogisticRegression  # type: ignore[import-untyped]

from ai_laptop_hunter.application.personalization_dataset import (
    chronological_split,
    dataset_fingerprint,
    target_distribution,
)
from ai_laptop_hunter.application.personalization_encoding import (
    CATEGORICAL_FEATURES,
    CODE_VOCABULARIES,
    IGNORED_FEATURES,
    NUMERIC_FEATURES,
    PersonalizationFeatureEncoder,
)
from ai_laptop_hunter.application.personalization_metrics import (
    PERSONALIZATION_TARGET_ORDER as ORDER,
)
from ai_laptop_hunter.application.personalization_metrics import (
    evaluate_personalization,
    majority_baseline,
)
from ai_laptop_hunter.application.personalization_training import (
    PERSONALIZATION_TRAINER_VERSION,
    PersonalizationCandidate,
    PersonalizationTrainingError,
    PersonalizationTrainingResult,
    TrainingReadiness,
    TrainPersonalizationModel,
    training_readiness,
)
from ai_laptop_hunter.domain.personalization import (
    ListingLabel,
    PersonalizationDataset,
    PersonalizationDatasetStats,
    PersonalizationExample,
    PersonalizationFeatures,
)

SPLIT_AT = datetime(2026, 9, 1, tzinfo=UTC)
BUILD_AT = datetime(2026, 10, 1, tzinfo=UTC)
BASE = PersonalizationFeatures(
    asking_price_minor=5000000,
    quick_sale_low_minor=6000000,
    quick_sale_base_minor=7000000,
    quick_sale_high_minor=8000000,
    baseline_reserve_minor=1000000,
    unit_repair_reserve_minor=None,
    charger_accessory_reserve_minor=0,
    known_extra_costs_minor=0,
    all_in_cost_minor=6000000,
    margin_low_minor=0,
    margin_base_minor=1000000,
    margin_high_minor=2000000,
    comparator_level="A",
    physical_comparable_count=5,
    effective_sample_size=4.5,
    excluded_outlier_count=0,
    market_confidence="medium",
    q50=7000000,
    q80=8000000,
    price_spread_ratio=0.2,
    coverage_limited=None,
    coverage_reasons=None,
    liquidity="normal",
    evidence_confidence="high",
    condition_confidence="high",
    final_confidence="medium",
    condition_risk="low",
    seller_risk="low",
    cpu="Intel i5-8250U",
    gpu="Intel UHD 620",
    gpu_kind="integrated",
    ram_gb=8,
    ssd_gb=256,
    brand="lenovo",
    family="ideapad",
    device_class="office",
    exact_model_key="s340",
    condition_signals=(),
    condition_reason_codes=(),
    condition_conflicts=(),
    seller_type="private",
    commercial_score=0,
    commercial_confidence=0.9,
    city_key="ekibastuz",
    summary_evidence_quality="exact_summary",
)


def _dataset(
    train_count: int = 16,
    holdout_count: int = 4,
    train_classes: tuple[ListingLabel, ...] = ORDER,
) -> PersonalizationDataset:
    examples = []
    for index in range(train_count + holdout_count):
        is_train = index < train_count
        target = train_classes[index % len(train_classes)] if is_train else ORDER[index % 4]
        labelled_at = (
            SPLIT_AT - timedelta(days=10) + timedelta(minutes=index)
            if is_train
            else SPLIT_AT + timedelta(minutes=index)
        )
        features = replace(BASE, asking_price_minor=(ORDER.index(target) + 1) * 1000000)
        examples.append(
            PersonalizationExample(
                f"listing-{index}",
                index + 1,
                index + 100,
                labelled_at,
                target,
                "1",
                features,
            )
        )
    return _from_examples(tuple(examples))


def _from_examples(examples: tuple[PersonalizationExample, ...]) -> PersonalizationDataset:
    distribution = target_distribution(examples)
    count = len(examples)
    stats = PersonalizationDatasetStats(
        count,
        0,
        count,
        count,
        count,
        count,
        0,
        (),
        distribution,
        distribution,
    )
    return PersonalizationDataset(
        "1", "1", BUILD_AT, examples, stats, dataset_fingerprint(examples)
    )


def _train(dataset: PersonalizationDataset) -> PersonalizationTrainingResult:
    return TrainPersonalizationModel().execute(
        dataset, chronological_split(dataset, cutoff=SPLIT_AT)
    )


def test_empty_train_rejected() -> None:
    with pytest.raises(PersonalizationTrainingError, match="empty"):
        _train(_dataset(0))


def test_single_human_class_rejected() -> None:
    with pytest.raises(PersonalizationTrainingError, match="two human target classes"):
        _train(_dataset(8, train_classes=(ListingLabel.BAD,)))


@pytest.mark.parametrize(
    "count,status",
    [
        (2, TrainingReadiness.TECHNICAL_ONLY),
        (49, TrainingReadiness.TECHNICAL_ONLY),
        (50, TrainingReadiness.INITIAL_CALIBRATION),
        (299, TrainingReadiness.INITIAL_CALIBRATION),
        (300, TrainingReadiness.MEANINGFUL_PERSONALIZATION),
    ],
)
def test_train_readiness_guidance(count: int, status: TrainingReadiness) -> None:
    result = _train(_dataset(count))
    assert result.readiness == status
    assert result.train_count == count
    assert result.trainer_version == PERSONALIZATION_TRAINER_VERSION == "1"
    assert result.candidate.encoder.version == "1"


def test_negative_readiness_count_rejected() -> None:
    with pytest.raises(ValueError):
        training_readiness(-1)


def test_canonical_target_order_and_probability_order() -> None:
    assert tuple(label.value for label in ORDER) == ("hot", "potential", "ordinary", "bad")
    dataset = _dataset()
    candidate = _train(dataset).candidate
    assert candidate.classes == ORDER
    for example in dataset.examples:
        prediction = candidate.predict(example.features)
        assert prediction.probabilities[ORDER.index(example.target)] == max(
            prediction.probabilities
        )
        assert prediction.predicted_class == example.target


@pytest.mark.parametrize(
    "train_classes",
    [
        ORDER,
        (ListingLabel.HOT, ListingLabel.BAD),
        (ListingLabel.POTENTIAL, ListingLabel.ORDINARY),
        ORDER[:3],
    ],
)
def test_extracted_candidate_matches_sklearn_probabilities(
    train_classes: tuple[ListingLabel, ...],
) -> None:
    dataset = _dataset(train_classes=train_classes)
    split = chronological_split(dataset, cutoff=SPLIT_AT)
    result = _train(dataset)
    parameters = result.hyperparameters
    encoder = result.candidate.encoder
    matrix = np.asarray([encoder.transform(item.features) for item in split.train])
    reference = LogisticRegression(
        solver="lbfgs",
        C=parameters.c,
        l1_ratio=0,
        tol=parameters.tol,
        max_iter=parameters.max_iter,
        random_state=0,
    ).fit(matrix, [ORDER.index(item.target) for item in split.train])
    for item in split.holdout:
        raw = reference.predict_proba([encoder.transform(item.features)])[0]
        expected = [0.0] * 4
        for index, probability in zip(reference.classes_, raw, strict=True):
            expected[int(index)] = float(probability)
        prediction = result.candidate.predict(item.features)
        assert prediction.probabilities == pytest.approx(expected, abs=1e-10)
        assert all(math.isfinite(p) and 0 <= p <= 1 for p in prediction.probabilities)
        assert sum(prediction.probabilities) == pytest.approx(1.0)
        assert prediction == result.candidate.predict(item.features)


@pytest.mark.parametrize("logit", [1e4, -1e4, 1e6, -1e6])
def test_binary_large_finite_logits_are_normalized(logit: float) -> None:
    encoder = PersonalizationFeatureEncoder.fit((BASE,))
    classes = (ListingLabel.POTENTIAL, ListingLabel.BAD)
    zeros = (0.0,) * len(encoder.feature_names)
    # Stored binary state uses equivalent softmax logits (-z/2, +z/2).
    candidate = PersonalizationCandidate(
        encoder, classes, (zeros, zeros), (-logit / 2, logit / 2)
    )
    prediction = candidate.predict(BASE)
    expected_class = ListingLabel.BAD if logit > 0 else ListingLabel.POTENTIAL
    assert prediction.predicted_class == expected_class
    assert all(math.isfinite(p) and 0 <= p <= 1 for p in prediction.probabilities)
    assert sum(prediction.probabilities) == pytest.approx(1.0)
    assert prediction.probabilities[ORDER.index(expected_class)] == 1.0
    assert prediction.probabilities[ORDER.index(ListingLabel.HOT)] == 0.0
    assert prediction.probabilities[ORDER.index(ListingLabel.ORDINARY)] == 0.0
    assert prediction == candidate.predict(BASE)


@pytest.mark.parametrize("classes", [ORDER[:3], ORDER])
@pytest.mark.parametrize("offset", [1e4, -1e4, 1e6, -1e6])
def test_multiclass_large_finite_logits_are_normalized(
    classes: tuple[ListingLabel, ...], offset: float
) -> None:
    encoder = PersonalizationFeatureEncoder.fit((BASE,))
    zeros = (0.0,) * len(encoder.feature_names)
    candidate = PersonalizationCandidate(
        encoder,
        classes,
        (zeros,) * len(classes),
        tuple(offset + index for index in range(len(classes))),
    )
    prediction = candidate.predict(BASE)
    assert prediction.predicted_class == classes[-1]
    assert all(math.isfinite(p) and 0 <= p <= 1 for p in prediction.probabilities)
    assert sum(prediction.probabilities) == pytest.approx(1.0)
    # Common logit offsets must not change probabilities, including underflow-sized ones.
    weights = tuple(math.exp(index) for index in range(len(classes)))
    expected = dict(zip(classes, (w / math.fsum(weights) for w in weights), strict=True))
    assert prediction.probabilities == pytest.approx(
        tuple(expected.get(label, 0.0) for label in ORDER)
    )
    for label in ORDER:
        if label not in classes:
            assert prediction.probabilities[ORDER.index(label)] == 0.0
    assert prediction == candidate.predict(BASE)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_nonfinite_candidate_logits_remain_rejected(value: float) -> None:
    encoder = PersonalizationFeatureEncoder.fit((BASE,))
    zeros = (0.0,) * len(encoder.feature_names)
    candidate = PersonalizationCandidate(encoder, ORDER, (zeros,) * 4, (value,) * 4)
    with pytest.raises(ValueError, match="Non-finite model logits"):
        candidate.predict(BASE)


def test_same_input_and_reordered_source_reproducible() -> None:
    dataset = _dataset()
    first = _train(dataset)
    assert first == _train(dataset)
    assert first == _train(replace(dataset, examples=tuple(reversed(dataset.examples))))
    assert first.dataset_fingerprint == dataset.fingerprint
    assert first.split_cutoff == SPLIT_AT
    assert dict(first.library_versions)["scikit-learn"] == "1.9.1"


def test_holdout_statistics_categories_and_labels_never_fit() -> None:
    dataset = _dataset()
    first = _train(dataset)
    altered = tuple(
        replace(
            item,
            target=ListingLabel.BAD,
            features=replace(
                item.features,
                asking_price_minor=999999999999,
                brand="future-brand",
                city_key="future-city",
                ram_gb=99999,
                condition_signals=("parts_only",),
            ),
        )
        if item.labelled_at >= SPLIT_AT
        else item
        for item in dataset.examples
    )
    second = _train(_from_examples(altered))
    assert first.candidate == second.candidate
    assert first.train_class_counts == second.train_class_counts
    assert first.baseline_class == second.baseline_class
    assert first.dataset_fingerprint != second.dataset_fingerprint
    assert not any("future-" in name for name in second.candidate.encoder.feature_names)


def test_imputation_scaling_train_only_and_all_missing_column() -> None:
    train = (replace(BASE, ram_gb=2), replace(BASE, ram_gb=6), replace(BASE, ram_gb=None))
    encoder = PersonalizationFeatureEncoder.fit(train)
    ram = next(item for item in encoder.numeric if item.name == "ram_gb")
    assert ram.imputation == ram.mean == 4
    assert ram.scale == pytest.approx(math.sqrt(8 / 3))
    matrix = dict(zip(encoder.feature_names, encoder.transform(train[2]), strict=True))
    assert matrix["ram_gb"] == 0 and matrix["ram_gb:missing"] == 1
    assert matrix["unit_repair_reserve_minor"] == 0
    assert matrix["unit_repair_reserve_minor:missing"] == 1
    assert encoder.transform(replace(BASE, ram_gb=1000)) != encoder.transform(BASE)
    assert next(item for item in encoder.numeric if item.name == "ram_gb") == ram


def test_missing_categorical_unknown_and_literal_bucket_strings_distinct() -> None:
    encoder = PersonalizationFeatureEncoder.fit((BASE, replace(BASE, brand="missing")))
    missing = dict(
        zip(encoder.feature_names, encoder.transform(replace(BASE, brand=None)), strict=True)
    )
    unknown = dict(
        zip(encoder.feature_names, encoder.transform(replace(BASE, brand="future")), strict=True)
    )
    literal = dict(
        zip(encoder.feature_names, encoder.transform(replace(BASE, brand="missing")), strict=True)
    )
    assert missing["brand:missing"] == 1 and missing["brand:unknown"] == 0
    assert unknown["brand:missing"] == 0 and unknown["brand:unknown"] == 1
    assert literal["brand:value:missing"] == 1 and literal["brand:missing"] == 0
    assert next(item.categories for item in encoder.categorical if item.name == "brand") == (
        "lenovo",
        "missing",
    )


@pytest.mark.parametrize(
    "value,encoded", [(None, (0.0, 1.0)), (False, (0.0, 0.0)), (True, (1.0, 0.0))]
)
def test_nullable_boolean_explicit(value: bool | None, encoded: tuple[float, float]) -> None:
    encoder = PersonalizationFeatureEncoder.fit((BASE,))
    matrix = dict(
        zip(
            encoder.feature_names,
            encoder.transform(replace(BASE, coverage_limited=value)),
            strict=True,
        )
    )
    assert (matrix["coverage_limited"], matrix["coverage_limited:missing"]) == encoded


def test_multicode_fixed_vocabulary_order_duplicates_and_missing() -> None:
    encoder = PersonalizationFeatureEncoder.fit((BASE,))
    first = replace(BASE, condition_signals=("parts_only", "cosmetic_wear", "parts_only"))
    second = replace(BASE, condition_signals=("cosmetic_wear", "parts_only"))
    assert encoder.transform(first) == encoder.transform(second)
    matrix = dict(zip(encoder.feature_names, encoder.transform(first), strict=True))
    assert matrix["condition_signals:code:parts_only"] == 1
    assert matrix["condition_signals:code:cosmetic_wear"] == 1
    assert matrix["coverage_reasons:missing"] == 1
    empty = dict(
        zip(
            encoder.feature_names,
            encoder.transform(replace(BASE, coverage_reasons=())),
            strict=True,
        )
    )
    assert empty["coverage_reasons:missing"] == 0
    assert all(tuple(sorted(codes)) == codes for _, codes in CODE_VOCABULARIES)
    with pytest.raises(ValueError, match="Unsupported code"):
        encoder.transform(replace(BASE, condition_signals=("free-text-future",)))


def test_feature_order_coverage_and_identity_fields_excluded() -> None:
    encoder = PersonalizationFeatureEncoder.fit((BASE, replace(BASE, brand="dell")))
    assert encoder == PersonalizationFeatureEncoder.fit((replace(BASE, brand="dell"), BASE))
    names = encoder.feature_names
    assert len(names) == len(set(names)) == len(encoder.transform(BASE))
    assert names[:4] == (
        "asking_price_minor",
        "asking_price_minor:missing",
        "quick_sale_low_minor",
        "quick_sale_low_minor:missing",
    )
    supported = set(NUMERIC_FEATURES + CATEGORICAL_FEATURES + IGNORED_FEATURES)
    supported |= {"coverage_limited", *(name for name, _ in CODE_VOCABULARIES)}
    assert supported == {item.name for item in fields(PersonalizationFeatures)}
    altered = replace(
        BASE,
        cpu="secret-cpu",
        gpu="secret-gpu",
        family="unique-family",
        exact_model_key="unique-model",
    )
    assert encoder.transform(BASE) == encoder.transform(altered)
    assert not any(name.split(":")[0] in IGNORED_FEATURES for name in names)
    assert not {"listing_id", "deal_band", "label", "reason", "notes", "labelled_at"} & supported


def test_immutable_state_and_pure_prediction_tie_break() -> None:
    result = _train(_dataset())
    with pytest.raises(FrozenInstanceError):
        result.train_count = 999  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        result.candidate.encoder.version = "changed"  # type: ignore[misc]
    zeros = tuple((0.0,) * len(result.candidate.encoder.feature_names) for _ in ORDER)
    tied = replace(result.candidate, coefficients=zeros, intercepts=(0.0,) * 4)
    assert tied.predict(BASE).probabilities == (0.25,) * 4
    assert tied.predict(BASE).predicted_class == ListingLabel.HOT


def test_majority_baseline_human_only_and_tie_break() -> None:
    assert (
        majority_baseline((ListingLabel.BAD, ListingLabel.BAD, ListingLabel.HOT))
        == ListingLabel.BAD
    )
    assert majority_baseline(tuple(reversed(ORDER))) == ListingLabel.HOT
    assert majority_baseline((ListingLabel.BAD, ListingLabel.ORDINARY)) == ListingLabel.ORDINARY
    with pytest.raises(ValueError):
        majority_baseline(())
    result = _train(_dataset())
    assert result.baseline_class == ListingLabel.HOT
    assert result.baseline_metrics is not None and result.model_metrics is not None
    assert result.baseline_metrics.example_count == result.model_metrics.example_count == 4
    assert result.baseline_metrics.accuracy == 0.25


def test_metrics_exact_canonical_confusion_ordinal_extremes() -> None:
    human = (
        ListingLabel.HOT,
        ListingLabel.HOT,
        ListingLabel.POTENTIAL,
        ListingLabel.ORDINARY,
        ListingLabel.BAD,
        ListingLabel.BAD,
    )
    predicted = (
        ListingLabel.HOT,
        ListingLabel.BAD,
        ListingLabel.ORDINARY,
        ListingLabel.ORDINARY,
        ListingLabel.HOT,
        ListingLabel.BAD,
    )
    metrics = evaluate_personalization(human, predicted)
    assert metrics is not None
    assert metrics.example_count == 6
    assert metrics.confusion_matrix == ((1, 0, 0, 1), (0, 0, 1, 0), (0, 0, 1, 0), (1, 0, 0, 1))
    assert metrics.accuracy == 0.5
    assert metrics.balanced_accuracy == 0.5
    assert metrics.macro_f1 == pytest.approx((0.5 + 0 + 2 / 3 + 0.5) / 4)
    assert metrics.mean_absolute_ordinal_distance == pytest.approx(7 / 6)
    assert metrics.catastrophic_disagreement_count == 2
    assert metrics.catastrophic_disagreement_rate == pytest.approx(1 / 3)


def test_absent_classes_and_empty_holdout_explicit() -> None:
    metrics = evaluate_personalization((ListingLabel.BAD,) * 3, (ListingLabel.BAD,) * 3)
    assert metrics is not None
    assert metrics.accuracy == metrics.balanced_accuracy == 1
    assert metrics.macro_f1 == 0.25
    assert metrics.mean_absolute_ordinal_distance == metrics.catastrophic_disagreement_rate == 0
    assert evaluate_personalization((), ()) is None
    with pytest.raises(ValueError):
        evaluate_personalization(ORDER, ())
    result = _train(_dataset(holdout_count=0))
    assert result.holdout_count == 0
    assert result.model_metrics is result.baseline_metrics is None


def test_metrics_balanced_accuracy_not_plain_accuracy() -> None:
    metrics = evaluate_personalization(
        (ListingLabel.HOT,) * 9 + (ListingLabel.BAD,), (ListingLabel.HOT,) * 10
    )
    assert metrics is not None
    assert metrics.accuracy == 0.9 and metrics.balanced_accuracy == 0.5


@pytest.mark.parametrize("defect", ["fingerprint", "schema", "example_schema", "future_event"])
def test_invalid_dataset_contract_rejected(defect: str) -> None:
    dataset = _dataset()
    if defect == "fingerprint":
        dataset = replace(dataset, fingerprint="incorrect")
    elif defect == "schema":
        dataset = replace(dataset, feature_schema_version="2")
    elif defect == "example_schema":
        dataset = _from_examples(
            (replace(dataset.examples[0], feature_schema_version="2"), *dataset.examples[1:])
        )
    else:
        dataset = _from_examples(
            (
                replace(dataset.examples[0], labelled_at=BUILD_AT + timedelta(days=1)),
                *dataset.examples[1:],
            )
        )
    with pytest.raises(PersonalizationTrainingError):
        _train(dataset)


def test_split_overlap_or_wrong_dataset_rejected_before_training() -> None:
    dataset = _dataset()
    split = chronological_split(dataset, cutoff=SPLIT_AT)
    with pytest.raises(PersonalizationTrainingError, match="Split"):
        TrainPersonalizationModel().execute(dataset, replace(split, holdout=split.train))
    with pytest.raises(PersonalizationTrainingError, match="Split"):
        TrainPersonalizationModel().execute(dataset, replace(split, train=split.train[1:]))


def test_nonconvergence_fails_explicitly(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_fit(self: object, matrix: object, labels: object) -> NoReturn:
        raise ConvergenceWarning("synthetic optimizer failure")

    monkeypatch.setattr(LogisticRegression, "fit", fail_fit)
    with pytest.raises(PersonalizationTrainingError, match="did not converge"):
        _train(_dataset())


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_nonfinite_semantic_numeric_rejected(value: float) -> None:
    with pytest.raises(ValueError, match="finite"):
        PersonalizationFeatureEncoder.fit((replace(BASE, effective_sample_size=value),))

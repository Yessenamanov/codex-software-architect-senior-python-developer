"""Human-only baseline and explicit four-class holdout metrics."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ai_laptop_hunter.domain.personalization import ListingLabel

PERSONALIZATION_TARGET_ORDER = (
    ListingLabel.HOT,
    ListingLabel.POTENTIAL,
    ListingLabel.ORDINARY,
    ListingLabel.BAD,
)


@dataclass(frozen=True, slots=True)
class PersonalizationMetrics:
    example_count: int
    accuracy: float
    balanced_accuracy: float
    macro_f1: float
    confusion_matrix: tuple[tuple[int, ...], ...]
    mean_absolute_ordinal_distance: float
    catastrophic_disagreement_count: int
    catastrophic_disagreement_rate: float


def majority_baseline(train_labels: Sequence[ListingLabel]) -> ListingLabel:
    if not train_labels:
        raise ValueError("Majority baseline requires train labels")
    return max(PERSONALIZATION_TARGET_ORDER, key=train_labels.count)


def evaluate_personalization(
    human: Sequence[ListingLabel],
    predicted: Sequence[ListingLabel],
) -> PersonalizationMetrics | None:
    """None explicitly means no holdout evaluation, never invented zero scores.

    Confusion rows = HUMAN, columns = prediction, both in canonical order.
    Balanced accuracy averages recall over classes present in HUMAN holdout.
    Macro F1 averages all FOUR canonical classes (absent class F1 = 0).
    Ordinal distance uses Hot=3, Potential=2, Ordinary=1, Bad=0.
    """
    if len(human) != len(predicted):
        raise ValueError("Human/prediction lengths differ")
    if not human:
        return None
    matrix = [[0] * 4 for _ in range(4)]
    ordinal_error = 0
    for target, prediction in zip(human, predicted, strict=True):
        row = PERSONALIZATION_TARGET_ORDER.index(target)
        column = PERSONALIZATION_TARGET_ORDER.index(prediction)
        matrix[row][column] += 1
        ordinal_error += abs(row - column)
    recalls = []
    f1s = []
    for index in range(4):
        true_positive = matrix[index][index]
        support = sum(matrix[index])
        predicted_count = sum(row[index] for row in matrix)
        if support:
            recalls.append(true_positive / support)
        denominator = support + predicted_count
        f1s.append(2 * true_positive / denominator if denominator else 0.0)
    extreme = matrix[0][3] + matrix[3][0]
    count = len(human)
    return PersonalizationMetrics(
        count,
        sum(matrix[i][i] for i in range(4)) / count,
        sum(recalls) / len(recalls),
        sum(f1s) / 4,
        tuple(tuple(row) for row in matrix),
        ordinal_error / count,
        extreme,
        extreme / count,
    )

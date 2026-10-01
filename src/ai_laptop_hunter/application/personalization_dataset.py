"""Deterministic human-only selection, fingerprint and chronological split."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict
from datetime import datetime
from typing import Protocol, cast

from ai_laptop_hunter.application.personalization_features import (
    InvalidPersonalizationEvidence,
    extract_personalization_features,
)
from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.personalization import (
    PERSONALIZATION_DATASET_SCHEMA_VERSION,
    PERSONALIZATION_FEATURE_SCHEMA_VERSION,
    HumanLearningRow,
    ListingLabel,
    PersonalizationDataset,
    PersonalizationDatasetStats,
    PersonalizationExample,
    PersonalizationSplit,
    PersonalizationSplitStats,
    TargetDistribution,
    utc_timestamp,
)


class PersonalizationSource(Protocol):
    def learning_rows(self) -> tuple[HumanLearningRow, ...]: ...


class BuildPersonalizationDataset:
    def __init__(self, repository: PersonalizationSource) -> None:
        self._repository = repository

    def execute(self, *, cutoff: datetime) -> PersonalizationDataset:
        """At most one latest bound human event per listing, at/before UTC cutoff.

        Order by actual timestamp then durable event ID (not timestamp text ordering).
        A malformed selected event excludes its identity; never fall back to an older label.
        Latest distribution counts selected bound targets, including excluded evidence;
        usable distribution counts examples. Exclusion counts count selected identities.
        """
        cutoff = utc_timestamp(cutoff)
        considered = []
        for row in self._repository.learning_rows():
            labelled_at = _stored_timestamp(row.labelled_at)
            if labelled_at <= cutoff:
                considered.append((row, labelled_at))
        selected: dict[str, tuple[HumanLearningRow, datetime]] = {}
        bound_count = 0
        for row, labelled_at in considered:
            if row.deal_evaluation_id is None:
                continue
            bound_count += 1
            previous = selected.get(row.listing_id)
            if previous is None or (labelled_at, row.human_label_event_id) > (
                previous[1],
                previous[0].human_label_event_id,
            ):
                selected[row.listing_id] = row, labelled_at
        exclusions: Counter[str] = Counter()
        latest_targets: Counter[ListingLabel] = Counter()
        examples = []
        for row, labelled_at in selected.values():
            if (
                row.evaluation_listing_id != row.listing_id
                or row.evaluated_at is None
                or row.eligible != 1
                or _stored_timestamp(row.evaluated_at) > labelled_at
            ):
                raise PersistenceError(
                    "Human label violates frozen evaluation binding/time invariant"
                )
            try:
                target = ListingLabel(row.label)
            except ValueError as error:
                raise PersistenceError("Invalid explicit human target") from error
            latest_targets[target] += 1
            try:
                evaluation = _json_object(row.evaluation_json)
                provenance = _json_object(row.provenance_json)
                evidence = provenance.get("evaluation_evidence")
                if not isinstance(evidence, dict):
                    raise InvalidPersonalizationEvidence()
                candidate = evidence.get("candidate")
                if not isinstance(candidate, dict) or candidate.get("listing_id") != row.listing_id:
                    raise InvalidPersonalizationEvidence("evidence_identity_mismatch")
                features = extract_personalization_features(evaluation, evidence)
            except InvalidPersonalizationEvidence as error:
                exclusions[error.reason] += 1
                continue
            assert row.deal_evaluation_id is not None
            examples.append(
                PersonalizationExample(
                    row.listing_id,
                    row.human_label_event_id,
                    row.deal_evaluation_id,
                    labelled_at,
                    target,
                    PERSONALIZATION_FEATURE_SCHEMA_VERSION,
                    features,
                )
            )
        ordered = _ordered_examples(examples)
        stats = PersonalizationDatasetStats(
            total_human_label_events=len(considered),
            legacy_unbound_events_excluded=len(considered) - bound_count,
            bound_events_considered=bound_count,
            distinct_listing_identities=len({row.listing_id for row, _ in considered}),
            distinct_bound_listing_identities=len(selected),
            usable_examples=len(ordered),
            excluded_evidence=sum(exclusions.values()),
            evidence_exclusion_reasons=tuple(sorted(exclusions.items())),
            latest_target_distribution=TargetDistribution(
                *(latest_targets[key] for key in ListingLabel)
            ),
            usable_target_distribution=target_distribution(ordered),
        )
        return PersonalizationDataset(
            PERSONALIZATION_DATASET_SCHEMA_VERSION,
            PERSONALIZATION_FEATURE_SCHEMA_VERSION,
            cutoff,
            ordered,
            stats,
            dataset_fingerprint(ordered),
        )


def dataset_fingerprint(
    examples: Iterable[PersonalizationExample],
    *,
    dataset_schema_version: str = PERSONALIZATION_DATASET_SCHEMA_VERSION,
    feature_schema_version: str = PERSONALIZATION_FEATURE_SCHEMA_VERSION,
) -> str:
    """Identity includes selection/schema versions and selected metadata/features only.

    Neither wall clock, cutoff nor discarded events/stats affect identical selected examples.
    Chronological audit timestamps are canonical UTC; no timestamps are predictive features.
    """
    rows = []
    for example in _ordered_examples(examples):
        value = asdict(example)
        value["labelled_at"] = utc_timestamp(example.labelled_at).isoformat()
        rows.append(value)
    payload = {
        "dataset_schema_version": dataset_schema_version,
        "feature_schema_version": feature_schema_version,
        "examples": rows,
    }
    canonical = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def chronological_split(
    dataset: PersonalizationDataset, *, cutoff: datetime
) -> PersonalizationSplit:
    """Split selected identities only: train < cutoff, holdout >= cutoff. No relabel expansion."""
    cutoff = utc_timestamp(cutoff)
    examples = _ordered_examples(dataset.examples)
    train = tuple(item for item in examples if utc_timestamp(item.labelled_at) < cutoff)
    holdout = tuple(item for item in examples if utc_timestamp(item.labelled_at) >= cutoff)
    overlap = len({item.listing_id for item in train} & {item.listing_id for item in holdout})
    return PersonalizationSplit(
        cutoff,
        train,
        holdout,
        PersonalizationSplitStats(
            len(train),
            len(holdout),
            target_distribution(train),
            target_distribution(holdout),
            overlap,
        ),
    )


def target_distribution(examples: Iterable[PersonalizationExample]) -> TargetDistribution:
    counts = Counter(item.target for item in examples)
    return TargetDistribution(*(counts[label] for label in ListingLabel))


def _ordered_examples(
    examples: Iterable[PersonalizationExample],
) -> tuple[PersonalizationExample, ...]:
    ordered = tuple(
        sorted(
            examples,
            key=lambda item: (
                utc_timestamp(item.labelled_at),
                item.human_label_event_id,
                item.listing_id,
            ),
        )
    )
    if len({item.listing_id for item in ordered}) != len(ordered):
        raise ValueError("Dataset examples must have unique listing identities")
    return ordered


def _stored_timestamp(value: str) -> datetime:
    try:
        return utc_timestamp(datetime.fromisoformat(value))
    except ValueError as error:
        raise PersistenceError("Invalid immutable learning timestamp") from error


def _json_object(value: str | None) -> dict[str, object]:
    if value is None:
        raise InvalidPersonalizationEvidence()
    try:
        payload = json.loads(value)
    except ValueError as error:
        raise InvalidPersonalizationEvidence() from error
    if not isinstance(payload, dict):
        raise InvalidPersonalizationEvidence()
    return cast(dict[str, object], payload)

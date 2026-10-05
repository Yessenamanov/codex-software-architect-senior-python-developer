"""Deterministic human-only selection, fingerprint and chronological split."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Set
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

    def execute(
        self,
        *,
        cutoff: datetime,
        training_evidence_version: str | None = None,
        targets: Set[ListingLabel] | None = None,
        exclude_owner_policy_rejects: bool = False,
    ) -> PersonalizationDataset:
        """At most one latest bound human event per listing, at/before UTC cutoff.

        Order by actual timestamp then durable event ID (not timestamp text ordering).
        A malformed selected event excludes its identity; never fall back to an older label.
        Latest distribution counts selected bound targets, including excluded evidence;
        usable distribution counts examples. Exclusion counts count selected identities.
        """
        if training_evidence_version not in {None, "1", "2"}:
            raise ValueError("Unsupported training evidence version")
        if targets is not None and any(not isinstance(target, ListingLabel) for target in targets):
            raise ValueError("Targets must use explicit human labels")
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
                training_evidence: dict[str, object] | None = None
                evidence: dict[str, object] | None = None
                if training_evidence_version == "2":
                    value = provenance.get("training_evidence_v2")
                    if not isinstance(value, dict) or value.get("schema_version") != "2":
                        raise InvalidPersonalizationEvidence(
                            "unsupported_training_evidence_version"
                        )
                    identity = value.get("identity")
                    if (
                        not isinstance(identity, dict)
                        or identity.get("listing_id") != row.listing_id
                        or type(identity.get("snapshot_id")) is not int
                    ):
                        raise InvalidPersonalizationEvidence("training_evidence_identity_mismatch")
                    owner_policy = value.get("owner_policy")
                    if (
                        not isinstance(owner_policy, dict)
                        or owner_policy.get("version") != "1"
                        or owner_policy.get("result") not in {"rejected", "not_rejected"}
                        or (owner_policy.get("result") == "rejected"
                            and (not isinstance(owner_policy.get("rule_id"), str)
                                 or not isinstance(owner_policy.get("reason"), str)))
                    ):
                        raise InvalidPersonalizationEvidence("invalid_owner_policy_evidence")
                    if (
                        exclude_owner_policy_rejects
                        and isinstance(owner_policy, dict)
                        and owner_policy.get("result") == "rejected"
                    ):
                        exclusions["owner_policy_reject"] += 1
                        continue
                    frozen_evaluation = value.get("economics")
                    frozen_evidence = value.get("evaluation_evidence")
                    if not isinstance(frozen_evaluation, dict) or not isinstance(
                        frozen_evidence, dict
                    ):
                        raise InvalidPersonalizationEvidence("malformed_training_evidence_v2")
                    frozen_candidate = frozen_evidence.get("candidate")
                    if (
                        frozen_evidence.get("schema_version") != "1"
                        or not isinstance(frozen_candidate, dict)
                        or frozen_candidate.get("listing_id") != row.listing_id
                        or frozen_candidate.get("snapshot_id") != identity["snapshot_id"]
                    ):
                        raise InvalidPersonalizationEvidence(
                            "training_evidence_identity_mismatch"
                        )
                    evaluation = frozen_evaluation
                    evidence = cast(dict[str, object], frozen_evidence)
                    training_evidence = value
                else:
                    evidence_value = provenance.get("evaluation_evidence")
                    evidence = evidence_value if isinstance(evidence_value, dict) else None
                    if training_evidence_version == "1" and (
                        not isinstance(evidence, dict) or evidence.get("schema_version") != "1"
                    ):
                        raise InvalidPersonalizationEvidence(
                            "unsupported_training_evidence_version"
                        )
                if evidence is None:
                    raise InvalidPersonalizationEvidence()
                candidate = evidence.get("candidate")
                if not isinstance(candidate, dict) or candidate.get("listing_id") != row.listing_id:
                    raise InvalidPersonalizationEvidence("evidence_identity_mismatch")
                features = extract_personalization_features(evaluation, evidence)
            except InvalidPersonalizationEvidence as error:
                exclusions[error.reason] += 1
                continue
            assert row.deal_evaluation_id is not None
            if targets is not None and target not in targets:
                exclusions["target_not_requested"] += 1
                continue
            serialized_training_evidence = (
                None
                if training_evidence is None
                else json.dumps(
                    training_evidence,
                    sort_keys=True,
                    ensure_ascii=False,
                    separators=(",", ":"),
                    allow_nan=False,
                )
            )
            examples.append(
                PersonalizationExample(
                    row.listing_id,
                    row.human_label_event_id,
                    row.deal_evaluation_id,
                    labelled_at,
                    target,
                    PERSONALIZATION_FEATURE_SCHEMA_VERSION,
                    features,
                    "2" if training_evidence is not None else "1",
                    serialized_training_evidence,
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
        dataset_schema_version = (
            "2" if training_evidence_version == "2" else PERSONALIZATION_DATASET_SCHEMA_VERSION
        )
        return PersonalizationDataset(
            dataset_schema_version,
            PERSONALIZATION_FEATURE_SCHEMA_VERSION,
            cutoff,
            ordered,
            stats,
            dataset_fingerprint(ordered, dataset_schema_version=dataset_schema_version),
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
        if value["training_evidence_version"] in {None, "1"}:
            value.pop("training_evidence_version")
        if value["training_evidence_v2_json"] is None:
            value.pop("training_evidence_v2_json")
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

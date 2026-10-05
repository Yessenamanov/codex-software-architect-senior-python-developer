"""Immutable semantic learning contract; no model encoding or training policy."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from enum import StrEnum

PERSONALIZATION_FEATURE_SCHEMA_VERSION = "1"
PERSONALIZATION_DATASET_SCHEMA_VERSION = "1"


class ListingLabel(StrEnum):
    HOT = "hot"
    POTENTIAL = "potential"
    ORDINARY = "ordinary"
    BAD = "bad"


@dataclass(frozen=True, slots=True)
class PersonalizationFeatures:
    asking_price_minor: int | None
    quick_sale_low_minor: int | None
    quick_sale_base_minor: int | None
    quick_sale_high_minor: int | None
    baseline_reserve_minor: int | None
    unit_repair_reserve_minor: int | None
    charger_accessory_reserve_minor: int | None
    known_extra_costs_minor: int | None
    all_in_cost_minor: int | None
    margin_low_minor: int | None
    margin_base_minor: int | None
    margin_high_minor: int | None
    comparator_level: str | None
    physical_comparable_count: int | None
    effective_sample_size: float | None
    excluded_outlier_count: int | None
    market_confidence: str | None
    q50: int | None
    q80: int | None
    price_spread_ratio: float | None
    coverage_limited: bool | None
    coverage_reasons: tuple[str, ...] | None
    liquidity: str
    evidence_confidence: str | None
    condition_confidence: str
    final_confidence: str | None
    condition_risk: str
    seller_risk: str
    cpu: str | None
    gpu: str | None
    gpu_kind: str | None
    ram_gb: int | None
    ssd_gb: int | None
    brand: str | None
    family: str | None
    device_class: str | None
    exact_model_key: str | None
    condition_signals: tuple[str, ...]
    condition_reason_codes: tuple[str, ...]
    condition_conflicts: tuple[str, ...]
    seller_type: str | None
    commercial_score: int | None
    commercial_confidence: float | None
    city_key: str
    summary_evidence_quality: str | None

    def to_mapping(self) -> dict[str, object]:
        """Fresh mapping in declaration order; callers cannot mutate the feature object."""
        return asdict(self)


@dataclass(frozen=True, slots=True)
class PersonalizationExample:
    listing_id: str
    human_label_event_id: int
    deal_evaluation_id: int
    labelled_at: datetime
    target: ListingLabel
    feature_schema_version: str
    features: PersonalizationFeatures
    training_evidence_version: str | None = None
    training_evidence_v2_json: str | None = None


@dataclass(frozen=True, slots=True)
class TargetDistribution:
    hot: int = 0
    potential: int = 0
    ordinary: int = 0
    bad: int = 0


@dataclass(frozen=True, slots=True)
class PersonalizationDatasetStats:
    total_human_label_events: int
    legacy_unbound_events_excluded: int
    bound_events_considered: int
    distinct_listing_identities: int
    distinct_bound_listing_identities: int
    usable_examples: int
    excluded_evidence: int
    evidence_exclusion_reasons: tuple[tuple[str, int], ...]
    latest_target_distribution: TargetDistribution
    usable_target_distribution: TargetDistribution


@dataclass(frozen=True, slots=True)
class PersonalizationDataset:
    dataset_schema_version: str
    feature_schema_version: str
    cutoff: datetime
    examples: tuple[PersonalizationExample, ...]
    stats: PersonalizationDatasetStats
    fingerprint: str


@dataclass(frozen=True, slots=True)
class PersonalizationSplitStats:
    train_count: int
    holdout_count: int
    train_target_distribution: TargetDistribution
    holdout_target_distribution: TargetDistribution
    identity_overlap_count: int


@dataclass(frozen=True, slots=True)
class PersonalizationSplit:
    cutoff: datetime
    train: tuple[PersonalizationExample, ...]
    holdout: tuple[PersonalizationExample, ...]
    stats: PersonalizationSplitStats


@dataclass(frozen=True, slots=True)
class HumanLearningRow:
    """Read-only adapter result. JSON strings keep nested source data immutable."""

    human_label_event_id: int
    listing_id: str
    label: str
    labelled_at: str
    deal_evaluation_id: int | None
    evaluation_listing_id: str | None
    evaluated_at: str | None
    eligible: int | None
    evaluation_json: str | None
    provenance_json: str | None


def utc_timestamp(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Chronological cutoff/timestamp must include a timezone")
    return value.astimezone(UTC)

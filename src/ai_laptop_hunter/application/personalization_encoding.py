"""Encoder v1: immutable train-only statistics and stable semantic feature order."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from statistics import median
from typing import cast

from ai_laptop_hunter.application.personalization_features import (
    _CONDITION_CODES,
    _CONDITION_SIGNALS,
    _COVERAGE_CODES,
)
from ai_laptop_hunter.domain.personalization import PersonalizationFeatures

PERSONALIZATION_ENCODER_VERSION = "1"

NUMERIC_FEATURES = (
    "asking_price_minor",
    "quick_sale_low_minor",
    "quick_sale_base_minor",
    "quick_sale_high_minor",
    "baseline_reserve_minor",
    "unit_repair_reserve_minor",
    "charger_accessory_reserve_minor",
    "known_extra_costs_minor",
    "all_in_cost_minor",
    "margin_low_minor",
    "margin_base_minor",
    "margin_high_minor",
    "physical_comparable_count",
    "effective_sample_size",
    "excluded_outlier_count",
    "q50",
    "q80",
    "price_spread_ratio",
    "ram_gb",
    "ssd_gb",
    "commercial_score",
    "commercial_confidence",
)
CATEGORICAL_FEATURES = (
    "comparator_level",
    "market_confidence",
    "liquidity",
    "evidence_confidence",
    "condition_confidence",
    "final_confidence",
    "condition_risk",
    "seller_risk",
    "gpu_kind",
    "brand",
    "device_class",
    "seller_type",
    "city_key",
    "summary_evidence_quality",
)
IGNORED_FEATURES = ("cpu", "gpu", "family", "exact_model_key")
# Reuse the known evidence-v1 vocabulary, never learn code columns from future samples.
CODE_VOCABULARIES = (
    ("condition_signals", tuple(sorted(_CONDITION_SIGNALS))),
    ("condition_reason_codes", tuple(sorted(_CONDITION_CODES))),
    ("condition_conflicts", tuple(sorted(_CONDITION_CODES))),
    ("coverage_reasons", tuple(sorted(_COVERAGE_CODES))),
)


@dataclass(frozen=True, slots=True)
class NumericEncoding:
    name: str
    imputation: float
    mean: float
    scale: float


@dataclass(frozen=True, slots=True)
class CategoricalEncoding:
    name: str
    categories: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PersonalizationFeatureEncoder:
    """Fitted state is tuples/scalars only. Transform cannot refit or mutate it.

    Numeric median (all missing -> 0), population scaling of imputed TRAIN values,
    and an always-present missing indicator. Categories have separate missing and
    unseen columns even when neither occurred in train; literal strings cannot collide.
    Raw CPU/GPU/family/model identities are intentionally excluded for small datasets.
    """

    version: str
    numeric: tuple[NumericEncoding, ...]
    categorical: tuple[CategoricalEncoding, ...]

    @classmethod
    def fit(cls, train: Sequence[PersonalizationFeatures]) -> PersonalizationFeatureEncoder:
        if not train:
            raise ValueError("Encoder requires non-empty train features")
        rows = tuple(item.to_mapping() for item in train)
        numeric = []
        for name in NUMERIC_FEATURES:
            values = tuple(_number(row[name]) for row in rows)
            observed = tuple(value for value in values if value is not None)
            imputation = float(median(observed)) if observed else 0.0
            filled = tuple(imputation if value is None else value for value in values)
            mean = math.fsum(filled) / len(filled)
            scale = math.hypot(*(value - mean for value in filled)) / math.sqrt(len(filled))
            if not math.isfinite(mean) or not math.isfinite(scale):
                raise ValueError("Non-finite numeric training statistics")
            numeric.append(NumericEncoding(name, imputation, mean, scale or 1.0))
        categorical = tuple(
            CategoricalEncoding(
                name, tuple(sorted({_category(row[name]) for row in rows if row[name] is not None}))
            )
            for name in CATEGORICAL_FEATURES
        )
        encoder = cls(PERSONALIZATION_ENCODER_VERSION, tuple(numeric), categorical)
        # Validate booleans and code tuples on train too, even though no fit is needed.
        for item in train:
            encoder.transform(item)
        return encoder

    @property
    def feature_names(self) -> tuple[str, ...]:
        names: list[str] = []
        for item in self.numeric:
            names.extend((item.name, f"{item.name}:missing"))
        names.extend(("coverage_limited", "coverage_limited:missing"))
        for category_state in self.categorical:
            names.extend((f"{category_state.name}:missing", f"{category_state.name}:unknown"))
            names.extend(
                f"{category_state.name}:value:{category}" for category in category_state.categories
            )
        for name, codes in CODE_VOCABULARIES:
            names.append(f"{name}:missing")
            names.extend(f"{name}:code:{code}" for code in codes)
        return tuple(names)

    def transform(self, features: PersonalizationFeatures) -> tuple[float, ...]:
        row = features.to_mapping()
        output: list[float] = []
        for item in self.numeric:
            value = _number(row[item.name])
            output.extend(
                (
                    ((item.imputation if value is None else value) - item.mean) / item.scale,
                    float(value is None),
                )
            )
        boolean = features.coverage_limited
        if boolean is not None and type(boolean) is not bool:
            raise ValueError("Nullable boolean must be bool or None")
        output.extend((float(boolean is True), float(boolean is None)))
        for category_state in self.categorical:
            raw_category = row[category_state.name]
            category_value = None if raw_category is None else _category(raw_category)
            output.extend(
                (
                    float(category_value is None),
                    float(
                        category_value is not None
                        and category_value not in category_state.categories
                    ),
                )
            )
            output.extend(
                float(category_value == category) for category in category_state.categories
            )
        for name, codes in CODE_VOCABULARIES:
            code_value = row[name]
            if code_value is not None and (
                not isinstance(code_value, tuple) or any(code not in codes for code in code_value)
            ):
                raise ValueError("Unsupported code tuple for encoder v1")
            code_tuple = cast(tuple[str, ...] | None, code_value)
            output.append(float(code_tuple is None))
            output.extend(float(code_tuple is not None and code in code_tuple) for code in codes)
        if not all(math.isfinite(value) for value in output):
            raise ValueError("Non-finite encoded feature")
        return tuple(output)


def _number(value: object) -> float | None:
    if value is None:
        return None
    if type(value) not in (int, float):
        raise ValueError("Numeric feature must be int, float or None")
    try:
        result = float(cast(int | float, value))
    except OverflowError as error:
        raise ValueError("Numeric feature exceeds finite range") from error
    if not math.isfinite(result):
        raise ValueError("Numeric feature must be finite")
    return result


def _category(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("Category must be a string")
    return value

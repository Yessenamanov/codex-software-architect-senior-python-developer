"""Immutable static hardware knowledge, separate from curated exact-model evidence."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

type JsonValue = str | int | float | bool | None | tuple[JsonValue, ...] | FrozenObject
type FrozenObject = Mapping[str, JsonValue]

_TOKEN_PATTERN = re.compile(r"\w+", re.UNICODE)


def normalized_alias(value: str) -> tuple[str, ...]:
    return tuple(token.casefold() for token in _TOKEN_PATTERN.findall(value))


@dataclass(frozen=True, slots=True)
class CpuModel:
    canonical: str
    vendor: str
    architecture: str
    segment: str
    market_bucket: str
    comparison_tier: int
    aliases: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GpuModel:
    canonical: str
    vendor: str
    kind: str
    comparison_tier: int
    aliases: tuple[str, ...]
    tgp_sensitive: bool


@dataclass(frozen=True, slots=True)
class LaptopFamily:
    brand: str
    family: str
    device_class: str
    liquidity_prior: str
    trust_prior: str
    aliases: tuple[str, ...]
    note: str


@dataclass(frozen=True, slots=True)
class HardwareCatalog:
    schema_version: str
    cpu_models: tuple[CpuModel, ...]
    gpu_models: tuple[GpuModel, ...]
    laptop_families: tuple[LaptopFamily, ...]
    ram_buckets_gb: tuple[int, ...]
    ssd_buckets_gb: tuple[int, ...]
    metadata: FrozenObject

    def cpu_for(self, canonical: str) -> CpuModel | None:
        return next((model for model in self.cpu_models if model.canonical == canonical), None)

    def gpu_for(self, canonical: str) -> GpuModel | None:
        return next((model for model in self.gpu_models if model.canonical == canonical), None)

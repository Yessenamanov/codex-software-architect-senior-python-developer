"""Minimal current summary evidence and pure comparable inputs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

EvidenceQuality = Literal["exact_summary", "partial_summary", "detail_confirmed", "ambiguous"]
SourceKind = Literal["active_asking_price", "eligible_user_closed_sold_deal"]
SourceScope = Literal["legacy_unverified", "private_verified"]


@dataclass(frozen=True, slots=True)
class MarketHardware:
    cpu: str | None = None
    gpu: str | None = None
    gpu_kind: str | None = None
    ram_gb: int | None = None
    ssd_gb: int | None = None
    brand: str | None = None
    family: str | None = None
    device_class: str | None = None
    exact_model_key: str | None = None


@dataclass(frozen=True, slots=True)
class MarketCandidate:
    listing_id: str
    city_key: str
    hardware: MarketHardware


@dataclass(frozen=True, slots=True)
class MarketComparable:
    listing_id: str
    city_key: str
    price_minor: int | None
    currency_code: str | None
    observed_at: datetime
    hardware: MarketHardware
    evidence_quality: EvidenceQuality
    source_kind: SourceKind = "active_asking_price"
    eligibility_status: str | None = None
    bounded_newest_first: bool = False
    search_minimum_price_minor: int | None = None
    search_maximum_price_minor: int | None = None
    search_bounds_known: bool = True


@dataclass(frozen=True, slots=True)
class SummaryMarketObservation:
    listing_id: str
    city_key: str
    asking_price_minor: int | None
    currency_code: str | None
    observed_at: datetime
    title_sha256: str
    hardware: MarketHardware
    evidence_quality: Literal["exact_summary", "partial_summary", "ambiguous"]
    parser_version: str
    catalog_version: str
    knowledge_version: str
    run_id: str
    search_minimum_price_minor: int | None
    search_maximum_price_minor: int | None
    search_bounds_known: bool
    bounded_newest_first: bool
    source_scope: SourceScope = "legacy_unverified"

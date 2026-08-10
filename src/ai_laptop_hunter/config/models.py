"""Typed, immutable application configuration."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class StorageSettings:
    database_path: Path
    backup_directory: Path
    backup_retention_count: int


@dataclass(frozen=True, slots=True)
class LoggingSettings:
    directory: Path
    level: str
    max_bytes: int
    backup_count: int


@dataclass(frozen=True, slots=True)
class SearchSettings:
    interval_minutes: int
    minimum_notification_score: int
    minimum_price_drop_percent: float
    cities: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class OlxSettings:
    enabled: bool
    base_url: str
    laptop_category_path: str
    card_selector: str
    card_title_selector: str
    card_price_selector: str
    card_location_date_selector: str
    listing_link_selector: str
    listing_title_selector: str
    listing_price_selector: str
    listing_description_selector: str
    listing_published_at_selector: str
    listing_photo_selector: str


@dataclass(frozen=True, slots=True)
class ApplicationSettings:
    name: str
    environment: str
    storage: StorageSettings
    logging: LoggingSettings
    search: SearchSettings
    olx: OlxSettings
    redacted_log_fields: tuple[str, ...]

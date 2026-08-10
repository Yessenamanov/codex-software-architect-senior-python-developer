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
class ApplicationSettings:
    name: str
    environment: str
    storage: StorageSettings
    logging: LoggingSettings
    search: SearchSettings
    redacted_log_fields: tuple[str, ...]

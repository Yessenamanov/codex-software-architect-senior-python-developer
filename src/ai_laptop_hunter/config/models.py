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
class DesktopSettings:
    single_instance_enabled: bool
    tray_enabled: bool
    close_to_tray: bool
    show_minimize_notification: bool


@dataclass(frozen=True, slots=True)
class SearchSettings:
    interval_minutes: int
    minimum_notification_score: int
    minimum_price_drop_percent: float
    cities: tuple[str, ...]
    minimum_price: int | None
    maximum_price: int | None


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
class ChromeCollectorSettings:
    enabled: bool
    host: str
    port: int
    allowed_extension_ids: tuple[str, ...]
    max_message_bytes: int
    handshake_timeout_seconds: int
    run_timeout_seconds: int = 300
    max_detail_pages: int = 10
    navigation_timeout_ms: int = 30_000
    minimum_delay_ms: int = 10_000


@dataclass(frozen=True, slots=True)
class AnalysisWorkerSettings:
    enabled: bool
    max_attempts: int
    retry_delay_seconds: int
    max_images: int
    max_bytes_per_image: int
    max_total_bytes: int
    download_timeout_seconds: int
    ocr_language: str
    ocr_device: str


@dataclass(frozen=True, slots=True)
class RetentionSettings:
    enabled: bool
    source_evidence_days: int


@dataclass(frozen=True, slots=True)
class OlxApprovalSettings:
    confirmed: bool
    reference: str
    confirmed_at: str


@dataclass(frozen=True, slots=True)
class SellerIntelligenceSettings:
    enabled: bool
    auto_ignore_enabled: bool
    likely_commercial_score_threshold: int
    auto_ignore_score_threshold: int
    auto_ignore_confidence_threshold: float
    minimum_observations: int
    active_listing_threshold: int
    laptop_listing_threshold: int
    repeated_content_threshold: int
    model_variety_threshold: int
    frequency_threshold: int
    active_listing_weight: int
    laptop_listing_weight: int
    repeated_content_weight: int
    model_variety_weight: int
    frequency_weight: int
    commercial_indicator_weight: int
    commercial_indicators: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PersonalizationSettings:
    ranking_enabled: bool = False


@dataclass(frozen=True, slots=True)
class ApplicationSettings:
    name: str
    environment: str
    storage: StorageSettings
    logging: LoggingSettings
    desktop: DesktopSettings
    search: SearchSettings
    olx: OlxSettings
    chrome_collector: ChromeCollectorSettings
    analysis_worker: AnalysisWorkerSettings
    retention: RetentionSettings
    olx_approval: OlxApprovalSettings
    seller_intelligence: SellerIntelligenceSettings
    redacted_log_fields: tuple[str, ...]
    personalization: PersonalizationSettings = PersonalizationSettings()

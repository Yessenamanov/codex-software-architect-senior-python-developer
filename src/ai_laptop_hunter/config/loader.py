"""Load configuration from TOML without embedding operational values in code."""

from __future__ import annotations

import tomllib
from datetime import datetime
from pathlib import Path
from typing import Any

from ai_laptop_hunter.config.models import (
    AnalysisWorkerSettings,
    ApplicationSettings,
    ChromeCollectorSettings,
    DesktopSettings,
    LoggingSettings,
    OlxApprovalSettings,
    OlxSettings,
    PersonalizationSettings,
    RetentionSettings,
    SearchSettings,
    SellerIntelligenceSettings,
    StorageSettings,
)
from ai_laptop_hunter.domain.errors import ConfigurationError


def load_settings(
    config_path: Path,
    override_path: Path | None = None,
    data_root: Path | None = None,
) -> ApplicationSettings:
    """Load defaults, apply a known-key local override, and validate the result."""
    payload = _read_toml(config_path)
    if override_path is not None and override_path.exists():
        payload = _merge_known(payload, _read_toml(override_path))

    root = data_root or config_path.parent.parent
    try:
        storage = payload["storage"]
        logging = payload["logging"]
        desktop = payload["desktop"]
        search = payload["search"]
        olx = payload["olx"]
        chrome_collector = payload["chrome_collector"]
        analysis_worker = payload["analysis_worker"]
        retention = payload["retention"]
        olx_approval = payload["olx_approval"]
        application = payload["application"]
        privacy = payload["privacy"]
        seller_intelligence = payload["seller_intelligence"]
        settings = ApplicationSettings(
            personalization=PersonalizationSettings(
                ranking_enabled=_boolean(payload["personalization"], "ranking_enabled"),
            ),
            name=_text(application, "name"),
            environment=_text(application, "environment"),
            storage=StorageSettings(
                database_path=root / _text(storage, "database_path"),
                backup_directory=root / _text(storage, "backup_directory"),
                backup_retention_count=_positive_integer(storage, "backup_retention_count"),
            ),
            logging=LoggingSettings(
                directory=root / _text(logging, "directory"),
                level=_text(logging, "level"),
                max_bytes=_positive_integer(logging, "max_bytes"),
                backup_count=_positive_integer(logging, "backup_count"),
            ),
            desktop=DesktopSettings(
                single_instance_enabled=_boolean(desktop, "single_instance_enabled"),
                tray_enabled=_boolean(desktop, "tray_enabled"),
                close_to_tray=_boolean(desktop, "close_to_tray"),
                show_minimize_notification=_boolean(desktop, "show_minimize_notification"),
            ),
            search=SearchSettings(
                interval_minutes=_positive_integer(search, "interval_minutes"),
                minimum_notification_score=_score(search, "minimum_notification_score"),
                minimum_price_drop_percent=_percentage(search, "minimum_price_drop_percent"),
                cities=tuple(_string_list(search, "cities")),
                minimum_price=_optional_non_negative_integer(search, "minimum_price"),
                maximum_price=_optional_non_negative_integer(search, "maximum_price"),
            ),
            olx=OlxSettings(
                enabled=_boolean(olx, "enabled"),
                base_url=_url(olx, "base_url"),
                laptop_category_path=_path(olx, "laptop_category_path"),
                card_selector=_text(olx, "card_selector"),
                card_title_selector=_text(olx, "card_title_selector"),
                card_price_selector=_text(olx, "card_price_selector"),
                card_location_date_selector=_text(olx, "card_location_date_selector"),
                listing_link_selector=_text(olx, "listing_link_selector"),
                listing_title_selector=_text(olx, "listing_title_selector"),
                listing_price_selector=_text(olx, "listing_price_selector"),
                listing_description_selector=_text(olx, "listing_description_selector"),
                listing_published_at_selector=_text(olx, "listing_published_at_selector"),
                listing_photo_selector=_text(olx, "listing_photo_selector"),
            ),
            chrome_collector=ChromeCollectorSettings(
                enabled=_boolean(chrome_collector, "enabled"),
                host=_loopback_host(chrome_collector, "host"),
                port=_port(chrome_collector, "port"),
                allowed_extension_ids=tuple(
                    _extension_ids(chrome_collector, "allowed_extension_ids")
                ),
                max_message_bytes=_positive_integer(chrome_collector, "max_message_bytes"),
                handshake_timeout_seconds=_positive_integer(
                    chrome_collector, "handshake_timeout_seconds"
                ),
                run_timeout_seconds=_bounded_integer(
                    chrome_collector, "run_timeout_seconds", minimum=30, maximum=900
                ),
                max_detail_pages=_bounded_integer(
                    chrome_collector, "max_detail_pages", minimum=1, maximum=200
                ),
                navigation_timeout_ms=_bounded_integer(
                    chrome_collector, "navigation_timeout_ms", minimum=5_000, maximum=120_000
                ),
                minimum_delay_ms=_bounded_integer(
                    chrome_collector, "minimum_delay_ms", minimum=1_000, maximum=300_000
                ),
            ),
            analysis_worker=AnalysisWorkerSettings(
                enabled=_boolean(analysis_worker, "enabled"),
                max_attempts=_positive_integer(analysis_worker, "max_attempts"),
                retry_delay_seconds=_positive_integer(analysis_worker, "retry_delay_seconds"),
                max_images=_positive_integer(analysis_worker, "max_images"),
                max_bytes_per_image=_positive_integer(analysis_worker, "max_bytes_per_image"),
                max_total_bytes=_positive_integer(analysis_worker, "max_total_bytes"),
                download_timeout_seconds=_positive_integer(
                    analysis_worker, "download_timeout_seconds"
                ),
                ocr_language=_text(analysis_worker, "ocr_language"),
                ocr_device=_text(analysis_worker, "ocr_device"),
            ),
            retention=RetentionSettings(
                enabled=_boolean(retention, "enabled"),
                source_evidence_days=_bounded_integer(
                    retention, "source_evidence_days", minimum=1, maximum=3_650
                ),
            ),
            olx_approval=OlxApprovalSettings(
                confirmed=_boolean(olx_approval, "confirmed"),
                reference=_optional_text(olx_approval, "reference"),
                confirmed_at=_optional_text(olx_approval, "confirmed_at"),
            ),
            seller_intelligence=SellerIntelligenceSettings(
                enabled=_boolean(seller_intelligence, "enabled"),
                auto_ignore_enabled=_boolean(seller_intelligence, "auto_ignore_enabled"),
                likely_commercial_score_threshold=_score(
                    seller_intelligence, "likely_commercial_score_threshold"
                ),
                auto_ignore_score_threshold=_score(
                    seller_intelligence, "auto_ignore_score_threshold"
                ),
                auto_ignore_confidence_threshold=_percentage(
                    seller_intelligence, "auto_ignore_confidence_threshold"
                )
                / 100,
                minimum_observations=_positive_integer(seller_intelligence, "minimum_observations"),
                active_listing_threshold=_positive_integer(
                    seller_intelligence, "active_listing_threshold"
                ),
                laptop_listing_threshold=_positive_integer(
                    seller_intelligence, "laptop_listing_threshold"
                ),
                repeated_content_threshold=_positive_integer(
                    seller_intelligence, "repeated_content_threshold"
                ),
                model_variety_threshold=_positive_integer(
                    seller_intelligence, "model_variety_threshold"
                ),
                frequency_threshold=_positive_integer(seller_intelligence, "frequency_threshold"),
                active_listing_weight=_score(seller_intelligence, "active_listing_weight"),
                laptop_listing_weight=_score(seller_intelligence, "laptop_listing_weight"),
                repeated_content_weight=_score(seller_intelligence, "repeated_content_weight"),
                model_variety_weight=_score(seller_intelligence, "model_variety_weight"),
                frequency_weight=_score(seller_intelligence, "frequency_weight"),
                commercial_indicator_weight=_score(
                    seller_intelligence, "commercial_indicator_weight"
                ),
                commercial_indicators=tuple(
                    _string_list(seller_intelligence, "commercial_indicators")
                ),
            ),
            redacted_log_fields=tuple(_string_list(privacy, "redacted_log_fields")),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ConfigurationError("Configuration has an invalid or missing value") from error
    if settings.desktop.close_to_tray and not settings.desktop.tray_enabled:
        raise ConfigurationError("desktop.close_to_tray requires desktop.tray_enabled")
    if settings.chrome_collector.enabled and not settings.chrome_collector.allowed_extension_ids:
        raise ConfigurationError(
            "chrome_collector.enabled requires at least one allowed extension ID"
        )
    if (
        settings.olx.enabled
        or settings.chrome_collector.enabled
        or settings.analysis_worker.enabled
    ) and not settings.olx_approval.confirmed:
        raise ConfigurationError("Enabled OLX automation requires a recorded written approval")
    if settings.olx_approval.confirmed and (
        not settings.olx_approval.reference or not settings.olx_approval.confirmed_at
    ):
        raise ConfigurationError("Recorded OLX approval requires a reference and confirmation date")
    if settings.olx_approval.confirmed:
        try:
            confirmed_at = datetime.fromisoformat(settings.olx_approval.confirmed_at)
        except ValueError as error:
            raise ConfigurationError("Recorded OLX approval date is invalid") from error
        if confirmed_at.tzinfo is None or confirmed_at.utcoffset() is None:
            raise ConfigurationError("Recorded OLX approval date must include a timezone")
    if settings.analysis_worker.max_images > 50:
        raise ConfigurationError("analysis_worker.max_images must not exceed 50")
    if (
        settings.search.minimum_price is not None
        and settings.search.maximum_price is not None
        and settings.search.minimum_price > settings.search.maximum_price
    ):
        raise ConfigurationError("search.minimum_price must not exceed search.maximum_price")
    if settings.analysis_worker.max_total_bytes < settings.analysis_worker.max_bytes_per_image:
        raise ConfigurationError("analysis_worker.max_total_bytes must cover at least one image")
    return settings


def _read_toml(config_path: Path) -> dict[str, Any]:
    try:
        with config_path.open("rb") as config_file:
            return tomllib.load(config_file)
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ConfigurationError(f"Cannot read configuration: {config_path}") from error


def _merge_known(
    base: dict[str, Any],
    override: dict[str, Any],
    prefix: str = "",
) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        qualified = f"{prefix}.{key}" if prefix else key
        if key not in base:
            raise ConfigurationError(f"Unknown configuration key: {qualified}")
        base_value = base[key]
        if isinstance(base_value, dict):
            if not isinstance(value, dict):
                raise ConfigurationError(f"Configuration section must be a table: {qualified}")
            merged[key] = _merge_known(base_value, value, qualified)
        else:
            if isinstance(value, dict):
                raise ConfigurationError(f"Configuration value must not be a table: {qualified}")
            merged[key] = value
    return merged


def _text(section: dict[str, Any], key: str) -> str:
    value = section[key]
    if not isinstance(value, str) or not value.strip():
        raise ValueError(key)
    return value


def _optional_text(section: dict[str, Any], key: str) -> str:
    value = section[key]
    if not isinstance(value, str) or "\n" in value or "\r" in value:
        raise ValueError(key)
    return value.strip()


def _positive_integer(section: dict[str, Any], key: str) -> int:
    value = section[key]
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError(key)
    return value


def _optional_non_negative_integer(section: dict[str, Any], key: str) -> int | None:
    value = section[key]
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError(key)
    return value or None


def _bounded_integer(section: dict[str, Any], key: str, *, minimum: int, maximum: int) -> int:
    value = _positive_integer(section, key)
    if not minimum <= value <= maximum:
        raise ValueError(key)
    return value


def _boolean(section: dict[str, Any], key: str) -> bool:
    value = section[key]
    if not isinstance(value, bool):
        raise ValueError(key)
    return value


def _url(section: dict[str, Any], key: str) -> str:
    value = _text(section, key)
    if not value.startswith("https://"):
        raise ValueError(key)
    return value.rstrip("/")


def _path(section: dict[str, Any], key: str) -> str:
    value = _text(section, key)
    if not value.startswith("/") or not value.endswith("/"):
        raise ValueError(key)
    return value


def _score(section: dict[str, Any], key: str) -> int:
    value = section[key]
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 100:
        raise ValueError(key)
    return value


def _percentage(section: dict[str, Any], key: str) -> float:
    value = section[key]
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 <= value <= 100:
        raise ValueError(key)
    return float(value)


def _string_list(section: dict[str, Any], key: str) -> list[str]:
    value = section[key]
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        raise ValueError(key)
    return value


def _loopback_host(section: dict[str, Any], key: str) -> str:
    value = _text(section, key)
    if value != "127.0.0.1":
        raise ValueError(key)
    return value


def _port(section: dict[str, Any], key: str) -> int:
    value = _positive_integer(section, key)
    if value > 65535:
        raise ValueError(key)
    return value


def _extension_ids(section: dict[str, Any], key: str) -> list[str]:
    values = _string_list(section, key)
    invalid = any(
        len(value) != 32 or any(character not in "abcdefghijklmnop" for character in value)
        for value in values
    )
    if invalid:
        raise ValueError(key)
    return values

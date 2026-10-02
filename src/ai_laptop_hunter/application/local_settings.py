"""Validated persistence for the user-editable local search settings."""

from __future__ import annotations

import os
import tomllib
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.config.models import PersonalizationSettings, SearchSettings
from ai_laptop_hunter.domain.errors import ConfigurationError

_ALLOWED_INTERVALS = frozenset({5, 15, 30, 60})


@dataclass(frozen=True, slots=True)
class SearchPreferences:
    interval_minutes: int
    minimum_notification_score: int
    minimum_price_drop_percent: float
    cities: tuple[str, ...]
    minimum_price: int | None = None
    maximum_price: int | None = None


@dataclass(frozen=True, slots=True)
class AutomationPreferences:
    enabled: bool
    approval_reference: str
    max_detail_pages: int
    minimum_delay_seconds: int
    source_evidence_days: int


@dataclass(frozen=True, slots=True)
class AutomationState:
    enabled: bool
    approval_confirmed: bool
    approval_reference: str
    confirmed_at: str
    max_detail_pages: int
    minimum_delay_seconds: int
    source_evidence_days: int


@dataclass(frozen=True, slots=True)
class PersonalizationPreferences:
    ranking_enabled: bool


class LocalSettingsService:
    """Update the search section while preserving unrelated local overrides."""

    def __init__(self, default_config: Path, local_config: Path, data_root: Path) -> None:
        self._default_config = default_config
        self._local_config = local_config
        self._data_root = data_root

    def current_personalization(self) -> PersonalizationSettings:
        return load_settings(
            self._default_config, self._local_config, self._data_root
        ).personalization

    def save_personalization(
        self, preferences: PersonalizationPreferences
    ) -> PersonalizationSettings:
        if type(preferences.ranking_enabled) is not bool:
            raise ConfigurationError("Personalized ranking preference must be a boolean")
        candidate_text = _update_section_values(
            self._read_existing(),
            "personalization",
            {"ranking_enabled": _toml_boolean(preferences.ranking_enabled)},
        )
        candidate = self._local_config.with_suffix(".candidate.toml")
        try:
            self._local_config.parent.mkdir(parents=True, exist_ok=True)
            candidate.write_text(candidate_text, encoding="utf-8")
            verified = load_settings(
                self._default_config, candidate, self._data_root
            ).personalization
            if verified.ranking_enabled != preferences.ranking_enabled:
                raise ConfigurationError("Personalized ranking preference was not preserved")
            os.replace(candidate, self._local_config)
        except (OSError, ConfigurationError) as error:
            with suppress(OSError):
                candidate.unlink(missing_ok=True)
            raise ConfigurationError("Personalization settings could not be saved") from error
        return verified

    def current_search(self) -> SearchSettings:
        return load_settings(
            self._default_config,
            self._local_config,
            self._data_root,
        ).search

    def save_search(self, preferences: SearchPreferences) -> SearchSettings:
        normalized = _validate(preferences)
        existing = self._read_existing()
        candidate_text = _replace_section(existing, "search", _search_toml(normalized))
        self._local_config.parent.mkdir(parents=True, exist_ok=True)
        candidate = self._local_config.with_suffix(".candidate.toml")
        try:
            candidate.write_text(candidate_text, encoding="utf-8")
            verified = load_settings(self._default_config, candidate, self._data_root).search
            os.replace(candidate, self._local_config)
        except (OSError, ConfigurationError) as error:
            candidate.unlink(missing_ok=True)
            raise ConfigurationError("Local settings could not be saved") from error
        return verified

    def current_automation(self) -> AutomationState:
        settings = load_settings(
            self._default_config,
            self._local_config,
            self._data_root,
        )
        return AutomationState(
            enabled=(
                settings.olx.enabled
                and settings.chrome_collector.enabled
                and settings.analysis_worker.enabled
            ),
            approval_confirmed=settings.olx_approval.confirmed,
            approval_reference=settings.olx_approval.reference,
            confirmed_at=settings.olx_approval.confirmed_at,
            max_detail_pages=settings.chrome_collector.max_detail_pages,
            minimum_delay_seconds=settings.chrome_collector.minimum_delay_ms // 1_000,
            source_evidence_days=settings.retention.source_evidence_days,
        )

    def save_automation(self, preferences: AutomationPreferences) -> AutomationState:
        normalized = _validate_automation(preferences)
        current = self.current_automation()
        if normalized.enabled:
            confirmed = True
            confirmed_at = (
                current.confirmed_at
                if current.approval_confirmed
                and current.approval_reference == normalized.approval_reference
                else datetime.now(UTC).isoformat(timespec="seconds")
            )
            reference = normalized.approval_reference
        else:
            confirmed = current.approval_confirmed
            confirmed_at = current.confirmed_at
            reference = current.approval_reference

        candidate_text = self._read_existing()
        sections = (
            ("olx", {"enabled": _toml_boolean(normalized.enabled)}),
            (
                "chrome_collector",
                {
                    "enabled": _toml_boolean(normalized.enabled),
                    "max_detail_pages": str(normalized.max_detail_pages),
                    "minimum_delay_ms": str(normalized.minimum_delay_seconds * 1_000),
                },
            ),
            ("analysis_worker", {"enabled": _toml_boolean(normalized.enabled)}),
            (
                "retention",
                {
                    "enabled": _toml_boolean(confirmed),
                    "source_evidence_days": str(normalized.source_evidence_days),
                },
            ),
            (
                "olx_approval",
                {
                    "confirmed": _toml_boolean(confirmed),
                    "reference": _toml_string(reference),
                    "confirmed_at": _toml_string(confirmed_at),
                },
            ),
        )
        for name, values in sections:
            candidate_text = _update_section_values(candidate_text, name, values)
        self._local_config.parent.mkdir(parents=True, exist_ok=True)
        candidate = self._local_config.with_suffix(".candidate.toml")
        try:
            candidate.write_text(candidate_text, encoding="utf-8")
            verified = LocalSettingsService(
                self._default_config,
                candidate,
                self._data_root,
            ).current_automation()
            os.replace(candidate, self._local_config)
        except (OSError, ConfigurationError) as error:
            candidate.unlink(missing_ok=True)
            raise ConfigurationError("Automation settings could not be saved") from error
        return verified

    def _read_existing(self) -> str:
        if not self._local_config.exists():
            return ""
        try:
            text = self._local_config.read_text(encoding="utf-8")
            tomllib.loads(text)
            return text
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
            raise ConfigurationError("Existing local settings are invalid") from error


def _validate(preferences: SearchPreferences) -> SearchPreferences:
    if preferences.interval_minutes not in _ALLOWED_INTERVALS:
        raise ConfigurationError("Search interval must be 5, 15, 30 or 60 minutes")
    if not 0 <= preferences.minimum_notification_score <= 100:
        raise ConfigurationError("Notification score must be within 0..100")
    if not 0 <= preferences.minimum_price_drop_percent <= 100:
        raise ConfigurationError("Price-drop threshold must be within 0..100")
    cities = tuple(dict.fromkeys(city.strip() for city in preferences.cities if city.strip()))
    if len(cities) > 32:
        raise ConfigurationError("Можно выбрать не более 32 городов")
    if preferences.minimum_price is not None and preferences.minimum_price < 0:
        raise ConfigurationError("Минимальная цена не может быть отрицательной")
    if preferences.maximum_price is not None and preferences.maximum_price < 0:
        raise ConfigurationError("Максимальная цена не может быть отрицательной")
    if (
        preferences.minimum_price is not None
        and preferences.maximum_price is not None
        and preferences.minimum_price > preferences.maximum_price
    ):
        raise ConfigurationError("Цена от не может быть больше цены до")
    return SearchPreferences(
        interval_minutes=preferences.interval_minutes,
        minimum_notification_score=preferences.minimum_notification_score,
        minimum_price_drop_percent=preferences.minimum_price_drop_percent,
        cities=cities,
        minimum_price=preferences.minimum_price,
        maximum_price=preferences.maximum_price,
    )


def _validate_automation(preferences: AutomationPreferences) -> AutomationPreferences:
    reference = " ".join(preferences.approval_reference.split())
    if preferences.enabled and not 5 <= len(reference) <= 200:
        raise ConfigurationError("Укажите номер обращения или краткую ссылку на ответ OLX")
    if not 1 <= preferences.max_detail_pages <= 200:
        raise ConfigurationError("Количество карточек за запуск должно быть от 1 до 200")
    if not 10 <= preferences.minimum_delay_seconds <= 300:
        raise ConfigurationError("Пауза между страницами должна быть от 10 до 300 секунд")
    if not 1 <= preferences.source_evidence_days <= 3_650:
        raise ConfigurationError("Срок хранения должен быть от 1 до 3650 дней")
    return AutomationPreferences(
        enabled=preferences.enabled,
        approval_reference=reference,
        max_detail_pages=preferences.max_detail_pages,
        minimum_delay_seconds=preferences.minimum_delay_seconds,
        source_evidence_days=preferences.source_evidence_days,
    )


def _search_toml(preferences: SearchPreferences) -> str:
    cities = ", ".join(_toml_string(city) for city in preferences.cities)
    return (
        "[search]\n"
        f"interval_minutes = {preferences.interval_minutes}\n"
        f"minimum_notification_score = {preferences.minimum_notification_score}\n"
        f"minimum_price_drop_percent = {preferences.minimum_price_drop_percent:.1f}\n"
        f"cities = [{cities}]\n"
        f"minimum_price = {preferences.minimum_price or 0}\n"
        f"maximum_price = {preferences.maximum_price or 0}\n"
    )


def _toml_string(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _toml_boolean(value: bool) -> str:
    return "true" if value else "false"


def _update_section_values(source: str, name: str, values: dict[str, str]) -> str:
    lines = source.splitlines(keepends=True)
    header = f"[{name}]"
    start = next(
        (index for index, line in enumerate(lines) if line.partition("#")[0].strip() == header),
        None,
    )
    rendered = {key: f"{key} = {value}\n" for key, value in values.items()}
    if start is None:
        separator = "" if not source or source.endswith("\n\n") else "\n"
        body = "".join(rendered.values())
        return f"{source}{separator}{header}\n{body}"
    end = len(lines)
    for index in range(start + 1, len(lines)):
        if lines[index].lstrip().startswith("["):
            end = index
            break
    found: set[str] = set()
    for index in range(start + 1, end):
        key, separator, _value = lines[index].partition("=")
        normalized_key = key.strip()
        if separator and normalized_key in rendered:
            lines[index] = rendered[normalized_key]
            found.add(normalized_key)
    missing = "".join(rendered[key] for key in values if key not in found)
    if missing and not lines[end - 1].endswith("\n"):
        lines[end - 1] += "\n"
    lines.insert(end, missing)
    return "".join(lines)


def _replace_section(source: str, name: str, replacement: str) -> str:
    lines = source.splitlines(keepends=True)
    header = f"[{name}]"
    start = next((index for index, line in enumerate(lines) if line.strip() == header), None)
    if start is None:
        separator = "" if not source or source.endswith("\n\n") else "\n"
        return f"{source}{separator}{replacement}"
    end = len(lines)
    for index in range(start + 1, len(lines)):
        if lines[index].lstrip().startswith("["):
            end = index
            break
    return "".join(lines[:start]) + replacement + "".join(lines[end:])

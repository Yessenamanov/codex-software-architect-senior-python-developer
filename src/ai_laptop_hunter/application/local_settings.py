"""Validated persistence for the user-editable local search settings."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.config.models import SearchSettings
from ai_laptop_hunter.domain.errors import ConfigurationError

_ALLOWED_INTERVALS = frozenset({5, 15, 30, 60})


@dataclass(frozen=True, slots=True)
class SearchPreferences:
    interval_minutes: int
    minimum_notification_score: int
    minimum_price_drop_percent: float
    cities: tuple[str, ...]


class LocalSettingsService:
    """Update the search section while preserving unrelated local overrides."""

    def __init__(self, default_config: Path, local_config: Path, data_root: Path) -> None:
        self._default_config = default_config
        self._local_config = local_config
        self._data_root = data_root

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
    return SearchPreferences(
        interval_minutes=preferences.interval_minutes,
        minimum_notification_score=preferences.minimum_notification_score,
        minimum_price_drop_percent=preferences.minimum_price_drop_percent,
        cities=cities,
    )


def _search_toml(preferences: SearchPreferences) -> str:
    cities = ", ".join(_toml_string(city) for city in preferences.cities)
    return (
        "[search]\n"
        f"interval_minutes = {preferences.interval_minutes}\n"
        f"minimum_notification_score = {preferences.minimum_notification_score}\n"
        f"minimum_price_drop_percent = {preferences.minimum_price_drop_percent:.1f}\n"
        f"cities = [{cities}]\n"
    )


def _toml_string(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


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

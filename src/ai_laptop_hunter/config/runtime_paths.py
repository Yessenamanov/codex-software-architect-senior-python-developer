"""Resolve immutable package assets and per-user Windows runtime locations."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from ai_laptop_hunter.domain.errors import ConfigurationError

_APPLICATION_DIRECTORY = "Cookie Fresh"
# Preserve the complete 0.2.1 state, including pairing, configuration and locks.
_LEGACY_APPLICATION_DIRECTORY = "AI Laptop Hunter"
_DATABASE_NAME = "ai_laptop_hunter.sqlite3"


@dataclass(frozen=True, slots=True)
class RuntimePaths:
    application_data: Path
    default_config: Path
    local_config: Path
    seed_deals: Path
    knowledge_base: Path
    hardware_catalog: Path
    deal_policy: Path
    app_icon: Path
    app_font: Path
    ocr_models: Path
    chrome_extension: Path
    legacy_database_candidates: tuple[Path, ...]


def resolve_runtime_paths(
    environment: Mapping[str, str] | None = None,
    *,
    package_root: Path | None = None,
    source_root: Path | None = None,
    current_directory: Path | None = None,
    executable_directory: Path | None = None,
) -> RuntimePaths:
    """Resolve paths without creating directories or moving any user data."""
    values = os.environ if environment is None else environment
    local_app_data = values.get("LOCALAPPDATA", "").strip()
    if not local_app_data:
        raise ConfigurationError("LOCALAPPDATA is unavailable; cannot locate per-user data")

    resolved_package = package_root or Path(__file__).resolve().parents[1]
    detected_source = source_root or resolved_package.parents[1]
    detected_current = current_directory or Path.cwd()
    detected_executable = executable_directory or Path(sys.executable).resolve().parent
    bundled = resolved_package / "_bundled"
    source_config = detected_source / "config" / "default.toml"
    default_config = _asset(bundled / "default.toml", source_config)
    seed_deals = _asset(
        bundled / "seed_deals.json",
        detected_source / "resources" / "seed_deals.json",
    )
    knowledge_base = _asset(
        bundled / "knowledge_base.json",
        detected_source / "resources" / "knowledge_base.json",
    )
    hardware_catalog = _asset(
        bundled / "hardware_catalog.v1.json",
        detected_source / "resources" / "hardware_catalog.v1.json",
    )
    deal_policy = _asset(
        bundled / "deal_policy.v1.json",
        detected_source / "resources" / "deal_policy.v1.json",
    )
    app_icon = _asset(
        bundled / "app_icon.png",
        detected_source / "resources" / "icons" / "app_icon.png",
    )
    app_font = _asset(
        bundled / "Inter-Variable.ttf",
        detected_source / "resources" / "fonts" / "Inter-Variable.ttf",
    )
    ocr_models = _directory_asset(
        bundled / "ocr-models",
        detected_source / "data" / "ocr-runtime" / "paddlex" / "official_models",
    )
    chrome_extension = _directory_asset(
        detected_executable / "chrome-extension",
        detected_source / "extension" / "chrome" / "dist",
    )
    local_root = Path(local_app_data).expanduser().resolve()
    legacy_root = local_root / _LEGACY_APPLICATION_DIRECTORY
    application_data = (
        legacy_root if legacy_root.exists() else local_root / _APPLICATION_DIRECTORY
    )
    target_database = application_data / "data" / _DATABASE_NAME
    candidates = _unique_existing_candidates(
        (
            detected_source / "data" / _DATABASE_NAME,
            detected_current / "data" / _DATABASE_NAME,
            detected_executable / "data" / _DATABASE_NAME,
        ),
        excluded=target_database,
    )
    return RuntimePaths(
        application_data=application_data,
        default_config=default_config,
        local_config=application_data / "config" / "local.toml",
        seed_deals=seed_deals,
        knowledge_base=knowledge_base,
        hardware_catalog=hardware_catalog,
        deal_policy=deal_policy,
        app_icon=app_icon,
        app_font=app_font,
        ocr_models=ocr_models,
        chrome_extension=chrome_extension,
        legacy_database_candidates=candidates,
    )


def _asset(bundled: Path, source_fallback: Path) -> Path:
    if bundled.is_file():
        return bundled
    if source_fallback.is_file():
        return source_fallback
    raise ConfigurationError(f"Required packaged asset is missing: {bundled.name}")


def _directory_asset(bundled: Path, source_fallback: Path) -> Path:
    if bundled.is_dir():
        return bundled
    return source_fallback


def _unique_existing_candidates(
    candidates: tuple[Path, ...], *, excluded: Path
) -> tuple[Path, ...]:
    unique: list[Path] = []
    excluded_resolved = excluded.resolve()
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved == excluded_resolved or resolved in unique or not resolved.is_file():
            continue
        unique.append(resolved)
    return tuple(unique)

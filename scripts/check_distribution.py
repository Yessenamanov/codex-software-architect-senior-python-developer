"""Validate the minimum executable and data contract of an onedir Windows build."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REQUIRED_FILES = frozenset(
    {
        "default.toml",
        "app_icon.png",
        "Inter-Variable.ttf",
        "OFL.txt",
        "knowledge_base.json",
        "hardware_catalog.v1.json",
        "deal_policy.v1.json",
        "seed_deals.json",
        "build_manifest.json",
    }
)
REQUIRED_EXTENSION_FILES = frozenset(
    {
        "content_script.js",
        "manifest.json",
        "popup.css",
        "popup.html",
        "popup.js",
        "popup_copy.js",
        "service_worker.js",
        "icons/icon16.png",
        "icons/icon32.png",
        "icons/icon48.png",
        "icons/icon128.png",
    }
)
REQUIRED_OCR_MODELS = frozenset(
    {
        "PP-OCRv6_medium_det",
        "PP-OCRv6_medium_rec",
    }
)
_SHA_PATTERN = re.compile(r"^[0-9a-f]{40}$")
_SHORT_SHA_PATTERN = re.compile(r"^[0-9a-f]{12}$")


def distribution_errors(distribution: Path) -> tuple[str, ...]:
    errors: list[str] = []
    executable = distribution / "Cookie Fresh.exe"
    if not executable.is_file() or executable.stat().st_size == 0:
        errors.append("missing non-empty Cookie Fresh.exe")
    bundled = distribution / "_internal" / "ai_laptop_hunter" / "_bundled"
    found_assets = (
        {path.name for path in bundled.iterdir() if path.is_file()} if bundled.is_dir() else set()
    )
    missing_assets = REQUIRED_FILES - found_assets
    if missing_assets:
        errors.append(f"missing runtime assets: {sorted(missing_assets)}")
    if not any(distribution.rglob("qtbase_ru.qm")):
        errors.append("missing Russian Qt dialog translation (qtbase_ru.qm)")
    manifests = tuple(distribution.rglob("build_manifest.json"))
    if len(manifests) == 1:
        errors.extend(_build_manifest_errors(manifests[0]))
    elif len(manifests) > 1:
        errors.append("multiple packaged build identity manifests found")
    migrations = tuple(distribution.rglob("*.sql"))
    if not migrations:
        errors.append("missing packaged SQLite migrations")
    else:
        migration_names = {path.name for path in migrations}
        if "0011_deal_evaluations.sql" not in migration_names:
            errors.append("missing packaged Stage 4A migration")
        if "0012_deal_hot_notifications.sql" not in migration_names:
            errors.append("missing packaged Stage 4B migration")
        if "0013_human_deal_label_binding.sql" not in migration_names:
            errors.append("missing packaged Stage 7A migration")
        if "0014_current_listing_snapshot.sql" not in migration_names:
            errors.append(
                "missing packaged current snapshot migration (0014_current_listing_snapshot.sql)"
            )
    model_directories = {
        path.name
        for path in distribution.rglob("PP-OCRv6_medium_*")
        if path.is_dir() and (path / "inference.pdiparams").is_file()
    }
    missing_models = REQUIRED_OCR_MODELS - model_directories
    if missing_models:
        errors.append(f"missing bundled OCR models: {sorted(missing_models)}")
    extension = distribution / "chrome-extension"
    extension_files = (
        {path.relative_to(extension).as_posix() for path in extension.rglob("*") if path.is_file()}
        if extension.is_dir()
        else set()
    )
    missing_extension_files = REQUIRED_EXTENSION_FILES - extension_files
    if missing_extension_files:
        errors.append(f"missing Chrome extension files: {sorted(missing_extension_files)}")
    manifest = extension / "manifest.json"
    if manifest.is_file():
        try:
            manifest_data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            errors.append("invalid Chrome extension manifest")
        else:
            if manifest_data.get("manifest_version") != 3:
                errors.append("packaged Chrome extension is not Manifest V3")
            content_scripts = manifest_data.get("content_scripts")
            if not isinstance(content_scripts, list) or not any(
                isinstance(item, dict) and item.get("js") == ["content_script.js"]
                for item in content_scripts
            ):
                errors.append("packaged Chrome extension does not inject its content bundle")
            if "web_accessible_resources" in manifest_data:
                errors.append("packaged Chrome extension exposes unnecessary web resources")
    return tuple(errors)


def _build_manifest_errors(path: Path) -> list[str]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return ["invalid packaged build identity manifest"]
    version = payload.get("app_version")
    git_sha = payload.get("git_sha")
    short_sha = payload.get("short_git_sha")
    errors: list[str] = []
    if not isinstance(version, str) or not version.strip():
        errors.append("packaged build identity has no app version")
    git_sha_valid = isinstance(git_sha, str) and _SHA_PATTERN.fullmatch(git_sha) is not None
    if not git_sha_valid:
        errors.append("packaged build identity has an invalid Git SHA")
    short_sha_valid = (
        isinstance(short_sha, str) and _SHORT_SHA_PATTERN.fullmatch(short_sha) is not None
    )
    if not short_sha_valid or (git_sha_valid and short_sha != git_sha[:12]):
        errors.append("packaged build identity has an invalid short Git SHA")
    return errors


def main(arguments: list[str] | None = None) -> int:
    values = sys.argv[1:] if arguments is None else arguments
    if len(values) != 1:
        print("Usage: check_distribution.py <distribution-directory>")
        return 2
    distribution = Path(values[0])
    errors = distribution_errors(distribution)
    if errors:
        for error in errors:
            print(f"- {error}")
        return 1
    print(f"Windows distribution verified: {distribution}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

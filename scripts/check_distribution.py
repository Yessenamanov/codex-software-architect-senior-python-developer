"""Validate the minimum executable and data contract of an onedir Windows build."""

from __future__ import annotations

import json
import sys
from pathlib import Path

REQUIRED_FILES = frozenset(
    {
        "default.toml",
        "app_icon.png",
        "Inter-Variable.ttf",
        "OFL.txt",
        "knowledge_base.json",
        "seed_deals.json",
    }
)
REQUIRED_EXTENSION_FILES = frozenset(
    {
        "content_script.js",
        "manifest.json",
        "popup.css",
        "popup.html",
        "popup.js",
        "service_worker.js",
    }
)
REQUIRED_OCR_MODELS = frozenset(
    {
        "PP-OCRv6_medium_det",
        "PP-OCRv6_medium_rec",
    }
)


def distribution_errors(distribution: Path) -> tuple[str, ...]:
    errors: list[str] = []
    executable = distribution / "AI Laptop Hunter.exe"
    if not executable.is_file() or executable.stat().st_size == 0:
        errors.append("missing non-empty AI Laptop Hunter.exe")
    found_assets = {path.name for path in distribution.rglob("*") if path.is_file()}
    missing_assets = REQUIRED_FILES - found_assets
    if missing_assets:
        errors.append(f"missing runtime assets: {sorted(missing_assets)}")
    migrations = tuple(distribution.rglob("*.sql"))
    if not migrations:
        errors.append("missing packaged SQLite migrations")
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
        {path.name for path in extension.iterdir() if path.is_file()}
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

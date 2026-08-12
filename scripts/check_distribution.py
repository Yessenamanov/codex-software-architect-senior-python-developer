"""Validate the minimum executable and data contract of an onedir Windows build."""

from __future__ import annotations

import sys
from pathlib import Path

REQUIRED_FILES = frozenset(
    {
        "default.toml",
        "knowledge_base.json",
        "seed_deals.json",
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

"""Verify that a built wheel contains every immutable runtime asset."""

from __future__ import annotations

import sys
from pathlib import Path
from zipfile import BadZipFile, ZipFile

REQUIRED_ASSETS = frozenset(
    {
        "ai_laptop_hunter/_bundled/default.toml",
        "ai_laptop_hunter/_bundled/app_icon.png",
        "ai_laptop_hunter/_bundled/Inter-Variable.ttf",
        "ai_laptop_hunter/_bundled/Inter-OFL.txt",
        "ai_laptop_hunter/_bundled/knowledge_base.json",
        "ai_laptop_hunter/_bundled/hardware_catalog.v1.json",
        "ai_laptop_hunter/_bundled/deal_policy.v1.json",
        "ai_laptop_hunter/_bundled/seed_deals.json",
        "ai_laptop_hunter/infrastructure/migrations/0011_deal_evaluations.sql",
        "ai_laptop_hunter/infrastructure/migrations/0012_deal_hot_notifications.sql",
    }
)


def missing_assets(wheel_path: Path) -> frozenset[str]:
    try:
        with ZipFile(wheel_path) as wheel:
            names = frozenset(wheel.namelist())
    except (OSError, BadZipFile) as error:
        raise ValueError(f"Cannot inspect wheel: {wheel_path}") from error
    return REQUIRED_ASSETS - names


def main(arguments: list[str] | None = None) -> int:
    values = sys.argv[1:] if arguments is None else arguments
    if len(values) != 1:
        print("Usage: check_wheel.py <wheel-or-directory>")
        return 2
    candidate = Path(values[0])
    wheels = sorted(candidate.glob("ai_laptop_hunter-*.whl")) if candidate.is_dir() else [candidate]
    if len(wheels) != 1 or not wheels[0].is_file():
        print("Expected exactly one AI Laptop Hunter wheel")
        return 2
    missing = missing_assets(wheels[0])
    if missing:
        print(f"Wheel is missing runtime assets: {sorted(missing)}")
        return 1
    print(f"Wheel runtime assets verified: {wheels[0].name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

from pathlib import Path

import pytest

from ai_laptop_hunter.config.runtime_paths import resolve_runtime_paths
from ai_laptop_hunter.domain.errors import ConfigurationError


def test_runtime_paths_use_local_app_data_and_bundled_assets(tmp_path: Path) -> None:
    package = tmp_path / "package"
    bundled = package / "_bundled"
    bundled.mkdir(parents=True)
    for name in (
        "default.toml",
        "seed_deals.json",
        "knowledge_base.json",
        "hardware_catalog.v1.json",
        "deal_policy.v1.json",
        "app_icon.png",
        "Inter-Variable.ttf",
    ):
        (bundled / name).write_text("asset", encoding="utf-8")

    paths = resolve_runtime_paths(
        {"LOCALAPPDATA": str(tmp_path / "local")},
        package_root=package,
        source_root=tmp_path / "source",
        current_directory=tmp_path / "current",
        executable_directory=tmp_path / "executable",
    )

    assert paths.application_data == (tmp_path / "local" / "AI Laptop Hunter").resolve()
    assert paths.default_config == bundled / "default.toml"
    assert paths.hardware_catalog == bundled / "hardware_catalog.v1.json"
    assert paths.deal_policy == bundled / "deal_policy.v1.json"
    assert paths.local_config == paths.application_data / "config" / "local.toml"
    assert paths.app_icon == bundled / "app_icon.png"
    assert paths.app_font == bundled / "Inter-Variable.ttf"
    assert paths.ocr_models == (
        tmp_path / "source" / "data" / "ocr-runtime" / "paddlex" / "official_models"
    )
    assert paths.chrome_extension == tmp_path / "source" / "extension" / "chrome" / "dist"
    assert paths.legacy_database_candidates == ()


def test_runtime_paths_reject_missing_local_app_data(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="LOCALAPPDATA"):
        resolve_runtime_paths({}, package_root=tmp_path, source_root=tmp_path)

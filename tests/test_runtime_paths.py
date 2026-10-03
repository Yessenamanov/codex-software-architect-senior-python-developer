from pathlib import Path

import pytest

from ai_laptop_hunter.config.runtime_paths import resolve_runtime_paths
from ai_laptop_hunter.domain.errors import ConfigurationError
from ai_laptop_hunter.infrastructure.collector.pairing import PairingTokenStore
from ai_laptop_hunter.infrastructure.single_instance import SingleInstanceGuard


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

    assert paths.application_data == (tmp_path / "local" / "Cookie Fresh").resolve()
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


@pytest.mark.parametrize("new_root_exists", [False, True])
def test_upgrade_keeps_complete_legacy_state_and_lock(
    tmp_path: Path, new_root_exists: bool
) -> None:
    legacy = tmp_path / "local" / "AI Laptop Hunter"
    current = legacy.parent / "Cookie Fresh"
    expected: dict[Path, bytes] = {}
    for name, content in (
        ("data/ai_laptop_hunter.sqlite3", b"existing database"),
        ("config/local.toml", b"existing configuration"),
        ("personalization/selection.json", b"existing selection"),
    ):
        path = legacy / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        expected[path] = content
    pairing = legacy / "config" / "chrome-pairing.json"
    token = PairingTokenStore(pairing).load_or_create()
    expected[pairing] = pairing.read_bytes()
    if new_root_exists:
        current.mkdir()
        (current / "untouched.txt").write_text("keep", encoding="utf-8")

    paths = resolve_runtime_paths(
        {"LOCALAPPDATA": str(legacy.parent)},
        package_root=Path("src/ai_laptop_hunter"),
        source_root=Path.cwd(),
    )

    assert paths.application_data == legacy
    assert paths.local_config == legacy / "config" / "local.toml"
    assert PairingTokenStore(pairing).load_or_create() == token
    for path, content in expected.items():
        assert path.read_bytes() == content
    assert current.exists() is new_root_exists
    old_guard = SingleInstanceGuard(legacy / "application.lock")
    new_guard = SingleInstanceGuard(paths.application_data / "application.lock")
    try:
        assert old_guard.try_acquire()
        assert not new_guard.try_acquire()
    finally:
        old_guard.release()
        new_guard.release()


def test_empty_legacy_root_is_reused_without_creating_another_root(tmp_path: Path) -> None:
    legacy = tmp_path / "AI Laptop Hunter"
    legacy.mkdir()
    paths = resolve_runtime_paths(
        {"LOCALAPPDATA": str(tmp_path)},
        package_root=Path("src/ai_laptop_hunter"),
        source_root=Path.cwd(),
    )
    assert paths.application_data == legacy
    assert not (tmp_path / "Cookie Fresh").exists()

from pathlib import Path

import pytest

from ai_laptop_hunter.application.seller_intelligence import policy_from_settings
from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.domain.errors import ConfigurationError


def test_default_configuration_is_valid() -> None:
    settings = load_settings(Path("config/default.toml"))

    assert settings.name == "Cookie Fresh"
    assert settings.search.minimum_notification_score == 90
    assert settings.storage.database_path.name == "ai_laptop_hunter.sqlite3"
    assert settings.desktop.single_instance_enabled is True
    assert settings.desktop.close_to_tray is True
    assert settings.olx.enabled is True
    assert settings.chrome_collector.enabled is True
    assert settings.chrome_collector.host == "127.0.0.1"
    assert settings.chrome_collector.run_timeout_seconds == 1800
    assert settings.chrome_collector.max_detail_pages == 10
    assert settings.chrome_collector.navigation_timeout_ms == 30_000
    assert settings.chrome_collector.minimum_delay_ms == 3_000
    assert settings.analysis_worker.enabled is False
    assert settings.analysis_worker.max_attempts == 3
    assert settings.retention.enabled is False
    assert settings.retention.source_evidence_days == 90
    assert not hasattr(settings, "olx_approval")
    assert policy_from_settings(settings.seller_intelligence).auto_ignore_score_threshold == 90


def test_close_to_tray_requires_enabled_tray(tmp_path: Path) -> None:
    source = Path("config/default.toml").read_text(encoding="utf-8")
    invalid = source.replace("tray_enabled = true", "tray_enabled = false")
    config_path = tmp_path / "config" / "default.toml"
    config_path.parent.mkdir()
    config_path.write_text(invalid, encoding="utf-8")

    with pytest.raises(ConfigurationError, match="close_to_tray requires"):
        load_settings(config_path)


def test_local_configuration_overrides_only_selected_known_values(tmp_path: Path) -> None:
    override = tmp_path / "local.toml"
    override.write_text(
        "[desktop]\nshow_minimize_notification = false\n",
        encoding="utf-8",
    )

    settings = load_settings(Path("config/default.toml"), override)

    assert settings.desktop.show_minimize_notification is False
    assert settings.desktop.tray_enabled is True
    assert settings.search.minimum_notification_score == 90


def test_zero_notification_score_is_valid(tmp_path: Path) -> None:
    override = tmp_path / "local.toml"
    override.write_text(
        "[search]\nminimum_notification_score = 0\n",
        encoding="utf-8",
    )

    settings = load_settings(Path("config/default.toml"), override)

    assert settings.search.minimum_notification_score == 0


def test_local_configuration_rejects_unknown_keys(tmp_path: Path) -> None:
    override = tmp_path / "local.toml"
    override.write_text("[desktop]\nunknown_option = true\n", encoding="utf-8")

    with pytest.raises(
        ConfigurationError, match="Unknown configuration key: desktop.unknown_option"
    ):
        load_settings(Path("config/default.toml"), override)


def test_data_root_controls_all_mutable_paths(tmp_path: Path) -> None:
    data_root = tmp_path / "AI Laptop Hunter"

    settings = load_settings(Path("config/default.toml"), data_root=data_root)

    assert settings.storage.database_path == data_root / "data" / "ai_laptop_hunter.sqlite3"
    assert settings.storage.backup_directory == data_root / "backups"
    assert settings.logging.directory == data_root / "logs"


def test_enabled_chrome_collector_requires_allowlisted_extension(tmp_path: Path) -> None:
    source = Path("config/default.toml").read_text(encoding="utf-8")
    invalid = source.replace(
        "[chrome_collector]\nenabled = false", "[chrome_collector]\nenabled = true"
    ).replace(
        'allowed_extension_ids = ["khfkkndegceoimingfldmaiheakgdhcc"]',
        "allowed_extension_ids = []",
    )
    config_path = tmp_path / "default.toml"
    config_path.write_text(invalid, encoding="utf-8")

    with pytest.raises(ConfigurationError, match="requires at least one allowed extension ID"):
        load_settings(config_path)


def test_chrome_collector_rejects_unsafe_navigation_delay(tmp_path: Path) -> None:
    source = Path("config/default.toml").read_text(encoding="utf-8")
    invalid = source.replace("inter_detail_delay_ms = 3000", "inter_detail_delay_ms = 0")
    config_path = tmp_path / "default.toml"
    config_path.write_text(invalid, encoding="utf-8")

    with pytest.raises(ConfigurationError, match="invalid or missing value"):
        load_settings(config_path)


def test_retention_period_is_bounded(tmp_path: Path) -> None:
    source = Path("config/default.toml").read_text(encoding="utf-8")
    invalid = source.replace("source_evidence_days = 90", "source_evidence_days = 0")
    config_path = tmp_path / "default.toml"
    config_path.write_text(invalid, encoding="utf-8")

    with pytest.raises(ConfigurationError, match="invalid or missing value"):
        load_settings(config_path)


@pytest.mark.parametrize(
    "legacy",
    [
        "",
        '[olx_approval]\nconfirmed = false\nreference = ""\nconfirmed_at = ""\n',
        '[olx_approval]\nconfirmed = true\nreference = "old ticket"\n'
        'confirmed_at = "invalid date"\n',
        '[olx_approval]\nconfirmed = "obsolete"\nreference = 42\nconfirmed_at = false\n',
    ],
)
def test_automation_ignores_legacy_approval_even_when_invalid(
    tmp_path: Path, legacy: str
) -> None:
    override = tmp_path / "local.toml"
    override.write_text("[analysis_worker]\nenabled = true\n" + legacy, encoding="utf-8")
    settings = load_settings(Path("config/default.toml"), override, tmp_path)
    assert settings.olx.enabled
    assert settings.chrome_collector.enabled
    assert settings.analysis_worker.enabled
    assert not hasattr(settings, "olx_approval")


def test_pairing_extension_allowlist_validation_remains_required(tmp_path: Path) -> None:
    override = tmp_path / "local.toml"
    override.write_text('[chrome_collector]\nallowed_extension_ids = []\n', encoding="utf-8")
    with pytest.raises(ConfigurationError, match="at least one allowed extension ID"):
        load_settings(Path("config/default.toml"), override, tmp_path)

from pathlib import Path

import pytest

from ai_laptop_hunter.application.local_settings import (
    AutomationPreferences,
    LocalSettingsService,
    SearchPreferences,
)
from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.domain.errors import ConfigurationError


def test_search_settings_are_validated_and_preserve_other_overrides(tmp_path: Path) -> None:
    local = tmp_path / "config" / "local.toml"
    local.parent.mkdir()
    local.write_text("[desktop]\nshow_minimize_notification = false\n", encoding="utf-8")
    service = LocalSettingsService(Path("config/default.toml"), local, tmp_path)

    saved = service.save_search(SearchPreferences(30, 85, 12.5, (" Астана ", "Алматы", "Астана")))

    assert saved.interval_minutes == 30
    assert saved.minimum_notification_score == 85
    assert saved.minimum_price_drop_percent == 12.5
    assert saved.cities == ("Астана", "Алматы")
    assert "show_minimize_notification = false" in local.read_text(encoding="utf-8")
    assert service.current_search() == saved


def test_invalid_search_settings_do_not_replace_existing_file(tmp_path: Path) -> None:
    local = tmp_path / "local.toml"
    local.write_text("[desktop]\nshow_minimize_notification = false\n", encoding="utf-8")
    original = local.read_bytes()
    service = LocalSettingsService(Path("config/default.toml"), local, tmp_path)

    with pytest.raises(ConfigurationError, match="Search interval"):
        service.save_search(SearchPreferences(10, 90, 10, ()))

    assert local.read_bytes() == original


def test_automation_can_be_enabled_and_disabled_with_a_durable_approval_record(
    tmp_path: Path,
) -> None:
    local = tmp_path / "config" / "local.toml"
    local.parent.mkdir()
    local.write_text("[desktop]\nshow_minimize_notification = false\n", encoding="utf-8")
    service = LocalSettingsService(Path("config/default.toml"), local, tmp_path)

    enabled = service.save_automation(AutomationPreferences(True, "OLX ticket 12345", 7, 20, 60))

    assert enabled.enabled is True
    assert enabled.approval_confirmed is True
    assert enabled.approval_reference == "OLX ticket 12345"
    assert enabled.confirmed_at
    assert enabled.max_detail_pages == 7
    assert enabled.minimum_delay_seconds == 20
    assert enabled.source_evidence_days == 60
    loaded = load_settings(Path("config/default.toml"), local, tmp_path)
    assert loaded.olx.enabled is True
    assert loaded.chrome_collector.enabled is True
    assert loaded.analysis_worker.enabled is True
    assert loaded.retention.enabled is True
    assert "show_minimize_notification = false" in local.read_text(encoding="utf-8")

    disabled = service.save_automation(AutomationPreferences(False, "", 7, 20, 60))

    assert disabled.enabled is False
    assert disabled.approval_confirmed is True
    loaded = load_settings(Path("config/default.toml"), local, tmp_path)
    assert loaded.olx.enabled is False
    assert loaded.chrome_collector.enabled is False
    assert loaded.analysis_worker.enabled is False
    assert loaded.retention.enabled is True


def test_automation_requires_written_approval_reference_without_replacing_file(
    tmp_path: Path,
) -> None:
    local = tmp_path / "local.toml"
    local.write_text("[desktop]\nshow_minimize_notification = false\n", encoding="utf-8")
    original = local.read_bytes()
    service = LocalSettingsService(Path("config/default.toml"), local, tmp_path)

    with pytest.raises(ConfigurationError, match="номер обращения"):
        service.save_automation(AutomationPreferences(True, "", 10, 10, 90))

    assert local.read_bytes() == original

from pathlib import Path

import pytest

from ai_laptop_hunter.application.local_settings import (
    AutomationPreferences,
    LocalSettingsService,
    SearchPreferences,
)
from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.domain.errors import ConfigurationError


def test_fresh_default_city_is_ekibastuz_and_saved_geography_is_preserved(
    tmp_path: Path,
) -> None:
    default = Path("config/default.toml")
    assert load_settings(default, data_root=tmp_path).search.cities == ("Экибастуз",)

    local = tmp_path / "local.toml"
    local.write_text('[search]\ncities = ["Астана"]\n', encoding="utf-8")
    assert load_settings(default, local, tmp_path).search.cities == ("Астана",)

    local.write_text("[search]\ncities = []\n", encoding="utf-8")
    assert load_settings(default, local, tmp_path).search.cities == ()


def test_search_settings_are_validated_and_preserve_other_overrides(tmp_path: Path) -> None:
    local = tmp_path / "config" / "local.toml"
    local.parent.mkdir()
    local.write_text("[desktop]\nshow_minimize_notification = false\n", encoding="utf-8")
    service = LocalSettingsService(Path("config/default.toml"), local, tmp_path)

    saved = service.save_search(
        SearchPreferences(30, 85, 12.5, (" Астана ", "Алматы", "Астана"), 50_000, 350_000)
    )

    assert saved.interval_minutes == 30
    assert saved.minimum_notification_score == 85
    assert saved.minimum_price_drop_percent == 12.5
    assert saved.cities == ("Астана", "Алматы")
    assert saved.minimum_price == 50_000
    assert saved.maximum_price == 350_000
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


def test_search_price_range_can_be_empty_or_one_sided_and_rejects_invalid_range(
    tmp_path: Path,
) -> None:
    service = LocalSettingsService(
        Path("config/default.toml"), tmp_path / "local.toml", tmp_path
    )
    minimum_only = service.save_search(SearchPreferences(15, 90, 10, (), 80_000, None))
    assert minimum_only.minimum_price == 80_000
    saved = service.save_search(SearchPreferences(15, 90, 10, (), None, 200_000))
    assert saved.minimum_price is None
    assert saved.maximum_price == 200_000
    assert service.save_search(SearchPreferences(15, 90, 10, ())).maximum_price is None
    with pytest.raises(ConfigurationError, match="Цена от"):
        service.save_search(SearchPreferences(15, 90, 10, (), 300_000, 200_000))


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

from pathlib import Path

import pytest

from ai_laptop_hunter.application.local_settings import (
    LocalSettingsService,
    SearchPreferences,
)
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

from pathlib import Path

import pytest

from ai_laptop_hunter.application.local_settings import (
    AutomationPreferences,
    LocalSettingsService,
    PersonalizationPreferences,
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


def test_automation_can_be_enabled_and_disabled_without_approval(
    tmp_path: Path,
) -> None:
    local = tmp_path / "config" / "local.toml"
    local.parent.mkdir()
    local.write_text("[desktop]\nshow_minimize_notification = false\n", encoding="utf-8")
    service = LocalSettingsService(Path("config/default.toml"), local, tmp_path)

    enabled = service.save_automation(AutomationPreferences(True, 50, 20, 60))

    assert enabled.enabled is True
    assert "olx_approval" not in local.read_text(encoding="utf-8")
    assert enabled.max_detail_pages == 50
    assert enabled.minimum_delay_seconds == 20
    assert enabled.source_evidence_days == 60
    loaded = load_settings(Path("config/default.toml"), local, tmp_path)
    assert loaded.olx.enabled is True
    assert loaded.chrome_collector.enabled is True
    assert loaded.analysis_worker.enabled is True
    assert loaded.retention.enabled is True
    assert "show_minimize_notification = false" in local.read_text(encoding="utf-8")

    disabled = service.save_automation(AutomationPreferences(False, 50, 20, 60))

    assert disabled.enabled is False
    loaded = load_settings(Path("config/default.toml"), local, tmp_path)
    assert loaded.olx.enabled is False
    assert loaded.chrome_collector.enabled is False
    assert loaded.analysis_worker.enabled is False
    assert loaded.retention.enabled is True


def test_automation_preserves_but_ignores_legacy_approval(
    tmp_path: Path,
) -> None:
    local = tmp_path / "local.toml"
    legacy = '[olx_approval]\nconfirmed = true\nreference = "old ticket"\nconfirmed_at = "bad"\n'
    local.write_text(legacy, encoding="utf-8")
    service = LocalSettingsService(Path("config/default.toml"), local, tmp_path)

    assert service.save_automation(AutomationPreferences(True, 10, 10, 90)).enabled
    assert legacy in local.read_text(encoding="utf-8")


def test_invalid_collection_delay_does_not_replace_file(tmp_path: Path) -> None:
    local = tmp_path / "local.toml"
    local.write_text("[desktop]\nshow_minimize_notification = false\n", encoding="utf-8")
    original = local.read_bytes()
    service = LocalSettingsService(Path("config/default.toml"), local, tmp_path)
    with pytest.raises(ConfigurationError, match="Пауза"):
        service.save_automation(AutomationPreferences(True, 10, 1, 90))
    assert local.read_bytes() == original


def test_personalization_default_and_explicit_toggle_preserve_other_toml(tmp_path: Path) -> None:
    local = tmp_path / "local.toml"
    original = (
        '# keep this comment\n[search]\ncities = ["Астана"]\n[desktop]\n'
        'show_minimize_notification = false\n'
    )
    local.write_text(original, encoding="utf-8")
    service = LocalSettingsService(Path("config/default.toml"), local, tmp_path)
    assert service.current_personalization().ranking_enabled is False
    for enabled in (True, False):
        saved = service.save_personalization(PersonalizationPreferences(enabled))
        assert saved.ranking_enabled is enabled
        assert service.current_personalization() == saved
        assert local.read_text(encoding="utf-8").startswith(original)
        assert service.current_search().cities == ("Астана",)
    assert not local.with_suffix(".candidate.toml").exists()


def test_personalization_rejects_non_boolean_before_writing(tmp_path: Path) -> None:
    local = tmp_path / "local.toml"
    service = LocalSettingsService(Path("config/default.toml"), local, tmp_path)
    with pytest.raises(ConfigurationError, match="boolean"):
        service.save_personalization(PersonalizationPreferences(1))  # type: ignore[arg-type]
    assert not local.exists()


def test_personalization_preserves_section_header_comments(tmp_path: Path) -> None:
    local = tmp_path / "local.toml"
    local.write_text(
        "[personalization] # owner preference\nranking_enabled = false\n"
        "[desktop]\nshow_minimize_notification = false\n", encoding="utf-8"
    )
    service = LocalSettingsService(Path("config/default.toml"), local, tmp_path)
    assert service.save_personalization(PersonalizationPreferences(True)).ranking_enabled
    saved = local.read_text(encoding="utf-8")
    assert saved.count("[personalization]") == 1
    assert "# owner preference" in saved
    assert "show_minimize_notification = false" in saved


@pytest.mark.parametrize("source", ["[personalization]", "[personalization]\n# owner note"])
def test_personalization_missing_key_without_terminal_newline_is_saved(
    tmp_path: Path, source: str
) -> None:
    local = tmp_path / "local.toml"
    local.write_text(source, encoding="utf-8")
    service = LocalSettingsService(Path("config/default.toml"), local, tmp_path)
    assert service.save_personalization(PersonalizationPreferences(True)).ranking_enabled is True
    assert service.current_personalization().ranking_enabled is True
    assert source in local.read_text(encoding="utf-8")


@pytest.mark.parametrize("text", [
    "[personalization]\nunknown = true\n",
    "[desktop]\nunknown = true\n",
    "[search]\ninterval_minutes = 0\n",
    "invalid TOML [",
])
def test_personalization_candidate_validation_preserves_invalid_original(
    tmp_path: Path, text: str
) -> None:
    local = tmp_path / "local.toml"
    local.write_text(text, encoding="utf-8")
    service = LocalSettingsService(Path("config/default.toml"), local, tmp_path)
    before = local.read_bytes()
    with pytest.raises(ConfigurationError):
        service.save_personalization(PersonalizationPreferences(True))
    assert local.read_bytes() == before
    assert not local.with_suffix(".candidate.toml").exists()


def test_personalization_replace_failure_preserves_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    local = tmp_path / "local.toml"
    local.write_text("[personalization]\nranking_enabled = false\n", encoding="utf-8")
    service = LocalSettingsService(Path("config/default.toml"), local, tmp_path)
    before = local.read_bytes()
    replace_file = Mock(side_effect=OSError("cannot replace"))
    monkeypatch.setattr("ai_laptop_hunter.application.local_settings.os.replace", replace_file)
    with pytest.raises(ConfigurationError):
        service.save_personalization(PersonalizationPreferences(True))
    replace_file.assert_called_once()
    assert local.read_bytes() == before
    assert not local.with_suffix(".candidate.toml").exists()


def test_city_aliases_are_saved_canonically_in_owner_order(tmp_path: Path) -> None:

    local = tmp_path / "local.toml"

    service = LocalSettingsService(Path("config/default.toml"), local, tmp_path)

    saved = service.save_search(
        SearchPreferences(
            15, 90, 10, ("Алмата", "алма-ата", "Аксу, Павлодарская область", "Астана")
        )
    )

    assert saved.cities == ("Алматы", "Аксу", "Астана")

    assert load_settings(Path("config/default.toml"), local, tmp_path).search.cities == saved.cities

    before = local.read_bytes()

    with pytest.raises(ConfigurationError, match="Madeup"):
        service.save_search(SearchPreferences(15, 90, 10, ("Madeup",)))

    assert local.read_bytes() == before


def test_legacy_delay_is_preserved_but_normal_delay_is_separate(tmp_path: Path) -> None:

    local = tmp_path / "local.toml"

    local.write_text("[chrome_collector]\nminimum_delay_ms = 10000\n", encoding="utf-8")

    service = LocalSettingsService(Path("config/default.toml"), local, tmp_path)

    assert service.current_automation().minimum_delay_seconds == 3

    service.save_automation(AutomationPreferences(True, 50, 3, 90))

    assert "minimum_delay_ms = 10000" in local.read_text(encoding="utf-8")

    assert "inter_detail_delay_ms = 3000" in local.read_text(encoding="utf-8")

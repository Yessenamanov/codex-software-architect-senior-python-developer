from pathlib import Path

from ai_laptop_hunter.application.local_settings import (
    PersonalizationPreferences,
    SearchPreferences,
)
from ai_laptop_hunter.config.models import SearchSettings
from ai_laptop_hunter.config.runtime_paths import RuntimePaths
from ai_laptop_hunter.presentation.main import (
    _load_settings_recovering_local,
    _RuntimeLocalSettingsService,
)


def _runtime_paths(tmp_path: Path, local_config: Path) -> RuntimePaths:
    placeholder = tmp_path / "unused"
    return RuntimePaths(
        application_data=tmp_path,
        default_config=Path("config/default.toml"),
        local_config=local_config,
        seed_deals=placeholder,
        knowledge_base=placeholder,
        hardware_catalog=placeholder,
        deal_policy=placeholder,
        app_icon=placeholder,
        app_font=placeholder,
        ocr_models=placeholder,
        chrome_extension=placeholder,
        legacy_database_candidates=(),
    )


def test_invalid_local_config_is_quarantined_and_defaults_remain_startable(
    tmp_path: Path,
) -> None:
    local = tmp_path / "config" / "local.toml"
    local.parent.mkdir(parents=True)
    local.write_text("this is not valid TOML = [", encoding="utf-8")

    settings, quarantined = _load_settings_recovering_local(_runtime_paths(tmp_path, local))

    assert settings.search.interval_minutes == 15
    assert quarantined == local.with_suffix(".corrupt.toml")
    assert quarantined.is_file()
    assert not local.exists()


def test_saved_search_is_applied_to_runtime_callback_after_atomic_persistence(
    tmp_path: Path,
) -> None:
    local = tmp_path / "config" / "local.toml"
    applied: list[SearchSettings] = []
    service = _RuntimeLocalSettingsService(
        Path("config/default.toml"),
        local,
        tmp_path,
        applied.append,
    )

    saved = service.save_search(
        SearchPreferences(30, 85, 12.5, ("Астана",), 50_000, 350_000)
    )

    assert applied == [saved]
    assert service.current_search() == saved
    # Ranking persistence is deliberately restart-bound, without the search hot-config callback.
    service.save_personalization(PersonalizationPreferences(True))
    assert applied == [saved]
    assert service.current_personalization().ranking_enabled is True

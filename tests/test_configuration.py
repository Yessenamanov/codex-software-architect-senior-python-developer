from pathlib import Path

from ai_laptop_hunter.config.loader import load_settings


def test_default_configuration_is_valid() -> None:
    settings = load_settings(Path("config/default.toml"))

    assert settings.search.minimum_notification_score == 90
    assert settings.storage.database_path.name == "ai_laptop_hunter.sqlite3"

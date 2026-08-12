from pathlib import Path

from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.application.seller_intelligence import policy_from_settings


def test_default_configuration_is_valid() -> None:
    settings = load_settings(Path("config/default.toml"))

    assert settings.search.minimum_notification_score == 90
    assert settings.storage.database_path.name == "ai_laptop_hunter.sqlite3"
    assert policy_from_settings(settings.seller_intelligence).auto_ignore_score_threshold == 90

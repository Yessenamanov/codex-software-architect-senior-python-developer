import logging
from pathlib import Path

from ai_laptop_hunter.config.models import LoggingSettings
from ai_laptop_hunter.infrastructure.logging import configure_logging


def test_logging_redacts_configured_plain_and_json_secrets(tmp_path: Path) -> None:
    configure_logging(
        LoggingSettings(directory=tmp_path, level="INFO", max_bytes=100_000, backup_count=1),
        ("token", "password"),
    )
    logging.getLogger("test").info('token=plain-secret payload={"password": "json-secret"}')
    for handler in logging.getLogger().handlers:
        handler.flush()

    contents = (tmp_path / "application.log").read_text(encoding="utf-8")
    assert "plain-secret" not in contents
    assert "json-secret" not in contents
    assert contents.count("[REDACTED]") == 2


def test_logging_redacts_telegram_token_embedded_in_api_url(tmp_path: Path) -> None:
    configure_logging(
        LoggingSettings(directory=tmp_path, level="INFO", max_bytes=100_000, backup_count=1)
    )
    token = "123456:abcdefghijklmnopqrstuvwxyzABCDE"
    logging.getLogger("application").warning(
        "Request failed: https://api.telegram.org/bot%s/sendMessage", token
    )
    for handler in logging.getLogger().handlers:
        handler.flush()

    contents = (tmp_path / "application.log").read_text(encoding="utf-8")
    assert token not in contents
    assert "https://api.telegram.org/bot[REDACTED]/sendMessage" in contents

"""Structured application logging with rotation and secret redaction."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from logging.handlers import RotatingFileHandler

from ai_laptop_hunter.config.models import LoggingSettings


def configure_logging(settings: LoggingSettings, redacted_fields: Iterable[str] = ()) -> None:
    """Configure one rotating UTF-8 file handler for the process."""
    settings.directory.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        settings.directory / "application.log",
        encoding="utf-8",
        maxBytes=settings.max_bytes,
        backupCount=settings.backup_count,
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    handler.addFilter(SecretRedactionFilter(tuple(redacted_fields)))
    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
    root_logger.setLevel(settings.level)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


class SecretRedactionFilter(logging.Filter):
    """Redact configured key/value secrets before a record reaches disk."""

    def __init__(self, fields: tuple[str, ...]) -> None:
        super().__init__()
        self._telegram_url_pattern = re.compile(
            r"(?i)(https://api\.telegram\.org/bot)[^/\s]+(/)"
        )
        escaped = [re.escape(field) for field in fields if field]
        names = "|".join(escaped)
        self._json_pattern = (
            None
            if not names
            else re.compile(rf'(?i)(["\'](?:{names})["\']\s*:\s*)["\'][^"\']*["\']')
        )
        self._plain_pattern = (
            None if not names else re.compile(rf"(?i)(\b(?:{names})\b\s*[=:]\s*)[^\s,;]+")
        )

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        message = self._telegram_url_pattern.sub(r"\1[REDACTED]\2", message)
        if self._json_pattern is not None:
            message = self._json_pattern.sub(r'\1"[REDACTED]"', message)
        if self._plain_pattern is not None:
            message = self._plain_pattern.sub(r"\1[REDACTED]", message)
        record.msg = message
        record.args = ()
        return True

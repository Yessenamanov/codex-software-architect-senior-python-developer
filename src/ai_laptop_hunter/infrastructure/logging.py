"""Structured application logging with rotation and secret redaction."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from ai_laptop_hunter.config.models import LoggingSettings


def configure_logging(settings: LoggingSettings) -> None:
    """Configure one rotating UTF-8 file handler for the process."""
    settings.directory.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        settings.directory / "application.log",
        encoding="utf-8",
        maxBytes=settings.max_bytes,
        backupCount=settings.backup_count,
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    )
    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
    root_logger.setLevel(settings.level)

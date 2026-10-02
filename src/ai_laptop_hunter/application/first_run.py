"""Truthful first-run readiness checks and durable completion state."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from ai_laptop_hunter.application.backup_service import BackupService
from ai_laptop_hunter.application.chrome_extension_setup import ChromeExtensionSetup
from ai_laptop_hunter.application.collector_runtime import ChromeCollectorRuntime
from ai_laptop_hunter.domain.errors import ConfigurationError, PersistenceError

_COMPLETION_KEY = "first_run.v1.completed"


class TelegramSetup(Protocol):
    def is_configured(self) -> bool: ...


@dataclass(frozen=True, slots=True)
class FirstRunStatus:
    chrome_installed: bool
    extension_package_ready: bool
    telegram_configured: bool
    verified_backup: bool
    chrome_connected: bool
    olx_mode_enabled: bool
    completed: bool
    backup_detail: str

    @property
    def local_steps_done(self) -> int:
        return sum(
            (
                self.chrome_installed,
                self.extension_package_ready,
                self.telegram_configured,
                self.verified_backup,
            )
        )

    @property
    def local_ready(self) -> bool:
        return self.local_steps_done == 4


class FirstRunService:
    """Aggregate setup state from local configuration and the authenticated Chrome connection."""

    def __init__(
        self,
        connection: sqlite3.Connection,
        extension_setup: ChromeExtensionSetup,
        backup_service: BackupService,
        telegram_setup: TelegramSetup | None,
        collector_runtime: ChromeCollectorRuntime | None,
        *,
        olx_mode_enabled: bool,
    ) -> None:
        self._connection = connection
        self.extension_setup = extension_setup
        self.backup_service = backup_service
        self.telegram_setup = telegram_setup
        self.collector_runtime = collector_runtime
        self._olx_mode_enabled = olx_mode_enabled

    def status(self) -> FirstRunStatus:
        chrome = self.extension_setup.status()
        telegram_configured = False
        if self.telegram_setup is not None:
            try:
                telegram_configured = self.telegram_setup.is_configured()
            except ConfigurationError:
                telegram_configured = False
        verified_backup, backup_detail = self._backup_status()
        collector = None if self.collector_runtime is None else self.collector_runtime.snapshot()
        return FirstRunStatus(
            chrome_installed=chrome.chrome_installed,
            extension_package_ready=chrome.extension_package_ready,
            telegram_configured=telegram_configured,
            verified_backup=verified_backup,
            chrome_connected=False if collector is None else collector.connected,
            olx_mode_enabled=self._olx_mode_enabled if collector is None else collector.enabled,
            completed=self.is_completed(),
            backup_detail=backup_detail,
        )

    def is_completed(self) -> bool:
        try:
            row = self._connection.execute(
                "SELECT value_json FROM settings WHERE key = ?", (_COMPLETION_KEY,)
            ).fetchone()
        except sqlite3.Error as error:
            raise PersistenceError("Unable to read first-run state") from error
        if row is None:
            return False
        try:
            return json.loads(str(row[0])) is True
        except json.JSONDecodeError:
            return False

    def mark_completed(self) -> None:
        if not self.status().local_ready:
            raise ConfigurationError("Сначала завершите четыре локальных шага настройки")
        timestamp = datetime.now(UTC).isoformat(timespec="seconds")
        try:
            with self._connection:
                self._connection.execute(
                    """
                    INSERT INTO settings(key, value_json, updated_at)
                    VALUES (?, 'true', ?)
                    ON CONFLICT(key) DO UPDATE SET
                        value_json = excluded.value_json,
                        updated_at = excluded.updated_at
                    """,
                    (_COMPLETION_KEY, timestamp),
                )
        except sqlite3.Error as error:
            raise PersistenceError("Unable to save first-run state") from error

    def _backup_status(self) -> tuple[bool, str]:
        try:
            backups = self.backup_service.list()
            if not backups:
                return False, "Копий пока нет"
            latest = backups[0]
            self.backup_service.verify(latest.path)
        except (OSError, PersistenceError):
            return False, "Последняя копия не прошла проверку"
        return True, str(latest.path)

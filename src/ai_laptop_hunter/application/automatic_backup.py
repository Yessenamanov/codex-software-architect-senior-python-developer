"""Low-overhead automatic scheduling for verified SQLite backups."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event, Lock, Thread
from typing import cast

from ai_laptop_hunter.config.models import StorageSettings
from ai_laptop_hunter.infrastructure.backups import create_backup, list_backups

LOGGER = logging.getLogger(__name__)
_BACKUP_NAME_FORMAT = "ai_laptop_hunter-%Y%m%dT%H%M%SZ.sqlite3"
_FAILURE_RETRY_DELAY = timedelta(minutes=15)
_UNSET = object()


@dataclass(frozen=True, slots=True)
class AutomaticBackupSnapshot:
    state: str
    last_backup_at: datetime | None
    last_error: str | None


class ScheduledBackup:
    """Create at most one verified backup in each configured interval."""

    def __init__(self, settings: StorageSettings) -> None:
        self._settings = settings
        self._interval = timedelta(hours=settings.backup_interval_hours)

    def next_due_at(self, now: datetime) -> datetime:
        current = _aware_utc(now)
        latest = self.latest_backup_at()
        return current if latest is None else latest + self._interval

    def create_if_due(self, now: datetime) -> Path | None:
        current = _aware_utc(now)
        if current < self.next_due_at(current):
            return None
        return create_backup(
            self._settings.database_path,
            self._settings.backup_directory,
            self._settings.backup_retention_count,
            created_at=current,
        )

    def latest_backup_at(self) -> datetime | None:
        for path in list_backups(self._settings.backup_directory):
            try:
                parsed = datetime.strptime(path.name, _BACKUP_NAME_FORMAT)
            except ValueError:
                continue
            return parsed.replace(tzinfo=UTC)
        return None


class AutomaticBackupRuntime:
    """Wait until a backup is due without polling or using the UI connection."""

    def __init__(self, settings: StorageSettings) -> None:
        self._schedule = ScheduledBackup(settings)
        self._stop_requested = Event()
        self._thread: Thread | None = None
        self._snapshot_lock = Lock()
        self._snapshot = AutomaticBackupSnapshot(
            state="starting",
            last_backup_at=self._schedule.latest_backup_at(),
            last_error=None,
        )

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_requested.clear()
        self._thread = Thread(target=self._thread_main, name="automatic-backup", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 30) -> None:
        self._stop_requested.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
            if not thread.is_alive():
                self._thread = None

    def snapshot(self) -> AutomaticBackupSnapshot:
        with self._snapshot_lock:
            return self._snapshot

    def _thread_main(self) -> None:
        retry_at: datetime | None = None
        while not self._stop_requested.is_set():
            now = datetime.now(UTC)
            due_at = retry_at or self._schedule.next_due_at(now)
            if due_at > now:
                self._replace_snapshot(state="waiting")
                if self._stop_requested.wait((due_at - now).total_seconds()):
                    break
                continue
            try:
                backup = self._schedule.create_if_due(now)
                if backup is not None:
                    completed_at = self._schedule.latest_backup_at()
                    LOGGER.info("Created automatic SQLite backup: %s", backup.name)
                    self._replace_snapshot(
                        state="waiting", last_backup_at=completed_at, last_error=None
                    )
                retry_at = None
            except Exception as error:  # A backup failure must not terminate the desktop app.
                LOGGER.exception("Automatic SQLite backup failed")
                retry_at = datetime.now(UTC) + _FAILURE_RETRY_DELAY
                self._replace_snapshot(state="retrying", last_error=str(error))
        self._replace_snapshot(state="stopped")

    def _replace_snapshot(
        self,
        *,
        state: str,
        last_backup_at: datetime | None = None,
        last_error: str | None | object = _UNSET,
    ) -> None:
        with self._snapshot_lock:
            current = self._snapshot
            self._snapshot = AutomaticBackupSnapshot(
                state=state,
                last_backup_at=(
                    current.last_backup_at if last_backup_at is None else last_backup_at
                ),
                last_error=(
                    current.last_error
                    if last_error is _UNSET
                    else cast(str | None, last_error)
                ),
            )


def _aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("Backup schedule timestamp must include a timezone")
    return value.astimezone(UTC)

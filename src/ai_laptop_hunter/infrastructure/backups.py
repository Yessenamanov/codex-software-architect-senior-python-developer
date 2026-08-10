"""Verified SQLite backup creation and bounded local retention."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from ai_laptop_hunter.domain.errors import PersistenceError

_BACKUP_SUFFIX = ".sqlite3"


def create_backup(
    database_path: Path,
    backup_directory: Path,
    retention_count: int,
    *,
    created_at: datetime | None = None,
) -> Path:
    """Create a transactionally consistent copy, validate it, then prune old copies."""
    if retention_count < 1:
        raise ValueError("Backup retention count must be positive")
    if not database_path.is_file():
        raise PersistenceError("Cannot back up a missing database")
    backup_directory.mkdir(parents=True, exist_ok=True)
    timestamp = (created_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    backup_path = backup_directory / f"ai_laptop_hunter-{timestamp:%Y%m%dT%H%M%SZ}{_BACKUP_SUFFIX}"
    if backup_path.exists():
        raise PersistenceError("Backup filename collision")
    source: sqlite3.Connection | None = None
    destination: sqlite3.Connection | None = None
    try:
        source = sqlite3.connect(database_path)
        destination = sqlite3.connect(backup_path)
        try:
            source.backup(destination)
            integrity = destination.execute("PRAGMA integrity_check").fetchone()
            if integrity != ("ok",):
                raise PersistenceError("SQLite created an invalid backup")
        finally:
            if destination is not None:
                destination.close()
            if source is not None:
                source.close()
        _prune_backups(backup_directory, retention_count)
    except (sqlite3.Error, PersistenceError) as error:
        if backup_path.exists():
            backup_path.unlink()
        if isinstance(error, PersistenceError):
            raise
        raise PersistenceError("Unable to create SQLite backup") from error
    return backup_path


def _prune_backups(backup_directory: Path, retention_count: int) -> None:
    backups = sorted(
        backup_directory.glob(f"ai_laptop_hunter-*{_BACKUP_SUFFIX}"),
        key=lambda path: path.name,
        reverse=True,
    )
    for expired_backup in backups[retention_count:]:
        expired_backup.unlink()

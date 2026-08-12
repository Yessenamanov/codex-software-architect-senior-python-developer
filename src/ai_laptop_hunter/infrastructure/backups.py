"""Verified SQLite backup creation and bounded local retention."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.infrastructure.migrations.runner import apply_migrations, known_migration_versions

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


def list_backups(backup_directory: Path) -> list[Path]:
    """List only application-named backup files, newest first."""
    if not backup_directory.exists():
        return []
    return sorted(
        backup_directory.glob(f"ai_laptop_hunter-*{_BACKUP_SUFFIX}"),
        key=lambda path: path.name,
        reverse=True,
    )


def verify_backup(backup_path: Path) -> None:
    """Reject corrupt databases and backups created by an unknown newer schema."""
    if not backup_path.is_file():
        raise PersistenceError("Backup file does not exist")
    connection: sqlite3.Connection | None = None
    try:
        connection = sqlite3.connect(backup_path)
        connection.execute("PRAGMA query_only = ON")
        if connection.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise PersistenceError("Backup failed SQLite integrity validation")
        tables = {
            str(row[0])
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        if "schema_migrations" not in tables:
            raise PersistenceError("Backup does not contain schema migration history")
        versions = {
            str(row[0]) for row in connection.execute("SELECT version FROM schema_migrations")
        }
        unknown = versions - known_migration_versions()
        if unknown:
            raise PersistenceError("Backup uses a newer or unknown database schema")
    except sqlite3.Error as error:
        raise PersistenceError("Unable to validate SQLite backup") from error
    finally:
        if connection is not None:
            connection.close()


def restore_backup(
    *,
    backup_path: Path,
    database_path: Path,
    active_connection: sqlite3.Connection,
    backup_directory: Path,
    retention_count: int,
    restored_at: datetime | None = None,
) -> Path:
    """Restore a verified backup in place after preserving the current database."""
    resolved_backup = backup_path.resolve()
    if resolved_backup.parent != backup_directory.resolve():
        raise PersistenceError("Backup must belong to the configured backup directory")
    verify_backup(resolved_backup)
    existing_backup_count = len(list_backups(backup_directory))
    safety_backup = create_backup(
        database_path,
        backup_directory,
        max(retention_count, existing_backup_count + 1),
        created_at=restored_at,
    )
    source: sqlite3.Connection | None = None
    try:
        source = sqlite3.connect(resolved_backup)
        source.backup(active_connection)
        active_connection.execute("PRAGMA foreign_keys = ON")
        apply_migrations(active_connection)
        if active_connection.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise PersistenceError("Restored database failed integrity validation")
        _prune_backups(backup_directory, retention_count, protected_paths=(safety_backup,))
    except (sqlite3.Error, PersistenceError) as error:
        if source is not None:
            source.close()
            source = None
        _replace_from_file(safety_backup, active_connection)
        if isinstance(error, PersistenceError):
            raise
        raise PersistenceError("Unable to restore SQLite backup") from error
    finally:
        if source is not None:
            source.close()
    return safety_backup


def _prune_backups(
    backup_directory: Path,
    retention_count: int,
    *,
    protected_paths: tuple[Path, ...] = (),
) -> None:
    backups = sorted(
        backup_directory.glob(f"ai_laptop_hunter-*{_BACKUP_SUFFIX}"),
        key=lambda path: path.name,
        reverse=True,
    )
    protected = {path.resolve() for path in protected_paths}
    remaining_slots = max(0, retention_count - len(protected))
    retained_unprotected = 0
    for backup in backups:
        if backup.resolve() in protected:
            continue
        if retained_unprotected < remaining_slots:
            retained_unprotected += 1
            continue
        backup.unlink()


def _replace_from_file(source_path: Path, destination: sqlite3.Connection) -> None:
    source = sqlite3.connect(source_path)
    try:
        source.backup(destination)
    finally:
        source.close()

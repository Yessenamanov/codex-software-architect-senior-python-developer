"""Application boundary for verified local backup and restore operations."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ai_laptop_hunter.infrastructure.backups import (
    create_backup,
    list_backups,
    restore_backup,
    verify_backup,
)


@dataclass(frozen=True, slots=True)
class BackupEntry:
    path: Path
    size_bytes: int
    modified_at: datetime


class BackupService:
    """Expose configured backup operations without leaking policy into PySide6 widgets."""

    def __init__(
        self,
        *,
        database_path: Path,
        backup_directory: Path,
        retention_count: int,
        active_connection: sqlite3.Connection,
    ) -> None:
        self._database_path = database_path
        self._backup_directory = backup_directory
        self._retention_count = retention_count
        self._active_connection = active_connection

    def list(self) -> list[BackupEntry]:
        return [
            BackupEntry(
                path=path,
                size_bytes=path.stat().st_size,
                modified_at=datetime.fromtimestamp(path.stat().st_mtime).astimezone(),
            )
            for path in list_backups(self._backup_directory)
        ]

    def create(self, at: datetime | None = None) -> Path:
        return create_backup(
            self._database_path,
            self._backup_directory,
            self._retention_count,
            created_at=at,
        )

    def verify(self, backup_path: Path) -> None:
        verify_backup(backup_path)

    def restore(self, backup_path: Path, at: datetime | None = None) -> Path:
        return restore_backup(
            backup_path=backup_path,
            database_path=self._database_path,
            active_connection=self._active_connection,
            backup_directory=self._backup_directory,
            retention_count=self._retention_count,
            restored_at=at,
        )

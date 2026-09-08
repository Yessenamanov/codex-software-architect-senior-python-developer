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

    @property
    def backup_directory(self) -> Path:
        return self._backup_directory

    def create(self, at: datetime | None = None) -> Path:
        path = create_backup(
            self._database_path,
            self._backup_directory,
            self._retention_count,
            created_at=at,
        )
        self._write_restore_instructions()
        return path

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

    def _write_restore_instructions(self) -> None:
        readme = self._backup_directory / "README.txt"
        temporary = readme.with_suffix(".tmp")
        text = (
            "AI Laptop Hunter — как восстановить данные\n\n"
            "1. Установите и запустите AI Laptop Hunter на новом компьютере.\n"
            "2. Откройте вкладку «Резервные копии».\n"
            "3. Нажмите «Восстановить из файла» и выберите файл "
            "ai_laptop_hunter-*.sqlite3.\n"
            "4. Подтвердите восстановление. Приложение проверит файл и сначала "
            "создаст страховочную копию текущих данных.\n\n"
            "Файл можно выбрать прямо с флешки или из любой папки. При желании "
            "его можно заранее скопировать в:\n"
            "%LOCALAPPDATA%\\AI Laptop Hunter\\backups\n"
        )
        try:
            temporary.write_text(text, encoding="utf-8")
            temporary.replace(readme)
        except OSError:
            temporary.unlink(missing_ok=True)
            raise

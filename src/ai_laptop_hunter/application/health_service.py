"""Read-only operational diagnostics for the local desktop application."""

from __future__ import annotations

import importlib.util
import shutil
import sqlite3
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from ai_laptop_hunter.config.models import ApplicationSettings
from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.infrastructure.backups import list_backups, verify_backup
from ai_laptop_hunter.infrastructure.migrations.runner import known_migration_versions


class HealthStatus(StrEnum):
    PASS = "pass"
    WARNING = "warning"
    FAIL = "fail"
    INFO = "info"


@dataclass(frozen=True, slots=True)
class HealthCheck:
    code: str
    label: str
    status: HealthStatus
    details: str


@dataclass(frozen=True, slots=True)
class HealthReport:
    checks: tuple[HealthCheck, ...]

    @property
    def operational(self) -> bool:
        return all(check.status is not HealthStatus.FAIL for check in self.checks)


class HealthService:
    """Check local prerequisites without invoking OLX, downloading models, or mutating user data."""

    def __init__(
        self,
        settings: ApplicationSettings,
        connection: sqlite3.Connection,
    ) -> None:
        self._settings = settings
        self._connection = connection

    def run(self) -> HealthReport:
        checks = [
            self._database_integrity(),
            self._foreign_keys(),
            self._migration_state(),
            self._database_write_probe(),
            self._backup_state(),
            self._disk_state(),
            self._dependency("PySide6", required=True),
            self._dependency("playwright", required=False),
            self._dependency("paddleocr", required=False),
            HealthCheck(
                "olx_collection",
                "Автоматический сбор OLX",
                HealthStatus.WARNING if not self._settings.olx.enabled else HealthStatus.INFO,
                "Отключён конфигурацией до фиксации разрешённого способа и лимитов"
                if not self._settings.olx.enabled
                else "Включён конфигурацией; проверьте записанные разрешения и лимиты",
            ),
        ]
        return HealthReport(tuple(checks))

    def _database_integrity(self) -> HealthCheck:
        try:
            result = self._connection.execute("PRAGMA integrity_check").fetchone()
        except sqlite3.Error as error:
            return _fail("database_integrity", "Целостность базы", str(error))
        return HealthCheck(
            "database_integrity",
            "Целостность базы",
            HealthStatus.PASS if result == ("ok",) else HealthStatus.FAIL,
            "SQLite integrity_check: ok" if result == ("ok",) else f"SQLite: {result}",
        )

    def _foreign_keys(self) -> HealthCheck:
        try:
            violation = self._connection.execute("PRAGMA foreign_key_check").fetchone()
        except sqlite3.Error as error:
            return _fail("foreign_keys", "Внешние ключи", str(error))
        return HealthCheck(
            "foreign_keys",
            "Внешние ключи",
            HealthStatus.PASS if violation is None else HealthStatus.FAIL,
            "Нарушений нет" if violation is None else f"Найдено нарушение: {violation}",
        )

    def _migration_state(self) -> HealthCheck:
        try:
            applied = {
                str(row[0])
                for row in self._connection.execute("SELECT version FROM schema_migrations")
            }
        except sqlite3.Error as error:
            return _fail("migrations", "Миграции", str(error))
        expected = known_migration_versions()
        missing = expected - applied
        unknown = applied - expected
        if missing or unknown:
            return _fail(
                "migrations",
                "Миграции",
                f"Отсутствуют: {sorted(missing)}; неизвестны: {sorted(unknown)}",
            )
        return HealthCheck("migrations", "Миграции", HealthStatus.PASS, f"Применено: {len(applied)}")

    def _database_write_probe(self) -> HealthCheck:
        try:
            self._connection.execute("SAVEPOINT health_write_probe")
            self._connection.execute(
                "INSERT OR REPLACE INTO settings(key, value_json, updated_at) VALUES ('__health_probe__', '{}', 'probe')"
            )
            self._connection.execute("ROLLBACK TO health_write_probe")
            self._connection.execute("RELEASE health_write_probe")
        except sqlite3.Error as error:
            try:
                self._connection.execute("ROLLBACK TO health_write_probe")
                self._connection.execute("RELEASE health_write_probe")
            except sqlite3.Error:
                pass
            return _fail("database_write", "Запись в базу", str(error))
        return HealthCheck("database_write", "Запись в базу", HealthStatus.PASS, "Проверено с откатом")

    def _backup_state(self) -> HealthCheck:
        backups = list_backups(self._settings.storage.backup_directory)
        if not backups:
            return HealthCheck("backup", "Резервные копии", HealthStatus.WARNING, "Копий пока нет")
        try:
            verify_backup(backups[0])
        except PersistenceError as error:
            return _fail("backup", "Последняя резервная копия", str(error))
        return HealthCheck("backup", "Последняя резервная копия", HealthStatus.PASS, backups[0].name)

    def _disk_state(self) -> HealthCheck:
        path = self._settings.storage.database_path.parent
        usage = shutil.disk_usage(path)
        return HealthCheck(
            "disk",
            "Свободное место",
            HealthStatus.INFO,
            f"{usage.free / (1024 ** 3):.1f} GB доступно на диске базы",
        )

    @staticmethod
    def _dependency(module_name: str, *, required: bool) -> HealthCheck:
        available = importlib.util.find_spec(module_name) is not None
        status = HealthStatus.PASS if available else (HealthStatus.FAIL if required else HealthStatus.WARNING)
        return HealthCheck(
            f"dependency_{module_name.casefold()}",
            f"Компонент {module_name}",
            status,
            "Доступен" if available else "Не установлен; соответствующая функция недоступна",
        )


def _fail(code: str, label: str, details: str) -> HealthCheck:
    return HealthCheck(code, label, HealthStatus.FAIL, details)

"""Read-only operational diagnostics for the local desktop application."""

from __future__ import annotations

import importlib.util
import shutil
import sqlite3
from collections.abc import Callable
from concurrent.futures import CancelledError
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from ai_laptop_hunter.__about__ import __version__
from ai_laptop_hunter.application.analysis_worker import AnalysisWorkerSnapshot
from ai_laptop_hunter.application.collector_runtime import CollectorRuntimeSnapshot
from ai_laptop_hunter.config.models import ApplicationSettings
from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.infrastructure.backups import list_backups, verify_backup
from ai_laptop_hunter.infrastructure.migrations.runner import known_migration_versions
from ai_laptop_hunter.infrastructure.sqlite import open_connection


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

    @property
    def has_warnings(self) -> bool:
        return any(check.status is HealthStatus.WARNING for check in self.checks)


class HealthService:
    """Check local prerequisites without invoking OLX, downloading models, or mutating user data."""

    def __init__(
        self,
        settings: ApplicationSettings,
        database_path: Path | None = None,
        collector_status: Callable[[], CollectorRuntimeSnapshot] | None = None,
        analysis_status: Callable[[], AnalysisWorkerSnapshot] | None = None,
    ) -> None:
        self._settings = settings
        self._database_path = database_path or settings.storage.database_path
        self._collector_status = collector_status
        self._analysis_status = analysis_status

    def run(
        self,
        progress_callback: Callable[[int, str], None] | None = None,
        cancellation_requested: Callable[[], bool] | None = None,
    ) -> HealthReport:
        connection = open_connection(self._database_path)
        steps: tuple[tuple[str, Callable[[], HealthCheck]], ...] = (
            ("Проверка версии приложения", self._application_version),
            ("Проверка целостности SQLite", lambda: self._database_integrity(connection)),
            ("Проверка внешних ключей", lambda: self._foreign_keys(connection)),
            ("Проверка миграций", lambda: self._migration_state(connection)),
            ("Проверка записи с откатом", lambda: self._database_write_probe(connection)),
            ("Проверка резервной копии", self._backup_state),
            ("Проверка свободного места", self._disk_state),
            ("Проверка PySide6", lambda: self._dependency("PySide6", required=True)),
            ("Проверка Playwright", lambda: self._dependency("playwright", required=False)),
            (
                "Проверка PaddleOCR",
                lambda: self._dependency(
                    "paddleocr", required=self._settings.analysis_worker.enabled
                ),
            ),
            (
                "Проверка PaddlePaddle",
                lambda: self._dependency("paddle", required=self._settings.analysis_worker.enabled),
            ),
            (
                "Проверка Chrome collector",
                lambda: self._dependency(
                    "websockets", required=self._settings.chrome_collector.enabled
                ),
            ),
            ("Проверка режима OLX", self._olx_state),
            ("Проверка срока хранения", self._retention_state),
            ("Проверка соединения Chrome", self._chrome_collector_state),
            ("Проверка фонового анализа", self._analysis_worker_state),
        )
        checks: list[HealthCheck] = []
        try:
            for index, (label, check) in enumerate(steps):
                if cancellation_requested is not None and cancellation_requested():
                    raise CancelledError
                if progress_callback is not None:
                    progress_callback(round(index / len(steps) * 100), label)
                checks.append(check())
            if progress_callback is not None:
                progress_callback(100, "Самодиагностика завершена")
        finally:
            connection.close()
        return HealthReport(tuple(checks))

    @staticmethod
    def _application_version() -> HealthCheck:
        return HealthCheck(
            "application_version",
            "Версия приложения",
            HealthStatus.INFO,
            __version__,
        )

    def _olx_state(self) -> HealthCheck:
        return HealthCheck(
            "olx_collection",
            "Автоматический сбор OLX",
            HealthStatus.WARNING if not self._settings.olx.enabled else HealthStatus.INFO,
            "Отключён конфигурацией до фиксации разрешённого способа и лимитов"
            if not self._settings.olx.enabled
            else "Включён конфигурацией; проверьте записанные разрешения и лимиты",
        )

    def _chrome_collector_state(self) -> HealthCheck:
        if not self._settings.chrome_collector.enabled:
            return HealthCheck(
                "chrome_collector",
                "Соединение Chrome",
                HealthStatus.WARNING,
                "Отключено; настройте ID расширения и разрешённый режим сбора",
            )
        if self._collector_status is None:
            return HealthCheck(
                "chrome_collector",
                "Соединение Chrome",
                HealthStatus.WARNING,
                "Состояние коллектора недоступно в этой диагностике",
            )
        snapshot = self._collector_status()
        if snapshot.state == "failed":
            return _fail(
                "chrome_collector",
                "Соединение Chrome",
                snapshot.error or "Collector завершился с ошибкой",
            )
        return HealthCheck(
            "chrome_collector",
            "Соединение Chrome",
            HealthStatus.PASS if snapshot.connected else HealthStatus.WARNING,
            "Расширение подключено"
            if snapshot.connected
            else "Ожидается подключение расширения в выделенном профиле Chrome",
        )

    def _retention_state(self) -> HealthCheck:
        retention = self._settings.retention
        return HealthCheck(
            "source_retention",
            "Очистка исходных данных OLX",
            HealthStatus.INFO if retention.enabled else HealthStatus.WARNING,
            f"Включена; срок {retention.source_evidence_days} дней"
            if retention.enabled
            else "Заблокирована до письменного подтверждения срока хранения от OLX",
        )

    def _analysis_worker_state(self) -> HealthCheck:
        if not self._settings.analysis_worker.enabled:
            return HealthCheck(
                "analysis_worker",
                "Фоновый анализ",
                HealthStatus.WARNING,
                "Отключён до закрытия режима OLX и упаковки OCR",
            )
        if self._analysis_status is None:
            return HealthCheck(
                "analysis_worker",
                "Фоновый анализ",
                HealthStatus.WARNING,
                "Состояние worker недоступно в этой диагностике",
            )
        snapshot = self._analysis_status()
        details = (
            f"Состояние: {snapshot.state}; обработано: {snapshot.processed_count}; "
            f"ошибок попыток: {snapshot.failed_count}; "
            f"ожидают повтора: {snapshot.retrying_count}; "
            f"не выполнено после всех попыток: {snapshot.terminal_failed_count}"
        )
        if snapshot.next_retry_at is not None:
            details += f"\nСледующий повтор: {snapshot.next_retry_at.isoformat(timespec='seconds')}"
        elif snapshot.state == "retrying":
            details += "\nВремя следующего повтора недоступно"
        if snapshot.last_error:
            details += f"\nПричина: {_safe_analysis_reason(snapshot.last_error)}"
        elif snapshot.state in {"retrying", "failed"}:
            details += "\nПричина недоступна"
        status = HealthStatus.PASS
        if snapshot.state == "failed":
            status = HealthStatus.FAIL
        elif (
            not snapshot.enabled
            or snapshot.state == "retrying"
            or snapshot.retrying_count
            or snapshot.terminal_failed_count
            or snapshot.last_error
        ):
            status = HealthStatus.WARNING
        return HealthCheck(
            "analysis_worker",
            "Фоновый анализ",
            status,
            details,
        )

    def _database_integrity(self, connection: sqlite3.Connection) -> HealthCheck:
        try:
            result = connection.execute("PRAGMA integrity_check").fetchone()
        except sqlite3.Error as error:
            return _fail("database_integrity", "Целостность базы", str(error))
        return HealthCheck(
            "database_integrity",
            "Целостность базы",
            HealthStatus.PASS if result == ("ok",) else HealthStatus.FAIL,
            "SQLite integrity_check: ok" if result == ("ok",) else f"SQLite: {result}",
        )

    def _foreign_keys(self, connection: sqlite3.Connection) -> HealthCheck:
        try:
            violation = connection.execute("PRAGMA foreign_key_check").fetchone()
        except sqlite3.Error as error:
            return _fail("foreign_keys", "Внешние ключи", str(error))
        return HealthCheck(
            "foreign_keys",
            "Внешние ключи",
            HealthStatus.PASS if violation is None else HealthStatus.FAIL,
            "Нарушений нет" if violation is None else f"Найдено нарушение: {violation}",
        )

    def _migration_state(self, connection: sqlite3.Connection) -> HealthCheck:
        try:
            applied = {
                str(row[0]) for row in connection.execute("SELECT version FROM schema_migrations")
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
        return HealthCheck(
            "migrations", "Миграции", HealthStatus.PASS, f"Применено: {len(applied)}"
        )

    def _database_write_probe(self, connection: sqlite3.Connection) -> HealthCheck:
        try:
            connection.execute("SAVEPOINT health_write_probe")
            connection.execute(
                "INSERT OR REPLACE INTO settings(key, value_json, updated_at) "
                "VALUES ('__health_probe__', '{}', 'probe')"
            )
            connection.execute("ROLLBACK TO health_write_probe")
            connection.execute("RELEASE health_write_probe")
        except sqlite3.Error as error:
            try:
                connection.execute("ROLLBACK TO health_write_probe")
                connection.execute("RELEASE health_write_probe")
            except sqlite3.Error:
                pass
            return _fail("database_write", "Запись в базу", str(error))
        return HealthCheck(
            "database_write", "Запись в базу", HealthStatus.PASS, "Проверено с откатом"
        )

    def _backup_state(self) -> HealthCheck:
        backups = list_backups(self._settings.storage.backup_directory)
        if not backups:
            return HealthCheck("backup", "Резервные копии", HealthStatus.WARNING, "Копий пока нет")
        try:
            verify_backup(backups[0])
        except PersistenceError as error:
            return _fail("backup", "Последняя резервная копия", str(error))
        return HealthCheck(
            "backup", "Последняя резервная копия", HealthStatus.PASS, backups[0].name
        )

    def _disk_state(self) -> HealthCheck:
        path = self._database_path.parent
        usage = shutil.disk_usage(path)
        return HealthCheck(
            "disk",
            "Свободное место",
            HealthStatus.INFO,
            f"{usage.free / (1024**3):.1f} GB доступно на диске базы",
        )

    @staticmethod
    def _dependency(module_name: str, *, required: bool) -> HealthCheck:
        available = importlib.util.find_spec(module_name) is not None
        status = (
            HealthStatus.PASS
            if available
            else (HealthStatus.FAIL if required else HealthStatus.WARNING)
        )
        return HealthCheck(
            f"dependency_{module_name.casefold()}",
            f"Компонент {module_name}",
            status,
            "Доступен" if available else "Не установлен; соответствующая функция недоступна",
        )


def _fail(code: str, label: str, details: str) -> HealthCheck:
    return HealthCheck(code, label, HealthStatus.FAIL, details)


def _safe_analysis_reason(error: str) -> str:
    """Display only fixed application messages, never arbitrary OCR/process payloads."""
    known = {
        "OCR inference timed out": "Превышено время распознавания фотографий (OCR)",
        "OCR request timed out before dispatch": "Превышено время ожидания запуска OCR",
        "OCR worker did not initialize": "Процесс OCR не инициализирован",
        "OCR request queue is unavailable": "Очередь запросов OCR недоступна",
        "OCR response queue is unavailable": "Очередь ответов OCR недоступна",
        "OCR worker returned a malformed response": "Некорректный ответ процесса OCR",
        "OCR worker returned an unknown response": "Неизвестный ответ процесса OCR",
        "OCR worker result failed validation": "Результат OCR не прошёл проверку",
        "OCR worker result has an invalid shape": "Некорректная структура результата OCR",
        "OCR worker reported an error": "Процесс OCR сообщил об ошибке",
        "OCR worker failed": "Ошибка процесса OCR",
        "OCR worker is closed": "Процесс OCR закрыт",
        "Unable to download an OLX photo": "Не удалось загрузить фотографию OLX",
        "Cannot create the temporary photo cache": "Не удалось создать кэш фотографий",
        "Cannot write a temporary OLX photo": "Не удалось сохранить временную фотографию",
        "Previous analysis process was interrupted": "Предыдущий анализ был прерван",
        "Analysis paused or cancelled": "Анализ приостановлен или отменён",
    }
    return known.get(error, "Подробности ошибки скрыты: безопасное описание недоступно")

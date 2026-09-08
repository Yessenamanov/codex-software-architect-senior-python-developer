import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ai_laptop_hunter.application.automatic_backup import (
    AutomaticBackupRuntime,
    ScheduledBackup,
)
from ai_laptop_hunter.config.models import StorageSettings
from ai_laptop_hunter.infrastructure.sqlite import initialize_database

NOW = datetime(2026, 9, 8, 12, 0, tzinfo=UTC)


def test_schedule_creates_one_verified_backup_per_interval_and_prunes(tmp_path: Path) -> None:
    settings = _settings(tmp_path, retention_count=2)
    connection = initialize_database(settings.database_path)
    connection.close()
    schedule = ScheduledBackup(settings)

    first = schedule.create_if_due(NOW)
    assert first is not None
    assert schedule.create_if_due(NOW + timedelta(hours=23)) is None
    second = schedule.create_if_due(NOW + timedelta(hours=24))
    third = schedule.create_if_due(NOW + timedelta(hours=48))

    assert second is not None
    assert third is not None
    assert first.exists() is False
    assert second.exists() is True
    assert third.exists() is True


def test_runtime_creates_initial_backup_without_polling_and_stops(tmp_path: Path) -> None:
    settings = _settings(tmp_path, retention_count=2)
    connection = initialize_database(settings.database_path)
    connection.close()
    runtime = AutomaticBackupRuntime(settings)

    runtime.start()
    try:
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and runtime.snapshot().last_backup_at is None:
            time.sleep(0.02)
        assert runtime.snapshot().last_backup_at is not None
        assert len(tuple(settings.backup_directory.glob("*.sqlite3"))) == 1
    finally:
        runtime.stop(timeout=1)

    assert runtime.snapshot().state == "stopped"


def _settings(root: Path, *, retention_count: int) -> StorageSettings:
    return StorageSettings(
        database_path=root / "data" / "application.sqlite3",
        backup_directory=root / "backups",
        backup_retention_count=retention_count,
        backup_interval_hours=24,
    )

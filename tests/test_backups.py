import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from ai_laptop_hunter.application.backup_service import BackupService
from ai_laptop_hunter.infrastructure.backups import (
    create_backup,
    list_backups,
    restore_backup,
    verify_backup,
)
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def test_legacy_backups_remain_visible_and_retention_orders_both_names(tmp_path: Path) -> None:
    database = tmp_path / "app.sqlite3"
    connection = initialize_database(database)
    connection.close()
    backups = tmp_path / "backups"
    old = create_backup(
        database, backups, 3, created_at=datetime(2026, 10, 1, tzinfo=UTC)
    )
    legacy = backups / old.name.replace("cookie-fresh", "ai_laptop_hunter")
    old.rename(legacy)
    current = create_backup(
        database, backups, 3, created_at=datetime(2026, 10, 2, tzinfo=UTC)
    )
    assert list_backups(backups) == [current, legacy]
    verify_backup(legacy)
    newest = create_backup(
        database, backups, 2, created_at=datetime(2026, 10, 3, tzinfo=UTC)
    )
    assert list_backups(backups) == [newest, current]
    assert not legacy.exists()


def test_backup_is_valid_and_retention_is_bounded(tmp_path: Path) -> None:
    database_path = tmp_path / "application.sqlite3"
    connection = initialize_database(database_path)
    connection.execute(
        """
        INSERT INTO advertisements (
            listing_id, source_url, title, first_seen_at, last_seen_at, status
        ) VALUES ('listing', 'https://example.invalid/listing', 'Laptop', 'now', 'now',
        'active')
        """
    )
    connection.commit()
    connection.close()
    backup_directory = tmp_path / "backups"

    first_backup = create_backup(
        database_path,
        backup_directory,
        retention_count=1,
        created_at=datetime(2026, 8, 11, 10, 0, tzinfo=UTC),
    )
    second_backup = create_backup(
        database_path,
        backup_directory,
        retention_count=1,
        created_at=datetime(2026, 8, 11, 11, 0, tzinfo=UTC),
    )

    backup_connection = initialize_database(second_backup)
    listing_count = backup_connection.execute("SELECT COUNT(*) FROM advertisements").fetchone()[0]
    backup_connection.close()

    assert first_backup.exists() is False
    assert second_backup.exists() is True
    assert listing_count == 1


def test_restore_validates_source_and_preserves_pre_restore_safety_copy(tmp_path: Path) -> None:
    database_path = tmp_path / "application.sqlite3"
    backup_directory = tmp_path / "backups"
    connection = initialize_database(database_path)
    connection.execute(
        """
        INSERT INTO advertisements (
            listing_id, source_url, title, first_seen_at, last_seen_at, status
        ) VALUES ('before', 'https://example.invalid/before', 'Before', 'now', 'now', 'active')
        """
    )
    connection.commit()
    source_backup = create_backup(
        database_path,
        backup_directory,
        retention_count=3,
        created_at=datetime(2026, 8, 12, 10, 0, tzinfo=UTC),
    )
    connection.execute("DELETE FROM advertisements")
    connection.execute(
        """
        INSERT INTO advertisements (
            listing_id, source_url, title, first_seen_at, last_seen_at, status
        ) VALUES ('after', 'https://example.invalid/after', 'After', 'now', 'now', 'active')
        """
    )
    connection.commit()

    safety_backup = restore_backup(
        backup_path=source_backup,
        database_path=database_path,
        active_connection=connection,
        backup_directory=backup_directory,
        retention_count=2,
        restored_at=datetime(2026, 8, 12, 11, 0, tzinfo=UTC),
    )

    verify_backup(safety_backup)
    assert safety_backup.exists()
    assert connection.execute("SELECT listing_id FROM advertisements").fetchall() == [("before",)]
    safety_connection = sqlite3.connect(safety_backup)
    try:
        assert safety_connection.execute("SELECT listing_id FROM advertisements").fetchall() == [
            ("after",)
        ]
    finally:
        safety_connection.close()
        connection.close()


def test_restore_accepts_a_verified_backup_from_an_external_folder(tmp_path: Path) -> None:
    database_path = tmp_path / "data" / "application.sqlite3"
    backup_directory = tmp_path / "backups"
    external_directory = tmp_path / "usb-drive"
    connection = initialize_database(database_path)
    connection.execute(
        """
        INSERT INTO settings(key, value_json, updated_at)
        VALUES ('restore_marker', '"from-external-file"', 'now')
        """
    )
    connection.commit()
    external_backup = create_backup(
        database_path,
        external_directory,
        retention_count=1,
        created_at=datetime(2026, 8, 13, 10, 0, tzinfo=UTC),
    )
    connection.execute("DELETE FROM settings WHERE key = 'restore_marker'")
    connection.commit()

    safety = restore_backup(
        backup_path=external_backup,
        database_path=database_path,
        active_connection=connection,
        backup_directory=backup_directory,
        retention_count=3,
        restored_at=datetime(2026, 8, 13, 11, 0, tzinfo=UTC),
    )

    try:
        assert safety.parent == backup_directory
        assert connection.execute(
            "SELECT value_json FROM settings WHERE key = 'restore_marker'"
        ).fetchone() == ('"from-external-file"',)
    finally:
        connection.close()


def test_manual_backup_writes_new_computer_restore_instructions(tmp_path: Path) -> None:
    database_path = tmp_path / "data" / "application.sqlite3"
    backup_directory = tmp_path / "backups"
    connection = initialize_database(database_path)
    service = BackupService(
        database_path=database_path,
        backup_directory=backup_directory,
        retention_count=3,
        active_connection=connection,
    )

    backup = service.create(datetime(2026, 8, 14, 10, 0, tzinfo=UTC))

    try:
        service.verify(backup)
        instructions = (backup_directory / "README.txt").read_text(encoding="utf-8")
        assert "Восстановить из файла" in instructions
        assert "Cookie Fresh" in instructions
        assert "Открыть папку копий" in instructions
        assert "AI Laptop Hunter" not in instructions
    finally:
        connection.close()

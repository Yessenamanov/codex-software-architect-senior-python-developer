import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from ai_laptop_hunter.infrastructure.backups import create_backup, restore_backup, verify_backup
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def test_backup_is_valid_and_retention_is_bounded(tmp_path: Path) -> None:
    database_path = tmp_path / "application.sqlite3"
    connection = initialize_database(database_path)
    connection.execute(
        """
        INSERT INTO advertisements (
            listing_id, source_url, title, first_seen_at, last_seen_at, status
        ) VALUES ('listing', 'https://example.invalid/listing', 'Laptop', 'now', 'now', 'active')
        """
    )
    connection.commit()
    connection.close()
    backup_directory = tmp_path / "backups"

    first_backup = create_backup(
        database_path,
        backup_directory,
        retention_count=1,
        created_at=datetime(2026, 8, 11, 10, 0, tzinfo=timezone.utc),
    )
    second_backup = create_backup(
        database_path,
        backup_directory,
        retention_count=1,
        created_at=datetime(2026, 8, 11, 11, 0, tzinfo=timezone.utc),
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
        created_at=datetime(2026, 8, 12, 10, 0, tzinfo=timezone.utc),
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
        restored_at=datetime(2026, 8, 12, 11, 0, tzinfo=timezone.utc),
    )

    verify_backup(safety_backup)
    assert safety_backup.exists()
    assert connection.execute("SELECT listing_id FROM advertisements").fetchall() == [("before",)]
    safety_connection = sqlite3.connect(safety_backup)
    try:
        assert safety_connection.execute("SELECT listing_id FROM advertisements").fetchall() == [("after",)]
    finally:
        safety_connection.close()
        connection.close()

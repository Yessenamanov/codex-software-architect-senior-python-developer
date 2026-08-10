from datetime import datetime, timezone
from pathlib import Path

from ai_laptop_hunter.infrastructure.backups import create_backup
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

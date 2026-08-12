import sqlite3
from pathlib import Path

import pytest

from ai_laptop_hunter.application.legacy_data_import import (
    LegacyImportStatus,
    import_legacy_database,
)
from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def test_legacy_import_copies_verified_database_and_retains_source(tmp_path: Path) -> None:
    source = tmp_path / "legacy" / "ai_laptop_hunter.sqlite3"
    target = tmp_path / "local" / "data" / "ai_laptop_hunter.sqlite3"
    connection = initialize_database(source)
    connection.execute(
        """
        INSERT INTO advertisements (
            listing_id, source_url, title, first_seen_at, last_seen_at, status
        ) VALUES ('legacy', 'https://example.invalid/legacy', 'Legacy', 'now', 'now', 'active')
        """
    )
    connection.commit()
    connection.close()

    result = import_legacy_database((source,), target)

    assert result.status is LegacyImportStatus.IMPORTED
    assert result.source == source
    assert source.is_file()
    imported = sqlite3.connect(target)
    try:
        assert imported.execute("SELECT listing_id FROM advertisements").fetchone() == ("legacy",)
    finally:
        imported.close()


def test_legacy_import_never_overwrites_existing_target(tmp_path: Path) -> None:
    source = tmp_path / "source.sqlite3"
    target = tmp_path / "target.sqlite3"
    source_connection = initialize_database(source)
    source_connection.close()
    target_connection = initialize_database(target)
    target_connection.execute(
        "INSERT INTO settings(key, value_json, updated_at) VALUES ('owner', '{}', 'now')"
    )
    target_connection.commit()
    target_connection.close()

    result = import_legacy_database((source,), target)

    assert result.status is LegacyImportStatus.TARGET_EXISTS
    existing = sqlite3.connect(target)
    try:
        assert existing.execute("SELECT key FROM settings").fetchone() == ("owner",)
    finally:
        existing.close()


def test_legacy_import_rejects_invalid_source_without_publishing_target(tmp_path: Path) -> None:
    source = tmp_path / "invalid.sqlite3"
    target = tmp_path / "target.sqlite3"
    source.write_bytes(b"not a sqlite database")

    with pytest.raises(PersistenceError):
        import_legacy_database((source,), target)

    assert target.exists() is False

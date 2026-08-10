from pathlib import Path

from ai_laptop_hunter.infrastructure.sqlite import open_connection


def test_open_connection_creates_parent_directory_and_enables_foreign_keys(
    tmp_path: Path,
) -> None:
    connection = open_connection(tmp_path / "data" / "application.sqlite3")
    try:
        foreign_keys_enabled = connection.execute("PRAGMA foreign_keys").fetchone()[0]
    finally:
        connection.close()

    assert foreign_keys_enabled == 1

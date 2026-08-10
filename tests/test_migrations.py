from pathlib import Path

from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def test_initial_migration_creates_core_tables(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "data" / "application.sqlite3")
    try:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        applied_versions = connection.execute(
            "SELECT version FROM schema_migrations"
        ).fetchall()
    finally:
        connection.close()

    assert {"advertisements", "price_history", "notifications", "deals"} <= tables
    assert applied_versions == [("0001_initial.sql",), ("0002_deal_economics.sql",)]


def test_migrations_are_idempotent(tmp_path: Path) -> None:
    database_path = tmp_path / "data" / "application.sqlite3"
    first_connection = initialize_database(database_path)
    first_connection.close()
    second_connection = initialize_database(database_path)
    try:
        migration_count = second_connection.execute(
            "SELECT COUNT(*) FROM schema_migrations"
        ).fetchone()[0]
    finally:
        second_connection.close()

    assert migration_count == 2

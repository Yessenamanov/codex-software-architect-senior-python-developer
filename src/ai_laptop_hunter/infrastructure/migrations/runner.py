"""Apply packaged SQLite migrations in a deterministic order."""

from __future__ import annotations

import sqlite3
from importlib.resources import files
from importlib.resources.abc import Traversable

from ai_laptop_hunter.domain.errors import PersistenceError

MIGRATION_PACKAGE = "ai_laptop_hunter.infrastructure.migrations"


def apply_migrations(connection: sqlite3.Connection) -> None:
    """Apply each unapplied migration exactly once."""
    _create_migration_table(connection)
    applied_versions = _applied_versions(connection)
    for migration in _migration_files():
        if migration.name in applied_versions:
            continue
        _apply_migration(connection, migration.name, migration.read_text(encoding="utf-8"))


def known_migration_versions() -> frozenset[str]:
    """Return packaged schema versions for backup compatibility checks."""
    return frozenset(migration.name for migration in _migration_files())


def _create_migration_table(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    connection.commit()


def _applied_versions(connection: sqlite3.Connection) -> set[str]:
    rows = connection.execute("SELECT version FROM schema_migrations").fetchall()
    return {str(row[0]) for row in rows}


def _migration_files() -> list[Traversable]:
    migration_directory = files(MIGRATION_PACKAGE)
    return sorted(
        (item for item in migration_directory.iterdir() if item.name.endswith(".sql")),
        key=lambda item: item.name,
    )


def _apply_migration(connection: sqlite3.Connection, version: str, sql: str) -> None:
    try:
        connection.executescript(sql)
        connection.execute("INSERT INTO schema_migrations(version) VALUES (?)", (version,))
        connection.commit()
    except sqlite3.Error as error:
        connection.rollback()
        raise PersistenceError(f"Database migration failed: {version}") from error

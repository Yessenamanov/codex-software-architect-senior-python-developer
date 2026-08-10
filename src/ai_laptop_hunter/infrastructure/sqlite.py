"""Safe SQLite connection factory with conservative durability settings."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ai_laptop_hunter.domain.errors import PersistenceError


def open_connection(database_path: Path) -> sqlite3.Connection:
    """Open a local database and configure transaction-safe SQLite pragmas."""
    database_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        connection = sqlite3.connect(database_path)
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = FULL")
    except sqlite3.Error as error:
        raise PersistenceError("Cannot initialize the local database") from error
    return connection

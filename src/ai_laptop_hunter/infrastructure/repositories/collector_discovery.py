"""Durable overlapping discovery progress, scoped by city and search filters."""

from __future__ import annotations

import sqlite3
from hashlib import sha256


class SQLiteCollectorDiscoveryRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def start_page(self, city_key: str, search_url: str) -> int:
        row = self._connection.execute(
            "SELECT next_page, scope_sha256 FROM collector_discovery WHERE city_key = ?",
            (city_key,),
        ).fetchone()
        if row is None or row[1] != _scope(search_url):
            return 2
        # A page is a moving window, never an immutable cursor. Revisit one page.
        return max(2, int(row[0]) - 1)

    def complete(self, city_key: str, search_url: str, next_page: int) -> None:
        with self._connection:
            self._connection.execute(
                """INSERT INTO collector_discovery(city_key, scope_sha256, next_page)
                   VALUES (?, ?, ?) ON CONFLICT(city_key) DO UPDATE SET
                   scope_sha256 = excluded.scope_sha256, next_page = excluded.next_page""",
                (city_key, _scope(search_url), max(2, next_page)),
            )


def _scope(search_url: str) -> str:
    return sha256(search_url.encode("utf-8")).hexdigest()

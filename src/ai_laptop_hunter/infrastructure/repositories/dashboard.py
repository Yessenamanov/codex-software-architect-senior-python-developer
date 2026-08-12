"""Read-only dashboard projections kept outside the PySide6 presentation layer."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DashboardStatistics:
    listings_total: int
    listings_eligible: int
    listings_filtered: int
    sellers_total: int
    sellers_blacklisted: int
    sellers_whitelisted: int
    sellers_likely_commercial: int
    pending_notifications: int


class SQLiteDashboardRepository:
    """Return small aggregated counters without exposing SQLite to the UI."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def statistics(self) -> DashboardStatistics:
        return DashboardStatistics(
            listings_total=_count(self._connection, "SELECT COUNT(*) FROM advertisements"),
            listings_eligible=_count(
                self._connection, "SELECT COUNT(*) FROM advertisements WHERE eligibility_status = 'eligible'"
            ),
            listings_filtered=_count(
                self._connection,
                "SELECT COUNT(*) FROM advertisements WHERE eligibility_status IN ('filtered_blacklist', 'filtered_commercial')",
            ),
            sellers_total=_count(self._connection, "SELECT COUNT(*) FROM sellers"),
            sellers_blacklisted=_count(self._connection, "SELECT COUNT(*) FROM sellers WHERE blacklist_status = 1"),
            sellers_whitelisted=_count(self._connection, "SELECT COUNT(*) FROM sellers WHERE whitelist_status = 1"),
            sellers_likely_commercial=_count(
                self._connection, "SELECT COUNT(*) FROM sellers WHERE seller_type IN ('likely_commercial', 'commercial')"
            ),
            pending_notifications=_count(self._connection, "SELECT COUNT(*) FROM notifications WHERE status = 'pending'"),
        )


def _count(connection: sqlite3.Connection, query: str) -> int:
    return int(connection.execute(query).fetchone()[0])

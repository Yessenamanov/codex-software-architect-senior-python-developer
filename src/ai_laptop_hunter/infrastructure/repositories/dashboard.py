"""Read-only dashboard projections kept outside the PySide6 presentation layer."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from ai_laptop_hunter.infrastructure.repositories.private_scope import CURRENT_SELLER_ALLOWED_SQL

_CURRENT_SELLER_FROM = """FROM advertisements AS a
    LEFT JOIN market_summaries AS m ON m.listing_id = a.listing_id
    LEFT JOIN sellers AS s ON s.internal_id = a.seller_id"""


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
    deals_total: int
    deals_closed_sold: int
    realized_profit_minor: int


class SQLiteDashboardRepository:
    """Return small aggregated counters without exposing SQLite to the UI."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def statistics(self) -> DashboardStatistics:
        return DashboardStatistics(
            listings_total=_count(self._connection, "SELECT COUNT(*) FROM advertisements"),
            listings_eligible=_count(
                self._connection,
                f"SELECT COUNT(*) {_CURRENT_SELLER_FROM} WHERE {CURRENT_SELLER_ALLOWED_SQL}",
            ),
            listings_filtered=_count(
                self._connection,
                f"SELECT COUNT(*) {_CURRENT_SELLER_FROM} WHERE NOT ({CURRENT_SELLER_ALLOWED_SQL})",
            ),
            sellers_total=_count(self._connection, "SELECT COUNT(*) FROM sellers"),
            sellers_blacklisted=_count(
                self._connection, "SELECT COUNT(*) FROM sellers WHERE blacklist_status = 1"
            ),
            sellers_whitelisted=_count(
                self._connection, "SELECT COUNT(*) FROM sellers WHERE whitelist_status = 1"
            ),
            sellers_likely_commercial=_count(
                self._connection,
                "SELECT COUNT(*) FROM sellers WHERE seller_type IN "
                "('likely_commercial', 'commercial')",
            ),
            pending_notifications=_count(
                self._connection,
                "SELECT COUNT(*) FROM notifications n "
                "JOIN advertisements a ON a.listing_id = n.listing_id "
                "LEFT JOIN market_summaries m ON m.listing_id = a.listing_id "
                "LEFT JOIN sellers s ON s.internal_id = a.seller_id "
                f"WHERE n.status = 'pending' AND n.superseded_at IS NULL "
                f"AND {CURRENT_SELLER_ALLOWED_SQL}",
            ),
            deals_total=_count(self._connection, "SELECT COUNT(*) FROM deals"),
            deals_closed_sold=_count(
                self._connection, "SELECT COUNT(*) FROM deals WHERE status = 'closed_sold'"
            ),
            realized_profit_minor=_count(
                self._connection,
                """
                SELECT COALESCE(SUM(
                    d.sale_price_minor - d.purchase_price_minor -
                    COALESCE((SELECT SUM(c.amount_minor) FROM deal_costs c WHERE c.deal_id =
                    d.id), 0)
                ), 0)
                FROM deals d
                WHERE d.status = 'closed_sold'
                  AND d.sale_price_minor IS NOT NULL
                  AND d.purchase_price_minor IS NOT NULL
                """,
            ),
        )


def _count(connection: sqlite3.Connection, query: str) -> int:
    return int(connection.execute(query).fetchone()[0])

from datetime import datetime, timezone
from pathlib import Path

from ai_laptop_hunter.infrastructure.repositories.dashboard import SQLiteDashboardRepository
from ai_laptop_hunter.infrastructure.repositories.deals import DealDraft, SQLiteDealRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def test_dashboard_reports_only_confirmed_realized_profit(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "app.sqlite3")
    try:
        deals = SQLiteDealRepository(connection)
        at = datetime(2026, 8, 12, tzinfo=timezone.utc)
        deals.create(
            DealDraft(
                model="Lenovo",
                asking_price_minor=100_000,
                purchase_price_minor=50_000,
                sale_price_minor=83_000,
                status="closed_sold",
                comment=None,
            ),
            at,
        )
        deals.create(
            DealDraft(
                model="Acer",
                asking_price_minor=35_000,
                purchase_price_minor=15_000,
                sale_price_minor=None,
                status="held",
                comment=None,
                additional_cost_minor=20_000,
            ),
            at,
        )

        statistics = SQLiteDashboardRepository(connection).statistics()

        assert statistics.deals_total == 2
        assert statistics.deals_closed_sold == 1
        assert statistics.realized_profit_minor == 33_000
    finally:
        connection.close()

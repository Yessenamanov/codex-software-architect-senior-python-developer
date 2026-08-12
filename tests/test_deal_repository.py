from datetime import datetime, timezone
from pathlib import Path

from ai_laptop_hunter.infrastructure.repositories.deals import DealDraft, SQLiteDealRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def test_deal_repository_persists_known_and_unknown_outcomes(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "app.sqlite3")
    try:
        repository = SQLiteDealRepository(connection)
        deal_id = repository.create(
            DealDraft(
                model="Lenovo IdeaPad S340-14IIL", asking_price_minor=100_000,
                purchase_price_minor=50_000, sale_price_minor=83_000, additional_cost_minor=0,
                status="closed_sold", comment="confirmed", first_offer_minor=50_000,
            ),
            datetime(2026, 8, 12, tzinfo=timezone.utc),
        )
        repository.create(
            DealDraft(model="Acer Swift 3", asking_price_minor=35_000, purchase_price_minor=15_000,
                      sale_price_minor=None, additional_cost_minor=20_000, status="held", comment=None),
            datetime(2026, 8, 12, tzinfo=timezone.utc),
        )
        items = repository.list_deals()

        assert deal_id == 1
        assert len(items) == 2
        assert items[0].additional_cost_minor == 20_000
        assert connection.execute("SELECT final_purchase_price_minor FROM negotiations WHERE deal_id = ?", (deal_id,)).fetchone() == (50_000,)
    finally:
        connection.close()

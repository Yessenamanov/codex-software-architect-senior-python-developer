from datetime import UTC, datetime
from pathlib import Path

from ai_laptop_hunter.infrastructure.repositories.deals import DealDraft, SQLiteDealRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def test_deal_repository_persists_known_and_unknown_outcomes(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "app.sqlite3")
    try:
        repository = SQLiteDealRepository(connection)
        deal_id = repository.create(
            DealDraft(
                model="Lenovo IdeaPad S340-14IIL",
                asking_price_minor=100_000,
                purchase_price_minor=50_000,
                sale_price_minor=83_000,
                additional_cost_minor=0,
                status="closed_sold",
                comment="confirmed",
                first_offer_minor=50_000,
            ),
            datetime(2026, 8, 12, tzinfo=UTC),
        )
        repository.create(
            DealDraft(
                model="Acer Swift 3",
                asking_price_minor=35_000,
                purchase_price_minor=15_000,
                sale_price_minor=None,
                additional_cost_minor=20_000,
                status="held",
                comment=None,
            ),
            datetime(2026, 8, 12, tzinfo=UTC),
        )
        items = repository.list_deals()

        assert deal_id == 1
        assert len(items) == 2
        assert items[0].additional_cost_minor == 20_000
        assert connection.execute(
            "SELECT final_purchase_price_minor FROM negotiations WHERE deal_id = ?", (deal_id,)
        ).fetchone() == (50_000,)
    finally:
        connection.close()


def test_deal_outcome_and_cost_updates_are_append_only_audited(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "app.sqlite3")
    try:
        repository = SQLiteDealRepository(connection)
        created_at = datetime(2026, 8, 12, 10, 0, tzinfo=UTC)
        deal_id = repository.create(
            DealDraft(
                model="Example",
                asking_price_minor=100_000,
                purchase_price_minor=50_000,
                sale_price_minor=None,
                status="open",
                comment=None,
            ),
            created_at,
        )
        assert deal_id is not None

        repository.add_cost(
            deal_id,
            cost_type="repair",
            amount_minor=5_000,
            note="battery",
            at=datetime(2026, 8, 12, 11, 0, tzinfo=UTC),
        )
        repository.update_outcome(
            deal_id,
            status="closed_sold",
            sale_price_minor=80_000,
            comment="sold",
            at=datetime(2026, 8, 12, 12, 0, tzinfo=UTC),
        )

        item = repository.list_deals()[0]
        events = repository.list_events(deal_id)
        assert item.additional_cost_minor == 5_000
        assert item.sale_price_minor == 80_000
        assert item.status == "closed_sold"
        assert [event.event_type for event in events] == [
            "outcome_updated",
            "cost_added",
            "created",
        ]
    finally:
        connection.close()


def test_sold_outcome_requires_actual_sale_price(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "app.sqlite3")
    try:
        repository = SQLiteDealRepository(connection)
        deal_id = repository.create(
            DealDraft(
                model="Example",
                asking_price_minor=None,
                purchase_price_minor=50_000,
                sale_price_minor=None,
                status="open",
                comment=None,
            ),
            datetime(2026, 8, 12, tzinfo=UTC),
        )
        assert deal_id is not None

        try:
            repository.update_outcome(
                deal_id,
                status="closed_sold",
                sale_price_minor=None,
                comment=None,
                at=datetime(2026, 8, 12, tzinfo=UTC),
            )
        except ValueError as error:
            assert "sale price" in str(error)
        else:
            raise AssertionError("Sold deal without sale price must be rejected")
    finally:
        connection.close()

from datetime import datetime, timezone
from pathlib import Path

from ai_laptop_hunter.application.seed_deal_import import SeedDealImporter
from ai_laptop_hunter.infrastructure.repositories.deals import SQLiteDealRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def test_seed_deal_import_is_validated_and_idempotent(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "app.sqlite3")
    try:
        repository = SQLiteDealRepository(connection)
        importer = SeedDealImporter(repository, Path("resources/seed_deals.json"))
        at = datetime(2026, 8, 12, tzinfo=timezone.utc)

        first = importer.import_all(at)
        second = importer.import_all(at)
        deals = repository.list_deals()

        assert first.imported == 3
        assert first.skipped_existing == 0
        assert second.imported == 0
        assert second.skipped_existing == 3
        assert len(deals) == 3
        assert {deal.model for deal in deals} == {
            "Lenovo IdeaPad S340-14IIL",
            "Acer Swift 3 SF314-54",
            "Dell Latitude 7420",
        }
        acer = next(deal for deal in deals if deal.model.startswith("Acer"))
        assert acer.additional_cost_minor == 20_000
        assert acer.sale_price_minor == 52_000
        assert acer.status == "closed_sold"
    finally:
        connection.close()


def test_seed_import_preserves_hardware_facts_and_source_identity(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "app.sqlite3")
    try:
        repository = SQLiteDealRepository(connection)
        SeedDealImporter(repository, Path("resources/seed_deals.json")).import_all(
            datetime(2026, 8, 12, tzinfo=timezone.utc)
        )

        row = connection.execute(
            """
            SELECT manufacturer, cpu, ram_gb, ssd_gb, import_source, import_key
            FROM deals WHERE model = 'Lenovo IdeaPad S340-14IIL'
            """
        ).fetchone()

        assert row[:5] == ("Lenovo", "Intel Core i3-1005G1", 8, 512, "seed_deals.json")
        assert row[5] == "seed-deals:v1:lenovo-ideapad-s340-14iil-confirmed-resale"
    finally:
        connection.close()

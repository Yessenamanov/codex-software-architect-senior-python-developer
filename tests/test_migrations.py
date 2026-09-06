import sqlite3
from importlib.resources import files
from pathlib import Path

from ai_laptop_hunter.infrastructure.migrations.runner import apply_migrations
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def test_initial_migration_creates_core_tables(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "data" / "application.sqlite3")
    try:
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        applied_versions = connection.execute("SELECT version FROM schema_migrations").fetchall()
    finally:
        connection.close()

    assert {"advertisements", "price_history", "notifications", "deals", "deal_events"} <= tables
    assert applied_versions == [
        ("0001_initial.sql",),
        ("0002_deal_economics.sql",),
        ("0003_relax_deal_history_fields.sql",),
        ("0004_seller_intelligence.sql",),
        ("0005_deal_import_identity.sql",),
        ("0006_deal_event_history.sql",),
    ]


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

    assert migration_count == 6


def test_deals_can_retain_unknown_historical_values(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "data" / "application.sqlite3")
    try:
        connection.execute(
            """
            INSERT INTO deals (model, currency_code, status, created_at, updated_at)
            VALUES ('Acer Swift 3 SF314-54', 'KZT', 'held', '2026-08-11T00:00:00Z',
            '2026-08-11T00:00:00Z')
            """
        )
        connection.commit()
    finally:
        connection.close()


def test_deal_history_upgrade_preserves_existing_costs_and_negotiation(tmp_path: Path) -> None:
    database_path = tmp_path / "legacy.sqlite3"
    connection = sqlite3.connect(database_path)
    connection.execute("PRAGMA foreign_keys = ON")
    migrations = files("ai_laptop_hunter.infrastructure.migrations")
    try:
        connection.executescript((migrations / "0001_initial.sql").read_text(encoding="utf-8"))
        connection.executescript(
            (migrations / "0002_deal_economics.sql").read_text(encoding="utf-8")
        )
        connection.execute("CREATE TABLE schema_migrations (version TEXT PRIMARY KEY)")
        connection.executemany(
            "INSERT INTO schema_migrations(version) VALUES (?)",
            [("0001_initial.sql",), ("0002_deal_economics.sql",)],
        )
        cursor = connection.execute(
            """
            INSERT INTO deals (
                manufacturer, model, cpu, ram_gb, ssd_gb, purchase_price_minor,
                sale_price_minor, currency_code, comment, deal_date, created_at, updated_at,
                asking_price_minor, status
            ) VALUES ('Lenovo', 'S340', 'i3', 8, 512, 50000, 83000, 'KZT', 'seed',
                      '2026-08-11', '2026-08-11T00:00:00Z', '2026-08-11T00:00:00Z', 100000,
                      'closed_sold')
            """
        )
        assert cursor.lastrowid is not None
        deal_id = cursor.lastrowid
        connection.execute(
            """
            INSERT INTO deal_costs (deal_id, cost_type, amount_minor, currency_code,
            incurred_at)
            VALUES (?, 'repair', 1000, 'KZT', '2026-08-11T00:00:00Z')
            """,
            (deal_id,),
        )
        connection.execute(
            """
            INSERT INTO negotiations (
                deal_id, listing_price_minor, final_purchase_price_minor, currency_code,
                created_at, updated_at
            ) VALUES (?, 100000, 50000, 'KZT', '2026-08-11T00:00:00Z', '2026-08-11T00:00:00Z')
            """,
            (deal_id,),
        )
        connection.commit()

        apply_migrations(connection)

        assert connection.execute("SELECT model, sale_price_minor FROM deals").fetchone() == (
            "S340",
            83000,
        )
        assert connection.execute("SELECT amount_minor FROM deal_costs").fetchone() == (1000,)
        assert connection.execute(
            "SELECT final_purchase_price_minor FROM negotiations"
        ).fetchone() == (50000,)
    finally:
        connection.close()

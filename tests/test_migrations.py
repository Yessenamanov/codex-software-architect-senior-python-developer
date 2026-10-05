import sqlite3
from importlib.resources import files
from pathlib import Path

import pytest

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

    assert {
        "advertisements",
        "price_history",
        "notifications",
        "deals",
        "deal_events",
        "listing_label_events",
        "source_retention_runs",
        "market_summaries",
        "deal_evaluation_batches",
        "deal_evaluations",
        "collector_discovery",
    } <= tables
    assert applied_versions == [
        ("0001_initial.sql",),
        ("0002_deal_economics.sql",),
        ("0003_relax_deal_history_fields.sql",),
        ("0004_seller_intelligence.sql",),
        ("0005_deal_import_identity.sql",),
        ("0006_deal_event_history.sql",),
        ("0007_nullable_analysis_confidence.sql",),
        ("0008_analysis_jobs.sql",),
        ("0009_rating_feedback_and_retention.sql",),
        ("0010_market_summaries.sql",),
        ("0011_deal_evaluations.sql",),
        ("0012_deal_hot_notifications.sql",),
        ("0013_human_deal_label_binding.sql",),
        ("0014_current_listing_snapshot.sql",),
        ("0015_shadow_predictions.sql",),
        ("0016_private_market_provenance.sql",),
        ("0017_listing_archive.sql",),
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

    assert migration_count == 17


def test_listing_archive_migration_contract(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "listing-archive-contract.sqlite3")
    try:
        assert connection.execute("PRAGMA foreign_keys").fetchone() == (1,)
        assert connection.execute(
            "SELECT version FROM schema_migrations ORDER BY version DESC LIMIT 1"
        ).fetchone() == ("0017_listing_archive.sql",)

        columns = {
            row[1]: row
            for row in connection.execute("PRAGMA table_info(listing_archives)")
        }
        assert set(columns) == {"listing_id", "archived_at", "reason"}
        assert columns["listing_id"][5] == 1

        indexes = connection.execute("PRAGMA index_list(listing_archives)").fetchall()
        assert len(indexes) == 1
        assert indexes[0][2] == 1 and indexes[0][3] == "pk"
        assert connection.execute(
            f"PRAGMA index_info('{indexes[0][1]}')"
        ).fetchone()[2] == "listing_id"

        foreign_keys = connection.execute(
            "PRAGMA foreign_key_list(listing_archives)"
        ).fetchall()
        assert len(foreign_keys) == 1
        assert (
            foreign_keys[0][2],
            foreign_keys[0][3],
            foreign_keys[0][4],
            foreign_keys[0][6],
        ) == ("advertisements", "listing_id", "listing_id", "RESTRICT")
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger' "
            "AND tbl_name = 'listing_archives'"
        ).fetchall() == []

        for listing_id in ("selected", "age", "invalid"):
            connection.execute(
                """INSERT INTO advertisements (
                       listing_id, source_url, title, first_seen_at, last_seen_at, status
                   ) VALUES (?, ?, ?, '2026-10-01T00:00:00+00:00',
                             '2026-10-01T00:00:00+00:00', 'active')""",
                (listing_id, f"https://example.invalid/{listing_id}", listing_id),
            )
        connection.commit()
        connection.executemany(
            "INSERT INTO listing_archives(listing_id, archived_at, reason) VALUES (?, ?, ?)",
            (
                ("selected", "2026-10-02T00:00:00+00:00", "selected"),
                ("age", "2026-10-02T00:00:00+00:00", "age_threshold"),
            ),
        )
        connection.commit()
        assert connection.execute(
            "SELECT listing_id, reason FROM listing_archives ORDER BY listing_id"
        ).fetchall() == [("age", "age_threshold"), ("selected", "selected")]

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO listing_archives(listing_id, archived_at, reason) "
                "VALUES ('invalid', '2026-10-02T00:00:00+00:00', 'other')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("DELETE FROM advertisements WHERE listing_id = 'selected'")

        apply_migrations(connection)
        assert connection.execute(
            "SELECT COUNT(*) FROM schema_migrations"
        ).fetchone() == (17,)
    finally:
        connection.close()


def test_market_summary_upgrade_from_0009_preserves_existing_data(tmp_path: Path) -> None:
    connection = sqlite3.connect(tmp_path / "stage-one.sqlite3")
    connection.execute("PRAGMA foreign_keys = ON")
    migrations = files("ai_laptop_hunter.infrastructure.migrations")
    connection.execute("CREATE TABLE schema_migrations (version TEXT PRIMARY KEY)")
    try:
        for index in range(1, 10):
            candidates = tuple(
                item for item in migrations.iterdir() if item.name.startswith(f"{index:04d}_")
            )
            assert len(candidates) == 1
            connection.executescript(candidates[0].read_text(encoding="utf-8"))
            connection.execute(
                "INSERT INTO schema_migrations(version) VALUES (?)", (candidates[0].name,)
            )
        connection.execute(
            """
            INSERT INTO advertisements (
                listing_id, source_url, title, first_seen_at, last_seen_at, status
            ) VALUES ('kept', 'https://www.olx.kz/d/obyavlenie/x-IDkept.html', 'Old title',
                      '2026-09-01T00:00:00Z', '2026-09-01T00:00:00Z', 'active')
            """
        )
        connection.commit()

        apply_migrations(connection)

        assert connection.execute(
            "SELECT title FROM advertisements WHERE listing_id = 'kept'"
        ).fetchone() == ("Old title",)
        assert connection.execute("SELECT COUNT(*) FROM market_summaries").fetchone() == (0,)
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert connection.execute(
            "SELECT version FROM schema_migrations ORDER BY version DESC LIMIT 1"
        ).fetchone() == ("0017_listing_archive.sql",)
    finally:
        connection.close()


def test_deal_evaluation_upgrade_from_0010_preserves_existing_data(tmp_path: Path) -> None:
    connection = sqlite3.connect(tmp_path / "stage-three.sqlite3")
    connection.execute("PRAGMA foreign_keys = ON")
    migrations = files("ai_laptop_hunter.infrastructure.migrations")
    connection.execute("CREATE TABLE schema_migrations (version TEXT PRIMARY KEY)")
    try:
        for index in range(1, 11):
            candidates = tuple(
                item for item in migrations.iterdir() if item.name.startswith(f"{index:04d}_")
            )
            assert len(candidates) == 1
            connection.executescript(candidates[0].read_text(encoding="utf-8"))
            connection.execute(
                "INSERT INTO schema_migrations(version) VALUES (?)", (candidates[0].name,)
            )
            connection.commit()
        connection.execute(
            """
            INSERT INTO advertisements (
                listing_id, source_url, title, first_seen_at, last_seen_at, status, rating
            ) VALUES ('kept', 'https://www.olx.kz/d/kept', 'Kept',
                      '2026-09-01', '2026-09-01', 'active', 91)
            """
        )
        snapshot_id = connection.execute(
            """
            INSERT INTO listing_snapshots (
                listing_id, observed_at, content_hash, title, photo_urls_json
            ) VALUES ('kept', '2026-09-01', 'hash', 'Kept', '[]')
            """
        ).lastrowid
        connection.execute(
            """
            INSERT INTO analysis_runs (
                listing_id, snapshot_id, analyzer_version, rating_version, completed_at,
                confidence, rating, explanation_json, extracted_attributes_json
            ) VALUES ('kept', ?, 'v1', 'v1', '2026-09-01', 0.8, 91, '{}', '{}')
            """,
            (snapshot_id,),
        )
        connection.execute(
            """
            INSERT INTO market_summaries (
                listing_id, city_key, asking_price_minor, currency_code, first_seen_at,
                last_seen_at, title_sha256, evidence_quality, parser_version,
                catalog_version, knowledge_version, last_run_id,
                search_bounds_known, bounded_newest_first
            ) VALUES ('kept', 'экибастуз', 100000, 'KZT', '2026-09-01',
                      '2026-09-01', 'hash', 'ambiguous', 'v1', 'v1', 'v1', 'run', 1, 0)
            """
        )
        connection.execute(
            """
            INSERT INTO deals (model, currency_code, status, created_at, updated_at)
            VALUES ('Kept', 'KZT', 'held', '2026-09-01', '2026-09-01')
            """
        )
        connection.execute(
            """
            INSERT INTO listing_label_events (listing_id, label, reason_code, labelled_at)
            VALUES ('kept', 'hot', 'price', '2026-09-01')
            """
        )
        connection.commit()

        apply_migrations(connection)

        for table in (
            "advertisements", "market_summaries", "analysis_runs", "deals",
            "listing_label_events",
        ):
            assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (1,)
        assert connection.execute(
            "SELECT rating FROM advertisements WHERE listing_id = 'kept'"
        ).fetchone() == (91,)
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert connection.execute(
            "SELECT version FROM schema_migrations ORDER BY version DESC LIMIT 1"
        ).fetchone() == ("0017_listing_archive.sql",)
    finally:
        connection.close()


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


def test_analysis_confidence_upgrade_preserves_existing_runs(tmp_path: Path) -> None:
    connection = sqlite3.connect(tmp_path / "legacy-analysis.sqlite3")
    connection.execute("PRAGMA foreign_keys = ON")
    migrations = files("ai_laptop_hunter.infrastructure.migrations")
    connection.execute("CREATE TABLE schema_migrations (version TEXT PRIMARY KEY)")
    try:
        for index in range(1, 7):
            candidates = tuple(
                item for item in migrations.iterdir() if item.name.startswith(f"{index:04d}_")
            )
            assert len(candidates) == 1
            migration = candidates[0]
            connection.executescript(migration.read_text(encoding="utf-8"))
            connection.execute(
                "INSERT INTO schema_migrations(version) VALUES (?)", (migration.name,)
            )
            connection.commit()
        connection.execute(
            """
            INSERT INTO advertisements (
                listing_id, source_url, title, first_seen_at, last_seen_at, status
            ) VALUES (
                'listing1', 'https://www.olx.kz/d/obyavlenie/example-IDlisting1.html',
                'Example', '2026-09-08T08:00:00Z', '2026-09-08T08:00:00Z', 'active'
            )
            """
        )
        snapshot_id = connection.execute(
            """
            INSERT INTO listing_snapshots (
                listing_id, observed_at, content_hash, title, photo_urls_json
            ) VALUES ('listing1', '2026-09-08T08:00:00Z', 'hash', 'Example', '[]')
            """
        ).lastrowid
        connection.execute(
            """
            INSERT INTO analysis_runs (
                listing_id, snapshot_id, analyzer_version, rating_version, completed_at,
                confidence, rating, explanation_json, extracted_attributes_json
            ) VALUES ('listing1', ?, 'legacy', 'legacy', '2026-09-08T08:01:00Z',
                      0.8, 75, '{}', '{}')
            """,
            (snapshot_id,),
        )
        connection.commit()

        apply_migrations(connection)

        assert connection.execute(
            "SELECT analyzer_version, confidence, rating FROM analysis_runs"
        ).fetchone() == ("legacy", 0.8, 75)
        assert connection.execute(
            "SELECT status, analysis_run_id FROM analysis_jobs"
        ).fetchone() == ("succeeded", 1)
        connection.execute(
            """
            INSERT INTO analysis_runs (
                listing_id, snapshot_id, analyzer_version, rating_version, completed_at,
                confidence, rating, explanation_json, extracted_attributes_json
            ) VALUES ('listing1', ?, 'current', 'unrated', '2026-09-08T08:02:00Z',
                      NULL, NULL, '{}', '{}')
            """,
            (snapshot_id,),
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

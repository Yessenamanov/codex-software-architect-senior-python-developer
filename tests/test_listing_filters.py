from __future__ import annotations

import os
import sqlite3
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QHeaderView

from ai_laptop_hunter.domain.geography import normalize_city
from ai_laptop_hunter.infrastructure.repositories.listings import (
    ListingFilters,
    SQLiteListingRepository,
)
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.presentation.listings_panel import ListingsPanel
from ai_laptop_hunter.presentation.theme import apply_application_theme

NOW = datetime(2026, 10, 2, 12, tzinfo=timezone(timedelta(hours=5)))


@pytest.fixture
def database(tmp_path: Path) -> sqlite3.Connection:
    connection = initialize_database(tmp_path / "filters.sqlite3")
    for index, age in enumerate((1, 13, 23, 25, 6 * 24, 29 * 24, 31 * 24)):
        _listing(connection, f"row-{index}", NOW - timedelta(hours=age), 50_000 + index * 10_000)
    connection.execute(
        "UPDATE advertisements SET manufacturer='Lenovo', model='ThinkPad', cpu='Core i5' "
        "WHERE listing_id='row-0'"
    )
    connection.execute(
        "UPDATE advertisements SET eligibility_status='filtered_blacklist' WHERE listing_id='row-6'"
    )
    _batch(connection, 1)
    _evaluation(connection, 1, "row-5", "hot")
    _batch(connection, 2)
    for index, band in enumerate(("hot", "potential", "ordinary", "bad")):
        _evaluation(connection, 2, f"row-{index}", band)
    connection.commit()
    return connection


def _listing(connection: sqlite3.Connection, key: str, seen: datetime, price: int) -> None:
    connection.execute(
        """INSERT INTO advertisements (
           listing_id, source_url, title, current_price_minor, currency_code, location_text,
           first_seen_at, last_seen_at, status, eligibility_status)
           VALUES (?, ?, ?, ?, 'KZT', ?, ?, ?, 'active', 'eligible')""",
        (key, f"https://example.invalid/{key}", f"Ноутбук {key}", price,
         "Алматы" if key.endswith("0") else "Астана", seen.isoformat(), seen.isoformat()),
    )


def _batch(connection: sqlite3.Connection, batch: int) -> None:
    connection.execute(
        """INSERT INTO deal_evaluation_batches VALUES (
           ?, ?, '1', '1', ?, '1', ?, '{}', ?)""",
        (batch, NOW.isoformat(), "a" * 64, "b" * 64, "c" * 64),
    )


def _evaluation(
    connection: sqlite3.Connection, batch: int, key: str, band: str, *, frozen_private: bool = True,
) -> None:
    connection.execute(
        """INSERT INTO market_summaries (
           listing_id, city_key, first_seen_at, last_seen_at, title_sha256, evidence_quality,
           parser_version, catalog_version, knowledge_version, last_run_id,
           search_bounds_known, bounded_newest_first, source_scope)
           SELECT listing_id, ?, first_seen_at, last_seen_at, ?, 'ambiguous',
                  '1', '1', '1', 'run', 0, 1, 'private_verified'
           FROM advertisements WHERE listing_id = ?
           ON CONFLICT(listing_id) DO NOTHING""",
        (normalize_city(connection.execute(
            "SELECT location_text FROM advertisements WHERE listing_id = ?", (key,),
        ).fetchone()[0]), "a" * 64, key),
    )
    connection.execute(
        """INSERT INTO deal_evaluations (
           batch_id, listing_id, eligible, band, liquidity, liquidity_source,
           condition_confidence, condition_risk, seller_risk,
           hard_reject_reasons_json, reserve_reasons_json, unknown_reasons_json, provenance_json)
           VALUES (?, ?, 1, ?, 'unknown', 'unknown', 'low', 'unknown', 'unknown',
                   '[]', '[]', '[]', ?)""",
        (batch, key, band,
         '{"evaluation_evidence":{"candidate":{"source_scope":"private_verified"}}}'
         if frozen_private else '{}'),
    )


@pytest.mark.parametrize(("filters", "expected"), [
    (ListingFilters(), ["row-0", "row-1", "row-2", "row-3", "row-4", "row-5"]),
    (ListingFilters(query="ноутбук ROW-0"), ["row-0"]),
    (ListingFilters(query="lenovo"), ["row-0"]),
    (ListingFilters(query="thinkpad"), ["row-0"]),
    (ListingFilters(query="core I5"), ["row-0"]),
    (ListingFilters(query="%"), []),
    (ListingFilters(query="' OR 1=1 --"), []),
    (ListingFilters(city="Алматы"), ["row-0"]),
    (ListingFilters(observed_period="today"), ["row-0"]),
    (ListingFilters(observed_period="24h"), ["row-0", "row-1", "row-2"]),
    (ListingFilters(observed_period="7d"), ["row-0", "row-1", "row-2", "row-3", "row-4"]),
    (ListingFilters(observed_period="30d"), ["row-0", "row-1", "row-2", "row-3", "row-4", "row-5"]),
    (ListingFilters(minimum_price=90_000), ["row-4", "row-5"]),
    (ListingFilters(maximum_price=60_000), ["row-0", "row-1"]),
    (ListingFilters(system_band="hot"), ["row-0"]),
    (ListingFilters(system_band="potential"), ["row-1"]),
    (ListingFilters(system_band="ordinary"), ["row-2"]),
    (ListingFilters(system_band="bad"), ["row-3"]),
    (ListingFilters(system_band="none"), ["row-4", "row-5"]),
    (ListingFilters(query="ноутбук", city="Астана", observed_period="24h",
                    minimum_price=60_000, maximum_price=70_000,
                    system_band="ordinary"), ["row-2"]),
])
def test_sql_filters_count_and_page_match(
    database: sqlite3.Connection, filters: ListingFilters, expected: list[str],
) -> None:
    repository = SQLiteListingRepository(database)
    assert repository.count_current(filters=filters, as_of=NOW) == len(expected)
    items = repository.page_current(filters=filters, as_of=NOW)
    assert [item.listing_id for item in items] == expected
    database.close()


@pytest.mark.parametrize("kwargs", [
    {"minimum_price": -1}, {"maximum_price": -1},
    {"minimum_price": 2, "maximum_price": 1}, {"minimum_price": True},
    {"observed_period": "published"}, {"system_band": "legacy_rating"},
])
def test_invalid_filter_is_rejected(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        ListingFilters(**kwargs)  # type: ignore[arg-type]


def test_eligibility_combines_and_cities_are_stored(database: sqlite3.Connection) -> None:
    repository = SQLiteListingRepository(database)
    filters = ListingFilters(city="Астана", minimum_price=100_000)
    assert repository.count_current("filtered", filters=filters) == 1
    assert repository.page_current("eligible", filters=filters)[0].listing_id == "row-5"
    assert len(repository.page_current("all", filters=filters)) == 2
    assert repository.available_cities() == ("almaty", "astana")
    with pytest.raises(ValueError, match="timezone"):
        repository.count_current(filters=ListingFilters(observed_period="today"),
                                 as_of=datetime(2026, 10, 2))
    database.close()


def test_city_uses_stored_key_and_existing_legacy_normalizer(database: sqlite3.Connection) -> None:
    _listing(database, "legacy-city", NOW, 1)
    database.execute(
        "UPDATE advertisements SET location_text='Алматы - вчера' WHERE listing_id='legacy-city'"
    )
    database.execute(
        """UPDATE market_summaries SET city_key = 'алматы', source_scope = 'legacy_unverified'
           WHERE listing_id = 'row-0'""",
    )
    repository = SQLiteListingRepository(database)
    assert repository.available_cities() == ("almaty", "astana")
    filters = ListingFilters(city="Алматы")
    assert repository.count_current(filters=filters) == 2
    assert {item.listing_id for item in repository.page_current(filters=filters)} == {
        "row-0", "legacy-city",
    }
    # Reliably stored summary key takes priority over inconsistent raw location text.
    database.execute("UPDATE advertisements SET location_text='Астана' WHERE listing_id='row-0'")
    assert repository.count_current(filters=filters) == 2
    database.close()


def test_period_boundaries_compare_instants_and_local_midnight(
    database: sqlite3.Connection,
) -> None:
    repository = SQLiteListingRepository(database)
    _listing(database, "midnight", NOW.replace(hour=0).astimezone(UTC), 1)
    _listing(database, "before-midnight", NOW.replace(hour=0) - timedelta(seconds=1), 1)
    _listing(database, "boundary-24h", (NOW - timedelta(days=1)).astimezone(UTC), 1)
    _listing(database, "future", NOW + timedelta(seconds=1), 1)
    today = repository.page_current(filters=ListingFilters(observed_period="today"), as_of=NOW)
    assert {item.listing_id for item in today} == {"row-0", "midnight"}
    day = repository.page_current(filters=ListingFilters(observed_period="24h"), as_of=NOW)
    assert "boundary-24h" in {item.listing_id for item in day}
    assert "future" not in {item.listing_id for item in day}
    database.close()


def test_filters_precede_pagination_with_stable_unique_order(database: sqlite3.Connection) -> None:
    for index in range(225):
        _listing(database, f"bulk-{index:03d}", NOW, 12_345)
    repository = SQLiteListingRepository(database)
    filters = ListingFilters(query="bulk", minimum_price=12_345, maximum_price=12_345)
    assert repository.count_current(filters=filters) == 225
    pages = [repository.page_current(filters=filters, limit=100, offset=offset)
             for offset in (0, 100, 200)]
    keys = [item.listing_id for page in pages for item in page]
    assert [len(page) for page in pages] == [100, 100, 25]
    assert len(set(keys)) == 225
    assert keys == sorted(keys, reverse=True)
    database.close()


def test_current_system_scope_ignores_legacy_human_and_shadow(database: sqlite3.Connection) -> None:
    repository = SQLiteListingRepository(database)
    evaluation_id = database.execute(
        "SELECT id FROM deal_evaluations WHERE listing_id='row-0' AND batch_id=2"
    ).fetchone()[0]
    database.execute("UPDATE advertisements SET rating=0 WHERE listing_id='row-0'")
    database.execute(
        """INSERT INTO listing_label_events (
           listing_id, label, reason_code, labelled_at, deal_evaluation_id)
           VALUES ('row-0', 'bad', 'price', ?, ?)""", (NOW.isoformat(), evaluation_id),
    )
    database.execute(
        """INSERT INTO personalization_shadow_predictions (
           deal_evaluation_id, listing_id, artifact_id, artifact_schema_version,
           feature_schema_version, predicted_class, hot, potential, ordinary, bad, predicted_at)
           VALUES (?, 'row-0', ?, '1', '1', 'bad', 0, 0, 0, 1, ?)""",
        (evaluation_id, "d" * 64, NOW.isoformat()),
    )
    hot = repository.page_current(filters=ListingFilters(system_band="hot"))
    assert hot[0].system_band == "hot"
    # A newer global batch that omits this listing makes its previous band historical.
    _batch(database, 3)
    _evaluation(database, 3, "row-1", "bad")
    assert repository.count_current(filters=ListingFilters(system_band="hot")) == 0
    assert repository.count_current(filters=ListingFilters(system_band="bad")) == 1
    assert repository.page_current(filters=ListingFilters(query="row-0"))[0].system_band is None
    database.close()


@pytest.mark.parametrize("missing_proof", ["current", "frozen"])
def test_current_band_requires_current_and_frozen_private_proof(
    database: sqlite3.Connection, missing_proof: str,
) -> None:
    if missing_proof == "current":
        database.execute(
            "UPDATE market_summaries SET source_scope = 'legacy_unverified' "
            "WHERE listing_id = 'row-0'"
        )
    else:
        _batch(database, 3)
        for index, band in enumerate(("hot", "potential", "ordinary", "bad")):
            _evaluation(database, 3, f"row-{index}", band, frozen_private=index != 0)
    repository = SQLiteListingRepository(database)
    assert repository.count_current(filters=ListingFilters(system_band="hot")) == 0
    assert repository.page_current(filters=ListingFilters(query="row-0"))[0].system_band is None
    assert repository.count_current(filters=ListingFilters(system_band="none")) == 3
    database.close()


def test_listing_ui_filters_reset_page_clear_and_validate(
    database: sqlite3.Connection, tmp_path: Path,
) -> None:
    existing = QApplication.instance()
    app = existing if isinstance(existing, QApplication) else QApplication([])
    apply_application_theme(app, Path("resources/fonts/Inter-Variable.ttf"))
    for index in range(120):
        _listing(database, f"bulk-{index:03d}", NOW, 1)
    panel = ListingsPanel(SQLiteListingRepository(database))
    panel.resize(1280, 720)
    panel.show()
    app.processEvents()
    panel._next_page()
    assert panel._page == 1
    panel._search.setText("row-0")
    assert panel._page == 0 and panel._model.rowCount() == 1
    assert panel._model.data(panel._model.index(0, 3)) == "Выгодное"
    assert not panel._open_source.isEnabled()
    panel._table.selectRow(0)
    assert panel._open_source.isEnabled()
    panel._minimum_price.setText("100")
    panel._maximum_price.setText("1")
    assert panel._model.rowCount() == 0
    assert panel._filter_error.text()
    panel._clear_filters()
    assert panel._page == 0 and panel._model.rowCount() == 100
    assert panel._filter.currentData() == "eligible"
    assert panel._period.currentData() == "all"
    assert panel._system.currentData() == "all"
    assert not panel._filter_error.text()
    panel._search.setText("missing")
    assert not panel._open_source.isEnabled()
    panel._clear_filters()
    app.processEvents()
    assert panel._table.horizontalHeader().sectionResizeMode(0) == QHeaderView.ResizeMode.Stretch
    assert panel._table.columnWidth(0) >= 250
    assert panel._model.columnCount() == 6
    assert panel._table.columnWidth(4) >= 140
    assert panel._table.columnWidth(1) >= 90
    assert panel._table.columnWidth(3) >= 70
    assert panel._table.columnWidth(5) < 200
    panel._search.setText("row")
    app.processEvents()
    assert panel.grab().save(str(tmp_path / "listings-corrective.png"))
    panel.close()
    database.close()

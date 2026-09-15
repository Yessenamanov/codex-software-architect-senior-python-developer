from datetime import UTC, datetime
from pathlib import Path

import pytest

from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.observations import ListingObservation
from ai_laptop_hunter.infrastructure.repositories.listings import (
    ListingListItem,
    SQLiteListingRepository,
)
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.presentation.table_models import PagedTableModel


def test_repository_deduplicates_snapshots_and_records_price_history(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    first_observation = _observation(price_minor=600_000)

    first_result = repository.record_observation(first_observation)
    duplicate_result = repository.record_observation(first_observation)
    price_change_result = repository.record_observation(_observation(price_minor=540_000))

    price_history = connection.execute(
        "SELECT previous_price_minor, new_price_minor FROM price_history"
    ).fetchall()
    snapshot_count = connection.execute("SELECT COUNT(*) FROM listing_snapshots").fetchone()[0]
    connection.close()

    assert first_result.is_new_listing is True
    assert first_result.created_snapshot is True
    assert duplicate_result.created_snapshot is False
    assert duplicate_result.price_changed is False
    assert price_change_result.price_changed is True
    assert snapshot_count == 2
    assert price_history == [(600_000, 540_000)]


def test_current_listing_projection_can_separate_filtered_records(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    repository.record_observation(_observation(price_minor=600_000))
    connection.execute(
        "UPDATE advertisements SET eligibility_status = "
        "'filtered_blacklist', eligibility_reason = 'manual blacklist'"
    )
    connection.commit()
    repository.record_observation(_observation(price_minor=590_000))

    assert repository.list_current("eligible") == []
    filtered = repository.list_current("filtered")
    assert filtered[0].eligibility_reason == "manual blacklist"
    connection.close()


def test_opportunity_bands_exclude_filtered_and_unrated_listings(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    repository.record_observation(_observation(price_minor=100_000, listing_id="hot"))
    repository.record_observation(_observation(price_minor=90_000, listing_id="potential"))
    repository.record_observation(_observation(price_minor=80_000, listing_id="filtered"))
    repository.record_observation(_observation(price_minor=70_000, listing_id="unrated"))
    connection.execute("UPDATE advertisements SET rating = 95 WHERE listing_id = 'hot'")
    connection.execute("UPDATE advertisements SET rating = 81 WHERE listing_id = 'potential'")
    connection.execute(
        "UPDATE advertisements SET rating = 99, "
        "eligibility_status = 'filtered_commercial' WHERE listing_id = 'filtered'"
    )
    connection.commit()

    assert [item.listing_id for item in repository.list_opportunities(90, 100)] == ["hot"]
    assert [item.listing_id for item in repository.list_opportunities(70, 89)] == ["potential"]
    connection.close()


def test_price_history_projection_includes_listing_context(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    repository.record_observation(_observation(price_minor=100_000))
    repository.record_observation(_observation(price_minor=85_000))

    history = repository.list_price_history()

    assert len(history) == 1
    assert history[0].title == "Example laptop"
    assert history[0].previous_price_minor == 100_000
    assert history[0].new_price_minor == 85_000
    assert history[0].change_percent == -15.0
    connection.close()


def test_legacy_zero_price_does_not_divide_by_zero_or_fake_a_percent(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    repository.record_observation(_observation(price_minor=0))

    result = repository.record_observation(_observation(price_minor=85_000))

    assert result.created_snapshot is True
    assert result.price_changed is False
    assert repository.count_price_history() == 0
    stored = connection.execute(
        "SELECT current_price_minor FROM advertisements WHERE listing_id = 'example-id'"
    ).fetchone()
    assert stored == (85_000,)
    connection.close()


def test_large_repository_pages_and_qt_model_are_bounded(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    rows = [
        (
            f"bulk-{index:04d}",
            f"https://www.olx.kz/d/obyavlenie/bulk-IDbulk{index:04d}.html",
            f"Laptop {index:04d}",
            100_000 + index,
            "KZT",
            "Алматы",
            "2026-09-15T00:00:00+00:00",
            f"2026-09-15T00:{index % 60:02d}:00+00:00",
            "active",
            "eligible",
        )
        for index in range(2_505)
    ]
    connection.executemany(
        """
        INSERT INTO advertisements (
            listing_id, source_url, title, current_price_minor, currency_code, location_text,
            first_seen_at, last_seen_at, status, eligibility_status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    connection.commit()

    first_page = repository.page_current("all", limit=100, offset=0)
    final_page = repository.page_current("all", limit=100, offset=2_500)
    model: PagedTableModel[ListingListItem] = PagedTableModel(
        ("ID",), lambda item: (item.listing_id,)
    )
    model.replace(first_page)

    assert repository.count_current("all") == 2_505
    assert len(first_page) == 100
    assert len(final_page) == 5
    assert model.rowCount() == 100
    assert set(item.listing_id for item in first_page).isdisjoint(
        item.listing_id for item in final_page
    )
    with pytest.raises(ValueError, match="Page size"):
        repository.page_current("all", limit=501, offset=0)
    connection.close()


def test_observation_rolls_back_all_records_when_snapshot_insert_fails(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    connection.execute(
        """
        CREATE TRIGGER force_snapshot_failure
        BEFORE INSERT ON listing_snapshots
        BEGIN
            SELECT RAISE(ABORT, 'forced snapshot failure');
        END
        """
    )
    connection.commit()

    with pytest.raises(PersistenceError, match="Unable to persist listing observation"):
        repository.record_observation(_observation(price_minor=600_000))

    current_count = connection.execute("SELECT COUNT(*) FROM advertisements").fetchone()[0]
    snapshot_count = connection.execute("SELECT COUNT(*) FROM listing_snapshots").fetchone()[0]
    price_history_count = connection.execute("SELECT COUNT(*) FROM price_history").fetchone()[0]
    connection.close()

    assert (current_count, snapshot_count, price_history_count) == (0, 0, 0)


def test_observation_batch_is_atomic_and_deduplicates_on_replay(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    observations = tuple(
        _observation(price_minor=100_000 + index, listing_id=f"batch-{index}")
        for index in range(10)
    )

    created = repository.record_observations(observations)
    replayed = repository.record_observations(observations)

    counts = connection.execute(
        "SELECT (SELECT COUNT(*) FROM advertisements), "
        "(SELECT COUNT(*) FROM listing_snapshots), "
        "(SELECT COUNT(*) FROM price_history)"
    ).fetchone()
    connection.close()

    assert all(item.is_new_listing and item.created_snapshot for item in created)
    assert all(not item.is_new_listing and not item.created_snapshot for item in replayed)
    assert counts == (10, 10, 0)


def test_observation_batch_rolls_back_every_item_on_failure(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    connection.execute(
        """
        CREATE TRIGGER fail_second_batch_item
        BEFORE INSERT ON listing_snapshots
        WHEN NEW.listing_id = 'batch-fail'
        BEGIN
            SELECT RAISE(ABORT, 'forced batch failure');
        END
        """
    )
    connection.commit()

    with pytest.raises(PersistenceError, match="Unable to persist listing observation batch"):
        repository.record_observations(
            (
                _observation(price_minor=100_000, listing_id="batch-first"),
                _observation(price_minor=100_000, listing_id="batch-fail"),
            )
        )

    counts = connection.execute(
        "SELECT (SELECT COUNT(*) FROM advertisements), (SELECT COUNT(*) FROM listing_snapshots)"
    ).fetchone()
    connection.close()

    assert counts == (0, 0)


def _observation(price_minor: int, listing_id: str = "example-id") -> ListingObservation:
    return ListingObservation(
        listing_id=listing_id,
        source_url=f"https://www.olx.kz/d/obyavlenie/example-ID{listing_id}.html",
        title="Example laptop",
        description="Verified source text",
        price_minor=price_minor,
        currency_code="KZT",
        location_text="Example city",
        published_at_text="Published today",
        photo_urls=("https://example.invalid/photo.jpg",),
        observed_at=datetime(2026, 8, 11, 12, 0, tzinfo=UTC),
    )

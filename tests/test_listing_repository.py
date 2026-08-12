from datetime import datetime, timezone
from pathlib import Path

import pytest

from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.observations import ListingObservation
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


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
        "UPDATE advertisements SET eligibility_status = 'filtered_blacklist', eligibility_reason = 'manual blacklist'"
    )
    connection.commit()

    assert repository.list_current("eligible") == []
    filtered = repository.list_current("filtered")
    assert filtered[0].eligibility_reason == "manual blacklist"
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


def _observation(price_minor: int) -> ListingObservation:
    return ListingObservation(
        listing_id="example-id",
        source_url="https://www.olx.kz/d/obyavlenie/example-IDexample.html",
        title="Example laptop",
        description="Verified source text",
        price_minor=price_minor,
        currency_code="KZT",
        location_text="Example city",
        published_at_text="Published today",
        photo_urls=("https://example.invalid/photo.jpg",),
        observed_at=datetime(2026, 8, 11, 12, 0, tzinfo=timezone.utc),
    )

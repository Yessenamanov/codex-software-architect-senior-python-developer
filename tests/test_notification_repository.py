from datetime import datetime, timezone
from pathlib import Path

from ai_laptop_hunter.domain.notifications import NotificationIntent
from ai_laptop_hunter.domain.observations import ListingObservation
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.repositories.notifications import SQLiteNotificationRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def test_notification_queue_is_idempotent_and_stateful(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    _create_listing(connection)
    repository = SQLiteNotificationRepository(connection)
    intent = NotificationIntent(
        listing_id="listing",
        snapshot_id=None,
        notification_type="hot_listing",
        channel="windows",
        idempotency_key="listing:hot_listing:1",
        created_at=_now(),
    )

    assert repository.enqueue(intent) is True
    assert repository.enqueue(intent) is False
    assert repository.mark_sent(intent.idempotency_key, _now()) is True
    assert repository.mark_sent(intent.idempotency_key, _now()) is False
    status = connection.execute("SELECT status FROM notifications").fetchone()[0]
    connection.close()

    assert status == "sent"


def _create_listing(connection: object) -> None:
    SQLiteListingRepository(connection).record_observation(
        ListingObservation(
            listing_id="listing",
            source_url="https://example.invalid/listing",
            title="Laptop",
            description=None,
            price_minor=None,
            currency_code=None,
            location_text=None,
            published_at_text=None,
            photo_urls=(),
            observed_at=_now(),
        )
    )


def _now() -> datetime:
    return datetime(2026, 8, 11, 12, 0, tzinfo=timezone.utc)

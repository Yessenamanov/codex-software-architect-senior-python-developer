import sqlite3
from datetime import UTC, datetime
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


def test_pending_windows_queue_excludes_filtered_and_other_channels(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    _create_listing(connection)
    repository = SQLiteNotificationRepository(connection)
    windows = NotificationIntent("listing", None, "hot_listing", "windows", "windows:1", _now())
    telegram = NotificationIntent("listing", None, "hot_listing", "telegram", "telegram:1", _now())
    repository.enqueue(windows)
    repository.enqueue(telegram)
    connection.execute(
        "UPDATE advertisements SET eligibility_status = 'unknown_seller' "
        "WHERE listing_id = 'listing'"
    )
    connection.commit()

    assert [item.idempotency_key for item in repository.list_pending_windows()] == ["windows:1"]
    assert [item.idempotency_key for item in repository.list_pending_telegram()] == ["telegram:1"]

    connection.execute(
        "UPDATE advertisements SET eligibility_status = "
        "'filtered_commercial' WHERE listing_id = 'listing'"
    )
    connection.commit()
    assert repository.list_pending_windows() == []
    assert repository.list_pending_telegram() == []
    connection.close()


def test_retry_failed_telegram_does_not_change_other_channels(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    _create_listing(connection)
    repository = SQLiteNotificationRepository(connection)
    windows = NotificationIntent("listing", None, "hot_listing", "windows", "windows:1", _now())
    telegram = NotificationIntent("listing", None, "hot_listing", "telegram", "telegram:1", _now())
    repository.enqueue(windows)
    repository.enqueue(telegram)
    repository.mark_failed(windows.idempotency_key, "tray failure")
    repository.mark_failed(telegram.idempotency_key, "old chat")

    assert repository.retry_failed_telegram() == 1
    assert connection.execute(
        "SELECT channel, status, failure_reason FROM notifications ORDER BY channel"
    ).fetchall() == [
        ("telegram", "pending", None),
        ("windows", "failed", "tray failure"),
    ]
    connection.close()


def _create_listing(connection: sqlite3.Connection) -> None:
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
    return datetime(2026, 8, 11, 12, 0, tzinfo=UTC)

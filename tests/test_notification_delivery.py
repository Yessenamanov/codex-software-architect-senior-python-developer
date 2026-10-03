import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from ai_laptop_hunter.application.notification_delivery import WindowsNotificationDispatcher
from ai_laptop_hunter.domain.notifications import NotificationIntent
from ai_laptop_hunter.domain.observations import ListingObservation
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.repositories.notifications import SQLiteNotificationRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def test_dispatcher_marks_accepted_notification_sent(tmp_path: Path) -> None:
    connection, repository = _queue(tmp_path)
    messages: list[tuple[str, str]] = []

    def accept(title: str, message: str) -> bool:
        messages.append((title, message))
        return True

    dispatcher = WindowsNotificationDispatcher(repository, accept)
    summary = dispatcher.deliver_pending()

    assert summary.delivered == 1
    assert messages[0][0] == "Cookie Fresh — выгодное объявление"
    assert "60 000 ₸" in messages[0][1]
    assert connection.execute("SELECT status FROM notifications").fetchone()[0] == "sent"
    connection.close()


def test_dispatcher_defers_when_tray_is_unavailable(tmp_path: Path) -> None:
    connection, repository = _queue(tmp_path)
    dispatcher = WindowsNotificationDispatcher(repository, lambda _title, _message: False)

    summary = dispatcher.deliver_pending()

    assert summary.deferred == 1
    assert connection.execute("SELECT status FROM notifications").fetchone()[0] == "pending"
    connection.close()


def test_dispatcher_persists_sender_failure(tmp_path: Path) -> None:
    connection, repository = _queue(tmp_path)

    def fail(_title: str, _message: str) -> bool:
        raise RuntimeError("tray delivery failed")

    summary = WindowsNotificationDispatcher(repository, fail).deliver_pending()

    row = connection.execute("SELECT status, failure_reason FROM notifications").fetchone()
    assert summary.failed == 1
    assert row == ("failed", "tray delivery failed")
    connection.close()


def test_dispatcher_bounds_failure_evidence_and_continues(tmp_path: Path) -> None:
    connection, repository = _queue(tmp_path)

    def fail(_title: str, _message: str) -> bool:
        raise RuntimeError("x" * 5_000)

    summary = WindowsNotificationDispatcher(repository, fail).deliver_pending()
    reason = connection.execute("SELECT failure_reason FROM notifications").fetchone()[0]

    assert summary.failed == 1
    assert len(reason) == 512
    connection.close()


def _queue(tmp_path: Path) -> tuple[sqlite3.Connection, SQLiteNotificationRepository]:
    connection = initialize_database(tmp_path / "application.sqlite3")
    now = datetime(2026, 8, 12, 12, 0, tzinfo=UTC)
    SQLiteListingRepository(connection).record_observation(
        ListingObservation(
            listing_id="listing",
            source_url="https://example.invalid/listing",
            title="Lenovo Example",
            description=None,
            price_minor=60_000,
            currency_code="KZT",
            location_text=None,
            published_at_text=None,
            photo_urls=(),
            observed_at=now,
        )
    )
    connection.execute("UPDATE advertisements SET rating = 92 WHERE listing_id = 'listing'")
    connection.commit()
    repository = SQLiteNotificationRepository(connection)
    repository.enqueue(NotificationIntent("listing", None, "hot_listing", "windows", "key", now))
    return connection, repository

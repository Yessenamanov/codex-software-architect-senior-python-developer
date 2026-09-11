import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from pydantic import SecretStr

from ai_laptop_hunter.application.telegram_delivery import TelegramNotificationDispatcher
from ai_laptop_hunter.domain.notifications import NotificationIntent
from ai_laptop_hunter.domain.observations import ListingObservation
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.repositories.notifications import SQLiteNotificationRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.infrastructure.telegram.client import TelegramDeliveryError
from ai_laptop_hunter.infrastructure.telegram.credentials import TelegramCredentials


class FakeClient:
    def __init__(self, error: TelegramDeliveryError | None = None) -> None:
        self.error = error
        self.sent = 0

    def send_notification(self, _credentials: TelegramCredentials, _notification: object) -> None:
        self.sent += 1
        if self.error is not None:
            raise self.error


def test_telegram_dispatcher_marks_successful_delivery_sent(tmp_path: Path) -> None:
    connection, repository = _queue(tmp_path)
    dispatcher = TelegramNotificationDispatcher(repository, FakeClient(), _credentials())

    summary = dispatcher.deliver_pending()

    assert summary.delivered == 1
    assert connection.execute("SELECT status FROM notifications").fetchone() == ("sent",)
    connection.close()


def test_telegram_dispatcher_retains_retryable_failure_for_next_cycle(tmp_path: Path) -> None:
    connection, repository = _queue(tmp_path)
    client = FakeClient(TelegramDeliveryError("Telegram unavailable", retryable=True))

    summary = TelegramNotificationDispatcher(repository, client, _credentials()).deliver_pending()

    assert summary.deferred == 1
    assert connection.execute("SELECT status FROM notifications").fetchone() == ("pending",)
    connection.close()


def test_telegram_dispatcher_records_terminal_configuration_failure(tmp_path: Path) -> None:
    connection, repository = _queue(tmp_path)
    client = FakeClient(TelegramDeliveryError("Telegram rejected chat access", retryable=False))

    summary = TelegramNotificationDispatcher(repository, client, _credentials()).deliver_pending()

    assert summary.failed == 1
    assert connection.execute("SELECT status, failure_reason FROM notifications").fetchone() == (
        "failed",
        "Telegram rejected chat access",
    )
    connection.close()


def test_telegram_dispatcher_defers_until_credentials_exist(tmp_path: Path) -> None:
    connection, repository = _queue(tmp_path)
    client = FakeClient()

    summary = TelegramNotificationDispatcher(repository, client, None).deliver_pending()

    assert summary.deferred == 1
    assert client.sent == 0
    assert connection.execute("SELECT status FROM notifications").fetchone() == ("pending",)
    connection.close()


def _credentials() -> TelegramCredentials:
    return TelegramCredentials(SecretStr("123456:abcdefghijklmnopqrstuvwxyzABCDE"), "42")


def _queue(tmp_path: Path) -> tuple[sqlite3.Connection, SQLiteNotificationRepository]:
    connection = initialize_database(tmp_path / "application.sqlite3")
    now = datetime(2026, 9, 8, 12, 0, tzinfo=UTC)
    SQLiteListingRepository(connection).record_observation(
        ListingObservation(
            listing_id="listing",
            source_url="https://www.olx.kz/d/obyavlenie/example-IDlisting.html",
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
    repository = SQLiteNotificationRepository(connection)
    repository.enqueue(
        NotificationIntent("listing", None, "hot_listing", "telegram", "telegram:key", now)
    )
    return connection, repository

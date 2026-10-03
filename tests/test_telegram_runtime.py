from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from time import monotonic, sleep

from pydantic import SecretStr

from ai_laptop_hunter.application.telegram_runtime import TelegramDeliveryRuntime
from ai_laptop_hunter.domain.notifications import NotificationIntent, PendingNotification
from ai_laptop_hunter.domain.observations import ListingObservation
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.repositories.notifications import SQLiteNotificationRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.infrastructure.telegram.credentials import TelegramCredentials


class MutableCredentialStore:
    credentials: TelegramCredentials | None = None

    def load(self) -> TelegramCredentials | None:
        return self.credentials


class RecordingClient:
    def __init__(self) -> None:
        self.sent = Event()

    def send_notification(
        self, _credentials: TelegramCredentials, _notification: PendingNotification
    ) -> None:
        self.sent.set()


def test_runtime_wakes_after_setup_and_retries_failed_telegram_intent(tmp_path: Path) -> None:
    database_path = tmp_path / "application.sqlite3"
    connection = _failed_telegram_queue(database_path)
    connection.close()
    store = MutableCredentialStore()
    client = RecordingClient()
    runtime = TelegramDeliveryRuntime(
        database_path,
        store,
        client,
        retry_interval=timedelta(minutes=10),
    )
    runtime.start()
    assert _wait_for(lambda: runtime.snapshot().state == "unconfigured")

    store.credentials = TelegramCredentials(
        SecretStr("123456:abcdefghijklmnopqrstuvwxyzABCDE"), "42"
    )
    runtime.credentials_changed()

    assert client.sent.wait(timeout=2)
    assert _wait_for(lambda: runtime.snapshot().delivered_count == 1)
    runtime.stop(timeout=2)
    connection = sqlite3.connect(database_path)
    assert connection.execute(
        "SELECT status, failure_reason FROM notifications WHERE channel = 'telegram'"
    ).fetchone() == ("sent", None)
    connection.close()


def _failed_telegram_queue(database_path: Path) -> sqlite3.Connection:
    connection = initialize_database(database_path)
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
    repository.mark_failed("telegram:key", "old chat")
    return connection


def _wait_for(predicate: Callable[[], bool], timeout: float = 2) -> bool:
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        if predicate():
            return True
        sleep(0.01)
    return False


def test_terminal_delivery_state_survives_cycles_and_restart_until_verified_reconnect(
    tmp_path: Path,
) -> None:
    from ai_laptop_hunter.infrastructure.telegram.client import TelegramDeliveryError

    class RejectingClient(RecordingClient):
        calls = 0

        def send_notification(
            self, credentials: TelegramCredentials, notification: PendingNotification,
        ) -> None:
            self.calls += 1
            raise TelegramDeliveryError("Telegram отклонил получателя", retryable=False)

    database_path = tmp_path / "terminal.sqlite3"
    connection = _failed_telegram_queue(database_path)
    connection.execute("UPDATE notifications SET status = 'pending', failure_reason = NULL")
    connection.commit()
    store = MutableCredentialStore()
    store.credentials = TelegramCredentials(
        SecretStr("123456:abcdefghijklmnopqrstuvwxyzABCDE"), "42"
    )
    client = RejectingClient()
    repository = SQLiteNotificationRepository(connection)
    runtime = TelegramDeliveryRuntime(database_path, store, client)
    runtime._deliver_cycle(repository)
    assert runtime.snapshot().state == "reconnect_required"
    runtime._deliver_cycle(repository)
    assert client.calls == 1
    restarted = TelegramDeliveryRuntime(database_path, store, client)
    restarted._deliver_cycle(repository)
    assert restarted.snapshot().state == "reconnect_required"
    assert client.calls == 1
    restarted.credentials_changed()
    restarted._client = RecordingClient()
    restarted._deliver_cycle(repository)
    assert restarted.snapshot().state == "ready"
    assert restarted.snapshot().delivered_count == 1
    connection.close()

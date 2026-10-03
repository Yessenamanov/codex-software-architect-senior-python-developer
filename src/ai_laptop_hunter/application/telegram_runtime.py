"""Low-overhead background runtime for durable Telegram notification delivery."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Protocol

from ai_laptop_hunter.application.telegram_delivery import TelegramNotificationDispatcher
from ai_laptop_hunter.domain.notifications import PendingNotification
from ai_laptop_hunter.infrastructure.repositories.notifications import SQLiteNotificationRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.infrastructure.telegram.client import TelegramBotClient
from ai_laptop_hunter.infrastructure.telegram.credentials import (
    TelegramCredentials,
    TelegramCredentialStore,
)

LOGGER = logging.getLogger(__name__)


class TelegramCredentialReader(Protocol):
    def load(self) -> TelegramCredentials | None: ...


class TelegramRuntimeClient(Protocol):
    def send_notification(
        self,
        credentials: TelegramCredentials,
        notification: PendingNotification,
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class TelegramRuntimeSnapshot:
    state: str
    configured: bool
    delivered_count: int
    failed_count: int
    deferred_count: int
    last_error: str | None


class TelegramDeliveryRuntime:
    """Deliver bounded batches on a thread-confined SQLite connection."""

    def __init__(
        self,
        database_path: Path,
        credential_store: TelegramCredentialReader | None = None,
        client: TelegramRuntimeClient | None = None,
        *,
        retry_interval: timedelta = timedelta(minutes=5),
        batch_limit: int = 20,
    ) -> None:
        if retry_interval <= timedelta():
            raise ValueError("Telegram retry interval must be positive")
        if batch_limit <= 0:
            raise ValueError("Telegram notification batch limit must be positive")
        self._database_path = database_path
        self._credential_store = credential_store or TelegramCredentialStore()
        self._client = client or TelegramBotClient()
        self._retry_seconds = retry_interval.total_seconds()
        self._batch_limit = batch_limit
        self._stop_requested = Event()
        self._wake_requested = Event()
        self._credentials_changed = Event()
        self._thread: Thread | None = None
        self._snapshot_lock = Lock()
        self._snapshot = TelegramRuntimeSnapshot("starting", False, 0, 0, 0, None)
        self._credential_backend_verified = False

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_requested.clear()
        self._wake_requested.set()
        self._thread = Thread(target=self._thread_main, name="telegram-delivery", daemon=True)
        self._thread.start()

    def request_run(self) -> None:
        self._wake_requested.set()

    def credentials_changed(self) -> None:
        """Wake delivery and retry terminal Telegram failures after verified setup."""
        self._credentials_changed.set()
        self._replace_snapshot(state="ready", configured=True)
        self._wake_requested.set()

    def report_test_result(self, state: str) -> None:
        """Reflect a direct user test without touching durable notification intents."""
        if state not in {"ready", "retrying", "reconnect_required"}:
            raise ValueError("Unsupported Telegram test state")
        self._replace_snapshot(state=state, configured=True)

    def stop(self, timeout: float = 20) -> None:
        self._stop_requested.set()
        self._wake_requested.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
            if not thread.is_alive():
                self._thread = None

    def snapshot(self) -> TelegramRuntimeSnapshot:
        with self._snapshot_lock:
            return self._snapshot

    def _thread_main(self) -> None:
        connection = None
        try:
            connection = initialize_database(self._database_path)
            repository = SQLiteNotificationRepository(connection)
            while not self._stop_requested.is_set():
                self._wake_requested.clear()
                self._deliver_cycle(repository)
                self._wake_requested.wait(self._retry_seconds)
        except Exception as error:  # A runtime boundary must leave actionable state.
            LOGGER.exception("Telegram delivery runtime failed")
            self._replace_snapshot(state="failed", last_error=str(error))
        finally:
            if connection is not None:
                connection.close()
            if self.snapshot().state != "failed":
                self._replace_snapshot(state="stopped")

    def _deliver_cycle(self, repository: SQLiteNotificationRepository) -> None:
        try:
            credentials_changed = self._credentials_changed.is_set()
            self._credentials_changed.clear()
            credentials = self._credential_store.load()
            if not self._credential_backend_verified:
                LOGGER.info("Telegram credential vault is available")
                self._credential_backend_verified = True
            if credentials is None:
                self._replace_snapshot(state="unconfigured", configured=False, last_error=None)
                return
            if credentials_changed:
                repository.retry_failed_telegram()
            elif self.snapshot().state == "reconnect_required" or repository.has_failed_telegram():
                self._replace_snapshot(state="reconnect_required", configured=True)
                return
            summary = TelegramNotificationDispatcher(
                repository,
                self._client,
                credentials,
                batch_limit=self._batch_limit,
            ).deliver_pending()
            current = self.snapshot()
            state = ("reconnect_required" if summary.failed else
                     "retrying" if summary.deferred else "ready")
            error = "Telegram rejected one or more queued notifications" if summary.failed else None
            self._replace_snapshot(
                state=state,
                configured=True,
                delivered_count=current.delivered_count + summary.delivered,
                failed_count=current.failed_count + summary.failed,
                deferred_count=current.deferred_count + summary.deferred,
                last_error=error,
            )
        except Exception as error:  # A temporary cycle failure must not stop later retries.
            LOGGER.warning("Telegram delivery cycle failed: %s", error)
            self._replace_snapshot(state="retrying", last_error=str(error))

    def _replace_snapshot(
        self,
        *,
        state: str,
        configured: bool | None = None,
        delivered_count: int | None = None,
        failed_count: int | None = None,
        deferred_count: int | None = None,
        last_error: str | None = None,
    ) -> None:
        with self._snapshot_lock:
            current = self._snapshot
            self._snapshot = TelegramRuntimeSnapshot(
                state=state,
                configured=current.configured if configured is None else configured,
                delivered_count=(
                    current.delivered_count if delivered_count is None else delivered_count
                ),
                failed_count=current.failed_count if failed_count is None else failed_count,
                deferred_count=(
                    current.deferred_count if deferred_count is None else deferred_count
                ),
                last_error=last_error,
            )

"""Durable Telegram delivery with explicit retryable and terminal outcomes."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol

from ai_laptop_hunter.application.notification_delivery import DeliverySummary
from ai_laptop_hunter.domain.notifications import PendingNotification
from ai_laptop_hunter.infrastructure.telegram.client import TelegramDeliveryError
from ai_laptop_hunter.infrastructure.telegram.credentials import (
    TelegramCredentials,
)


class TelegramDeliveryRepository(Protocol):
    def list_pending_telegram(self, limit: int = 20) -> list[PendingNotification]: ...

    def mark_sent(self, idempotency_key: str, delivered_at: datetime) -> bool: ...

    def mark_failed(self, idempotency_key: str, reason: str) -> bool: ...


class TelegramSender(Protocol):
    def send_notification(
        self,
        credentials: TelegramCredentials,
        notification: PendingNotification,
    ) -> None: ...


class TelegramNotificationDispatcher:
    """Send a bounded batch while retaining temporary failures for the next cycle."""

    def __init__(
        self,
        repository: TelegramDeliveryRepository,
        client: TelegramSender,
        credentials: TelegramCredentials | None,
        *,
        batch_limit: int = 20,
    ) -> None:
        if batch_limit <= 0:
            raise ValueError("Notification batch limit must be positive")
        self._repository = repository
        self._client = client
        self._credentials = credentials
        self._batch_limit = batch_limit

    def deliver_pending(self) -> DeliverySummary:
        pending = self._repository.list_pending_telegram(self._batch_limit)
        if self._credentials is None:
            return DeliverySummary(delivered=0, failed=0, deferred=len(pending))

        delivered = 0
        failed = 0
        deferred = 0
        for notification in pending:
            try:
                self._client.send_notification(self._credentials, notification)
            except TelegramDeliveryError as error:
                if error.retryable:
                    deferred += 1
                elif self._repository.mark_failed(notification.idempotency_key, str(error)):
                    failed += 1
                continue
            if self._repository.mark_sent(notification.idempotency_key, datetime.now(UTC)):
                delivered += 1
        return DeliverySummary(delivered=delivered, failed=failed, deferred=deferred)

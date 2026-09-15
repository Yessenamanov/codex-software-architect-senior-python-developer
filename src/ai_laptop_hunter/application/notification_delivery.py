"""Application service for durable Windows notification delivery."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from ai_laptop_hunter.domain.notifications import PendingWindowsNotification

_MAX_FAILURE_REASON_CHARACTERS = 512


class NotificationDeliveryRepository(Protocol):
    def list_pending_windows(self, limit: int = 20) -> list[PendingWindowsNotification]: ...

    def mark_sent(self, idempotency_key: str, delivered_at: datetime) -> bool: ...

    def mark_failed(self, idempotency_key: str, reason: str) -> bool: ...


@dataclass(frozen=True, slots=True)
class DeliverySummary:
    delivered: int
    failed: int
    deferred: int


class WindowsNotificationDispatcher:
    """Deliver eligible pending intents while retaining unavailable deliveries for retry."""

    def __init__(
        self,
        repository: NotificationDeliveryRepository,
        sender: Callable[[str, str], bool],
        *,
        batch_limit: int = 20,
    ) -> None:
        if batch_limit <= 0:
            raise ValueError("Notification batch limit must be positive")
        self._repository = repository
        self._sender = sender
        self._batch_limit = batch_limit

    def deliver_pending(self) -> DeliverySummary:
        delivered = 0
        failed = 0
        deferred = 0
        for notification in self._repository.list_pending_windows(self._batch_limit):
            try:
                accepted = self._sender("Горячий ноутбук", _message(notification))
            except Exception as error:  # Delivery boundary must preserve failure evidence.
                reason = (str(error).strip() or type(error).__name__)[
                    :_MAX_FAILURE_REASON_CHARACTERS
                ]
                if self._repository.mark_failed(notification.idempotency_key, reason):
                    failed += 1
                continue
            if not accepted:
                deferred += 1
                continue
            if self._repository.mark_sent(notification.idempotency_key, datetime.now(UTC)):
                delivered += 1
        return DeliverySummary(delivered=delivered, failed=failed, deferred=deferred)


def _message(notification: PendingWindowsNotification) -> str:
    title = " ".join(notification.title.split())[:160]
    facts: list[str] = [title]
    if notification.current_price_minor is not None:
        currency = "₸" if notification.currency_code == "KZT" else notification.currency_code or ""
        price = f"{notification.current_price_minor:,}".replace(",", " ")
        facts.append(f"Цена: {price} {currency}".rstrip())
    if notification.rating is not None:
        facts.append(f"Оценка: {notification.rating}/100")
    return "\n".join(facts)

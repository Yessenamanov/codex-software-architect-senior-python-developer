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
                accepted = self._sender(
                    "Cookie Fresh — выгодное объявление", _message(notification)
                )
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
    if notification.notification_type == "deal_hot":
        quick_sale = _range(
            notification.quick_sale_low_minor,
            notification.quick_sale_base_minor,
            notification.quick_sale_high_minor,
        )
        margin = _range(
            notification.margin_low_minor,
            notification.margin_base_minor,
            notification.margin_high_minor,
        )
        facts.extend(
            (
                f"Цена: {_money(notification.current_price_minor)}",
                f"Быстрая продажа: {quick_sale}",
                f"Маржа: {margin}",
                f"Уверенность: {_confidence_label(notification.confidence)}",
                notification.source_url,
            )
        )
        return "\n".join(facts)
    if notification.current_price_minor is not None:
        currency = "₸" if notification.currency_code == "KZT" else notification.currency_code or ""
        price = f"{notification.current_price_minor:,}".replace(",", " ")
        facts.append(f"Цена: {price} {currency}".rstrip())
    if notification.rating is not None:
        facts.append(f"Оценка: {notification.rating}/100")
    return "\n".join(facts)


def _money(value: int | None) -> str:
    return "—" if value is None else f"{value:,} ₸".replace(",", " ")


def _range(low: int | None, base: int | None, high: int | None) -> str:
    if low is not None and high is not None:
        if low == high:
            return _money(low)
        return f"{low:,}–{high:,} ₸".replace(",", " ")
    if low is not None:
        return f"от {_money(low)}"
    if high is not None:
        return f"до {_money(high)}"
    return _money(base)


def _confidence_label(value: str | None) -> str:
    return {"high": "высокая", "medium": "средняя", "low": "низкая"}.get(
        value or "", "неизвестна"
    )

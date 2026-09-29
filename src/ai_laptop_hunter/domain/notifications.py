"""Notification intents independent of their delivery channel."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class NotificationIntent:
    """One user-relevant event eligible for exactly-once delivery."""

    listing_id: str
    snapshot_id: int | None
    notification_type: str
    channel: str
    idempotency_key: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class PendingNotification:
    """Seller-eligible projection shared by external delivery channels."""

    idempotency_key: str
    listing_id: str
    title: str
    source_url: str
    current_price_minor: int | None
    currency_code: str | None
    rating: int | None
    notification_type: str = "legacy"
    deal_evaluation_id: int | None = None
    quick_sale_low_minor: int | None = None
    quick_sale_base_minor: int | None = None
    quick_sale_high_minor: int | None = None
    margin_low_minor: int | None = None
    margin_base_minor: int | None = None
    margin_high_minor: int | None = None
    confidence: str | None = None


# Backwards-compatible name retained for the existing Windows dispatcher.
PendingWindowsNotification = PendingNotification

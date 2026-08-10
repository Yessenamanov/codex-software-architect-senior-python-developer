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

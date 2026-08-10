"""Durable, idempotent notification queue backed by SQLite."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.notifications import NotificationIntent


class SQLiteNotificationRepository:
    """Persist notification delivery state without duplicate queue entries."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def enqueue(self, intent: NotificationIntent) -> bool:
        """Insert a pending notification once; return false for an existing idempotency key."""
        try:
            with self._connection:
                cursor = self._connection.execute(
                    """
                    INSERT INTO notifications (
                        listing_id, snapshot_id, notification_type, channel, idempotency_key,
                        status, created_at
                    ) VALUES (?, ?, ?, ?, ?, 'pending', ?)
                    ON CONFLICT(idempotency_key) DO NOTHING
                    """,
                    (
                        intent.listing_id,
                        intent.snapshot_id,
                        intent.notification_type,
                        intent.channel,
                        intent.idempotency_key,
                        _storage_timestamp(intent.created_at),
                    ),
                )
        except sqlite3.Error as error:
            raise PersistenceError("Unable to enqueue notification") from error
        return cursor.rowcount == 1

    def mark_sent(self, idempotency_key: str, delivered_at: datetime) -> bool:
        """Mark a pending notification as sent exactly once."""
        return self._transition(
            idempotency_key,
            "UPDATE notifications SET status = 'sent', delivered_at = ?, failure_reason = NULL "
            "WHERE idempotency_key = ? AND status = 'pending'",
            (_storage_timestamp(delivered_at), idempotency_key),
        )

    def mark_failed(self, idempotency_key: str, reason: str) -> bool:
        """Record a delivery failure without losing the original intent."""
        if not reason.strip():
            raise ValueError("Failure reason must not be empty")
        return self._transition(
            idempotency_key,
            "UPDATE notifications SET status = 'failed', failure_reason = ? "
            "WHERE idempotency_key = ? AND status = 'pending'",
            (reason, idempotency_key),
        )

    def _transition(self, idempotency_key: str, statement: str, parameters: tuple[str, ...]) -> bool:
        try:
            with self._connection:
                cursor = self._connection.execute(statement, parameters)
        except sqlite3.Error as error:
            raise PersistenceError("Unable to update notification delivery state") from error
        return cursor.rowcount == 1


def _storage_timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("Notification timestamp must include a timezone")
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")

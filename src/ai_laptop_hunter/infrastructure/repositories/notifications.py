"""Durable, idempotent notification queue backed by SQLite."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.notifications import NotificationIntent, PendingNotification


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

    def list_pending_windows(self, limit: int = 20) -> list[PendingNotification]:
        """Return eligible Windows intents without claiming or changing delivery state."""
        return self._list_pending("windows", limit)

    def list_pending_telegram(self, limit: int = 20) -> list[PendingNotification]:
        """Return eligible Telegram intents without changing retryable delivery state."""
        return self._list_pending("telegram", limit)

    def _list_pending(self, channel: str, limit: int) -> list[PendingNotification]:
        if limit <= 0:
            raise ValueError("Notification batch limit must be positive")
        rows = self._connection.execute(
            """
            SELECT n.idempotency_key, a.listing_id, a.title, a.source_url,
                   a.current_price_minor, a.currency_code, a.rating
            FROM notifications AS n
            JOIN advertisements AS a ON a.listing_id = n.listing_id
            WHERE n.status = 'pending'
              AND n.channel = ?
              AND a.eligibility_status IN ('eligible', 'unknown_seller')
            ORDER BY n.created_at, n.id
            LIMIT ?
            """,
            (channel, limit),
        ).fetchall()
        return [
            PendingNotification(
                idempotency_key=str(row[0]),
                listing_id=str(row[1]),
                title=str(row[2]),
                source_url=str(row[3]),
                current_price_minor=row[4],
                currency_code=row[5],
                rating=row[6],
            )
            for row in rows
        ]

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

    def retry_failed_telegram(self) -> int:
        """Retry terminal Telegram intents only after a verified credential reconnect."""
        try:
            with self._connection:
                cursor = self._connection.execute(
                    """
                    UPDATE notifications
                    SET status = 'pending', failure_reason = NULL, delivered_at = NULL
                    WHERE channel = 'telegram' AND status = 'failed'
                      AND listing_id IN (
                          SELECT listing_id FROM advertisements
                          WHERE eligibility_status IN ('eligible', 'unknown_seller')
                      )
                    """
                )
        except sqlite3.Error as error:
            raise PersistenceError("Unable to reset Telegram notification failures") from error
        return cursor.rowcount

    def _transition(
        self, idempotency_key: str, statement: str, parameters: tuple[str, ...]
    ) -> bool:
        try:
            with self._connection:
                cursor = self._connection.execute(statement, parameters)
        except sqlite3.Error as error:
            raise PersistenceError("Unable to update notification delivery state") from error
        return cursor.rowcount == 1


def _storage_timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("Notification timestamp must include a timezone")
    return value.astimezone(UTC).isoformat(timespec="seconds")

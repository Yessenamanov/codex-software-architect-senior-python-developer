"""Durable, idempotent notification queue backed by SQLite."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.notifications import NotificationIntent, PendingNotification
from ai_laptop_hunter.infrastructure.repositories.evaluation_currentness import (
    CURRENT_EVALUATION_SQL,
    CURRENT_SOURCE_JOINS,
    register_currentness_function,
)
from ai_laptop_hunter.infrastructure.repositories.private_scope import PRIVATE_SELLER_ALLOWED_SQL


class SQLiteNotificationRepository:
    """Persist notification delivery state without duplicate queue entries."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        register_currentness_function(connection)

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
            f"""
            SELECT n.idempotency_key, a.listing_id, a.title, a.source_url,
                   CASE WHEN n.notification_type = 'deal_hot' THEN e.asking_price_minor
                        ELSE a.current_price_minor END,
                   a.currency_code,
                   CASE WHEN n.notification_type = 'deal_hot' THEN NULL ELSE a.rating END,
                   n.notification_type, n.deal_evaluation_id,
                   e.quick_sale_low_minor, e.quick_sale_base_minor, e.quick_sale_high_minor,
                   e.margin_low_minor, e.margin_base_minor, e.margin_high_minor,
                   e.final_confidence
            FROM notifications AS n
            JOIN advertisements AS a ON a.listing_id = n.listing_id
            LEFT JOIN market_summaries AS m ON m.listing_id = a.listing_id
            {CURRENT_SOURCE_JOINS}
            LEFT JOIN deal_evaluations AS e ON e.id = n.deal_evaluation_id
            WHERE n.status = 'pending'
              AND n.superseded_at IS NULL
              AND n.channel = ?
              AND (CASE WHEN m.source_scope = 'private_verified'
                        THEN {PRIVATE_SELLER_ALLOWED_SQL}
                        ELSE a.eligibility_status IN ('eligible', 'unknown_seller') END)
              AND (n.notification_type <> 'deal_hot' OR (
                   a.status = 'active' AND e.band = 'hot' AND e.eligible = 1
                   AND m.source_scope = 'private_verified'
                   AND {CURRENT_EVALUATION_SQL}
                   AND json_extract(e.provenance_json,
                       '$.evaluation_evidence.candidate.source_scope') = 'private_verified'
                   AND EXISTS (SELECT 1 FROM deal_evaluations latest
                               WHERE latest.listing_id = n.listing_id
                                 AND latest.batch_id = (SELECT MAX(id) FROM deal_evaluation_batches)
                                 AND latest.band = 'hot' AND latest.eligible = 1)
                   AND NOT EXISTS (SELECT 1 FROM deal_evaluations newer
                                   WHERE newer.listing_id = n.listing_id
                                     AND newer.id > e.id
                                     AND (newer.band IS NULL OR newer.band <> 'hot'))
              ))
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
                notification_type=str(row[7]),
                deal_evaluation_id=None if row[8] is None else int(row[8]),
                quick_sale_low_minor=row[9],
                quick_sale_base_minor=row[10],
                quick_sale_high_minor=row[11],
                margin_low_minor=row[12],
                margin_base_minor=row[13],
                margin_high_minor=row[14],
                confidence=row[15],
            )
            for row in rows
        ]

    def mark_sent(self, idempotency_key: str, delivered_at: datetime) -> bool:
        """Mark a pending notification as sent exactly once."""
        return self._transition(
            idempotency_key,
            "UPDATE notifications SET status = 'sent', delivered_at = ?, failure_reason = NULL "
            "WHERE idempotency_key = ? AND status = 'pending' AND superseded_at IS NULL",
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
                    f"""
                    UPDATE notifications
                    SET status = 'pending', failure_reason = NULL, delivered_at = NULL
                    WHERE channel = 'telegram' AND status = 'failed'
                      AND listing_id IN (
                          SELECT a.listing_id FROM advertisements AS a
                          LEFT JOIN market_summaries AS m ON m.listing_id = a.listing_id
                          LEFT JOIN sellers AS s ON s.internal_id = a.seller_id
                          WHERE CASE WHEN m.source_scope = 'private_verified'
                                THEN {PRIVATE_SELLER_ALLOWED_SQL}
                                ELSE a.eligibility_status IN ('eligible', 'unknown_seller') END
                      )
                    """
                )
        except sqlite3.Error as error:
            raise PersistenceError("Unable to reset Telegram notification failures") from error
        return cursor.rowcount

    def has_failed_telegram(self) -> bool:
        """Keep terminal reconnect state across process restarts."""
        return self._connection.execute(
            "SELECT 1 FROM notifications WHERE channel = 'telegram' AND status = 'failed' "
            "AND superseded_at IS NULL LIMIT 1"
        ).fetchone() is not None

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

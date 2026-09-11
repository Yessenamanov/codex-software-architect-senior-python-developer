"""Verified removal of expired OLX source evidence behind an external-policy gate."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ai_laptop_hunter.domain.errors import ConfigurationError, PersistenceError

_REDACTED_TITLE = "[удалено по сроку хранения]"


@dataclass(frozen=True, slots=True)
class RetentionPreview:
    cutoff_at: datetime
    listings: int
    snapshots: int


@dataclass(frozen=True, slots=True)
class RetentionResult:
    cutoff_at: datetime
    completed_at: datetime
    listings_redacted: int
    snapshots_redacted: int


class SourceRetentionService:
    """Redact source text and URLs while preserving derived facts and price history."""

    def __init__(
        self,
        connection: sqlite3.Connection,
        *,
        enabled: bool,
        source_evidence_days: int,
    ) -> None:
        if not 1 <= source_evidence_days <= 3_650:
            raise ValueError("Source evidence retention must be between 1 and 3650 days")
        self._connection = connection
        self.enabled = enabled
        self.source_evidence_days = source_evidence_days

    def preview(self, *, now: datetime | None = None) -> RetentionPreview:
        current = _utc(now)
        cutoff = current - timedelta(days=self.source_evidence_days)
        cutoff_text = cutoff.isoformat(timespec="seconds")
        try:
            row = self._connection.execute(
                """
                SELECT
                    COUNT(DISTINCT advertisement.listing_id),
                    COUNT(snapshot.id)
                FROM advertisements AS advertisement
                LEFT JOIN listing_snapshots AS snapshot
                    ON snapshot.listing_id = advertisement.listing_id
                   AND snapshot.source_redacted_at IS NULL
                WHERE advertisement.last_seen_at < ?
                  AND advertisement.source_redacted_at IS NULL
                """,
                (cutoff_text,),
            ).fetchone()
        except sqlite3.Error as error:
            raise PersistenceError("Unable to inspect expired source evidence") from error
        if row is None:
            raise PersistenceError("Unable to inspect expired source evidence")
        return RetentionPreview(cutoff, int(row[0]), int(row[1]))

    def redact_expired(self, *, now: datetime | None = None) -> RetentionResult:
        if not self.enabled:
            raise ConfigurationError(
                "Очистка отключена до письменного подтверждения срока хранения от OLX"
            )
        current = _utc(now)
        preview = self.preview(now=current)
        cutoff_text = preview.cutoff_at.isoformat(timespec="seconds")
        completed_text = current.isoformat(timespec="seconds")
        try:
            with self._connection:
                snapshot_cursor = self._connection.execute(
                    """
                    UPDATE listing_snapshots
                    SET title = ?, description = NULL, photo_urls_json = '[]',
                        source_redacted_at = ?
                    WHERE source_redacted_at IS NULL
                      AND listing_id IN (
                          SELECT listing_id FROM advertisements
                          WHERE last_seen_at < ? AND source_redacted_at IS NULL
                      )
                    """,
                    (_REDACTED_TITLE, completed_text, cutoff_text),
                )
                listing_cursor = self._connection.execute(
                    """
                    UPDATE advertisements
                    SET source_url = 'redacted://olx/' || listing_id,
                        title = ?, description = NULL, source_redacted_at = ?
                    WHERE last_seen_at < ? AND source_redacted_at IS NULL
                    """,
                    (_REDACTED_TITLE, completed_text, cutoff_text),
                )
                listings = max(0, listing_cursor.rowcount)
                snapshots = max(0, snapshot_cursor.rowcount)
                self._connection.execute(
                    """
                    INSERT INTO source_retention_runs (
                        cutoff_at, completed_at, listings_redacted, snapshots_redacted
                    ) VALUES (?, ?, ?, ?)
                    """,
                    (cutoff_text, completed_text, listings, snapshots),
                )
        except sqlite3.Error as error:
            raise PersistenceError("Unable to redact expired source evidence") from error
        return RetentionResult(preview.cutoff_at, current, listings, snapshots)


def _utc(value: datetime | None) -> datetime:
    current = value or datetime.now(UTC)
    if current.tzinfo is None:
        raise ValueError("Retention timestamp must include a timezone")
    return current.astimezone(UTC)

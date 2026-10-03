"""Durable SQLite queue for per-snapshot listing analysis."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.listings import ListingDetails
from ai_laptop_hunter.infrastructure.repositories.private_scope import CURRENT_SELLER_ALLOWED_SQL

_MAX_ERROR_LENGTH = 1000


@dataclass(frozen=True, slots=True)
class AnalysisJob:
    id: int
    snapshot_id: int
    attempt_count: int
    listing: ListingDetails


@dataclass(frozen=True, slots=True)
class AnalysisQueueDiagnostics:
    retrying_count: int
    failed_count: int
    next_retry_at: datetime | None
    last_error: str | None


class SQLiteAnalysisJobRepository:
    """Claim and settle analysis work through explicit durable state transitions."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def recover_interrupted(self, recovered_at: datetime) -> int:
        """Return jobs left running by an interrupted process to the pending queue."""
        timestamp = _storage_timestamp(recovered_at)
        try:
            with self._connection:
                cursor = self._connection.execute(
                    """
                    UPDATE analysis_jobs
                    SET status = 'pending', available_at = ?, started_at = NULL,
                        last_error = 'Previous analysis process was interrupted'
                    WHERE status = 'running'
                    """,
                    (timestamp,),
                )
                return cursor.rowcount
        except sqlite3.Error as error:
            raise PersistenceError("Unable to recover interrupted analysis jobs") from error

    def claim_next(self, claimed_at: datetime) -> AnalysisJob | None:
        """Claim one due eligible snapshot, leaving all other work untouched."""
        timestamp = _storage_timestamp(claimed_at)
        try:
            with self._connection:
                self._mark_newly_ineligible(timestamp)
                row = self._connection.execute(
                    f"""
                    SELECT jobs.id, jobs.snapshot_id, jobs.attempt_count,
                           snapshots.listing_id, a.source_url,
                           snapshots.title, snapshots.description,
                           snapshots.published_at_text, snapshots.photo_urls_json
                    FROM analysis_jobs AS jobs
                    JOIN listing_snapshots AS snapshots ON snapshots.id = jobs.snapshot_id
                    JOIN advertisements AS a ON a.listing_id = jobs.listing_id
                    LEFT JOIN market_summaries AS m ON m.listing_id = a.listing_id
                    LEFT JOIN sellers AS s ON s.internal_id = a.seller_id
                    WHERE jobs.status = 'pending'
                      AND jobs.available_at <= ?
                      AND {CURRENT_SELLER_ALLOWED_SQL}
                    ORDER BY jobs.available_at, jobs.id
                    LIMIT 1
                    """,
                    (timestamp,),
                ).fetchone()
                if row is None:
                    return None
                cursor = self._connection.execute(
                    """
                    UPDATE analysis_jobs
                    SET status = 'running', attempt_count = attempt_count + 1,
                        started_at = ?, completed_at = NULL, last_error = NULL
                    WHERE id = ? AND status = 'pending'
                    """,
                    (timestamp, int(row[0])),
                )
                if cursor.rowcount != 1:
                    raise PersistenceError("Analysis job could not be claimed")
                return _job_from_row(row)
        except (json.JSONDecodeError, sqlite3.Error, TypeError, ValueError) as error:
            raise PersistenceError("Unable to claim the next analysis job") from error

    def complete(self, job_id: int, analysis_run_id: int, completed_at: datetime) -> None:
        timestamp = _storage_timestamp(completed_at)
        try:
            with self._connection:
                cursor = self._connection.execute(
                    """
                    UPDATE analysis_jobs
                    SET status = 'succeeded', completed_at = ?, analysis_run_id = ?,
                        last_error = NULL
                    WHERE id = ? AND status = 'running'
                    """,
                    (timestamp, analysis_run_id, job_id),
                )
                if cursor.rowcount != 1:
                    raise PersistenceError("Analysis job is not running")
        except sqlite3.Error as error:
            raise PersistenceError("Unable to complete the analysis job") from error

    def release(self, job_id: int, released_at: datetime) -> None:
        """Return cooperatively cancelled work to the durable queue without using an attempt."""
        timestamp = _storage_timestamp(released_at)
        try:
            with self._connection:
                cursor = self._connection.execute(
                    """
                    UPDATE analysis_jobs
                    SET status = 'pending', available_at = ?, started_at = NULL,
                        attempt_count = MAX(0, attempt_count - 1),
                        last_error = 'Analysis paused or cancelled'
                    WHERE id = ? AND status = 'running'
                    """,
                    (timestamp, job_id),
                )
                if cursor.rowcount != 1:
                    raise PersistenceError("Analysis job is not running")
        except sqlite3.Error as error:
            raise PersistenceError("Unable to release the analysis job") from error

    def fail(
        self,
        job_id: int,
        failure: Exception,
        failed_at: datetime,
        *,
        max_attempts: int,
        retry_delay: timedelta,
    ) -> str:
        """Retry a bounded number of times, then retain a terminal failed job."""
        if max_attempts <= 0 or retry_delay.total_seconds() <= 0:
            raise ValueError("Analysis retry policy is invalid")
        timestamp = _storage_timestamp(failed_at)
        retry_at = _storage_timestamp(failed_at + retry_delay)
        error_text = _safe_error(failure)
        try:
            with self._connection:
                row = self._connection.execute(
                    "SELECT attempt_count FROM analysis_jobs WHERE id = ? AND status = 'running'",
                    (job_id,),
                ).fetchone()
                if row is None:
                    raise PersistenceError("Analysis job is not running")
                status = "failed" if int(row[0]) >= max_attempts else "pending"
                cursor = self._connection.execute(
                    """
                    UPDATE analysis_jobs
                    SET status = ?, available_at = ?, completed_at = ?, last_error = ?
                    WHERE id = ? AND status = 'running'
                    """,
                    (
                        status,
                        retry_at,
                        timestamp if status == "failed" else None,
                        error_text,
                        job_id,
                    ),
                )
                if cursor.rowcount != 1:
                    raise PersistenceError("Analysis job failure could not be recorded")
                return status
        except sqlite3.Error as error:
            raise PersistenceError("Unable to record the analysis job failure") from error

    def next_available_at(self) -> datetime | None:
        """Return the next retry deadline so the worker can sleep without polling."""
        try:
            row = self._connection.execute(
                "SELECT MIN(available_at) FROM analysis_jobs WHERE status = 'pending'"
            ).fetchone()
        except sqlite3.Error as error:
            raise PersistenceError("Unable to inspect pending analysis jobs") from error
        if row is None or row[0] is None:
            return None
        try:
            value = datetime.fromisoformat(str(row[0]))
        except ValueError as error:
            raise PersistenceError("Analysis job has an invalid retry timestamp") from error
        if value.tzinfo is None:
            raise PersistenceError("Analysis job retry timestamp has no timezone")
        return value.astimezone(UTC)

    def diagnostics(self) -> AnalysisQueueDiagnostics:
        """Project retained errors without changing queue or retry semantics."""
        try:
            row = self._connection.execute(
                """
                SELECT
                    COUNT(CASE WHEN status = 'pending' AND attempt_count > 0 THEN 1 END),
                    COUNT(CASE WHEN status = 'failed' THEN 1 END),
                    MIN(CASE WHEN status = 'pending' AND attempt_count > 0
                        THEN available_at END),
                    (SELECT last_error FROM analysis_jobs
                     WHERE status IN ('pending', 'failed') AND last_error IS NOT NULL
                     ORDER BY COALESCE(started_at, created_at) DESC, id DESC LIMIT 1)
                FROM analysis_jobs
                """
            ).fetchone()
        except sqlite3.Error as error:
            raise PersistenceError("Unable to inspect analysis retry evidence") from error
        if row is None:
            raise PersistenceError("Unable to inspect analysis retry evidence")
        try:
            retry_at = None if row[2] is None else datetime.fromisoformat(str(row[2]))
        except ValueError as error:
            raise PersistenceError("Analysis job has an invalid retry timestamp") from error
        if retry_at is not None:
            if retry_at.tzinfo is None:
                raise PersistenceError("Analysis job retry timestamp has no timezone")
            retry_at = retry_at.astimezone(UTC)
        return AnalysisQueueDiagnostics(
            int(row[0]), int(row[1]), retry_at, None if row[3] is None else str(row[3])
        )

    def _mark_newly_ineligible(self, completed_at: str) -> None:
        self._connection.execute(
            f"""
            UPDATE analysis_jobs
            SET status = 'ineligible', completed_at = ?,
                last_error = 'Listing became seller-ineligible before analysis'
            WHERE status = 'pending'
              AND listing_id IN (
                  SELECT a.listing_id FROM advertisements AS a
                  LEFT JOIN market_summaries AS m ON m.listing_id = a.listing_id
                  LEFT JOIN sellers AS s ON s.internal_id = a.seller_id
                  WHERE NOT ({CURRENT_SELLER_ALLOWED_SQL})
              )
            """,
            (completed_at,),
        )


def _job_from_row(row: tuple[object, ...]) -> AnalysisJob:
    raw_urls = json.loads(str(row[8]))
    if not isinstance(raw_urls, list) or not all(isinstance(url, str) for url in raw_urls):
        raise ValueError("Snapshot photo URLs are invalid")
    return AnalysisJob(
        id=_integer(row[0], "job id"),
        snapshot_id=_integer(row[1], "snapshot id"),
        attempt_count=_integer(row[2], "attempt count") + 1,
        listing=ListingDetails(
            source_id=str(row[3]),
            source_url=str(row[4]),
            title=str(row[5]),
            price_text=None,
            description=None if row[6] is None else str(row[6]),
            published_at_text=None if row[7] is None else str(row[7]),
            photo_urls=tuple(raw_urls),
        ),
    )


def _storage_timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("Analysis job timestamp must include a timezone")
    return value.astimezone(UTC).isoformat(timespec="seconds")


def _safe_error(failure: Exception) -> str:
    text = " ".join(str(failure).split()) or type(failure).__name__
    return text[:_MAX_ERROR_LENGTH]


def _integer(value: object, field: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"Analysis job {field} is invalid")
    return value

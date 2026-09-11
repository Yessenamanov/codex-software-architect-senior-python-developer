"""Append-only user labels used to calibrate the future rating policy."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from ai_laptop_hunter.domain.errors import PersistenceError


class ListingLabel(StrEnum):
    HOT = "hot"
    POTENTIAL = "potential"
    ORDINARY = "ordinary"
    BAD = "bad"


class LabelReason(StrEnum):
    PRICE = "price"
    HARDWARE = "hardware"
    CONDITION = "condition"
    LIQUIDITY = "liquidity"
    SELLER = "seller"
    OTHER = "other"


@dataclass(frozen=True, slots=True)
class RatingFeedbackItem:
    listing_id: str
    source_url: str
    title: str
    current_price_minor: int | None
    currency_code: str | None
    location_text: str | None
    system_rating: int | None
    last_seen_at: str
    label: ListingLabel | None
    reason: LabelReason | None
    notes: str | None


@dataclass(frozen=True, slots=True)
class RatingFeedbackProgress:
    eligible_total: int
    labelled_total: int
    hot: int
    potential: int
    ordinary: int
    bad: int


class SQLiteRatingFeedbackRepository:
    """Persist each user decision and expose the latest label per eligible listing."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def list_candidates(self) -> list[RatingFeedbackItem]:
        rows = self._connection.execute(
            """
            WITH latest AS (
                SELECT event.*
                FROM listing_label_events AS event
                WHERE event.id = (
                    SELECT MAX(candidate.id)
                    FROM listing_label_events AS candidate
                    WHERE candidate.listing_id = event.listing_id
                )
            )
            SELECT advertisement.listing_id, advertisement.source_url,
                   advertisement.title, advertisement.current_price_minor,
                   advertisement.currency_code, advertisement.location_text,
                   advertisement.rating, advertisement.last_seen_at,
                   latest.label, latest.reason_code, latest.notes
            FROM advertisements AS advertisement
            LEFT JOIN latest ON latest.listing_id = advertisement.listing_id
            WHERE advertisement.eligibility_status IN ('eligible', 'unknown_seller')
            ORDER BY
                CASE WHEN latest.label IS NULL THEN 0 ELSE 1 END,
                advertisement.last_seen_at DESC,
                advertisement.listing_id DESC
            """
        ).fetchall()
        return [_feedback_item(row) for row in rows]

    def progress(self) -> RatingFeedbackProgress:
        row = self._connection.execute(
            """
            WITH eligible AS (
                SELECT listing_id
                FROM advertisements
                WHERE eligibility_status IN ('eligible', 'unknown_seller')
            ),
            latest AS (
                SELECT event.listing_id, event.label
                FROM listing_label_events AS event
                JOIN eligible ON eligible.listing_id = event.listing_id
                WHERE event.id = (
                    SELECT MAX(candidate.id)
                    FROM listing_label_events AS candidate
                    WHERE candidate.listing_id = event.listing_id
                )
            )
            SELECT
                (SELECT COUNT(*) FROM eligible),
                COUNT(*),
                COALESCE(SUM(label = 'hot'), 0),
                COALESCE(SUM(label = 'potential'), 0),
                COALESCE(SUM(label = 'ordinary'), 0),
                COALESCE(SUM(label = 'bad'), 0)
            FROM latest
            """
        ).fetchone()
        if row is None:
            raise PersistenceError("Unable to read rating feedback progress")
        return RatingFeedbackProgress(*(int(value) for value in row))

    def record(
        self,
        listing_id: str,
        label: ListingLabel,
        reason: LabelReason,
        notes: str | None = None,
        *,
        labelled_at: datetime | None = None,
    ) -> None:
        normalized_notes = notes.strip() if notes is not None else ""
        if len(normalized_notes) > 1_000:
            raise ValueError("Notes must not exceed 1000 characters")
        timestamp = (labelled_at or datetime.now(UTC)).astimezone(UTC).isoformat(timespec="seconds")
        try:
            with self._connection:
                eligible = self._connection.execute(
                    """
                    SELECT 1 FROM advertisements
                    WHERE listing_id = ?
                      AND eligibility_status IN ('eligible', 'unknown_seller')
                    """,
                    (listing_id,),
                ).fetchone()
                if eligible is None:
                    raise ValueError("Only seller-eligible listings can be labelled")
                self._connection.execute(
                    """
                    INSERT INTO listing_label_events (
                        listing_id, label, reason_code, notes, labelled_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        listing_id,
                        label.value,
                        reason.value,
                        normalized_notes or None,
                        timestamp,
                    ),
                )
        except sqlite3.Error as error:
            raise PersistenceError("Unable to save rating feedback") from error


def _feedback_item(row: tuple[object, ...]) -> RatingFeedbackItem:
    return RatingFeedbackItem(
        listing_id=str(row[0]),
        source_url=str(row[1]),
        title=str(row[2]),
        current_price_minor=_optional_int(row[3]),
        currency_code=None if row[4] is None else str(row[4]),
        location_text=None if row[5] is None else str(row[5]),
        system_rating=_optional_int(row[6]),
        last_seen_at=str(row[7]),
        label=None if row[8] is None else ListingLabel(str(row[8])),
        reason=None if row[9] is None else LabelReason(str(row[9])),
        notes=None if row[10] is None else str(row[10]),
    )


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int):
        raise PersistenceError("SQLite returned a non-integer rating feedback value")
    return value

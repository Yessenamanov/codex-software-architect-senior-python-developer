"""Transactional SQLite persistence for current listings and their history."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.observations import ListingObservation, ObservationResult


@dataclass(frozen=True, slots=True)
class ListingListItem:
    listing_id: str
    source_url: str
    title: str
    current_price_minor: int | None
    currency_code: str | None
    location_text: str | None
    rating: int | None
    eligibility_status: str
    eligibility_reason: str | None
    last_seen_at: str
    manufacturer: str | None
    model: str | None
    cpu: str | None


@dataclass(frozen=True, slots=True)
class PriceHistoryItem:
    listing_id: str
    source_url: str
    title: str
    observed_at: str
    previous_price_minor: int
    new_price_minor: int
    currency_code: str
    change_percent: float


@dataclass(frozen=True, slots=True)
class CollectionFingerprint:
    source_url: str
    title: str
    current_price_minor: int | None
    location_text: str | None


class SQLiteListingRepository:
    """Maintains one current projection and append-only evidence per listing."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def record_observation(self, observation: ListingObservation) -> ObservationResult:
        """Atomically persist an observation, snapshot, and possible price change."""
        try:
            with self._connection:
                result = self._record_observation(observation)
        except sqlite3.Error as error:
            raise PersistenceError("Unable to persist listing observation") from error
        return result

    def record_observations(
        self, observations: Sequence[ListingObservation]
    ) -> tuple[ObservationResult, ...]:
        """Persist a bounded batch atomically for imports and large recovery runs."""
        if not observations:
            return ()
        try:
            with self._connection:
                return tuple(self._record_observation(item) for item in observations)
        except sqlite3.Error as error:
            raise PersistenceError("Unable to persist listing observation batch") from error

    def _record_observation(self, observation: ListingObservation) -> ObservationResult:
        observed_at = _storage_timestamp(observation.observed_at)
        content_hash = _content_hash(observation)
        existing_price = self._current_price(observation.listing_id)
        is_new_listing = existing_price is None and not self._listing_exists(observation.listing_id)
        self._upsert_current_listing(observation, observed_at)
        snapshot_id, created_snapshot = self._create_snapshot(
            observation, observed_at, content_hash
        )
        if created_snapshot:
            self._enqueue_analysis(snapshot_id, observation.listing_id, observed_at)
        price_changed = created_snapshot and self._record_price_change(
            observation, existing_price, observed_at
        )
        return ObservationResult(
            listing_id=observation.listing_id,
            is_new_listing=is_new_listing,
            created_snapshot=created_snapshot,
            price_changed=price_changed,
            snapshot_id=snapshot_id,
        )

    def find_collection_fingerprint(self, listing_id: str) -> CollectionFingerprint | None:
        """Return search-card fields used to avoid unchanged detail-page visits."""
        row = self._connection.execute(
            """
            SELECT source_url, title, current_price_minor, location_text
            FROM advertisements WHERE listing_id = ?
            """,
            (listing_id,),
        ).fetchone()
        if row is None:
            return None
        return CollectionFingerprint(
            source_url=str(row[0]),
            title=str(row[1]),
            current_price_minor=None if row[2] is None else int(row[2]),
            location_text=None if row[3] is None else str(row[3]),
        )

    def list_current(self, filter_name: str = "eligible") -> list[ListingListItem]:
        """Return listing projections, separating eligible and filtered entries."""
        where = {
            "all": "",
            "eligible": "WHERE eligibility_status IN ('eligible', 'unknown_seller')",
            "filtered": "WHERE eligibility_status IN ('filtered_blacklist', 'filtered_commercial')",
        }.get(filter_name)
        if where is None:
            raise ValueError(f"Unknown listing filter: {filter_name}")
        rows = self._connection.execute(
            f"""
            SELECT listing_id, source_url, title, current_price_minor, currency_code, location_text,
                   rating, eligibility_status, eligibility_reason, last_seen_at,
                   manufacturer, model, cpu
            FROM advertisements {where} ORDER BY last_seen_at DESC, listing_id DESC
            """
        ).fetchall()
        return [_listing_item(row) for row in rows]

    def list_opportunities(self, minimum_rating: int, maximum_rating: int) -> list[ListingListItem]:
        """Return active, seller-eligible listings in one explicit rating band."""
        if not 0 <= minimum_rating <= maximum_rating <= 100:
            raise ValueError("Rating band must be within 0..100")
        rows = self._connection.execute(
            """
            SELECT listing_id, source_url, title, current_price_minor, currency_code,
                   location_text, rating, eligibility_status, eligibility_reason, last_seen_at,
                   manufacturer, model, cpu
            FROM advertisements
            WHERE status = 'active'
              AND eligibility_status IN ('eligible', 'unknown_seller')
              AND rating BETWEEN ? AND ?
            ORDER BY rating DESC, last_seen_at DESC, current_price_minor ASC
            """,
            (minimum_rating, maximum_rating),
        ).fetchall()
        return [_listing_item(row) for row in rows]

    def list_price_history(self) -> list[PriceHistoryItem]:
        """Return immutable price changes with enough context to open the listing."""
        rows = self._connection.execute(
            """
            SELECT h.listing_id, a.source_url, a.title, h.observed_at,
                   h.previous_price_minor, h.new_price_minor,
                   h.currency_code, h.change_percent
            FROM price_history h
            JOIN advertisements a ON a.listing_id = h.listing_id
            ORDER BY h.observed_at DESC, h.id DESC
            """
        ).fetchall()
        return [
            PriceHistoryItem(
                listing_id=str(row[0]),
                source_url=str(row[1]),
                title=str(row[2]),
                observed_at=str(row[3]),
                previous_price_minor=int(row[4]),
                new_price_minor=int(row[5]),
                currency_code=str(row[6]),
                change_percent=float(row[7]),
            )
            for row in rows
        ]

    def _listing_exists(self, listing_id: str) -> bool:
        row = self._connection.execute(
            "SELECT 1 FROM advertisements WHERE listing_id = ?", (listing_id,)
        ).fetchone()
        return row is not None

    def _current_price(self, listing_id: str) -> int | None:
        row = self._connection.execute(
            "SELECT current_price_minor FROM advertisements WHERE listing_id = ?", (listing_id,)
        ).fetchone()
        return None if row is None else row[0]

    def _upsert_current_listing(self, observation: ListingObservation, observed_at: str) -> None:
        self._connection.execute(
            """
            INSERT INTO advertisements (
                listing_id, source_url, title, description, current_price_minor, currency_code,
                location_text, published_at_text, first_seen_at, last_seen_at, status,
                photo_count, eligibility_status, eligibility_reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)
            ON CONFLICT(listing_id) DO UPDATE SET
                source_url = excluded.source_url,
                title = excluded.title,
                description = excluded.description,
                current_price_minor = excluded.current_price_minor,
                currency_code = excluded.currency_code,
                location_text = excluded.location_text,
                published_at_text = excluded.published_at_text,
                last_seen_at = excluded.last_seen_at,
                status = 'active',
                source_redacted_at = NULL,
                photo_count = excluded.photo_count,
                eligibility_status = CASE
                    WHEN advertisements.seller_id IS NOT NULL
                      OR advertisements.eligibility_status IN (
                          'filtered_blacklist', 'filtered_commercial'
                      )
                    THEN advertisements.eligibility_status
                    ELSE excluded.eligibility_status
                END,
                eligibility_reason = CASE
                    WHEN advertisements.seller_id IS NOT NULL
                      OR advertisements.eligibility_status IN (
                          'filtered_blacklist', 'filtered_commercial'
                      )
                    THEN advertisements.eligibility_reason
                    ELSE excluded.eligibility_reason
                END
            """,
            (
                observation.listing_id,
                observation.source_url,
                observation.title,
                observation.description,
                observation.price_minor,
                observation.currency_code,
                observation.location_text,
                observation.published_at_text,
                observed_at,
                observed_at,
                len(observation.photo_urls),
                observation.eligibility_status.value,
                observation.eligibility_reason,
            ),
        )

    def _create_snapshot(
        self, observation: ListingObservation, observed_at: str, content_hash: str
    ) -> tuple[int, bool]:
        cursor = self._connection.execute(
            """
            INSERT OR IGNORE INTO listing_snapshots (
                listing_id, observed_at, content_hash, title, description, price_minor,
                currency_code, published_at_text, photo_urls_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                observation.listing_id,
                observed_at,
                content_hash,
                observation.title,
                observation.description,
                observation.price_minor,
                observation.currency_code,
                observation.published_at_text,
                json.dumps(observation.photo_urls, ensure_ascii=False, separators=(",", ":")),
            ),
        )
        if cursor.rowcount == 1:
            if cursor.lastrowid is None:
                raise PersistenceError("SQLite did not return the created snapshot identifier")
            return cursor.lastrowid, True
        row = self._connection.execute(
            """
            SELECT id FROM listing_snapshots
            WHERE listing_id = ? AND content_hash = ?
            """,
            (observation.listing_id, content_hash),
        ).fetchone()
        if row is None:
            raise PersistenceError("Snapshot insert did not produce a durable record")
        snapshot_id = int(row[0])
        redacted = self._connection.execute(
            "SELECT source_redacted_at FROM listing_snapshots WHERE id = ?",
            (snapshot_id,),
        ).fetchone()
        if redacted is not None and redacted[0] is not None:
            self._connection.execute(
                """
                UPDATE listing_snapshots
                SET title = ?, description = ?, price_minor = ?, currency_code = ?,
                    published_at_text = ?, photo_urls_json = ?, source_redacted_at = NULL
                WHERE id = ?
                """,
                (
                    observation.title,
                    observation.description,
                    observation.price_minor,
                    observation.currency_code,
                    observation.published_at_text,
                    json.dumps(observation.photo_urls, ensure_ascii=False, separators=(",", ":")),
                    snapshot_id,
                ),
            )
        return snapshot_id, False

    def _enqueue_analysis(self, snapshot_id: int, listing_id: str, queued_at: str) -> None:
        self._connection.execute(
            """
            INSERT INTO analysis_jobs (
                listing_id, snapshot_id, status, available_at, created_at
            )
            SELECT listing_id, ?,
                   CASE
                       WHEN eligibility_status IN ('eligible', 'unknown_seller')
                       THEN 'pending'
                       ELSE 'ineligible'
                   END,
                   ?, ?
            FROM advertisements
            WHERE listing_id = ?
            """,
            (snapshot_id, queued_at, queued_at, listing_id),
        )

    def _record_price_change(
        self, observation: ListingObservation, previous_price: int | None, observed_at: str
    ) -> bool:
        if (
            previous_price is None
            or observation.price_minor is None
            or previous_price == observation.price_minor
            or observation.currency_code is None
        ):
            return False
        change_percent = ((observation.price_minor - previous_price) / previous_price) * 100
        self._connection.execute(
            """
            INSERT INTO price_history (
                listing_id, observed_at, previous_price_minor, new_price_minor, currency_code,
                change_percent
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                observation.listing_id,
                observed_at,
                previous_price,
                observation.price_minor,
                observation.currency_code,
                change_percent,
            ),
        )
        return True


def _storage_timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("Observation timestamp must include a timezone")
    return value.astimezone(UTC).isoformat(timespec="seconds")


def _listing_item(row: tuple[object, ...]) -> ListingListItem:
    return ListingListItem(
        listing_id=str(row[0]),
        source_url=str(row[1]),
        title=str(row[2]),
        current_price_minor=_optional_int(row[3]),
        currency_code=None if row[4] is None else str(row[4]),
        location_text=None if row[5] is None else str(row[5]),
        rating=_optional_int(row[6]),
        eligibility_status=str(row[7]),
        eligibility_reason=None if row[8] is None else str(row[8]),
        last_seen_at=str(row[9]),
        manufacturer=None if row[10] is None else str(row[10]),
        model=None if row[11] is None else str(row[11]),
        cpu=None if row[12] is None else str(row[12]),
    )


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int):
        raise PersistenceError("SQLite returned a non-integer listing value")
    return value


def _content_hash(observation: ListingObservation) -> str:
    payload = {
        "title": observation.title,
        "description": observation.description,
        "price_minor": observation.price_minor,
        "currency_code": observation.currency_code,
        "published_at_text": observation.published_at_text,
        "photo_urls": observation.photo_urls,
    }
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

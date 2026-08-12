"""Transactional SQLite persistence for current listings and their history."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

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


class SQLiteListingRepository:
    """Maintains one current projection and append-only evidence per listing."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def record_observation(self, observation: ListingObservation) -> ObservationResult:
        """Atomically persist an observation, snapshot, and possible price change."""
        observed_at = _storage_timestamp(observation.observed_at)
        content_hash = _content_hash(observation)
        try:
            with self._connection:
                existing_price = self._current_price(observation.listing_id)
                is_new_listing = existing_price is None and not self._listing_exists(observation.listing_id)
                self._upsert_current_listing(observation, observed_at)
                _, created_snapshot = self._create_snapshot(
                    observation, observed_at, content_hash
                )
                price_changed = created_snapshot and self._record_price_change(
                    observation, existing_price, observed_at
                )
        except sqlite3.Error as error:
            raise PersistenceError("Unable to persist listing observation") from error
        return ObservationResult(
            listing_id=observation.listing_id,
            is_new_listing=is_new_listing,
            created_snapshot=created_snapshot,
            price_changed=price_changed,
        )

    def list_current(self, filter_name: str = "eligible") -> list[ListingListItem]:
        """Return current listing projections; eligibility prevents filtered entries posing as deals."""
        where = {
            "all": "",
            "eligible": "WHERE eligibility_status = 'eligible'",
            "filtered": "WHERE eligibility_status IN ('filtered_blacklist', 'filtered_commercial')",
        }.get(filter_name)
        if where is None:
            raise ValueError(f"Unknown listing filter: {filter_name}")
        rows = self._connection.execute(
            f"""
            SELECT listing_id, source_url, title, current_price_minor, currency_code, location_text,
                   rating, eligibility_status, eligibility_reason, last_seen_at
            FROM advertisements {where} ORDER BY last_seen_at DESC, listing_id DESC
            """
        ).fetchall()
        return [
            ListingListItem(
                listing_id=str(row[0]), source_url=str(row[1]), title=str(row[2]), current_price_minor=row[3],
                currency_code=row[4], location_text=row[5], rating=row[6], eligibility_status=str(row[7]),
                eligibility_reason=row[8], last_seen_at=str(row[9]),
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
                location_text, published_at_text, first_seen_at, last_seen_at, status, photo_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)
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
                photo_count = excluded.photo_count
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
            return int(cursor.lastrowid), True
        row = self._connection.execute(
            """
            SELECT id FROM listing_snapshots
            WHERE listing_id = ? AND content_hash = ?
            """,
            (observation.listing_id, content_hash),
        ).fetchone()
        if row is None:
            raise PersistenceError("Snapshot insert did not produce a durable record")
        return int(row[0]), False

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
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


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

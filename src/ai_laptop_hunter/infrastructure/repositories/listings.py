"""Transactional SQLite persistence with bounded paging for listing views."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.geography import normalize_city
from ai_laptop_hunter.domain.observations import ListingObservation, ObservationResult
from ai_laptop_hunter.infrastructure.repositories.evaluation_currentness import (
    CURRENT_EVALUATION_SQL,
    CURRENT_SOURCE_JOINS,
    register_currentness_function,
)
from ai_laptop_hunter.infrastructure.repositories.private_scope import (
    CURRENT_SELLER_ALLOWED_SQL,
)

_MAX_PAGE_SIZE = 500

_CURRENT_LISTING_FROM = f"""
    FROM advertisements AS a
    LEFT JOIN market_summaries AS m ON m.listing_id = a.listing_id
    {CURRENT_SOURCE_JOINS}
    LEFT JOIN deal_evaluations AS e
     ON e.listing_id = a.listing_id
      AND e.id = (SELECT MAX(id) FROM deal_evaluations WHERE listing_id = a.listing_id)
     AND m.source_scope = 'private_verified' AND json_extract(e.provenance_json,
          '$.evaluation_evidence.candidate.source_scope') = 'private_verified'
     AND e.eligible = 1 AND {CURRENT_SELLER_ALLOWED_SQL}
     AND {CURRENT_EVALUATION_SQL}
"""
_CITY = "NULLIF(hunter_city(COALESCE(NULLIF(m.city_key, ''), a.location_text)), '')"


@dataclass(frozen=True, slots=True)
class ListingFilters:
    query: str = ""
    city: str | None = None
    observed_period: str = "all"
    minimum_price: int | None = None
    maximum_price: int | None = None
    system_band: str = "all"

    def __post_init__(self) -> None:
        for value in (self.minimum_price, self.maximum_price):
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError("Price must be a non-negative integer")
        if (self.minimum_price is not None and self.maximum_price is not None
                and self.minimum_price > self.maximum_price):
            raise ValueError("Minimum price must not exceed maximum price")
        if self.observed_period not in {"all", "today", "24h", "7d", "30d"}:
            raise ValueError("Unknown observed period")
        if self.system_band not in {"all", "hot", "potential", "ordinary", "bad", "none"}:
            raise ValueError("Unknown system band")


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
    system_band: str | None = None
    seller_display_name: str | None = None
    status: str | None = None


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
    """Maintain durable listing evidence and bounded deterministic read projections."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        register_currentness_function(connection)
        connection.create_function("hunter_casefold", 1, str.casefold, deterministic=True)
        connection.create_function("hunter_city", 1, normalize_city, deterministic=True)

    def record_observation(self, observation: ListingObservation) -> ObservationResult:
        try:
            with self._connection:
                result = self._record_observation(observation)
        except sqlite3.Error as error:
            raise PersistenceError("Unable to persist listing observation") from error
        return result

    def detail_refresh_due(self, listing_id: str, cutoff: datetime) -> bool:
        row = self._connection.execute(
            "SELECT current_snapshot_id, last_seen_at FROM advertisements WHERE listing_id = ?",
            (listing_id,),
        ).fetchone()
        return row is None or row[0] is None or datetime.fromisoformat(str(row[1])) <= cutoff

    def set_seller_display_name(self, listing_id: str, display_name: str | None) -> None:
        # Display text is optional source metadata; never use it to establish identity.
        with self._connection:
            self._connection.execute(
                "UPDATE advertisements SET seller_display_name = ? WHERE listing_id = ?",
                (display_name, listing_id),
            )

    def record_observations(
        self, observations: Sequence[ListingObservation]
    ) -> tuple[ObservationResult, ...]:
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
        self._connection.execute(
            "UPDATE advertisements SET current_snapshot_id = ? WHERE listing_id = ?",
            (snapshot_id, observation.listing_id),
        )
        if created_snapshot:
            self._enqueue_analysis(snapshot_id, observation.listing_id, observed_at)
        price_changed = created_snapshot and self._record_price_change(
            observation, existing_price, observed_at
        )
        self._connection.execute(
            """DELETE FROM listing_archives
               WHERE listing_id = ?
                 AND EXISTS (
                     SELECT 1 FROM advertisements
                     WHERE listing_id = ? AND status = 'active'
                 )""",
            (observation.listing_id, observation.listing_id),
        )
        return ObservationResult(
            listing_id=observation.listing_id,
            is_new_listing=is_new_listing,
            created_snapshot=created_snapshot,
            price_changed=price_changed,
            snapshot_id=snapshot_id,
        )

    def find_collection_fingerprint(self, listing_id: str) -> CollectionFingerprint | None:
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

    def count_current(
        self, filter_name: str = "eligible", *, filters: ListingFilters | None = None,
        as_of: datetime | None = None,
    ) -> int:
        where, args = _current_listing_filter(filter_name, filters or ListingFilters(), as_of)
        row = self._connection.execute(
            f"SELECT COUNT(*) {_CURRENT_LISTING_FROM} {where}", args
        ).fetchone()
        return _count(row)

    def count_archive_candidates(self, older_than: datetime | None = None) -> int:
        return len(self.archive_candidate_ids(older_than))

    def archive_candidate_ids(self, older_than: datetime | None = None) -> tuple[str, ...]:
        cutoff = None if older_than is None else _storage_timestamp(older_than)
        condition = "status IN ('removed', 'unknown')"
        args: tuple[str, ...] = ()
        if cutoff is not None:
            condition += " AND julianday(last_seen_at) <= julianday(?)"
            args = (cutoff,)
        rows = self._connection.execute(
            f"""SELECT a.listing_id FROM advertisements AS a
                WHERE {condition}
                  AND NOT EXISTS (SELECT 1 FROM listing_archives AS archive
                                  WHERE archive.listing_id = a.listing_id)
                ORDER BY a.last_seen_at, a.listing_id""",
            args,
        ).fetchall()
        return tuple(str(row[0]) for row in rows)

    def archive_selected_unavailable(
        self, listing_ids: Sequence[str], *, archived_at: datetime | None = None
    ) -> int:
        ids = _validated_listing_ids(listing_ids)
        if not ids:
            return 0
        timestamp = _storage_timestamp(archived_at or datetime.now(UTC))
        if self._connection.in_transaction:
            raise PersistenceError("Archiving requires an idle SQLite connection")
        placeholders = ", ".join("?" for _ in ids)
        try:
            with self._connection:
                self._connection.execute("BEGIN IMMEDIATE")
                eligible = self._connection.execute(
                    f"""SELECT listing_id FROM advertisements
                        WHERE listing_id IN ({placeholders}) AND status IN ('removed', 'unknown')
                          AND NOT EXISTS (SELECT 1 FROM listing_archives AS archive
                                          WHERE archive.listing_id = advertisements.listing_id)""",
                    ids,
                ).fetchall()
                self._connection.executemany(
                    "INSERT INTO listing_archives(listing_id, archived_at, reason) "
                    "VALUES (?, ?, 'selected')",
                    ((str(row[0]), timestamp) for row in eligible),
                )
        except sqlite3.Error as error:
            raise PersistenceError("Unable to archive unavailable listings") from error
        return len(eligible)

    def archive_unavailable_older_than(
        self, older_than: datetime, listing_ids: Sequence[str]
    ) -> int:
        cutoff = _storage_timestamp(older_than)
        timestamp = _storage_timestamp(datetime.now(UTC))
        ids = _validated_listing_ids(listing_ids, maximum=None)
        if not ids:
            return 0
        if self._connection.in_transaction:
            raise PersistenceError("Archiving requires an idle SQLite connection")
        archived = 0
        try:
            with self._connection:
                self._connection.execute("BEGIN IMMEDIATE")
                for start in range(0, len(ids), _MAX_PAGE_SIZE):
                    batch = ids[start:start + _MAX_PAGE_SIZE]
                    placeholders = ", ".join("?" for _ in batch)
                    eligible = self._connection.execute(
                        f"""SELECT a.listing_id FROM advertisements AS a
                           WHERE a.listing_id IN ({placeholders})
                             AND a.status IN ('removed', 'unknown')
                             AND julianday(a.last_seen_at) <= julianday(?)
                             AND NOT EXISTS (SELECT 1 FROM listing_archives AS archive
                                             WHERE archive.listing_id = a.listing_id)""",
                        (*batch, cutoff),
                    ).fetchall()
                    self._connection.executemany(
                        "INSERT INTO listing_archives(listing_id, archived_at, reason) "
                        "VALUES (?, ?, 'age_threshold')",
                        ((str(row[0]), timestamp) for row in eligible),
                    )
                    archived += len(eligible)
        except sqlite3.Error as error:
            raise PersistenceError("Unable to archive unavailable listings") from error
        return archived

    def restore_archived(self, listing_ids: Sequence[str]) -> int:
        ids = _validated_listing_ids(listing_ids)
        if not ids:
            return 0
        if self._connection.in_transaction:
            raise PersistenceError("Restoring requires an idle SQLite connection")
        placeholders = ", ".join("?" for _ in ids)
        try:
            with self._connection:
                self._connection.execute("BEGIN IMMEDIATE")
                cursor = self._connection.execute(
                    f"DELETE FROM listing_archives WHERE listing_id IN ({placeholders})", ids
                )
        except sqlite3.Error as error:
            raise PersistenceError("Unable to restore archived listings") from error
        return cursor.rowcount

    def available_cities(self) -> tuple[str, ...]:
        rows = self._connection.execute(
            f"""SELECT DISTINCT {_CITY} AS city FROM advertisements AS a
                LEFT JOIN market_summaries AS m ON m.listing_id = a.listing_id
                WHERE {_CITY} IS NOT NULL
                  AND NOT EXISTS (SELECT 1 FROM listing_archives AS archive
                                  WHERE archive.listing_id = a.listing_id)
                ORDER BY city"""
        )
        return tuple(str(row[0]) for row in rows)

    def page_current(
        self,
        filter_name: str = "eligible",
        *,
        limit: int = 100,
        offset: int = 0,
        filters: ListingFilters | None = None,
        as_of: datetime | None = None,
    ) -> list[ListingListItem]:
        _validate_page(limit, offset)
        where, args = _current_listing_filter(filter_name, filters or ListingFilters(), as_of)
        cursor = self._connection.execute(
            f"""
            SELECT a.listing_id, a.source_url, a.title, a.current_price_minor, a.currency_code,
                   {_CITY}, a.rating, a.eligibility_status, a.eligibility_reason, a.last_seen_at,
                   a.manufacturer, a.model, a.cpu, e.band, a.seller_display_name, a.status
            {_CURRENT_LISTING_FROM} {where}
            ORDER BY a.last_seen_at DESC, a.listing_id DESC
            LIMIT ? OFFSET ?
            """,
            (*args, limit, offset),
        )
        return [_listing_item(row) for row in cursor]

    def list_current(self, filter_name: str = "eligible") -> list[ListingListItem]:
        """Compatibility API; production UI uses page_current/count_current."""
        return _collect_pages(
            lambda *, limit, offset: self.page_current(
                filter_name, limit=limit, offset=offset
            )
        )

    def count_opportunities(
        self, minimum_rating: int, maximum_rating: int, query: str = ""
    ) -> int:
        _validate_rating_band(minimum_rating, maximum_rating)
        search_sql, search_args = _opportunity_search(query)
        row = self._connection.execute(
            f"""
            SELECT COUNT(*) FROM advertisements
            WHERE status = 'active'
              AND eligibility_status IN ('eligible', 'unknown_seller')
              AND NOT EXISTS (SELECT 1 FROM listing_archives AS archive
                              WHERE archive.listing_id = advertisements.listing_id)
              AND rating BETWEEN ? AND ? {search_sql}
            """,
            (minimum_rating, maximum_rating, *search_args),
        ).fetchone()
        return _count(row)

    def page_opportunities(
        self,
        minimum_rating: int,
        maximum_rating: int,
        query: str = "",
        *,
        limit: int = 100,
        offset: int = 0,
    ) -> list[ListingListItem]:
        _validate_rating_band(minimum_rating, maximum_rating)
        _validate_page(limit, offset)
        search_sql, search_args = _opportunity_search(query)
        cursor = self._connection.execute(
            f"""
            SELECT listing_id, source_url, title, current_price_minor, currency_code,
                   location_text, rating, eligibility_status, eligibility_reason, last_seen_at,
                   manufacturer, model, cpu, NULL, seller_display_name
            FROM advertisements
            WHERE status = 'active'
              AND eligibility_status IN ('eligible', 'unknown_seller')
              AND NOT EXISTS (SELECT 1 FROM listing_archives AS archive
                              WHERE archive.listing_id = advertisements.listing_id)
              AND rating BETWEEN ? AND ? {search_sql}
            ORDER BY rating DESC, last_seen_at DESC, current_price_minor ASC, listing_id DESC
            LIMIT ? OFFSET ?
            """,
            (minimum_rating, maximum_rating, *search_args, limit, offset),
        )
        return [_listing_item(row) for row in cursor]

    def list_opportunities(self, minimum_rating: int, maximum_rating: int) -> list[ListingListItem]:
        """Compatibility API; production UI uses page_opportunities/count_opportunities."""
        return _collect_pages(
            lambda *, limit, offset: self.page_opportunities(
                minimum_rating, maximum_rating, limit=limit, offset=offset
            )
        )

    def count_price_history(self) -> int:
        row = self._connection.execute(
            """SELECT COUNT(*) FROM price_history AS h
               WHERE NOT EXISTS (SELECT 1 FROM listing_archives AS archive
                                 WHERE archive.listing_id = h.listing_id)"""
        ).fetchone()
        return _count(row)

    def page_price_history(
        self, *, limit: int = 100, offset: int = 0
    ) -> list[PriceHistoryItem]:
        _validate_page(limit, offset)
        cursor = self._connection.execute(
            """
            SELECT h.listing_id, a.source_url, a.title, h.observed_at,
                   h.previous_price_minor, h.new_price_minor,
                   h.currency_code, h.change_percent
            FROM price_history h
            JOIN advertisements a ON a.listing_id = h.listing_id
            WHERE NOT EXISTS (SELECT 1 FROM listing_archives AS archive
                              WHERE archive.listing_id = a.listing_id)
            ORDER BY h.observed_at DESC, h.id DESC
            LIMIT ? OFFSET ?
            """,
            (limit, offset),
        )
        return [_price_history_item(row) for row in cursor]

    def list_price_history(self) -> list[PriceHistoryItem]:
        """Compatibility API; production UI uses page_price_history/count_price_history."""
        return _collect_pages(self.page_price_history)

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
            "SELECT id FROM listing_snapshots WHERE listing_id = ? AND content_hash = ?",
            (observation.listing_id, content_hash),
        ).fetchone()
        if row is None:
            raise PersistenceError("Snapshot insert did not produce a durable record")
        snapshot_id = int(row[0])
        redacted = self._connection.execute(
            "SELECT source_redacted_at FROM listing_snapshots WHERE id = ?", (snapshot_id,)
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
            f"""
            INSERT INTO analysis_jobs (listing_id, snapshot_id, status, available_at, created_at)
            SELECT a.listing_id, ?,
                   CASE WHEN {CURRENT_SELLER_ALLOWED_SQL}
                        THEN 'pending' ELSE 'ineligible' END,
                   ?, ?
            FROM advertisements AS a
            LEFT JOIN market_summaries AS m ON m.listing_id = a.listing_id
            LEFT JOIN sellers AS s ON s.internal_id = a.seller_id
            WHERE a.listing_id = ?
            """,
            (snapshot_id, queued_at, queued_at, listing_id),
        )

    def _record_price_change(
        self, observation: ListingObservation, previous_price: int | None, observed_at: str
    ) -> bool:
        if (
            previous_price is None
            or previous_price <= 0
            or observation.price_minor is None
            or previous_price == observation.price_minor
            or observation.currency_code is None
        ):
            # A legacy zero baseline has no mathematically defined percentage change.
            # The new price is still persisted in advertisements/snapshots above.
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


def _current_listing_filter(
    filter_name: str, filters: ListingFilters, as_of: datetime | None,
) -> tuple[str, tuple[str | int, ...]]:
    where = {
        "all": "1 = 1",
        "eligible": CURRENT_SELLER_ALLOWED_SQL,
        "filtered": f"NOT ({CURRENT_SELLER_ALLOWED_SQL})",
        "archive_candidates": "a.status IN ('removed', 'unknown') AND NOT EXISTS "
        "(SELECT 1 FROM listing_archives AS archive WHERE archive.listing_id = a.listing_id)",
        "archived": "EXISTS (SELECT 1 FROM listing_archives AS archive "
        "WHERE archive.listing_id = a.listing_id)",
    }.get(filter_name)
    if where is None:
        raise ValueError(f"Unknown listing filter: {filter_name}")
    conditions = [where]
    if filter_name not in {"archive_candidates", "archived"}:
        conditions.append(
            "NOT EXISTS (SELECT 1 FROM listing_archives AS archive "
            "WHERE archive.listing_id = a.listing_id)"
        )
    args: list[str | int] = []
    query = filters.query.strip().casefold()
    if query:
        columns = ("title", "manufacturer", "model", "cpu")
        conditions.append("(" + " OR ".join(
            f"instr(hunter_casefold(COALESCE(a.{column}, '')), ?) > 0"
            for column in columns
        ) + ")")
        args.extend([query] * len(columns))
    if filters.city is not None:
        conditions.append(f"{_CITY} = ?")
        args.append(normalize_city(filters.city))
    if filters.observed_period != "all":
        now = as_of or datetime.now().astimezone()
        if now.tzinfo is None:
            raise ValueError("Observed-period timestamp must include a timezone")
        start = (now.replace(hour=0, minute=0, second=0, microsecond=0)
                 if filters.observed_period == "today"
                 else now - timedelta(days={"24h": 1, "7d": 7, "30d": 30}[
                     filters.observed_period]))
        conditions.append("julianday(a.last_seen_at) BETWEEN julianday(?) AND julianday(?)")
        args.extend((start.isoformat(), now.isoformat()))
    if filters.minimum_price is not None:
        conditions.append("a.current_price_minor >= ?")
        args.append(filters.minimum_price)
    if filters.maximum_price is not None:
        conditions.append("a.current_price_minor <= ?")
        args.append(filters.maximum_price)
    if filters.system_band == "none":
        conditions.append("e.band IS NULL")
    elif filters.system_band != "all":
        conditions.append("e.band = ?")
        args.append(filters.system_band)
    return "WHERE " + " AND ".join(conditions), tuple(args)


def _validate_page(limit: int, offset: int) -> None:
    if isinstance(limit, bool) or not 1 <= limit <= _MAX_PAGE_SIZE:
        raise ValueError(f"Page size must be within 1..{_MAX_PAGE_SIZE}")
    if isinstance(offset, bool) or offset < 0:
        raise ValueError("Page offset must be non-negative")


def _validate_rating_band(minimum_rating: int, maximum_rating: int) -> None:
    if not 0 <= minimum_rating <= maximum_rating <= 100:
        raise ValueError("Rating band must be within 0..100")


def _opportunity_search(query: str) -> tuple[str, tuple[str, ...]]:
    normalized = query.strip()
    if not normalized:
        return "", ()
    pattern = f"%{normalized}%"
    return (
        """
        AND (
            title LIKE ? OR COALESCE(manufacturer, '') LIKE ? OR COALESCE(model, '') LIKE ?
            OR COALESCE(cpu, '') LIKE ? OR COALESCE(location_text, '') LIKE ?
        )
        """,
        (pattern, pattern, pattern, pattern, pattern),
    )


def _count(row: tuple[object, ...] | None) -> int:
    if row is None or not isinstance(row[0], int):
        raise PersistenceError("SQLite did not return a valid count")
    return row[0]


def _collect_pages[T](fetch_page: Callable[..., list[T]]) -> list[T]:
    # Compatibility helper stays bounded per SQLite query; UI never uses this path.
    result: list[T] = []
    offset = 0
    while True:
        page = fetch_page(limit=_MAX_PAGE_SIZE, offset=offset)
        if not page:
            return result
        result.extend(page)
        offset += len(page)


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
        system_band=None if len(row) < 14 or row[13] is None else str(row[13]),
        seller_display_name=None if len(row) < 15 or row[14] is None else str(row[14]),
        status=None if len(row) < 16 or row[15] is None else str(row[15]),
    )


def _validated_listing_ids(
    listing_ids: Sequence[str], *, maximum: int | None = _MAX_PAGE_SIZE
) -> tuple[str, ...]:
    if any(type(value) is not str or not value.strip() for value in listing_ids):
        raise ValueError("Listing identities must be non-empty strings")
    ids = tuple(dict.fromkeys(listing_ids))
    if maximum is not None and len(ids) > maximum:
        raise ValueError("At most 500 listings can be changed at once")
    return ids


def _price_history_item(row: tuple[object, ...]) -> PriceHistoryItem:
    return PriceHistoryItem(
        listing_id=str(row[0]),
        source_url=str(row[1]),
        title=str(row[2]),
        observed_at=str(row[3]),
        previous_price_minor=_required_int(row[4]),
        new_price_minor=_required_int(row[5]),
        currency_code=str(row[6]),
        change_percent=_required_float(row[7]),
    )


def _required_int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise PersistenceError("SQLite returned a non-integer price-history value")
    return value


def _required_float(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PersistenceError("SQLite returned a non-numeric price-history value")
    return float(value)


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

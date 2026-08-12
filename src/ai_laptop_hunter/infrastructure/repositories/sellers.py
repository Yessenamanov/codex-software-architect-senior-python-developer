"""SQLite persistence for seller identity, decisions, and auditable observations."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.sellers import SellerClassification, SellerClassificationSource, SellerIdentity


@dataclass(frozen=True, slots=True)
class SellerState:
    internal_id: int
    blacklisted: bool
    whitelisted: bool
    signals_total_seen_listings: int
    signals_active_seen_listings: int
    signals_laptop_listing_count: int
    signals_other_listing_count: int
    signals_repeated_title_count: int
    signals_repeated_description_count: int
    signals_distinct_laptop_models: int
    signals_listings_last_30_days: int


class SQLiteSellerRepository:
    """Retain seller decisions and observations without deleting listing history."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def observe(
        self,
        *,
        identity: SellerIdentity,
        listing_id: str,
        observed_at: datetime,
        title: str,
        description: str | None,
        city_text: str | None,
        is_laptop: bool,
        eligibility_status: str,
    ) -> SellerState:
        """Upsert a stable seller and append one observation for this scan."""
        key = identity.identity_key
        if key is None:
            raise ValueError("Seller identity requires platform seller ID or profile URL")
        timestamp = _timestamp(observed_at)
        title_fingerprint = _fingerprint(title)
        description_fingerprint = _fingerprint(description) if description else None
        try:
            with self._connection:
                seller_id = self._upsert_seller(identity, key, timestamp)
                self._connection.execute(
                    """
                    INSERT INTO seller_observations (
                        seller_id, listing_id, observed_at, city_text, is_laptop,
                        title_fingerprint, description_fingerprint, eligibility_status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (seller_id, listing_id, timestamp, city_text, int(is_laptop), title_fingerprint,
                     description_fingerprint, eligibility_status),
                )
                self._update_aggregate_counts(seller_id, timestamp)
                self._link_listing(seller_id, listing_id, eligibility_status)
                return self._state(seller_id)
        except sqlite3.Error as error:
            raise PersistenceError("Unable to persist seller observation") from error

    def record_classification(
        self, seller_id: int, classification: SellerClassification, seller_type: str, observed_at: datetime
    ) -> None:
        try:
            with self._connection:
                self._connection.execute(
                    """
                    UPDATE sellers SET commercial_score = ?, commercial_confidence = ?, seller_type = ?,
                    updated_at = ? WHERE internal_id = ?
                    """,
                    (classification.commercial_score, classification.commercial_confidence, seller_type,
                     _timestamp(observed_at), seller_id),
                )
                self._connection.execute(
                    """
                    INSERT INTO seller_classifications (
                        seller_id, source, commercial_score, commercial_confidence, reasons_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (seller_id, SellerClassificationSource.AUTOMATIC.value, classification.commercial_score,
                     classification.commercial_confidence, json.dumps(classification.reasons, ensure_ascii=False),
                     _timestamp(observed_at)),
                )
        except sqlite3.Error as error:
            raise PersistenceError("Unable to persist seller classification") from error

    def record_decision(self, seller_id: int, listing_id: str, status: str, reason: str) -> None:
        """Persist the final eligibility after all precedence rules have been applied."""
        try:
            with self._connection:
                self._connection.execute(
                    """
                    UPDATE seller_observations SET eligibility_status = ?
                    WHERE id = (SELECT MAX(id) FROM seller_observations WHERE seller_id = ? AND listing_id = ?)
                    """,
                    (status, seller_id, listing_id),
                )
                self._connection.execute(
                    """
                    UPDATE advertisements SET seller_id = ?, eligibility_status = ?, eligibility_reason = ?
                    WHERE listing_id = ?
                    """,
                    (seller_id, status, reason, listing_id),
                )
        except sqlite3.Error as error:
            raise PersistenceError("Unable to persist seller eligibility") from error

    def set_blacklist(self, seller_id: int, reason: str | None, at: datetime) -> None:
        self._set_manual_status(seller_id, blacklist=True, reason=reason, at=at)

    def clear_blacklist(self, seller_id: int, at: datetime) -> None:
        self._set_manual_status(seller_id, blacklist=False, reason=None, at=at)

    def set_whitelist(self, seller_id: int, at: datetime) -> None:
        try:
            with self._connection:
                self._connection.execute(
                    "UPDATE sellers SET whitelist_status = 1, updated_at = ? WHERE internal_id = ?",
                    (_timestamp(at), seller_id),
                )
                self._record_manual_event(seller_id, SellerClassificationSource.MANUAL_WHITELIST, (), at)
        except sqlite3.Error as error:
            raise PersistenceError("Unable to whitelist seller") from error

    def clear_whitelist(self, seller_id: int, at: datetime) -> None:
        try:
            with self._connection:
                self._connection.execute(
                    "UPDATE sellers SET whitelist_status = 0, updated_at = ? WHERE internal_id = ?",
                    (_timestamp(at), seller_id),
                )
        except sqlite3.Error as error:
            raise PersistenceError("Unable to remove seller whitelist") from error

    def _upsert_seller(self, identity: SellerIdentity, key: str, timestamp: str) -> int:
        self._connection.execute(
            """
            INSERT INTO sellers (
                platform, identity_key, platform_seller_id, profile_url, display_name, normalized_name,
                first_seen_at, last_seen_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(identity_key) DO UPDATE SET
                platform_seller_id = COALESCE(excluded.platform_seller_id, sellers.platform_seller_id),
                profile_url = COALESCE(excluded.profile_url, sellers.profile_url),
                display_name = COALESCE(excluded.display_name, sellers.display_name),
                normalized_name = COALESCE(excluded.normalized_name, sellers.normalized_name),
                last_seen_at = excluded.last_seen_at, updated_at = excluded.updated_at
            """,
            (identity.platform, key, identity.platform_seller_id, identity.profile_url, identity.display_name,
             identity.normalized_name, timestamp, timestamp, timestamp, timestamp),
        )
        row = self._connection.execute("SELECT internal_id FROM sellers WHERE identity_key = ?", (key,)).fetchone()
        if row is None:
            raise PersistenceError("Seller upsert did not produce an identifier")
        return int(row[0])

    def _update_aggregate_counts(self, seller_id: int, timestamp: str) -> None:
        self._connection.execute(
            """
            UPDATE sellers SET
                total_seen_listings = (SELECT COUNT(DISTINCT listing_id) FROM seller_observations WHERE seller_id = ?),
                active_seen_listings = (SELECT COUNT(DISTINCT listing_id) FROM seller_observations WHERE seller_id = ?),
                laptop_listing_count = (SELECT COUNT(DISTINCT listing_id) FROM seller_observations WHERE seller_id = ? AND is_laptop = 1),
                other_listing_count = (SELECT COUNT(DISTINCT listing_id) FROM seller_observations WHERE seller_id = ? AND is_laptop = 0),
                updated_at = ?
            WHERE internal_id = ?
            """,
            (seller_id, seller_id, seller_id, seller_id, timestamp, seller_id),
        )

    def _link_listing(self, seller_id: int, listing_id: str, status: str) -> None:
        self._connection.execute(
            """
            UPDATE advertisements SET seller_id = ?, eligibility_status = ?, eligibility_reason = ?
            WHERE listing_id = ?
            """,
            (seller_id, status, "seller intelligence", listing_id),
        )

    def _state(self, seller_id: int) -> SellerState:
        row = self._connection.execute(
            """
            SELECT internal_id, blacklist_status, whitelist_status, total_seen_listings,
                   active_seen_listings, laptop_listing_count, other_listing_count
            FROM sellers WHERE internal_id = ?
            """,
            (seller_id,),
        ).fetchone()
        if row is None:
            raise PersistenceError("Seller state was not found")
        repeated_titles = self._repeated_count(seller_id, "title_fingerprint")
        repeated_descriptions = self._repeated_count(seller_id, "description_fingerprint")
        models = self._connection.execute(
            "SELECT COUNT(DISTINCT title_fingerprint) FROM seller_observations WHERE seller_id = ? AND is_laptop = 1",
            (seller_id,),
        ).fetchone()[0]
        recent = self._connection.execute(
            "SELECT COUNT(DISTINCT listing_id) FROM seller_observations WHERE seller_id = ? AND observed_at >= datetime('now', '-30 days')",
            (seller_id,),
        ).fetchone()[0]
        return SellerState(int(row[0]), bool(row[1]), bool(row[2]), int(row[3]), int(row[4]), int(row[5]),
                           int(row[6]), repeated_titles, repeated_descriptions, int(models), int(recent))

    def _repeated_count(self, seller_id: int, column: str) -> int:
        row = self._connection.execute(
            f"""SELECT COALESCE(MAX(count_value), 0) FROM (
                SELECT COUNT(DISTINCT listing_id) AS count_value FROM seller_observations
                WHERE seller_id = ? AND {column} IS NOT NULL GROUP BY {column}
            )""",
            (seller_id,),
        ).fetchone()
        return int(row[0])

    def _set_manual_status(self, seller_id: int, blacklist: bool, reason: str | None, at: datetime) -> None:
        try:
            with self._connection:
                self._connection.execute(
                    "UPDATE sellers SET blacklist_status = ?, blacklist_reason = ?, updated_at = ? WHERE internal_id = ?",
                    (int(blacklist), reason if blacklist else None, _timestamp(at), seller_id),
                )
                if blacklist:
                    self._record_manual_event(seller_id, SellerClassificationSource.MANUAL_BLACKLIST,
                                              (reason or "manual blacklist",), at)
        except sqlite3.Error as error:
            raise PersistenceError("Unable to update seller blacklist") from error

    def _record_manual_event(self, seller_id: int, source: SellerClassificationSource, reasons: tuple[str, ...], at: datetime) -> None:
        self._connection.execute(
            "INSERT INTO seller_classifications (seller_id, source, reasons_json, created_at) VALUES (?, ?, ?, ?)",
            (seller_id, source.value, json.dumps(reasons, ensure_ascii=False), _timestamp(at)),
        )


def _timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("Seller observation timestamp must include a timezone")
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def _fingerprint(value: str) -> str:
    return hashlib.sha256(" ".join(value.casefold().split()).encode("utf-8")).hexdigest()


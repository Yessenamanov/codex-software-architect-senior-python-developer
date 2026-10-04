"""Current-only SQLite market summary projection, separate from detail listings."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import asdict
from datetime import UTC, datetime

from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.geography import normalize_city
from ai_laptop_hunter.domain.market_evidence import (
    MarketCandidate,
    MarketComparable,
    MarketHardware,
    SummaryMarketObservation,
)
from ai_laptop_hunter.infrastructure.repositories.private_scope import (
    PRIVATE_SELLER_ALLOWED_SQL,
    PRIVATE_SELLER_ELIGIBILITY_SQL,
)


class SQLiteMarketSummaryRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def semantic_fingerprint(self, city_key: str | None) -> str | None:
        if not city_key:
            return None
        return market_pool_fingerprint(self.comparables_in_city(city_key))

    def invalidate_private_scope(self, listing_id: str) -> None:
        """Explicit source mismatch revokes trust without deleting received history."""
        try:
            with self._connection:
                self._connection.execute(
                    "UPDATE market_summaries SET source_scope = 'legacy_unverified' "
                    "WHERE listing_id = ?", (listing_id,),
                )
                self._connection.execute(
                    "UPDATE analysis_jobs SET status = 'ineligible', "
                    "last_error = 'Explicit seller scope mismatch' "
                    "WHERE listing_id = ? AND status = 'pending'", (listing_id,),
                )
        except sqlite3.Error as error:
            raise PersistenceError("Unable to invalidate private market scope") from error

    def reconcile_accepted_detail_price(
        self, listing_id: str, run_id: str, price_minor: int | None, currency_code: str | None,
    ) -> bool:
        """The accepted newer detail price replaces its verified search observation."""
        try:
            with self._connection:
                cursor = self._connection.execute(
                    "UPDATE market_summaries SET asking_price_minor = ?, currency_code = ? "
                    "WHERE listing_id = ? AND last_run_id = ? "
                    "AND source_scope = 'private_verified'",
                    (price_minor, currency_code, listing_id, run_id),
                )
                return cursor.rowcount == 1
        except sqlite3.Error as error:
            raise PersistenceError("Unable to reconcile accepted detail price") from error

    def upsert(self, observation: SummaryMarketObservation) -> None:
        if observation.observed_at.tzinfo is None:
            raise ValueError("Market observation timestamp must include a timezone")
        seen_at = observation.observed_at.astimezone(UTC).isoformat(timespec="seconds")
        hardware = observation.hardware
        try:
            with self._connection:
                self._connection.execute(
                    """
                    INSERT INTO market_summaries (
                        listing_id, city_key, asking_price_minor, currency_code,
                        first_seen_at, last_seen_at, title_sha256, cpu, gpu, gpu_kind,
                        ram_gb, ssd_gb, brand, family, device_class, exact_model_key,
                        evidence_quality, parser_version, catalog_version,
                        knowledge_version, last_run_id, search_minimum_price_minor,
                        search_maximum_price_minor, search_bounds_known, bounded_newest_first,
                        source_scope
                    ) VALUES (
                        ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                    )
                    ON CONFLICT(listing_id) DO UPDATE SET
                        city_key = excluded.city_key,
                        asking_price_minor = excluded.asking_price_minor,
                        currency_code = excluded.currency_code,
                        last_seen_at = excluded.last_seen_at,
                        title_sha256 = excluded.title_sha256,
                        cpu = excluded.cpu,
                        gpu = excluded.gpu,
                        gpu_kind = excluded.gpu_kind,
                        ram_gb = excluded.ram_gb,
                        ssd_gb = excluded.ssd_gb,
                        brand = excluded.brand,
                        family = excluded.family,
                        device_class = excluded.device_class,
                        exact_model_key = excluded.exact_model_key,
                        evidence_quality = excluded.evidence_quality,
                        parser_version = excluded.parser_version,
                        catalog_version = excluded.catalog_version,
                        knowledge_version = excluded.knowledge_version,
                        last_run_id = excluded.last_run_id,
                        search_minimum_price_minor = excluded.search_minimum_price_minor,
                        search_maximum_price_minor = excluded.search_maximum_price_minor,
                        search_bounds_known = excluded.search_bounds_known,
                        bounded_newest_first = excluded.bounded_newest_first,
                        source_scope = excluded.source_scope
                    """,
                    (
                        observation.listing_id,
                        (normalize_city(observation.city_key)
                         if observation.source_scope == "private_verified"
                         else observation.city_key),
                        observation.asking_price_minor,
                        observation.currency_code,
                        seen_at,
                        seen_at,
                        observation.title_sha256,
                        hardware.cpu,
                        hardware.gpu,
                        hardware.gpu_kind,
                        hardware.ram_gb,
                        hardware.ssd_gb,
                        hardware.brand,
                        hardware.family,
                        hardware.device_class,
                        hardware.exact_model_key,
                        observation.evidence_quality,
                        observation.parser_version,
                        observation.catalog_version,
                        observation.knowledge_version,
                        observation.run_id,
                        observation.search_minimum_price_minor,
                        observation.search_maximum_price_minor,
                        int(observation.search_bounds_known),
                        int(observation.bounded_newest_first),
                        observation.source_scope,
                    ),
                )
                if observation.source_scope == "private_verified":
                    self._connection.execute(
                        f"""UPDATE analysis_jobs SET status = 'pending', available_at = ?,
                               completed_at = NULL, last_error = NULL
                            WHERE status = 'ineligible' AND snapshot_id IN (
                                SELECT a.current_snapshot_id FROM advertisements AS a
                                LEFT JOIN sellers AS s ON s.internal_id = a.seller_id
                                WHERE a.listing_id = ? AND {PRIVATE_SELLER_ALLOWED_SQL}
                            )""",
                        (seen_at, observation.listing_id),
                    )
        except sqlite3.Error as error:
            raise PersistenceError("Unable to persist market summary") from error

    def candidate(self, listing_id: str) -> MarketCandidate | None:
        row = self._connection.execute(
            """
            SELECT city_key, cpu, gpu, gpu_kind, ram_gb, ssd_gb, brand, family,
                   device_class, exact_model_key
            FROM market_summaries WHERE listing_id = ? AND source_scope = 'private_verified'
            """,
            (listing_id,),
        ).fetchone()
        if row is None:
            return None
        return MarketCandidate(
            listing_id=listing_id,
            city_key=str(row[0]),
            hardware=MarketHardware(
                cpu=row[1],
                gpu=row[2],
                gpu_kind=row[3],
                ram_gb=row[4],
                ssd_gb=row[5],
                brand=row[6],
                family=row[7],
                device_class=row[8],
                exact_model_key=row[9],
            ),
        )

    def comparables_in_city(self, city_key: str) -> tuple[MarketComparable, ...]:
        rows = self._connection.execute(
            f"""
            SELECT m.listing_id, m.city_key, m.asking_price_minor, m.currency_code,
                   m.last_seen_at, m.cpu, m.gpu, m.gpu_kind, m.ram_gb, m.ssd_gb,
                   m.brand, m.family, m.device_class, m.exact_model_key,
                   m.evidence_quality, {PRIVATE_SELLER_ELIGIBILITY_SQL},
                   m.bounded_newest_first, m.search_minimum_price_minor,
                   m.search_maximum_price_minor, m.search_bounds_known
            FROM market_summaries AS m
            LEFT JOIN advertisements AS a ON a.listing_id = m.listing_id
            LEFT JOIN sellers AS s ON s.internal_id = a.seller_id
            WHERE m.city_key = ? AND m.source_scope = 'private_verified'
            ORDER BY m.listing_id
            """,
            (normalize_city(city_key),),
        ).fetchall()
        return tuple(
            MarketComparable(
                listing_id=str(row[0]),
                city_key=str(row[1]),
                price_minor=None if row[2] is None else int(row[2]),
                currency_code=None if row[3] is None else str(row[3]),
                observed_at=datetime.fromisoformat(str(row[4])),
                hardware=MarketHardware(
                    cpu=row[5],
                    gpu=row[6],
                    gpu_kind=row[7],
                    ram_gb=row[8],
                    ssd_gb=row[9],
                    brand=row[10],
                    family=row[11],
                    device_class=row[12],
                    exact_model_key=row[13],
                ),
                evidence_quality=row[14],
                eligibility_status=row[15],
                bounded_newest_first=bool(row[16]),
                search_minimum_price_minor=row[17],
                search_maximum_price_minor=row[18],
                search_bounds_known=bool(row[19]),
            )
            for row in rows
        )


def market_pool_fingerprint(comparables: tuple[MarketComparable, ...]) -> str:
    """Conservative city identity of the actual estimator inputs, without run IDs.

    Observation time is semantic: changing it can alter relative weights or age exclusion.
    Wall-clock passage alone is not a persisted source change. Scope and owner controls
    are represented by pool membership and effective eligibility, respectively.
    """
    rows = []
    for sample in sorted(comparables, key=lambda item: item.listing_id):
        row = asdict(sample)
        row["observed_at"] = sample.observed_at.isoformat()
        rows.append(row)
    payload = {"schema": "same-city-comparables-v1", "comparables": rows}
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()

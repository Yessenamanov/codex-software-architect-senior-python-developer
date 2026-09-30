"""Append-only user labels used to calibrate the future rating policy."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import cast

from ai_laptop_hunter.domain.deal_evaluation import DealBand
from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.infrastructure.repositories.deal_evaluations import (
    EVALUATION_EVIDENCE_SCHEMA_VERSION,
)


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
    asking_price_minor: int | None
    currency_code: str | None
    location_text: str | None
    system_band: DealBand | None
    deal_evaluation_id: int | None
    evaluated_at: str | None
    can_label: bool
    label: ListingLabel | None
    reason: LabelReason | None
    notes: str | None
    human_deal_evaluation_id: int | None

    @property
    def legacy_label(self) -> bool:
        return self.label is not None and self.human_deal_evaluation_id is None


@dataclass(frozen=True, slots=True)
class RatingFeedbackProgress:
    eligible_total: int
    labelled_total: int
    event_total: int
    bound_listing_total: int
    legacy_event_total: int
    hot: int
    potential: int
    ordinary: int
    bad: int


class SQLiteRatingFeedbackRepository:
    """Bind explicit human decisions to immutable displayed evaluations, never latest-on-click."""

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
                   advertisement.title, e.asking_price_minor,
                   advertisement.location_text, e.band, e.id, b.evaluated_at,
                   e.eligible, e.provenance_json,
                   latest.label, latest.reason_code, latest.notes, latest.deal_evaluation_id
            FROM advertisements AS advertisement
            LEFT JOIN latest ON latest.listing_id = advertisement.listing_id
            LEFT JOIN deal_evaluations AS e ON e.id = (
                SELECT MAX(id) FROM deal_evaluations
                WHERE listing_id = advertisement.listing_id
            )
            LEFT JOIN deal_evaluation_batches AS b ON b.id = e.batch_id
            WHERE advertisement.eligibility_status IN ('eligible', 'unknown_seller')
              AND advertisement.status = 'active'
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
                  AND status = 'active'
            ),
            latest AS (
                SELECT event.listing_id, event.label
                FROM listing_label_events AS event
                WHERE event.id = (
                    SELECT MAX(candidate.id)
                    FROM listing_label_events AS candidate
                    WHERE candidate.listing_id = event.listing_id
                )
            )
            SELECT
                (SELECT COUNT(*) FROM eligible),
                COUNT(*),
                (SELECT COUNT(*) FROM listing_label_events),
                (SELECT COUNT(DISTINCT listing_id) FROM listing_label_events
                 WHERE deal_evaluation_id IS NOT NULL),
                (SELECT COUNT(*) FROM listing_label_events WHERE deal_evaluation_id IS NULL),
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
        deal_evaluation_id: int,
        label: ListingLabel,
        reason: LabelReason,
        notes: str | None = None,
        *,
        labelled_at: datetime | None = None,
    ) -> None:
        if not isinstance(label, ListingLabel) or not isinstance(reason, LabelReason):
            raise ValueError("An explicit human label and reason are required")
        if type(deal_evaluation_id) is not int or deal_evaluation_id <= 0:
            raise ValueError("A displayed deal evaluation ID is required")
        normalized_notes = notes.strip() if notes is not None else ""
        if len(normalized_notes) > 1_000:
            raise ValueError("Notes must not exceed 1000 characters")
        when = labelled_at or datetime.now(UTC)
        if when.tzinfo is None:
            raise ValueError("Label timestamp must include a timezone")
        timestamp = when.astimezone(UTC).isoformat(timespec="seconds")
        if self._connection.in_transaction:
            raise PersistenceError("Rating feedback requires an idle SQLite connection")
        try:
            with self._connection:
                self._connection.execute("BEGIN IMMEDIATE")
                eligible = self._connection.execute(
                    """
                    SELECT 1 FROM advertisements
                    WHERE listing_id = ?
                      AND eligibility_status IN ('eligible', 'unknown_seller')
                      AND status = 'active'
                    """,
                    (listing_id,),
                ).fetchone()
                if eligible is None:
                    raise ValueError("Only seller-eligible listings can be labelled")
                evaluation = self._connection.execute(
                    """SELECT listing_id, eligible, band, provenance_json
                       FROM deal_evaluations WHERE id = ?""",
                    (deal_evaluation_id,),
                ).fetchone()
                if evaluation is None or evaluation[0] != listing_id:
                    raise ValueError("Displayed evaluation does not belong to this listing")
                if evaluation[1] != 1 or evaluation[2] not in {
                    label.value for label in ListingLabel
                }:
                    raise ValueError("Displayed evaluation is not eligible for review")
                if _supported_evidence(evaluation[3], listing_id) is None:
                    raise ValueError("A current evaluation with supported evidence is required")
                self._connection.execute(
                    """
                    INSERT INTO listing_label_events (
                        listing_id, deal_evaluation_id, label, reason_code, notes, labelled_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        listing_id,
                        deal_evaluation_id,
                        label.value,
                        reason.value,
                        normalized_notes or None,
                        timestamp,
                    ),
                )
        except sqlite3.Error as error:
            raise PersistenceError("Unable to save rating feedback") from error


def _feedback_item(row: tuple[object, ...]) -> RatingFeedbackItem:
    evidence = _supported_evidence(row[9], str(row[0]))
    candidate = evidence["candidate"] if evidence is not None else {}
    assert isinstance(candidate, dict)
    return RatingFeedbackItem(
        listing_id=str(row[0]),
        source_url=str(row[1]),
        title=str(row[2]),
        asking_price_minor=_optional_int(row[3]),
        currency_code=candidate.get("economic_currency_code") if evidence else None,
        location_text=candidate.get("city_key") if evidence else _optional_text(row[4]),
        system_band=None if row[5] is None else cast(DealBand, str(row[5])),
        deal_evaluation_id=_optional_int(row[6]),
        evaluated_at=_optional_text(row[7]),
        can_label=evidence is not None and row[8] == 1 and row[5] in ListingLabel,
        label=None if row[10] is None else ListingLabel(str(row[10])),
        reason=None if row[11] is None else LabelReason(str(row[11])),
        notes=_optional_text(row[12]),
        human_deal_evaluation_id=_optional_int(row[13]),
    )


def _supported_evidence(value: object, listing_id: str) -> dict[str, object] | None:
    if not isinstance(value, str):
        return None
    try:
        provenance = json.loads(value)
    except ValueError:
        return None
    evidence = provenance.get("evaluation_evidence") if isinstance(provenance, dict) else None
    if not isinstance(evidence, dict):
        return None
    candidate = evidence.get("candidate")
    if (
        evidence.get("schema_version") != EVALUATION_EVIDENCE_SCHEMA_VERSION
        or not isinstance(candidate, dict)
        or candidate.get("listing_id") != listing_id
        or not isinstance(evidence.get("condition"), dict)
        or not isinstance(evidence.get("seller"), dict)
        or "market_estimate" not in evidence
    ):
        return None
    return cast(dict[str, object], evidence)


def _optional_text(value: object) -> str | None:
    return None if value is None else str(value)


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int):
        raise PersistenceError("SQLite returned a non-integer rating feedback value")
    return value

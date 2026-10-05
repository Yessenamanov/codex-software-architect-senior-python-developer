"""Append-only user labels used to calibrate the future rating policy."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import cast

from ai_laptop_hunter.domain.deal_evaluation import DealBand
from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.personalization import ListingLabel as ListingLabel
from ai_laptop_hunter.infrastructure.repositories.evaluation_currentness import (
    CURRENT_SOURCE_COLUMNS,
    CURRENT_SOURCE_JOINS,
    current_evidence_is_current,
    register_currentness_function,
    same_material_listing_facts,
    supported_current_evidence,
)
from ai_laptop_hunter.infrastructure.repositories.private_scope import (
    PRIVATE_SELLER_ALLOWED_SQL,
)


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
    human_label_event_id: int | None = None
    can_confirm_previous_rating: bool = False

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
    updating_total: int = 0
    training_evidence_v2_total: int = 0

    @property
    def labelable_total(self) -> int:
        return self.eligible_total


# One seller visibility gate is shared by list display and transactional write checks.
_VISIBLE_CANDIDATE_SQL = f"""
    (m.source_scope = 'private_verified' AND {PRIVATE_SELLER_ALLOWED_SQL})
    OR (COALESCE(m.source_scope, 'legacy_unverified') = 'legacy_unverified'
        AND a.eligibility_status IN ('eligible', 'unknown_seller'))
"""


class SQLiteRatingFeedbackRepository:
    """Bind explicit human decisions to immutable displayed evaluations, never latest-on-click."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        register_currentness_function(connection)

    def list_candidates(self) -> list[RatingFeedbackItem]:
        rows = self._connection.execute(
            f"""
            WITH latest AS (
                SELECT event.*
                FROM listing_label_events AS event
                WHERE event.id = (
                    SELECT MAX(candidate.id)
                    FROM listing_label_events AS candidate
                    WHERE candidate.listing_id = event.listing_id
                )
            )
            SELECT a.listing_id, a.source_url,
                   a.title, e.asking_price_minor,
                   a.location_text, e.band, e.id, b.evaluated_at,
                   e.eligible, e.provenance_json,
                   latest.label, latest.reason_code, latest.notes, latest.deal_evaluation_id,
                   {CURRENT_SOURCE_COLUMNS}, latest.id, previous.provenance_json
            FROM advertisements AS a
            LEFT JOIN latest ON latest.listing_id = a.listing_id
            LEFT JOIN deal_evaluations AS previous ON previous.id = latest.deal_evaluation_id
            LEFT JOIN deal_evaluations AS e ON e.id = (
                SELECT MAX(id) FROM deal_evaluations
                WHERE listing_id = a.listing_id
            )
            LEFT JOIN deal_evaluation_batches AS b ON b.id = e.batch_id
            LEFT JOIN market_summaries AS m ON m.listing_id = a.listing_id
            {CURRENT_SOURCE_JOINS}
            WHERE a.status = 'active'
              AND NOT EXISTS (SELECT 1 FROM listing_archives AS archive
                              WHERE archive.listing_id = a.listing_id)
              AND ({_VISIBLE_CANDIDATE_SQL})
            ORDER BY
                CASE WHEN latest.label IS NULL THEN 0 ELSE 1 END,
                a.last_seen_at DESC,
                a.listing_id DESC
            """
        ).fetchall()
        return [_feedback_item(row) for row in rows]

    def progress(
        self, candidates: list[RatingFeedbackItem] | None = None
    ) -> RatingFeedbackProgress:
        row = self._connection.execute(
            """
            WITH latest AS (
                SELECT event.listing_id, event.label
                FROM listing_label_events AS event
                WHERE event.id = (
                    SELECT MAX(candidate.id)
                    FROM listing_label_events AS candidate
                    WHERE candidate.listing_id = event.listing_id
                )
            )
            SELECT
                0,
                COUNT(*),
                (SELECT COUNT(*) FROM listing_label_events),
                (SELECT COUNT(DISTINCT listing_id) FROM listing_label_events
                 WHERE deal_evaluation_id IS NOT NULL),
                (SELECT COUNT(*) FROM listing_label_events WHERE deal_evaluation_id IS NULL),
                COALESCE(SUM(label = 'hot'), 0),
                COALESCE(SUM(label = 'potential'), 0),
                COALESCE(SUM(label = 'ordinary'), 0),
                COALESCE(SUM(label = 'bad'), 0),
                (SELECT COUNT(*) FROM (
                    SELECT ranked.*, ROW_NUMBER() OVER (
                        PARTITION BY ranked.listing_id
                        ORDER BY julianday(ranked.labelled_at) DESC, ranked.id DESC
                    ) AS row_number
                    FROM listing_label_events AS ranked
                ) AS latest_v2
                JOIN (
                    SELECT id, listing_id,
                           CASE WHEN json_valid(provenance_json)
                                THEN provenance_json ELSE '{}' END AS safe_provenance
                    FROM deal_evaluations
                ) AS exact_eval
                  ON exact_eval.id = latest_v2.deal_evaluation_id
                 AND exact_eval.listing_id = latest_v2.listing_id
                WHERE latest_v2.row_number = 1
                  AND julianday(latest_v2.labelled_at) IS NOT NULL
                  AND json_extract(exact_eval.safe_provenance,
                      '$.training_evidence_v2.schema_version') = '2'
                  AND json_extract(exact_eval.safe_provenance,
                      '$.training_evidence_v2.identity.listing_id') = latest_v2.listing_id
                  AND json_type(exact_eval.safe_provenance,
                      '$.training_evidence_v2.identity.snapshot_id') = 'integer'
                  AND json_extract(exact_eval.safe_provenance,
                      '$.training_evidence_v2.identity.snapshot_id') > 0
                  AND json_extract(exact_eval.safe_provenance,
                      '$.training_evidence_v2.evaluation_evidence.candidate.listing_id')
                      = latest_v2.listing_id
                  AND json_extract(exact_eval.safe_provenance,
                      '$.training_evidence_v2.evaluation_evidence.candidate.snapshot_id')
                      = json_extract(exact_eval.safe_provenance,
                          '$.training_evidence_v2.identity.snapshot_id')
                  AND json_extract(exact_eval.safe_provenance,
                      '$.training_evidence_v2.evaluation_evidence.schema_version') = '1'
                  AND json_type(exact_eval.safe_provenance,
                      '$.training_evidence_v2.hardware') = 'object'
                  AND json_type(exact_eval.safe_provenance,
                      '$.training_evidence_v2.economics') = 'object'
                  AND json_type(exact_eval.safe_provenance,
                      '$.training_evidence_v2.versions') = 'object'
                  AND json_type(exact_eval.safe_provenance,
                      '$.training_evidence_v2.owner_policy') = 'object'
                  AND json_extract(exact_eval.safe_provenance,
                      '$.training_evidence_v2.owner_policy.version') = '1'
                  AND json_extract(exact_eval.safe_provenance,
                      '$.training_evidence_v2.owner_policy.result') IN ('rejected', 'not_rejected')
                  AND json_type(exact_eval.safe_provenance,
                      '$.training_evidence_v2.hardware.cpu_raw') IS NOT NULL
                  AND json_type(exact_eval.safe_provenance,
                      '$.training_evidence_v2.hardware.cpu_normalized') IS NOT NULL
                  AND json_type(exact_eval.safe_provenance,
                      '$.training_evidence_v2.hardware.gpu_raw') = 'object'
                  AND json_type(exact_eval.safe_provenance,
                      '$.training_evidence_v2.hardware.gpu_normalized') IS NOT NULL
                  AND json_type(exact_eval.safe_provenance,
                      '$.training_evidence_v2.economics.asking_price_minor') IS NOT NULL
                  AND json_type(exact_eval.safe_provenance,
                      '$.training_evidence_v2.versions.policy_sha256') = 'text'
                  AND json_type(exact_eval.safe_provenance,
                      '$.training_evidence_v2.versions.hardware_catalog_sha256') = 'text'
                )
            FROM latest
            """
        ).fetchone()
        if row is None:
            raise PersistenceError("Unable to read rating feedback progress")
        items = self.list_candidates() if candidates is None else candidates
        labelable = sum(item.can_label for item in items)
        return RatingFeedbackProgress(
            eligible_total=labelable,
            labelled_total=int(row[1]),
            event_total=int(row[2]),
            bound_listing_total=int(row[3]),
            legacy_event_total=int(row[4]),
            hot=int(row[5]),
            potential=int(row[6]),
            ordinary=int(row[7]),
            bad=int(row[8]),
            updating_total=len(items) - labelable,
            training_evidence_v2_total=int(row[9]),
        )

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
        self._assert_idle_connection()
        try:
            with self._connection:
                self._connection.execute("BEGIN IMMEDIATE")
                self._validate_current_evaluation(listing_id, deal_evaluation_id, label)
                self._insert_event(
                    listing_id, deal_evaluation_id, label, reason, normalized_notes, timestamp
                )
        except sqlite3.Error as error:
            raise PersistenceError("Unable to save rating feedback") from error

    def confirm_previous_rating(
        self,
        listing_id: str,
        deal_evaluation_id: int,
        human_label_event_id: int,
    ) -> None:
        """Append the displayed prior HUMAN decision to the exact current evaluation."""
        if type(deal_evaluation_id) is not int or deal_evaluation_id <= 0:
            raise ValueError("A displayed deal evaluation ID is required")
        if type(human_label_event_id) is not int or human_label_event_id <= 0:
            raise ValueError("A displayed previous human event ID is required")
        self._assert_idle_connection()
        try:
            with self._connection:
                self._connection.execute("BEGIN IMMEDIATE")
                previous = self._connection.execute(
                    """SELECT id, label, reason_code, notes, deal_evaluation_id
                       FROM listing_label_events
                       WHERE listing_id = ?
                         AND id = (
                           SELECT MAX(id) FROM listing_label_events WHERE listing_id = ?
                         )""",
                    (listing_id, listing_id),
                ).fetchone()
                if (
                    previous is None
                    or previous[0] != human_label_event_id
                    or previous[4] is None
                    or previous[4] == deal_evaluation_id
                ):
                    raise ValueError("Previous rating changed; refresh before confirming")
                previous_eval = self._connection.execute(
                    "SELECT provenance_json FROM deal_evaluations WHERE id = ? AND listing_id = ?",
                    (previous[4], listing_id),
                ).fetchone()
                current = self._validate_current_evaluation(
                    listing_id, deal_evaluation_id, ListingLabel(str(previous[1]))
                )
                if previous_eval is None or not same_material_listing_facts(
                    previous_eval[0], current[3], listing_id
                ):
                    raise ValueError("Listing facts changed; rate the listing again")
                self._insert_event(
                    listing_id,
                    deal_evaluation_id,
                    ListingLabel(str(previous[1])),
                    LabelReason(str(previous[2])),
                    str(previous[3]) if previous[3] is not None else "",
                    datetime.now(UTC).isoformat(timespec="seconds"),
                )
        except sqlite3.Error as error:
            raise PersistenceError("Unable to save rating feedback") from error

    def _assert_idle_connection(self) -> None:
        if self._connection.in_transaction:
            raise PersistenceError("Rating feedback requires an idle SQLite connection")

    def _validate_current_evaluation(
        self, listing_id: str, deal_evaluation_id: int, label: ListingLabel
    ) -> tuple[object, ...]:
        eligible = self._connection.execute(
            f"""SELECT 1 FROM advertisements AS a
                LEFT JOIN market_summaries AS m ON m.listing_id = a.listing_id
                LEFT JOIN sellers AS s ON s.internal_id = a.seller_id
                WHERE a.listing_id = ? AND a.status = 'active'
                  AND NOT EXISTS (SELECT 1 FROM listing_archives AS archive
                                  WHERE archive.listing_id = a.listing_id)
                  AND ({_VISIBLE_CANDIDATE_SQL})""",
            (listing_id,),
        ).fetchone()
        if eligible is None:
            raise ValueError("Only seller-eligible listings can be labelled")
        evaluation = self._connection.execute(
            f"""SELECT e.listing_id, e.eligible, e.band, e.provenance_json,
                       {CURRENT_SOURCE_COLUMNS}
                FROM deal_evaluations AS e
                JOIN advertisements AS a ON a.listing_id = e.listing_id
                LEFT JOIN market_summaries AS m ON m.listing_id = a.listing_id
                {CURRENT_SOURCE_JOINS}
                WHERE e.id = ?""",
            (deal_evaluation_id,),
        ).fetchone()
        if evaluation is None or evaluation[0] != listing_id:
            raise ValueError("Displayed evaluation does not belong to this listing")
        if evaluation[1] != 1 or evaluation[2] not in {item.value for item in ListingLabel}:
            raise ValueError("Displayed evaluation is not eligible for review")
        if supported_current_evidence(evaluation[3], listing_id) is None:
            raise ValueError("A current evaluation with supported evidence is required")
        if not current_evidence_is_current(evaluation[3], listing_id, evaluation[4:]):
            raise ValueError("Displayed evaluation is stale; refresh before labelling")
        return tuple(evaluation)

    def _insert_event(
        self,
        listing_id: str,
        deal_evaluation_id: int,
        label: ListingLabel,
        reason: LabelReason,
        notes: str,
        timestamp: str,
    ) -> None:
        self._connection.execute(
            """INSERT INTO listing_label_events (
                   listing_id, deal_evaluation_id, label, reason_code, notes, labelled_at
               ) VALUES (?, ?, ?, ?, ?, ?)""",
            (listing_id, deal_evaluation_id, label.value, reason.value, notes or None, timestamp),
        )


def _feedback_item(row: tuple[object, ...]) -> RatingFeedbackItem:
    evidence = supported_current_evidence(row[9], str(row[0]))
    candidate = evidence["candidate"] if evidence is not None else {}
    assert isinstance(candidate, dict)
    can_label = (
        evidence is not None
        and row[8] == 1
        and row[5] in ListingLabel
        and current_evidence_is_current(row[9], str(row[0]), row[14:21])
    )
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
        can_label=can_label,
        label=None if row[10] is None else ListingLabel(str(row[10])),
        reason=None if row[11] is None else LabelReason(str(row[11])),
        notes=_optional_text(row[12]),
        human_deal_evaluation_id=_optional_int(row[13]),
        human_label_event_id=_optional_int(row[21]),
        can_confirm_previous_rating=(
            row[13] is not None
            and row[13] != row[6]
            and row[21] is not None
            and row[22] is not None
            and can_label
            and same_material_listing_facts(row[22], row[9], str(row[0]))
        ),
    )


def _optional_text(value: object) -> str | None:
    return None if value is None else str(value)


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int):
        raise PersistenceError("SQLite returned a non-integer rating feedback value")
    return value

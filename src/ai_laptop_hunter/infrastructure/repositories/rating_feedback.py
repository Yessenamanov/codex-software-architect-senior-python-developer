"""Append-only user labels used to calibrate the future rating policy."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import cast

from ai_laptop_hunter.domain.deal_evaluation import DealBand
from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.personalization import ListingLabel as ListingLabel
from ai_laptop_hunter.infrastructure.repositories.deal_evaluations import (
    EVALUATION_EVIDENCE_SCHEMA_VERSION,
)
from ai_laptop_hunter.infrastructure.repositories.private_scope import (
    PRIVATE_SELLER_ALLOWED_SQL,
    PRIVATE_SELLER_ELIGIBILITY_SQL,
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

    @property
    def labelable_total(self) -> int:
        return self.eligible_total


# Read and write inspect the same source projection in one SQLite statement. A batch
# for another city (or an empty/failed batch) cannot supersede this listing's evaluation.
_CURRENT_SOURCE_JOINS = """
    LEFT JOIN listing_snapshots AS snapshot
      ON snapshot.id = a.current_snapshot_id
      AND snapshot.listing_id = a.listing_id
    LEFT JOIN market_summaries AS m ON m.listing_id = a.listing_id
    LEFT JOIN sellers AS s ON s.internal_id = a.seller_id
    LEFT JOIN analysis_runs AS r ON r.id = (
        SELECT MAX(id) FROM analysis_runs
        WHERE snapshot_id = snapshot.id
    )
"""
_CURRENT_SOURCE_COLUMNS = f"""
    e.id = (SELECT MAX(id) FROM deal_evaluations WHERE listing_id = a.listing_id)
      AND e.snapshot_id = snapshot.id
      AND e.market_run_id = m.last_run_id
      AND m.source_scope = 'private_verified'
      AND {PRIVATE_SELLER_ALLOWED_SQL}
      AND a.title IS snapshot.title
      AND a.description IS snapshot.description
      AND a.current_price_minor IS snapshot.price_minor
      AND a.currency_code IS snapshot.currency_code,
    json_object(
        'snapshot_id', e.snapshot_id, 'market_run_id', m.last_run_id,
        'eligibility_status', {PRIVATE_SELLER_ELIGIBILITY_SQL},
        'source_scope', m.source_scope,
        'city_key', m.city_key, 'currency_code', m.currency_code,
        'asking_price_minor', CASE WHEN m.currency_code = 'KZT' THEN m.asking_price_minor END,
        'hardware', json_object(
            'cpu', m.cpu, 'gpu', m.gpu, 'gpu_kind', m.gpu_kind,
            'ram_gb', m.ram_gb, 'ssd_gb', m.ssd_gb, 'brand', m.brand,
            'family', m.family, 'device_class', m.device_class, 'exact_model_key', m.exact_model_key
        ),
        'summary_parser_version', m.parser_version,
        'summary_catalog_version', m.catalog_version,
        'summary_knowledge_version', m.knowledge_version,
        'summary_evidence_quality', m.evidence_quality
    ),
    NULL, NULL, NULL,
    r.analyzer_version, r.extracted_attributes_json
"""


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
                   {_CURRENT_SOURCE_COLUMNS}
            FROM advertisements AS a
            LEFT JOIN latest ON latest.listing_id = a.listing_id
            LEFT JOIN deal_evaluations AS e ON e.id = (
                SELECT MAX(id) FROM deal_evaluations
                WHERE listing_id = a.listing_id
            )
            LEFT JOIN deal_evaluation_batches AS b ON b.id = e.batch_id
            {_CURRENT_SOURCE_JOINS}
            WHERE a.status = 'active'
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
                COALESCE(SUM(label = 'bad'), 0)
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
        if self._connection.in_transaction:
            raise PersistenceError("Rating feedback requires an idle SQLite connection")
        try:
            with self._connection:
                self._connection.execute("BEGIN IMMEDIATE")
                eligible = self._connection.execute(
                    f"""
                    SELECT 1 FROM advertisements AS a
                    LEFT JOIN market_summaries AS m ON m.listing_id = a.listing_id
                    LEFT JOIN sellers AS s ON s.internal_id = a.seller_id
                    WHERE a.listing_id = ? AND a.status = 'active'
                      AND ({_VISIBLE_CANDIDATE_SQL})
                    """,
                    (listing_id,),
                ).fetchone()
                if eligible is None:
                    raise ValueError("Only seller-eligible listings can be labelled")
                evaluation = self._connection.execute(
                    f"""SELECT e.listing_id, e.eligible, e.band, e.provenance_json,
                               {_CURRENT_SOURCE_COLUMNS}
                        FROM deal_evaluations AS e
                        JOIN advertisements AS a
                          ON a.listing_id = e.listing_id
                        {_CURRENT_SOURCE_JOINS}
                        WHERE e.id = ?""",
                    (deal_evaluation_id,),
                ).fetchone()
                if evaluation is None or evaluation[0] != listing_id:
                    raise ValueError("Displayed evaluation does not belong to this listing")
                if evaluation[1] != 1 or evaluation[2] not in {
                    label.value for label in ListingLabel
                }:
                    raise ValueError("Displayed evaluation is not eligible for review")
                evidence = _supported_evidence(evaluation[3], listing_id)
                if evidence is None:
                    raise ValueError("A current evaluation with supported evidence is required")
                if not _fresh_evidence(evidence, evaluation[4:]):
                    raise ValueError("Displayed evaluation is stale; refresh before labelling")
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
        can_label=(
            evidence is not None
            and row[8] == 1
            and row[5] in ListingLabel
            and _fresh_evidence(evidence, row[14:])
        ),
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


def _fresh_evidence(evidence: dict[str, object], current: tuple[object, ...]) -> bool:
    """Prove target source equivalence, without recalculating deal/market/condition policy.

    This does not fingerprint the mutable comparable pool or current settings/assets.
    Those changes are represented once a new evaluation for this listing is persisted.
    """
    if current[0] != 1:
        return False
    candidate = cast(dict[str, object], evidence["candidate"])
    seller = cast(dict[str, object], evidence["seller"])
    condition = cast(dict[str, object], evidence["condition"])
    source = json.loads(str(current[1]))
    # Only source-proven private observations can support current human labels.
    # The shared effective seller projection ignores automatic behavioral scores,
    # while its explicit blacklist decision remains an evaluation input.
    if source.get("source_scope") != "private_verified":
        return False
    if any(key not in candidate or candidate[key] != value for key, value in source.items()):
        return False
    seller_fields = ("seller_type", "commercial_score", "commercial_confidence")
    if any(
        key not in seller or seller[key] != value
        for key, value in zip(seller_fields, current[2:5], strict=True)
    ):
        return False
    if "analyzer_version" not in condition or condition["analyzer_version"] != current[5]:
        return False
    payload = current[6]
    if "source_sha256" not in condition:
        # Checkpoint evidence can prove absence of analysis, but not identity of parsed input.
        return current[5] is None and payload is None
    digest = (
        hashlib.sha256(payload.encode("utf-8")).hexdigest() if isinstance(payload, str) else None
    )
    return condition["source_sha256"] == digest


def _optional_text(value: object) -> str | None:
    return None if value is None else str(value)


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int):
        raise PersistenceError("SQLite returned a non-integer rating feedback value")
    return value

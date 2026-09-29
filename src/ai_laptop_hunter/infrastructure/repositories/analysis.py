"""Transactional persistence for versioned listing-analysis results."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC

from ai_laptop_hunter.domain.analysis import AnalysisRecord
from ai_laptop_hunter.domain.errors import PersistenceError


class SQLiteAnalysisRepository:
    """Append analysis evidence and update its current listing projection atomically."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def record(self, analysis: AnalysisRecord) -> int:
        """Persist one run only when its snapshot belongs to the same listing."""
        try:
            with self._connection:
                self._validate_snapshot_identity(analysis.listing_id, analysis.snapshot_id)
                existing_run_id = self._existing_run_id(analysis)
                if existing_run_id is not None:
                    return existing_run_id
                run_id = self._insert_run(analysis)
                self._update_projection(analysis)
                return run_id
        except sqlite3.Error as error:
            raise PersistenceError("Unable to persist listing analysis") from error

    def _existing_run_id(self, analysis: AnalysisRecord) -> int | None:
        row = self._connection.execute(
            """
            SELECT id FROM analysis_runs
            WHERE snapshot_id = ? AND analyzer_version = ? AND rating_version = ?
            ORDER BY id LIMIT 1
            """,
            (analysis.snapshot_id, analysis.analyzer_version, analysis.rating_version),
        ).fetchone()
        return None if row is None else int(row[0])

    def _validate_snapshot_identity(self, listing_id: str, snapshot_id: int) -> None:
        row = self._connection.execute(
            "SELECT listing_id FROM listing_snapshots WHERE id = ?", (snapshot_id,)
        ).fetchone()
        if row is None or str(row[0]) != listing_id:
            raise PersistenceError("Analysis snapshot does not belong to its listing")

    def _insert_run(self, analysis: AnalysisRecord) -> int:
        completed_at = analysis.completed_at.astimezone(UTC).isoformat(timespec="seconds")
        cursor = self._connection.execute(
            """
            INSERT INTO analysis_runs (
                listing_id, snapshot_id, analyzer_version, rating_version, completed_at,
                confidence, rating, explanation_json, extracted_attributes_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                analysis.listing_id,
                analysis.snapshot_id,
                analysis.analyzer_version,
                analysis.rating_version,
                completed_at,
                analysis.confidence,
                analysis.rating,
                _explanation_json(analysis),
                _attributes_json(analysis),
            ),
        )
        if cursor.lastrowid is None:
            raise PersistenceError("SQLite did not return the analysis-run identifier")
        return int(cursor.lastrowid)

    def _update_projection(self, analysis: AnalysisRecord) -> None:
        facts = {fact.field: fact.value for fact in analysis.extracted.facts}
        gpu = analysis.extracted.gpu_model
        knowledge = analysis.knowledge
        completed_at = analysis.completed_at.astimezone(UTC).isoformat(timespec="seconds")
        cursor = self._connection.execute(
            """
            UPDATE advertisements SET
                manufacturer = ?, product_line = ?, model = ?, cpu = ?,
                integrated_gpu = COALESCE(?, integrated_gpu),
                discrete_gpu = COALESCE(?, discrete_gpu), ram_gb = ?, ssd_gb = ?,
                analysis_notes = ?, ocr_character_count = ?, rating = ?,
                analysis_confidence = ?, rating_calculated_at = ?
            WHERE listing_id = ?
            """,
            (
                None if knowledge is None else knowledge.manufacturer,
                None if knowledge is None else knowledge.product_line,
                None if knowledge is None else knowledge.model,
                facts.get("cpu"),
                gpu.canonical if gpu is not None and gpu.kind == "integrated" else None,
                gpu.canonical if gpu is not None and gpu.kind == "discrete" else None,
                _optional_integer(facts.get("ram_gb"), "ram_gb", minimum=1),
                _optional_integer(facts.get("ssd_gb"), "ssd_gb", minimum=0),
                _analysis_notes(analysis),
                analysis.ocr_character_count,
                analysis.rating,
                analysis.confidence,
                None if analysis.rating is None else completed_at,
                analysis.listing_id,
            ),
        )
        if cursor.rowcount != 1:
            raise PersistenceError("Analysis listing does not exist")


def _attributes_json(analysis: AnalysisRecord) -> str:
    payload = {
        "facts": [
            {"field": fact.field, "value": fact.value, "source": fact.source.value}
            for fact in analysis.extracted.facts
        ],
        "condition_evidence": (
            None if analysis.condition is None else analysis.condition.to_json_value()
        ),
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _explanation_json(analysis: AnalysisRecord) -> str:
    knowledge = analysis.knowledge
    payload = {
        "conflicting_fields": list(analysis.extracted.conflicting_fields),
        "knowledge": (
            None
            if knowledge is None
            else {
                "schema_version": analysis.knowledge_schema_version,
                "manufacturer": knowledge.manufacturer,
                "product_line": knowledge.product_line,
                "model": knowledge.model,
                "source_urls": list(knowledge.source_urls),
            }
        ),
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _analysis_notes(analysis: AnalysisRecord) -> str | None:
    if not analysis.extracted.conflicting_fields:
        return None
    return "Conflicting evidence: " + ", ".join(analysis.extracted.conflicting_fields)


def _optional_integer(value: str | None, field: str, *, minimum: int) -> int | None:
    if value is None:
        return None
    try:
        parsed = int(value)
    except ValueError as error:
        raise PersistenceError(f"Analyzed {field} is not an integer") from error
    if parsed < minimum:
        raise PersistenceError(f"Analyzed {field} is below its supported minimum")
    return parsed

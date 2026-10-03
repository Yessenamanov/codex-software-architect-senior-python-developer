"""Exact current detail identity across deduplication, evaluation and retention."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from datetime import timedelta
from importlib.resources import files
from pathlib import Path

import pytest
from test_deal_evaluation_persistence import NOW, _condition_analysis, _service, _setup
from test_rating_feedback import _observation

from ai_laptop_hunter.application.source_retention import SourceRetentionService
from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.infrastructure.migrations.runner import apply_migrations
from ai_laptop_hunter.infrastructure.repositories.deal_evaluations import (
    SQLiteDealEvaluationRepository,
)
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.repositories.rating_feedback import (
    LabelReason,
    ListingLabel,
    SQLiteRatingFeedbackRepository,
)
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def _pointer(connection: sqlite3.Connection, listing_id: str = "target") -> int | None:
    row = connection.execute(
        "SELECT current_snapshot_id FROM advertisements WHERE listing_id = ?", (listing_id,)
    ).fetchone()
    assert row is not None
    return None if row[0] is None else int(row[0])


def test_ingestion_reuses_exact_current_snapshot_without_duplicate_rows(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "ingestion.sqlite3")
    try:
        repository = SQLiteListingRepository(connection)
        original = _observation("target")
        first = repository.record_observation(original)
        assert _pointer(connection) == first.snapshot_id
        repeated = repository.record_observation(replace(original, observed_at=NOW))
        assert not repeated.created_snapshot
        assert _pointer(connection) == repeated.snapshot_id == first.snapshot_id
        second = repository.record_observation(replace(original, description="Changed detail"))
        assert second.snapshot_id > first.snapshot_id
        assert _pointer(connection) == second.snapshot_id
        reverted = repository.record_observation(original)
        assert _pointer(connection) == reverted.snapshot_id == first.snapshot_id
        assert not reverted.created_snapshot
        assert connection.execute("SELECT COUNT(*) FROM listing_snapshots").fetchone() == (2,)
        assert connection.execute("SELECT COUNT(*) FROM analysis_jobs").fetchone() == (2,)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()


def test_pointer_write_failure_rolls_back_observation_and_new_snapshot(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "atomic.sqlite3")
    try:
        repository = SQLiteListingRepository(connection)
        original = _observation("target")
        first = repository.record_observation(original)
        connection.execute(
            """CREATE TRIGGER reject_current_pointer BEFORE UPDATE OF current_snapshot_id
               ON advertisements BEGIN SELECT RAISE(ABORT, 'pointer failure'); END"""
        )
        connection.commit()
        with pytest.raises(PersistenceError, match="listing observation"):
            repository.record_observation(replace(original, title="Changed title"))
        assert _pointer(connection) == first.snapshot_id
        assert connection.execute("SELECT title FROM advertisements").fetchone() == (
            original.title,
        )
        assert connection.execute("SELECT COUNT(*) FROM listing_snapshots").fetchone() == (1,)
        assert connection.execute("SELECT COUNT(*) FROM analysis_jobs").fetchone() == (1,)
        assert not connection.in_transaction
    finally:
        connection.close()


@pytest.mark.parametrize("change", ["description", "photos"])
def test_reversion_evaluates_original_snapshot_condition_and_becomes_labelable(
    tmp_path: Path, change: str
) -> None:
    connection = initialize_database(tmp_path / "evaluation.sqlite3")
    try:
        _setup(connection)
        listings = SQLiteListingRepository(connection)
        original = _observation("target")
        first = listings.record_observation(original)
        _condition_analysis(connection, first.snapshot_id, "полностью исправен")
        changed = replace(
            original,
            description="экран разбит" if change == "description" else original.description,
            photo_urls=("https://example.invalid/changed.jpg",)
            if change == "photos" else original.photo_urls,
            observed_at=NOW,
        )
        second = listings.record_observation(changed)
        _condition_analysis(connection, second.snapshot_id, "экран разбит")
        service = _service(connection)
        assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW)
        feedback = SQLiteRatingFeedbackRepository(connection)
        displayed = next(i for i in feedback.list_candidates() if i.listing_id == "target")
        assert displayed.can_label and displayed.deal_evaluation_id is not None
        assert displayed.system_band == "bad"
        assert listings.record_observation(original).snapshot_id == first.snapshot_id
        inputs = SQLiteDealEvaluationRepository(connection).current_inputs(("Экибастуз",))
        assert len(inputs) == 1 and inputs[0].snapshot_id == first.snapshot_id
        assert connection.execute(
            "SELECT MAX(id) FROM listing_snapshots WHERE listing_id = 'target'"
        ).fetchone() == (second.snapshot_id,)
        assert not next(i for i in feedback.list_candidates() if i.listing_id == "target").can_label
        with pytest.raises(ValueError, match="stale"):
            feedback.record(
                "target", displayed.deal_evaluation_id, ListingLabel.BAD, LabelReason.OTHER
            )
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (0,)
        assert service.execute(enabled_cities=("Экибастуз",), as_of=NOW + timedelta(minutes=1))
        fresh = next(i for i in feedback.list_candidates() if i.listing_id == "target")
        assert fresh.can_label and fresh.deal_evaluation_id is not None
        assert fresh.system_band != "bad"
        evidence = json.loads(connection.execute(
            "SELECT provenance_json FROM deal_evaluations WHERE id = ?",
            (fresh.deal_evaluation_id,),
        ).fetchone()[0])["evaluation_evidence"]
        assert evidence["candidate"]["snapshot_id"] == first.snapshot_id
        assert evidence["condition"]["source"] == "explicit_clean_seller_claim"
        feedback.record("target", fresh.deal_evaluation_id, ListingLabel.HOT, LabelReason.CONDITION)
        feedback.record(
            "target", fresh.deal_evaluation_id, ListingLabel.POTENTIAL, LabelReason.PRICE
        )
        assert connection.execute(
            "SELECT deal_evaluation_id FROM listing_label_events ORDER BY id"
        ).fetchall() == [(fresh.deal_evaluation_id,), (fresh.deal_evaluation_id,)]
    finally:
        connection.close()


def test_null_current_identity_excludes_new_evaluations_and_labels_then_recovers(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "legacy.sqlite3")
    try:
        _setup(connection)
        _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        feedback = SQLiteRatingFeedbackRepository(connection)
        displayed = next(i for i in feedback.list_candidates() if i.listing_id == "target")
        assert displayed.can_label and displayed.deal_evaluation_id is not None
        connection.execute("UPDATE advertisements SET current_snapshot_id = NULL")
        connection.commit()
        assert SQLiteDealEvaluationRepository(connection).current_inputs(("Экибастуз",)) == ()
        assert SQLiteListingRepository(connection).count_current() == 5
        assert not next(i for i in feedback.list_candidates() if i.listing_id == "target").can_label
        with pytest.raises(ValueError, match="stale"):
            feedback.record(
                "target", displayed.deal_evaluation_id, ListingLabel.HOT, LabelReason.OTHER
            )
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (0,)
        assert _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        assert connection.execute("SELECT COUNT(*) FROM deal_evaluations").fetchone() == (1,)
        observed = SQLiteListingRepository(connection).record_observation(_observation("target"))
        assert _pointer(connection) == observed.snapshot_id
        assert _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        assert next(i for i in feedback.list_candidates() if i.listing_id == "target").can_label
    finally:
        connection.close()


def test_retention_and_restore_preserve_pointer_to_reused_older_snapshot(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "retention.sqlite3")
    try:
        listings = SQLiteListingRepository(connection)
        original = _observation("target")
        first = listings.record_observation(original)
        second = listings.record_observation(replace(original, description="Changed detail"))
        retention = SourceRetentionService(connection, enabled=True, source_evidence_days=1)
        retention.redact_expired(now=NOW + timedelta(days=2))
        assert _pointer(connection) == second.snapshot_id
        assert connection.execute("SELECT COUNT(*) FROM listing_snapshots").fetchone() == (2,)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        restored = listings.record_observation(
            replace(original, observed_at=NOW + timedelta(days=3))
        )
        assert _pointer(connection) == restored.snapshot_id == first.snapshot_id
        assert not restored.created_snapshot
        assert connection.execute(
            "SELECT title, description, source_redacted_at FROM listing_snapshots WHERE id = ?",
            (first.snapshot_id,),
        ).fetchone() == (original.title, original.description, None)
        assert connection.execute("SELECT COUNT(*) FROM analysis_jobs").fetchone() == (2,)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()


def test_pointer_to_another_listing_is_not_current_evidence(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "ownership.sqlite3")
    try:
        _setup(connection)
        _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        feedback = SQLiteRatingFeedbackRepository(connection)
        displayed = next(i for i in feedback.list_candidates() if i.listing_id == "target")
        assert displayed.can_label and displayed.deal_evaluation_id is not None
        other = SQLiteListingRepository(connection).record_observation(_observation("comparable-0"))
        # A single-column FK proves existence; consumers also prove listing ownership.
        connection.execute(
            "UPDATE advertisements SET current_snapshot_id = ? WHERE listing_id = 'target'",
            (other.snapshot_id,),
        )
        connection.commit()
        inputs = SQLiteDealEvaluationRepository(connection).current_inputs(("Экибастуз",))
        assert all(item.listing_id != "target" for item in inputs)
        assert not next(i for i in feedback.list_candidates() if i.listing_id == "target").can_label
        with pytest.raises(ValueError, match="stale"):
            feedback.record(
                "target", displayed.deal_evaluation_id, ListingLabel.HOT, LabelReason.OTHER
            )
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (0,)
    finally:
        connection.close()


def test_upgrade_0013_preserves_data_without_guessing_current_snapshot(tmp_path: Path) -> None:
    connection = sqlite3.connect(tmp_path / "upgrade.sqlite3")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("CREATE TABLE schema_migrations (version TEXT PRIMARY KEY)")
    migrations = files("ai_laptop_hunter.infrastructure.migrations")
    try:
        for migration in sorted(migrations.iterdir(), key=lambda item: item.name):
            if not migration.name.endswith(".sql") or migration.name >= "0014_":
                continue
            connection.executescript(migration.read_text(encoding="utf-8"))
            connection.execute("INSERT INTO schema_migrations VALUES (?)", (migration.name,))
            connection.commit()
        connection.execute(
            """INSERT INTO advertisements (
                listing_id, source_url, title, first_seen_at, last_seen_at, status
            ) VALUES ('target', 'https://example.invalid/target', 'A', 't', 't', 'active')"""
        )
        connection.executemany(
            """INSERT INTO listing_snapshots (
                id, listing_id, observed_at, content_hash, title, photo_urls_json
            ) VALUES (?, 'target', 't', ?, ?, '[]')""",
            [(11, "A", "A"), (21, "B", "B")],
        )
        connection.commit()
        legacy_ad_columns = ", ".join(
            str(row[1]) for row in connection.execute("PRAGMA table_info(advertisements)")
        )
        before_ad = connection.execute("SELECT * FROM advertisements").fetchall()
        before_snapshots = connection.execute("SELECT * FROM listing_snapshots").fetchall()
        apply_migrations(connection)
        assert connection.execute(
            f"SELECT {legacy_ad_columns} FROM advertisements"
        ).fetchall() == before_ad
        assert connection.execute("SELECT * FROM listing_snapshots").fetchall() == before_snapshots
        assert _pointer(connection) is None
        assert connection.execute(
            "SELECT version FROM schema_migrations ORDER BY version DESC LIMIT 1"
        ).fetchone() == ("0016_private_market_provenance.sql",)
        foreign_keys = connection.execute("PRAGMA foreign_key_list(advertisements)").fetchall()
        assert any(
            row[2:5] == ("listing_snapshots", "current_snapshot_id", "id") and row[6] == "RESTRICT"
            for row in foreign_keys
        )
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            connection.execute("UPDATE advertisements SET current_snapshot_id = 9999")
        connection.rollback()
        connection.execute("UPDATE advertisements SET current_snapshot_id = 11")
        connection.commit()
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            connection.execute("DELETE FROM listing_snapshots WHERE id = 11")
        connection.rollback()
        assert _pointer(connection) == 11
        apply_migrations(connection)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    finally:
        connection.close()

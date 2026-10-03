"""Persisted band transitions drive recoverable delivery intents."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from ai_laptop_hunter.application.notification_delivery import WindowsNotificationDispatcher
from ai_laptop_hunter.infrastructure.repositories.deal_evaluations import (
    SQLiteDealEvaluationRepository,
)
from ai_laptop_hunter.infrastructure.repositories.notifications import SQLiteNotificationRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.infrastructure.telegram.client import _message as telegram_message

NOW = datetime(2026, 9, 29, 12, tzinfo=UTC)


def _listing(connection: sqlite3.Connection) -> None:
    connection.execute(
        """INSERT INTO advertisements (
             listing_id, source_url, title, first_seen_at, last_seen_at, status,
             eligibility_status, rating
           ) VALUES ('listing', 'https://example.invalid/listing', 'Laptop', ?, ?,
                     'active', 'eligible', 92)""",
        (NOW.isoformat(), NOW.isoformat()),
    )
    connection.execute(
        """INSERT INTO market_summaries (
             listing_id, city_key, first_seen_at, last_seen_at, title_sha256,
             evidence_quality, parser_version, catalog_version, knowledge_version,
             last_run_id, search_bounds_known, bounded_newest_first, source_scope
           ) VALUES ('listing', 'ekibastuz', '2026-09-29', '2026-09-29', 'hash',
                     'ambiguous', 'test', '1', '1', 'test', 1, 0, 'private_verified')"""
    )
    connection.commit()


def _evaluation(
    connection: sqlite3.Connection, band: str, *, private_verified: bool = True
) -> int:
    batch_count = connection.execute("SELECT COUNT(*) FROM deal_evaluation_batches").fetchone()[0]
    batch = connection.execute(
        """INSERT INTO deal_evaluation_batches (
             evaluated_at, evaluator_version, policy_schema_version, policy_sha256,
             hardware_catalog_schema_version, hardware_catalog_sha256, scope_json, input_sha256
           ) VALUES (?, 'stage4b', '1', 'p', '1', 'c', '{}', ?)""",
        (
            NOW.isoformat(),
            f"batch-{batch_count}",
        ),
    ).lastrowid
    assert batch is not None
    evaluation = connection.execute(
        """INSERT INTO deal_evaluations (
             batch_id, listing_id, eligible, band, asking_price_minor,
             quick_sale_low_minor, quick_sale_base_minor, quick_sale_high_minor,
             margin_low_minor, margin_base_minor, margin_high_minor, liquidity,
             liquidity_source, condition_confidence, condition_risk, seller_risk,
             hard_reject_reasons_json, reserve_reasons_json, unknown_reasons_json,
             provenance_json
           ) VALUES (?, 'listing', 1, ?, 100000, 130000, 140000, 150000,
                     20000, 30000, 40000, 'fast', 'family_prior', 'medium',
                     'low', 'low', '[]', '[]', '[]',
                     ?)""",
        (batch, band, json.dumps({
            "evaluation_evidence": {"candidate": {"source_scope": "private_verified"}}
        } if private_verified else {})),
    ).lastrowid
    assert evaluation is not None
    connection.commit()
    return evaluation


def test_hot_transition_recovery_supersede_and_payload(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "hot.sqlite3")
    try:
        _listing(connection)
        evaluations = SQLiteDealEvaluationRepository(connection)
        queue = SQLiteNotificationRepository(connection)
        _evaluation(connection, "potential")
        assert not evaluations.reconcile_hot_notifications(NOW)
        assert connection.execute("SELECT COUNT(*) FROM notifications").fetchone()[0] == 0

        first_hot = _evaluation(connection, "hot")
        # Simulate a crash after the evaluation commit and before projection.
        assert evaluations.reconcile_hot_notifications(NOW)
        assert not evaluations.reconcile_hot_notifications(NOW)
        pending = queue.list_pending_windows()
        assert len(pending) == 1
        assert pending[0].deal_evaluation_id == first_hot
        assert pending[0].rating is None
        windows: list[str] = []

        def send_windows(_title: str, body: str) -> bool:
            windows.append(body)
            return True

        WindowsNotificationDispatcher(queue, send_windows).deliver_pending()
        assert "Быстрая продажа" in windows[0]
        assert "Маржа" in windows[0]
        assert "92/100" not in windows[0]
        telegram = queue.list_pending_telegram()[0]
        assert "Быстрая продажа" in telegram_message(telegram)
        assert "Рейтинг" not in telegram_message(telegram)

        _evaluation(connection, "hot")
        assert not evaluations.reconcile_hot_notifications(NOW)
        assert connection.execute("SELECT COUNT(*) FROM notifications").fetchone()[0] == 2
        _evaluation(connection, "ordinary")
        assert not evaluations.reconcile_hot_notifications(NOW)
        assert queue.list_pending_telegram() == []
        assert connection.execute(
            "SELECT superseded_at, failure_reason FROM notifications WHERE channel = 'telegram'"
        ).fetchone() == (NOW.isoformat(timespec="seconds"), None)

        second_hot = _evaluation(connection, "hot")
        assert evaluations.reconcile_hot_notifications(NOW)
        assert not evaluations.reconcile_hot_notifications(NOW)
        assert queue.list_pending_telegram()[0].deal_evaluation_id == second_hot
        assert connection.execute("SELECT rating FROM advertisements").fetchone() == (92,)
        connection.execute("UPDATE advertisements SET eligibility_status = 'filtered_commercial'")
        connection.commit()
        assert len(queue.list_pending_telegram()) == 1
    finally:
        connection.close()


def test_first_hot_creates_intents_ignoring_automatic_commercial_gate(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "first-hot.sqlite3")
    try:
        _listing(connection)
        first_hot = _evaluation(connection, "hot")
        repository = SQLiteDealEvaluationRepository(connection)
        connection.execute("UPDATE advertisements SET eligibility_status = 'filtered_commercial'")
        connection.commit()
        assert repository.reconcile_hot_notifications(NOW)
        assert connection.execute("SELECT COUNT(*) FROM notifications").fetchone() == (2,)

        connection.execute("UPDATE advertisements SET eligibility_status = 'eligible'")
        connection.commit()
        assert not repository.reconcile_hot_notifications(NOW)
        assert not repository.reconcile_hot_notifications(NOW)
        assert connection.execute(
            "SELECT channel, deal_evaluation_id FROM notifications ORDER BY channel"
        ).fetchall() == [("telegram", first_hot), ("windows", first_hot)]
    finally:
        connection.close()

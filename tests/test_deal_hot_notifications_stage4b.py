"""Persisted band transitions drive recoverable delivery intents."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from ai_laptop_hunter.application.notification_delivery import WindowsNotificationDispatcher
from ai_laptop_hunter.application.telegram_delivery import TelegramNotificationDispatcher
from ai_laptop_hunter.domain.notifications import PendingNotification
from ai_laptop_hunter.infrastructure.repositories.deal_evaluations import (
    SQLiteDealEvaluationRepository,
)
from ai_laptop_hunter.infrastructure.repositories.market_summaries import (
    SQLiteMarketSummaryRepository,
)
from ai_laptop_hunter.infrastructure.repositories.notifications import SQLiteNotificationRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.infrastructure.telegram.client import TelegramDeliveryError
from ai_laptop_hunter.infrastructure.telegram.client import _message as telegram_message
from ai_laptop_hunter.infrastructure.telegram.credentials import (
    TelegramCredentials,
    validated_telegram_token,
)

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
    snapshot_id = connection.execute(
        """INSERT INTO listing_snapshots (
            listing_id, observed_at, content_hash, title, photo_urls_json
        ) SELECT listing_id, last_seen_at, 'snapshot-listing', title, '[]'
          FROM advertisements WHERE listing_id='listing'"""
    ).lastrowid
    connection.execute(
        "UPDATE advertisements SET current_snapshot_id=? WHERE listing_id='listing'",
        (snapshot_id,),
    )
    connection.commit()


def _evaluation(
    connection: sqlite3.Connection,
    band: str,
    *,
    private_verified: bool = True,
    asking_price_minor: int = 100000,
    quick_sale_base_minor: int = 140000,
    margin_base_minor: int = 30000,
) -> int:
    snapshot_id = connection.execute(
        "SELECT current_snapshot_id FROM advertisements WHERE listing_id='listing'"
    ).fetchone()[0]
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
             batch_id, listing_id, snapshot_id, market_run_id, eligible, band, asking_price_minor,
             quick_sale_low_minor, quick_sale_base_minor, quick_sale_high_minor,
             margin_low_minor, margin_base_minor, margin_high_minor, liquidity,
             liquidity_source, condition_confidence, condition_risk, seller_risk,
             hard_reject_reasons_json, reserve_reasons_json, unknown_reasons_json,
             provenance_json
           ) VALUES (?, 'listing', ?, 'test', 1, ?, ?, ?, ?, ?,
                     20000, ?, 40000, 'fast', 'family_prior', 'medium',
                     'low', 'low', '[]', '[]', '[]',
                     ?)""",
        (
            batch, snapshot_id, band, asking_price_minor,
            quick_sale_base_minor - 10000, quick_sale_base_minor,
            quick_sale_base_minor + 10000, margin_base_minor,
            json.dumps(_evidence(connection, snapshot_id) if private_verified else {}),
        ),
    ).lastrowid
    assert evaluation is not None
    connection.commit()
    return evaluation


def _evidence(connection: sqlite3.Connection, snapshot_id: int) -> dict[str, object]:
    return {
        "evaluation_evidence": {
            "schema_version": "1",
            "candidate": {
                "listing_id": "listing", "city_key": "ekibastuz",
                "asking_price_minor": None, "currency_code": None,
                "economic_currency_code": "KZT", "price_unit": "minor",
                "hardware": {
                    "cpu": None, "gpu": None, "gpu_kind": None, "ram_gb": None,
                    "ssd_gb": None, "brand": None, "family": None,
                    "device_class": None, "exact_model_key": None,
                },
                "eligibility_status": "eligible", "snapshot_id": snapshot_id,
                "market_run_id": "test", "is_gaming": None,
                "market_dependency_sha256": SQLiteMarketSummaryRepository(
                    connection
                ).semantic_fingerprint("ekibastuz"),
                "known_charger_cost_minor": None, "known_extra_costs_minor": 0,
                "summary_parser_version": "test", "summary_catalog_version": "1",
                "summary_knowledge_version": "1", "summary_evidence_quality": "ambiguous",
                "summary_title_sha256": "hash",
                "source_scope": "private_verified",
            },
            "condition": {"analyzer_version": None},
            "seller": {
                "seller_type": None, "commercial_score": None,
                "commercial_confidence": None,
            },
            "market_estimate": None,
        }
    }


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


def test_pending_hot_transition_tracks_current_hot_payload_without_new_intent(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "hot-refresh-pending.sqlite3")
    try:
        _listing(connection)
        evaluations = SQLiteDealEvaluationRepository(connection)
        queue = SQLiteNotificationRepository(connection)
        _evaluation(connection, "potential")
        first_hot = _evaluation(connection, "hot")
        assert evaluations.reconcile_hot_notifications(NOW)

        second_hot = _evaluation(
            connection,
            "hot",
            asking_price_minor=120000,
            quick_sale_base_minor=165000,
            margin_base_minor=35000,
        )
        assert not evaluations.reconcile_hot_notifications(NOW)

        windows = queue.list_pending_windows()
        telegram = queue.list_pending_telegram()
        assert len(windows) == len(telegram) == 1
        assert windows[0].idempotency_key == f"deal_hot:{first_hot}:windows"
        assert telegram[0].idempotency_key == f"deal_hot:{first_hot}:telegram"
        for pending in (windows[0], telegram[0]):
            assert pending.deal_evaluation_id == second_hot
            assert pending.current_price_minor == 120000
            assert pending.quick_sale_base_minor == 165000
            assert pending.margin_base_minor == 35000
        assert connection.execute(
            "SELECT COUNT(*) FROM notifications WHERE notification_type='deal_hot'"
        ).fetchone() == (2,)

        delivered_windows: list[str] = []

        def send_window(_title: str, body: str) -> bool:
            delivered_windows.append(body)
            return True

        dispatcher = WindowsNotificationDispatcher(
            queue, send_window
        )
        assert dispatcher.deliver_pending().delivered == 1
        assert dispatcher.deliver_pending().delivered == 0
        assert len(delivered_windows) == 1
        assert "120 000 ₸" in delivered_windows[0]
        assert "155 000–175 000" in delivered_windows[0]
        assert "20 000–40 000" in delivered_windows[0]
    finally:
        connection.close()


def test_reconcile_recovers_missing_transition_projection_with_latest_payload(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "hot-refresh-recovery.sqlite3")
    try:
        _listing(connection)
        evaluations = SQLiteDealEvaluationRepository(connection)
        queue = SQLiteNotificationRepository(connection)
        _evaluation(connection, "potential")
        first_hot = _evaluation(connection, "hot")
        second_hot = _evaluation(
            connection,
            "hot",
            asking_price_minor=125000,
            quick_sale_base_minor=170000,
            margin_base_minor=40000,
        )

        assert evaluations.reconcile_hot_notifications(NOW)
        for pending in (*queue.list_pending_windows(), *queue.list_pending_telegram()):
            assert pending.idempotency_key.startswith(f"deal_hot:{first_hot}:")
            assert pending.deal_evaluation_id == second_hot
            assert pending.current_price_minor == 125000
            assert pending.quick_sale_base_minor == 170000
        assert len(queue.list_pending_windows()) == len(queue.list_pending_telegram()) == 1
    finally:
        connection.close()


def test_stale_hot_notification_is_not_deliverable_after_source_changes(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "hot-stale-source.sqlite3")
    try:
        _listing(connection)
        evaluations = SQLiteDealEvaluationRepository(connection)
        queue = SQLiteNotificationRepository(connection)
        first_hot = _evaluation(connection, "hot")
        assert evaluations.reconcile_hot_notifications(NOW)

        connection.execute(
            "UPDATE market_summaries SET asking_price_minor = 180000, currency_code = 'KZT' "
            "WHERE listing_id = 'listing'"
        )
        connection.commit()
        assert queue.list_pending_windows() == []
        assert queue.list_pending_telegram() == []
        assert connection.execute(
            "SELECT deal_evaluation_id, superseded_at FROM notifications "
            "WHERE idempotency_key = ?",
            (f"deal_hot:{first_hot}:telegram",),
        ).fetchone() == (first_hot, None)
    finally:
        connection.close()


def test_telegram_deferral_remains_retryable_with_refreshed_hot_economics(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "hot-telegram-retry.sqlite3")
    try:
        _listing(connection)
        evaluations = SQLiteDealEvaluationRepository(connection)
        queue = SQLiteNotificationRepository(connection)
        _evaluation(connection, "potential")
        first_hot = _evaluation(connection, "hot")
        assert evaluations.reconcile_hot_notifications(NOW)
        attempts: list[tuple[int | None, int | None, int | None]] = []

        class TelegramSender:
            def send_notification(
                self,
                _credentials: TelegramCredentials,
                notification: PendingNotification,
            ) -> None:
                attempts.append((
                    notification.current_price_minor,
                    notification.quick_sale_base_minor,
                    notification.margin_base_minor,
                ))
                if len(attempts) == 1:
                    raise TelegramDeliveryError("temporary outage", retryable=True)

        dispatcher = TelegramNotificationDispatcher(
            queue,
            TelegramSender(),
            TelegramCredentials(validated_telegram_token("12345:" + "a" * 30), "123"),
        )
        assert dispatcher.deliver_pending().deferred == 1
        assert queue.list_pending_telegram()[0].idempotency_key == f"deal_hot:{first_hot}:telegram"
        second_hot = _evaluation(
            connection,
            "hot",
            asking_price_minor=130000,
            quick_sale_base_minor=180000,
            margin_base_minor=50000,
        )
        assert not evaluations.reconcile_hot_notifications(NOW)
        assert queue.list_pending_telegram()[0].deal_evaluation_id == second_hot
        assert dispatcher.deliver_pending().delivered == 1
        assert dispatcher.deliver_pending().delivered == 0
        assert attempts == [(100000, 140000, 30000), (130000, 180000, 50000)]
        assert connection.execute(
            "SELECT COUNT(*) FROM notifications WHERE channel = 'telegram'"
        ).fetchone() == (1,)
    finally:
        connection.close()

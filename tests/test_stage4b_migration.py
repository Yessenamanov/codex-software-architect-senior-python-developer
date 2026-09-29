"""The notification link is additive over an existing Stage 4A database."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ai_laptop_hunter.infrastructure.migrations.runner import apply_migrations


def test_upgrade_0011_to_0012_preserves_history(tmp_path: Path) -> None:
    connection = sqlite3.connect(tmp_path / "upgrade.sqlite3")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute(
        "CREATE TABLE schema_migrations (version TEXT PRIMARY KEY, "
        "applied_at TEXT DEFAULT CURRENT_TIMESTAMP)"
    )
    migrations = (
        Path(__file__).parents[1]
        / "src"
        / "ai_laptop_hunter"
        / "infrastructure"
        / "migrations"
    )
    for migration in sorted(migrations.glob("*.sql")):
        if migration.name >= "0012_deal_hot_notifications.sql":
            break
        connection.executescript(migration.read_text(encoding="utf-8"))
        connection.execute("INSERT INTO schema_migrations(version) VALUES (?)", (migration.name,))
        connection.commit()
    connection.execute(
        """INSERT INTO advertisements (
             listing_id, source_url, title, first_seen_at, last_seen_at, status
           ) VALUES ('one', 'https://example.invalid/one', 'Laptop', 't', 't', 'active')"""
    )
    batch_id = connection.execute(
        """INSERT INTO deal_evaluation_batches (
             evaluated_at, evaluator_version, policy_schema_version, policy_sha256,
             hardware_catalog_schema_version, hardware_catalog_sha256, scope_json, input_sha256
           ) VALUES ('t', 'stage4a', '1', 'p', '1', 'c', '{}', 'old')"""
    ).lastrowid
    connection.execute(
        """INSERT INTO deal_evaluations (
             batch_id, listing_id, eligible, band, liquidity, liquidity_source,
             condition_confidence, condition_risk, seller_risk,
             hard_reject_reasons_json, reserve_reasons_json, unknown_reasons_json,
             provenance_json
           ) VALUES (?, 'one', 1, 'potential', 'unknown', 'unknown', 'low',
                     'unknown', 'unknown', '[]', '[]', '[]', '{}')""",
        (batch_id,),
    )
    for status in ("pending", "sent", "failed"):
        connection.execute(
            """INSERT INTO notifications (
                 listing_id, notification_type, channel, idempotency_key, status, created_at
               ) VALUES ('one', 'hot_listing', 'windows', ?, ?, 't')""",
            (f"legacy-{status}", status),
        )
    connection.commit()
    apply_migrations(connection)
    assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    assert connection.execute("SELECT COUNT(*) FROM deal_evaluations").fetchone() == (1,)
    assert connection.execute(
        "SELECT status, deal_evaluation_id, superseded_at FROM notifications ORDER BY id"
    ).fetchall() == [("pending", None, None), ("sent", None, None), ("failed", None, None)]
    connection.close()

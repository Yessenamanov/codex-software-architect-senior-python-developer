"""0012 -> 0013 preservation and SQLite-enforced append-only binding."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest

from ai_laptop_hunter.infrastructure.migrations.runner import apply_migrations
from ai_laptop_hunter.infrastructure.repositories.rating_feedback import (
    ListingLabel,
    SQLiteRatingFeedbackRepository,
)


def _upgrade(tmp_path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(tmp_path / "upgrade.sqlite3")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("CREATE TABLE schema_migrations (version TEXT PRIMARY KEY)")
    migrations = Path(__file__).parents[1] / "src/ai_laptop_hunter/infrastructure/migrations"
    for migration in sorted(migrations.glob("*.sql")):
        if migration.name.startswith("0013_"):
            break
        connection.executescript(migration.read_text(encoding="utf-8"))
        connection.execute("INSERT INTO schema_migrations(version) VALUES (?)", (migration.name,))
        connection.commit()
    connection.executemany(
        """INSERT INTO advertisements (
             listing_id, source_url, title, first_seen_at, last_seen_at, status, eligibility_status
           ) VALUES (?, ?, 'Legacy laptop', 't', 't',
                     'active', 'eligible')""",
        [("one", "https://example.invalid/one"), ("two", "https://example.invalid/two")],
    )
    connection.executemany(
        """INSERT INTO listing_label_events (id, listing_id, label, reason_code, notes, labelled_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        [
            (17, "one", "hot", "price", "Original note", "2026-09-01"),
            (51, "two", "ordinary", "other", None, "2026-09-02"),
        ],
    )
    connection.execute(
        """INSERT INTO deal_evaluation_batches (
            id, evaluated_at, evaluator_version, policy_schema_version, policy_sha256,
            hardware_catalog_schema_version, hardware_catalog_sha256, scope_json, input_sha256
        ) VALUES (1, 't', 'stage4b', '1', 'p', '1', 'c', '{}', 'old')"""
    )
    connection.execute(
        """INSERT INTO deal_evaluations (
            id, batch_id, listing_id, eligible, band, liquidity, liquidity_source,
            condition_confidence, condition_risk, seller_risk, hard_reject_reasons_json,
            reserve_reasons_json, unknown_reasons_json, provenance_json
        ) VALUES (1, 1, 'one', 1, 'ordinary', 'unknown', 'unknown', 'low', 'unknown', 'unknown',
                  '[]', '[]', '[]', '{}')"""
    )
    connection.commit()
    apply_migrations(connection)
    return connection


def test_upgrade_preserves_exact_legacy_data_and_projection(tmp_path: Path) -> None:
    connection = _upgrade(tmp_path)
    try:
        assert connection.execute("SELECT * FROM listing_label_events ORDER BY id").fetchall() == [
            (17, "one", "hot", "price", "Original note", "2026-09-01", None),
            (51, "two", "ordinary", "other", None, "2026-09-02", None),
        ]
        repository = SQLiteRatingFeedbackRepository(connection)
        items = {item.listing_id: item for item in repository.list_candidates()}
        assert items["one"].legacy_label and items["one"].label is ListingLabel.HOT
        assert items["one"].system_band == "ordinary" and not items["one"].can_label
        assert items["two"].deal_evaluation_id is None and not items["two"].can_label
        progress = repository.progress()
        assert (
            progress.event_total,
            progress.labelled_total,
            progress.bound_listing_total,
            progress.legacy_event_total,
        ) == (2, 2, 0, 2)
        assert (progress.hot, progress.potential, progress.ordinary, progress.bad) == (1, 0, 1, 0)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        fk = connection.execute("PRAGMA foreign_key_list(listing_label_events)").fetchall()
        assert any(
            row[2:5] == ("deal_evaluations", "deal_evaluation_id", "id") and row[6] == "RESTRICT"
            for row in fk
        )
        apply_migrations(connection)
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (2,)
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from ai_laptop_hunter.presentation.display import deal_band_label
        from ai_laptop_hunter.presentation.rating_feedback_panel import RatingFeedbackPanel

        app = QApplication.instance() or QApplication([])
        panel = RatingFeedbackPanel(repository)
        try:
            app.processEvents()
            headers = []
            for column in range(panel._table.columnCount()):
                header = panel._table.horizontalHeaderItem(column)
                assert header is not None
                headers.append(header.text())
            assert headers == [
                "Объявление", "Цена объявления", "Город", "Оценка системы",
                "Моя оценка", "Причина", "Дата оценки", "Актуальность оценки",
            ]
            human_column = headers.index("Моя оценка")
            freshness_column = headers.index("Актуальность оценки")
            assert panel._table.rowCount() == 2
            for row, item in enumerate(panel._items):
                human = panel._table.item(row, human_column)
                freshness = panel._table.item(row, freshness_column)
                assert human is not None and freshness is not None
                assert item.legacy_label
                assert human.text() == deal_band_label(items[item.listing_id].label)
                assert freshness.text() == "Оценка обновляется…"
                panel._table.selectRow(row)
                assert all(not button.isEnabled() for button in panel._label_buttons)
            assert "Старых оценок: 2" in panel._progress_text.text()
        finally:
            panel.close()
    finally:
        connection.close()


@pytest.mark.parametrize("listing_id,evaluation_id", [("one", None), ("two", 1), ("one", 999)])
def test_new_sql_event_requires_existing_matching_evaluation(
    tmp_path: Path,
    listing_id: str,
    evaluation_id: int | None,
) -> None:
    connection = _upgrade(tmp_path)
    try:
        with pytest.raises(sqlite3.IntegrityError, match="matching deal evaluation"):
            connection.execute(
                """INSERT INTO listing_label_events (
                    listing_id, label, reason_code, labelled_at, deal_evaluation_id
                ) VALUES (?, 'hot', 'price', 't', ?)""",
                (listing_id, evaluation_id),
            )
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (2,)
    finally:
        connection.close()


@pytest.mark.parametrize("recursive", [0, 1])
def test_sql_append_only_cannot_be_bypassed_by_replace(tmp_path: Path, recursive: int) -> None:
    connection = _upgrade(tmp_path)
    try:
        connection.execute(f"PRAGMA recursive_triggers = {recursive}")
        for sql in (
            "UPDATE listing_label_events SET label = 'bad' WHERE id = 17",
            "DELETE FROM listing_label_events WHERE id = 17",
            """INSERT OR REPLACE INTO listing_label_events (
                id, listing_id, label, reason_code, labelled_at, deal_evaluation_id
            ) VALUES (17, 'one', 'bad', 'other', 't', 1)""",
            "DELETE FROM deal_evaluations WHERE id = 1",
            "INSERT OR REPLACE INTO deal_evaluations SELECT * FROM deal_evaluations WHERE id = 1",
            # A new ID can still conflict on UNIQUE(batch_id, listing_id).
            """INSERT OR REPLACE INTO deal_evaluations (
                id, batch_id, listing_id, eligible, band, liquidity, liquidity_source,
                condition_confidence, condition_risk, seller_risk, hard_reject_reasons_json,
                reserve_reasons_json, unknown_reasons_json, provenance_json
            ) VALUES (55, 1, 'one', 1, 'hot', 'unknown', 'unknown', 'low', 'unknown', 'unknown',
                      '[]', '[]', '[]', '{}')""",
            "INSERT OR REPLACE INTO deal_evaluation_batches SELECT * FROM deal_evaluation_batches",
        ):
            with pytest.raises(sqlite3.IntegrityError, match="append-only"):
                connection.execute(sql)
            connection.rollback()
        for label in ("hot", "potential"):
            connection.execute(
                """INSERT INTO listing_label_events (
                    listing_id, label, reason_code, labelled_at, deal_evaluation_id
                ) VALUES ('one', ?, 'price', 't', 1)""",
                (label,),
            )
        connection.commit()
        assert connection.execute(
            "SELECT label FROM listing_label_events ORDER BY id"
        ).fetchall() == [
            ("hot",),
            ("ordinary",),
            ("hot",),
            ("potential",),
        ]
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert SQLiteRatingFeedbackRepository(connection).progress().bound_listing_total == 1
    finally:
        connection.close()

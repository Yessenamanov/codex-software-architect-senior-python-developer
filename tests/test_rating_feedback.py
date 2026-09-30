import json
import os
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from test_deal_evaluation_persistence import NOW, _insert, _service, _setup

from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.observations import ListingObservation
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


def test_feedback_keeps_events_and_uses_latest_label_for_progress(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "app.sqlite3")
    _insert(connection, "first", price=100_000, detail=True)
    _insert(connection, "second", price=100_000, detail=True)
    _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
    evaluation_id = int(
        connection.execute("SELECT id FROM deal_evaluations WHERE listing_id = 'first'").fetchone()[
            0
        ]
    )
    repository = SQLiteRatingFeedbackRepository(connection)

    repository.record(
        "first",
        evaluation_id,
        ListingLabel.POTENTIAL,
        LabelReason.PRICE,
        "Сначала показалось интересным",
        labelled_at=datetime(2026, 9, 1, tzinfo=UTC),
    )
    repository.record(
        "first",
        evaluation_id,
        ListingLabel.HOT,
        LabelReason.HARDWARE,
        "Проверил характеристики",
        labelled_at=datetime(2026, 9, 2, tzinfo=UTC),
    )

    items = {item.listing_id: item for item in repository.list_candidates()}
    progress = repository.progress()
    event_count = connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone()[0]
    connection.close()

    assert items["first"].label is ListingLabel.HOT
    assert items["first"].reason is LabelReason.HARDWARE
    assert items["first"].notes == "Проверил характеристики"
    assert items["second"].label is None
    assert progress.eligible_total == 2
    assert progress.labelled_total == 1
    assert (progress.hot, progress.potential, progress.ordinary, progress.bad) == (1, 0, 0, 0)
    assert event_count == 2


def test_feedback_rejects_filtered_listing(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "app.sqlite3")
    SQLiteListingRepository(connection).record_observation(_observation("filtered"))
    connection.execute(
        "UPDATE advertisements SET eligibility_status = 'filtered_commercial' "
        "WHERE listing_id = 'filtered'"
    )
    connection.commit()

    with pytest.raises(ValueError, match="seller-eligible"):
        SQLiteRatingFeedbackRepository(connection).record(
            "filtered", 1, ListingLabel.BAD, LabelReason.SELLER
        )

    assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (0,)
    connection.close()


def _prepare(connection: sqlite3.Connection) -> int:
    _setup(connection)
    _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
    return int(
        connection.execute(
            "SELECT id FROM deal_evaluations WHERE listing_id = 'target'"
        ).fetchone()[0]
    )


def _append_test_evaluation(
    connection: sqlite3.Connection,
    band: str,
    *,
    provenance: str | None = None,
    eligible: int = 1,
) -> int:
    """Controlled projection fixture with evidence from the real evaluator."""
    if provenance is None:
        provenance = str(
            connection.execute(
                "SELECT provenance_json FROM deal_evaluations WHERE listing_id = 'target' LIMIT 1"
            ).fetchone()[0]
        )
    batch_id = connection.execute(
        """INSERT INTO deal_evaluation_batches (
            evaluated_at, evaluator_version, policy_schema_version, policy_sha256,
            hardware_catalog_schema_version, hardware_catalog_sha256, scope_json, input_sha256
        ) VALUES (?, 'test-projection', '1', 'p', '1', 'c', '{}', 'test')""",
        (NOW.isoformat(),),
    ).lastrowid
    evaluation_id = connection.execute(
        """INSERT INTO deal_evaluations (
            batch_id, listing_id, eligible, band, asking_price_minor, liquidity, liquidity_source,
            condition_confidence, condition_risk, seller_risk, hard_reject_reasons_json,
            reserve_reasons_json, unknown_reasons_json, provenance_json
        ) VALUES (?, 'target', ?, ?, 100000, 'unknown', 'unknown', 'low', 'unknown', 'unknown',
                  '[]', '[]', '[]', ?)""",
        (batch_id, eligible, band if eligible else None, provenance),
    ).lastrowid
    connection.commit()
    assert evaluation_id is not None
    return evaluation_id


def test_exact_displayed_binding_after_newer_refresh_and_relabels(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "exact.sqlite3")
    try:
        evaluation_id = _prepare(connection)
        repository = SQLiteRatingFeedbackRepository(connection)
        displayed = next(
            item for item in repository.list_candidates() if item.listing_id == "target"
        )
        assert displayed.system_band == "potential" and displayed.label is None
        assert displayed.asking_price_minor == 100_000
        assert displayed.evaluated_at == NOW.isoformat(timespec="seconds")
        connection.execute("UPDATE market_summaries SET asking_price_minor = 90000")
        connection.commit()
        assert _service(connection).execute(
            enabled_cities=("Экибастуз",), as_of=NOW + timedelta(minutes=1)
        )
        for label in (ListingLabel.HOT, ListingLabel.POTENTIAL):
            repository.record(
                "target", evaluation_id, label, LabelReason.PRICE, "  Owner  ", labelled_at=NOW
            )
        assert connection.execute(
            "SELECT label, deal_evaluation_id, notes FROM listing_label_events ORDER BY id"
        ).fetchall() == [("hot", evaluation_id, "Owner"), ("potential", evaluation_id, "Owner")]
        latest = next(item for item in repository.list_candidates() if item.listing_id == "target")
        assert latest.label == ListingLabel.POTENTIAL
        assert latest.human_deal_evaluation_id == evaluation_id and not latest.legacy_label
        assert latest.deal_evaluation_id != evaluation_id
        progress = repository.progress()
        assert (
            progress.event_total,
            progress.labelled_total,
            progress.bound_listing_total,
            progress.legacy_event_total,
        ) == (2, 1, 1, 0)
    finally:
        connection.close()


@pytest.mark.parametrize("band", list(ListingLabel))
def test_all_bands_and_human_labels_without_system_side_effects(
    tmp_path: Path, band: ListingLabel
) -> None:
    connection = initialize_database(tmp_path / "bands.sqlite3")
    try:
        _prepare(connection)
        evaluation_id = _append_test_evaluation(connection, band.value)
        SQLiteDealEvaluationRepository(connection).reconcile_hot_notifications(NOW)
        tables = (
            "advertisements",
            "market_summaries",
            "deal_evaluations",
            "notifications",
            "deal_evaluation_batches",
            "analysis_jobs",
            "sellers",
        )
        before = {
            table: connection.execute(f"SELECT * FROM {table}").fetchall() for table in tables
        }
        repository = SQLiteRatingFeedbackRepository(connection)
        item = next(item for item in repository.list_candidates() if item.listing_id == "target")
        assert item.system_band == band.value and item.can_label and item.label is None
        repository.record("target", evaluation_id, ListingLabel.BAD, LabelReason.OTHER)
        repository.record("target", evaluation_id, band, LabelReason.OTHER)
        assert {
            table: connection.execute(f"SELECT * FROM {table}").fetchall() for table in tables
        } == before
        assert connection.execute(
            "SELECT label FROM listing_label_events ORDER BY id DESC LIMIT 1"
        ).fetchone() == (band.value,)
    finally:
        connection.close()


@pytest.mark.parametrize(
    "failure",
    ["wrong_listing", "missing", "ineligible", "removed", "legacy", "unsupported", "invalid_json"],
)
def test_invalid_binding_is_rejected(tmp_path: Path, failure: str) -> None:
    connection = initialize_database(tmp_path / "rejected.sqlite3")
    try:
        evaluation_id = _prepare(connection)
        listing_id = "target"
        if failure == "wrong_listing":
            listing_id = "comparable-0"
        elif failure == "missing":
            evaluation_id = 9999
        elif failure == "removed":
            connection.execute("UPDATE advertisements SET status = 'removed'")
            connection.commit()
        elif failure == "ineligible":
            evaluation_id = _append_test_evaluation(connection, "bad", eligible=0)
        else:
            payload = {
                "legacy": "{}",
                "unsupported": '{"evaluation_evidence":{"schema_version":"2"}}',
                "invalid_json": "invalid",
            }[failure]
            evaluation_id = _append_test_evaluation(connection, "ordinary", provenance=payload)
            item = next(
                item
                for item in SQLiteRatingFeedbackRepository(connection).list_candidates()
                if item.listing_id == "target"
            )
            assert not item.can_label
        with pytest.raises(ValueError):
            SQLiteRatingFeedbackRepository(connection).record(
                listing_id, evaluation_id, ListingLabel.HOT, LabelReason.PRICE
            )
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (0,)
        assert not connection.in_transaction
    finally:
        connection.close()


def test_validation_and_counts_keep_filtered_history(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "validation.sqlite3")
    try:
        evaluation_id = _prepare(connection)
        repository = SQLiteRatingFeedbackRepository(connection)
        with pytest.raises(ValueError, match="1000"):
            repository.record(
                "target", evaluation_id, ListingLabel.HOT, LabelReason.PRICE, "x" * 1001
            )
        with pytest.raises(ValueError, match="explicit human"):
            repository.record("target", evaluation_id, ListingLabel.HOT, "fake")  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="timezone"):
            repository.record(
                "target",
                evaluation_id,
                ListingLabel.HOT,
                LabelReason.PRICE,
                labelled_at=datetime(2026, 9, 1),
            )
        repository.record("target", evaluation_id, ListingLabel.HOT, LabelReason.PRICE)
        repository.record("target", evaluation_id, ListingLabel.BAD, LabelReason.CONDITION)
        connection.execute("UPDATE advertisements SET eligibility_status = 'filtered_blacklist'")
        connection.commit()
        progress = repository.progress()
        assert (progress.event_total, progress.labelled_total, progress.bound_listing_total) == (
            2,
            1,
            1,
        )
        assert progress.bad == 1 and progress.hot == 0
        assert repository.list_candidates() == []
    finally:
        connection.close()


def test_feedback_does_not_rollback_an_unrelated_open_transaction(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "pending.sqlite3")
    try:
        evaluation_id = _prepare(connection)
        connection.execute("UPDATE advertisements SET title = 'Pending owner update'")
        with pytest.raises(PersistenceError, match="idle SQLite connection"):
            SQLiteRatingFeedbackRepository(connection).record(
                "target", evaluation_id, ListingLabel.HOT, LabelReason.PRICE
            )
        assert connection.in_transaction
        assert connection.execute(
            "SELECT title FROM advertisements WHERE listing_id = 'target'"
        ).fetchone() == ("Pending owner update",)
        connection.rollback()
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (0,)
    finally:
        connection.close()


def test_qt_click_exact_binding_and_failure_no_false_success(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from ai_laptop_hunter.presentation.rating_feedback_panel import RatingFeedbackPanel
    from ai_laptop_hunter.presentation.theme import apply_application_theme

    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)
    apply_application_theme(app, Path(__file__).parents[1] / "resources/fonts/Inter-Variable.ttf")
    connection = initialize_database(tmp_path / "qt.sqlite3")
    displayed_id = _prepare(connection)
    panel = RatingFeedbackPanel(SQLiteRatingFeedbackRepository(connection))

    def cell_text(column: int) -> str:
        cell = panel._table.item(panel._table.currentRow(), column)
        assert cell is not None
        return cell.text()

    try:
        panel.resize(1400, 600)
        panel.show()
        row = next(i for i, item in enumerate(panel._items) if item.listing_id == "target")
        panel._table.selectRow(row)
        app.processEvents()
        assert cell_text(3) == "Potential"
        assert cell_text(4) == "Не размечено"
        _append_test_evaluation(connection, "bad")
        panel._label_buttons[0].click()
        app.processEvents()
        assert connection.execute(
            "SELECT label, deal_evaluation_id FROM listing_label_events"
        ).fetchall() == [("hot", displayed_id)]
        assert cell_text(3) == "Bad"
        assert cell_text(4) == "Hot"
        connection.execute("""CREATE TRIGGER reject_test_label BEFORE INSERT ON listing_label_events
                             BEGIN SELECT RAISE(ABORT, 'test failure'); END""")
        connection.commit()
        with patch(
            "ai_laptop_hunter.presentation.rating_feedback_panel.QMessageBox.warning"
        ) as warn:
            panel._label_buttons[1].click()
            warn.assert_called_once()
        assert cell_text(4) == "Hot"
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (1,)
        assert not connection.in_transaction
        assert panel.grab().save(str(tmp_path / "stage7a-feedback.png"))
    finally:
        panel.close()
        connection.close()


def test_qt_unbindable_rows_disable_actions(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from ai_laptop_hunter.presentation.rating_feedback_panel import RatingFeedbackPanel

    app = QApplication.instance() or QApplication([])
    connection = initialize_database(tmp_path / "disabled.sqlite3")
    _prepare(connection)
    _insert(connection, "no-evaluation", price=80000, detail=True)
    _append_test_evaluation(connection, "ordinary", provenance=json.dumps({}))
    panel = RatingFeedbackPanel(SQLiteRatingFeedbackRepository(connection))
    try:
        for listing_id in ("target", "no-evaluation"):
            row = next(i for i, item in enumerate(panel._items) if item.listing_id == listing_id)
            panel._table.selectRow(row)
            app.processEvents()
            assert all(not button.isEnabled() for button in panel._label_buttons)
            assert "требуется текущая оценка" in panel._binding_text.text()
        panel._save(ListingLabel.HOT)
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (0,)
    finally:
        panel.close()
        connection.close()


def _observation(listing_id: str) -> ListingObservation:
    return ListingObservation(
        listing_id=listing_id,
        source_url=f"https://www.olx.kz/d/obyavlenie/example-ID{listing_id}.html",
        title=f"Laptop {listing_id}",
        description="Verified source text",
        price_minor=100_000,
        currency_code="KZT",
        location_text="Алматы",
        published_at_text="Сегодня",
        photo_urls=("https://example.invalid/photo.jpg",),
        observed_at=datetime(2026, 9, 1, tzinfo=UTC),
    )

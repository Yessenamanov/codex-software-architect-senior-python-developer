from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox
from test_listing_repository import _observation

from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.presentation.listings_panel import ListingsPanel, _render_listing


def test_listings_display_optional_name_without_seller_gating_internals(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    connection = initialize_database(tmp_path / "listings.sqlite3")
    repository = SQLiteListingRepository(connection)
    repository.record_observation(_observation(price_minor=85_000, listing_id="named"))
    repository.record_observation(_observation(price_minor=95_000, listing_id="unnamed"))
    connection.execute(
        "UPDATE advertisements SET seller_display_name = 'Тестовый продавец' "
        "WHERE listing_id = 'named'"
    )
    connection.commit()
    panel = ListingsPanel(repository)
    try:
        assert panel._model.columnCount() == 7
        headers = [panel._model.headerData(i, Qt.Orientation.Horizontal)
                   for i in range(panel._model.columnCount())]
        assert "Продавец" in headers
        assert "Статус" in headers and "Причина" not in headers
        items = repository.page_current()
        named = next(item for item in items if item.listing_id == "named")
        unnamed = next(item for item in items if item.listing_id == "unnamed")
        assert _render_listing(named)[5] == "Тестовый продавец"
        assert _render_listing(unnamed)[5] == "—"
        assert _render_listing(named)[6] == "Активно"
        assert _render_listing(replace(named, location_text="almaty"))[2] == "Алматы"
        visible = " ".join(value for item in items for value in _render_listing(item))
        assert "Продавец не определён" not in visible
        assert "unknown_seller" not in visible and "filtered_commercial" not in visible
        application.processEvents()
    finally:
        panel.close()
        connection.close()


def test_listing_archive_requires_confirmation_and_only_shows_unavailable(
    tmp_path: Path,
) -> None:
    application = QApplication.instance() or QApplication([])
    assert application is not None
    connection = initialize_database(tmp_path / "listing-archive-ui.sqlite3")
    repository = SQLiteListingRepository(connection)
    repository.record_observation(_observation(price_minor=85_000, listing_id="unavailable"))
    repository.record_observation(_observation(price_minor=95_000, listing_id="active"))
    connection.execute(
        "UPDATE advertisements SET status = 'unknown' WHERE listing_id = 'unavailable'"
    )
    connection.commit()
    panel = ListingsPanel(repository)
    try:
        panel._filter.setCurrentIndex(panel._filter.findData("archive_candidates"))
        assert panel._model.rowCount() == 1
        panel._table.selectRow(0)
        assert panel._archive_selected.isEnabled()
        with patch(
            "ai_laptop_hunter.presentation.listings_panel.QMessageBox.question",
            return_value=QMessageBox.StandardButton.No,
        ) as question:
            panel._archive_selected.click()
            assert "1 выбранных" in question.call_args.args[2]
        assert repository.count_archive_candidates() == 1
        with patch(
            "ai_laptop_hunter.presentation.listings_panel.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Yes,
        ):
            panel._archive_selected.click()
        assert repository.count_archive_candidates() == 0
        assert connection.execute(
            "SELECT status FROM advertisements WHERE listing_id = 'active'"
        ).fetchone() == ("active",)
        panel._filter.setCurrentIndex(panel._filter.findData("archived"))
        assert panel._model.rowCount() == 1
        assert not panel._archive_selected.isEnabled()
        assert panel._restore_selected.isEnabled() is False
        panel._table.selectRow(0)
        assert panel._restore_selected.isEnabled()
    finally:
        panel.close()
        connection.close()


def test_listing_archive_age_action_previews_count_and_uses_explicit_threshold(
    tmp_path: Path,
) -> None:
    application = QApplication.instance() or QApplication([])
    connection = initialize_database(tmp_path / "listing-archive-age.sqlite3")
    repository = SQLiteListingRepository(connection)
    repository.record_observation(_observation(price_minor=85_000, listing_id="old-unavailable"))
    repository.record_observation(_observation(price_minor=95_000, listing_id="old-active"))
    connection.execute(
        "UPDATE advertisements SET status = 'removed' WHERE listing_id = 'old-unavailable'"
    )
    connection.execute(
        "UPDATE advertisements SET last_seen_at = '2026-01-01T00:00:00+00:00' "
        "WHERE listing_id = 'old-active'"
    )
    connection.commit()
    panel = ListingsPanel(repository)
    try:
        panel._filter.setCurrentIndex(panel._filter.findData("archive_candidates"))
        panel._archive_age_days.setValue(30)
        assert panel._archive_preview.text() == "Недоступных старше 30 дн.: 1"
        with patch(
            "ai_laptop_hunter.presentation.listings_panel.QMessageBox.question",
            return_value=QMessageBox.StandardButton.No,
        ) as question:
            panel._archive_older.click()
            prompt = question.call_args.args[2]
            assert "1 объявлений" in prompt and "не менее 30 дней" in prompt
        assert repository.count_archive_candidates() == 1
        with patch(
            "ai_laptop_hunter.presentation.listings_panel.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Yes,
        ):
            panel._archive_older.click()
        application.processEvents()
        assert repository.count_archive_candidates() == 0
        assert connection.execute(
            "SELECT status FROM advertisements WHERE listing_id = 'old-active'"
        ).fetchone() == ("active",)
        assert connection.execute(
            "SELECT reason FROM listing_archives WHERE listing_id = 'old-unavailable'"
        ).fetchone() == ("age_threshold",)
    finally:
        panel.close()
        connection.close()

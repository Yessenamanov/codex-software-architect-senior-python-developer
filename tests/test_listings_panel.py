from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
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
        assert panel._model.columnCount() == 6
        headers = [panel._model.headerData(i, Qt.Orientation.Horizontal)
                   for i in range(panel._model.columnCount())]
        assert "Продавец" in headers
        assert "Статус" not in headers and "Причина" not in headers
        items = repository.page_current()
        named = next(item for item in items if item.listing_id == "named")
        unnamed = next(item for item in items if item.listing_id == "unnamed")
        assert _render_listing(named)[4] == "Тестовый продавец"
        assert _render_listing(unnamed)[4] == "—"
        assert _render_listing(replace(named, location_text="almaty"))[2] == "Алматы"
        visible = " ".join(value for item in items for value in _render_listing(item))
        assert "Продавец не определён" not in visible
        assert "unknown_seller" not in visible and "filtered_commercial" not in visible
        application.processEvents()
    finally:
        panel.close()
        connection.close()

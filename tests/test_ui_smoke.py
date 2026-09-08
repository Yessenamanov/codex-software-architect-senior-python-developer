from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton, QTabWidget

from ai_laptop_hunter.application.backup_service import BackupService
from ai_laptop_hunter.application.collector_runtime import ChromeCollectorRuntime
from ai_laptop_hunter.application.health_service import HealthService
from ai_laptop_hunter.application.local_settings import LocalSettingsService
from ai_laptop_hunter.application.seed_deal_import import SeedDealImporter
from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.infrastructure.repositories.dashboard import SQLiteDashboardRepository
from ai_laptop_hunter.infrastructure.repositories.deals import SQLiteDealRepository
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.repositories.sellers import SQLiteSellerRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.presentation.dashboard_window import DashboardWindow


def test_dashboard_constructs_all_tabs_offscreen(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    settings = load_settings(Path("config/default.toml"))
    database_path = tmp_path / "data" / "app.sqlite3"
    connection = initialize_database(database_path)
    deal_repository = SQLiteDealRepository(connection)
    window = DashboardWindow(
        SQLiteDashboardRepository(connection),
        SQLiteSellerRepository(connection),
        deal_repository,
        SQLiteListingRepository(connection),
        SeedDealImporter(deal_repository, Path("resources/seed_deals.json")),
        BackupService(
            database_path=database_path,
            backup_directory=tmp_path / "backups",
            retention_count=3,
            active_connection=connection,
        ),
        HealthService(settings, database_path),
        LocalSettingsService(
            Path("config/default.toml"),
            tmp_path / "config" / "local.toml",
            tmp_path,
        ),
        ChromeCollectorRuntime(settings, tmp_path),
    )
    try:
        tabs = window.findChild(QTabWidget)
        assert tabs is not None
        assert tabs.count() == 12
        assert tabs.tabText(0) == "Обзор"
        assert tabs.tabText(1) == "Горячие"
        assert tabs.tabText(2) == "Потенциальные"
        assert tabs.tabText(4) == "История цен"
        assert tabs.tabText(8) == "Настройки"
        assert tabs.tabText(9) == "Сбор OLX"
        assert window.windowTitle() == "AI Laptop Hunter 0.1.0"
        backup_page = tabs.widget(10)
        assert backup_page is not None
        backup_buttons = {button.text() for button in backup_page.findChildren(QPushButton)}
        assert backup_buttons == {"Создать копию сейчас", "Восстановить из файла"}
        window.resize(800, 600)
        window.show()
        application.processEvents()
        for index in (6, 7, 10):
            tabs.setCurrentIndex(index)
            application.processEvents()
            page = tabs.widget(index)
            assert page is not None
            buttons = page.findChildren(QPushButton)
            assert buttons
            assert all(button.width() >= button.minimumSizeHint().width() for button in buttons)
        hidden_events: list[bool] = []
        window.hidden_to_tray.connect(lambda: hidden_events.append(True))
        window.configure_close_to_tray(True)
        assert window.close() is False
        assert hidden_events == [True]
        window.request_exit()
        application.processEvents()
    finally:
        window.close()
        connection.close()

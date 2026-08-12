"""Application entry point for the current PySide6 seller-management MVP."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from ai_laptop_hunter.application.backup_service import BackupService
from ai_laptop_hunter.application.health_service import HealthService
from ai_laptop_hunter.application.notification_delivery import WindowsNotificationDispatcher
from ai_laptop_hunter.application.seed_deal_import import SeedDealImporter
from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.infrastructure.logging import configure_logging
from ai_laptop_hunter.infrastructure.repositories.dashboard import SQLiteDashboardRepository
from ai_laptop_hunter.infrastructure.repositories.deals import SQLiteDealRepository
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.repositories.notifications import SQLiteNotificationRepository
from ai_laptop_hunter.infrastructure.repositories.sellers import SQLiteSellerRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.infrastructure.single_instance import SingleInstanceGuard
from ai_laptop_hunter.presentation.dashboard_window import DashboardWindow
from ai_laptop_hunter.presentation.desktop_lifecycle import DesktopLifecycle


def main() -> int:
    root = Path(__file__).resolve().parents[3]
    settings = load_settings(
        root / "config" / "default.toml",
        root / "config" / "local.toml",
    )
    configure_logging(settings.logging, settings.redacted_log_fields)
    application = QApplication(sys.argv)
    application.setApplicationName(settings.name)
    guard = SingleInstanceGuard(settings.storage.database_path.with_suffix(".lock"))
    if settings.desktop.single_instance_enabled and not guard.try_acquire():
        QMessageBox.warning(
            None,
            settings.name,
            "AI Laptop Hunter уже запущен. Откройте существующее окно через область уведомлений.",
        )
        return 2
    connection: sqlite3.Connection | None = None
    lifecycle: DesktopLifecycle | None = None
    try:
        connection = initialize_database(settings.storage.database_path)
        deal_repository = SQLiteDealRepository(connection)
        window = DashboardWindow(
            SQLiteDashboardRepository(connection),
            SQLiteSellerRepository(connection),
            deal_repository,
            SQLiteListingRepository(connection),
            SeedDealImporter(deal_repository, root / "resources" / "seed_deals.json"),
            BackupService(
                database_path=settings.storage.database_path,
                backup_directory=settings.storage.backup_directory,
                retention_count=settings.storage.backup_retention_count,
                active_connection=connection,
            ),
            HealthService(settings),
        )
        lifecycle = DesktopLifecycle(application, window, settings.desktop)
        notification_dispatcher = WindowsNotificationDispatcher(
            SQLiteNotificationRepository(connection),
            lifecycle.send_windows_notification,
        )
        window.show()
        QTimer.singleShot(0, notification_dispatcher.deliver_pending)
        return application.exec()
    finally:
        if lifecycle is not None:
            lifecycle.exit_application()
        if connection is not None:
            connection.close()
        guard.release()


if __name__ == "__main__":
    raise SystemExit(main())

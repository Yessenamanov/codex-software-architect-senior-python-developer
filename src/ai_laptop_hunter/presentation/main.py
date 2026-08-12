"""Application entry point for the current PySide6 seller-management MVP."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from ai_laptop_hunter.application.seed_deal_import import SeedDealImporter
from ai_laptop_hunter.application.backup_service import BackupService
from ai_laptop_hunter.application.health_service import HealthService
from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.infrastructure.repositories.dashboard import SQLiteDashboardRepository
from ai_laptop_hunter.infrastructure.repositories.deals import SQLiteDealRepository
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.repositories.sellers import SQLiteSellerRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.infrastructure.logging import configure_logging
from ai_laptop_hunter.presentation.dashboard_window import DashboardWindow


def main() -> int:
    root = Path(__file__).resolve().parents[3]
    settings = load_settings(root / "config" / "default.toml")
    configure_logging(settings.logging, settings.redacted_log_fields)
    connection = initialize_database(settings.storage.database_path)
    application = QApplication(sys.argv)
    application.setApplicationName(settings.name)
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
        HealthService(settings, connection),
    )
    window.show()
    try:
        return application.exec()
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())

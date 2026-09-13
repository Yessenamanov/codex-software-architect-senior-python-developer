"""Application entry point for the current PySide6 seller-management MVP."""

from __future__ import annotations

import logging
import sqlite3
import sys
from datetime import timedelta
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from ai_laptop_hunter.__about__ import __version__
from ai_laptop_hunter.application.analysis_worker import AnalysisWorkerRuntime
from ai_laptop_hunter.application.backup_service import BackupService
from ai_laptop_hunter.application.chrome_extension_setup import ChromeExtensionSetup
from ai_laptop_hunter.application.collector_runtime import ChromeCollectorRuntime
from ai_laptop_hunter.application.first_run import FirstRunService
from ai_laptop_hunter.application.health_service import HealthService
from ai_laptop_hunter.application.legacy_data_import import import_legacy_database
from ai_laptop_hunter.application.local_settings import LocalSettingsService
from ai_laptop_hunter.application.notification_delivery import WindowsNotificationDispatcher
from ai_laptop_hunter.application.scheduler import SearchScheduler
from ai_laptop_hunter.application.seed_deal_import import SeedDealImporter
from ai_laptop_hunter.application.source_retention import SourceRetentionService
from ai_laptop_hunter.application.telegram_runtime import TelegramDeliveryRuntime
from ai_laptop_hunter.application.telegram_setup import TelegramSetupService
from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.config.models import ApplicationSettings
from ai_laptop_hunter.config.runtime_paths import resolve_runtime_paths
from ai_laptop_hunter.domain.errors import ApplicationError, PersistenceError
from ai_laptop_hunter.infrastructure.logging import configure_logging
from ai_laptop_hunter.infrastructure.repositories.dashboard import SQLiteDashboardRepository
from ai_laptop_hunter.infrastructure.repositories.deals import SQLiteDealRepository
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.repositories.notifications import SQLiteNotificationRepository
from ai_laptop_hunter.infrastructure.repositories.rating_feedback import (
    SQLiteRatingFeedbackRepository,
)
from ai_laptop_hunter.infrastructure.repositories.sellers import SQLiteSellerRepository
from ai_laptop_hunter.infrastructure.single_instance import SingleInstanceGuard
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.infrastructure.telegram.client import TelegramBotClient
from ai_laptop_hunter.infrastructure.telegram.credentials import TelegramCredentialStore
from ai_laptop_hunter.presentation.dashboard_window import DashboardWindow
from ai_laptop_hunter.presentation.desktop_lifecycle import DesktopLifecycle
from ai_laptop_hunter.presentation.theme import apply_application_theme


def main() -> int:
    runtime = resolve_runtime_paths()
    settings = load_settings(
        runtime.default_config,
        runtime.local_config,
        runtime.application_data,
    )
    configure_logging(settings.logging, settings.redacted_log_fields)
    if len(sys.argv) == 3 and sys.argv[1] == "--smoke-ocr":
        return _smoke_ocr(runtime.application_data, runtime.ocr_models, Path(sys.argv[2]), settings)
    application = QApplication(sys.argv)
    application.setApplicationName(settings.name)
    application.setApplicationVersion(__version__)
    application.setWindowIcon(QIcon(str(runtime.app_icon)))
    apply_application_theme(application, runtime.app_font)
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
    collector_runtime: ChromeCollectorRuntime | None = None
    analysis_runtime: AnalysisWorkerRuntime | None = None
    telegram_runtime: TelegramDeliveryRuntime | None = None
    scheduler: SearchScheduler | None = None
    try:
        try:
            legacy_import = import_legacy_database(
                runtime.legacy_database_candidates,
                settings.storage.database_path,
            )
        except PersistenceError as error:
            QMessageBox.critical(
                None, settings.name, f"Не удалось импортировать прежнюю базу:\n{error}"
            )
            return 3
        if legacy_import.source is not None:
            logging.getLogger(__name__).info(
                "Imported legacy database from %s; source retained",
                legacy_import.source,
            )
        connection = initialize_database(settings.storage.database_path)
        analysis_runtime = AnalysisWorkerRuntime(
            settings,
            runtime.application_data,
            runtime.knowledge_base,
            runtime.ocr_models,
        )
        collector_runtime = ChromeCollectorRuntime(
            settings,
            runtime.application_data,
            lambda _result: analysis_runtime.request_run(),
            analysis_runtime,
        )
        deal_repository = SQLiteDealRepository(connection)
        listing_repository = SQLiteListingRepository(connection)
        telegram_client = TelegramBotClient()
        telegram_credentials = TelegramCredentialStore()
        telegram_runtime = TelegramDeliveryRuntime(
            settings.storage.database_path,
            telegram_credentials,
            telegram_client,
        )
        backup_service = BackupService(
            database_path=settings.storage.database_path,
            backup_directory=settings.storage.backup_directory,
            retention_count=settings.storage.backup_retention_count,
            active_connection=connection,
        )
        extension_setup = ChromeExtensionSetup(runtime.chrome_extension)
        telegram_setup = TelegramSetupService(
            telegram_client,
            telegram_credentials,
            telegram_runtime.credentials_changed,
        )
        retention_service = SourceRetentionService(
            connection,
            enabled=settings.retention.enabled,
            source_evidence_days=settings.retention.source_evidence_days,
        )
        if retention_service.enabled:
            try:
                retention_result = retention_service.redact_expired()
            except ApplicationError as error:
                QMessageBox.critical(
                    None,
                    settings.name,
                    f"Не удалось применить обязательный срок хранения данных:\n{error}",
                )
                return 4
            logging.getLogger(__name__).info(
                "Source retention completed: listings=%d snapshots=%d",
                retention_result.listings_redacted,
                retention_result.snapshots_redacted,
            )
        first_run_service = FirstRunService(
            connection,
            extension_setup,
            backup_service,
            telegram_setup,
            collector_runtime,
            olx_mode_enabled=(settings.olx.enabled and settings.chrome_collector.enabled),
        )
        window = DashboardWindow(
            SQLiteDashboardRepository(connection),
            SQLiteSellerRepository(connection),
            deal_repository,
            listing_repository,
            SQLiteRatingFeedbackRepository(connection),
            SeedDealImporter(deal_repository, runtime.seed_deals),
            backup_service,
            HealthService(
                settings,
                collector_status=collector_runtime.snapshot,
                analysis_status=analysis_runtime.snapshot,
            ),
            LocalSettingsService(
                runtime.default_config,
                runtime.local_config,
                runtime.application_data,
            ),
            first_run_service,
            retention_service,
            collector_runtime,
            extension_setup,
            telegram_setup,
        )
        lifecycle = DesktopLifecycle(application, window, settings.desktop)
        notification_dispatcher = WindowsNotificationDispatcher(
            SQLiteNotificationRepository(connection),
            lifecycle.send_windows_notification,
        )
        window.show()
        analysis_runtime.start()
        collector_runtime.start()
        telegram_runtime.start()
        scheduler = SearchScheduler(
            timedelta(minutes=settings.search.interval_minutes),
            collector_runtime.request_run,
            collector_runtime.record_scheduler_error,
        )
        scheduler.start()
        QTimer.singleShot(0, notification_dispatcher.deliver_pending)
        return application.exec()
    finally:
        if scheduler is not None:
            scheduler.stop(timeout=5)
        if collector_runtime is not None:
            collector_runtime.stop()
        if telegram_runtime is not None:
            telegram_runtime.stop()
        if analysis_runtime is not None:
            analysis_runtime.stop()
        if lifecycle is not None:
            lifecycle.exit_application()
        if connection is not None:
            connection.close()
        guard.release()


def _smoke_ocr(
    application_data: Path,
    model_root: Path,
    image_path: Path,
    settings: ApplicationSettings,
) -> int:
    """Exercise the packaged OCR runtime without opening the desktop window."""
    from ai_laptop_hunter.application.analysis_worker import _prepare_private_ocr_runtime
    from ai_laptop_hunter.infrastructure.ocr.paddle import create_local_paddle_ocr

    try:
        _prepare_private_ocr_runtime(application_data / "ocr-runtime")
        document = create_local_paddle_ocr(
            language=settings.analysis_worker.ocr_language,
            device=settings.analysis_worker.ocr_device,
            model_root=model_root,
        ).recognize((image_path,))
    except Exception:
        logging.getLogger(__name__).exception("Packaged OCR smoke test failed")
        return 5
    return 0 if document.lines else 6


if __name__ == "__main__":
    raise SystemExit(main())

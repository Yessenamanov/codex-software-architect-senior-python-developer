"""Application entry point for the current PySide6 seller-management MVP."""

from __future__ import annotations

import logging
import os
import sqlite3
import sys
from collections.abc import Callable
from datetime import timedelta
from multiprocessing import freeze_support
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from ai_laptop_hunter.__about__ import PRODUCT_NAME, __version__
from ai_laptop_hunter.application.analysis_worker import AnalysisWorkerRuntime
from ai_laptop_hunter.application.backup_service import BackupService
from ai_laptop_hunter.application.chrome_extension_setup import ChromeExtensionSetup
from ai_laptop_hunter.application.collector_runtime import ChromeCollectorRuntime
from ai_laptop_hunter.application.deal_evaluation_runtime import DealEvaluationRuntime
from ai_laptop_hunter.application.first_run import FirstRunService
from ai_laptop_hunter.application.health_service import HealthService
from ai_laptop_hunter.application.legacy_data_import import import_legacy_database
from ai_laptop_hunter.application.local_settings import (
    LocalSettingsService,
    SearchPreferences,
)
from ai_laptop_hunter.application.notification_delivery import WindowsNotificationDispatcher
from ai_laptop_hunter.application.personalization_health import EvaluateProspectiveShadowHealth
from ai_laptop_hunter.application.scheduler import SearchScheduler
from ai_laptop_hunter.application.seed_deal_import import SeedDealImporter
from ai_laptop_hunter.application.source_retention import SourceRetentionService
from ai_laptop_hunter.application.telegram_runtime import TelegramDeliveryRuntime
from ai_laptop_hunter.application.telegram_setup import TelegramSetupService
from ai_laptop_hunter.build_info import build_info_json
from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.config.models import ApplicationSettings, SearchSettings
from ai_laptop_hunter.config.runtime_paths import RuntimePaths, resolve_runtime_paths
from ai_laptop_hunter.domain.errors import ApplicationError, ConfigurationError, PersistenceError
from ai_laptop_hunter.infrastructure.logging import configure_logging
from ai_laptop_hunter.infrastructure.personalization_artifacts import PersonalizationArtifactStore
from ai_laptop_hunter.infrastructure.repositories.dashboard import SQLiteDashboardRepository
from ai_laptop_hunter.infrastructure.repositories.deal_evaluations import (
    SQLiteDealEvaluationRepository,
)
from ai_laptop_hunter.infrastructure.repositories.deals import SQLiteDealRepository
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.repositories.notifications import SQLiteNotificationRepository
from ai_laptop_hunter.infrastructure.repositories.personalization import (
    SQLitePersonalizationRepository,
)
from ai_laptop_hunter.infrastructure.repositories.rating_feedback import (
    SQLiteRatingFeedbackRepository,
)
from ai_laptop_hunter.infrastructure.repositories.sellers import SQLiteSellerRepository
from ai_laptop_hunter.infrastructure.single_instance import SingleInstanceGuard
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.infrastructure.static_knowledge.deal_policy_json import load_deal_policy
from ai_laptop_hunter.infrastructure.static_knowledge.hardware_json import load_hardware_catalog
from ai_laptop_hunter.infrastructure.telegram.client import TelegramBotClient
from ai_laptop_hunter.infrastructure.telegram.credentials import TelegramCredentialStore
from ai_laptop_hunter.presentation.dashboard_window import DashboardWindow
from ai_laptop_hunter.presentation.desktop_lifecycle import DesktopLifecycle
from ai_laptop_hunter.presentation.theme import apply_application_theme


class _RuntimeLocalSettingsService(LocalSettingsService):
    """Apply a validated persisted search change to active runtime components."""

    def __init__(
        self,
        default_config: Path,
        local_config: Path,
        data_root: Path,
        on_search_saved: Callable[[SearchSettings], None],
    ) -> None:
        super().__init__(default_config, local_config, data_root)
        self._on_search_saved = on_search_saved

    def save_search(self, preferences: SearchPreferences) -> SearchSettings:
        saved = super().save_search(preferences)
        self._on_search_saved(saved)
        return saved


class _NotificationWakeBridge(QObject):
    requested = Signal()

    def __init__(self, dispatcher: WindowsNotificationDispatcher) -> None:
        super().__init__()
        self._dispatcher = dispatcher
        self.requested.connect(self.deliver_windows, Qt.ConnectionType.QueuedConnection)

    @Slot()
    def deliver_windows(self) -> None:
        self._dispatcher.deliver_pending()


class _EvaluationRefreshBridge(QObject):
    refreshed = Signal()


def main() -> int:
    build_info_result = _maybe_emit_build_info(sys.argv)
    if build_info_result is not None:
        return build_info_result

    runtime = resolve_runtime_paths()
    hardware_catalog = load_hardware_catalog(runtime.hardware_catalog)
    load_deal_policy(runtime.deal_policy)
    settings, recovered_config = _load_settings_recovering_local(runtime)
    configure_logging(settings.logging, settings.redacted_log_fields)
    if recovered_config is not None:
        logging.getLogger(__name__).warning(
            "Recovered from invalid local configuration; quarantined copy: %s",
            recovered_config,
        )
    if len(sys.argv) == 3 and sys.argv[1] == "--smoke-ocr":
        return _smoke_ocr(
            runtime.application_data,
            runtime.ocr_models,
            Path(sys.argv[2]),
            settings,
        )
    application = QApplication(sys.argv)
    application.setApplicationName(PRODUCT_NAME)
    application.setApplicationVersion(__version__)
    application.setWindowIcon(QIcon(str(runtime.app_icon)))
    apply_application_theme(application, runtime.app_font)
    guard = SingleInstanceGuard(settings.storage.database_path.with_suffix(".lock"))
    if settings.desktop.single_instance_enabled and not guard.try_acquire():
        QMessageBox.warning(
            None,
            PRODUCT_NAME,
            "Cookie Fresh уже запущен. Откройте существующее окно через область уведомлений.",
        )
        return 2
    connection: sqlite3.Connection | None = None
    lifecycle: DesktopLifecycle | None = None
    collector_runtime: ChromeCollectorRuntime | None = None
    evaluation_runtime: DealEvaluationRuntime | None = None
    analysis_runtime: AnalysisWorkerRuntime | None = None
    telegram_runtime: TelegramDeliveryRuntime | None = None
    notification_bridge: _NotificationWakeBridge | None = None
    scheduler: SearchScheduler | None = None
    try:
        try:
            legacy_import = import_legacy_database(
                runtime.legacy_database_candidates,
                settings.storage.database_path,
            )
        except PersistenceError:
            QMessageBox.critical(
                None, PRODUCT_NAME, "Не удалось прочитать прежнюю базу. Исходные данные сохранены."
            )
            return 3
        if legacy_import.source is not None:
            logging.getLogger(__name__).info(
                "Imported legacy database from %s; source retained",
                legacy_import.source,
            )
        connection = initialize_database(settings.storage.database_path)

        def wake_deal_delivery() -> None:
            if telegram_runtime is not None:
                telegram_runtime.request_run()
            if notification_bridge is not None:
                notification_bridge.requested.emit()

        analysis = AnalysisWorkerRuntime(
            settings,
            runtime.application_data,
            runtime.knowledge_base,
            runtime.ocr_models,
            hardware_catalog=hardware_catalog,
            on_analysis_succeeded=lambda: (
                evaluation_runtime.request_run() if evaluation_runtime is not None else None
            ),
        )
        analysis_runtime = analysis
        evaluation_bridge = _EvaluationRefreshBridge()
        evaluation_runtime = DealEvaluationRuntime(
            settings.storage.database_path,
            runtime.deal_policy,
            runtime.hardware_catalog,
            settings.search.cities,
            settings.seller_intelligence.auto_ignore_confidence_threshold,
            wake_deal_delivery,
            application_data=runtime.application_data,
            on_evaluations_refreshed=evaluation_bridge.refreshed.emit,
        )
        collector = ChromeCollectorRuntime(
            settings,
            runtime.application_data,
            lambda _result: analysis.request_run(),
            analysis,
            evaluation_runtime.request_run,
        )
        collector_runtime = collector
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
            delivery_state=lambda: telegram_runtime.snapshot().state,
            test_result=telegram_runtime.report_test_result,
        )
        retention_service = SourceRetentionService(
            connection,
            enabled=settings.retention.enabled,
            source_evidence_days=settings.retention.source_evidence_days,
        )
        if retention_service.enabled:
            try:
                retention_result = retention_service.redact_expired()
            except ApplicationError:
                QMessageBox.critical(
                    None,
                    PRODUCT_NAME,
                    "Не удалось применить срок хранения данных. Проверьте настройки и диагностику.",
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
            collector,
            olx_mode_enabled=(settings.olx.enabled and settings.chrome_collector.enabled),
        )

        def apply_search_settings(search: SearchSettings) -> None:
            collector.update_search_settings(search)
            if evaluation_runtime is not None:
                evaluation_runtime.update_cities(search.cities)
            if scheduler is not None:
                scheduler.update_interval(timedelta(minutes=search.interval_minutes))

        runtime_settings = _RuntimeLocalSettingsService(
            runtime.default_config,
            runtime.local_config,
            runtime.application_data,
            apply_search_settings,
        )
        personalization_store = PersonalizationArtifactStore(runtime.application_data)
        personalization_repository = SQLitePersonalizationRepository(connection)
        window = DashboardWindow(
            SQLiteDashboardRepository(connection),
            SQLiteSellerRepository(connection),
            deal_repository,
            listing_repository,
            SQLiteDealEvaluationRepository(
                connection,
                personalization_store=personalization_store,
                personalized_ranking_enabled=settings.personalization.ranking_enabled,
            ),
            SQLiteRatingFeedbackRepository(connection),
            SeedDealImporter(deal_repository, runtime.seed_deals),
            backup_service,
            HealthService(
                settings,
                collector_status=collector.snapshot,
                analysis_status=analysis.snapshot,
            ),
            runtime_settings,
            first_run_service,
            retention_service,
            collector,
            extension_setup,
            telegram_setup,
            on_seller_eligibility_changed=evaluation_runtime.request_run,
            personalization_store=personalization_store,
            personalization_health=EvaluateProspectiveShadowHealth(personalization_repository),
            personalized_ranking_enabled=settings.personalization.ranking_enabled,
        )
        evaluation_bridge.refreshed.connect(
            window.refresh_ratings_after_evaluation, Qt.ConnectionType.QueuedConnection
        )
        lifecycle = DesktopLifecycle(application, window, settings.desktop)
        notification_dispatcher = WindowsNotificationDispatcher(
            SQLiteNotificationRepository(connection),
            lifecycle.send_windows_notification,
        )
        notification_bridge = _NotificationWakeBridge(notification_dispatcher)
        window.show()
        evaluation_runtime.start()
        analysis.start()
        collector.start()
        telegram_runtime.start()
        scheduler = SearchScheduler(
            timedelta(minutes=settings.search.interval_minutes),
            collector.request_automatic_run,
            collector.record_scheduler_error,
        )
        scheduler.start()
        QTimer.singleShot(0, notification_dispatcher.deliver_pending)
        return application.exec()
    finally:
        if scheduler is not None:
            scheduler.stop(timeout=5)
        if collector_runtime is not None:
            collector_runtime.stop()
        if evaluation_runtime is not None:
            evaluation_runtime.stop()
        if telegram_runtime is not None:
            telegram_runtime.stop()
        if analysis_runtime is not None:
            analysis_runtime.stop()
        if lifecycle is not None:
            lifecycle.exit_application()
        if connection is not None:
            connection.close()
        guard.release()


def _maybe_emit_build_info(arguments: list[str]) -> int | None:
    if len(arguments) < 2 or arguments[1] != "--build-info":
        return None
    if len(arguments) > 3:
        return 2
    try:
        payload = build_info_json()
        if len(arguments) == 3:
            destination = Path(arguments[2]).resolve()
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(payload + "\n", encoding="utf-8")
        elif sys.stdout is not None:
            print(payload)
        else:
            return 2
    except (OSError, RuntimeError, ValueError):
        logging.getLogger(__name__).exception("Cannot emit build information")
        return 7
    return 0


def _load_settings_recovering_local(
    runtime: RuntimePaths,
) -> tuple[ApplicationSettings, Path | None]:
    defaults = load_settings(runtime.default_config, data_root=runtime.application_data)
    if not runtime.local_config.is_file():
        return defaults, None
    try:
        return (
            load_settings(
                runtime.default_config,
                runtime.local_config,
                runtime.application_data,
            ),
            None,
        )
    except ConfigurationError as error:
        quarantine = runtime.local_config.with_suffix(".corrupt.toml")
        try:
            quarantine.parent.mkdir(parents=True, exist_ok=True)
            os.replace(runtime.local_config, quarantine)
        except OSError as move_error:
            raise ConfigurationError(
                "Local configuration is invalid and could not be quarantined"
            ) from move_error
        if not quarantine.is_file():
            raise ConfigurationError(
                "Local configuration recovery did not preserve evidence"
            ) from error
        return defaults, quarantine


def _smoke_ocr(
    application_data: Path,
    model_root: Path,
    image_path: Path,
    settings: ApplicationSettings,
) -> int:
    """Exercise repeated OCR through the real worker, including orderly shutdown."""
    from ai_laptop_hunter.application.analysis_worker import _prepare_private_ocr_runtime
    from ai_laptop_hunter.infrastructure.ocr.process import PaddleOcrProcessClient

    client: PaddleOcrProcessClient | None = None
    try:
        _prepare_private_ocr_runtime(application_data / "ocr-runtime")
        client = PaddleOcrProcessClient(
            language=settings.analysis_worker.ocr_language,
            device=settings.analysis_worker.ocr_device,
            model_root=model_root,
            timeout_seconds=90,
        )
        document = client.recognize((image_path,))
        repeated = client.recognize((image_path,))
    except Exception:
        logging.getLogger(__name__).exception("Packaged OCR smoke test failed")
        return 5
    finally:
        if client is not None:
            client.close()
    return 0 if document.lines and document.text == repeated.text else 6


if __name__ == "__main__":
    # Required by frozen multiprocessing: child OCR processes are intercepted here
    # before the desktop main() path can create Qt, scheduler, collector, or another worker.
    freeze_support()
    raise SystemExit(main())

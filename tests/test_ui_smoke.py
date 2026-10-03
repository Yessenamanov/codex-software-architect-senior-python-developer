from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QListWidget,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QWidget,
)

from ai_laptop_hunter.application.backup_service import BackupService
from ai_laptop_hunter.application.chrome_extension_setup import ChromeExtensionSetup
from ai_laptop_hunter.application.collector_runtime import ChromeCollectorRuntime
from ai_laptop_hunter.application.first_run import FirstRunService
from ai_laptop_hunter.application.health_service import HealthService
from ai_laptop_hunter.application.local_settings import LocalSettingsService
from ai_laptop_hunter.application.personalization_health import EvaluateProspectiveShadowHealth
from ai_laptop_hunter.application.seed_deal_import import SeedDealImporter
from ai_laptop_hunter.application.source_retention import SourceRetentionService
from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.infrastructure.personalization_artifacts import PersonalizationArtifactStore
from ai_laptop_hunter.infrastructure.repositories.dashboard import SQLiteDashboardRepository
from ai_laptop_hunter.infrastructure.repositories.deal_evaluations import (
    SQLiteDealEvaluationRepository,
)
from ai_laptop_hunter.infrastructure.repositories.deals import SQLiteDealRepository
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.repositories.personalization import (
    SQLitePersonalizationRepository,
)
from ai_laptop_hunter.infrastructure.repositories.rating_feedback import (
    SQLiteRatingFeedbackRepository,
)
from ai_laptop_hunter.infrastructure.repositories.sellers import SQLiteSellerRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.presentation.dashboard_window import DashboardWindow
from ai_laptop_hunter.presentation.theme import apply_application_theme


def test_dashboard_constructs_all_tabs_offscreen(tmp_path: Path) -> None:
    existing_application = QApplication.instance()
    application = (
        existing_application if isinstance(existing_application, QApplication) else QApplication([])
    )
    application.setWindowIcon(QIcon("resources/icons/app_icon.png"))
    apply_application_theme(application, Path("resources/fonts/Inter-Variable.ttf"))
    settings = load_settings(Path("config/default.toml"))
    database_path = tmp_path / "data" / "app.sqlite3"
    connection = initialize_database(database_path)
    deal_repository = SQLiteDealRepository(connection)
    collector_runtime = ChromeCollectorRuntime(settings, tmp_path)
    backup_service = BackupService(
        database_path=database_path,
        backup_directory=tmp_path / "backups",
        retention_count=3,
        active_connection=connection,
    )
    extension_setup = ChromeExtensionSetup(tmp_path / "missing-extension", environment={})
    first_run = FirstRunService(
        connection,
        extension_setup,
        backup_service,
        None,
        collector_runtime,
        olx_mode_enabled=False,
    )
    window = DashboardWindow(
        SQLiteDashboardRepository(connection),
        SQLiteSellerRepository(connection),
        deal_repository,
        SQLiteListingRepository(connection),
        SQLiteDealEvaluationRepository(connection),
        SQLiteRatingFeedbackRepository(connection),
        SeedDealImporter(deal_repository, Path("resources/seed_deals.json")),
        backup_service,
        HealthService(settings, database_path),
        LocalSettingsService(
            Path("config/default.toml"),
            tmp_path / "config" / "local.toml",
            tmp_path,
        ),
        first_run,
        SourceRetentionService(
            connection,
            enabled=settings.retention.enabled,
            source_evidence_days=settings.retention.source_evidence_days,
        ),
        collector_runtime,
        extension_setup,
        personalization_store=PersonalizationArtifactStore(tmp_path),
        personalization_health=EvaluateProspectiveShadowHealth(
            SQLitePersonalizationRepository(connection)
        ),
        personalized_ranking_enabled=False,
    )
    try:
        tabs = window.findChild(QTabWidget)
        assert tabs is not None
        assert tabs.count() == 16
        assert tabs.tabText(0) == "Обзор"
        assert tabs.tabText(1) == "Начало работы"
        assert tabs.tabText(2) == "Выгодные"
        assert tabs.tabText(3) == "Перспективные"
        assert tabs.tabText(5) == "Мои оценки"
        assert tabs.tabText(6) == "Персонализация"
        assert tabs.tabText(7) == "История цен"
        assert tabs.tabText(11) == "Настройки"
        assert tabs.tabText(12) == "Сбор OLX"
        collector_page = tabs.widget(12)
        assert collector_page is not None
        assert collector_page.findChild(QScrollArea, "collectorScroll") is not None
        assert collector_page.findChild(QWidget, "collectorContent") is not None
        assert "QWidget#collectorContent" in application.styleSheet()
        assert tabs.tabText(14) == "Конфиденциальность"
        assert window.windowTitle() == "Cookie Fresh 0.2.2"
        visible_labels = "\n".join(label.text() for label in window.findChildren(QLabel))
        for forbidden in ("AI Laptop Hunter", "HUMAN", "Безопасный режим сбора OLX"):
            assert forbidden not in visible_labels
        navigation = window.findChild(QListWidget, "navigation")
        assert navigation is not None
        assert navigation.count() == tabs.count()
        assert navigation.currentRow() == 1
        assert application.font().family() == "Inter"
        assert not application.windowIcon().isNull()
        page_title = window.findChild(QLabel, "pageTitle")
        assert page_title is not None
        assert page_title.text() == "Начало работы"
        navigation.setCurrentRow(10)
        assert tabs.currentIndex() == 10
        assert page_title.text() == "Сделки"
        backup_page = tabs.widget(13)
        assert backup_page is not None
        backup_buttons = {button.text() for button in backup_page.findChildren(QPushButton)}
        assert backup_buttons == {
            "Создать копию сейчас", "Восстановить из файла", "Открыть папку копий",
        }
        window.resize(800, 600)
        window.show()
        application.processEvents()
        for index in (6, 9, 10, 11, 12, 13, 14):
            tabs.setCurrentIndex(index)
            application.processEvents()
            page = tabs.widget(index)
            assert page is not None
            buttons = page.findChildren(QPushButton)
            assert buttons
            assert all(button.width() >= button.minimumSizeHint().width() for button in buttons)
        # Full navigation runs real panel refresh paths, including corrupt optional state.
        state = tmp_path / "personalization" / "selection.json"
        state.parent.mkdir(parents=True)
        state.write_text("broken selection", encoding="utf-8")
        for index in range(tabs.count()):
            navigation.setCurrentRow(index)
            application.processEvents()
            assert tabs.currentIndex() == index
        navigation.setCurrentRow(6)
        selection = window.findChild(QLabel, "personalizationSelection")
        assert selection is not None and "повреждены" in selection.text()
        assert window.grab().save(str(tmp_path / "stage10-dashboard.png"))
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

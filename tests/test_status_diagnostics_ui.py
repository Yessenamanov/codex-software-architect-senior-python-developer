from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QHeaderView, QLabel, QTableWidget

from ai_laptop_hunter.application.analysis_worker import AnalysisWorkerSnapshot
from ai_laptop_hunter.application.backup_service import BackupService
from ai_laptop_hunter.application.chrome_extension_setup import ChromeExtensionSetup
from ai_laptop_hunter.application.collector_runtime import ChromeCollectorRuntime
from ai_laptop_hunter.application.first_run import FirstRunService
from ai_laptop_hunter.application.health_service import (
    HealthCheck,
    HealthReport,
    HealthService,
    HealthStatus,
)
from ai_laptop_hunter.application.local_settings import LocalSettingsService
from ai_laptop_hunter.application.personalization_health import EvaluateProspectiveShadowHealth
from ai_laptop_hunter.application.seed_deal_import import SeedDealImporter
from ai_laptop_hunter.application.source_retention import SourceRetentionService
from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.infrastructure.backups import create_backup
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
from ai_laptop_hunter.presentation.display import diagnostic_message
from ai_laptop_hunter.presentation.health_panel import HealthPanel
from ai_laptop_hunter.presentation.theme import apply_application_theme


@pytest.mark.parametrize("enabled", [True, False])
def test_pages_use_effective_runtime_state_instead_of_packaged_defaults(
    tmp_path: Path,
    enabled: bool,
) -> None:
    existing = QApplication.instance()
    application = existing if isinstance(existing, QApplication) else QApplication([])
    apply_application_theme(application, Path("resources/fonts/Inter-Variable.ttf"))
    local_config = tmp_path / "local.toml"
    local_config.write_text(
        f"[olx]\nenabled = {str(enabled).lower()}\n"
        f"[chrome_collector]\nenabled = {str(enabled).lower()}\n"
        f"[retention]\nenabled = {str(enabled).lower()}\n",
        encoding="utf-8",
    )
    settings = load_settings(Path("config/default.toml"), local_config, data_root=tmp_path)
    database_path = settings.storage.database_path
    connection = initialize_database(database_path)
    collector = ChromeCollectorRuntime(settings, tmp_path)
    backup = BackupService(
        database_path=database_path,
        backup_directory=tmp_path / "backups",
        retention_count=3,
        active_connection=connection,
    )
    extension = ChromeExtensionSetup(tmp_path / "missing", environment={})
    # A captured default must not override the effective runtime status.
    first_run = FirstRunService(
        connection,
        extension,
        backup,
        None,
        collector,
        olx_mode_enabled=not enabled,
    )
    assert first_run.status().olx_mode_enabled is enabled
    deals = SQLiteDealRepository(connection)
    retention = SourceRetentionService(
        connection,
        enabled=settings.retention.enabled,
        source_evidence_days=settings.retention.source_evidence_days,
    )
    window = DashboardWindow(
        SQLiteDashboardRepository(connection),
        SQLiteSellerRepository(connection),
        deals,
        SQLiteListingRepository(connection),
        SQLiteDealEvaluationRepository(connection),
        SQLiteRatingFeedbackRepository(connection),
        SeedDealImporter(deals, Path("resources/seed_deals.json")),
        backup,
        HealthService(settings),
        LocalSettingsService(Path("config/default.toml"), local_config, tmp_path),
        first_run,
        retention,
        collector,
        extension,
        personalization_store=PersonalizationArtifactStore(tmp_path),
        personalization_health=EvaluateProspectiveShadowHealth(
            SQLitePersonalizationRepository(connection)
        ),
        personalized_ranking_enabled=False,
    )
    try:
        overview = window._tabs.widget(0)
        assert overview is not None
        overview_text = " ".join(label.text() for label in overview.findChildren(QLabel))
        assert "Безопасный режим сбора OLX" not in overview_text
        first_run_text = " ".join(label.text() for label in window._first_run.findChildren(QLabel))
        privacy_text = " ".join(label.text() for label in window._privacy.findChildren(QLabel))
        if enabled:
            assert "Сбор OLX включён" in first_run_text
            assert "сбор останется выключенным" not in first_run_text
            assert "Осталось дождаться OLX" not in first_run_text
            assert "Очистка включена" in privacy_text
            assert "очистка заблокирована" not in privacy_text
        else:
            assert "Сбор OLX отключён" in first_run_text
            assert "Очистка отключена" in privacy_text
        assert "Разрешение OLX" not in first_run_text
        assert "письменное подтверждение" not in privacy_text
        ready = replace(
            first_run.status(),
            chrome_installed=True,
            extension_package_ready=True,
            telegram_configured=True,
            verified_backup=True,
        )
        window._first_run._render(ready)
        footer = window._first_run._message.text()
        assert ("Режим сбора OLX включён" if enabled else "Режим сбора OLX отключён") in footer
        window.show()
        application.processEvents()
    finally:
        window.request_exit()
        application.processEvents()
        connection.close()


def test_diagnostics_warning_summary_and_table_widths_offscreen(tmp_path: Path) -> None:
    existing = QApplication.instance()
    application = existing if isinstance(existing, QApplication) else QApplication([])
    apply_application_theme(application, Path("resources/fonts/Inter-Variable.ttf"))
    panel = HealthPanel(HealthService(load_settings(Path("config/default.toml"))))
    panel.resize(1000, 600)
    details = (
        "Состояние: retrying; обработано: 3; ожидают повтора: 1\n"
        "Причина: Превышено время распознавания фотографий (OCR)"
    )
    report = HealthReport(
        (HealthCheck("analysis_worker", "Фоновый анализ", HealthStatus.WARNING, details),)
    )
    panel._show_report(report)
    panel.show()
    application.processEvents()
    try:
        assert "есть замечания" in panel._summary.text()
        table = panel.findChild(QTableWidget)
        assert table is not None
        header = table.horizontalHeader()
        assert header.sectionResizeMode(1) is QHeaderView.ResizeMode.ResizeToContents
        assert header.sectionResizeMode(2) is QHeaderView.ResizeMode.Stretch
        assert table.columnWidth(1) >= 120
        assert table.columnWidth(2) >= 500
        item = table.item(0, 2)
        assert item is not None and item.toolTip() == diagnostic_message(details)
        assert "retrying" not in item.text()
        assert table.rowHeight(0) >= 40
        assert panel.grab().save(str(tmp_path / "diagnostics-corrective.png"))
    finally:
        panel.shutdown()
        panel.close()


@pytest.mark.parametrize("use_full_path", [False, True])
def test_diagnostics_hides_internal_copy_and_legacy_backup_offscreen(
    tmp_path: Path, use_full_path: bool,
) -> None:
    existing = QApplication.instance()
    application = existing if isinstance(existing, QApplication) else QApplication([])
    apply_application_theme(application, Path("resources/fonts/Inter-Variable.ttf"))
    base = load_settings(Path("config/default.toml"), data_root=tmp_path)
    settings = replace(base, analysis_worker=replace(base.analysis_worker, enabled=True))
    connection = initialize_database(settings.storage.database_path)
    connection.close()
    backup = create_backup(settings.storage.database_path, settings.storage.backup_directory, 3)
    legacy = backup.with_name("ai_laptop_hunter-20261003T090000Z.sqlite3")
    backup.rename(legacy)
    snapshot = AnalysisWorkerSnapshot("idle", True, 3, 0, None, None)
    service = HealthService(settings, analysis_status=lambda: snapshot)
    progress: list[str] = []
    report = service.run(progress_callback=lambda percent, message: progress.append(message))
    if use_full_path:
        report = HealthReport(tuple(
            replace(check, details=str(legacy)) if check.code == "backup" else check
            for check in report.checks
        ))
    raw_details = {check.code: check.details for check in report.checks}
    assert "idle" in raw_details["analysis_worker"]
    assert legacy.name in raw_details["backup"]
    assert raw_details["database_integrity"] == "SQLite integrity_check: ok"
    panel = HealthPanel(service)
    panel.resize(1120, 760)
    try:
        for message in progress:
            panel._on_progress(50, message)
            assert "collector" not in panel._summary.text().casefold()
        panel._show_report(report)
        panel.show()
        application.processEvents()
        table = panel._table
        visible = [panel._summary.text()]
        for row in range(table.rowCount()):
            for column in range(table.columnCount()):
                item = table.item(row, column)
                assert item is not None
                visible.extend((item.text(), item.toolTip()))
        text = "\n".join(visible)
        for forbidden in (
            "idle", "integrity_check: ok", " GB ", "Collector", "worker", "ai_laptop_hunter",
        ):
            assert forbidden.casefold() not in text.casefold()
        assert str(legacy) not in text and legacy.name not in text
        assert "Состояние: ожидание" in text
        assert "Последняя резервная копия прошла проверку" in text
        assert "Целостность базы подтверждена" in text
        assert "ГБ доступно на диске базы" in text
        # Projection must leave the retained diagnostic evidence intact.
        assert {check.code: check.details for check in report.checks} == raw_details
        assert panel.grab().save(str(tmp_path / "diagnostics-polish.png"))
    finally:
        panel.shutdown()
        panel.close()

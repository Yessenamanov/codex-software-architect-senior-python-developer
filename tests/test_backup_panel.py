from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from ai_laptop_hunter.application.backup_service import BackupService
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.presentation.backup_panel import BackupPanel
from ai_laptop_hunter.presentation.display import format_datetime


def test_backup_panel_hides_legacy_paths_and_opens_actual_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    application = QApplication.instance() or QApplication([])
    legacy = tmp_path / "AI Laptop Hunter"
    legacy.mkdir()
    database = legacy / "hunter.sqlite3"
    connection = initialize_database(database)
    service = BackupService(
        database_path=database,
        backup_directory=legacy / "backups",
        retention_count=3,
        active_connection=connection,
    )
    panel = BackupPanel(service)
    opened: list[str] = []

    def open_folder(url: QUrl) -> bool:
        opened.append(url.toLocalFile())
        return True

    monkeypatch.setattr(QDesktopServices, "openUrl", open_folder)
    try:
        text = " ".join(label.text() for label in panel.findChildren(QLabel))
        assert "AI Laptop Hunter" not in text
        assert str(legacy) not in text
        service.create()
        panel.refresh()
        latest = service.list()[0]
        assert format_datetime(latest.modified_at) in panel._status.text()
        assert "AI Laptop Hunter" not in panel._status.text()
        assert "ai_laptop_hunter" not in panel._status.text()
        button = panel.findChild(QPushButton, "openBackupFolderButton")
        assert button is not None
        button.click()
        assert opened == [str(service.backup_directory).replace("\\", "/")]
        application.processEvents()
    finally:
        panel.close()
        connection.close()

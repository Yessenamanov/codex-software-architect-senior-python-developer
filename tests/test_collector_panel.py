from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
)

from ai_laptop_hunter.application.chrome_extension_setup import ChromeExtensionSetup
from ai_laptop_hunter.application.collector_runtime import ChromeCollectorRuntime
from ai_laptop_hunter.application.local_settings import LocalSettingsService
from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.presentation.collector_panel import CollectorPanel


def test_collector_panel_renders_bounded_detail_progress(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    runtime = ChromeCollectorRuntime(load_settings(Path("config/default.toml")), tmp_path)
    runtime._replace_snapshot(
        state="running",
        connected=True,
        phase="detail",
        completed=3,
        total=10,
    )
    panel = CollectorPanel(runtime)
    try:
        progress = panel.findChild(QProgressBar)
        assert progress is not None
        assert progress.minimum() == 0
        assert progress.maximum() == 10
        assert progress.value() == 3
        assert progress.format() == "Чтение карточек: %v из %m"
        run = next(
            button
            for button in panel.findChildren(QPushButton)
            if button.text() == "Проверить сейчас"
        )
        assert not run.isEnabled()
        cancel = next(
            button
            for button in panel.findChildren(QPushButton)
            if button.text() == "Отменить текущий сбор"
        )
        assert cancel.isEnabled()
        application.processEvents()
    finally:
        panel.close()


def test_collector_panel_uses_busy_progress_before_total_is_known(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    runtime = ChromeCollectorRuntime(load_settings(Path("config/default.toml")), tmp_path)
    runtime._replace_snapshot(state="running", phase=None, completed=0, total=0)
    panel = CollectorPanel(runtime)
    try:
        progress = panel.findChild(QProgressBar)
        assert progress is not None
        assert progress.minimum() == 0
        assert progress.maximum() == 0
        assert progress.format() == "Подготовка запуска…"
        application.processEvents()
    finally:
        panel.close()


def test_collector_panel_exposes_guided_extension_setup(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    runtime = ChromeCollectorRuntime(load_settings(Path("config/default.toml")), tmp_path)
    extension = tmp_path / "chrome-extension"
    extension.mkdir()
    (extension / "manifest.json").write_text("{}", encoding="utf-8")
    chrome = tmp_path / "programs" / "Google" / "Chrome" / "Application" / "chrome.exe"
    chrome.parent.mkdir(parents=True)
    chrome.touch()
    launched: list[tuple[str, ...]] = []
    setup = ChromeExtensionSetup(
        extension,
        environment={"PROGRAMFILES": str(tmp_path / "programs")},
        launcher=launched.append,
    )
    panel = CollectorPanel(runtime, setup)
    try:
        open_chrome = panel.findChild(QPushButton, "openChromeExtensionsButton")
        open_folder = panel.findChild(QPushButton, "openChromeExtensionFolderButton")
        status = panel.findChild(QLabel, "chromeExtensionSetupStatus")
        assert open_chrome is not None
        assert open_folder is not None
        assert status is not None
        assert panel.findChild(QPushButton, "offlineAutomationCheckButton") is not None

        open_chrome.click()
        open_folder.click()

        assert launched == [
            (str(chrome), "chrome://extensions/"),
            ("explorer.exe", str(extension.resolve())),
        ]
        assert "Папка расширения открыта" in status.text()
        application.processEvents()
    finally:
        panel.close()


def test_collector_panel_runs_safe_offline_acceptance(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    runtime = ChromeCollectorRuntime(load_settings(Path("config/default.toml")), tmp_path)
    panel = CollectorPanel(runtime)
    try:
        button = panel.findChild(QPushButton, "offlineAutomationCheckButton")
        progress = panel.findChild(QProgressBar, "offlineAutomationProgress")
        assert button is not None
        assert progress is not None

        button.click()
        for _ in range(1_000):
            application.processEvents()
            if button.isEnabled():
                break
            QTest.qWait(5)

        assert button.isEnabled(), progress.format()
        assert progress.value() == 100
        assert "102 цикла" in progress.format()
    finally:
        panel.shutdown()
        panel.close()


def test_collector_panel_can_persist_approved_automation_switch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    application = QApplication.instance() or QApplication([])
    runtime = ChromeCollectorRuntime(load_settings(Path("config/default.toml")), tmp_path)
    extension = tmp_path / "chrome-extension"
    extension.mkdir()
    (extension / "manifest.json").write_text("{}", encoding="utf-8")
    chrome = tmp_path / "programs" / "Google" / "Chrome" / "Application" / "chrome.exe"
    chrome.parent.mkdir(parents=True)
    chrome.touch()
    setup = ChromeExtensionSetup(
        extension,
        environment={"PROGRAMFILES": str(tmp_path / "programs")},
        launcher=lambda _command: None,
    )
    service = LocalSettingsService(
        Path("config/default.toml"),
        tmp_path / "config" / "local.toml",
        tmp_path,
    )
    panel = CollectorPanel(runtime, setup, service)
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.StandardButton.Yes,
    )
    monkeypatch.setattr(QMessageBox, "information", lambda *_args, **_kwargs: None)
    try:
        reference = panel.findChild(QLineEdit, "olxApprovalReference")
        toggle = panel.findChild(QPushButton, "automationToggleButton")
        assert reference is not None
        assert toggle is not None
        reference.setText("OLX ticket 12345")

        toggle.click()
        application.processEvents()

        assert service.current_automation().enabled is True
        assert toggle.text() == "Выключить автоматизацию"

        toggle.click()
        application.processEvents()

        state = service.current_automation()
        assert state.enabled is False
        assert state.approval_confirmed is True
        assert toggle.text() == "Включить автоматизацию"
    finally:
        panel.shutdown()
        panel.close()

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel, QProgressBar, QPushButton

from ai_laptop_hunter.application.chrome_extension_setup import ChromeExtensionSetup
from ai_laptop_hunter.application.collector_runtime import ChromeCollectorRuntime
from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.presentation.collector_panel import CollectorPanel


def test_collector_panel_renders_bounded_detail_progress(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    runtime = ChromeCollectorRuntime(load_settings(Path("config/default.toml")), tmp_path)
    runtime._replace_snapshot(state="running", phase="detail", completed=3, total=10)
    panel = CollectorPanel(runtime)
    try:
        progress = panel.findChild(QProgressBar)
        assert progress is not None
        assert progress.minimum() == 0
        assert progress.maximum() == 10
        assert progress.value() == 3
        assert progress.format() == "Чтение карточек: %v из %m"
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

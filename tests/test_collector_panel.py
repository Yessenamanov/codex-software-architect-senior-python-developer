from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QProgressBar, QPushButton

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

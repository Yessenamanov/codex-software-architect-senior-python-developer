from __future__ import annotations

import os
from typing import cast

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel

from ai_laptop_hunter.__about__ import __version__
from ai_laptop_hunter.application.health_service import HealthService
from ai_laptop_hunter.presentation.health_panel import HealthPanel


def test_diagnostics_show_runtime_build_identity() -> None:
    application = QApplication.instance() or QApplication([])
    panel = HealthPanel(cast(HealthService, object()))
    try:
        label = panel.findChild(QLabel, "buildIdentity")
        assert label is not None
        assert f"Версия {__version__}" in label.text()
        assert "Git development" in label.text()
        application.processEvents()
    finally:
        panel.shutdown()
        panel.close()

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton

from ai_laptop_hunter.application.local_settings import LocalSettingsService
from ai_laptop_hunter.application.telegram_setup import TelegramSetupResult
from ai_laptop_hunter.presentation.settings_panel import SettingsPanel


class FakeTelegramSetup:
    def __init__(self) -> None:
        self.token: str | None = None

    def is_configured(self) -> bool:
        return False

    def connect(self, token: str) -> TelegramSetupResult:
        self.token = token
        return TelegramSetupResult(connected=True)


def test_telegram_setup_runs_in_background_and_clears_token(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    setup = FakeTelegramSetup()
    panel = SettingsPanel(
        LocalSettingsService(
            Path("config/default.toml"),
            tmp_path / "config" / "local.toml",
            tmp_path,
        ),
        setup,
    )
    token = panel.findChild(QLineEdit, "telegramTokenInput")
    connect = panel.findChild(QPushButton, "telegramConnectButton")
    assert token is not None
    assert connect is not None
    assert token.echoMode() == QLineEdit.EchoMode.Password

    token.setText("123456:abcdefghijklmnopqrstuvwxyzABCDE")
    connect.click()
    loop = QEventLoop()
    QTimer.singleShot(100, loop.quit)
    loop.exec()
    application.processEvents()

    assert token.text() == ""
    assert setup.token == "123456:abcdefghijklmnopqrstuvwxyzABCDE"
    assert connect.isEnabled()
    assert panel.findChild(QLineEdit, "telegramTokenInput") is token
    status = panel.findChild(QLabel, "telegramStatus")
    assert status is not None
    assert status.text().startswith("Telegram подключён")
    panel.shutdown()

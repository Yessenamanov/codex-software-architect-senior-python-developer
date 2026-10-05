from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QLineEdit, QMessageBox, QPushButton

from ai_laptop_hunter.application.local_settings import LocalSettingsService
from ai_laptop_hunter.application.telegram_setup import TelegramSetupResult
from ai_laptop_hunter.presentation.settings_panel import SettingsPanel


class FakeTelegramSetup:
    def __init__(self, configured: bool = False, state: str = "unconfigured") -> None:
        self.token: str | None = None
        self.configured = configured
        self.state = state
        self.tests = 0

    def is_configured(self) -> bool:
        return self.configured

    def delivery_state(self) -> str:
        return self.state

    def connect(self, token: str) -> TelegramSetupResult:
        self.token = token
        self.configured = True
        self.state = "ready"
        return TelegramSetupResult(connected=True)

    def test(self) -> TelegramSetupResult:
        self.tests += 1
        return TelegramSetupResult(connected=True)


def _settle(application: QCoreApplication, panel: SettingsPanel) -> None:
    for _ in range(100):
        application.processEvents()
        if not panel._telegram_busy:
            return
        QTest.qWait(5)
    pytest.fail("Telegram background action did not finish")


def test_telegram_setup_runs_in_background_and_clears_token(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    setup = FakeTelegramSetup()
    panel = SettingsPanel(
        LocalSettingsService(Path("config/default.toml"), tmp_path / "local.toml", tmp_path), setup,
    )
    try:
        token = panel.findChild(QLineEdit, "telegramTokenInput")
        connect = panel.findChild(QPushButton, "telegramConnectButton")
        assert token is not None and connect is not None
        assert token.echoMode() == QLineEdit.EchoMode.Password
        assert not token.isHidden()
        token.setText("123456:abcdefghijklmnopqrstuvwxyzABCDE")
        connect.click()
        _settle(application, panel)
        assert token.text() == ""
        assert setup.token == "123456:abcdefghijklmnopqrstuvwxyzABCDE"
        assert token.isHidden()
        assert "Telegram подключён" in panel._telegram_status.text()
        assert "доставлено" in panel._telegram_result.text()
    finally:
        panel.shutdown()
        panel.close()


@pytest.mark.parametrize(("state", "copy"), [
    ("ready", "Подключение работает"),
    ("retrying", "Telegram временно недоступен. Доставку повторим автоматически."),
    ("reconnect_required", "Telegram не принимает сообщения. Переподключите бота."),
])
def test_configured_telegram_maps_delivery_state_and_hides_onboarding(
    tmp_path: Path, state: str, copy: str,
) -> None:
    application = QApplication.instance() or QApplication([])
    setup = FakeTelegramSetup(True, state)
    panel = SettingsPanel(
        LocalSettingsService(Path("config/default.toml"), tmp_path / "local.toml", tmp_path), setup,
    )
    try:
        assert panel._telegram_delivery.text() == f"Состояние доставки: {copy}"
        assert panel._telegram_help.isHidden()
        assert panel._telegram_token.isHidden()
        assert panel._telegram_test.isEnabled()
        panel._telegram_test.click()
        _settle(application, panel)
        assert setup.tests == 1 and setup.token is None
        assert "доставлено" in panel._telegram_result.text()
        panel._telegram_reconnect.click()
        assert not panel._telegram_token.isHidden()
        assert panel._telegram_token.text() == ""
        assert not panel._telegram_help.isHidden()
    finally:
        panel.shutdown()
        panel.close()


def test_hidden_obsolete_settings_preserve_backward_compatible_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    application = QApplication.instance() or QApplication([])
    service = LocalSettingsService(Path("config/default.toml"), tmp_path / "local.toml", tmp_path)
    original = service.current_search()
    panel = SettingsPanel(service)
    monkeypatch.setattr(QMessageBox, "information", lambda *_args, **_kwargs: None)
    try:
        labels = " ".join(label.text() for label in panel.findChildren(QLabel))
        assert "Минимальный рейтинг уведомления" not in labels
        assert "Минимальное снижение цены" not in labels
        assert panel.findChild(QCheckBox, "personalizationRankingEnabled") is None
        assert panel.findChild(QPushButton, "savePersonalizationRanking") is None
        panel._save()
        assert service.current_search() == original
        assert not service.current_personalization().ranking_enabled
        application.processEvents()
    finally:
        panel.shutdown()
        panel.close()

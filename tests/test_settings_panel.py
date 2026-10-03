from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QLineEdit, QPushButton

from ai_laptop_hunter.application.local_settings import LocalSettingsService
from ai_laptop_hunter.application.telegram_setup import TelegramSetupResult
from ai_laptop_hunter.domain.errors import ConfigurationError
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


def test_ranking_requires_explicit_save_and_preserves_search(tmp_path: Path) -> None:
    application = QApplication.instance() or QApplication([])
    service = LocalSettingsService(Path("config/default.toml"), tmp_path / "local.toml", tmp_path)
    search = service.current_search()
    panel = SettingsPanel(service)
    try:
        checkbox = panel.findChild(QCheckBox, "personalizationRankingEnabled")
        save = panel.findChild(QPushButton, "savePersonalizationRanking")
        status = panel.findChild(QLabel, "personalizationRankingStatus")
        assert checkbox is not None and save is not None and status is not None
        assert "Выгодное" in checkbox.text()
        assert "Перспективное" in checkbox.text()
        visible = " ".join(label.text() for label in panel.findChildren(QLabel))
        assert "ranking" not in visible
        assert "Hot" not in checkbox.text()
        assert "Potential" not in checkbox.text()
        assert "Chat ID" not in visible
        assert "token" not in visible
        assert not checkbox.isChecked()
        checkbox.setChecked(True)
        assert service.current_personalization().ranking_enabled is False
        save.click()
        assert service.current_personalization().ranking_enabled is True
        assert "Перезапустите" in status.text()
        assert service.current_search() == search
        panel.refresh()
        assert checkbox.isChecked()
        checkbox.setChecked(False)
        save.click()
        assert service.current_personalization().ranking_enabled is False
        application.processEvents()
    finally:
        panel.shutdown()
        panel.close()


def test_ranking_save_failure_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import Mock

    application = QApplication.instance() or QApplication([])
    service = LocalSettingsService(Path("config/default.toml"), tmp_path / "local.toml", tmp_path)
    panel = SettingsPanel(service)
    monkeypatch.setattr(service, "save_personalization", Mock(side_effect=ConfigurationError()))
    try:
        save = panel.findChild(QPushButton, "savePersonalizationRanking")
        status = panel.findChild(QLabel, "personalizationRankingStatus")
        assert save is not None and status is not None
        save.click()
        assert "не сохранён" in status.text()
        assert not (tmp_path / "local.toml").exists()
        application.processEvents()
    finally:
        panel.shutdown()
        panel.close()

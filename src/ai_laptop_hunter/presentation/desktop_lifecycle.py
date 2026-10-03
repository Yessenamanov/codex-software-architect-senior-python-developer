"""Desktop window and system-tray lifecycle coordination."""

from __future__ import annotations

from PySide6.QtCore import QObject
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMenu, QStyle, QSystemTrayIcon

from ai_laptop_hunter.__about__ import PRODUCT_NAME
from ai_laptop_hunter.config.models import DesktopSettings
from ai_laptop_hunter.presentation.dashboard_window import DashboardWindow


class DesktopLifecycle(QObject):
    """Own the optional tray icon and provide one explicit, graceful exit path."""

    def __init__(
        self,
        application: QApplication,
        window: DashboardWindow,
        settings: DesktopSettings,
    ) -> None:
        super().__init__(window)
        self._application = application
        self._window = window
        self._settings = settings
        self._tray: QSystemTrayIcon | None = None
        if settings.tray_enabled and QSystemTrayIcon.isSystemTrayAvailable():
            self._enable_tray()

    @property
    def tray_active(self) -> bool:
        return self._tray is not None

    def show_window(self) -> None:
        self._window.showNormal()
        self._window.activateWindow()
        self._window.raise_()

    def exit_application(self) -> None:
        self._window.request_exit()
        if self._tray is not None:
            self._tray.hide()
        self._application.quit()

    def notify_minimized(self) -> None:
        if self._tray is not None and self._settings.show_minimize_notification:
            self._tray.showMessage(
                PRODUCT_NAME,
                "Приложение продолжает работать в области уведомлений.",
                QSystemTrayIcon.MessageIcon.Information,
                3000,
            )

    def send_windows_notification(self, title: str, message: str) -> bool:
        """Hand one durable notification to Qt; false means retain it for a later retry."""
        if self._tray is None:
            return False
        self._tray.showMessage(
            title,
            message,
            QSystemTrayIcon.MessageIcon.Information,
            10_000,
        )
        return True

    def _enable_tray(self) -> None:
        self._application.setQuitOnLastWindowClosed(False)
        self._window.configure_close_to_tray(self._settings.close_to_tray)
        icon = self._application.windowIcon()
        if icon.isNull():
            icon = self._application.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
        tray = QSystemTrayIcon(icon, self._window)
        tray.setToolTip(PRODUCT_NAME)
        menu = QMenu(self._window)
        show_action = QAction(f"Открыть {PRODUCT_NAME}", menu)
        show_action.triggered.connect(self.show_window)
        exit_action = QAction("Выйти", menu)
        exit_action.triggered.connect(self.exit_application)
        menu.addAction(show_action)
        menu.addSeparator()
        menu.addAction(exit_action)
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        self._window.hidden_to_tray.connect(self.notify_minimized)
        tray.show()
        self._tray = tray

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_window()

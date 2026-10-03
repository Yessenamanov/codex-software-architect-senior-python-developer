"""Guided first-run checklist backed by real local readiness checks."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ai_laptop_hunter.__about__ import PRODUCT_NAME
from ai_laptop_hunter.application.first_run import FirstRunService, FirstRunStatus
from ai_laptop_hunter.domain.errors import ApplicationError, ExternalServiceError
from ai_laptop_hunter.presentation.display import user_message


class FirstRunPanel(QWidget):
    navigate_requested = Signal(str)

    def __init__(self, service: FirstRunService) -> None:
        super().__init__()
        self._service = service
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        intro = QLabel(
            "Настройте Chrome, расширение и уведомления, затем создайте резервную копию."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self._progress = QLabel()
        self._progress.setObjectName("firstRunProgress")
        layout.addWidget(self._progress)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        self._chrome = self._step(grid, 0, 0, "1. Google Chrome")
        self._extension = self._step(grid, 0, 1, f"2. Расширение {PRODUCT_NAME}")
        self._telegram = self._step(grid, 1, 0, "3. Telegram")
        self._backup = self._step(grid, 1, 1, "4. Резервная копия")
        for column in range(2):
            grid.setColumnStretch(column, 1)
        layout.addLayout(grid)

        actions = QHBoxLayout()
        open_chrome = QPushButton("Открыть расширения Chrome")
        open_chrome.clicked.connect(self._open_chrome)
        actions.addWidget(open_chrome)
        open_folder = QPushButton("Открыть папку расширения")
        open_folder.clicked.connect(self._open_extension_folder)
        actions.addWidget(open_folder)
        pairing = QPushButton("Скопировать код")
        pairing.clicked.connect(self._copy_pairing_code)
        actions.addWidget(pairing)
        actions.addStretch()
        layout.addLayout(actions)

        destinations = QHBoxLayout()
        telegram = QPushButton("Настроить Telegram")
        telegram.clicked.connect(lambda: self.navigate_requested.emit("Настройки"))
        destinations.addWidget(telegram)
        backup = QPushButton("Создать резервную копию")
        backup.clicked.connect(lambda: self.navigate_requested.emit("Резервные копии"))
        destinations.addWidget(backup)
        refresh = QPushButton("Обновить проверку")
        refresh.clicked.connect(self.refresh)
        destinations.addWidget(refresh)
        destinations.addStretch()
        layout.addLayout(destinations)

        gate = QFrame()
        gate.setObjectName("infoBanner")
        gate_layout = QVBoxLayout(gate)
        gate_layout.setContentsMargins(16, 12, 16, 12)
        gate_title = QLabel("Сбор OLX")
        gate_title.setObjectName("infoTitle")
        self._olx = QLabel()
        self._olx.setWordWrap(True)
        gate_layout.addWidget(gate_title)
        gate_layout.addWidget(self._olx)
        layout.addWidget(gate)

        footer = QHBoxLayout()
        self._message = QLabel()
        self._message.setWordWrap(True)
        footer.addWidget(self._message, 1)
        self._complete = QPushButton("Подготовка завершена")
        self._complete.setObjectName("completeFirstRunButton")
        self._complete.setProperty("primary", True)
        self._complete.clicked.connect(self._mark_complete)
        footer.addWidget(self._complete)
        layout.addLayout(footer)
        layout.addStretch()
        self.refresh()

    @staticmethod
    def _step(grid: QGridLayout, row: int, column: int, title: str) -> QLabel:
        card = QFrame()
        card.setObjectName("statCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(16, 13, 16, 13)
        heading = QLabel(title)
        heading.setObjectName("statTitle")
        status = QLabel()
        status.setWordWrap(True)
        card_layout.addWidget(heading)
        card_layout.addWidget(status)
        grid.addWidget(card, row, column)
        return status

    def refresh(self) -> None:
        try:
            status = self._service.status()
        except ApplicationError as error:
            self._message.setText(user_message(str(error)))
            return
        self._render(status)

    def _render(self, status: FirstRunStatus) -> None:
        self._progress.setText(f"Шагов выполнено: {status.local_steps_done} из 4")
        self._chrome.setText(_state(status.chrome_installed, "Chrome найден", "Chrome не найден"))
        self._extension.setText(
            _state(
                status.extension_package_ready,
                "Папка расширения готова",
                "Готовая папка расширения отсутствует",
            )
            + (
                "\nСвязь с приложением установлена"
                if status.chrome_connected
                else (
                    "\nОжидается подключение расширения"
                    if status.olx_mode_enabled
                    else "\nСвязь проверится после включения режима OLX"
                )
            )
        )
        self._telegram.setText(
            _state(status.telegram_configured, "Уведомления подключены", "Не подключён")
        )
        self._backup.setText(
            _state(
                status.verified_backup, "Последняя копия проверена",
                user_message(status.backup_detail),
            )
        )
        self._olx.setText(
            "✓ Сбор OLX включён. Можно переходить к контрольному запуску."
            if status.olx_mode_enabled
            else "Сбор OLX отключён в текущей локальной конфигурации."
        )
        self._complete.setEnabled(status.local_ready and not status.completed)
        self._complete.setText(
            "Подготовка отмечена завершённой" if status.completed else "Подготовка завершена"
        )
        self._message.setText(
            (
                "Компьютер готов. Режим сбора OLX включён."
                if status.olx_mode_enabled
                else "Компьютер готов. Режим сбора OLX отключён."
            )
            if status.local_ready
            else "Выполните оставшиеся шаги настройки."
        )

    def _open_chrome(self) -> None:
        self._run_action(
            self._service.extension_setup.open_extensions_page,
            "Страница расширений Chrome открыта.",
        )

    def _open_extension_folder(self) -> None:
        self._run_action(
            self._service.extension_setup.open_extension_directory,
            "Папка расширения открыта.",
        )

    def _copy_pairing_code(self) -> None:
        runtime = self._service.collector_runtime
        if runtime is None:
            self._message.setText("Код сопряжения недоступен в этой сборке.")
            return
        QApplication.clipboard().setText(runtime.pairing_code())
        self._message.setText("Код сопряжения скопирован.")

    def _run_action(self, action: Callable[[], None], success: str) -> None:
        try:
            action()
        except ExternalServiceError as error:
            self._message.setText(user_message(str(error)))
            return
        self.refresh()
        self._message.setText(success)

    def _mark_complete(self) -> None:
        try:
            self._service.mark_completed()
        except ApplicationError as error:
            QMessageBox.warning(self, "Подготовка не завершена", user_message(str(error)))
            return
        self.refresh()
        QMessageBox.information(
            self,
            "Компьютер подготовлен",
            "Локальная настройка завершена. " + self._olx.text(),
        )


def _state(ok: bool, success: str, failure: str) -> str:
    return f"✓ {success}" if ok else f"○ {failure}"

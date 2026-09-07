"""Chrome collector connection, scheduling, and pause controls."""

from __future__ import annotations

from datetime import UTC, datetime

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QVBoxLayout, QWidget

from ai_laptop_hunter.application.collector_runtime import ChromeCollectorRuntime


class CollectorPanel(QWidget):
    def __init__(self, runtime: ChromeCollectorRuntime) -> None:
        super().__init__()
        self._runtime = runtime
        layout = QVBoxLayout(self)
        title = QLabel("Автоматический сбор OLX")
        title.setStyleSheet("font-size: 20px; font-weight: 600;")
        layout.addWidget(title)
        self._status = QLabel()
        self._status.setWordWrap(True)
        layout.addWidget(self._status)
        self._last_success = QLabel()
        layout.addWidget(self._last_success)
        self._error = QLabel()
        self._error.setWordWrap(True)
        layout.addWidget(self._error)
        self._run = QPushButton("Проверить сейчас")
        self._run.clicked.connect(self._runtime.request_run)
        layout.addWidget(self._run)
        self._pause = QPushButton()
        self._pause.clicked.connect(self._toggle_pause)
        layout.addWidget(self._pause)
        pairing = QPushButton("Скопировать код сопряжения")
        pairing.clicked.connect(self._copy_pairing_code)
        layout.addWidget(pairing)
        note = QLabel(
            "Код вставляется один раз в расширение AI Laptop Hunter. Управляемые вкладки "
            "открываются последовательно и закрываются после чтения."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch()
        self._timer = QTimer(self)
        self._timer.setInterval(1_000)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()
        self.refresh()

    def refresh(self) -> None:
        snapshot = self._runtime.snapshot()
        state = {
            "disabled": "Отключён",
            "starting": "Запускается",
            "waiting": "Ожидает Chrome",
            "ready": "Chrome подключён",
            "running": "Идёт проверка",
            "succeeded": "Последняя проверка завершена",
            "failed": "Ошибка сбора",
            "cancelled": "Проверка отменена",
            "paused": "Приостановлен",
        }.get(snapshot.state, snapshot.state)
        self._status.setText(f"Статус: {state}")
        last_success = _last_success(snapshot.last_success_at)
        self._last_success.setText(f"Последний успешный сбор: {last_success}")
        self._error.setText("" if snapshot.error is None else f"Причина: {snapshot.error}")
        self._run.setEnabled(snapshot.enabled and snapshot.connected and not snapshot.paused)
        self._pause.setEnabled(snapshot.enabled)
        self._pause.setText("Продолжить сбор" if snapshot.paused else "Приостановить сбор")

    def _toggle_pause(self) -> None:
        if self._runtime.snapshot().paused:
            self._runtime.resume()
        else:
            self._runtime.pause()
        self.refresh()

    def _copy_pairing_code(self) -> None:
        QApplication.clipboard().setText(self._runtime.pairing_code())
        self._status.setText("Код сопряжения скопирован. Вставьте его в расширение Chrome.")


def _last_success(value: datetime | None) -> str:
    if value is None:
        return "ещё не было"
    seconds = max(0, int((datetime.now(UTC) - value.astimezone(UTC)).total_seconds()))
    if seconds < 60:
        return "только что"
    if seconds < 3_600:
        return f"{seconds // 60} мин. назад"
    if seconds < 86_400:
        return f"{seconds // 3_600} ч. назад"
    return value.astimezone().strftime("%d.%m.%Y %H:%M")

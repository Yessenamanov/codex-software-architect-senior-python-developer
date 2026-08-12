"""Operational diagnostics screen for local dependencies and durable state."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from ai_laptop_hunter.application.health_service import HealthService, HealthStatus


class HealthPanel(QWidget):
    def __init__(self, service: HealthService) -> None:
        super().__init__()
        self._service = service
        layout = QVBoxLayout(self)
        self._summary = QLabel()
        self._summary.setStyleSheet("font-size: 16px; font-weight: 600;")
        layout.addWidget(self._summary)
        run = QPushButton("Запустить самодиагностику")
        run.clicked.connect(self.refresh)
        layout.addWidget(run)
        self._table = QTableWidget(0, 3)
        self._table.setHorizontalHeaderLabels(["Статус", "Проверка", "Результат"])
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self._table)
        self.refresh()

    def refresh(self) -> None:
        report = self._service.run()
        self._summary.setText(
            "Приложение готово к локальной работе"
            if report.operational
            else "Обнаружены ошибки, требующие исправления"
        )
        self._table.setRowCount(len(report.checks))
        for row, check in enumerate(report.checks):
            values = (_status(check.status), check.label, check.details)
            for column, value in enumerate(values):
                self._table.setItem(row, column, QTableWidgetItem(value))


def _status(status: HealthStatus) -> str:
    return {
        HealthStatus.PASS: "OK",
        HealthStatus.WARNING: "Внимание",
        HealthStatus.FAIL: "Ошибка",
        HealthStatus.INFO: "Информация",
    }[status]

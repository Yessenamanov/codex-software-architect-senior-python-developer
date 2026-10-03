"""Operational diagnostics screen for local dependencies and durable state."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ai_laptop_hunter.application.health_service import HealthReport, HealthService, HealthStatus
from ai_laptop_hunter.build_info import current_build_info
from ai_laptop_hunter.presentation.background_tasks import (
    BackgroundTaskRunner,
    TaskContext,
    TaskHandle,
)
from ai_laptop_hunter.presentation.display import diagnostic_message


class HealthPanel(QWidget):
    def __init__(self, service: HealthService) -> None:
        super().__init__()
        self._service = service
        self._runner = BackgroundTaskRunner(self)
        self._active_task: TaskHandle | None = None
        layout = QVBoxLayout(self)
        build = current_build_info()
        self._build_identity = QLabel(
            f"Версия {build.app_version} · Git {build.short_git_sha}\n"
            f"Полный идентификатор сборки: {build.git_sha}"
        )
        self._build_identity.setObjectName("buildIdentity")
        layout.addWidget(self._build_identity)
        self._summary = QLabel()
        self._summary.setStyleSheet("font-size: 16px; font-weight: 600;")
        layout.addWidget(self._summary)
        controls = QHBoxLayout()
        self._run = QPushButton("Запустить самодиагностику")
        self._run.clicked.connect(self.refresh)
        self._cancel = QPushButton("Отменить")
        self._cancel.setEnabled(False)
        self._cancel.clicked.connect(self.cancel)
        controls.addWidget(self._run)
        controls.addWidget(self._cancel)
        controls.addStretch()
        layout.addLayout(controls)
        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        layout.addWidget(self._progress)
        self._table = QTableWidget(0, 3)
        self._table.setHorizontalHeaderLabels(["Статус", "Проверка", "Результат"])
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._table.setWordWrap(True)
        layout.addWidget(self._table)
        self._summary.setText("Самодиагностика ещё не запускалась")

    def refresh(self) -> None:
        if self._active_task is not None:
            return
        self._run.setEnabled(False)
        self._cancel.setEnabled(True)
        self._progress.setValue(0)
        self._summary.setText("Выполняется самодиагностика…")
        task = self._runner.start(
            self._run_health_check,
            on_progress=self._on_progress,
            on_succeeded=self._show_report,
            on_failed=self._show_error,
            on_cancelled=self._show_cancelled,
            on_finished=self._finish_task,
        )
        self._active_task = task

    def cancel(self) -> None:
        if self._active_task is not None:
            self._active_task.cancel()
            self._cancel.setEnabled(False)
            self._summary.setText("Запрошена отмена…")

    def shutdown(self) -> None:
        self._runner.shutdown()

    def _run_health_check(self, context: TaskContext) -> object:
        return self._service.run(context.report_progress, context.cancellation_requested)

    def _on_progress(self, percent: int, message: str) -> None:
        self._progress.setValue(percent)
        self._summary.setText(diagnostic_message(message))

    def _show_report(self, result: object) -> None:
        if not isinstance(result, HealthReport):
            self._show_error("Фоновая задача вернула неизвестный результат")
            return
        report = result
        self._summary.setText(
            "Обнаружены ошибки, требующие исправления"
            if not report.operational
            else (
                "Локальная работа доступна; есть замечания в диагностике"
                if report.has_warnings
                else "Приложение готово к локальной работе"
            )
        )
        self._table.setRowCount(len(report.checks))
        for row, check in enumerate(report.checks):
            details = (
                "Последняя резервная копия прошла проверку"
                if check.code == "backup" and check.status is HealthStatus.PASS
                else diagnostic_message(check.details)
            )
            values = (
                _status(check.status), diagnostic_message(check.label), details,
            )
            for column, value in enumerate(values):
                self._table.setItem(row, column, QTableWidgetItem(value))
                item = self._table.item(row, column)
                if item is not None:
                    item.setToolTip(value)
        self._table.resizeRowsToContents()

    def _show_error(self, details: str) -> None:
        self._summary.setText(f"Ошибка самодиагностики: {diagnostic_message(details)}")

    def _show_cancelled(self) -> None:
        self._summary.setText("Самодиагностика отменена")

    def _finish_task(self) -> None:
        self._active_task = None
        self._run.setEnabled(True)
        self._cancel.setEnabled(False)


def _status(status: HealthStatus) -> str:
    return {
        HealthStatus.PASS: "В порядке",
        HealthStatus.WARNING: "Внимание",
        HealthStatus.FAIL: "Ошибка",
        HealthStatus.INFO: "Информация",
    }[status]

"""Chrome collector connection, scheduling, and pause controls."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QApplication,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ai_laptop_hunter.application.automation_acceptance import (
    AutomationAcceptanceReport,
    OfflineAutomationAcceptanceService,
)
from ai_laptop_hunter.application.chrome_extension_setup import ChromeExtensionSetup
from ai_laptop_hunter.application.collector_runtime import ChromeCollectorRuntime
from ai_laptop_hunter.application.local_settings import (
    AutomationPreferences,
    AutomationState,
    LocalSettingsService,
)
from ai_laptop_hunter.domain.errors import ConfigurationError, ExternalServiceError
from ai_laptop_hunter.presentation.background_tasks import (
    BackgroundTaskRunner,
    TaskContext,
    TaskHandle,
)


class CollectorPanel(QWidget):
    def __init__(
        self,
        runtime: ChromeCollectorRuntime,
        extension_setup: ChromeExtensionSetup | None = None,
        settings_service: LocalSettingsService | None = None,
    ) -> None:
        super().__init__()
        self._runtime = runtime
        self._extension_setup = extension_setup
        self._settings_service = settings_service
        self._automation_state: AutomationState | None = None
        self._acceptance = OfflineAutomationAcceptanceService()
        self._acceptance_runner = BackgroundTaskRunner(self)
        self._acceptance_task: TaskHandle | None = None
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setObjectName("collectorScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget(scroll)
        content.setObjectName("collectorContent")
        layout = QVBoxLayout(content)
        scroll.setWidget(content)
        root.addWidget(scroll)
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
        self._setup_status = QLabel()
        self._setup_status.setObjectName("chromeExtensionSetupStatus")
        self._setup_status.setWordWrap(True)
        layout.addWidget(self._setup_status)
        self._progress = QProgressBar()
        self._progress.setRange(0, 1)
        self._progress.setValue(0)
        self._progress.setFormat("Ожидание запуска")
        layout.addWidget(self._progress)
        self._run_result = QLabel()
        self._run_result.setObjectName("collectorRunResult")
        self._run_result.setWordWrap(True)
        layout.addWidget(self._run_result)
        self._run = QPushButton("Проверить сейчас")
        self._run.clicked.connect(self._runtime.request_run)
        self._cancel = QPushButton("Отменить текущий сбор")
        self._cancel.clicked.connect(self._runtime.cancel_run)
        self._cancel.setEnabled(False)
        self._pause = QPushButton()
        self._pause.clicked.connect(self._toggle_pause)
        collector_actions = QHBoxLayout()
        collector_actions.addWidget(self._run)
        collector_actions.addWidget(self._cancel)
        collector_actions.addWidget(self._pause)
        layout.addLayout(collector_actions)
        self._acceptance_run = QPushButton("Проверить автоматику без OLX")
        self._acceptance_run.setObjectName("offlineAutomationCheckButton")
        self._acceptance_run.clicked.connect(self._start_offline_acceptance)
        self._acceptance_cancel = QPushButton("Отменить безопасную проверку")
        self._acceptance_cancel.setEnabled(False)
        self._acceptance_cancel.clicked.connect(self._cancel_offline_acceptance)
        acceptance_actions = QHBoxLayout()
        acceptance_actions.addWidget(self._acceptance_run)
        acceptance_actions.addWidget(self._acceptance_cancel)
        layout.addLayout(acceptance_actions)
        self._acceptance_progress = QProgressBar()
        self._acceptance_progress.setObjectName("offlineAutomationProgress")
        self._acceptance_progress.setRange(0, 100)
        self._acceptance_progress.setValue(0)
        self._acceptance_progress.setFormat("Безопасная проверка ещё не запускалась")
        layout.addWidget(self._acceptance_progress)
        automation_title = QLabel("Включение после ответа OLX")
        automation_title.setStyleSheet("font-size: 18px; font-weight: 600; margin-top: 8px;")
        layout.addWidget(automation_title)
        self._automation_status = QLabel()
        self._automation_status.setObjectName("automationSwitchStatus")
        self._automation_status.setWordWrap(True)
        layout.addWidget(self._automation_status)
        automation_form = QFormLayout()
        self._approval_reference = QLineEdit()
        self._approval_reference.setObjectName("olxApprovalReference")
        self._approval_reference.setMaxLength(200)
        self._approval_reference.setPlaceholderText("Например: обращение OLX №12345 от 10.09.2026")
        self._maximum_details = QSpinBox()
        self._maximum_details.setRange(1, 200)
        self._minimum_delay = QSpinBox()
        self._minimum_delay.setRange(10, 300)
        self._minimum_delay.setSuffix(" сек.")
        self._retention_days = QSpinBox()
        self._retention_days.setRange(1, 3_650)
        self._retention_days.setSuffix(" дн.")
        automation_form.addRow("Ссылка на ответ OLX", self._approval_reference)
        automation_form.addRow("Карточек за один запуск", self._maximum_details)
        automation_form.addRow("Пауза между страницами", self._minimum_delay)
        automation_form.addRow("Хранение исходных данных", self._retention_days)
        layout.addLayout(automation_form)
        self._automation_toggle = QPushButton()
        self._automation_toggle.setObjectName("automationToggleButton")
        self._automation_toggle.clicked.connect(self._toggle_automation)
        layout.addWidget(self._automation_toggle)
        if extension_setup is not None:
            extension_actions = QHBoxLayout()
            open_chrome = QPushButton("Открыть расширения Chrome")
            open_chrome.setObjectName("openChromeExtensionsButton")
            open_chrome.clicked.connect(self._open_chrome_extensions)
            extension_actions.addWidget(open_chrome)
            open_folder = QPushButton("Открыть папку расширения")
            open_folder.setObjectName("openChromeExtensionFolderButton")
            open_folder.clicked.connect(self._open_extension_folder)
            extension_actions.addWidget(open_folder)
            layout.addLayout(extension_actions)
        pairing = QPushButton("Скопировать код сопряжения")
        pairing.setObjectName("copyPairingCodeButton")
        pairing.clicked.connect(self._copy_pairing_code)
        layout.addWidget(pairing)
        note = QLabel(
            "Код вставляется один раз в расширение AI Laptop Hunter. Управляемые вкладки "
            "открываются последовательно и закрываются после чтения. Безопасная проверка "
            "работает только во временной базе и не открывает OLX."
            + (
                f"\nПапка расширения: {extension_setup.extension_directory}"
                if extension_setup is not None
                else ""
            )
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch()
        self._timer = QTimer(self)
        self._timer.setInterval(1_000)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()
        self._refresh_automation_settings()
        self.refresh()

    def shutdown(self) -> None:
        self._acceptance_runner.shutdown()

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
        self._run.setEnabled(
            snapshot.enabled
            and snapshot.connected
            and not snapshot.paused
            and snapshot.state != "running"
        )
        self._cancel.setEnabled(snapshot.state == "running" or snapshot.paused)
        self._render_progress(
            snapshot.state,
            snapshot.phase,
            snapshot.completed,
            snapshot.total,
            snapshot.detail_count,
            snapshot.planned_count,
        )
        result = {
            "succeeded": {
                "target_reached": "Сбор завершён: цель достигнута",
                "results_exhausted": "Сбор завершён: доступные результаты исчерпаны",
                "request_budget_exhausted": "Сбор завершён: бюджет запросов исчерпан",
            }.get(snapshot.exhaustion_reason or "", "Сбор завершён"),
            "failed": "Сбор завершился ошибкой",
            "cancelled": "Сбор отменён",
        }.get(snapshot.state)
        self._run_result.setText(
            f"Новых/изменённых: {snapshot.processed_count}"
            + (f" · {result}" if result is not None else "")
            if snapshot.phase is not None or result is not None
            else ""
        )
        self._pause.setEnabled(snapshot.enabled)
        self._pause.setText("Продолжить сбор" if snapshot.paused else "Приостановить сбор")

    def _render_progress(
        self,
        state: str,
        phase: str | None,
        completed: int,
        total: int,
        detail_count: int,
        planned_count: int,
    ) -> None:
        if planned_count > 0 or phase in {"detail", "ingestion"}:
            self._progress.setRange(0, max(1, planned_count))
            self._progress.setValue(detail_count)
            self._progress.setFormat(f"Прочитано карточек: {detail_count} из {planned_count}")
            return
        if state == "running" and total <= 0:
            self._progress.setRange(0, 0)
            self._progress.setFormat("Подготовка запуска…")
            return
        maximum = max(1, total)
        self._progress.setRange(0, maximum)
        self._progress.setValue(min(completed, maximum))
        phase_label = {
            "search": "Поиск объявлений",
            "detail": "Чтение карточек",
            "ingestion": "Сохранение результатов",
        }.get(phase or "", "Прогресс")
        if state == "succeeded":
            self._progress.setValue(maximum)
            self._progress.setFormat("Последний сбор завершён")
        elif state == "cancelled":
            self._progress.setFormat("Сбор отменён")
        elif state == "failed":
            self._progress.setFormat("Сбор завершился ошибкой")
        elif total > 0:
            self._progress.setFormat(f"{phase_label}: %v из %m")
        else:
            self._progress.setFormat("Ожидание запуска")

    def _toggle_pause(self) -> None:
        if self._runtime.snapshot().paused:
            self._runtime.resume()
        else:
            self._runtime.pause()
        self.refresh()

    def _start_offline_acceptance(self) -> None:
        if self._acceptance_task is not None:
            return
        self._acceptance_run.setEnabled(False)
        self._acceptance_cancel.setEnabled(True)
        self._acceptance_progress.setValue(0)
        self._acceptance_progress.setFormat("Подготовка изолированной проверки…")
        self._acceptance_task = self._acceptance_runner.start(
            self._run_offline_acceptance,
            on_progress=self._show_acceptance_progress,
            on_succeeded=self._show_acceptance_result,
            on_failed=self._show_acceptance_error,
            on_cancelled=lambda: self._acceptance_progress.setFormat("Проверка отменена"),
            on_finished=self._finish_offline_acceptance,
        )

    def _cancel_offline_acceptance(self) -> None:
        if self._acceptance_task is not None:
            self._acceptance_task.cancel()
            self._acceptance_cancel.setEnabled(False)

    def _run_offline_acceptance(self, context: TaskContext) -> object:
        return self._acceptance.run(
            progress_callback=context.report_progress,
            cancellation_requested=context.cancellation_requested,
        )

    def _show_acceptance_progress(self, percent: int, message: str) -> None:
        self._acceptance_progress.setValue(percent)
        self._acceptance_progress.setFormat(message)

    def _show_acceptance_result(self, result: object) -> None:
        if not isinstance(result, AutomationAcceptanceReport):
            self._show_acceptance_error("неизвестный результат")
            return
        self._acceptance_progress.setValue(100)
        self._acceptance_progress.setFormat(
            f"Готово: {result.runs_completed} цикла, без дублей, изменение цены сохранено"
        )

    def _show_acceptance_error(self, details: str) -> None:
        self._acceptance_progress.setFormat(f"Ошибка безопасной проверки: {details}")

    def _finish_offline_acceptance(self) -> None:
        self._acceptance_task = None
        self._acceptance_run.setEnabled(True)
        self._acceptance_cancel.setEnabled(False)

    def _refresh_automation_settings(self) -> None:
        service = self._settings_service
        if service is None:
            self._automation_status.setText("Переключатель недоступен в этой сборке.")
            self._automation_toggle.setText("Включить автоматизацию")
            self._automation_toggle.setEnabled(False)
            return
        try:
            state = service.current_automation()
        except ConfigurationError as error:
            self._automation_status.setText(f"Ошибка настроек: {error}")
            self._automation_toggle.setEnabled(False)
            return
        self._automation_state = state
        self._approval_reference.setText(state.approval_reference)
        self._maximum_details.setValue(state.max_detail_pages)
        self._minimum_delay.setValue(state.minimum_delay_seconds)
        self._retention_days.setValue(state.source_evidence_days)
        self._automation_status.setText(
            "Автоматический сбор включён. Перезапустите приложение, если параметры менялись."
            if state.enabled
            else (
                "Автоматический сбор выключен; письменное разрешение уже записано."
                if state.approval_confirmed
                else "Автоматический сбор выключен и ожидает письменного ответа OLX."
            )
        )
        self._automation_toggle.setText(
            "Выключить автоматизацию" if state.enabled else "Включить автоматизацию"
        )
        self._automation_toggle.setEnabled(True)

    def _toggle_automation(self) -> None:
        service = self._settings_service
        state = self._automation_state
        if service is None or state is None:
            return
        enabling = not state.enabled
        if enabling:
            chrome = self._extension_setup.status() if self._extension_setup is not None else None
            if chrome is not None and (
                not chrome.chrome_installed or not chrome.extension_package_ready
            ):
                QMessageBox.warning(
                    self,
                    "Автоматизация не включена",
                    "Сначала установите Chrome и загрузите расширение AI Laptop Hunter.",
                )
                return
            answer = QMessageBox.question(
                self,
                "Включить автоматический сбор?",
                "Подтвердите, что получили письменный ответ OLX и внесённые лимиты, пауза "
                "и срок хранения ему соответствуют. После сохранения потребуется перезапуск.",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        preferences = (
            AutomationPreferences(
                enabled=True,
                approval_reference=self._approval_reference.text(),
                max_detail_pages=self._maximum_details.value(),
                minimum_delay_seconds=self._minimum_delay.value(),
                source_evidence_days=self._retention_days.value(),
            )
            if enabling
            else AutomationPreferences(
                enabled=False,
                approval_reference=state.approval_reference,
                max_detail_pages=state.max_detail_pages,
                minimum_delay_seconds=state.minimum_delay_seconds,
                source_evidence_days=state.source_evidence_days,
            )
        )
        try:
            service.save_automation(preferences)
        except ConfigurationError as error:
            QMessageBox.warning(self, "Настройки не сохранены", str(error))
            return
        if not enabling:
            self._runtime.pause()
            self._runtime.cancel_run()
        self._refresh_automation_settings()
        QMessageBox.information(
            self,
            "Настройки сохранены",
            "Автоматизация будет включена после перезапуска приложения."
            if enabling
            else "Новые запуски остановлены. После перезапуска сбор останется выключенным.",
        )

    def _copy_pairing_code(self) -> None:
        QApplication.clipboard().setText(self._runtime.pairing_code())
        self._setup_status.setText("Код сопряжения скопирован. Вставьте его в расширение Chrome.")

    def _open_chrome_extensions(self) -> None:
        self._run_setup_action(
            self._extension_setup.open_extensions_page if self._extension_setup else None,
            "Открыта страница расширений Chrome. Включите режим разработчика и нажмите "
            "«Загрузить распакованное расширение».",
        )

    def _open_extension_folder(self) -> None:
        self._run_setup_action(
            self._extension_setup.open_extension_directory if self._extension_setup else None,
            "Папка расширения открыта. Выберите именно эту папку в окне Chrome.",
        )

    def _run_setup_action(self, action: Callable[[], None] | None, success_message: str) -> None:
        if action is None:
            return
        try:
            action()
        except ExternalServiceError as error:
            self._setup_status.setText(f"Статус настройки: {error}")
            return
        self._setup_status.setText(f"Статус настройки: {success_message}")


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

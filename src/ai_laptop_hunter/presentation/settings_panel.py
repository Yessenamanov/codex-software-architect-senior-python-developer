"""Local search preferences and user-initiated Telegram connection."""
from __future__ import annotations

from typing import Protocol

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ai_laptop_hunter.application.local_settings import LocalSettingsService, SearchPreferences
from ai_laptop_hunter.domain.errors import ConfigurationError
from ai_laptop_hunter.presentation.background_tasks import BackgroundTaskRunner, TaskContext
from ai_laptop_hunter.presentation.display import user_message


class TelegramSetup(Protocol):
    def is_configured(self) -> bool: ...
    def delivery_state(self) -> str: ...
    def connect(self, raw_token: str) -> object: ...
    def test(self) -> object: ...


class SettingsPanel(QWidget):
    def __init__(self, service: LocalSettingsService,
                 telegram_setup: TelegramSetup | None = None) -> None:
        super().__init__()
        self._service = service
        self._telegram_setup = telegram_setup
        self._tasks = BackgroundTaskRunner(self, maximum_threads=1)
        self._telegram_busy = False
        self._reconnecting = False
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setObjectName("settingsScroll")
        scroll.setWidgetResizable(True)
        page = QWidget()
        page.setObjectName("settingsContent")
        layout = QVBoxLayout(page)
        scroll.setWidget(page)
        root.addWidget(scroll)
        note = QLabel("Настройки сохраняются только на этом компьютере.")
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        self._interval = QComboBox()
        for minutes in (5, 15, 30, 60):
            self._interval.addItem(f"{minutes} минут" if minutes < 60 else "1 час", minutes)
        self._cities = QLineEdit()
        self._cities.setPlaceholderText("Например: Астана, Алматы")
        self._minimum_price = QSpinBox()
        self._maximum_price = QSpinBox()
        for control in (self._minimum_price, self._maximum_price):
            control.setRange(0, 2_000_000_000)
            control.setSpecialValueText("Не задано")
            control.setSuffix(" ₸")
        form.addRow("Интервал проверки", self._interval)
        form.addRow("Города через запятую", self._cities)
        form.addRow("Цена от", self._minimum_price)
        form.addRow("Цена до", self._maximum_price)
        layout.addLayout(form)
        save = QPushButton("Сохранить настройки")
        save.clicked.connect(self._save)
        layout.addWidget(save)
        title = QLabel("Telegram")
        title.setStyleSheet("font-size: 18px; font-weight: 600; margin-top: 14px;")
        layout.addWidget(title)
        self._telegram_status = QLabel()
        self._telegram_status.setObjectName("telegramStatus")
        self._telegram_status.setWordWrap(True)
        layout.addWidget(self._telegram_status)
        self._telegram_delivery = QLabel()
        self._telegram_delivery.setObjectName("telegramDeliveryState")
        self._telegram_delivery.setWordWrap(True)
        layout.addWidget(self._telegram_delivery)
        self._telegram_result = QLabel()
        self._telegram_result.setObjectName("telegramActionResult")
        self._telegram_result.setWordWrap(True)
        layout.addWidget(self._telegram_result)
        actions = QHBoxLayout()
        self._telegram_test = QPushButton("Отправить тест")
        self._telegram_test.setObjectName("telegramTestButton")
        self._telegram_test.clicked.connect(self._test_telegram)
        actions.addWidget(self._telegram_test)
        self._telegram_reconnect = QPushButton("Переподключить")
        self._telegram_reconnect.setObjectName("telegramReconnectButton")
        self._telegram_reconnect.clicked.connect(self._reconnect_telegram)
        actions.addWidget(self._telegram_reconnect)
        layout.addLayout(actions)
        self._telegram_help = QLabel(
            "Создайте бота через @BotFather, отправьте ему одно личное сообщение, "
            "вставьте токен и подключите Telegram. Токен и номер чата хранятся только "
            "в Диспетчере учётных данных Windows."
        )
        self._telegram_help.setObjectName("telegramOnboarding")
        self._telegram_help.setWordWrap(True)
        layout.addWidget(self._telegram_help)
        self._telegram_token = QLineEdit()
        self._telegram_token.setObjectName("telegramTokenInput")
        self._telegram_token.setEchoMode(QLineEdit.EchoMode.Password)
        self._telegram_token.setPlaceholderText("Токен от BotFather")
        layout.addWidget(self._telegram_token)
        self._telegram_connect = QPushButton("Подключить и отправить тест")
        self._telegram_connect.setObjectName("telegramConnectButton")
        self._telegram_connect.clicked.connect(self._connect_telegram)
        layout.addWidget(self._telegram_connect)
        layout.addStretch()
        self._telegram_timer = QTimer(self)
        self._telegram_timer.setInterval(2_000)
        self._telegram_timer.timeout.connect(
            lambda: self._refresh_telegram() if self.isVisible() else None
        )
        self._telegram_timer.start()
        self.refresh()

    def refresh(self) -> None:
        settings = self._service.current_search()
        index = self._interval.findData(settings.interval_minutes)
        if index >= 0:
            self._interval.setCurrentIndex(index)
        self._cities.setText(", ".join(settings.cities))
        self._minimum_price.setValue(settings.minimum_price or 0)
        self._maximum_price.setValue(settings.maximum_price or 0)
        self._refresh_telegram()

    def _refresh_telegram(self) -> None:
        if self._telegram_busy:
            return
        setup = self._telegram_setup
        configured = False
        state = "unconfigured"
        if setup is None:
            self._telegram_status.setText("Telegram недоступен в этой сборке.")
        else:
            try:
                configured = setup.is_configured()
                state = setup.delivery_state()
            except ConfigurationError as error:
                self._telegram_status.setText(user_message(str(error)))
            else:
                if not configured:
                    self._telegram_status.setText(
                        "Telegram не подключён. Настройте бота для уведомлений."
                    )
                elif state == "reconnect_required":
                    self._telegram_status.setText(
                        "Telegram требует переподключения. Уведомления отправляются при "
                        "переходе объявления в состояние «Выгодное»."
                    )
                else:
                    self._telegram_status.setText(
                        "Telegram подключён. Уведомления отправляются при переходе объявления "
                        "в состояние «Выгодное»."
                    )
        label = {
            "ready": "Подключение работает",
            "retrying": "Telegram временно недоступен. Доставку повторим автоматически.",
            "reconnect_required": "Telegram не принимает сообщения. Переподключите бота.",
            "failed": "Доставка недоступна — перезапустите приложение",
            "starting": "Проверяем подключение…",
            "stopped": "Доставка остановлена",
            "unconfigured": "Не подключён",
        }.get(state, "Проверяем подключение…")
        self._telegram_delivery.setText(f"Состояние доставки: {label}")
        onboarding = not configured or self._reconnecting
        for widget in (self._telegram_help, self._telegram_token, self._telegram_connect):
            widget.setVisible(onboarding)
        self._telegram_connect.setEnabled(setup is not None)
        self._telegram_test.setVisible(configured)
        self._telegram_reconnect.setVisible(configured)
        self._telegram_test.setEnabled(configured and setup is not None)
        self._telegram_reconnect.setEnabled(configured and setup is not None)

    def _save(self) -> None:
        current = self._service.current_search()
        preferences = SearchPreferences(
            interval_minutes=int(self._interval.currentData()),
            minimum_notification_score=current.minimum_notification_score,
            minimum_price_drop_percent=current.minimum_price_drop_percent,
            cities=tuple(self._cities.text().split(",")),
            minimum_price=self._minimum_price.value() or None,
            maximum_price=self._maximum_price.value() or None,
        )
        try:
            self._service.save_search(preferences)
        except ConfigurationError as error:
            QMessageBox.warning(self, "Настройки не сохранены", user_message(str(error)))
            return
        self.refresh()
        QMessageBox.information(self, "Настройки сохранены", "Настройки проверены и сохранены.")

    def shutdown(self) -> None:
        self._telegram_timer.stop()
        self._tasks.shutdown()

    def _reconnect_telegram(self) -> None:
        self._reconnecting = True
        self._telegram_result.clear()
        self._refresh_telegram()
        self._telegram_token.setFocus()

    def _set_telegram_busy(self, busy: bool) -> None:
        self._telegram_busy = busy
        for button in (self._telegram_connect, self._telegram_test, self._telegram_reconnect):
            button.setEnabled(not busy and self._telegram_setup is not None)
        if not busy:
            self._refresh_telegram()

    def _connect_telegram(self) -> None:
        setup = self._telegram_setup
        token = self._telegram_token.text().strip()
        if setup is None or not token:
            self._telegram_result.setText("Вставьте токен, полученный от BotFather.")
            return
        self._telegram_token.clear()
        self._set_telegram_busy(True)
        self._telegram_result.setText("Проверяю бота и ищу ваше сообщение…")

        def connect(_context: TaskContext) -> object:
            return setup.connect(token)

        self._tasks.start(connect, on_succeeded=self._telegram_connected,
                          on_failed=self._telegram_failed,
                          on_finished=lambda: self._set_telegram_busy(False))

    def _test_telegram(self) -> None:
        setup = self._telegram_setup
        if setup is None:
            return
        self._set_telegram_busy(True)
        self._telegram_result.setText("Отправляю тестовое сообщение…")
        self._tasks.start(
            lambda _context: setup.test(),
            on_succeeded=lambda _result: self._telegram_result.setText(
                "Тестовое сообщение доставлено."
            ),
            on_failed=self._telegram_failed,
            on_finished=lambda: self._set_telegram_busy(False),
        )

    def _telegram_connected(self, _result: object) -> None:
        self._reconnecting = False
        self._telegram_result.setText("Telegram подключён, тестовое сообщение доставлено.")

    def _telegram_failed(self, message: str) -> None:
        self._telegram_result.setText(f"Не удалось отправить сообщение: {user_message(message)}")

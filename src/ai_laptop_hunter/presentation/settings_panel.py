"""Small settings screen for validated local search preferences."""

from __future__ import annotations

from typing import Protocol

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ai_laptop_hunter.application.local_settings import (
    LocalSettingsService,
    PersonalizationPreferences,
    SearchPreferences,
)
from ai_laptop_hunter.domain.errors import ConfigurationError
from ai_laptop_hunter.presentation.background_tasks import BackgroundTaskRunner, TaskContext
from ai_laptop_hunter.presentation.display import deal_band_label, user_message


class TelegramSetup(Protocol):
    def is_configured(self) -> bool: ...

    def connect(self, raw_token: str) -> object: ...


class SettingsPanel(QWidget):
    def __init__(
        self,
        service: LocalSettingsService,
        telegram_setup: TelegramSetup | None = None,
    ) -> None:
        super().__init__()
        self._service = service
        self._telegram_setup = telegram_setup
        self._tasks = BackgroundTaskRunner(self, maximum_threads=1)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        layout = QVBoxLayout(page)
        scroll.setWidget(page)
        root.addWidget(scroll)
        note = QLabel(
            "Настройки сохраняются только на этом компьютере. Изменения интервала и "
            "уведомлений применятся после перезапуска приложения."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        self._interval = QComboBox()
        for minutes in (5, 15, 30, 60):
            self._interval.addItem(f"{minutes} минут" if minutes < 60 else "1 час", minutes)
        self._score = QSpinBox()
        self._score.setRange(0, 100)
        self._price_drop = QDoubleSpinBox()
        self._price_drop.setRange(0, 100)
        self._price_drop.setDecimals(1)
        self._price_drop.setSuffix(" %")
        self._cities = QLineEdit()
        self._cities.setPlaceholderText("Например: Астана, Алматы")
        self._minimum_price = QSpinBox()
        self._maximum_price = QSpinBox()
        for control in (self._minimum_price, self._maximum_price):
            control.setRange(0, 2_000_000_000)
            control.setSpecialValueText("Не задано")
            control.setSuffix(" ₸")
        form.addRow("Интервал проверки", self._interval)
        form.addRow("Минимальный рейтинг уведомления", self._score)
        form.addRow("Минимальное снижение цены", self._price_drop)
        form.addRow("Города через запятую", self._cities)
        form.addRow("Цена от", self._minimum_price)
        form.addRow("Цена до", self._maximum_price)
        layout.addLayout(form)
        save = QPushButton("Сохранить настройки")
        save.clicked.connect(self._save)
        layout.addWidget(save)
        self._ranking = QCheckBox(
            f"Персональный порядок в категориях «{deal_band_label('hot')}» "
            f"и «{deal_band_label('potential')}»"
        )
        self._ranking.setObjectName("personalizationRankingEnabled")
        layout.addWidget(self._ranking)
        ranking_note = QLabel(
            "По умолчанию выключено. Изменение применяется после перезапуска. "
            "Выбор модели сам по себе не включает персональный порядок. "
            "При недоступности модели или неполных данных сохраняется обычный порядок."
        )
        ranking_note.setWordWrap(True)
        layout.addWidget(ranking_note)
        ranking_save = QPushButton("Сохранить персональный порядок")
        ranking_save.setObjectName("savePersonalizationRanking")
        ranking_save.clicked.connect(self._save_personalization)
        layout.addWidget(ranking_save)
        self._ranking_status = QLabel()
        self._ranking_status.setObjectName("personalizationRankingStatus")
        self._ranking_status.setWordWrap(True)
        layout.addWidget(self._ranking_status)
        telegram_title = QLabel("Telegram")
        telegram_title.setStyleSheet("font-size: 18px; font-weight: 600; margin-top: 14px;")
        layout.addWidget(telegram_title)
        telegram_help = QLabel(
            "Создайте личного бота через @BotFather, отправьте боту любое сообщение, "
            "затем вставьте токен. Приложение найдёт ваш чат автоматически. "
            "Токен и номер чата сохраняются только в Диспетчере учётных данных Windows."
        )
        telegram_help.setWordWrap(True)
        layout.addWidget(telegram_help)
        self._telegram_status = QLabel()
        self._telegram_status.setObjectName("telegramStatus")
        layout.addWidget(self._telegram_status)
        self._telegram_token = QLineEdit()
        self._telegram_token.setObjectName("telegramTokenInput")
        self._telegram_token.setEchoMode(QLineEdit.EchoMode.Password)
        self._telegram_token.setPlaceholderText("Токен от BotFather")
        layout.addWidget(self._telegram_token)
        self._telegram_connect = QPushButton("Подключить и отправить тест")
        self._telegram_connect.setObjectName("telegramConnectButton")
        self._telegram_connect.clicked.connect(self._connect_telegram)
        self._telegram_connect.setEnabled(telegram_setup is not None)
        layout.addWidget(self._telegram_connect)
        layout.addStretch()
        self.refresh()

    def refresh(self) -> None:
        self._ranking.setChecked(self._service.current_personalization().ranking_enabled)
        settings = self._service.current_search()
        index = self._interval.findData(settings.interval_minutes)
        if index >= 0:
            self._interval.setCurrentIndex(index)
        self._score.setValue(settings.minimum_notification_score)
        self._price_drop.setValue(settings.minimum_price_drop_percent)
        self._cities.setText(", ".join(settings.cities))
        self._minimum_price.setValue(settings.minimum_price or 0)
        self._maximum_price.setValue(settings.maximum_price or 0)
        if self._telegram_setup is None:
            self._telegram_status.setText("Telegram недоступен в этой сборке.")
        else:
            try:
                configured = self._telegram_setup.is_configured()
            except ConfigurationError as error:
                self._telegram_status.setText(user_message(str(error)))
            else:
                self._telegram_status.setText(
                    "Telegram подключён." if configured else "Telegram ещё не подключён."
                )

    def _save(self) -> None:
        preferences = SearchPreferences(
            interval_minutes=int(self._interval.currentData()),
            minimum_notification_score=self._score.value(),
            minimum_price_drop_percent=self._price_drop.value(),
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
        QMessageBox.information(
            self,
            "Настройки сохранены",
            "Настройки проверены и сохранены. Перезапустите приложение для их применения.",
        )

    def shutdown(self) -> None:
        self._tasks.shutdown()

    def _save_personalization(self) -> None:
        try:
            self._service.save_personalization(
                PersonalizationPreferences(self._ranking.isChecked())
            )
        except ConfigurationError:
            self._ranking_status.setText(
                "Персональный порядок не сохранён: проверьте локальную конфигурацию."
            )
            return
        self._ranking_status.setText(
            "Персональный порядок сохранён. Перезапустите приложение для применения."
        )

    def _connect_telegram(self) -> None:
        setup = self._telegram_setup
        token = self._telegram_token.text().strip()
        if setup is None or not token:
            QMessageBox.warning(self, "Telegram", "Вставьте токен, полученный от BotFather.")
            return
        self._telegram_token.clear()
        self._telegram_connect.setEnabled(False)
        self._telegram_status.setText("Проверяю бота и ищу ваше сообщение…")

        def connect(_context: TaskContext) -> object:
            return setup.connect(token)

        self._tasks.start(
            connect,
            on_succeeded=self._telegram_connected,
            on_failed=self._telegram_failed,
            on_finished=lambda: self._telegram_connect.setEnabled(True),
        )

    def _telegram_connected(self, _result: object) -> None:
        self._telegram_status.setText("Telegram подключён, тестовое сообщение доставлено.")

    def _telegram_failed(self, message: str) -> None:
        self._telegram_status.setText(user_message(message))
        QMessageBox.warning(self, "Telegram не подключён", user_message(message))

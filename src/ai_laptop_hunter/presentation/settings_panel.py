"""Small settings screen for validated local search preferences."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ai_laptop_hunter.application.local_settings import (
    LocalSettingsService,
    SearchPreferences,
)
from ai_laptop_hunter.domain.errors import ConfigurationError


class SettingsPanel(QWidget):
    def __init__(self, service: LocalSettingsService) -> None:
        super().__init__()
        self._service = service
        layout = QVBoxLayout(self)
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
        form.addRow("Интервал проверки", self._interval)
        form.addRow("Минимальный рейтинг уведомления", self._score)
        form.addRow("Минимальное снижение цены", self._price_drop)
        form.addRow("Города через запятую", self._cities)
        layout.addLayout(form)
        save = QPushButton("Сохранить настройки")
        save.clicked.connect(self._save)
        layout.addWidget(save)
        layout.addStretch()
        self.refresh()

    def refresh(self) -> None:
        settings = self._service.current_search()
        index = self._interval.findData(settings.interval_minutes)
        if index >= 0:
            self._interval.setCurrentIndex(index)
        self._score.setValue(settings.minimum_notification_score)
        self._price_drop.setValue(settings.minimum_price_drop_percent)
        self._cities.setText(", ".join(settings.cities))

    def _save(self) -> None:
        preferences = SearchPreferences(
            interval_minutes=int(self._interval.currentData()),
            minimum_notification_score=self._score.value(),
            minimum_price_drop_percent=self._price_drop.value(),
            cities=tuple(self._cities.text().split(",")),
        )
        try:
            self._service.save_search(preferences)
        except ConfigurationError as error:
            QMessageBox.warning(self, "Настройки не сохранены", str(error))
            return
        self.refresh()
        QMessageBox.information(
            self,
            "Настройки сохранены",
            "Настройки проверены и сохранены. Перезапустите приложение для их применения.",
        )

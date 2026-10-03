"""Visible source-retention settings and safe manual execution surface."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget

from ai_laptop_hunter.application.source_retention import SourceRetentionService
from ai_laptop_hunter.domain.errors import ApplicationError
from ai_laptop_hunter.presentation.display import user_message


class PrivacyPanel(QWidget):
    def __init__(self, service: SourceRetentionService) -> None:
        super().__init__()
        self._service = service
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        explanation = QLabel(
            "После настроенного срока приложение удалит исходные заголовки, описания и "
            "ссылки на фотографии. Проверенные характеристики, цены, временные отметки, "
            "данные проверки и ваши сделки сохранятся."
        )
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        self._status = QLabel()
        self._status.setObjectName("retentionStatus")
        self._status.setWordWrap(True)
        layout.addWidget(self._status)
        self._preview = QLabel()
        self._preview.setObjectName("retentionPreview")
        self._preview.setWordWrap(True)
        layout.addWidget(self._preview)
        refresh = QPushButton("Проверить объём очистки")
        refresh.clicked.connect(self.refresh)
        layout.addWidget(refresh)
        self._run = QPushButton("Очистить данные с истёкшим сроком")
        self._run.setObjectName("runRetentionButton")
        self._run.clicked.connect(self._redact)
        layout.addWidget(self._run)
        note = QLabel()
        self._note = note
        note.setObjectName("mutedText")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch()
        self.refresh()

    def refresh(self) -> None:
        self._note.setText(
            "Очистка включена в текущей локальной конфигурации и применяется при запуске "
            "приложения. Её также можно выполнить вручную для данных с истёкшим сроком."
            if self._service.enabled
            else "Очистка отключена в текущей локальной конфигурации."
        )
        try:
            preview = self._service.preview()
        except ApplicationError as error:
            self._preview.setText(user_message(str(error)))
            return
        self._status.setText(
            f"Статус: {'включена' if self._service.enabled else 'отключена'} · "
            f"Срок: {self._service.source_evidence_days} дней"
        )
        self._preview.setText(
            f"Сейчас под правило попадают объявления: {preview.listings}; "
            f"снимки: {preview.snapshots}."
        )
        self._run.setEnabled(self._service.enabled and preview.listings > 0)

    def _redact(self) -> None:
        answer = QMessageBox.question(
            self,
            "Очистить устаревшие исходные данные?",
            "Исходные тексты и ссылки будут удалены согласно включённому сроку хранения. "
            "Цены, характеристики и история останутся.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            result = self._service.redact_expired()
        except ApplicationError as error:
            QMessageBox.warning(self, "Очистка не выполнена", user_message(str(error)))
            return
        QMessageBox.information(
            self,
            "Очистка завершена",
            f"Объявлений очищено: {result.listings_redacted}; "
            f"снимков: {result.snapshots_redacted}.",
        )
        self.refresh()

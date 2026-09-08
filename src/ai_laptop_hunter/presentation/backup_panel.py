"""PySide6 controls for verified backup creation and explicitly confirmed restore."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ai_laptop_hunter.application.backup_service import BackupService
from ai_laptop_hunter.domain.errors import PersistenceError


class BackupPanel(QWidget):
    def __init__(self, service: BackupService) -> None:
        super().__init__()
        self._service = service
        layout = QVBoxLayout(self)
        title = QLabel("Резервные копии")
        title.setStyleSheet("font-size: 20px; font-weight: 600;")
        layout.addWidget(title)
        explanation = QLabel(
            "Копия создаётся только по вашей команде и сразу проверяется. Рядом с ней "
            "сохраняется README.txt с инструкцией для нового компьютера. Перед каждым "
            "восстановлением приложение автоматически сохраняет текущее состояние."
        )
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        controls = QHBoxLayout()
        create = QPushButton("Создать копию сейчас")
        create.setObjectName("createBackupButton")
        create.clicked.connect(self._create)
        restore = QPushButton("Восстановить из файла")
        restore.setObjectName("restoreBackupButton")
        restore.clicked.connect(self._restore)
        controls.addWidget(create)
        controls.addWidget(restore)
        controls.addStretch()
        layout.addLayout(controls)
        self._status = QLabel()
        self._status.setObjectName("backupStatus")
        self._status.setWordWrap(True)
        layout.addWidget(self._status)
        layout.addStretch()
        self.refresh()

    def refresh(self) -> None:
        entries = self._service.list()
        if not entries:
            self._status.setText(
                "Статус: копий пока нет.\n"
                f"Папка для копий: {self._service.backup_directory}"
            )
            return
        latest = entries[0]
        self._status.setText(
            "Статус: последняя копия проверена при создании.\n"
            f"Файл: {latest.path}\n"
            f"Размер: {_size(latest.size_bytes)}\n"
            f"Создана: {latest.modified_at.strftime('%d.%m.%Y %H:%M:%S')}"
        )

    def _create(self) -> None:
        try:
            path = self._service.create()
        except (PersistenceError, OSError) as error:
            self._status.setText(f"Статус: копию создать не удалось.\nПричина: {error}")
            QMessageBox.critical(self, "Ошибка резервного копирования", str(error))
            return
        self.refresh()
        QMessageBox.information(
            self,
            "Копия создана и проверена",
            f"Файл:\n{path}\n\nИнструкция:\n{path.parent / 'README.txt'}",
        )

    def _restore(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите резервную копию AI Laptop Hunter",
            str(self._service.backup_directory),
            "Резервная копия AI Laptop Hunter (*.sqlite3);;Все файлы (*)",
        )
        if not selected:
            return
        path = Path(selected)
        try:
            self._service.verify(path)
        except (PersistenceError, OSError) as error:
            self._status.setText(f"Статус: выбранный файл не прошёл проверку.\nПричина: {error}")
            QMessageBox.critical(self, "Копия не прошла проверку", str(error))
            return
        answer = QMessageBox.question(
            self,
            "Подтвердите восстановление",
            f"Текущая база будет заменена содержимым:\n{path.name}\n\n"
            "Перед заменой будет создана страховочная копия. Продолжить?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            safety = self._service.restore(path)
        except (PersistenceError, OSError) as error:
            self._status.setText(f"Статус: восстановление не выполнено.\nПричина: {error}")
            QMessageBox.critical(self, "Восстановление не выполнено", str(error))
            return
        self.refresh()
        self._status.setText(
            "Статус: данные восстановлены из проверенного файла.\n"
            f"Источник: {path}\n"
            f"Автоматическая страховочная копия: {safety}"
        )
        QMessageBox.information(
            self,
            "База восстановлена",
            f"Восстановление завершено. Страховочная копия текущего состояния:\n{safety}",
        )


def _size(value: int) -> str:
    if value < 1024 * 1024:
        return f"{value / 1024:.1f} KB"
    return f"{value / (1024 * 1024):.1f} MB"

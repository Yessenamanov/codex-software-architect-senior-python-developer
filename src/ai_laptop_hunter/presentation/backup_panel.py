"""PySide6 controls for verified backup creation and explicitly confirmed restore."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ai_laptop_hunter.__about__ import PRODUCT_NAME
from ai_laptop_hunter.application.backup_service import BackupService
from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.presentation.display import format_datetime, user_message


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
        folder = QPushButton("Открыть папку копий")
        folder.setObjectName("openBackupFolderButton")
        folder.clicked.connect(self._open_folder)
        controls.addWidget(create)
        controls.addWidget(restore)
        controls.addWidget(folder)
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
            self._status.setText("Копий пока нет. Создайте резервную копию перед переносом данных.")
            return
        latest = entries[0]
        self._status.setText(
            "Статус: последняя копия проверена при создании.\n"
            f"Размер: {_size(latest.size_bytes)}\n"
            f"Создана: {format_datetime(latest.modified_at)}"
        )

    def _open_folder(self) -> None:
        try:
            self._service.backup_directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            self._status.setText("Не удалось открыть папку копий. Проверьте доступ к диску.")
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._service.backup_directory))):
            self._status.setText("Не удалось открыть папку копий. Повторите попытку.")

    def _create(self) -> None:
        try:
            self._service.create()
        except (PersistenceError, OSError) as error:
            self._status.setText(
                f"Статус: копию создать не удалось.\nПричина: {user_message(str(error))}"
            )
            QMessageBox.critical(self, "Ошибка резервного копирования", user_message(str(error)))
            return
        self.refresh()
        QMessageBox.information(
            self,
            "Копия создана и проверена",
            "Копия сохранена в папке резервных копий. Инструкция: README.txt в той же папке.",
        )

    def _restore(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            f"Выберите резервную копию {PRODUCT_NAME}",
            str(self._service.backup_directory),
            f"Резервная копия {PRODUCT_NAME} (*.sqlite3);;Все файлы (*)",
        )
        if not selected:
            return
        path = Path(selected)
        try:
            self._service.verify(path)
        except (PersistenceError, OSError) as error:
            self._status.setText(
                f"Статус: выбранный файл не прошёл проверку.\nПричина: {user_message(str(error))}"
            )
            QMessageBox.critical(self, "Копия не прошла проверку", user_message(str(error)))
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
            self._service.restore(path)
        except (PersistenceError, OSError) as error:
            self._status.setText(
                f"Статус: восстановление не выполнено.\nПричина: {user_message(str(error))}"
            )
            QMessageBox.critical(self, "Восстановление не выполнено", user_message(str(error)))
            return
        self.refresh()
        self._status.setText(
            "Статус: данные восстановлены из проверенного файла.\n"
            "Страховочная копия сохранена в папке резервных копий."
        )
        QMessageBox.information(
            self,
            "База восстановлена",
            "Восстановление завершено. Страховочная копия сохранена в папке резервных копий.",
        )


def _size(value: int) -> str:
    if value < 1024 * 1024:
        return f"{value / 1024:.1f} КБ"
    return f"{value / (1024 * 1024):.1f} МБ"

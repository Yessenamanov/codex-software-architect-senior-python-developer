"""PySide6 controls for verified backup creation and explicitly confirmed restore."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QGridLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ai_laptop_hunter.application.backup_service import BackupEntry, BackupService
from ai_laptop_hunter.domain.errors import PersistenceError


class BackupPanel(QWidget):
    def __init__(self, service: BackupService) -> None:
        super().__init__()
        self._service = service
        self._entries: list[BackupEntry] = []
        layout = QVBoxLayout(self)
        explanation = QLabel(
            "Резервные копии проверяются SQLite integrity_check. Перед "
            "восстановлением автоматически "
            "создаётся страховочная копия текущей базы."
        )
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        controls = QGridLayout()
        create = QPushButton("Создать резервную копию")
        create.clicked.connect(self._create)
        verify = QPushButton("Проверить выбранную")
        verify.clicked.connect(self._verify)
        restore = QPushButton("Восстановить выбранную")
        restore.clicked.connect(self._restore)
        refresh = QPushButton("Обновить список")
        refresh.clicked.connect(self.refresh)
        controls.addWidget(create, 0, 0)
        controls.addWidget(verify, 0, 1)
        controls.addWidget(restore, 1, 0)
        controls.addWidget(refresh, 1, 1)
        controls.setColumnStretch(2, 1)
        layout.addLayout(controls)
        self._table = QTableWidget(0, 3)
        self._table.setHorizontalHeaderLabels(["Файл", "Размер", "Изменён"])
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self._table)
        self.refresh()

    def refresh(self) -> None:
        self._entries = self._service.list()
        self._table.setRowCount(len(self._entries))
        for row, entry in enumerate(self._entries):
            values = (
                entry.path.name,
                _size(entry.size_bytes),
                entry.modified_at.isoformat(timespec="seconds"),
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setData(Qt.ItemDataRole.UserRole, str(entry.path))
                self._table.setItem(row, column, cell)

    def _selected_path(self) -> Path | None:
        row = self._table.currentRow()
        return self._entries[row].path if 0 <= row < len(self._entries) else None

    def _create(self) -> None:
        try:
            path = self._service.create()
        except (PersistenceError, OSError) as error:
            QMessageBox.critical(self, "Ошибка резервного копирования", str(error))
            return
        self.refresh()
        QMessageBox.information(self, "Копия создана", f"Создана и проверена:\n{path}")

    def _verify(self) -> None:
        path = self._selected_path()
        if path is None:
            QMessageBox.information(self, "Копия не выбрана", "Сначала выберите резервную копию.")
            return
        try:
            self._service.verify(path)
        except PersistenceError as error:
            QMessageBox.critical(self, "Копия повреждена", str(error))
            return
        QMessageBox.information(
            self, "Проверка завершена", "Резервная копия целостна и совместима."
        )

    def _restore(self) -> None:
        path = self._selected_path()
        if path is None:
            QMessageBox.information(self, "Копия не выбрана", "Сначала выберите резервную копию.")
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
            QMessageBox.critical(self, "Восстановление не выполнено", str(error))
            return
        self.refresh()
        QMessageBox.information(
            self,
            "База восстановлена",
            f"Восстановление завершено. Страховочная копия текущего состояния:\n{safety}",
        )


def _size(value: int) -> str:
    if value < 1024 * 1024:
        return f"{value / 1024:.1f} KB"
    return f"{value / (1024 * 1024):.1f} MB"

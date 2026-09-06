"""Read-only price-change journal for previously observed listings."""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ai_laptop_hunter.infrastructure.repositories.listings import (
    PriceHistoryItem,
    SQLiteListingRepository,
)


class PriceHistoryPanel(QWidget):
    def __init__(self, repository: SQLiteListingRepository) -> None:
        super().__init__()
        self._repository = repository
        self._items: list[PriceHistoryItem] = []
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self._status = QLabel()
        controls.addWidget(self._status)
        controls.addStretch()
        open_source = QPushButton("Открыть объявление")
        open_source.clicked.connect(self._open_selected)
        controls.addWidget(open_source)
        refresh = QPushButton("Обновить")
        refresh.clicked.connect(self.refresh)
        controls.addWidget(refresh)
        layout.addLayout(controls)

        self._table = QTableWidget(0, 6)
        self._table.setHorizontalHeaderLabels(
            ["Объявление", "Было", "Стало", "Изменение", "Направление", "Дата"]
        )
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self._table)
        self.refresh()

    def refresh(self) -> None:
        self._items = self._repository.list_price_history()
        self._table.setRowCount(len(self._items))
        for row, item in enumerate(self._items):
            values = (
                item.title,
                _money(item.previous_price_minor, item.currency_code),
                _money(item.new_price_minor, item.currency_code),
                f"{item.change_percent:+.1f}%",
                "Снижение" if item.change_percent < 0 else "Повышение",
                item.observed_at,
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setData(Qt.ItemDataRole.UserRole, item.source_url)
                self._table.setItem(row, column, cell)
        self._status.setText(
            "Изменений цены пока нет."
            if not self._items
            else f"Зафиксировано изменений: {len(self._items)}"
        )

    def _open_selected(self) -> None:
        row = self._table.currentRow()
        cell = self._table.item(row, 0) if row >= 0 else None
        if cell is not None:
            QDesktopServices.openUrl(QUrl(str(cell.data(Qt.ItemDataRole.UserRole))))


def _money(value: int, currency: str) -> str:
    return f"{value:,} {currency}".replace(",", " ")

"""Current-listing view that distinguishes eligible opportunities from filtered evidence."""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ai_laptop_hunter.infrastructure.repositories.listings import (
    ListingListItem,
    SQLiteListingRepository,
)


class ListingsPanel(QWidget):
    def __init__(self, repository: SQLiteListingRepository) -> None:
        super().__init__()
        self._repository = repository
        self._items: list[ListingListItem] = []
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Показать:"))
        self._filter = QComboBox()
        self._filter.addItem("Допущенные к анализу", "eligible")
        self._filter.addItem("Отфильтрованные", "filtered")
        self._filter.addItem("Все технические записи", "all")
        self._filter.currentIndexChanged.connect(self.refresh)
        controls.addWidget(self._filter)
        controls.addStretch()
        open_source = QPushButton("Открыть объявление")
        open_source.clicked.connect(self._open_selected)
        controls.addWidget(open_source)
        refresh = QPushButton("Обновить")
        refresh.clicked.connect(self.refresh)
        controls.addWidget(refresh)
        layout.addLayout(controls)
        self._table = QTableWidget(0, 7)
        self._table.setHorizontalHeaderLabels(
            [
                "Заголовок",
                "Цена",
                "Город",
                "Рейтинг",
                "Eligibility",
                "Причина",
                "Последнее наблюдение",
            ]
        )
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self._table)
        self.refresh()

    def refresh(self) -> None:
        self._items = self._repository.list_current(str(self._filter.currentData()))
        self._table.setRowCount(len(self._items))
        for row, item in enumerate(self._items):
            values = (
                item.title,
                _money(item.current_price_minor, item.currency_code),
                item.location_text or "—",
                "—" if item.rating is None else str(item.rating),
                _eligibility(item.eligibility_status),
                item.eligibility_reason or "—",
                item.last_seen_at,
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setData(Qt.ItemDataRole.UserRole, item.source_url)
                self._table.setItem(row, column, cell)

    def _open_selected(self) -> None:
        row = self._table.currentRow()
        if 0 <= row < len(self._items):
            QDesktopServices.openUrl(QUrl(self._items[row].source_url))


def _money(value: int | None, currency: str | None) -> str:
    return "—" if value is None else f"{value:,} {currency or ''}".replace(",", " ").strip()


def _eligibility(value: str) -> str:
    return {
        "eligible": "Допущено",
        "filtered_blacklist": "Blacklist",
        "filtered_commercial": "Коммерческий",
        "unknown_seller": "Продавец неизвестен",
    }[value]

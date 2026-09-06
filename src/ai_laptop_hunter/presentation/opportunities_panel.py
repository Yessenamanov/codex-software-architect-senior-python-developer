"""Read-only views for hot and potential seller-eligible listings."""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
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


class OpportunitiesPanel(QWidget):
    """Show one rating band without exposing filtered seller evidence."""

    def __init__(
        self,
        repository: SQLiteListingRepository,
        *,
        minimum_rating: int,
        maximum_rating: int,
        empty_message: str,
    ) -> None:
        super().__init__()
        self._repository = repository
        self._minimum_rating = minimum_rating
        self._maximum_rating = maximum_rating
        self._empty_message = empty_message
        self._items: list[ListingListItem] = []

        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Поиск:"))
        self._search = QLineEdit()
        self._search.setPlaceholderText("Модель, процессор, производитель или город")
        self._search.textChanged.connect(self._render)
        controls.addWidget(self._search)
        open_source = QPushButton("Открыть объявление")
        open_source.clicked.connect(self._open_selected)
        controls.addWidget(open_source)
        refresh = QPushButton("Обновить")
        refresh.clicked.connect(self.refresh)
        controls.addWidget(refresh)
        layout.addLayout(controls)

        self._status = QLabel()
        layout.addWidget(self._status)
        self._table = QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels(
            ["Объявление", "Цена", "Город", "Рейтинг", "Последнее наблюдение"]
        )
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self._table)
        self.refresh()

    def refresh(self) -> None:
        self._items = self._repository.list_opportunities(
            self._minimum_rating, self._maximum_rating
        )
        self._render()

    def _render(self) -> None:
        query = self._search.text().strip().casefold()
        visible = [item for item in self._items if _matches(item, query)]
        self._table.setRowCount(len(visible))
        for row, item in enumerate(visible):
            values = (
                item.title,
                _money(item.current_price_minor, item.currency_code),
                item.location_text or "—",
                str(item.rating),
                item.last_seen_at,
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setData(Qt.ItemDataRole.UserRole, item.source_url)
                self._table.setItem(row, column, cell)
        self._status.setText(
            self._empty_message if not visible else f"Найдено объявлений: {len(visible)}"
        )

    def _open_selected(self) -> None:
        row = self._table.currentRow()
        cell = self._table.item(row, 0) if row >= 0 else None
        if cell is not None:
            QDesktopServices.openUrl(QUrl(str(cell.data(Qt.ItemDataRole.UserRole))))


def _matches(item: ListingListItem, query: str) -> bool:
    if not query:
        return True
    searchable = (
        item.title,
        item.manufacturer or "",
        item.model or "",
        item.cpu or "",
        item.location_text or "",
    )
    return query in " ".join(searchable).casefold()


def _money(value: int | None, currency: str | None) -> str:
    return "—" if value is None else f"{value:,} {currency or ''}".replace(",", " ").strip()

"""Bounded read-only views for hot and potential seller-eligible listings."""

from __future__ import annotations

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ai_laptop_hunter.infrastructure.repositories.listings import (
    ListingListItem,
    SQLiteListingRepository,
)
from ai_laptop_hunter.presentation.table_models import PagedTableModel

_PAGE_SIZE = 100


class OpportunitiesPanel(QWidget):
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
        self._page = 0
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Поиск:"))
        self._search = QLineEdit()
        self._search.setPlaceholderText("Модель, процессор, производитель или город")
        self._search.textChanged.connect(self._reset_and_refresh)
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
        self._model = PagedTableModel[ListingListItem](
            ("Объявление", "Цена", "Город", "Рейтинг", "Последнее наблюдение"),
            _render_listing,
        )
        self._table = QTableView()
        self._table.setModel(self._model)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self._table)
        paging = QHBoxLayout()
        self._previous = QPushButton("Назад")
        self._previous.clicked.connect(self._previous_page)
        self._page_label = QLabel()
        self._next = QPushButton("Вперёд")
        self._next.clicked.connect(self._next_page)
        paging.addWidget(self._previous)
        paging.addWidget(self._page_label)
        paging.addWidget(self._next)
        paging.addStretch()
        layout.addLayout(paging)
        self.refresh()

    def refresh(self) -> None:
        query = self._search.text().strip()
        total = self._repository.count_opportunities(
            self._minimum_rating,
            self._maximum_rating,
            query,
        )
        max_page = max(0, (total - 1) // _PAGE_SIZE)
        self._page = min(self._page, max_page)
        self._model.replace(
            self._repository.page_opportunities(
                self._minimum_rating,
                self._maximum_rating,
                query,
                limit=_PAGE_SIZE,
                offset=self._page * _PAGE_SIZE,
            )
        )
        self._previous.setEnabled(self._page > 0)
        self._next.setEnabled(self._page < max_page)
        self._page_label.setText(
            f"Страница {self._page + 1} из {max_page + 1}; всего: {total}"
        )
        self._status.setText(
            self._empty_message if total == 0 else f"Найдено объявлений: {total}"
        )

    def _reset_and_refresh(self) -> None:
        self._page = 0
        self.refresh()

    def _previous_page(self) -> None:
        if self._page > 0:
            self._page -= 1
            self.refresh()

    def _next_page(self) -> None:
        self._page += 1
        self.refresh()

    def _open_selected(self) -> None:
        indexes = self._table.selectionModel().selectedRows()
        if indexes:
            item = self._model.item_at(indexes[0].row())
            if item is not None:
                QDesktopServices.openUrl(QUrl(item.source_url))


def _render_listing(item: ListingListItem) -> tuple[str, ...]:
    return (
        item.title,
        _money(item.current_price_minor, item.currency_code),
        item.location_text or "—",
        "—" if item.rating is None else str(item.rating),
        item.last_seen_at,
    )


def _money(value: int | None, currency: str | None) -> str:
    return "—" if value is None else f"{value:,} {currency or ''}".replace(",", " ").strip()

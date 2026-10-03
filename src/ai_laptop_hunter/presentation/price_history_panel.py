"""Bounded price-change journal with repository paging and a virtualized Qt model."""

from __future__ import annotations

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ai_laptop_hunter.infrastructure.repositories.listings import (
    PriceHistoryItem,
    SQLiteListingRepository,
)
from ai_laptop_hunter.presentation.display import format_datetime
from ai_laptop_hunter.presentation.table_models import PagedTableModel

_PAGE_SIZE = 100


class PriceHistoryPanel(QWidget):
    def __init__(self, repository: SQLiteListingRepository) -> None:
        super().__init__()
        self._repository = repository
        self._page = 0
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
        self._model = PagedTableModel[PriceHistoryItem](
            ("Объявление", "Было", "Стало", "Изменение", "Направление", "Дата"),
            _render_history,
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
        total = self._repository.count_price_history()
        max_page = max(0, (total - 1) // _PAGE_SIZE)
        self._page = min(self._page, max_page)
        self._model.replace(
            self._repository.page_price_history(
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
            "Изменений цены пока нет."
            if total == 0
            else f"Зафиксировано изменений: {total}"
        )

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


def _render_history(item: PriceHistoryItem) -> tuple[str, ...]:
    return (
        item.title,
        _money(item.previous_price_minor, item.currency_code),
        _money(item.new_price_minor, item.currency_code),
        f"{item.change_percent:+.1f}%",
        "Снижение" if item.change_percent < 0 else "Повышение",
        format_datetime(item.observed_at),
    )


def _money(value: int, currency: str) -> str:
    return f"{value:,} {currency}".replace(",", " ")

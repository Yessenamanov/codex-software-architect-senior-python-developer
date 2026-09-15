"""Small virtualized Qt table models for bounded repository pages."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, Qt

_ROOT_INDEX = QModelIndex()
_Index = QModelIndex | QPersistentModelIndex


class PagedTableModel[T](QAbstractTableModel):
    """Expose only the current repository page to QTableView."""

    def __init__(self, headers: tuple[str, ...], render: Callable[[T], tuple[str, ...]]) -> None:
        super().__init__()
        self._headers = headers
        self._render = render
        self._items: list[T] = []

    def replace(self, items: list[T]) -> None:
        self.beginResetModel()
        self._items = items
        self.endResetModel()

    def item_at(self, row: int) -> T | None:
        return self._items[row] if 0 <= row < len(self._items) else None

    def rowCount(self, parent: _Index = _ROOT_INDEX) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._items)

    def columnCount(self, parent: _Index = _ROOT_INDEX) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._headers)

    def data(self, index: _Index, role: int = Qt.ItemDataRole.DisplayRole) -> str | None:
        if not index.isValid() or role != Qt.ItemDataRole.DisplayRole:
            return None
        item = self.item_at(index.row())
        if item is None:
            return None
        values = self._render(item)
        return values[index.column()] if 0 <= index.column() < len(values) else None

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole) -> str | None:  # noqa: N802,E501
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal and 0 <= section < len(self._headers):
            return self._headers[section]
        return str(section + 1) if orientation == Qt.Orientation.Vertical else None

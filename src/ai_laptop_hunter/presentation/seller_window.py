"""PySide6 seller-management screen; all mutations go through the repository boundary."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ai_laptop_hunter.infrastructure.repositories.sellers import (
    SellerListItem,
    SQLiteSellerRepository,
)
from ai_laptop_hunter.presentation.display import format_datetime, seller_reason


class SellerPanel(QWidget):
    """Manage seller classification while preserving all collected history."""

    def __init__(
        self,
        repository: SQLiteSellerRepository,
        on_eligibility_changed: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self._repository = repository
        self._on_eligibility_changed = on_eligibility_changed
        self._items: list[SellerListItem] = []
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Показать:"))
        self._filter = QComboBox()
        self._filter.addItem("Все", "all")
        self._filter.addItem("Частники", "private")
        self._filter.addItem("Вероятно коммерческие", "likely_commercial")
        self._filter.addItem("Заблокированные", "blacklist")
        self._filter.addItem("Разрешённые", "whitelist")
        self._filter.currentIndexChanged.connect(self.refresh)
        controls.addWidget(self._filter)
        controls.addStretch()
        refresh = QPushButton("Обновить")
        refresh.clicked.connect(self.refresh)
        controls.addWidget(refresh)
        layout.addLayout(controls)

        self._table = QTableWidget(0, 8)
        self._table.setHorizontalHeaderLabels(
            [
                "Продавец",
                "Объявлений",
                "Ноутбуков",
                "Коммерческий риск",
                "Статус",
                "Отфильтровано",
                "Первое наблюдение",
                "Последнее наблюдение",
            ]
        )
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.itemSelectionChanged.connect(self._show_details)
        self._table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self._table)

        self._details = QLabel("Выберите продавца, чтобы увидеть причины классификации.")
        self._details.setWordWrap(True)
        self._details.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self._details)

        actions = QGridLayout()
        self._ignore = QPushButton("Игнорировать продавца")
        self._unblock = QPushButton("Разблокировать")
        self._whitelist = QPushButton("Разрешить продавца")
        self._remove_whitelist = QPushButton("Убрать разрешение")
        self._open_profile = QPushButton("Открыть профиль")
        for button, action in (
            (self._ignore, self._blacklist_selected),
            (self._unblock, self._unblock_selected),
            (self._whitelist, self._whitelist_selected),
            (self._remove_whitelist, self._remove_whitelist_selected),
            (self._open_profile, self._open_profile_selected),
        ):
            button.clicked.connect(action)
        actions.addWidget(self._ignore, 0, 0)
        actions.addWidget(self._unblock, 0, 1)
        actions.addWidget(self._open_profile, 0, 2)
        actions.addWidget(self._whitelist, 1, 0)
        actions.addWidget(self._remove_whitelist, 1, 1)
        actions.setColumnStretch(2, 1)
        layout.addLayout(actions)

    def refresh(self) -> None:
        filter_name = str(self._filter.currentData())
        self._items = self._repository.list_sellers(filter_name)
        self._table.setRowCount(len(self._items))
        for row, item in enumerate(self._items):
            score = (
                "—"
                if item.commercial_score is None
                else f"{item.commercial_score}/100 · {item.commercial_confidence or 0:.0%}"
            )
            values = (
                item.display_name or "Без имени",
                str(item.total_seen_listings),
                str(item.laptop_listing_count),
                score,
                _status(item),
                str(item.filtered_listing_count),
                format_datetime(item.first_seen_at),
                format_datetime(item.last_seen_at),
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setData(Qt.ItemDataRole.UserRole, item.internal_id)
                self._table.setItem(row, column, cell)
        self._details.setText("Выберите продавца, чтобы увидеть причины классификации.")
        self._update_action_state()

    def _selected(self) -> SellerListItem | None:
        row = self._table.currentRow()
        return self._items[row] if 0 <= row < len(self._items) else None

    def _show_details(self) -> None:
        item = self._selected()
        if item is None:
            self._details.setText("Выберите продавца, чтобы увидеть причины классификации.")
        else:
            reasons = (
                "\n".join(f"• {seller_reason(reason)}" for reason in item.latest_reasons)
                or "Причин пока нет."
            )
            reason = (
                f"\nПричина блокировки: {item.blacklist_reason}" if item.blacklist_reason else ""
            )
            self._details.setText(f"{_status(item)}\n{reasons}{reason}")
        self._update_action_state()

    def _update_action_state(self) -> None:
        item = self._selected()
        for button in (
            self._ignore,
            self._unblock,
            self._whitelist,
            self._remove_whitelist,
            self._open_profile,
        ):
            button.setEnabled(item is not None)
        if item is not None:
            self._ignore.setEnabled(not item.blacklisted)
            self._unblock.setEnabled(item.blacklisted)
            self._whitelist.setEnabled(not item.whitelisted)
            self._remove_whitelist.setEnabled(item.whitelisted)
            self._open_profile.setEnabled(bool(item.profile_url))

    def _blacklist_selected(self) -> None:
        item = self._require_selected()
        if item is None:
            return
        reason = _reason_dialog(self)
        if reason is None:
            return
        self._repository.set_blacklist(item.internal_id, reason, _now())
        self._finish_manual_change()

    def _unblock_selected(self) -> None:
        item = self._require_selected()
        if item is not None:
            self._repository.clear_blacklist(item.internal_id, _now())
            self._finish_manual_change()

    def _whitelist_selected(self) -> None:
        item = self._require_selected()
        if item is not None:
            self._repository.set_whitelist(item.internal_id, _now())
            self._finish_manual_change()

    def _remove_whitelist_selected(self) -> None:
        item = self._require_selected()
        if item is not None:
            self._repository.clear_whitelist(item.internal_id, _now())
            self._finish_manual_change()

    def _finish_manual_change(self) -> None:
        # Repository methods commit before returning; the worker only receives a wake request.
        if self._on_eligibility_changed is not None:
            self._on_eligibility_changed()
        self.refresh()

    def _open_profile_selected(self) -> None:
        item = self._require_selected()
        if item and item.profile_url:
            QDesktopServices.openUrl(QUrl(item.profile_url))

    def _require_selected(self) -> SellerListItem | None:
        item = self._selected()
        if item is None:
            QMessageBox.information(
                self, "Продавец не выбран", "Сначала выберите продавца в таблице."
            )
        return item


def _reason_dialog(parent: QWidget) -> str | None:
    dialog = QDialog(parent)
    dialog.setWindowTitle("Игнорировать продавца")
    layout = QFormLayout(dialog)
    reason = QLineEdit()
    reason.setPlaceholderText("Например: ломбард, магазин, массовый перекупщик")
    layout.addRow("Причина:", reason)
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
    )
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Подтвердить")
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addRow(buttons)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return reason.text().strip() or "Вручную неинтересный продавец"


def _status(item: SellerListItem) -> str:
    if item.whitelisted:
        return "Разрешённые"
    if item.blacklisted:
        return "Заблокированные"
    return {
        "private": "Частник",
        "likely_commercial": "Вероятно коммерческий",
        "commercial": "Коммерческий",
    }.get(item.seller_type, "Неизвестно")


def _now() -> datetime:
    return datetime.now(UTC)

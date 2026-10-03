"""Small PySide6 UI for recording real deal outcomes and negotiation facts."""

from __future__ import annotations

from datetime import UTC, datetime

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGridLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ai_laptop_hunter.application.seed_deal_import import SeedDealImporter
from ai_laptop_hunter.domain.deal_performance import calculate_actual_deal_performance
from ai_laptop_hunter.infrastructure.repositories.deals import (
    DealDraft,
    DealEvent,
    DealListItem,
    SQLiteDealRepository,
)
from ai_laptop_hunter.presentation.display import format_datetime, user_message


class DealsPanel(QWidget):
    """Display actual deals only; it does not turn records into market estimates."""

    def __init__(self, repository: SQLiteDealRepository, seed_importer: SeedDealImporter) -> None:
        super().__init__()
        self._repository = repository
        self._seed_importer = seed_importer
        self._items: list[DealListItem] = []
        layout = QVBoxLayout(self)
        controls = QGridLayout()
        add = QPushButton("Добавить сделку")
        add.clicked.connect(self._add_deal)
        refresh = QPushButton("Обновить")
        refresh.clicked.connect(self.refresh)
        import_seed = QPushButton("Импортировать 3 примера")
        import_seed.clicked.connect(self._import_seed_deals)
        update_outcome = QPushButton("Обновить результат")
        update_outcome.clicked.connect(self._update_outcome)
        add_cost = QPushButton("Добавить расход")
        add_cost.clicked.connect(self._add_cost)
        controls.addWidget(add, 0, 0)
        controls.addWidget(import_seed, 0, 1)
        controls.addWidget(refresh, 0, 2)
        controls.addWidget(update_outcome, 1, 0)
        controls.addWidget(add_cost, 1, 1)
        controls.setColumnStretch(2, 1)
        layout.addLayout(controls)
        self._table = QTableWidget(0, 11)
        self._table.setHorizontalHeaderLabels(
            [
                "Модель",
                "Объявление",
                "Покупка",
                "Скидка",
                "Расходы",
                "Себестоимость",
                "Продажа",
                "Прибыль",
                "Доходность",
                "Статус",
                "Добавлено",
            ]
        )
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.itemSelectionChanged.connect(self._show_history)
        self._table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self._table)
        self._note = QLabel("Вносятся только факты: неизвестные цены можно оставить пустыми.")
        self._note.setWordWrap(True)
        layout.addWidget(self._note)
        self.refresh()

    def _import_seed_deals(self) -> None:
        try:
            result = self._seed_importer.import_all(datetime.now(UTC))
        except ValueError as error:
            QMessageBox.warning(self, "Ошибка импорта", user_message(str(error)))
            return
        self.refresh()
        QMessageBox.information(
            self,
            "Импорт завершён",
            f"Добавлено: {result.imported}. Уже существовало: {result.skipped_existing}.",
        )

    def refresh(self) -> None:
        self._items = self._repository.list_deals()
        self._table.setRowCount(len(self._items))
        for row, item in enumerate(self._items):
            performance = calculate_actual_deal_performance(
                asking_price_minor=item.asking_price_minor,
                purchase_price_minor=item.purchase_price_minor,
                sale_price_minor=item.sale_price_minor,
                additional_cost_minor=item.additional_cost_minor,
            )
            values = (
                item.model,
                _money(item.asking_price_minor),
                _money(item.purchase_price_minor),
                _percent(performance.discount_percent),
                _money(item.additional_cost_minor),
                _money(performance.all_in_cost_minor),
                _money(item.sale_price_minor),
                _money(performance.realized_profit_minor),
                _percent(performance.realized_roi_percent),
                _status(item.status),
                format_datetime(item.created_at),
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                self._table.setItem(row, column, cell)
        self._note.setText("Выберите сделку, чтобы увидеть журнал изменений.")

    def _add_deal(self) -> None:
        dialog = _DealDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self._repository.create(dialog.draft(), datetime.now(UTC))
        except ValueError as error:
            QMessageBox.warning(self, "Некорректная сделка", user_message(str(error)))
            return
        self.refresh()

    def _selected(self) -> DealListItem | None:
        row = self._table.currentRow()
        return self._items[row] if 0 <= row < len(self._items) else None

    def _update_outcome(self) -> None:
        item = self._selected()
        if item is None:
            QMessageBox.information(self, "Сделка не выбрана", "Сначала выберите сделку в таблице.")
            return
        dialog = _OutcomeDialog(item, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            status, sale_price, comment = dialog.values()
            self._repository.update_outcome(
                item.id,
                status=status,
                sale_price_minor=sale_price,
                comment=comment,
                at=datetime.now(UTC),
            )
        except ValueError as error:
            QMessageBox.warning(self, "Некорректный результат", user_message(str(error)))
            return
        self.refresh()

    def _add_cost(self) -> None:
        item = self._selected()
        if item is None:
            QMessageBox.information(self, "Сделка не выбрана", "Сначала выберите сделку в таблице.")
            return
        dialog = _CostDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            cost_type, amount, note = dialog.values()
            self._repository.add_cost(
                item.id,
                cost_type=cost_type,
                amount_minor=amount,
                note=note,
                at=datetime.now(UTC),
            )
        except ValueError as error:
            QMessageBox.warning(self, "Некорректный расход", user_message(str(error)))
            return
        self.refresh()

    def _show_history(self) -> None:
        item = self._selected()
        if item is None:
            self._note.setText("Выберите сделку, чтобы увидеть журнал изменений.")
            return
        events = self._repository.list_events(item.id)
        lines = [
            f"{format_datetime(event.occurred_at)}: {_event_text(event)}"
            for event in events[:8]
        ]
        self._note.setText("\n".join(lines) or "Журнал изменений пока пуст.")


class _DealDialog(QDialog):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Новая сделка")
        layout = QFormLayout(self)
        self._model = QLineEdit()
        self._asking = QLineEdit()
        self._purchase = QLineEdit()
        self._costs = QLineEdit("0")
        self._sale = QLineEdit()
        self._first_offer = QLineEdit()
        self._counter_offer = QLineEdit()
        self._status = QComboBox()
        self._status.addItem("В работе", "open")
        self._status.addItem("Оставлен себе", "held")
        self._status.addItem("Продан", "closed_sold")
        self._status.addItem("Не состоялась", "closed_lost")
        self._notes = QTextEdit()
        for label, field in (
            ("Модель*", self._model),
            ("Цена объявления, ₸", self._asking),
            ("Покупка, ₸", self._purchase),
            ("Доп. расходы, ₸", self._costs),
            ("Продажа, ₸", self._sale),
            ("Первое предложение, ₸", self._first_offer),
            ("Контрпредложение, ₸", self._counter_offer),
            ("Статус", self._status),
            ("Заметки", self._notes),
        ):
            layout.addRow(label, field)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Сохранить")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def draft(self) -> DealDraft:
        return DealDraft(
            model=self._model.text(),
            asking_price_minor=_optional_money(self._asking.text()),
            purchase_price_minor=_optional_money(self._purchase.text()),
            sale_price_minor=_optional_money(self._sale.text()),
            status=str(self._status.currentData()),
            comment=self._notes.toPlainText().strip() or None,
            additional_cost_minor=_optional_money(self._costs.text()) or 0,
            first_offer_minor=_optional_money(self._first_offer.text()),
            counter_offer_minor=_optional_money(self._counter_offer.text()),
            negotiation_notes=self._notes.toPlainText().strip() or None,
        )


class _OutcomeDialog(QDialog):
    def __init__(self, item: DealListItem, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Обновить результат сделки")
        layout = QFormLayout(self)
        self._status = QComboBox()
        statuses = (
            ("В работе", "open"),
            ("Оставлен себе", "held"),
            ("Продан", "closed_sold"),
            ("Не состоялась", "closed_lost"),
        )
        for label, value in statuses:
            self._status.addItem(label, value)
            if value == item.status:
                self._status.setCurrentIndex(self._status.count() - 1)
        self._sale = QLineEdit("" if item.sale_price_minor is None else str(item.sale_price_minor))
        self._comment = QLineEdit()
        layout.addRow("Статус", self._status)
        layout.addRow("Фактическая продажа, ₸", self._sale)
        layout.addRow("Комментарий к изменению", self._comment)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Сохранить")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def values(self) -> tuple[str, int | None, str | None]:
        return (
            str(self._status.currentData()),
            _optional_money(self._sale.text()),
            self._comment.text().strip() or None,
        )


class _CostDialog(QDialog):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Добавить фактический расход")
        layout = QFormLayout(self)
        self._type = QComboBox()
        self._type.addItem("Ремонт", "repair")
        self._type.addItem("Улучшение", "upgrade")
        self._type.addItem("Резерв риска", "risk_reserve")
        self._type.addItem("Другое", "other")
        self._amount = QLineEdit()
        self._note = QLineEdit()
        layout.addRow("Тип", self._type)
        layout.addRow("Сумма, ₸", self._amount)
        layout.addRow("Комментарий", self._note)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Сохранить")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def values(self) -> tuple[str, int, str | None]:
        amount = _optional_money(self._amount.text())
        if amount is None:
            raise ValueError("Укажите сумму расхода")
        return str(self._type.currentData()), amount, self._note.text().strip() or None


def _optional_money(value: str) -> int | None:
    cleaned = value.strip().replace(" ", "")
    if not cleaned:
        return None
    return int(cleaned)


def _money(value: int | None) -> str:
    return "—" if value is None else f"{value:,} ₸".replace(",", " ")


def _percent(value: float | None) -> str:
    return "—" if value is None else f"{value:.1f}%"


def _status(value: str) -> str:
    return {
        "open": "В работе",
        "held": "Оставлен себе",
        "closed_sold": "Продан",
        "closed_lost": "Не состоялась",
    }[value]


def _event_text(event: DealEvent) -> str:
    if event.event_type == "cost_added":
        return f"добавлен расход {_money(event.amount_minor)} ({_cost_type(event.cost_type)})"
    if event.event_type == "outcome_updated" and event.status is not None:
        return f"результат: {_status(event.status)}, продажа {_money(event.sale_price_minor)}"
    if event.event_type == "created":
        return "сделка создана"
    return "зафиксировано исходное состояние"


def _cost_type(value: str | None) -> str:
    return {
        "repair": "ремонт", "upgrade": "улучшение",
        "risk_reserve": "резерв риска", "other": "другое",
    }.get(value or "", "другое")

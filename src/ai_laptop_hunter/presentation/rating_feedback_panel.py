"""Human labelling workspace for explicit manual personalization."""

from __future__ import annotations

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ai_laptop_hunter.domain.errors import ApplicationError
from ai_laptop_hunter.infrastructure.repositories.rating_feedback import (
    LabelReason,
    ListingLabel,
    RatingFeedbackItem,
    SQLiteRatingFeedbackRepository,
)

_TARGET = 300


class RatingFeedbackPanel(QWidget):
    def __init__(self, repository: SQLiteRatingFeedbackRepository) -> None:
        super().__init__()
        self._repository = repository
        self._items: list[RatingFeedbackItem] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        help_text = QLabel(
            "Откройте объявление, оцените его своим решением и сохраните основную причину. "
            "HUMAN-метки сохраняются для персонализации. Обучение запускается явно, вручную. "
            "Сохранение метки не переобучает модель и не меняет ranking автоматически. "
            "Ориентир: 50–100 разных объявлений с привязанными метками для первой калибровки, "
            "около 300 — для более содержательной персонализации."
        )
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        self._progress_text = QLabel()
        self._progress_text.setWordWrap(True)
        self._progress_text.setObjectName("ratingFeedbackProgress")
        layout.addWidget(self._progress_text)
        self._progress = QProgressBar()
        self._progress.setRange(0, _TARGET)
        layout.addWidget(self._progress)

        self._table = QTableWidget(0, 8)
        self._table.setObjectName("ratingFeedbackTable")
        self._table.setHorizontalHeaderLabels(
            [
                "Объявление",
                "Цена оценки",
                "Город",
                "Система",
                "Моя оценка",
                "Причина",
                "Оценка выполнена",
                "Привязка метки",
            ]
        )
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        header = self._table.horizontalHeader()
        header.setMinimumSectionSize(100)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for column, width in enumerate((320, 125, 125, 110, 140, 180, 175, 200)):
            self._table.setColumnWidth(column, width)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._table.itemSelectionChanged.connect(self._selection_changed)
        layout.addWidget(self._table, 1)

        details = QHBoxLayout()
        details.addWidget(QLabel("Основная причина:"))
        self._reason = QComboBox()
        for text, reason in (
            ("Цена", LabelReason.PRICE),
            ("Характеристики", LabelReason.HARDWARE),
            ("Состояние или риск", LabelReason.CONDITION),
            ("Ликвидность", LabelReason.LIQUIDITY),
            ("Продавец", LabelReason.SELLER),
            ("Другое", LabelReason.OTHER),
        ):
            self._reason.addItem(text, reason)
        details.addWidget(self._reason)
        self._notes = QLineEdit()
        self._notes.setMaxLength(1_000)
        self._notes.setPlaceholderText("Короткое пояснение, если нужно")
        details.addWidget(self._notes, 1)
        layout.addLayout(details)
        self._binding_text = QLabel()
        self._binding_text.setWordWrap(True)
        layout.addWidget(self._binding_text)

        actions = QHBoxLayout()
        self._label_buttons: list[QPushButton] = []
        for text, label in (
            ("🔥 Горячее", ListingLabel.HOT),
            ("● Потенциальное", ListingLabel.POTENTIAL),
            ("Обычное", ListingLabel.ORDINARY),
            ("Плохое", ListingLabel.BAD),
        ):
            button = QPushButton(text)
            button.setProperty("feedbackLabel", label.value)
            button.clicked.connect(lambda _checked=False, value=label: self._save(value))
            actions.addWidget(button)
            self._label_buttons.append(button)
        actions.addStretch()
        self._open = QPushButton("Открыть объявление")
        self._open.clicked.connect(self._open_selected)
        actions.addWidget(self._open)
        refresh = QPushButton("Обновить")
        refresh.clicked.connect(self.refresh)
        actions.addWidget(refresh)
        layout.addLayout(actions)
        self.refresh()

    def refresh(self) -> None:
        selected = self._selected()
        selected_id = selected.listing_id if selected is not None else None
        self._items = self._repository.list_candidates()
        self._table.setRowCount(len(self._items))
        selected_row = -1
        for row, item in enumerate(self._items):
            values = (
                item.title,
                _money(item.asking_price_minor, item.currency_code),
                item.location_text or "—",
                "—" if item.system_band is None else item.system_band.title(),
                _label(item.label),
                _reason(item.reason),
                item.evaluated_at or "—",
                (
                    "Legacy / без привязки"
                    if item.legacy_label
                    else f"Оценка #{item.human_deal_evaluation_id}"
                    if item.human_deal_evaluation_id is not None
                    else "—"
                ),
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setToolTip(value)
                self._table.setItem(row, column, cell)
            if item.listing_id == selected_id:
                selected_row = row
        progress = self._repository.progress()
        self._progress.setValue(min(progress.bound_listing_total, _TARGET))
        self._progress.setFormat(
            f"{progress.bound_listing_total} объявлений с HUMAN-метками · ориентир {_TARGET}"
        )
        self._progress_text.setText(
            f"Доступно: {progress.eligible_total} · Событий: {progress.event_total} · "
            f"Разных объявлений: {progress.labelled_total} · "
            f"С привязкой: {progress.bound_listing_total} · "
            f"Legacy: {progress.legacy_event_total} · "
            f"\nВаши ручные HUMAN-метки: Hot: {progress.hot} · Potential: {progress.potential} · "
            f"Ordinary: {progress.ordinary} · Bad: {progress.bad}"
        )
        if selected_row >= 0:
            self._table.selectRow(selected_row)
        elif self._items:
            self._table.selectRow(0)
        self._selection_changed()

    def _selection_changed(self) -> None:
        item = self._selected()
        enabled = item is not None and item.can_label
        for button in self._label_buttons:
            button.setEnabled(enabled)
        self._open.setEnabled(
            item is not None and QUrl(item.source_url).scheme().lower() in {"http", "https"}
        )
        self._binding_text.setText(
            f"Новая метка будет привязана к оценке #{item.deal_evaluation_id}."
            if item is not None and item.can_label
            else "Для сохранения новой метки требуется текущая оценка с поддерживаемыми данными."
        )
        if item is None:
            self._notes.clear()
            self._reason.setCurrentIndex(0)
            return
        self._notes.setText(item.notes or "")
        if item.reason is not None:
            index = self._reason.findData(item.reason)
            if index >= 0:
                self._reason.setCurrentIndex(index)
        else:
            self._reason.setCurrentIndex(0)

    def _save(self, label: ListingLabel) -> None:
        item = self._selected()
        if item is None or not item.can_label or item.deal_evaluation_id is None:
            return
        try:
            # Qt serializes StrEnum user data as a string.
            reason = LabelReason(self._reason.currentData())
            self._repository.record(
                item.listing_id, item.deal_evaluation_id, label, reason, self._notes.text()
            )
        except (ApplicationError, ValueError) as error:
            QMessageBox.warning(self, "Оценка не сохранена", str(error))
            return
        self.refresh()

    def _open_selected(self) -> None:
        item = self._selected()
        if item is not None and QUrl(item.source_url).scheme().lower() in {"http", "https"}:
            QDesktopServices.openUrl(QUrl(item.source_url))

    def _selected(self) -> RatingFeedbackItem | None:
        row = self._table.currentRow()
        return self._items[row] if 0 <= row < len(self._items) else None


def _money(value: int | None, currency: str | None) -> str:
    return "—" if value is None else f"{value:,} {currency or ''}".replace(",", " ").strip()


def _label(value: ListingLabel | None) -> str:
    return {
        None: "Не размечено",
        ListingLabel.HOT: "Hot",
        ListingLabel.POTENTIAL: "Potential",
        ListingLabel.ORDINARY: "Ordinary",
        ListingLabel.BAD: "Bad",
    }[value]


def _reason(value: LabelReason | None) -> str:
    return {
        None: "—",
        LabelReason.PRICE: "Цена",
        LabelReason.HARDWARE: "Характеристики",
        LabelReason.CONDITION: "Состояние или риск",
        LabelReason.LIQUIDITY: "Ликвидность",
        LabelReason.SELLER: "Продавец",
        LabelReason.OTHER: "Другое",
    }[value]

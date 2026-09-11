"""Human labelling workspace for future rating calibration."""

from __future__ import annotations

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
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
            "Эти метки не меняют рейтинг сейчас — они станут проверочными примерами для "
            "настройки модели после накопления достаточного объёма данных."
        )
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        self._progress_text = QLabel()
        self._progress_text.setObjectName("ratingFeedbackProgress")
        layout.addWidget(self._progress_text)
        self._progress = QProgressBar()
        self._progress.setRange(0, _TARGET)
        layout.addWidget(self._progress)

        self._table = QTableWidget(0, 7)
        self._table.setObjectName("ratingFeedbackTable")
        self._table.setHorizontalHeaderLabels(
            ["Объявление", "Цена", "Город", "Рейтинг", "Моя оценка", "Причина", "Наблюдение"]
        )
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.horizontalHeader().setStretchLastSection(True)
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
                _money(item.current_price_minor, item.currency_code),
                item.location_text or "—",
                "—" if item.system_rating is None else str(item.system_rating),
                _label(item.label),
                _reason(item.reason),
                item.last_seen_at,
            )
            for column, value in enumerate(values):
                self._table.setItem(row, column, QTableWidgetItem(value))
            if item.listing_id == selected_id:
                selected_row = row
        progress = self._repository.progress()
        self._progress.setValue(min(progress.labelled_total, _TARGET))
        self._progress.setFormat(f"{progress.labelled_total} из {_TARGET} размечено")
        self._progress_text.setText(
            f"Доступно: {progress.eligible_total} · Размечено: {progress.labelled_total} · "
            f"Горячих: {progress.hot} · Потенциальных: {progress.potential} · "
            f"Обычных: {progress.ordinary} · Плохих: {progress.bad}"
        )
        if selected_row >= 0:
            self._table.selectRow(selected_row)
        elif self._items:
            self._table.selectRow(0)
        else:
            self._selection_changed()

    def _selection_changed(self) -> None:
        item = self._selected()
        enabled = item is not None
        for button in self._label_buttons:
            button.setEnabled(enabled)
        self._open.setEnabled(
            item is not None and QUrl(item.source_url).scheme().lower() in {"http", "https"}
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
        reason = self._reason.currentData()
        if item is None or not isinstance(reason, LabelReason):
            return
        try:
            self._repository.record(item.listing_id, label, reason, self._notes.text())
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
        ListingLabel.HOT: "Горячее",
        ListingLabel.POTENTIAL: "Потенциальное",
        ListingLabel.ORDINARY: "Обычное",
        ListingLabel.BAD: "Плохое",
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

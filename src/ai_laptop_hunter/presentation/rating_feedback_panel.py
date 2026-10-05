"""Human labelling workspace for explicit manual personalization."""

from __future__ import annotations

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QShowEvent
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

from ai_laptop_hunter.domain.errors import ApplicationError, ConfigurationError
from ai_laptop_hunter.domain.geography import resolve_marketplace_city
from ai_laptop_hunter.infrastructure.repositories.rating_feedback import (
    LabelReason,
    ListingLabel,
    RatingFeedbackItem,
    SQLiteRatingFeedbackRepository,
)
from ai_laptop_hunter.presentation.display import deal_band_label, user_message

_TARGET = 300


class RatingFeedbackPanel(QWidget):
    def __init__(self, repository: SQLiteRatingFeedbackRepository) -> None:
        super().__init__()
        self._repository = repository
        self._items: list[RatingFeedbackItem] = []
        self._refresh_pending = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self._progress_text = QLabel()
        self._progress_text.setWordWrap(True)
        self._progress_text.setObjectName("ratingFeedbackProgress")
        layout.addWidget(self._progress_text)
        self._progress = QProgressBar()
        self._progress.setRange(0, _TARGET)
        layout.addWidget(self._progress)

        self._table = QTableWidget(0, 7)
        self._table.setObjectName("ratingFeedbackTable")
        self._table.setHorizontalHeaderLabels(
            [
                "Объявление",
                "Цена объявления",
                "Город",
                "Оценка системы",
                "Моя оценка",
                "Причина",
                "Состояние оценки",
            ]
        )
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        header = self._table.horizontalHeader()
        header.setMinimumSectionSize(100)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for column, width in enumerate((320, 135, 90, 135, 115, 120, 150)):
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
            (deal_band_label(ListingLabel.HOT), ListingLabel.HOT),
            (deal_band_label(ListingLabel.POTENTIAL), ListingLabel.POTENTIAL),
            (deal_band_label(ListingLabel.ORDINARY), ListingLabel.ORDINARY),
            (deal_band_label(ListingLabel.BAD), ListingLabel.BAD),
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
        self._confirm_previous = QPushButton("Подтвердить прежнюю оценку")
        self._confirm_previous.setObjectName("confirmPreviousRating")
        self._confirm_previous.clicked.connect(self._confirm_previous_rating)
        refresh = QPushButton("Обновить")
        refresh.clicked.connect(self.refresh)
        actions.addWidget(refresh)
        layout.addLayout(actions)
        confirmation = QHBoxLayout()
        confirmation.addStretch()
        confirmation.addWidget(self._confirm_previous)
        layout.addLayout(confirmation)
        self.refresh()

    def evaluations_refreshed(self) -> None:
        """Invoked by the UI-thread bridge after deterministic persistence completes."""
        if self.isVisible():
            self.refresh()
        else:
            self._refresh_pending = True

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        # Activation also catches source changes preceding the worker completion event.
        self.refresh()

    def refresh(self) -> None:
        self._refresh_pending = False
        selected = self._selected()
        selected_id = selected.listing_id if selected is not None else None
        self._items = self._repository.list_candidates()
        self._table.setRowCount(len(self._items))
        selected_row = -1
        for row, item in enumerate(self._items):
            values = (
                item.title,
                _money(item.asking_price_minor, item.currency_code),
                _city_display(item.location_text),
                deal_band_label(item.system_band) if item.can_label else "Обновляется…",
                _label(item.label),
                _reason(item.reason),
                (
                    "Обновляется…"
                    if not item.can_label
                    else "Можно подтвердить прежнюю оценку"
                    if item.can_confirm_previous_rating
                    else "Старая оценка — оцените заново"
                    if item.legacy_label
                    or (item.human_deal_evaluation_id is not None
                        and item.human_deal_evaluation_id != item.deal_evaluation_id)
                    else "Можно оценить"
                ),
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setToolTip(value)
                self._table.setItem(row, column, cell)
            if item.listing_id == selected_id:
                selected_row = row
        progress = self._repository.progress(self._items)
        self._progress.setValue(min(progress.bound_listing_total, _TARGET))
        self._progress.setFormat(
            f"Оценено объявлений: {progress.bound_listing_total} · ориентир {_TARGET}"
        )
        self._progress_text.setText(
            f"Можно оценить: {progress.labelable_total} · "
            f"Оценка обновляется: {progress.updating_total} · Оценено: {progress.labelled_total} · "
            f"Для персонализации: {progress.bound_listing_total} · "
            f"Старых оценок: {progress.legacy_event_total} · "
            f"С данными нового формата: {progress.training_evidence_v2_total}\n"
            f"Ваши оценки: {deal_band_label('hot')}: {progress.hot} · "
            f"{deal_band_label('potential')}: {progress.potential} · "
            f"{deal_band_label('ordinary')}: {progress.ordinary} · "
            f"{deal_band_label('bad')}: {progress.bad}"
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
        self._confirm_previous.setEnabled(
            item is not None and item.can_confirm_previous_rating
        )
        self._binding_text.setText(
            "Подтверждение добавит новое событие с прежней оценкой для текущей оценки системы."
            if item is not None and item.can_confirm_previous_rating
            else "Ваша оценка будет сохранена по текущим данным объявления."
            if item is not None and item.can_label
            else "Оценка обновляется… Список обновится автоматически после новой оценки системы."
            if item is not None
            else "Выберите объявление, чтобы сохранить свою оценку."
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
            self.refresh()
            QMessageBox.warning(self, "Оценка не сохранена", user_message(str(error)))
            return
        self.refresh()

    def _confirm_previous_rating(self) -> None:
        item = self._selected()
        if (
            item is None
            or not item.can_confirm_previous_rating
            or item.deal_evaluation_id is None
            or item.human_label_event_id is None
            or item.label is None
        ):
            return
        details = (
            f"Прежняя оценка: {deal_band_label(item.label)}\n"
            f"Причина: {_reason(item.reason)}\n"
            f"Пояснение: {item.notes or '—'}\n\n"
            "Будет добавлено новое событие, привязанное к текущей оценке системы."
        )
        answer = QMessageBox.question(
            self,
            "Подтвердить прежнюю оценку?",
            details,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self._repository.confirm_previous_rating(
                item.listing_id,
                item.deal_evaluation_id,
                item.human_label_event_id,
            )
        except (ApplicationError, ValueError) as error:
            self.refresh()
            QMessageBox.warning(self, "Оценка не подтверждена", user_message(str(error)))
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
    return deal_band_label(value)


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



def _city_display(value: str | None) -> str:
    if not value:
        return "—"
    try:
        return resolve_marketplace_city(value).display_name
    except ConfigurationError:
        return value

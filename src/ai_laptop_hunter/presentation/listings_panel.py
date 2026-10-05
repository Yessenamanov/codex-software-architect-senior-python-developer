"""Bounded current-listing view with repository paging and a virtualized Qt model."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from PySide6.QtCore import QSignalBlocker, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ai_laptop_hunter.domain.errors import ApplicationError, ConfigurationError
from ai_laptop_hunter.domain.geography import resolve_marketplace_city
from ai_laptop_hunter.infrastructure.repositories.deal_evaluations import (
    OpportunityItem,
    SQLiteDealEvaluationRepository,
)
from ai_laptop_hunter.infrastructure.repositories.listings import (
    ListingFilters,
    ListingListItem,
    SQLiteListingRepository,
)
from ai_laptop_hunter.presentation.display import (
    DEAL_BAND_LABELS,
    deal_band_label,
)
from ai_laptop_hunter.presentation.table_models import PagedTableModel

_PAGE_SIZE = 100


class ListingsPanel(QWidget):
    def __init__(
        self,
        repository: SQLiteListingRepository,
        evaluations: SQLiteDealEvaluationRepository | None = None,
    ) -> None:
        super().__init__()
        self._repository = repository
        self._evaluations = evaluations
        self._page = 0
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Показать:"))
        self._filter = QComboBox()
        self._filter.addItem("Допущенные к анализу", "eligible")
        self._filter.addItem("Отфильтрованные", "filtered")
        self._filter.addItem("Все объявления", "all")
        self._filter.addItem("Снятые или недоступные", "archive_candidates")
        self._filter.addItem("Архив", "archived")
        self._filter.currentIndexChanged.connect(self._reset_and_refresh)
        controls.addWidget(self._filter)
        controls.addStretch()
        self._open_source = QPushButton("Открыть объявление")
        self._open_source.clicked.connect(self._open_selected)
        controls.addWidget(self._open_source)
        refresh = QPushButton("Обновить")
        refresh.clicked.connect(self.refresh)
        controls.addWidget(refresh)
        layout.addLayout(controls)
        archive_controls = QHBoxLayout()
        self._archive_selected = QPushButton("Архивировать выбранные")
        self._archive_selected.clicked.connect(self._archive_selected_unavailable)
        archive_controls.addWidget(self._archive_selected)
        self._restore_selected = QPushButton("Вернуть из архива")
        self._restore_selected.clicked.connect(self._restore_selected_archived)
        archive_controls.addWidget(self._restore_selected)
        archive_controls.addWidget(QLabel("Недоступны не менее, дней:"))
        self._archive_age_days = QSpinBox()
        self._archive_age_days.setRange(1, 3650)
        self._archive_age_days.setValue(180)
        self._archive_age_days.valueChanged.connect(self._refresh_archive_preview)
        archive_controls.addWidget(self._archive_age_days)
        self._archive_older = QPushButton("Архивировать по возрасту")
        self._archive_older.clicked.connect(self._archive_older_unavailable)
        archive_controls.addWidget(self._archive_older)
        self._archive_preview = QLabel()
        archive_controls.addWidget(self._archive_preview, 1)
        layout.addLayout(archive_controls)
        filters_row = QHBoxLayout()
        self._search = QLineEdit()
        self._search.setPlaceholderText("Название, модель или CPU")
        self._search.setClearButtonEnabled(True)
        self._search.setMaximumWidth(280)
        filters_row.addWidget(self._search, 1)
        self._city = QComboBox()
        self._city.setMinimumWidth(120)
        self._city.setToolTip("Город из сохранённых данных")
        filters_row.addWidget(self._city)
        self._period = QComboBox()
        self._period.setToolTip("Период последнего наблюдения")
        for label, value in (
            ("Наблюдение: все", "all"), ("Сегодня", "today"),
            ("Последние 24 часа", "24h"), ("7 дней", "7d"), ("30 дней", "30d"),
        ):
            self._period.addItem(label, value)
        filters_row.addWidget(self._period)
        layout.addLayout(filters_row)
        price_filters = QHBoxLayout()
        self._minimum_price = QLineEdit()
        self._maximum_price = QLineEdit()
        for field, label in ((self._minimum_price, "Цена от"), (self._maximum_price, "Цена до")):
            field.setPlaceholderText(label)
            field.setMaximumWidth(100)
            field.setMaxLength(15)
            price_filters.addWidget(field)
        self._system = QComboBox()
        self._system.addItem("Оценка системы: все", "all")
        for value, label in DEAL_BAND_LABELS.items():
            self._system.addItem(label, value)
        self._system.addItem("Без текущей оценки", "none")
        price_filters.addWidget(self._system)
        clear = QPushButton("Сбросить фильтры")
        clear.clicked.connect(self._clear_filters)
        price_filters.addWidget(clear)
        price_filters.addStretch()
        layout.addLayout(price_filters)
        self._filter_error = QLabel()
        self._filter_error.setWordWrap(True)
        layout.addWidget(self._filter_error)
        self._model = PagedTableModel[ListingListItem](
            (
                "Заголовок",
                "Цена",
                "Город",
                "Оценка системы",
                "Характеристики",
                "Продавец",
                "Статус",
            ),
            _render_listing,
        )
        self._table = QTableView()
        self._table.setModel(self._model)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self._table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(90)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Interactive)
        self._table.setColumnWidth(5, 150)
        self._table.setColumnWidth(4, 160)
        self._table.selectionModel().selectionChanged.connect(self._selection_changed)
        layout.addWidget(self._table)
        self._decision = QLabel("Выберите объявление, чтобы увидеть его текущую оценку.")
        self._decision.setObjectName("listingDecisionCard")
        self._decision.setWordWrap(True)
        self._decision.setMinimumHeight(84)
        self._decision.setProperty("decisionBand", "unavailable")
        layout.addWidget(self._decision)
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
        self._search.textChanged.connect(self._reset_and_refresh)
        for combo in (self._city, self._period, self._system):
            combo.currentIndexChanged.connect(self._reset_and_refresh)
        for field in (self._minimum_price, self._maximum_price):
            field.textChanged.connect(self._reset_and_refresh)
        self.refresh()

    def refresh(self) -> None:
        self._refresh_cities()
        try:
            filters = ListingFilters(
                query=self._search.text(), city=self._city.currentData(),
                observed_period=str(self._period.currentData()),
                minimum_price=_price_filter(self._minimum_price.text()),
                maximum_price=_price_filter(self._maximum_price.text()),
                system_band=str(self._system.currentData()),
            )
        except ValueError:
            self._filter_error.setText("Цена: укажите целые числа от 0; «от» не больше «до».")
            self._model.replace([])
            self._previous.setEnabled(False)
            self._next.setEnabled(False)
            self._page_label.setText("Исправьте диапазон цены")
            self._selection_changed()
            return
        self._filter_error.clear()
        filter_name = str(self._filter.currentData())
        as_of = datetime.now().astimezone()
        total = self._repository.count_current(filter_name, filters=filters, as_of=as_of)
        max_page = max(0, (total - 1) // _PAGE_SIZE)
        self._page = min(self._page, max_page)
        items = self._repository.page_current(
            filter_name,
            limit=_PAGE_SIZE,
            offset=self._page * _PAGE_SIZE,
            filters=filters,
            as_of=as_of,
        )
        self._model.replace(items)
        self._refresh_archive_preview()
        self._selection_changed()
        self._previous.setEnabled(self._page > 0)
        self._next.setEnabled(self._page < max_page)
        self._page_label.setText(
            f"Страница {self._page + 1} из {max_page + 1}; всего записей: {total}"
        )

    def _refresh_cities(self) -> None:
        selected = self._city.currentData()
        with QSignalBlocker(self._city):
            self._city.clear()
            self._city.addItem("Город: все", None)
            for city in self._repository.available_cities():
                self._city.addItem(_city_name(city), city)
            # Retain the selected filter even if its data disappeared during refresh.
            if selected is not None and self._city.findData(selected) < 0:
                self._city.addItem(_city_name(str(selected)), selected)
            self._city.setCurrentIndex(max(0, self._city.findData(selected)))

    def _clear_filters(self) -> None:
        widgets = (self._filter, self._city, self._period, self._system,
                   self._search, self._minimum_price, self._maximum_price)
        blockers = [QSignalBlocker(widget) for widget in widgets]
        for combo in (self._filter, self._city, self._period, self._system):
            combo.setCurrentIndex(0)
        for field in (self._search, self._minimum_price, self._maximum_price):
            field.clear()
        for blocker in blockers:
            blocker.unblock()
        self._reset_and_refresh()

    def _selection_changed(self) -> None:
        indexes = self._table.selectionModel().selectedRows()
        item = self._model.item_at(indexes[0].row()) if indexes else None
        filter_name = str(self._filter.currentData())
        self._archive_selected.setEnabled(
            bool(indexes) and filter_name == "archive_candidates"
        )
        self._restore_selected.setEnabled(bool(indexes) and filter_name == "archived")
        self._archive_age_days.setEnabled(filter_name == "archive_candidates")
        self._archive_older.setEnabled(
            filter_name == "archive_candidates" and self._repository.count_archive_candidates(
                datetime.now(UTC) - timedelta(days=self._archive_age_days.value())
            ) > 0
        )
        self._open_source.setEnabled(item is not None)
        evaluation = (
            None if item is None or self._evaluations is None
            else self._evaluations.current_decision(item.listing_id)
        )
        self._decision.setProperty(
            "decisionBand", "unavailable" if evaluation is None else evaluation.band
        )
        self._decision.style().unpolish(self._decision)
        self._decision.style().polish(self._decision)
        self._decision.setText(_decision_text(item, evaluation))

    def _selected_listing_ids(self) -> tuple[str, ...]:
        rows = self._table.selectionModel().selectedRows()
        return tuple(
            item.listing_id
            for index in rows
            if (item := self._model.item_at(index.row())) is not None
        )

    def _refresh_archive_preview(self) -> None:
        cutoff = datetime.now(UTC) - timedelta(days=self._archive_age_days.value())
        count = self._repository.count_archive_candidates(cutoff)
        self._archive_preview.setText(
            f"Недоступных старше {self._archive_age_days.value()} дн.: {count}"
        )
        if hasattr(self, "_archive_older"):
            self._archive_older.setEnabled(
                str(self._filter.currentData()) == "archive_candidates" and count > 0
            )

    def _archive_selected_unavailable(self) -> None:
        if self._filter.currentData() != "archive_candidates":
            return
        listing_ids = self._selected_listing_ids()
        if not listing_ids:
            return
        answer = QMessageBox.question(
            self,
            "Архивировать выбранные объявления?",
            f"Будут скрыты {len(listing_ids)} выбранных снятых или недоступных объявлений. "
            "Исходные данные, оценки и история сохранятся. Продолжить?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            archived = self._repository.archive_selected_unavailable(listing_ids)
        except (ApplicationError, ValueError) as error:
            QMessageBox.warning(self, "Архив не изменён", str(error))
            return
        self.refresh()
        self._filter_error.setText(f"Архивировано: {archived}")

    def _archive_older_unavailable(self) -> None:
        if self._filter.currentData() != "archive_candidates":
            return
        days = self._archive_age_days.value()
        cutoff = datetime.now(UTC) - timedelta(days=days)
        candidate_ids = self._repository.archive_candidate_ids(cutoff)
        count = len(candidate_ids)
        if count == 0:
            return
        answer = QMessageBox.question(
            self,
            "Архивировать старые недоступные объявления?",
            f"Будут скрыты {count} объявлений со статусом «снято» или «неизвестно», "
            f"не наблюдавшихся не менее {days} дней. Текущие активные объявления не затрагиваются; "
            "исходные данные, оценки и история сохранятся. Продолжить?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            archived = self._repository.archive_unavailable_older_than(cutoff, candidate_ids)
        except (ApplicationError, ValueError) as error:
            QMessageBox.warning(self, "Архив не изменён", str(error))
            return
        self.refresh()
        self._filter_error.setText(f"Архивировано: {archived}")

    def _restore_selected_archived(self) -> None:
        if self._filter.currentData() != "archived":
            return
        listing_ids = self._selected_listing_ids()
        if not listing_ids:
            return
        answer = QMessageBox.question(
            self,
            "Вернуть объявления из архива?",
            f"Будут возвращены в обычный список {len(listing_ids)} выбранных объявлений.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            restored = self._repository.restore_archived(listing_ids)
        except (ApplicationError, ValueError) as error:
            QMessageBox.warning(self, "Архив не изменён", str(error))
            return
        self.refresh()
        self._filter_error.setText(f"Возвращено из архива: {restored}")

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
        _city_name(item.location_text) if item.location_text else "—",
        deal_band_label(item.system_band),
        " · ".join(value for value in (item.manufacturer, item.model, item.cpu) if value) or "—",
        item.seller_display_name or "—",
        {
            "active": "Активно",
            "removed": "Снято",
            "unknown": "Неизвестно",
        }.get(item.status or "", "—"),
    )


def _decision_text(
    listing: ListingListItem | None, evaluation: OpportunityItem | None,
) -> str:
    if listing is None:
        return "Выберите объявление, чтобы увидеть его текущую оценку."
    if evaluation is None:
        return (
            f"{listing.title}\nОценка обновляется или пока недоступна. "
            "Дождитесь новой оценки системы."
        )
    quick_sale = _range(
        evaluation.quick_sale_low_minor,
        evaluation.quick_sale_base_minor,
        evaluation.quick_sale_high_minor,
    )
    margin = _range(
        evaluation.margin_low_minor, evaluation.margin_base_minor, evaluation.margin_high_minor
    )
    confidence = {
        "high": "высокая",
        "medium": "средняя",
        "low": "низкая",
    }.get(evaluation.final_confidence or "", "неизвестна")
    reasons = evaluation.condition_reason_codes or evaluation.reserve_reasons
    reason = _reason_label(reasons[0]) if reasons else None
    details = [
        f"Оценка системы: {deal_band_label(evaluation.band)}",
        f"Цена объявления: {_money(evaluation.asking_price_minor, listing.currency_code)}",
        f"Быстрая продажа: {quick_sale}",
        f"Ожидаемая маржа: {margin}",
        f"Уверенность оценки: {confidence}",
    ]
    if reason:
        details.append(f"Условие или риск: {reason}")
    return "\n".join((listing.title, *details))


def _range(low: int | None, base: int | None, high: int | None) -> str:
    if low is None or base is None or high is None:
        return "—"
    return " / ".join(_money(value, "KZT") for value in (low, base, high))


def _reason_label(code: str) -> str:
    return {
        "cracked_display": "повреждён экран",
        "liquid_damage": "возможен контакт с жидкостью",
        "no_boot": "не запускается",
        "no_display": "нет изображения",
        "parts_only": "продаётся на запчасти",
        "missing_keyboard_key": "отсутствует клавиша",
        "structural_hinge_or_case_damage": "повреждены корпус или петля",
        "weak_battery": "слабый аккумулятор",
        "missing_charger": "нет зарядного устройства",
        "cosmetic_wear": "есть следы износа",
        "quick_sale_estimate_unknown": "недостаточно данных для оценки продажи",
        "asking_price_unknown": "цена не указана",
    }.get(code, "есть условие, требующее проверки")


def _money(value: int | None, currency: str | None) -> str:
    return "—" if value is None else f"{value:,} {currency or ''}".replace(",", " ").strip()


def _price_filter(text: str) -> int | None:
    value = text.strip()
    if not value:
        return None
    if not value.isascii() or not value.isdecimal():
        raise ValueError("Price must be a non-negative integer")
    return int(value)


def _city_name(value: str) -> str:
    try:
        return resolve_marketplace_city(value).display_name
    except ConfigurationError:
        return value.capitalize()

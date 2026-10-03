"""Read-only Hot and Potential views backed by persisted deal evaluations."""

from __future__ import annotations

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ai_laptop_hunter.infrastructure.repositories.deal_evaluations import (
    OpportunityItem,
    SQLiteDealEvaluationRepository,
)
from ai_laptop_hunter.presentation.display import format_datetime
from ai_laptop_hunter.presentation.table_models import PagedTableModel

_PAGE_SIZE = 100


class OpportunitiesPanel(QWidget):
    def __init__(
        self, repository: SQLiteDealEvaluationRepository, *, band: str, empty_message: str
    ) -> None:
        super().__init__()
        self._repository = repository
        self._band = band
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
        self._model = PagedTableModel[OpportunityItem](
            (
                "Объявление",
                "Цена объявления",
                "Продажа, база",
                "Маржа, база",
                "Ликвидность",
                "Уверенность",
                "Город",
                "Оценено",
            ),
            _render_opportunity,
        )
        self._table = QTableView()
        self._table.setModel(self._model)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        for column in range(1, 8):
            self._table.horizontalHeader().setSectionResizeMode(
                column, QHeaderView.ResizeMode.ResizeToContents
            )
        self._table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._table.selectionModel().selectionChanged.connect(self._update_explanation)
        layout.addWidget(self._table, 1)
        self._explanation = QPlainTextEdit()
        self._explanation.setReadOnly(True)
        self._explanation.setMaximumHeight(190)
        self._explanation.setPlaceholderText("Выберите объявление для объяснения оценки")
        layout.addWidget(self._explanation)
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
        total = self._repository.count_opportunities(self._band, query)
        max_page = max(0, (total - 1) // _PAGE_SIZE)
        self._page = min(self._page, max_page)
        self._model.replace(
            self._repository.page_opportunities(
                self._band, query, limit=_PAGE_SIZE, offset=self._page * _PAGE_SIZE
            )
        )
        self._explanation.clear()
        self._previous.setEnabled(self._page > 0)
        self._next.setEnabled(self._page < max_page)
        self._page_label.setText(f"Страница {self._page + 1} из {max_page + 1}; всего: {total}")
        self._status.setText(self._empty_message if total == 0 else f"Найдено объявлений: {total}")

    def _update_explanation(self) -> None:
        item = self._selected_item()
        self._explanation.setPlainText("" if item is None else _explain(item))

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

    def _selected_item(self) -> OpportunityItem | None:
        indexes = self._table.selectionModel().selectedRows()
        return self._model.item_at(indexes[0].row()) if indexes else None

    def _open_selected(self) -> None:
        item = self._selected_item()
        if item is not None:
            QDesktopServices.openUrl(QUrl(item.source_url))


def _render_opportunity(item: OpportunityItem) -> tuple[str, ...]:
    return (
        item.title,
        _money(item.asking_price_minor),
        _money(item.quick_sale_base_minor),
        _money(item.margin_base_minor),
        _liquidity(item.liquidity),
        _confidence(item.final_confidence),
        item.location_text or "—",
        format_datetime(item.evaluated_at),
    )


def _explain(item: OpportunityItem) -> str:
    quick_sale_range = _range(
        item.quick_sale_low_minor, item.quick_sale_base_minor, item.quick_sale_high_minor
    )
    lines = [
        f"Цена продавца: {_money(item.asking_price_minor)} · Быстрая продажа (мин/база/макс): "
        f"{quick_sale_range}",
        f"Подготовка: {_money(item.baseline_reserve_minor)} · Ремонт: "
        f"{_money(item.unit_repair_reserve_minor)} · Зарядка/аксессуары: "
        f"{_money(item.charger_accessory_reserve_minor)} · Прочее: "
        f"{_money(item.known_extra_costs_minor)}",
        f"Все затраты: {_money(item.all_in_cost_minor)} · Маржа (мин/база/макс): "
        f"{_range(item.margin_low_minor, item.margin_base_minor, item.margin_high_minor)}",
        f"Ликвидность: {_liquidity(item.liquidity)} "
        f"({_liquidity_source(item.liquidity_source)}) · Уверенность: "
        f"{_confidence(item.final_confidence)} (рынок: {_confidence(item.market_confidence)}, "
        f"характеристики: {_confidence(item.evidence_confidence)}, состояние: "
        f"{_confidence(item.condition_confidence)})",
        f"Резервы/причины: {_reasons(item.reserve_reasons)} · "
        f"Отклонения: {_reasons(item.hard_reject_reasons)}",
        f"Неизвестно: {_reasons(item.unknown_reasons)}",
        f"Состояние: {_condition_source(item.condition_source)} · Уверенность: "
        f"{_confidence(item.condition_confidence)} · Признаки: "
        f"{_reasons(item.condition_reason_codes)} · Конфликты: "
        f"{_reasons(item.condition_conflicts)}",
        f"Риск продавца: {_seller_risk(item.seller_risk)} "
        f"({_seller_source(item.seller_risk_source)})",
    ]
    if item.condition_source in {"unparsed", "pending/unparsed"}:
        lines.append("Состояние не проверено структурно; уверенность в состоянии низкая.")
    return "\n".join(lines)


def _range(low: int | None, base: int | None, high: int | None) -> str:
    if low is None or base is None or high is None:
        return "—"
    return f"{_money(low)} / {_money(base)} / {_money(high)}"


def _money(value: int | None) -> str:
    return "—" if value is None else f"{value:,} ₸".replace(",", " ")


def _liquidity(value: str) -> str:
    return {"fast": "быстро", "normal": "обычно", "slow": "медленно"}.get(value, "неизвестно")


def _confidence(value: str | None) -> str:
    if value is None:
        return "—"
    return {"high": "высокая", "medium": "средняя", "low": "низкая"}.get(value, "—")


def _condition_source(value: str) -> str:
    return {
        "explicit_clean_seller_claim": "заявление продавца об исправности",
        "structured_condition_claim": "конкретные признаки из текста продавца",
        "structured_conflict": "противоречивые утверждения",
        "ocr_only": "только текст на фото",
        "pending/unparsed": "анализ текущего снимка ожидается",
        "unparsed": "проверка не завершена",
    }.get(value, "сведения отсутствуют")


def _seller_risk(value: str) -> str:
    return {"low": "низкий", "medium": "средний", "high": "высокий"}.get(
        value, "неизвестен"
    )


def _seller_source(value: str) -> str:
    return {
        "seller_intelligence": "классификация продавца",
        "no_stable_seller": "нет устойчивого идентификатора",
        "classification_low_confidence": "недостаточная уверенность классификации",
        "threshold_unavailable": "порог классификации недоступен",
    }.get(value, "источник неизвестен")


def _liquidity_source(value: str) -> str:
    return {"family_prior": "по семейству", "unknown": "источник неизвестен"}.get(
        value, "сведения отсутствуют"
    )


_REASON_LABELS = {
    "asking_price_unknown": "цена покупки неизвестна",
    "quick_sale_estimate_unknown": "недостаточно сравнимых объявлений для оценки продажи",
    "liquidity_family_unknown_or_ambiguous": "ликвидность семейства неизвестна",
    "model_or_family_unknown": "модель или семейство неизвестны",
    "cpu_unknown": "процессор неизвестен",
    "gpu_state_unknown": "тип графики неизвестен",
    "ram_unknown": "объём памяти неизвестен",
    "ssd_unknown": "объём SSD неизвестен",
    "explicit_no_name_brand": "марка находится в списке исключений",
    "cracked_display": "повреждён экран",
    "liquid_damage": "контакт с жидкостью",
    "no_boot_or_no_display": "нет запуска или изображения",
    "no_boot": "ноутбук не запускается",
    "no_display": "нет изображения на экране",
    "severe_motherboard_or_power_fault": "серьёзная неисправность платы или питания",
    "parts_only": "на запчасти",
    "missing_keyboard_key": "отсутствует клавиша",
    "structural_hinge_or_case_damage": "повреждена петля или корпус",
    "weak_battery": "слабый аккумулятор",
    "missing_charger": "нет зарядного устройства",
    "cosmetic_wear": "следы износа корпуса",
    "weak_battery_non_gaming": "резерв на аккумулятор",
    "missing_charger_non_gaming": "резерв на зарядное устройство",
    "missing_charger_gaming": "резерв на игровое зарядное устройство",
    "missing_charger_known_cost_class_unknown": (
        "стоимость зарядного устройства известна, тип ноутбука неизвестен"
    ),
    "gaming_status_unknown_for_weak_battery": "тип ноутбука неизвестен для оценки аккумулятора",
    "gaming_status_unknown_for_missing_charger": (
        "тип ноутбука неизвестен для оценки зарядного устройства"
    ),
    "seller_ineligible": "продавец исключён из анализа",
}


def _reasons(codes: tuple[str, ...]) -> str:
    return ", ".join(
        _REASON_LABELS.get(code, "причина требует проверки") for code in codes
    ) or "нет"

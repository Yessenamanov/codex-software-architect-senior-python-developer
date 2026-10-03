"""Manual, fact-driven calculator for one prospective purchase."""

from __future__ import annotations

from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import QFormLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from ai_laptop_hunter.domain.deal_economics import DealEconomicsInput, evaluate_deal_economics


class DealCalculatorPanel(QWidget):
    """Compare user-supplied asking and negotiated scenarios."""

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        explanation = QLabel(
            "Введите только известные или самостоятельно оценённые значения. "
            "Калькулятор не выводит "
            "рыночную цену и скидку из трёх исторических примеров."
        )
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        form = QFormLayout()
        self._quick_sale = _money_input()
        self._asking = _money_input()
        self._negotiated = _money_input()
        self._repair = _money_input("0")
        self._upgrade = _money_input("0")
        self._other = _money_input("0")
        self._risk = _money_input("0")
        self._minimum_profit = _money_input("0")
        fields = (
            ("Оценка быстрой продажи, ₸", self._quick_sale),
            ("Цена объявления, ₸", self._asking),
            ("Предполагаемая цена после торга, ₸", self._negotiated),
            ("Ремонт, ₸", self._repair),
            ("Улучшение, ₸", self._upgrade),
            ("Прочие расходы, ₸", self._other),
            ("Резерв риска, ₸", self._risk),
            ("Минимальная желаемая прибыль, ₸", self._minimum_profit),
        )
        for label, field in fields:
            form.addRow(label, field)
        layout.addLayout(form)
        calculate = QPushButton("Рассчитать сценарии")
        calculate.clicked.connect(self.calculate)
        layout.addWidget(calculate)
        self._result = QLabel("Введите значения и нажмите «Рассчитать сценарии».")
        self._result.setWordWrap(True)
        self._result.setStyleSheet("font-size: 14px;")
        layout.addWidget(self._result)
        layout.addStretch()

    def calculate(self) -> None:
        result = evaluate_deal_economics(
            DealEconomicsInput(
                quick_sale_value_minor=_optional_value(self._quick_sale),
                asking_price_minor=_optional_value(self._asking),
                negotiated_price_minor=_optional_value(self._negotiated),
                repair_cost_minor=_required_value(self._repair),
                upgrade_cost_minor=_required_value(self._upgrade),
                other_cost_minor=_required_value(self._other),
                risk_reserve_minor=_required_value(self._risk),
                minimum_desired_profit_minor=_required_value(self._minimum_profit),
            )
        )
        feasibility = {
            None: "неизвестна без оценки быстрой продажи",
            True: "экономически возможна при неотрицательной цене покупки",
            False: "невозможна даже при нулевой цене покупки с заданными расходами и прибылью",
        }[result.feasible_at_non_negative_purchase_price]
        self._result.setText(
            "\n".join(
                (
                    "Максимальная безопасная цена покупки: "
                    f"{_money(result.maximum_safe_purchase_price_minor)}",
                    f"Прибыль по цене объявления: {_money(result.profit_at_asking_price_minor)}",
                    f"Доходность по цене объявления: {_percent(result.roi_at_asking_percent)}",
                    "Прибыль после предполагаемого торга: "
                    f"{_money(result.profit_after_negotiation_minor)}",
                    "Доходность после предполагаемого торга: "
                    f"{_percent(result.roi_after_negotiation_percent)}",
                    f"Допустимость цели: {feasibility}.",
                    "Возможность торга: не рассчитывается без откалиброванной "
                    "модели и достаточной истории.",
                )
            )
        )


def _money_input(default: str = "") -> QLineEdit:
    field = QLineEdit(default)
    field.setValidator(QIntValidator(0, 2_000_000_000, field))
    return field


def _optional_value(field: QLineEdit) -> int | None:
    value = field.text().strip()
    return None if not value else int(value)


def _required_value(field: QLineEdit) -> int:
    return _optional_value(field) or 0


def _money(value: int | None) -> str:
    return "—" if value is None else f"{value:,} ₸".replace(",", " ")


def _percent(value: float | None) -> str:
    return "—" if value is None else f"{value:.1f}%"

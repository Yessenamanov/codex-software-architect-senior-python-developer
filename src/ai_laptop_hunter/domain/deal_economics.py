"""Transparent deal economics independent of asking-price assumptions."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DealEconomicsInput:
    """Known or explicitly estimated monetary inputs for one purchase decision."""

    quick_sale_value_minor: int | None
    asking_price_minor: int | None
    negotiated_price_minor: int | None
    repair_cost_minor: int
    upgrade_cost_minor: int
    other_cost_minor: int
    risk_reserve_minor: int
    minimum_desired_profit_minor: int


@dataclass(frozen=True, slots=True)
class DealEconomicsResult:
    """Scenario economics; unknown inputs propagate rather than being invented."""

    maximum_safe_purchase_price_minor: int | None
    profit_at_asking_price_minor: int | None
    profit_after_negotiation_minor: int | None
    roi_at_asking_percent: float | None
    roi_after_negotiation_percent: float | None
    feasible_at_non_negative_purchase_price: bool | None


def evaluate_deal_economics(inputs: DealEconomicsInput) -> DealEconomicsResult:
    """Calculate margin/ROI scenarios from explicit values without predicting a discount."""
    _validate_non_negative(inputs)
    additional_costs = (
        inputs.repair_cost_minor
        + inputs.upgrade_cost_minor
        + inputs.other_cost_minor
        + inputs.risk_reserve_minor
    )
    raw_maximum_safe_price = (
        None
        if inputs.quick_sale_value_minor is None
        else inputs.quick_sale_value_minor - additional_costs - inputs.minimum_desired_profit_minor
    )
    maximum_safe_price = None if raw_maximum_safe_price is None else max(0, raw_maximum_safe_price)
    asking_profit, asking_roi = _scenario(
        inputs.quick_sale_value_minor, inputs.asking_price_minor, additional_costs
    )
    negotiated_profit, negotiated_roi = _scenario(
        inputs.quick_sale_value_minor, inputs.negotiated_price_minor, additional_costs
    )
    return DealEconomicsResult(
        maximum_safe_purchase_price_minor=maximum_safe_price,
        profit_at_asking_price_minor=asking_profit,
        profit_after_negotiation_minor=negotiated_profit,
        roi_at_asking_percent=asking_roi,
        roi_after_negotiation_percent=negotiated_roi,
        feasible_at_non_negative_purchase_price=(
            None if raw_maximum_safe_price is None else raw_maximum_safe_price >= 0
        ),
    )


def _scenario(
    quick_sale_value_minor: int | None,
    purchase_price_minor: int | None,
    additional_costs_minor: int,
) -> tuple[int | None, float | None]:
    if quick_sale_value_minor is None or purchase_price_minor is None:
        return None, None
    all_in_cost = purchase_price_minor + additional_costs_minor
    profit = quick_sale_value_minor - all_in_cost
    roi = None if all_in_cost == 0 else (profit / all_in_cost) * 100
    return profit, roi


def _validate_non_negative(inputs: DealEconomicsInput) -> None:
    values = (
        inputs.quick_sale_value_minor,
        inputs.asking_price_minor,
        inputs.negotiated_price_minor,
        inputs.repair_cost_minor,
        inputs.upgrade_cost_minor,
        inputs.other_cost_minor,
        inputs.risk_reserve_minor,
        inputs.minimum_desired_profit_minor,
    )
    if any(value is not None and value < 0 for value in values):
        raise ValueError("Deal economics values must not be negative")

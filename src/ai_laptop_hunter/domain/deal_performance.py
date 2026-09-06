"""Actual deal performance calculated only from recorded monetary facts."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ActualDealPerformance:
    all_in_cost_minor: int | None
    discount_absolute_minor: int | None
    discount_percent: float | None
    realized_profit_minor: int | None
    realized_roi_percent: float | None


def calculate_actual_deal_performance(
    *,
    asking_price_minor: int | None,
    purchase_price_minor: int | None,
    sale_price_minor: int | None,
    additional_cost_minor: int,
) -> ActualDealPerformance:
    """Calculate actual discount and resale outcome while propagating unknown values."""
    values = (asking_price_minor, purchase_price_minor, sale_price_minor, additional_cost_minor)
    if any(value is not None and value < 0 for value in values):
        raise ValueError("Actual deal values must not be negative")

    all_in_cost = (
        None if purchase_price_minor is None else purchase_price_minor + additional_cost_minor
    )
    discount_absolute = (
        None
        if asking_price_minor is None or purchase_price_minor is None
        else asking_price_minor - purchase_price_minor
    )
    discount_percent = (
        None
        if discount_absolute is None or asking_price_minor is None or asking_price_minor == 0
        else discount_absolute / asking_price_minor * 100
    )
    realized_profit = (
        None if sale_price_minor is None or all_in_cost is None else sale_price_minor - all_in_cost
    )
    realized_roi = (
        None
        if realized_profit is None or all_in_cost is None or all_in_cost == 0
        else realized_profit / all_in_cost * 100
    )
    return ActualDealPerformance(
        all_in_cost_minor=all_in_cost,
        discount_absolute_minor=discount_absolute,
        discount_percent=discount_percent,
        realized_profit_minor=realized_profit,
        realized_roi_percent=realized_roi,
    )

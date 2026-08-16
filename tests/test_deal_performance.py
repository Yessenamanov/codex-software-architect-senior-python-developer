from ai_laptop_hunter.domain.deal_performance import calculate_actual_deal_performance


def test_confirmed_lenovo_performance_matches_actual_outcome() -> None:
    result = calculate_actual_deal_performance(
        asking_price_minor=100_000,
        purchase_price_minor=50_000,
        sale_price_minor=83_000,
        additional_cost_minor=0,
    )

    assert result.all_in_cost_minor == 50_000
    assert result.discount_absolute_minor == 50_000
    assert result.discount_percent == 50
    assert result.realized_profit_minor == 33_000
    assert result.realized_roi_percent == 66


def test_confirmed_acer_performance_includes_service_and_upgrade_cost() -> None:
    result = calculate_actual_deal_performance(
        asking_price_minor=35_000,
        purchase_price_minor=15_000,
        sale_price_minor=52_000,
        additional_cost_minor=20_000,
    )

    assert result.all_in_cost_minor == 35_000
    assert result.discount_percent == 57.14285714285714
    assert result.realized_profit_minor == 17_000
    assert result.realized_roi_percent == 48.57142857142857


def test_unknown_sale_keeps_profit_and_roi_unknown() -> None:
    result = calculate_actual_deal_performance(
        asking_price_minor=70_000,
        purchase_price_minor=50_000,
        sale_price_minor=None,
        additional_cost_minor=5_000,
    )

    assert result.all_in_cost_minor == 55_000
    assert result.realized_profit_minor is None
    assert result.realized_roi_percent is None

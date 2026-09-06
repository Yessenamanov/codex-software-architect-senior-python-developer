from ai_laptop_hunter.domain.deal_economics import DealEconomicsInput, evaluate_deal_economics
from ai_laptop_hunter.domain.negotiation import (
    NegotiationAssessment,
    NegotiationSignal,
    NegotiationSignalType,
)


def test_lenovo_seed_example_preserves_confirmed_profit_and_roi() -> None:
    result = evaluate_deal_economics(
        DealEconomicsInput(
            quick_sale_value_minor=83_000,
            asking_price_minor=100_000,
            negotiated_price_minor=50_000,
            repair_cost_minor=0,
            upgrade_cost_minor=0,
            other_cost_minor=0,
            risk_reserve_minor=0,
            minimum_desired_profit_minor=0,
        )
    )

    assert result.profit_at_asking_price_minor == -17_000
    assert result.profit_after_negotiation_minor == 33_000
    assert result.roi_after_negotiation_percent == 66
    assert result.feasible_at_non_negative_purchase_price is True


def test_impossible_profit_target_returns_zero_safe_price_and_false_feasibility() -> None:
    result = evaluate_deal_economics(
        DealEconomicsInput(
            quick_sale_value_minor=20_000,
            asking_price_minor=None,
            negotiated_price_minor=None,
            repair_cost_minor=15_000,
            upgrade_cost_minor=10_000,
            other_cost_minor=0,
            risk_reserve_minor=5_000,
            minimum_desired_profit_minor=10_000,
        )
    )

    assert result.maximum_safe_purchase_price_minor == 0
    assert result.feasible_at_non_negative_purchase_price is False


def test_negotiation_signals_do_not_invent_a_discount() -> None:
    assessment = NegotiationAssessment(
        signals=(
            NegotiationSignal(
                NegotiationSignalType.NEGOTIABLE_TEXT, "Seller explicitly states negotiable"
            ),
        )
    )

    assert assessment.estimated_discount_percent is None

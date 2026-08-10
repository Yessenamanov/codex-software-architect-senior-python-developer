from ai_laptop_hunter.domain.rating import ExplainableRatingEngine, RatingAdjustment


def test_rating_is_bounded_and_explains_each_adjustment() -> None:
    result = ExplainableRatingEngine().calculate(
        base_score=80,
        adjustments=(
            RatingAdjustment("below_market", 25, "Price is below the comparable market median"),
            RatingAdjustment("missing_battery", -10, "Battery condition is unknown"),
        ),
        unknown_reasons=("Battery condition is unknown",),
    )

    assert result.score == 95
    assert result.adjustments[0].code == "below_market"
    assert result.unknown_reasons == ("Battery condition is unknown",)


def test_rating_clamps_to_project_score_range() -> None:
    result = ExplainableRatingEngine().calculate(
        base_score=95,
        adjustments=(RatingAdjustment("example", 10, "Example reason"),),
    )

    assert result.score == 100

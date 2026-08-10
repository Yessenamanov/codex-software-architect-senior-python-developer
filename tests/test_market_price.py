from ai_laptop_hunter.domain.market_price import MarketPriceEstimator


def test_estimator_uses_median_and_excludes_outlier() -> None:
    estimate = MarketPriceEstimator().estimate(
        (100_000, 101_000, 102_000, 103_000, 900_000),
        minimum_comparables=4,
        iqr_multiplier=1.5,
    )

    assert estimate is not None
    assert estimate.median_minor == 101_500
    assert estimate.comparable_count == 4
    assert estimate.excluded_outlier_count == 1


def test_estimator_returns_unknown_when_outlier_filter_leaves_too_few_values() -> None:
    estimate = MarketPriceEstimator().estimate(
        (100_000, 101_000, 102_000, 900_000),
        minimum_comparables=4,
        iqr_multiplier=1.0,
    )

    assert estimate is None


def test_comparison_reports_exact_signed_deviation() -> None:
    estimator = MarketPriceEstimator()
    estimate = estimator.estimate(
        (100_000, 100_000, 100_000),
        minimum_comparables=3,
        iqr_multiplier=1.5,
    )

    assert estimate is not None
    comparison = estimator.compare(80_000, estimate)
    assert comparison.deviation_percent == -20

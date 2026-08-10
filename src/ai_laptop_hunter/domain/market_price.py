"""Explainable market-price estimation from comparable verified listings."""

from __future__ import annotations

from dataclasses import dataclass
from statistics import median, quantiles


@dataclass(frozen=True, slots=True)
class MarketPriceEstimate:
    """A robust market range derived from comparable listing prices."""

    median_minor: float
    lower_quartile_minor: float
    upper_quartile_minor: float
    comparable_count: int
    excluded_outlier_count: int


@dataclass(frozen=True, slots=True)
class PriceComparison:
    """One listing price compared to a known market estimate."""

    listing_price_minor: int
    market_median_minor: float
    deviation_percent: float


class MarketPriceEstimator:
    """Use median and IQR filtering; never estimate a market without sufficient data."""

    def estimate(
        self,
        comparable_prices_minor: tuple[int, ...],
        *,
        minimum_comparables: int,
        iqr_multiplier: float,
    ) -> MarketPriceEstimate | None:
        """Return a robust estimate or unknown when evidence is insufficient."""
        _validate_parameters(comparable_prices_minor, minimum_comparables, iqr_multiplier)
        filtered_prices = _exclude_iqr_outliers(comparable_prices_minor, iqr_multiplier)
        if len(filtered_prices) < minimum_comparables:
            return None
        lower_quartile, upper_quartile = _quartiles(filtered_prices)
        return MarketPriceEstimate(
            median_minor=float(median(filtered_prices)),
            lower_quartile_minor=lower_quartile,
            upper_quartile_minor=upper_quartile,
            comparable_count=len(filtered_prices),
            excluded_outlier_count=len(comparable_prices_minor) - len(filtered_prices),
        )

    @staticmethod
    def compare(listing_price_minor: int, estimate: MarketPriceEstimate) -> PriceComparison:
        """Calculate signed price deviation without assigning a subjective category."""
        if listing_price_minor < 0:
            raise ValueError("Listing price must not be negative")
        deviation_percent = (
            (listing_price_minor - estimate.median_minor) / estimate.median_minor
        ) * 100
        return PriceComparison(
            listing_price_minor=listing_price_minor,
            market_median_minor=estimate.median_minor,
            deviation_percent=deviation_percent,
        )


def _validate_parameters(
    prices: tuple[int, ...], minimum_comparables: int, iqr_multiplier: float
) -> None:
    if minimum_comparables < 1:
        raise ValueError("Minimum comparable count must be positive")
    if iqr_multiplier <= 0:
        raise ValueError("IQR multiplier must be positive")
    if any(price < 0 for price in prices):
        raise ValueError("Comparable prices must not be negative")


def _exclude_iqr_outliers(prices: tuple[int, ...], multiplier: float) -> tuple[int, ...]:
    if len(prices) < 4:
        return prices
    lower_quartile, upper_quartile = _quartiles(prices)
    iqr = upper_quartile - lower_quartile
    lower_bound = lower_quartile - (iqr * multiplier)
    upper_bound = upper_quartile + (iqr * multiplier)
    return tuple(price for price in prices if lower_bound <= price <= upper_bound)


def _quartiles(prices: tuple[int, ...]) -> tuple[float, float]:
    if len(prices) < 2:
        value = float(prices[0])
        return value, value
    lower_quartile, _, upper_quartile = quantiles(prices, n=4, method="inclusive")
    return float(lower_quartile), float(upper_quartile)

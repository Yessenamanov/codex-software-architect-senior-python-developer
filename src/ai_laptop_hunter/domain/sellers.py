"""Explainable seller identity, commercial-risk classification, and eligibility policy."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import urlsplit, urlunsplit


class SellerEligibility(StrEnum):
    ELIGIBLE = "eligible"
    FILTERED_BLACKLIST = "filtered_blacklist"
    FILTERED_COMMERCIAL = "filtered_commercial"
    UNKNOWN_SELLER = "unknown_seller"


class SellerClassificationSource(StrEnum):
    AUTOMATIC = "automatic"
    MANUAL_BLACKLIST = "manual_blacklist"
    MANUAL_WHITELIST = "manual_whitelist"


@dataclass(frozen=True, slots=True)
class SellerIdentity:
    """Stable source identity, using a source ID before a canonical profile URL."""

    platform: str
    platform_seller_id: str | None = None
    profile_url: str | None = None
    display_name: str | None = None

    @property
    def identity_key(self) -> str | None:
        if self.platform_seller_id and self.platform_seller_id.strip():
            return f"{self.platform}:id:{self.platform_seller_id.strip()}"
        canonical_url = canonical_profile_url(self.profile_url)
        return None if canonical_url is None else f"{self.platform}:profile:{canonical_url}"

    @property
    def normalized_name(self) -> str | None:
        return normalize_seller_name(self.display_name)


@dataclass(frozen=True, slots=True)
class SellerSignals:
    """Only observations actually supplied by an approved source are scored."""

    total_seen_listings: int = 0
    active_seen_listings: int = 0
    laptop_listing_count: int = 0
    other_listing_count: int = 0
    repeated_title_count: int = 0
    repeated_description_count: int = 0
    distinct_laptop_models: int = 0
    listings_last_30_days: int = 0
    commercial_indicators: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SellerIntelligencePolicy:
    """Configurable thresholds and weights, kept out of the scoring algorithm."""

    enabled: bool
    auto_ignore_enabled: bool
    likely_commercial_score_threshold: int
    auto_ignore_score_threshold: int
    auto_ignore_confidence_threshold: float
    minimum_observations: int
    active_listing_threshold: int
    laptop_listing_threshold: int
    repeated_content_threshold: int
    model_variety_threshold: int
    frequency_threshold: int
    active_listing_weight: int
    laptop_listing_weight: int
    repeated_content_weight: int
    model_variety_weight: int
    frequency_weight: int
    commercial_indicator_weight: int
    commercial_indicators: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SellerClassification:
    commercial_score: int
    commercial_confidence: float
    reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SellerDecision:
    eligibility: SellerEligibility
    classification: SellerClassification | None
    reason: str


def classify_seller(
    signals: SellerSignals, policy: SellerIntelligencePolicy
) -> SellerClassification:
    """Score multiple independent, explainable signals without a single-word verdict."""
    _validate_signals(signals)
    score = 0
    reasons: list[str] = []
    if signals.active_seen_listings >= policy.active_listing_threshold:
        score += policy.active_listing_weight
        reasons.append(f"{signals.active_seen_listings} active listings observed")
    if signals.laptop_listing_count >= policy.laptop_listing_threshold:
        score += policy.laptop_listing_weight
        reasons.append(f"{signals.laptop_listing_count} laptop listings observed")
    repeated_content = max(signals.repeated_title_count, signals.repeated_description_count)
    if repeated_content >= policy.repeated_content_threshold:
        score += policy.repeated_content_weight
        reasons.append(f"{repeated_content} repeated title or description patterns")
    if signals.distinct_laptop_models >= policy.model_variety_threshold:
        score += policy.model_variety_weight
        reasons.append(f"{signals.distinct_laptop_models} distinct laptop title patterns observed")
    if signals.listings_last_30_days >= policy.frequency_threshold:
        score += policy.frequency_weight
        reasons.append(f"{signals.listings_last_30_days} listings observed in the last 30 days")
    indicators = tuple(
        sorted(set(indicator.casefold() for indicator in signals.commercial_indicators))
    )
    if indicators:
        score += policy.commercial_indicator_weight
        reasons.append("commercial indicators: " + ", ".join(indicators))

    evidence_count = len(reasons)
    observation_factor = min(1.0, signals.total_seen_listings / policy.minimum_observations)
    confidence = min(1.0, (evidence_count / 3) * 0.7 + observation_factor * 0.3)
    return SellerClassification(min(100, score), confidence, tuple(reasons))


def decide_seller_eligibility(
    *,
    policy: SellerIntelligencePolicy,
    classification: SellerClassification | None,
    whitelisted: bool,
    blacklisted: bool,
) -> SellerDecision:
    """Apply the explicit precedence: whitelist, blacklist, automatic policy."""
    if whitelisted:
        return SellerDecision(SellerEligibility.ELIGIBLE, classification, "manual whitelist")
    if blacklisted:
        return SellerDecision(
            SellerEligibility.FILTERED_BLACKLIST, classification, "manual blacklist"
        )
    if classification is None or not policy.enabled:
        return SellerDecision(
            SellerEligibility.ELIGIBLE, classification, "seller classification unavailable"
        )
    if (
        policy.auto_ignore_enabled
        and classification.commercial_score >= policy.auto_ignore_score_threshold
        and classification.commercial_confidence >= policy.auto_ignore_confidence_threshold
    ):
        return SellerDecision(
            SellerEligibility.FILTERED_COMMERCIAL, classification, "automatic commercial policy"
        )
    return SellerDecision(SellerEligibility.ELIGIBLE, classification, "seller remains eligible")


def seller_type_for(classification: SellerClassification, policy: SellerIntelligencePolicy) -> str:
    """Return a UI label only; exclusion still requires the full policy decision."""
    if classification.commercial_score >= policy.auto_ignore_score_threshold:
        return "commercial"
    if classification.commercial_score >= policy.likely_commercial_score_threshold:
        return "likely_commercial"
    return "private"


def canonical_profile_url(value: str | None) -> str | None:
    if not value or not value.strip():
        return None
    parts = urlsplit(value.strip())
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        return None
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, "", ""))


def normalize_seller_name(value: str | None) -> str | None:
    if not value or not value.strip():
        return None
    return " ".join(value.casefold().split())


def _validate_signals(signals: SellerSignals) -> None:
    values = (
        signals.total_seen_listings,
        signals.active_seen_listings,
        signals.laptop_listing_count,
        signals.other_listing_count,
        signals.repeated_title_count,
        signals.repeated_description_count,
        signals.distinct_laptop_models,
        signals.listings_last_30_days,
    )
    if any(value < 0 for value in values):
        raise ValueError("Seller signals must not be negative")

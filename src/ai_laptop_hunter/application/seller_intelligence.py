"""Early seller gate that prevents ineligible listings reaching expensive processing."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ai_laptop_hunter.config.models import SellerIntelligenceSettings
from ai_laptop_hunter.domain.sellers import (
    SellerDecision,
    SellerEligibility,
    SellerIdentity,
    SellerIntelligencePolicy,
    SellerSignals,
    classify_seller,
    decide_seller_eligibility,
    seller_type_for,
)
from ai_laptop_hunter.infrastructure.repositories.sellers import SQLiteSellerRepository


@dataclass(frozen=True, slots=True)
class SellerListingInput:
    listing_id: str
    title: str
    description: str | None
    city_text: str | None
    identity: SellerIdentity | None
    is_laptop: bool = True


@dataclass(frozen=True, slots=True)
class SellerFilterMetrics:
    listings_discovered: int = 0
    listings_filtered_by_blacklist: int = 0
    listings_filtered_as_commercial: int = 0
    images_not_downloaded_due_to_filter: int = 0
    ocr_jobs_avoided: int = 0
    analysis_jobs_avoided: int = 0


class SellerIntelligenceService:
    """Persist seller evidence then decide eligibility before images/OCR/analyzer work."""

    def __init__(
        self, repository: SQLiteSellerRepository, policy: SellerIntelligencePolicy
    ) -> None:
        self._repository = repository
        self._policy = policy

    def evaluate(self, listing: SellerListingInput, observed_at: datetime) -> SellerDecision:
        if listing.identity is None or listing.identity.identity_key is None:
            return SellerDecision(
                SellerEligibility.UNKNOWN_SELLER, None, "no stable seller identity supplied"
            )
        initial = self._repository.observe(
            identity=listing.identity,
            listing_id=listing.listing_id,
            observed_at=observed_at,
            title=listing.title,
            description=listing.description,
            city_text=listing.city_text,
            is_laptop=listing.is_laptop,
            eligibility_status="eligible",
        )
        indicators = _commercial_indicators(listing, self._policy)
        classification = classify_seller(
            SellerSignals(
                total_seen_listings=initial.signals_total_seen_listings,
                active_seen_listings=initial.signals_active_seen_listings,
                laptop_listing_count=initial.signals_laptop_listing_count,
                other_listing_count=initial.signals_other_listing_count,
                repeated_title_count=initial.signals_repeated_title_count,
                repeated_description_count=initial.signals_repeated_description_count,
                distinct_laptop_models=initial.signals_distinct_laptop_models,
                listings_last_30_days=initial.signals_listings_last_30_days,
                commercial_indicators=indicators,
            ),
            self._policy,
        )
        self._repository.record_classification(
            initial.internal_id,
            classification,
            seller_type_for(classification, self._policy),
            observed_at,
        )
        decision = decide_seller_eligibility(
            policy=self._policy,
            classification=classification,
            whitelisted=initial.whitelisted,
            blacklisted=initial.blacklisted,
        )
        self._repository.record_decision(
            initial.internal_id, listing.listing_id, decision.eligibility.value, decision.reason
        )
        return decision


def policy_from_settings(settings: SellerIntelligenceSettings) -> SellerIntelligencePolicy:
    """Create the domain policy from the single versioned configuration source."""
    return SellerIntelligencePolicy(
        enabled=settings.enabled,
        auto_ignore_enabled=settings.auto_ignore_enabled,
        likely_commercial_score_threshold=settings.likely_commercial_score_threshold,
        auto_ignore_score_threshold=settings.auto_ignore_score_threshold,
        auto_ignore_confidence_threshold=settings.auto_ignore_confidence_threshold,
        minimum_observations=settings.minimum_observations,
        active_listing_threshold=settings.active_listing_threshold,
        laptop_listing_threshold=settings.laptop_listing_threshold,
        repeated_content_threshold=settings.repeated_content_threshold,
        model_variety_threshold=settings.model_variety_threshold,
        frequency_threshold=settings.frequency_threshold,
        active_listing_weight=settings.active_listing_weight,
        laptop_listing_weight=settings.laptop_listing_weight,
        repeated_content_weight=settings.repeated_content_weight,
        model_variety_weight=settings.model_variety_weight,
        frequency_weight=settings.frequency_weight,
        commercial_indicator_weight=settings.commercial_indicator_weight,
        commercial_indicators=settings.commercial_indicators,
    )


def _commercial_indicators(
    listing: SellerListingInput, policy: SellerIntelligencePolicy
) -> tuple[str, ...]:
    source = " ".join(
        value
        for value in (
            listing.identity.display_name if listing.identity else None,
            listing.title,
            listing.description,
        )
        if value
    ).casefold()
    return tuple(
        indicator for indicator in policy.commercial_indicators if indicator.casefold() in source
    )

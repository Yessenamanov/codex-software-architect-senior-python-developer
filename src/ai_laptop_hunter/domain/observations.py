"""Immutable input to listing-ingestion use cases."""

from dataclasses import dataclass
from datetime import datetime

from ai_laptop_hunter.domain.sellers import SellerEligibility


@dataclass(frozen=True, slots=True)
class ListingObservation:
    """A source listing as observed at one precise point in time."""

    listing_id: str
    source_url: str
    title: str
    description: str | None
    price_minor: int | None
    currency_code: str | None
    location_text: str | None
    published_at_text: str | None
    photo_urls: tuple[str, ...]
    observed_at: datetime
    eligibility_status: SellerEligibility = SellerEligibility.ELIGIBLE
    eligibility_reason: str | None = None


@dataclass(frozen=True, slots=True)
class ObservationResult:
    """Durable outcome of one listing observation."""

    listing_id: str
    is_new_listing: bool
    created_snapshot: bool
    price_changed: bool
    snapshot_id: int

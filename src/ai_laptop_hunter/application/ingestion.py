"""Use case that converts extracted OLX data into durable observations."""

from __future__ import annotations

from datetime import datetime

from ai_laptop_hunter.domain.errors import SourceContractError
from ai_laptop_hunter.domain.listings import ListingDetails, ListingSummary
from ai_laptop_hunter.domain.money import parse_olx_kzt_price
from ai_laptop_hunter.domain.observations import ListingObservation, ObservationResult
from ai_laptop_hunter.domain.sellers import SellerEligibility
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository


class IngestOlxListing:
    """Persist one listing only when its summary and detail source identities agree."""

    def __init__(self, repository: SQLiteListingRepository) -> None:
        self._repository = repository

    def execute(
        self,
        summary: ListingSummary,
        details: ListingDetails,
        observed_at: datetime,
    ) -> ObservationResult:
        """Validate, normalize, and persist one OLX listing observation."""
        self._validate_source_identity(summary, details)
        price = parse_olx_kzt_price(details.price_text)
        observation = ListingObservation(
            listing_id=details.source_id,
            source_url=details.source_url,
            title=details.title,
            description=details.description,
            price_minor=None if price is None else price.minor_amount,
            currency_code=None if price is None else price.currency_code,
            location_text=summary.location_date_text,
            published_at_text=details.published_at_text,
            photo_urls=details.photo_urls,
            observed_at=observed_at,
            eligibility_status=SellerEligibility.UNKNOWN_SELLER,
            eligibility_reason="source supplied no stable seller identity",
        )
        return self._repository.record_observation(observation)

    @staticmethod
    def _validate_source_identity(summary: ListingSummary, details: ListingDetails) -> None:
        # The OLX title slug in a canonical URL can change or redirect while the
        # listing ID stays stable. Both URLs have already passed the collector's
        # strict OLX-origin/canonical-path validation, so the stable source ID is
        # the identity boundary; exact URL equality would reject a legitimate
        # redirect of the same listing and tear down an otherwise valid run.
        if summary.source_id != details.source_id:
            raise SourceContractError("OLX summary and detail pages identify different listings")

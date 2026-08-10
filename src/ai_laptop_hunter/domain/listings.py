"""Source-neutral listing data used by ingestion use cases."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ListingSummary:
    source_id: str
    source_url: str
    title: str
    price_text: str | None
    location_date_text: str | None
    image_url: str | None


@dataclass(frozen=True, slots=True)
class ListingDetails:
    source_id: str
    source_url: str
    title: str
    price_text: str | None
    description: str | None
    published_at_text: str | None
    photo_urls: tuple[str, ...]

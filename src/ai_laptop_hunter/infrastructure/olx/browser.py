"""Playwright adapter for approved, manual OLX.kz collection runs."""

from __future__ import annotations

from typing import Any, Protocol
from urllib.parse import urljoin, urlparse

from ai_laptop_hunter.config.models import OlxSettings
from ai_laptop_hunter.domain.errors import SourceContractError
from ai_laptop_hunter.domain.listings import ListingDetails, ListingSummary


class BrowserLocator(Protocol):
    @property
    def first(self) -> BrowserLocator: ...

    async def wait_for(self) -> None: ...

    async def evaluate_all(self, expression: str, arg: Any = None) -> Any: ...


class BrowserPage(Protocol):
    """Only the browser operations consumed by this optional adapter."""

    async def goto(self, url: str, *, wait_until: str) -> object: ...

    def locator(self, selector: str) -> BrowserLocator: ...

    async def evaluate(self, expression: str, arg: Any = None) -> Any: ...


class OlxBrowserSource:
    """Extract source records using selectors verified against real OLX.kz pages."""

    def __init__(self, settings: OlxSettings) -> None:
        self._settings = settings

    async def collect_category(self, page: BrowserPage) -> list[ListingSummary]:
        """Read the configured laptop category through a caller-managed browser page."""
        await page.goto(self._category_url(), wait_until="domcontentloaded")
        await page.locator(self._settings.card_selector).first.wait_for()
        records = await page.locator(self._settings.card_selector).evaluate_all(
            self._category_extraction_script(), self._category_selectors()
        )
        return [self._summary_from_record(record) for record in records]

    async def collect_listing(self, page: BrowserPage, listing_url: str) -> ListingDetails:
        """Read one public listing page and preserve only source-provided fields."""
        self._validate_listing_url(listing_url)
        await page.goto(listing_url, wait_until="domcontentloaded")
        await page.locator(self._settings.listing_title_selector).wait_for()
        record = await page.evaluate(self._detail_extraction_script(), self._detail_selectors())
        return self._details_from_record(record, listing_url)

    def _category_url(self) -> str:
        return urljoin(f"{self._settings.base_url}/", self._settings.laptop_category_path)

    def _validate_listing_url(self, listing_url: str) -> None:
        if urlparse(listing_url).netloc != urlparse(self._settings.base_url).netloc:
            raise SourceContractError("Listing URL belongs to an unexpected host")

    def _summary_from_record(self, record: dict[str, object]) -> ListingSummary:
        source_url = self._absolute_url(self._required_text(record, "listing_url"))
        return ListingSummary(
            source_id=extract_listing_id(source_url),
            source_url=source_url,
            title=self._required_text(record, "title"),
            price_text=self._optional_text(record, "price"),
            location_date_text=self._optional_text(record, "location_date"),
            image_url=self._optional_text(record, "image_url"),
        )

    def _details_from_record(self, record: dict[str, object], listing_url: str) -> ListingDetails:
        return ListingDetails(
            source_id=extract_listing_id(listing_url),
            source_url=listing_url,
            title=self._required_text(record, "title"),
            price_text=self._optional_text(record, "price"),
            description=self._optional_text(record, "description"),
            published_at_text=self._optional_text(record, "published_at"),
            photo_urls=tuple(
                self._absolute_url(url) for url in self._url_list(record, "photo_urls")
            ),
        )

    def _absolute_url(self, value: str) -> str:
        return urljoin(f"{self._settings.base_url}/", value)

    @staticmethod
    def _required_text(record: dict[str, object], key: str) -> str:
        value = OlxBrowserSource._optional_text(record, key)
        if value is None:
            raise SourceContractError(f"OLX page omitted required field: {key}")
        return value

    @staticmethod
    def _optional_text(record: dict[str, object], key: str) -> str | None:
        value = record.get(key)
        return value.strip() if isinstance(value, str) and value.strip() else None

    @staticmethod
    def _url_list(record: dict[str, object], key: str) -> list[str]:
        value = record.get(key)
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise SourceContractError(f"OLX page returned invalid field: {key}")
        return value

    @staticmethod
    def _category_extraction_script() -> str:
        return """(cards, selectors) => cards.map((card) => {
          const text = (selector) => card.querySelector(selector)?.textContent?.trim() || null;
          return {
            listing_url: card.querySelector(selectors.listingLink)?.getAttribute('href') || null,
            title: text(selectors.title),
            price: text(selectors.price),
            location_date: text(selectors.locationDate),
            image_url: card.querySelector('img')?.getAttribute('src') || null,
          };
        })"""

    def _category_selectors(self) -> dict[str, str]:
        return {
            "listingLink": self._settings.listing_link_selector,
            "title": self._settings.card_title_selector,
            "price": self._settings.card_price_selector,
            "locationDate": self._settings.card_location_date_selector,
        }

    @staticmethod
    def _detail_extraction_script() -> str:
        return """(selectors) => {
          const text = (selector) => document.querySelector(selector)?.textContent?.trim() || null;
          return {
            title: text(selectors.title),
            price: text(selectors.price),
            description: text(selectors.description),
            published_at: text(selectors.publishedAt),
            photo_urls: Array.from(document.querySelectorAll(selectors.photo))
              .map((image) => image.getAttribute('src')).filter(Boolean),
          };
        }"""

    def _detail_selectors(self) -> dict[str, str]:
        return {
            "title": self._settings.listing_title_selector,
            "price": self._settings.listing_price_selector,
            "description": self._settings.listing_description_selector,
            "publishedAt": self._settings.listing_published_at_selector,
            "photo": self._settings.listing_photo_selector,
        }


def extract_listing_id(listing_url: str) -> str:
    """Extract the verified OLX listing identifier from a public listing URL."""
    filename = urlparse(listing_url).path.rsplit("/", maxsplit=1)[-1]
    marker = "-ID"
    if marker not in filename or not filename.endswith(".html"):
        raise SourceContractError("Listing URL does not contain an OLX listing identifier")
    identifier = filename.rsplit(marker, maxsplit=1)[-1].removesuffix(".html")
    if not identifier:
        raise SourceContractError("Listing URL contains an empty OLX listing identifier")
    return identifier

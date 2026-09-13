"""Desktop-side state and ingestion for one bounded Chrome collection run."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import uuid4

from ai_laptop_hunter.application.ingestion import IngestOlxListing
from ai_laptop_hunter.domain.errors import SourceContractError
from ai_laptop_hunter.domain.listings import ListingDetails, ListingSummary
from ai_laptop_hunter.domain.money import parse_olx_kzt_price
from ai_laptop_hunter.domain.observations import ObservationResult
from ai_laptop_hunter.infrastructure.collector.protocol import (
    PROTOCOL_VERSION,
    CancelRunMessage,
    ClientMessage,
    ListingAcceptedMessage,
    ListingDetailMessage,
    ListingDispositionMessage,
    ListingSummaryMessage,
    RunCancelledMessage,
    RunCompletedMessage,
    RunFailedMessage,
    RunProgressMessage,
    RunRequestedMessage,
    RunStartedMessage,
    SearchDefinition,
    ServerMessage,
)
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository

RunState = Literal["idle", "requested", "running", "completed", "failed", "cancelled"]


@dataclass(frozen=True, slots=True)
class CollectorRunSnapshot:
    run_id: str | None
    state: RunState
    phase: str | None
    completed: int
    total: int
    error_code: str | None
    error_detail: str | None


class CollectorRunCoordinator:
    """Validate extension events and persist accepted details transactionally."""

    def __init__(
        self,
        repository: SQLiteListingRepository,
        ingestion: IngestOlxListing,
        observation_recorded: Callable[[ObservationResult], None] | None = None,
        *,
        allowed_cities: tuple[str, ...] = (),
        minimum_price: int | None = None,
        maximum_price: int | None = None,
    ) -> None:
        self._repository = repository
        self._ingestion = ingestion
        self._observation_recorded = observation_recorded
        self._allowed_cities = frozenset(_normalize_city(city) for city in allowed_cities)
        self._minimum_price = minimum_price
        self._maximum_price = maximum_price
        self._run_id: str | None = None
        self._state: RunState = "idle"
        self._phase: str | None = None
        self._completed = 0
        self._total = 0
        self._error_code: str | None = None
        self._error_detail: str | None = None
        self._max_detail_pages = 0
        self._summaries: dict[str, ListingSummary] = {}
        self._detail_requested: set[str] = set()
        self._detail_ingested: set[str] = set()

    def create_run_request(
        self,
        searches: tuple[SearchDefinition, ...],
        deadline: datetime,
        *,
        max_detail_pages: int,
        navigation_timeout_ms: int,
        minimum_delay_ms: int,
        run_id: str | None = None,
    ) -> RunRequestedMessage:
        if self._state in {"requested", "running"}:
            raise SourceContractError("A Chrome collection run is already active")
        if deadline.tzinfo is None:
            raise ValueError("Collection deadline must include a timezone")
        message = RunRequestedMessage(
            protocol_version=PROTOCOL_VERSION,
            request_id=_request_id(),
            run_id=run_id or uuid4().hex,
            searches=searches,
            deadline=deadline,
            max_detail_pages=max_detail_pages,
            navigation_timeout_ms=navigation_timeout_ms,
            minimum_delay_ms=minimum_delay_ms,
        )
        self._run_id = message.run_id
        self._state = "requested"
        self._phase = None
        self._completed = 0
        self._total = 0
        self._error_code = None
        self._error_detail = None
        self._max_detail_pages = message.max_detail_pages
        self._summaries.clear()
        self._detail_requested.clear()
        self._detail_ingested.clear()
        return message

    def create_cancel_request(self) -> CancelRunMessage:
        if self._run_id is None or self._state not in {"requested", "running"}:
            raise SourceContractError("No Chrome collection run is active")
        return CancelRunMessage(
            protocol_version=PROTOCOL_VERSION,
            request_id=_request_id(),
            run_id=self._run_id,
        )

    def handle(self, message: ClientMessage) -> ServerMessage | None:
        if isinstance(message, RunStartedMessage):
            if self._run_id != message.run_id or self._state != "requested":
                raise SourceContractError("Collector run start is out of sequence")
            self._state = "running"
            return None
        if isinstance(message, ListingSummaryMessage):
            return self._handle_summary(message)
        if isinstance(message, ListingDetailMessage):
            return self._handle_detail(message)
        if isinstance(message, RunProgressMessage):
            self._require_running(message.run_id)
            if message.completed > message.total:
                raise SourceContractError("Collector progress exceeds its declared total")
            self._phase = message.phase
            self._completed = message.completed
            self._total = message.total
            return None
        if isinstance(message, RunCompletedMessage):
            self._require_running(message.run_id)
            if message.discovered_count != len(self._summaries):
                raise SourceContractError(
                    "Collector completion discovery count does not match summaries"
                )
            if message.detail_count != len(self._detail_ingested):
                raise SourceContractError(
                    "Collector completion detail count does not match ingestion"
                )
            self._state = "completed"
            return None
        if isinstance(message, RunFailedMessage):
            self._require_active_run(message.run_id)
            self._state = "failed"
            self._error_code = message.error_code
            self._error_detail = message.detail
            return None
        if isinstance(message, RunCancelledMessage):
            self._require_active_run(message.run_id)
            self._state = "cancelled"
            return None
        raise SourceContractError("Message is not valid in the collection-run coordinator")

    def snapshot(self) -> CollectorRunSnapshot:
        return CollectorRunSnapshot(
            run_id=self._run_id,
            state=self._state,
            phase=self._phase,
            completed=self._completed,
            total=self._total,
            error_code=self._error_code,
            error_detail=self._error_detail,
        )

    def _handle_summary(self, message: ListingSummaryMessage) -> ListingDispositionMessage:
        self._require_running(message.run_id)
        summary = ListingSummary(
            source_id=message.listing.listing_id,
            source_url=message.listing.listing_url,
            title=message.listing.title,
            price_text=message.listing.price_text,
            location_date_text=message.listing.location_date_text,
            image_url=message.listing.preview_image_url,
        )
        existing_summary = self._summaries.get(summary.source_id)
        if existing_summary is not None and existing_summary != summary:
            raise SourceContractError("Collector sent conflicting summaries for one listing")
        if existing_summary is None:
            self._summaries[summary.source_id] = summary
        needs_detail = (
            self._city_allowed(summary.location_date_text)
            and self._price_allowed(summary.price_text)
            and self._summary_changed(summary)
        )
        if summary.source_id in self._detail_requested:
            needs_detail = False
        elif needs_detail and len(self._detail_requested) < self._max_detail_pages:
            self._detail_requested.add(summary.source_id)
        elif needs_detail:
            needs_detail = False
        return ListingDispositionMessage(
            protocol_version=PROTOCOL_VERSION,
            request_id=_request_id(),
            run_id=message.run_id,
            reply_to=message.request_id,
            listing_id=summary.source_id,
            needs_detail=needs_detail,
        )

    def _handle_detail(self, message: ListingDetailMessage) -> ListingAcceptedMessage:
        self._require_running(message.run_id)
        listing = message.listing
        summary = self._summaries.get(listing.listing_id)
        if summary is None or listing.listing_id not in self._detail_requested:
            raise SourceContractError("Collector sent unrequested listing details")
        if listing.listing_id in self._detail_ingested:
            raise SourceContractError("Collector repeated listing details in one run")
        if message.observed_at.tzinfo is None:
            raise SourceContractError("Collector observation timestamp has no timezone")
        result = self._ingestion.execute(
            summary,
            ListingDetails(
                source_id=listing.listing_id,
                source_url=listing.listing_url,
                title=listing.title,
                price_text=listing.price_text,
                description=listing.description,
                published_at_text=listing.published_at_text,
                photo_urls=listing.photo_urls,
            ),
            message.observed_at,
        )
        if result.created_snapshot and self._observation_recorded is not None:
            self._observation_recorded(result)
        self._detail_ingested.add(listing.listing_id)
        return ListingAcceptedMessage(
            protocol_version=PROTOCOL_VERSION,
            request_id=_request_id(),
            run_id=message.run_id,
            reply_to=message.request_id,
            listing_id=listing.listing_id,
            is_new_listing=result.is_new_listing,
            created_snapshot=result.created_snapshot,
            price_changed=result.price_changed,
        )

    def _city_allowed(self, location_text: str | None) -> bool:
        if not self._allowed_cities:
            return True
        return _normalize_city(location_text) in self._allowed_cities

    def _price_allowed(self, price_text: str | None) -> bool:
        parsed = parse_olx_kzt_price(price_text)
        if parsed is None:
            return True
        return not (
            (self._minimum_price is not None and parsed.minor_amount < self._minimum_price)
            or (self._maximum_price is not None and parsed.minor_amount > self._maximum_price)
        )

    def _summary_changed(self, summary: ListingSummary) -> bool:
        stored = self._repository.find_collection_fingerprint(summary.source_id)
        if stored is None:
            return True
        parsed_price = parse_olx_kzt_price(summary.price_text)
        price_minor = None if parsed_price is None else parsed_price.minor_amount
        return (
            stored.source_url != summary.source_url
            or stored.title != summary.title
            or stored.current_price_minor != price_minor
            or stored.location_text != summary.location_date_text
        )

    def _require_active_run(self, run_id: str) -> None:
        if self._run_id != run_id or self._state not in {"requested", "running"}:
            raise SourceContractError("Collector message does not match the active run")

    def _require_running(self, run_id: str) -> None:
        self._require_active_run(run_id)
        if self._state != "running":
            raise SourceContractError("Collector run has not started")


def _request_id() -> str:
    return uuid4().hex


def _normalize_city(location_text: str | None) -> str:
    if not location_text:
        return ""
    city = location_text.split(" - ", 1)[0].split(",", 1)[0]
    return " ".join(city.casefold().split())

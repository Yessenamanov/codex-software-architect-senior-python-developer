"""Desktop-side state and ingestion for one bounded Chrome collection run."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from ai_laptop_hunter.application.ingestion import IngestOlxListing
from ai_laptop_hunter.application.market_summary import ObserveMarketSummary
from ai_laptop_hunter.application.summary_detail_plan import PlanSummaryDetails
from ai_laptop_hunter.domain.errors import SourceContractError
from ai_laptop_hunter.domain.geography import normalize_city
from ai_laptop_hunter.domain.listings import ListingDetails, ListingSummary
from ai_laptop_hunter.domain.money import parse_olx_kzt_price
from ai_laptop_hunter.domain.observations import ObservationResult
from ai_laptop_hunter.infrastructure.collector.protocol import (
    PROTOCOL_VERSION,
    CancelRunMessage,
    ClientMessage,
    DetailPlanMessage,
    ListingAcceptedMessage,
    ListingDetailMessage,
    ListingSummaryMessage,
    RunCancelledMessage,
    RunCompletedMessage,
    RunFailedMessage,
    RunProgressMessage,
    RunRequestedMessage,
    RunStartedMessage,
    SearchDefinition,
    ServerMessage,
    SummaryAckMessage,
    SummaryPhaseCompleteMessage,
)
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository

RunState = Literal["idle", "requested", "summary", "detail", "completed", "failed", "cancelled"]
ExhaustionReason = Literal["target_reached", "results_exhausted", "request_budget_exhausted"]
_MAX_RECENT_RUN_IDS = 8


@dataclass(frozen=True, slots=True)
class CollectorRunSnapshot:
    run_id: str | None
    state: RunState
    phase: str | None
    completed: int
    total: int
    exhaustion_reason: ExhaustionReason | None
    error_code: str | None
    error_detail: str | None
    detail_count: int = 0
    planned_count: int = 0
    processed_count: int = 0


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
        market_observer: ObserveMarketSummary | None = None,
        summary_planner: PlanSummaryDetails | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repository = repository
        self._ingestion = ingestion
        self._observation_recorded = observation_recorded
        self._allowed_cities = frozenset(normalize_city(city) for city in allowed_cities)
        self._minimum_price = minimum_price
        self._maximum_price = maximum_price
        self._market_observer = market_observer
        self._summary_planner = summary_planner
        self._clock = clock or (lambda: datetime.now(UTC))
        self._search_bounds: dict[str, tuple[int | None, int | None, bool]] = {}
        self._run_id: str | None = None
        self._recent_run_ids: deque[str] = deque(maxlen=_MAX_RECENT_RUN_IDS)
        self._state: RunState = "idle"
        self._phase: str | None = None
        self._completed = 0
        self._total = 0
        self._exhaustion_reason: ExhaustionReason | None = None
        self._error_code: str | None = None
        self._error_detail: str | None = None
        self._target_count = 0
        self._summaries: dict[str, ListingSummary] = {}
        self._eligible_ids: list[str] = []
        self._detail_plan: tuple[str, ...] | None = None
        self._detail_plan_position = 0
        self._detail_ingested: set[str] = set()
        self._processed_ids: set[str] = set()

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
        """Create a run request with a fixed maximum detail navigation budget."""
        if self._state in {"requested", "summary", "detail"}:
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
        if self._run_id is not None and self._run_id != message.run_id:
            self._recent_run_ids.append(self._run_id)
        self._run_id = message.run_id
        self._state = "requested"
        self._phase = None
        self._completed = 0
        self._total = message.max_detail_pages
        self._exhaustion_reason = None
        self._error_code = None
        self._error_detail = None
        self._target_count = message.max_detail_pages
        self._search_bounds = {search.search_id: _price_bounds(search.url) for search in searches}
        self._summaries.clear()
        self._eligible_ids.clear()
        self._detail_plan = None
        self._detail_plan_position = 0
        self._detail_ingested.clear()
        self._processed_ids.clear()
        return message

    def update_filters(
        self,
        *,
        allowed_cities: tuple[str, ...],
        minimum_price: int | None,
        maximum_price: int | None,
    ) -> None:
        """Apply persisted search filters before the next run without replacing state."""
        if self._state in {"requested", "summary", "detail"}:
            raise SourceContractError("Cannot change collector filters during an active run")
        self._allowed_cities = frozenset(normalize_city(city) for city in allowed_cities)
        self._minimum_price = minimum_price
        self._maximum_price = maximum_price

    def create_cancel_request(self) -> CancelRunMessage:
        if self._run_id is None or self._state not in {"requested", "summary", "detail"}:
            raise SourceContractError("No Chrome collection run is active")
        return CancelRunMessage(
            protocol_version=PROTOCOL_VERSION,
            request_id=_request_id(),
            run_id=self._run_id,
        )

    def abort_active(self, error_code: str, detail: str) -> CollectorRunSnapshot:
        """Move an interrupted local run to a terminal state without waiting for Chrome."""
        if self._state in {"requested", "summary", "detail"}:
            self._state = "failed"
            self._error_code = error_code
            self._error_detail = detail[:512] or "Collection failed"
        return self.snapshot()

    def cancel_active(self) -> CollectorRunSnapshot:
        """Locally terminate an active run when its transport can no longer acknowledge cancel."""
        if self._state in {"requested", "summary", "detail"}:
            self._state = "cancelled"
        return self.snapshot()

    def handle(self, message: ClientMessage) -> ServerMessage | None:
        message_run_id = getattr(message, "run_id", None)
        if (
            isinstance(message_run_id, str)
            and self._run_id is not None
            and message_run_id != self._run_id
        ):
            if message_run_id in self._recent_run_ids:
                return None
            raise SourceContractError("Collector message does not match the active run")
        if (
            isinstance(message_run_id, str)
            and message_run_id == self._run_id
            and self._state in {"completed", "failed", "cancelled"}
        ):
            return None
        if isinstance(message, RunStartedMessage):
            if self._run_id != message.run_id or self._state != "requested":
                raise SourceContractError("Collector run start is out of sequence")
            self._state = "summary"
            self._phase = "summary"
            return None
        if isinstance(message, ListingSummaryMessage):
            return self._handle_summary(message)
        if isinstance(message, SummaryPhaseCompleteMessage):
            self._require_state(message.run_id, "summary")
            if message.discovered_count != len(self._summaries):
                raise SourceContractError("Summary phase discovery count does not match summaries")
            self._detail_plan = (
                tuple(self._eligible_ids[: self._target_count])
                if self._summary_planner is None
                else self._summary_planner.execute(
                    tuple(self._summaries[listing_id] for listing_id in self._eligible_ids),
                    max_detail_pages=self._target_count,
                    as_of=self._clock(),
                )
            )
            self._state = "detail"
            self._phase = "detail"
            return DetailPlanMessage(
                protocol_version=PROTOCOL_VERSION,
                request_id=_request_id(),
                run_id=message.run_id,
                reply_to=message.request_id,
                listing_ids=self._detail_plan,
                detail_budget=self._target_count,
            )
        if isinstance(message, ListingDetailMessage):
            return self._handle_detail(message)
        if isinstance(message, RunProgressMessage):
            self._require_active_run(message.run_id)
            expected_phase = "summary" if self._state == "summary" else "detail"
            if message.phase not in {expected_phase, "ingestion"} or (
                message.phase == "ingestion" and self._state != "detail"
            ):
                raise SourceContractError("Collector progress phase is out of sequence")
            if (
                message.detail_budget != self._target_count
                or message.discovered_count != len(self._summaries)
                or message.planned_count != len(self._detail_plan or ())
                or message.detail_count != len(self._detail_ingested)
                or message.processed_count != len(self._processed_ids)
            ):
                raise SourceContractError("Collector progress counters do not match the run")
            self._phase = message.phase
            self._completed = message.processed_count
            return None
        if isinstance(message, RunCompletedMessage):
            self._require_state(message.run_id, "detail")
            if message.discovered_count != len(self._summaries):
                raise SourceContractError(
                    "Collector completion discovery count does not match summaries"
                )
            if message.detail_count != len(self._detail_ingested):
                raise SourceContractError(
                    "Collector completion detail count does not match ingestion"
                )
            if message.planned_count != len(self._detail_plan or ()):
                raise SourceContractError("Collector completion plan count does not match the run")
            if message.detail_budget != self._target_count:
                raise SourceContractError("Collector completion budget does not match the run")
            if message.processed_count != len(self._processed_ids):
                raise SourceContractError("Collector completion count does not match accepted work")
            if (
                message.exhaustion_reason == "target_reached"
                and (
                    message.planned_count != self._target_count
                    or message.detail_count != message.planned_count
                )
            ):
                raise SourceContractError("Collector reported plan completed before all details")
            if (
                message.detail_count > message.planned_count
                or message.planned_count > self._target_count
            ):
                raise SourceContractError("Collector exceeded the detail plan")
            self._completed = message.processed_count
            self._total = self._target_count
            self._exhaustion_reason = message.exhaustion_reason
            self._state = "completed"
            return None
        if isinstance(message, RunFailedMessage):
            if self._run_id == message.run_id and self._state == "failed":
                return None
            self._require_active_run(message.run_id)
            self._state = "failed"
            self._error_code = message.error_code
            self._error_detail = message.detail
            return None
        if isinstance(message, RunCancelledMessage):
            if self._run_id == message.run_id and self._state == "cancelled":
                return None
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
            exhaustion_reason=self._exhaustion_reason,
            error_code=self._error_code,
            error_detail=self._error_detail,
            detail_count=len(self._detail_ingested),
            planned_count=len(self._detail_plan or ()),
            processed_count=len(self._processed_ids),
        )

    def _handle_summary(self, message: ListingSummaryMessage) -> SummaryAckMessage:
        self._require_state(message.run_id, "summary")
        if message.search_id not in self._search_bounds:
            raise SourceContractError("Collector summary has an unknown search ID")
        summary = ListingSummary(
            source_id=message.listing.listing_id,
            source_url=message.listing.listing_url,
            title=message.listing.title,
            price_text=message.listing.price_text,
            location_date_text=message.listing.location_date_text,
            image_url=message.listing.preview_image_url,
        )
        existing_summary = self._summaries.get(summary.source_id)
        if existing_summary is not None:
            if existing_summary.source_url != summary.source_url:
                raise SourceContractError("One listing ID was associated with multiple URLs")
        else:
            if self._market_observer is not None and self._city_allowed(
                summary.location_date_text
            ):
                minimum, maximum, known = self._search_bounds.get(
                    message.search_id, (None, None, False)
                )
                self._market_observer.execute(
                    summary,
                    observed_at=self._clock(),
                    run_id=message.run_id,
                    source_parser_version=message.parser_contract_version,
                    search_minimum_price_minor=minimum,
                    search_maximum_price_minor=maximum,
                    search_bounds_known=known,
                )
            self._summaries[summary.source_id] = summary
            eligible = (
                self._city_allowed(summary.location_date_text)
                and self._price_allowed(summary.price_text)
                and self._summary_changed(summary)
            )
            if eligible:
                self._eligible_ids.append(summary.source_id)
        return SummaryAckMessage(
            protocol_version=PROTOCOL_VERSION,
            request_id=_request_id(),
            run_id=message.run_id,
            reply_to=message.request_id,
            listing_id=summary.source_id,
        )

    def _handle_detail(self, message: ListingDetailMessage) -> ListingAcceptedMessage:
        self._require_state(message.run_id, "detail")
        listing = message.listing
        summary = self._summaries.get(listing.listing_id)
        if (
            summary is None
            or self._detail_plan is None
            or listing.listing_id not in self._detail_plan
        ):
            raise SourceContractError("Collector sent unrequested listing details")
        if listing.listing_id in self._detail_ingested:
            raise SourceContractError("Collector repeated listing details in one run")
        if (
            self._detail_plan_position >= len(self._detail_plan)
            or listing.listing_id != self._detail_plan[self._detail_plan_position]
        ):
            raise SourceContractError("Collector sent listing details out of order")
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
        self._detail_plan_position += 1
        counts_toward_limit = (
            result.created_snapshot
            and listing.listing_id not in self._processed_ids
            and len(self._processed_ids) < self._target_count
        )
        if counts_toward_limit:
            self._processed_ids.add(listing.listing_id)
        return ListingAcceptedMessage(
            protocol_version=PROTOCOL_VERSION,
            request_id=_request_id(),
            run_id=message.run_id,
            reply_to=message.request_id,
            listing_id=listing.listing_id,
            is_new_listing=result.is_new_listing,
            created_snapshot=result.created_snapshot,
            price_changed=result.price_changed,
            counts_toward_limit=counts_toward_limit,
        )

    def _city_allowed(self, location_text: str | None) -> bool:
        if not self._allowed_cities:
            return True
        return normalize_city(location_text) in self._allowed_cities

    def _price_allowed(self, price_text: str | None) -> bool:
        parsed = parse_olx_kzt_price(price_text)
        if parsed is None:
            return self._minimum_price is None and self._maximum_price is None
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
            or normalize_city(stored.location_text) != normalize_city(summary.location_date_text)
        )

    def _require_active_run(self, run_id: str) -> None:
        if self._run_id != run_id or self._state not in {"requested", "summary", "detail"}:
            raise SourceContractError("Collector message does not match the active run")

    def _require_state(self, run_id: str, state: RunState) -> None:
        self._require_active_run(run_id)
        if self._state != state:
            raise SourceContractError("Collector message is out of sequence")


def _request_id() -> str:
    return uuid4().hex


def _price_bounds(url: str) -> tuple[int | None, int | None, bool]:
    query = parse_qs(urlsplit(url).query, keep_blank_values=True)
    bounds: list[int | None] = []
    for key in ("search[filter_float_price:from]", "search[filter_float_price:to]"):
        values = query.get(key)
        if values is None:
            bounds.append(None)
        elif len(values) == 1 and values[0].isdecimal():
            bounds.append(int(values[0]))
        else:
            return None, None, False
    return bounds[0], bounds[1], True

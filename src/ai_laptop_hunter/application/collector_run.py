"""Desktop-side state and ingestion for one bounded Chrome collection run."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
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
    DetailAttemptStartedMessage,
    DetailPlanMessage,
    DetailSkippedAckMessage,
    DetailSkippedMessage,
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
    SearchPageCompleteMessage,
    SearchPageVerifiedMessage,
    SellerScopeMismatchMessage,
    ServerMessage,
    SummaryAckMessage,
    SummaryPhaseCompleteMessage,
)
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository

RunState = Literal["idle", "requested", "summary", "detail", "completed", "failed", "cancelled"]
ExhaustionReason = Literal[
    "target_reached", "results_exhausted", "request_budget_exhausted", "time_budget_reached"
]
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
    search_pages_scanned: int = 0
    summaries_discovered: int = 0
    candidate_count: int = 0
    detail_attempt_count: int = 0
    detail_accepted_count: int = 0
    detail_skipped_count: int = 0
    target_processed_count: int = 0
    next_backfill_page: int = 2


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
        self._skipped_ids: set[str] = set()
        self._stale_ids: list[str] = []
        self._pages: list[int] = []
        self._active_page: int | None = None
        self._page_by_listing: dict[str, int] = {}
        self._search_urls: dict[str, str] = {}
        self._max_attempts = 0
        self._max_pages = 0
        self._backfill_start = 2
        self._historical_exhausted = False
        self._detail_attempt_count = 0
        self._pending_attempts = 0

    def create_run_request(
        self,
        searches: tuple[SearchDefinition, ...],
        deadline: datetime,
        *,
        max_detail_pages: int,
        navigation_timeout_ms: int,
        minimum_delay_ms: int,
        run_id: str | None = None,
        backfill_start_page: int = 2,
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
            target_processed_count=max_detail_pages,
            max_detail_attempts=2 * max_detail_pages + 2,
            max_search_pages=min(12, max(3, (max_detail_pages + 9) // 10 + 2)),
            backfill_start_page=backfill_start_page,
            navigation_timeout_ms=navigation_timeout_ms,
            inter_detail_delay_ms=minimum_delay_ms,
        )
        if self._run_id is not None and self._run_id != message.run_id:
            self._recent_run_ids.append(self._run_id)
        self._run_id = message.run_id
        self._state = "requested"
        self._phase = None
        self._completed = 0
        self._total = message.target_processed_count
        self._exhaustion_reason = None
        self._error_code = None
        self._error_detail = None
        self._target_count = message.target_processed_count
        self._max_attempts = message.max_detail_attempts
        self._max_pages = message.max_search_pages
        self._backfill_start = message.backfill_start_page
        self._search_urls = {search.search_id: search.url for search in searches}
        self._pages.clear()
        self._detail_attempt_count = 0
        self._pending_attempts = 0
        self._historical_exhausted = False
        self._active_page = None
        self._page_by_listing.clear()
        self._stale_ids.clear()
        self._skipped_ids.clear()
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
        if isinstance(message, SearchPageVerifiedMessage):
            self._verify_page(message)
            return None
        if isinstance(message, SearchPageCompleteMessage):
            self._require_state(message.run_id, "summary")
            if message.page_number != self._active_page or message.discovered_count != len(
                self._summaries
            ):
                raise SourceContractError("Search page completion does not match accepted work")
            self._pages.append(message.page_number)
            if message.page_number > 1 and not message.has_next_page:
                self._historical_exhausted = True
            self._active_page = None
            return None
        if isinstance(message, SummaryPhaseCompleteMessage):
            self._require_state(message.run_id, "summary")
            if message.discovered_count != len(self._summaries):
                raise SourceContractError("Summary phase discovery count does not match summaries")
            if self._active_page is not None:
                raise SourceContractError("Search page is not complete")
            self._detail_plan = (
                tuple(self._eligible_ids[: self._max_attempts - 2])
                if self._summary_planner is None
                else self._summary_planner.execute(
                    tuple(self._summaries[listing_id] for listing_id in self._eligible_ids),
                    max_detail_pages=self._max_attempts - 2,
                    as_of=self._clock(),
                )
            )
            self._detail_plan += tuple(self._stale_ids[:2])
            self._state = "detail"
            self._phase = "detail"
            return DetailPlanMessage(
                protocol_version=PROTOCOL_VERSION,
                request_id=_request_id(),
                run_id=message.run_id,
                reply_to=message.request_id,
                listing_ids=self._detail_plan,
                target_processed_count=self._target_count,
                max_detail_attempts=self._max_attempts,
            )
        if isinstance(message, ListingDetailMessage):
            return self._handle_detail(message)
        if isinstance(message, DetailSkippedMessage):
            return self._handle_skip(message)
        if isinstance(message, DetailAttemptStartedMessage):
            self._require_state(message.run_id, "detail")
            if (
                self._detail_plan is None
                or self._detail_plan_position >= len(self._detail_plan)
                or self._detail_plan[self._detail_plan_position] != message.listing_id
                or message.attempt_number != self._pending_attempts + 1
                or self._detail_attempt_count >= self._max_attempts
                or len(self._processed_ids) >= self._target_count
            ):
                raise SourceContractError("Invalid or out-of-order detail attempt")
            self._pending_attempts += 1
            self._detail_attempt_count += 1
            return None
        if isinstance(message, SellerScopeMismatchMessage):
            self._require_state(message.run_id, "detail")
            if (
                self._detail_plan is None
                or self._detail_plan_position >= len(self._detail_plan)
                or self._detail_plan[self._detail_plan_position] != message.listing_id
                or self._pending_attempts == 0
            ):
                raise SourceContractError("Seller mismatch does not match the ordered detail")
            if self._market_observer is not None:
                self._market_observer.invalidate_private_scope(message.listing_id)
            self._state = "failed"
            self._error_code = "seller_scope_mismatch"
            self._error_detail = "OLX вернул бизнес-продавца в выдаче Частные — сбор остановлен"
            return None
        if isinstance(message, RunProgressMessage):
            self._require_active_run(message.run_id)
            expected_phase = "summary" if self._state == "summary" else "detail"
            if message.phase not in {expected_phase, "ingestion"} or (
                message.phase == "ingestion" and self._state != "detail"
            ):
                raise SourceContractError("Collector progress phase is out of sequence")
            if not self._counters_match(message):
                raise SourceContractError("Collector progress counters do not match the run")
            self._phase = message.phase
            self._completed = message.processed_count
            return None
        if isinstance(message, RunCompletedMessage):
            self._require_active_run(message.run_id)
            if not self._counters_match(message):
                raise SourceContractError(
                    "Collector completion counters do not match accepted work"
                )
            if message.exhaustion_reason == "target_reached" and (
                message.processed_count < self._target_count
            ):
                raise SourceContractError(
                    "Collector reported target reached before processed target"
                )
            if message.exhaustion_reason != "time_budget_reached" and self._state != "detail":
                raise SourceContractError("Collector completed before detail phase")
            if message.exhaustion_reason == "results_exhausted" and (
                self._detail_plan_position != len(self._detail_plan or ())
            ):
                raise SourceContractError(
                    "Collector reported results exhausted before plan completed"
                )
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
            search_pages_scanned=len(self._pages),
            summaries_discovered=len(self._summaries),
            candidate_count=len(self._eligible_ids),
            detail_attempt_count=self._detail_attempt_count,
            detail_accepted_count=len(self._detail_ingested),
            detail_skipped_count=len(self._skipped_ids),
            target_processed_count=self._target_count,
            next_backfill_page=self._resume_page(),
        )

    def _handle_summary(self, message: ListingSummaryMessage) -> SummaryAckMessage:
        self._require_state(message.run_id, "summary")
        if message.search_id not in self._search_bounds:
            raise SourceContractError("Collector summary has an unknown search ID")
        if self._active_page is None:
            raise SourceContractError("OLX Частные не подтверждены для страницы выдачи")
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
            if self._market_observer is not None and self._city_allowed(summary.location_date_text):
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
                    source_scope="private_verified",
                )
            self._summaries[summary.source_id] = summary
            self._page_by_listing[summary.source_id] = self._active_page
            eligible = (
                self._city_allowed(summary.location_date_text)
                and self._price_allowed(summary.price_text)
                and self._summary_changed(summary)
            )
            if eligible:
                self._eligible_ids.append(summary.source_id)
            elif (
                self._city_allowed(summary.location_date_text)
                and self._price_allowed(summary.price_text)
                and self._repository.detail_refresh_due(
                    summary.source_id, self._clock() - timedelta(days=7)
                )
            ):
                self._stale_ids.append(summary.source_id)
        return SummaryAckMessage(
            protocol_version=PROTOCOL_VERSION,
            request_id=_request_id(),
            run_id=message.run_id,
            reply_to=message.request_id,
            listing_id=summary.source_id,
            candidate_count=len(self._eligible_ids),
        )

    def _handle_detail(self, message: ListingDetailMessage) -> ListingAcceptedMessage:
        self._require_state(message.run_id, "detail")
        listing = message.listing
        if message.navigation_attempt_count != self._pending_attempts:
            raise SourceContractError("Detail result does not match navigation attempts")
        if len(self._processed_ids) >= self._target_count:
            raise SourceContractError("Collector sent details after processed target")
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
        if listing.seller_account_type == "business":
            self.handle(
                SellerScopeMismatchMessage(
                    type="seller_scope_mismatch",
                    protocol_version=PROTOCOL_VERSION,
                    request_id=message.request_id,
                    run_id=message.run_id,
                    listing_id=listing.listing_id,
                )
            )
            raise SourceContractError("OLX вернул бизнес-продавца в выдаче Частные")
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
        if self._market_observer is not None:
            self._market_observer.reconcile_accepted_detail(
                listing.listing_id, message.run_id, listing.price_text
            )
        self._repository.set_seller_display_name(listing.listing_id, listing.seller_display_name)
        if result.created_snapshot and self._observation_recorded is not None:
            self._observation_recorded(result)
        self._detail_ingested.add(listing.listing_id)
        self._detail_plan_position += 1
        self._pending_attempts = 0
        counts_toward_limit = (
            result.created_snapshot
            and self._price_allowed(listing.price_text)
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

    def _verify_page(self, message: SearchPageVerifiedMessage) -> None:
        self._require_state(message.run_id, "summary")
        expected = self._search_urls.get(message.search_id)
        actual_url = urlsplit(message.page_url)
        expected_url = urlsplit(expected or "")
        actual_query = parse_qs(actual_url.query, keep_blank_values=True)
        actual_page = actual_query.pop("page", ["1"])
        expected_query = parse_qs(expected_url.query, keep_blank_values=True)
        expected_query.pop("page", None)
        next_page = 1 if not self._pages else self._backfill_start + len(self._pages) - 1
        if (
            expected is None
            or self._active_page is not None
            or len(self._pages) >= self._max_pages
            or message.page_number != next_page
            or actual_page != [str(message.page_number)]
            or actual_url.scheme != expected_url.scheme
            or actual_url.netloc != expected_url.netloc
            or actual_url.path != expected_url.path
            or actual_url.fragment
            or actual_query != expected_query
            or actual_query.get("search[private_business]") != ["private"]
        ):
            raise SourceContractError("OLX Частные или параметры страницы не подтверждены")
        self._active_page = message.page_number

    def _handle_skip(self, message: DetailSkippedMessage) -> DetailSkippedAckMessage:
        self._require_state(message.run_id, "detail")
        expected_reason = (
            "listing_removed"
            if message.result_code == "listing_removed"
            else "navigation_unavailable"
        )
        if (
            message.reason != expected_reason
            or self._detail_plan is None
            or self._detail_plan_position >= len(self._detail_plan)
            or self._detail_plan[self._detail_plan_position] != message.listing_id
            or len(self._processed_ids) >= self._target_count
            or message.navigation_attempt_count != self._pending_attempts
        ):
            raise SourceContractError("Invalid or out-of-order detail skip")
        self._skipped_ids.add(message.listing_id)
        self._detail_plan_position += 1
        self._pending_attempts = 0
        return DetailSkippedAckMessage(
            protocol_version=PROTOCOL_VERSION,
            request_id=_request_id(),
            run_id=message.run_id,
            reply_to=message.request_id,
            listing_id=message.listing_id,
        )

    def _counters_match(self, message: RunProgressMessage | RunCompletedMessage) -> bool:
        return (
            message.search_pages_scanned == len(self._pages)
            and message.summaries_discovered == len(self._summaries)
            and message.candidate_count == len(self._eligible_ids)
            and message.planned_count == len(self._detail_plan or ())
            and message.detail_attempt_count == self._detail_attempt_count
            and message.detail_accepted_count == len(self._detail_ingested)
            and message.detail_skipped_count == len(self._skipped_ids)
            and message.processed_count == len(self._processed_ids)
            and message.target_processed_count == self._target_count
        )

    def _resume_page(self) -> int:
        # Never advance past an unprocessed fresh candidate, including a reserve tail.
        # Explicit bounded skips resolve a slot; overlap/history wrap retries them.
        unfinished = [
            self._page_by_listing[item]
            for item in self._eligible_ids
            if item not in self._detail_ingested
            and item not in self._skipped_ids
            and self._page_by_listing[item] > 1
        ]
        if self._active_page is not None and self._active_page > 1:
            unfinished.append(self._active_page)
        if unfinished:
            return min(unfinished)
        if self._historical_exhausted:
            return 2
        historical = [page for page in self._pages if page > 1]
        return max(historical) + 1 if historical else self._backfill_start

    def complete_time_budget(self) -> CollectorRunSnapshot:
        """End a valid accepted prefix without discarding durable observations."""
        if self._state in {"requested", "summary", "detail"}:
            self._state = "completed"
            self._exhaustion_reason = "time_budget_reached"
            self._completed = len(self._processed_ids)
        return self.snapshot()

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

"""Offline end-to-end acceptance for the automated collection pipeline."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import CancelledError
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from sqlite3 import Connection
from tempfile import TemporaryDirectory

from ai_laptop_hunter.application.collector_run import CollectorRunCoordinator
from ai_laptop_hunter.application.ingestion import IngestOlxListing
from ai_laptop_hunter.domain.errors import PersistenceError, SourceContractError
from ai_laptop_hunter.infrastructure.collector.protocol import (
    PROTOCOL_VERSION,
    DetailAttemptStartedMessage,
    DetailPlanMessage,
    ListingAcceptedMessage,
    ListingDetailMessage,
    ListingDetailPayload,
    ListingSummaryMessage,
    ListingSummaryPayload,
    RunCompletedMessage,
    RunStartedMessage,
    SearchDefinition,
    SearchPageCompleteMessage,
    SearchPageVerifiedMessage,
    SummaryAckMessage,
    SummaryPhaseCompleteMessage,
)
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database

_OBSERVED_AT = datetime(2026, 9, 7, 9, 30, tzinfo=UTC)
_LISTING_ID = "fixture1"
_LISTING_URL = "https://www.olx.kz/d/obyavlenie/example-IDfixture1.html"
_TARGET_COUNT = 10


@dataclass(frozen=True, slots=True)
class AutomationAcceptanceReport:
    runs_completed: int
    listings: int
    snapshots: int
    price_changes: int


class OfflineAutomationAcceptanceService:
    """Exercise scheduling-facing ingestion semantics without network or user data."""

    def run(
        self,
        *,
        unchanged_runs: int = 100,
        progress_callback: Callable[[int, str], None] | None = None,
        cancellation_requested: Callable[[], bool] | None = None,
    ) -> AutomationAcceptanceReport:
        if not 1 <= unchanged_runs <= 10_000:
            raise ValueError("Unchanged run count must be between 1 and 10000")
        with TemporaryDirectory(prefix="cookie-fresh-automation-") as temporary:
            connection = initialize_database(Path(temporary) / "acceptance.sqlite3")
            try:
                repository = SQLiteListingRepository(connection)
                self._report(progress_callback, 0, "Создание изолированной тестовой базы")
                self._changed_run(
                    repository,
                    "initial",
                    "175 000 тг.",
                    expected_price_change=False,
                )
                for index in range(unchanged_runs):
                    if cancellation_requested is not None and cancellation_requested():
                        raise CancelledError
                    self._unchanged_run(repository, f"unchanged-{index}")
                    if (
                        index == unchanged_runs - 1
                        or (index + 1) % max(1, unchanged_runs // 10) == 0
                    ):
                        percent = 10 + round((index + 1) / unchanged_runs * 70)
                        self._report(
                            progress_callback,
                            percent,
                            f"Проверено циклов без изменений: {index + 1} из {unchanged_runs}",
                        )
                self._report(progress_callback, 85, "Проверка изменения цены")
                self._changed_run(
                    repository,
                    "price-change",
                    "160 000 тг.",
                    expected_price_change=True,
                )
                report = self._verify(connection, unchanged_runs + 2)
                self._report(progress_callback, 100, "Автономная проверка завершена")
                return report
            finally:
                connection.close()

    @staticmethod
    def _changed_run(
        repository: SQLiteListingRepository,
        run_id: str,
        price_text: str,
        *,
        expected_price_change: bool,
    ) -> None:
        coordinator = _coordinator(repository)
        _start(coordinator, run_id)
        acknowledgement = coordinator.handle(_summary(run_id, price_text))
        if (
            not isinstance(acknowledgement, SummaryAckMessage)
            or _plan(coordinator, run_id) != (_LISTING_ID,)
        ):
            raise SourceContractError("Offline acceptance expected listing details")
        coordinator.handle(DetailAttemptStartedMessage(
            type="detail_attempt_started", protocol_version=PROTOCOL_VERSION,
            request_id=f"attempt-{run_id}", run_id=run_id,
            listing_id=_LISTING_ID, attempt_number=1,
        ))
        accepted = coordinator.handle(_detail(run_id, price_text))
        if (
            not isinstance(accepted, ListingAcceptedMessage)
            or accepted.price_changed is not expected_price_change
        ):
            raise SourceContractError("Offline acceptance produced an invalid price-change result")
        coordinator.handle(_completed(run_id, detail_count=1, processed_count=1))

    @staticmethod
    def _unchanged_run(repository: SQLiteListingRepository, run_id: str) -> None:
        coordinator = _coordinator(repository)
        _start(coordinator, run_id)
        acknowledgement = coordinator.handle(_summary(run_id, "175 000 тг."))
        if not isinstance(acknowledgement, SummaryAckMessage) or _plan(coordinator, run_id):
            raise SourceContractError("Offline acceptance created duplicate detail work")
        coordinator.handle(_completed(run_id, detail_count=0, processed_count=0))

    @staticmethod
    def _verify(connection: Connection, runs_completed: int) -> AutomationAcceptanceReport:
        listings = int(connection.execute("SELECT COUNT(*) FROM advertisements").fetchone()[0])
        snapshots = int(connection.execute("SELECT COUNT(*) FROM listing_snapshots").fetchone()[0])
        price_changes = int(connection.execute("SELECT COUNT(*) FROM price_history").fetchone()[0])
        integrity = connection.execute("PRAGMA integrity_check").fetchone()
        foreign_key_error = connection.execute("PRAGMA foreign_key_check").fetchone()
        if (listings, snapshots, price_changes) != (1, 2, 1):
            raise PersistenceError("Offline acceptance produced unexpected database history")
        if integrity != ("ok",) or foreign_key_error is not None:
            raise PersistenceError("Offline acceptance database integrity check failed")
        return AutomationAcceptanceReport(runs_completed, listings, snapshots, price_changes)

    @staticmethod
    def _report(
        callback: Callable[[int, str], None] | None,
        percent: int,
        message: str,
    ) -> None:
        if callback is not None:
            callback(percent, message)


def _coordinator(repository: SQLiteListingRepository) -> CollectorRunCoordinator:
    return CollectorRunCoordinator(
        repository, IngestOlxListing(repository), clock=lambda: _OBSERVED_AT
    )


def _start(coordinator: CollectorRunCoordinator, run_id: str) -> None:
    coordinator.create_run_request(
        (SearchDefinition(search_id="notebooks", url="https://www.olx.kz/list/q-notebook/?search%5Bprivate_business%5D=private"),),
        _OBSERVED_AT + timedelta(minutes=10),
        max_detail_pages=_TARGET_COUNT,
        navigation_timeout_ms=30_000,
        minimum_delay_ms=3_000,
        run_id=run_id,
    )
    coordinator.handle(
        RunStartedMessage(
            type="run_started",
            protocol_version=PROTOCOL_VERSION,
            request_id=f"started-{run_id}",
            run_id=run_id,
        )
    )

    coordinator.handle(SearchPageVerifiedMessage(
        type="search_page_verified", protocol_version=PROTOCOL_VERSION,
        request_id=f"verified-{run_id}", run_id=run_id,
        search_id="notebooks", page_number=1,
        page_url="https://www.olx.kz/list/q-notebook/?search%5Bprivate_business%5D=private",
        private_active=True, business_active=False, all_active=False,
    ))


def _summary(run_id: str, price_text: str) -> ListingSummaryMessage:
    return ListingSummaryMessage(
        type="listing_summary",
        protocol_version=PROTOCOL_VERSION,
        request_id=f"summary-{run_id}",
        run_id=run_id,
        search_id="notebooks",
        parser_contract_version="olx.kz-2026-10-03.1",
        observed_at=_OBSERVED_AT,
        listing=ListingSummaryPayload(
            listing_id=_LISTING_ID,
            listing_url=_LISTING_URL,
            title="Example notebook",
            price_text=price_text,
            location_date_text="Example city - today",
            preview_image_url="https://fixture.apollo.olxcdn.com/preview.jpg",
        ),
    )


def _plan(coordinator: CollectorRunCoordinator, run_id: str) -> tuple[str, ...]:
    coordinator.handle(SearchPageCompleteMessage(
        type="search_page_complete", protocol_version=PROTOCOL_VERSION,
        request_id=f"page-complete-{run_id}", run_id=run_id,
        page_number=1, discovered_count=1, has_next_page=False,
    ))
    response = coordinator.handle(SummaryPhaseCompleteMessage(
        type="summary_phase_complete", protocol_version=PROTOCOL_VERSION,
        request_id=f"phase-{run_id}", run_id=run_id, discovered_count=1,
    ))
    if not isinstance(response, DetailPlanMessage):
        raise SourceContractError("Offline acceptance did not receive a detail plan")
    return response.listing_ids


def _detail(run_id: str, price_text: str) -> ListingDetailMessage:
    return ListingDetailMessage(
        type="listing_detail",
        protocol_version=PROTOCOL_VERSION,
        request_id=f"detail-{run_id}",
        run_id=run_id,
        parser_contract_version="olx.kz-2026-10-03.1",
        observed_at=_OBSERVED_AT,
        listing=ListingDetailPayload(
            listing_id=_LISTING_ID,
            listing_url=_LISTING_URL,
            title="Example notebook",
            price_text=price_text,
            description="Intel Core i5, 16 GB RAM, 512 GB SSD",
            published_at_text="Published today",
            photo_urls=("https://fixture.apollo.olxcdn.com/one.jpg",),
        ),
    )


def _completed(run_id: str, detail_count: int, processed_count: int) -> RunCompletedMessage:
    return RunCompletedMessage(
        type="run_completed",
        protocol_version=PROTOCOL_VERSION,
        request_id=f"completed-{run_id}",
        run_id=run_id,
        summaries_discovered=1,
        detail_accepted_count=detail_count,
        processed_count=processed_count,
        planned_count=detail_count,
        target_processed_count=_TARGET_COUNT,
        exhaustion_reason="results_exhausted",
        search_pages_scanned=1, candidate_count=detail_count,
        detail_attempt_count=detail_count, detail_skipped_count=0,
    )

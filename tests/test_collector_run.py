from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ai_laptop_hunter.application.collector_run import CollectorRunCoordinator
from ai_laptop_hunter.application.ingestion import IngestOlxListing
from ai_laptop_hunter.domain.errors import SourceContractError
from ai_laptop_hunter.domain.observations import ObservationResult
from ai_laptop_hunter.infrastructure.collector.protocol import (
    PROTOCOL_VERSION,
    ListingAcceptedMessage,
    ListingDetailMessage,
    ListingDetailPayload,
    ListingDispositionMessage,
    ListingSummaryMessage,
    ListingSummaryPayload,
    RunCancelledMessage,
    RunCompletedMessage,
    RunStartedMessage,
    SearchDefinition,
)
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database

NOW = datetime(2026, 9, 7, 9, 30, tzinfo=UTC)
LISTING_URL = "https://www.olx.kz/d/obyavlenie/example-IDfixture1.html"


def test_repeated_summary_skips_detail_and_price_change_creates_one_history_event(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)

    first = _coordinator(repository)
    _start(first, "run-one")
    disposition = first.handle(_summary("run-one", "175 000 тг."))
    assert isinstance(disposition, ListingDispositionMessage)
    assert disposition.needs_detail is True
    accepted = first.handle(_detail("run-one", "175 000 тг."))
    assert isinstance(accepted, ListingAcceptedMessage)
    assert accepted.is_new_listing is True
    assert accepted.counts_toward_limit is True
    first.handle(_completed("run-one", detail_count=1, processed_count=1))

    repeated = _coordinator(repository)
    _start(repeated, "run-two")
    unchanged = repeated.handle(_summary("run-two", "175 000 тг."))
    assert isinstance(unchanged, ListingDispositionMessage)
    assert unchanged.needs_detail is False
    repeated.handle(_completed("run-two", detail_count=0, processed_count=0))

    changed = _coordinator(repository)
    _start(changed, "run-three")
    changed_disposition = changed.handle(_summary("run-three", "160 000 тг."))
    assert isinstance(changed_disposition, ListingDispositionMessage)
    assert changed_disposition.needs_detail is True
    changed_accepted = changed.handle(_detail("run-three", "160 000 тг."))
    assert isinstance(changed_accepted, ListingAcceptedMessage)
    assert changed_accepted.price_changed is True
    changed.handle(_completed("run-three", detail_count=1, processed_count=1))

    assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone()[0] == 1
    assert connection.execute("SELECT COUNT(*) FROM price_history").fetchone()[0] == 1
    connection.close()


@pytest.mark.parametrize("target", [1, 2, 5, 20, 40, 200])
def test_target_n_does_not_cap_candidate_detail_requests(tmp_path: Path, target: int) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    coordinator = _coordinator(SQLiteListingRepository(connection))
    _start(coordinator, "target-run", max_detail_pages=target)

    first = coordinator.handle(_summary("target-run", "100 000 тг.", "fixture1"))
    second = coordinator.handle(_summary("target-run", "90 000 тг.", "fixture2"))

    assert isinstance(first, ListingDispositionMessage)
    assert isinstance(second, ListingDispositionMessage)
    assert first.needs_detail is True
    assert second.needs_detail is True
    assert coordinator.snapshot().total == target
    connection.close()


def test_cancellation_is_terminal_and_clears_active_run_state(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    coordinator = _coordinator(SQLiteListingRepository(connection))
    _start(coordinator, "cancel-run", max_detail_pages=1)

    cancel = coordinator.create_cancel_request()
    assert cancel.run_id == "cancel-run"
    coordinator.handle(
        RunCancelledMessage(
            type="run_cancelled",
            protocol_version=PROTOCOL_VERSION,
            request_id="cancelled-1",
            run_id="cancel-run",
        )
    )

    assert coordinator.snapshot().state == "cancelled"
    connection.close()


def test_disallowed_city_is_rejected_before_detail_and_analysis(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    coordinator = CollectorRunCoordinator(
        repository,
        IngestOlxListing(repository),
        allowed_cities=("Астана", "Экибастуз"),
    )
    _start(coordinator, "city-run")
    original = _summary("city-run", "100 000 тг.")
    message = ListingSummaryMessage(
        type=original.type,
        protocol_version=original.protocol_version,
        request_id=original.request_id,
        run_id=original.run_id,
        search_id=original.search_id,
        parser_contract_version=original.parser_contract_version,
        observed_at=original.observed_at,
        listing=ListingSummaryPayload(
            listing_id=original.listing.listing_id,
            listing_url=original.listing.listing_url,
            title=original.listing.title,
            price_text=original.listing.price_text,
            location_date_text="  Алматы, Бостандыкский район - Сегодня  ",
            preview_image_url=original.listing.preview_image_url,
        ),
    )

    disposition = coordinator.handle(message)

    assert isinstance(disposition, ListingDispositionMessage)
    assert disposition.needs_detail is False
    assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone()[0] == 0
    assert connection.execute("SELECT COUNT(*) FROM analysis_jobs").fetchone()[0] == 0
    connection.close()


def test_out_of_range_or_unknown_price_is_rejected_when_price_filter_is_active(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    coordinator = CollectorRunCoordinator(
        repository,
        IngestOlxListing(repository),
        minimum_price=100_000,
        maximum_price=200_000,
    )
    _start(coordinator, "price-run")

    high = coordinator.handle(_summary("price-run", "250 000 тг.", "fixture1"))
    unknown = coordinator.handle(_summary("price-run", "Договорная", "fixture2"))

    assert isinstance(high, ListingDispositionMessage)
    assert isinstance(unknown, ListingDispositionMessage)
    assert high.needs_detail is False
    assert unknown.needs_detail is False
    assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone()[0] == 0
    assert connection.execute("SELECT COUNT(*) FROM analysis_jobs").fetchone()[0] == 0
    connection.close()


def test_volatile_location_time_does_not_force_detail_refresh(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    first = _coordinator(repository)
    _start(first, "first-run")
    first.handle(_summary("first-run", "100 000 тг."))
    first.handle(_detail("first-run", "100 000 тг."))

    second = _coordinator(repository)
    _start(second, "second-run")
    original = _summary("second-run", "100 000 тг.")
    volatile = original.model_copy(
        update={
            "listing": original.listing.model_copy(
                update={"location_date_text": "Example city - Сегодня в 22:47"}
            )
        }
    )

    disposition = second.handle(volatile)

    assert isinstance(disposition, ListingDispositionMessage)
    assert disposition.needs_detail is False
    connection.close()


def test_unrequested_or_mismatched_detail_is_rejected_without_database_writes(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    coordinator = _coordinator(SQLiteListingRepository(connection))
    _start(coordinator, "invalid-run")

    with pytest.raises(SourceContractError, match="unrequested"):
        coordinator.handle(_detail("invalid-run", "100 000 тг."))
    assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone()[0] == 0
    connection.close()


def test_created_snapshot_wakes_post_ingestion_processing(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    recorded: list[ObservationResult] = []
    coordinator = CollectorRunCoordinator(
        repository,
        IngestOlxListing(repository),
        recorded.append,
    )
    _start(coordinator, "wake-run")
    coordinator.handle(_summary("wake-run", "100 000 тг."))

    accepted = coordinator.handle(_detail("wake-run", "100 000 тг."))

    assert isinstance(accepted, ListingAcceptedMessage)
    assert accepted.counts_toward_limit is True
    assert len(recorded) == 1
    assert recorded[0].created_snapshot is True
    assert connection.execute("SELECT status FROM analysis_jobs").fetchone() == ("pending",)
    connection.close()


def test_bounded_soak_of_100_unchanged_runs_creates_no_duplicate_evidence(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    initial = _coordinator(repository)
    _start(initial, "soak-initial")
    initial.handle(_summary("soak-initial", "175 000 тг."))
    initial.handle(_detail("soak-initial", "175 000 тг."))
    initial.handle(_completed("soak-initial", detail_count=1, processed_count=1))

    for index in range(100):
        coordinator = _coordinator(repository)
        run_id = f"soak-{index}"
        _start(coordinator, run_id)
        disposition = coordinator.handle(_summary(run_id, "175 000 тг."))
        assert isinstance(disposition, ListingDispositionMessage)
        assert disposition.needs_detail is False
        coordinator.handle(_completed(run_id, detail_count=0, processed_count=0))

    assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone()[0] == 1
    assert connection.execute("SELECT COUNT(*) FROM listing_snapshots").fetchone()[0] == 1
    assert connection.execute("SELECT COUNT(*) FROM price_history").fetchone()[0] == 0
    assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    connection.close()


def _coordinator(repository: SQLiteListingRepository) -> CollectorRunCoordinator:
    return CollectorRunCoordinator(repository, IngestOlxListing(repository))


def _start(
    coordinator: CollectorRunCoordinator,
    run_id: str,
    max_detail_pages: int = 10,
) -> None:
    coordinator.create_run_request(
        (SearchDefinition(search_id="notebooks", url="https://www.olx.kz/list/q-notebook/"),),
        NOW + timedelta(minutes=10),
        max_detail_pages=max_detail_pages,
        navigation_timeout_ms=30_000,
        minimum_delay_ms=1_000,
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


def _summary(
    run_id: str,
    price_text: str,
    listing_id: str = "fixture1",
) -> ListingSummaryMessage:
    url = LISTING_URL.replace("fixture1", listing_id)
    return ListingSummaryMessage(
        type="listing_summary",
        protocol_version=PROTOCOL_VERSION,
        request_id=f"summary-{run_id}-{listing_id}",
        run_id=run_id,
        search_id="notebooks",
        parser_contract_version="olx.kz-2026-09-08.1",
        observed_at=NOW,
        listing=ListingSummaryPayload(
            listing_id=listing_id,
            listing_url=url,
            title="Example notebook",
            price_text=price_text,
            location_date_text="Example city - today",
            preview_image_url="https://fixture.apollo.olxcdn.com/preview.jpg",
        ),
    )


def _detail(run_id: str, price_text: str, listing_id: str = "fixture1") -> ListingDetailMessage:
    return ListingDetailMessage(
        type="listing_detail",
        protocol_version=PROTOCOL_VERSION,
        request_id=f"detail-{run_id}-{listing_id}",
        run_id=run_id,
        parser_contract_version="olx.kz-2026-09-08.1",
        observed_at=NOW,
        listing=ListingDetailPayload(
            listing_id=listing_id,
            listing_url=LISTING_URL.replace("fixture1", listing_id),
            title="Example notebook",
            price_text=price_text,
            description="Intel Core i5, 16 GB RAM, 512 GB SSD",
            published_at_text="Published today",
            photo_urls=("https://fixture.apollo.olxcdn.com/one.jpg",),
        ),
    )


def _completed(
    run_id: str,
    *,
    detail_count: int,
    processed_count: int,
    discovered_count: int = 1,
    target_count: int = 10,
) -> RunCompletedMessage:
    return RunCompletedMessage(
        type="run_completed",
        protocol_version=PROTOCOL_VERSION,
        request_id=f"completed-{run_id}",
        run_id=run_id,
        discovered_count=discovered_count,
        detail_count=detail_count,
        processed_count=processed_count,
        target_count=target_count,
        exhaustion_reason=(
            "target_reached" if processed_count == target_count else "results_exhausted"
        ),
    )
